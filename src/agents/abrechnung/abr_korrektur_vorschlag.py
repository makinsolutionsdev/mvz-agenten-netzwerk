"""abr-korrektur-vorschlag: führt die Funde der fünf Prüfschritte zusammen und schlägt Korrekturen vor (T46).

Ablauf:
1. Gelesen wird der Fall über `lies_abrechnung` (`_hilfen.py`), wie bei allen Prüfern.
2. Zusammenführen im Code (`zusammenfuehren`): Aus den Ergebnissen von `abr-ebm-pruefer`,
   `abr-diagnose-pflicht`, `abr-doppelabrechnung`, `abr-ausschluesse` und `abr-alters-geschlecht` wird je
   Eintrag in `fehler` geprüft, ob er die Form des Vertrags hat (`{art, ziffern}`), eine bekannte Fehlerart
   nennt und nur Ziffern des Falls enthält. Alles andere wird verworfen und in `verworfen` genannt.
   Liefert ein Prüfschritt kein Feld `fehler` (Stub, fehlendes Ergebnis, falsche Form), steht er in
   `fehlende_pruefer`; der Agent stürzt daran nicht ab.
3. `nicht_pruefbar` sammelt, was das eigene Lesen des Falls und irgendeiner der fünf Prüfschritte nicht
   prüfen konnte, dazu:
   - die Ziffern eines verworfenen Funds (ein Prüfer hat sie beanstandet, die Form war nicht lesbar),
   - Ziffern, die `abr-ebm-pruefer` weder als bekannt noch als unbekannt gemeldet hat,
   - einen Eintrag für den ganzen Fall, wenn ein Prüfschritt `nicht_pruefbar` nicht in lesbarer Form liefert.
4. `korrekt_abrechenbar` im Code (Vertrag Phase 2, Nachtrag B13): alle Ziffern des Falls ohne jede
   beanstandete Ziffer und ohne jede Ziffer aus `nicht_pruefbar`. Die Liste ist leer, wenn das Ergebnis
   eines Prüfschritts fehlt oder ein Eintrag den ganzen Fall betrifft. Eine Ziffer gilt nur dann als
   abrechenbar, wenn alle fünf Prüfungen sie geprüft haben. `pruefung_vollstaendig` ist nur dann true,
   wenn kein Prüfschritt fehlt und `nicht_pruefbar` leer ist.
5. Das Modell (`llm.call`) formuliert je Fund nur den Wortlaut des Vorschlags. Der Code nimmt einen Text
   nur an, wenn er zu einem vorhandenen Fund gehört und die Prüfung im Code besteht (`pruefe_vorschlag`);
   sonst gilt der feste Text aus `vorschlag_aus_code`. `beleg` schreibt immer der Code. Liefert das
   Modell keine gültige Ausgabe, gelten die festen Texte; der Schritt scheitert daran nicht.

Vorschläge, keine Änderung: Der Agent liest den Fall nur. Die Abrechnung im Fall bleibt, wie sie ist;
über die Vorschläge entscheidet ein Mensch (Playbook `human_review: true`). Der Agent liest keinen
Freitext. Vereinfachter Beispielauszug, keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.abrechnung._hilfen import (
    ARTEN,
    PLATZ_FALL,
    PRUEFER,
    Abrechnung,
    Art,
    Fehler,
    NichtPruefbar,
    eindeutig,
    ist_platzhalter,
    ist_ziffer,
    lies_abrechnung,
    pruefe_modelltext,
    sicherer_grund,
    sortiere_fehler,
    ziffern_im_text,
)
from src.core.agent import Agent
from src.core.llm import LLMOutputError, LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "abr-korrektur-vorschlag"
EBM_PRUEFER = "abr-ebm-pruefer"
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

    def offen(self, kennung: str, grund: str) -> None:
        self.nicht_pruefbar.append({"ziffer": kennung, "grund": grund})

    def fall_offen(self) -> bool:
        return any(eintrag["ziffer"] == PLATZ_FALL for eintrag in self.nicht_pruefbar)

    def offene_ziffern(self) -> set[str]:
        return {eintrag["ziffer"] for eintrag in self.nicht_pruefbar if ist_ziffer(eintrag["ziffer"])}


def _pruefe_fund(eintrag: Any, im_fall: set[str]) -> tuple[str, list[str]]:
    """Gibt (Grund der Verwerfung oder "", Ziffern) zurück."""
    if not isinstance(eintrag, dict) or eintrag.get("art") not in ARTEN:
        return "unbekannte Form oder Fehlerart", []
    roh = eintrag.get("ziffern")
    if not isinstance(roh, list) or not roh or not all(isinstance(c, str) and c for c in roh):
        return "ziffern ist keine nicht leere Liste von Texten", []
    ziffern = sorted(set(roh))
    if not set(ziffern) <= im_fall:
        return "nennt Ziffern, die nicht im Fall stehen", []
    if eintrag["art"] == "ausschluss" and len(ziffern) != 2:
        return "ein Ausschluss braucht genau zwei verschiedene Ziffern", []
    return "", ziffern


def _lies_nicht_pruefbar(pruefer: str, data: dict[str, Any], im_fall: set[str], z: Zusammenfuehrung) -> None:
    """Übernimmt `nicht_pruefbar` eines Prüfschritts. Was nicht die Form `{ziffer, grund}` mit einer Ziffer
    des Falls oder einem Platzhalter hat, macht den ganzen Fall nicht prüfbar."""
    liste = data.get("nicht_pruefbar")
    if not isinstance(liste, list):
        z.offen(PLATZ_FALL, f"{pruefer} liefert kein lesbares Feld nicht_pruefbar")
        return
    for eintrag in liste:
        kennung = eintrag.get("ziffer") if isinstance(eintrag, dict) else None
        if (ist_ziffer(kennung) and kennung in im_fall) or ist_platzhalter(kennung):
            z.offen(kennung, sicherer_grund(eintrag.get("grund"), im_fall))
        else:
            z.offen(PLATZ_FALL, f"{pruefer} meldet nicht prüfbar in einer Form, die nicht lesbar ist")


def zusammenfuehren(results: dict[str, Any], fall: Abrechnung) -> Zusammenfuehrung:
    """Führt die Funde der fünf Prüfschritte zusammen. Robust gegen fehlende und falsch geformte Ergebnisse."""
    z = Zusammenfuehrung()
    im_fall = set(fall.alle_ziffern())
    funde: list[dict[str, Any]] = []
    bekannte: set[str] | None = None
    for pruefer in PRUEFER:
        data = results.get(pruefer) if isinstance(results, dict) else None
        if not isinstance(data, dict) or not isinstance(data.get("fehler"), list):
            z.fehlende_pruefer.append(pruefer)
            continue
        for eintrag in data["fehler"]:
            grund, ziffern = _pruefe_fund(eintrag, im_fall)
            if grund:
                # Ein Prüfer hat etwas beanstandet, das sich nicht lesen lässt: Die genannten Ziffern
                # gelten nicht als geprüft; nennt der Eintrag keine Ziffer des Falls, der ganze Fall nicht.
                betroffen = sorted(ziffern_im_text(eintrag) & im_fall)
                z.verworfen.append(
                    f"{pruefer}: {grund}" + (f" (betrifft {', '.join(betroffen)})" if betroffen else "")
                )
                for ziffer in betroffen or [PLATZ_FALL]:
                    z.offen(ziffer, f"Ein Fund von {pruefer} wurde verworfen: {grund}")
                continue
            art = eintrag["art"]
            # Form des Solls: ein Ausschluss ist ein Paar, jede andere Fehlerart ein Eintrag je Ziffer.
            teile = [ziffern] if art == "ausschluss" else [[ziffer] for ziffer in ziffern]
            for teil in teile:
                funde.append({"art": art, "ziffern": teil})
                quellen = z.quellen.setdefault((art, tuple(teil)), [])
                if pruefer not in quellen:
                    quellen.append(pruefer)
        _lies_nicht_pruefbar(pruefer, data, im_fall, z)
        if pruefer == EBM_PRUEFER:
            liste = data.get("bekannte_ziffern")
            bekannte = {c for c in liste if isinstance(c, str)} if isinstance(liste, list) else set()
    z.fehler = sortiere_fehler(funde)
    if bekannte is not None:
        beanstandet = {ziffer for eintrag in z.fehler for ziffer in eintrag["ziffern"]}
        for ziffer in sorted(im_fall - beanstandet - bekannte - z.offene_ziffern()):
            z.offen(ziffer, f"von {EBM_PRUEFER} weder als bekannt noch als unbekannt gemeldet")
    # Das eigene Lesen des Falls zählt auch dann, wenn kein Prüfschritt die Zeile gemeldet hat.
    z.nicht_pruefbar = eindeutig([*fall.nicht_pruefbar, *fall.diagnose_hinweise, *z.nicht_pruefbar])
    z.verworfen = z.verworfen[:MAX_VERWORFEN]
    return z


def korrekt_abrechenbar(fall: Abrechnung, z: Zusammenfuehrung) -> list[str]:
    """Regel aus dem Nachtrag B13 (Vertrag Phase 2), dazu die Vorsichtsregeln aus dem Modulkopf."""
    if z.fehlende_pruefer or z.fall_offen() or fall.fall_offen:
        return []
    beanstandet = {ziffer for eintrag in z.fehler for ziffer in eintrag["ziffern"]}
    return sorted(set(fall.alle_ziffern()) - beanstandet - z.offene_ziffern() - set(fall.offen))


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


def pruefe_vorschlag(text: str, art: str, ziffern: list[str], diagnosen: list[str]) -> str | None:
    """Grund, warum ein Vorschlagstext nicht verwendet wird, oder None. Der feste Text gilt immer. Ein
    anderer Text muss die Wortprüfung bestehen: nur die Ziffern des Funds, nur Diagnosecodes des Falls,
    keine Zahl, keine Entwarnung, keine andere Ziffer oder Diagnose, und er nennt eine erlaubte Handlung
    (Streichen, Zurückstellen, Rückfrage)."""
    if text == vorschlag_aus_code(art, ziffern):
        return None
    return pruefe_modelltext(
        text, ziffern=ziffern, icd=diagnosen, pflicht=ziffern, max_laenge=MAX_VORSCHLAG, handlung=True
    )


def beleg_aus_code(schluessel: Schluessel, z: Zusammenfuehrung, results: dict[str, Any]) -> str:
    """Quelle des Funds: die meldenden Prüfschritte, bei Alter und Geschlecht zusätzlich der Grund des Tools."""
    art, ziffern = schluessel
    text = "Fund des Prüfschritts " + ", ".join(z.quellen.get(schluessel, []))
    eigene = results.get("abr-alters-geschlecht") if isinstance(results, dict) else None
    if art in ("alter", "geschlecht") and isinstance(eigene, dict) and isinstance(eigene.get("belege"), list):
        for beleg in eigene["belege"]:
            if isinstance(beleg, dict) and beleg.get("art") == art and beleg.get("ziffer") == ziffern[0]:
                quelle = sicherer_grund(beleg.get("quelle"), ziffern, 80)
                text += f" ({quelle}: {sicherer_grund(beleg.get('grund'), ziffern)})"
                break
    return text[:500]


def _kennungen(ziffern: list[str]) -> str:
    return ", ".join(z if ist_ziffer(z) else "(ungültige Kennung)" for z in ziffern[:8])


def vorschlaege_bauen(
    antwort: Antwort | None, z: Zusammenfuehrung, results: dict[str, Any], diagnosen: list[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Je Fund genau ein Vorschlag. Texte des Modells gelten nur, wenn sie die Prüfung im Code bestehen."""
    verworfen: list[str] = []
    vorhandene = {(e["art"], tuple(e["ziffern"])) for e in z.fehler}
    texte: dict[Schluessel, str] = {}
    if antwort is None:
        verworfen.append("Modell lieferte keine gültige Ausgabe; Vorschläge aus den festen Texten")
    for eintrag in antwort.vorschlaege if antwort is not None else []:
        schluessel = (eintrag.art, tuple(sorted(set(eintrag.ziffern))))
        text = " ".join(eintrag.vorschlag.split())
        name = f"{eintrag.art} [{_kennungen(eintrag.ziffern)}]"
        if schluessel not in vorhandene:
            verworfen.append(f"Vorschlag des Modells ohne Fund: {name}")
        elif schluessel in texte:
            verworfen.append(f"Zweiter Vorschlag des Modells zum selben Fund: {name}")
        else:
            grund = pruefe_vorschlag(text, eintrag.art, list(schluessel[1]), diagnosen)
            if grund:
                verworfen.append(f"Vorschlag des Modells verworfen ({name}): {grund}")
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
        fall = lies_abrechnung(self.case(task).get("payload"))
        results = self.results(task)
        z = zusammenfuehren(results, fall)

        funde = [
            {**eintrag, "gemeldet_von": z.quellen[(eintrag["art"], tuple(eintrag["ziffern"]))]}
            for eintrag in z.fehler
        ]
        fakten = {
            "quartal": fall.quartal or None,
            "ziffern": fall.alle_ziffern(),
            "diagnosen": list(fall.diagnosen),
        }
        system, version = load_prompt(AGENT_NAME)
        try:
            antwort: Antwort | None = await self.ctx.llm.call(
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
        except LLMOutputError:  # keine gültige Ausgabe: Funde und feste Texte kommen ohnehin aus dem Code
            antwort = None
        vorschlaege, verworfen = vorschlaege_bauen(antwort, z, results, fall.diagnosen)
        abrechenbar = korrekt_abrechenbar(fall, z)
        data = {
            "fehler": z.fehler,
            "korrekt_abrechenbar": abrechenbar,
            "vorschlaege": vorschlaege,
            "pruefung_vollstaendig": not z.fehlende_pruefer and not z.nicht_pruefbar,
            "fehlende_pruefer": z.fehlende_pruefer,
            "nicht_pruefbar": z.nicht_pruefbar,
            "verworfen": (z.verworfen + verworfen)[:MAX_VERWORFEN],
        }
        note = f"{len(z.fehler)} Fund(e), {len(abrechenbar)} Ziffer(n) ohne Beanstandung"
        if z.fehlende_pruefer:
            note += f"; ohne Ergebnis von {len(z.fehlende_pruefer)} Prüfschritt(en)"
        if z.nicht_pruefbar:
            note += f"; {len(z.nicht_pruefbar)} Angabe(n) nicht prüfbar"
        return StepResult(data=data, note=note)


AGENT = AbrKorrekturVorschlag
