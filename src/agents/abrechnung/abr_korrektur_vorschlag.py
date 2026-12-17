"""abr-korrektur-vorschlag: führt die Funde der fünf Prüfschritte zusammen und schlägt Korrekturen vor (T46).

Ablauf:
1. Zusammenführen im Code (`zusammenfuehren`): Aus den Ergebnissen von `abr-ebm-pruefer`,
   `abr-diagnose-pflicht`, `abr-doppelabrechnung`, `abr-ausschluesse` und `abr-alters-geschlecht` wird je
   Eintrag in `fehler` geprüft, ob er die Form des Vertrags hat (`{art, ziffern}`), eine bekannte Fehlerart
   nennt und nur Ziffern des Falls enthält. Alles andere wird verworfen und in `verworfen` genannt.
   Liefert ein Prüfschritt kein Feld `fehler` (Stub, fehlendes Ergebnis, falsche Form), steht er in
   `fehlende_pruefer`; der Agent stürzt daran nicht ab.
2. `korrekt_abrechenbar` im Code (Vertrag Phase 2, Nachtrag B13): alle Ziffern des Falls ohne jede
   beanstandete Ziffer, also ohne beide Ziffern eines Ausschlusspaars und ohne die doppelt abgerechnete.
   Vorsichtsregel: Fehlt das Ergebnis eines Prüfschritts, ist die Liste leer und
   `pruefung_vollstaendig` ist false. Eine Ziffer gilt nur dann als abrechenbar, wenn alle fünf
   Prüfungen gelaufen sind. Ziffern, die `abr-alters-geschlecht` als nicht prüfbar meldet, zählen nicht
   als abrechenbar.
3. Das Modell (`llm.call`) formuliert je Fund nur den Wortlaut des Vorschlags. Der Code nimmt einen Text
   nur an, wenn er zu einem vorhandenen Fund gehört und keine Ziffer oder Diagnose nennt, die nicht dazu
   gehört; sonst gilt der feste Text aus `vorschlag_aus_code`. `beleg` schreibt immer der Code.

Vorschläge, keine Änderung: Der Agent liest den Fall nur. Die Abrechnung im Fall bleibt, wie sie ist;
über die Vorschläge entscheidet ein Mensch (Playbook `human_review: true`). Der Agent liest keinen
Freitext. Vereinfachter Beispielauszug, keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.abrechnung._hilfen_b23 import (
    ARTEN,
    PRUEFER,
    Art,
    Fehler,
    NichtPruefbar,
    diagnosen_des_falls,
    fremde_icd,
    fremde_ziffern,
    sortiere_fehler,
    ziffern_des_falls,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "abr-korrektur-vorschlag"
BLOCK_FUNDE = "funde"
BLOCK_FAKTEN = "abrechnung"
MAX_VORSCHLAG = 500
MAX_VERWORFEN = 50
INSTRUCTION = (
    "Formuliere zu jedem Fund im Datenblock 'funde' genau einen Korrekturvorschlag. Erlaubt sind Streichen, "
    "Zurückstellen oder eine Rückfrage. Nenne keine Ziffer und keine Diagnose, die nicht zum Fund gehört. "
    "Übernimm Fehlerart und Ziffern unverändert."
)


class VorschlagText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    art: Art
    ziffern: list[str]
    vorschlag: str


class Antwort(BaseModel):
    """Ausgabe des Modells: nur der Wortlaut je Fund."""

    model_config = ConfigDict(extra="forbid")

    vorschlaege: list[VorschlagText]


class Vorschlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    art: Art
    ziffern: list[str]
    vorschlag: str
    beleg: str


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fehler: list[Fehler]
    korrekt_abrechenbar: list[str]
    vorschlaege: list[Vorschlag]
    pruefung_vollstaendig: bool
    fehlende_pruefer: list[str]
    nicht_pruefbar: list[NichtPruefbar]
    verworfen: list[str]


Schluessel = tuple[str, tuple[str, ...]]


@dataclass
class Zusammenfuehrung:
    fehler: list[dict[str, Any]] = field(default_factory=list)
    quellen: dict[Schluessel, list[str]] = field(default_factory=dict)
    fehlende_pruefer: list[str] = field(default_factory=list)
    nicht_pruefbar: list[dict[str, str]] = field(default_factory=list)
    verworfen: list[str] = field(default_factory=list)


def _kurz(wert: Any) -> str:
    return json.dumps(wert, ensure_ascii=False, default=str)[:120]


def zusammenfuehren(results: dict[str, Any], ziffern_fall: list[str]) -> Zusammenfuehrung:
    """Führt die Funde der fünf Prüfschritte zusammen. Robust gegen fehlende und falsch geformte Ergebnisse."""
    z = Zusammenfuehrung()
    im_fall = set(ziffern_fall)
    funde: list[dict[str, Any]] = []
    for pruefer in PRUEFER:
        data = results.get(pruefer) if isinstance(results, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("fehler"), list):
            z.fehlende_pruefer.append(pruefer)
            continue
        for eintrag in data["fehler"]:
            grund = ""
            ziffern: list[str] = []
            if not isinstance(eintrag, dict) or eintrag.get("art") not in ARTEN:
                grund = "unbekannte Form oder Fehlerart"
            else:
                roh = eintrag.get("ziffern")
                if not isinstance(roh, list) or not roh or not all(isinstance(c, str) and c for c in roh):
                    grund = "ziffern ist keine nicht leere Liste von Texten"
                else:
                    ziffern = sorted(set(roh))
                    if not set(ziffern) <= im_fall:
                        grund = "nennt Ziffern, die nicht im Fall stehen"
                    elif eintrag["art"] == "ausschluss" and len(ziffern) != 2:
                        grund = "ein Ausschluss braucht genau zwei verschiedene Ziffern"
            if grund:
                z.verworfen.append(f"{pruefer}: {grund}: {_kurz(eintrag)}")
                continue
            art = eintrag["art"]
            # Form des Solls: ein Ausschluss ist ein Paar, jede andere Fehlerart ein Eintrag je Ziffer.
            teile = [ziffern] if art == "ausschluss" else [[ziffer] for ziffer in ziffern]
            for teil in teile:
                funde.append({"art": art, "ziffern": teil})
                quellen = z.quellen.setdefault((art, tuple(teil)), [])
                if pruefer not in quellen:
                    quellen.append(pruefer)
        if pruefer == "abr-alters-geschlecht" and isinstance(data.get("nicht_pruefbar"), list):
            for eintrag in data["nicht_pruefbar"]:
                if isinstance(eintrag, dict) and eintrag.get("ziffer") in im_fall:
                    z.nicht_pruefbar.append(
                        {"ziffer": eintrag["ziffer"], "grund": str(eintrag.get("grund", ""))[:300]}
                    )
    z.fehler = sortiere_fehler(funde)
    z.verworfen = z.verworfen[:MAX_VERWORFEN]
    return z


def korrekt_abrechenbar(ziffern_fall: list[str], z: Zusammenfuehrung) -> list[str]:
    """Regel aus dem Nachtrag B13 (Vertrag Phase 2), dazu die Vorsichtsregel aus dem Modulkopf."""
    if z.fehlende_pruefer:
        return []
    beanstandet = {ziffer for eintrag in z.fehler for ziffer in eintrag["ziffern"]}
    offen = {eintrag["ziffer"] for eintrag in z.nicht_pruefbar}
    return sorted(set(ziffern_fall) - beanstandet - offen)


def vorschlag_aus_code(art: str, ziffern: list[str]) -> str:
    """Fester Wortlaut je Fehlerart. Nur Streichen, Zurückstellen oder Rückfrage; nie eine andere Ziffer."""
    if art == "ausschluss":
        a, b = ziffern
        return (
            f"Die Ziffern {a} und {b} schließen sich am selben Behandlungstag aus. Möglich ist, {a} zu streichen "
            f"oder {b} zu streichen; welche Ziffer bleibt, entscheidet ein Mensch."
        )
    ziffer = ziffern[0]
    texte = {
        "doppelabrechnung": (
            f"Ziffer {ziffer} ist mehrfach am selben Tag oder über der Höchstzahl im Quartal erfasst. "
            "Überzählige Erfassung streichen; bei Unklarheit Rückfrage an die Praxis."
        ),
        "alter": (
            f"Ziffer {ziffer} passt nicht zur hinterlegten Altersgrenze. Ziffer streichen oder bis zur "
            "Rückfrage an die Praxis zurückstellen."
        ),
        "geschlecht": (
            f"Ziffer {ziffer} passt nicht zur hinterlegten Geschlechtsvorgabe. Ziffer streichen oder bis zur "
            "Rückfrage an die Praxis zurückstellen."
        ),
        "diagnose_fehlt": (
            f"Zu Ziffer {ziffer} steht keine begründende Diagnose im Fall. Ziffer zurückstellen und bei der "
            "Praxis nachfragen; ohne Klärung streichen."
        ),
        "unbekannte_ziffer": (
            f"Ziffer {ziffer} ist im Beispielauszug nicht hinterlegt. Ziffer zurückstellen und bei der Praxis "
            "nachfragen; es wird keine ähnliche Ziffer angenommen."
        ),
    }
    return texte[art]


def beleg_aus_code(schluessel: Schluessel, z: Zusammenfuehrung, results: dict[str, Any]) -> str:
    """Quelle des Funds: die meldenden Prüfschritte, bei Alter und Geschlecht zusätzlich der Grund des Tools."""
    art, ziffern = schluessel
    text = "Fund des Prüfschritts " + ", ".join(z.quellen.get(schluessel, []))
    eigene = results.get("abr-alters-geschlecht") if isinstance(results, dict) else None
    if art in ("alter", "geschlecht") and isinstance(eigene, dict) and isinstance(eigene.get("belege"), list):
        for beleg in eigene["belege"]:
            if isinstance(beleg, dict) and beleg.get("art") == art and beleg.get("ziffer") == ziffern[0]:
                text += f" ({beleg.get('quelle', '')}: {beleg.get('grund', '')})"
                break
    return text[:500]


def vorschlaege_bauen(
    antwort: Antwort, z: Zusammenfuehrung, results: dict[str, Any], diagnosen: list[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Je Fund genau ein Vorschlag. Texte des Modells gelten nur, wenn sie die Prüfung im Code bestehen."""
    verworfen: list[str] = []
    vorhandene = {(e["art"], tuple(e["ziffern"])) for e in z.fehler}
    texte: dict[Schluessel, str] = {}
    for eintrag in antwort.vorschlaege:
        schluessel = (eintrag.art, tuple(sorted(set(eintrag.ziffern))))
        text = " ".join(eintrag.vorschlag.split())
        if schluessel not in vorhandene:
            verworfen.append(f"Vorschlag des Modells ohne Fund: {eintrag.art} {_kurz(eintrag.ziffern)}")
        elif schluessel in texte:
            verworfen.append(
                f"Zweiter Vorschlag des Modells zum selben Fund: {eintrag.art} {_kurz(eintrag.ziffern)}"
            )
        elif not text or len(text) > MAX_VORSCHLAG:
            verworfen.append(
                f"Vorschlag des Modells leer oder zu lang: {eintrag.art} {_kurz(eintrag.ziffern)}"
            )
        elif fremde_ziffern(text, schluessel[1]):
            verworfen.append(
                f"Vorschlag des Modells nennt fremde Ziffern: {', '.join(fremde_ziffern(text, schluessel[1]))}"
            )
        elif fremde_icd(text, diagnosen):
            verworfen.append(
                f"Vorschlag des Modells nennt Diagnosen, die nicht im Fall stehen: {', '.join(fremde_icd(text, diagnosen))}"
            )
        else:
            texte[schluessel] = text
    vorschlaege = []
    for eintrag in z.fehler:
        schluessel = (eintrag["art"], tuple(eintrag["ziffern"]))
        vorschlaege.append(
            {
                "art": eintrag["art"],
                "ziffern": list(eintrag["ziffern"]),
                "vorschlag": texte.get(schluessel) or vorschlag_aus_code(eintrag["art"], eintrag["ziffern"]),
                "beleg": beleg_aus_code(schluessel, z, results),
            }
        )
    return vorschlaege, verworfen[:MAX_VERWORFEN]


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Mock: fester Wortlaut je Fund aus dem Datenblock."""
    funde = json.loads(req.case_data[BLOCK_FUNDE])
    return {
        "vorschlaege": [
            {
                "art": fund["art"],
                "ziffern": fund["ziffern"],
                "vorschlag": vorschlag_aus_code(fund["art"], fund["ziffern"]),
            }
            for fund in funde
        ]
    }


class AbrKorrekturVorschlag(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task)["payload"]
        results = self.results(task)
        ziffern = ziffern_des_falls(payload)
        diagnosen = diagnosen_des_falls(payload)
        z = zusammenfuehren(results, ziffern)

        funde = [
            {**eintrag, "gemeldet_von": z.quellen[(eintrag["art"], tuple(eintrag["ziffern"]))]}
            for eintrag in z.fehler
        ]
        fakten = {
            "quartal": payload.get("quartal") if isinstance(payload.get("quartal"), str) else None,
            "ziffern": ziffern,
            "diagnosen": diagnosen,
        }
        system, version = load_prompt(AGENT_NAME)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Antwort,
            prompt_version=version,
            case_data={
                BLOCK_FUNDE: json.dumps(funde, ensure_ascii=False, sort_keys=True),
                BLOCK_FAKTEN: json.dumps(fakten, ensure_ascii=False, sort_keys=True),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("abrechnung"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        vorschlaege, verworfen = vorschlaege_bauen(antwort, z, results, diagnosen)
        abrechenbar = korrekt_abrechenbar(ziffern, z)
        data = {
            "fehler": z.fehler,
            "korrekt_abrechenbar": abrechenbar,
            "vorschlaege": vorschlaege,
            "pruefung_vollstaendig": not z.fehlende_pruefer,
            "fehlende_pruefer": z.fehlende_pruefer,
            "nicht_pruefbar": z.nicht_pruefbar,
            "verworfen": (z.verworfen + verworfen)[:MAX_VERWORFEN],
        }
        note = f"{len(z.fehler)} Fund(e), {len(abrechenbar)} Ziffer(n) ohne Beanstandung"
        if z.fehlende_pruefer:
            note += f"; ohne Ergebnis von {len(z.fehlende_pruefer)} Prüfschritt(en)"
        return StepResult(data=data, note=note)


AGENT = AbrKorrekturVorschlag
