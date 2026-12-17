"""abr-bericht: fasst die Prüfung eines Abrechnungsfalls als Bericht zusammen (T46).

Ablauf:
1. Grundlage ist das Ergebnis von `abr-korrektur-vorschlag` (Funde, abrechenbare Ziffern, Vorschläge).
   Fehlt es oder hat es nicht die erwartete Form, sagt der Bericht das (`grundlage_vollstaendig: false`)
   und zählt nur, was vorliegt.
2. Die Kennzahlen zählt der Code (`kennzahlen_zaehlen`): Zeilen der Abrechnung, Funde gesamt, Funde je
   Fehlerart. Das Modell wird nach keiner Zahl gefragt.
3. Der Bericht besteht aus einem festen Teil, den der Code aus den Ergebnissen baut (drei Gruppen: ohne
   Auffälligkeit abrechenbar, auffällig mit Grund, nicht prüfbar mit Grund), und einer kurzen
   Zusammenfassung, die das Modell formuliert (`llm.call`). Die Zusammenfassung wird im Code geprüft
   (`pruefe_zusammenfassung`); besteht sie nicht, gilt der feste Satz aus `zusammenfassung_aus_code`.

Der Bericht enthält Ziffern, Fehlerarten und Befunde, kein Pseudonym, kein Geburtsjahr und keinen
Freitext des Falls; das Modell bekommt diese Angaben gar nicht. Punktsummen rechnet der Bericht nicht.
Vereinfachter Beispielauszug, keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from src.agents.abrechnung._hilfen_b23 import (
    ARTEN,
    Fehler,
    Kennzahlen,
    fremde_icd,
    fremde_ziffern,
    leistungen,
    sortiere_fehler,
    zaehle_je_art,
    ziffern_des_falls,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "abr-bericht"
QUELLE = "abr-korrektur-vorschlag"
BLOCK = "pruefergebnis"
MAX_ZUSAMMENFASSUNG = 600
INSTRUCTION = (
    "Fasse das Prüfergebnis im Datenblock 'pruefergebnis' in zwei bis drei sachlichen Sätzen zusammen. "
    "Nenne nur Ziffern und Befunde, die dort stehen. Keine Personenangaben, keine neuen Zahlen, keine Bewertung."
)

_NAMENSHINWEIS = re.compile(r"\b(Herr|Herrn|Frau|Dr\.|Prof\.)(?=\s|$)")
_PSEUDONYM = re.compile(r"SYN-P-")
_JAHR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_ENTWARNUNG = re.compile(r"\bkeine(?:rlei)?\s+(?:auffälligkeit|fehler|beanstandung|fund)", re.IGNORECASE)


class Antwort(BaseModel):
    """Ausgabe des Modells: nur der Wortlaut der Zusammenfassung."""

    model_config = ConfigDict(extra="forbid")

    zusammenfassung: str


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bericht: str
    kennzahlen: Kennzahlen
    grundlage_vollstaendig: bool
    belege: list[str]
    verworfen: list[str]


def grundlage_lesen(results: dict[str, Any], ziffern_fall: list[str]) -> dict[str, Any]:
    """Liest das Ergebnis von `abr-korrektur-vorschlag` vorsichtig. Was nicht die erwartete Form hat, wird
    nicht übernommen und in `verworfen` genannt."""
    data = results.get(QUELLE) if isinstance(results, dict) else None
    grundlage: dict[str, Any] = {
        "vorhanden": isinstance(data, dict) and isinstance(data.get("fehler"), list),
        "fehler": [],
        "korrekt_abrechenbar": [],
        "vorschlaege": {},
        "nicht_pruefbar": [],
        "fehlende_pruefer": [],
        "verworfen": [],
    }
    if not grundlage["vorhanden"]:
        return grundlage
    im_fall = set(ziffern_fall)
    funde = []
    for eintrag in data["fehler"]:
        try:
            fund = Fehler.model_validate(eintrag)
        except ValidationError:
            grundlage["verworfen"].append("Fund ohne gültige Form übergangen")
            continue
        if not fund.ziffern or not set(fund.ziffern) <= im_fall:
            grundlage["verworfen"].append(f"Fund nennt Ziffern, die nicht im Fall stehen: {fund.art}")
            continue
        funde.append(fund.model_dump())
    grundlage["fehler"] = sortiere_fehler(funde)
    abrechenbar = data.get("korrekt_abrechenbar")
    if isinstance(abrechenbar, list):
        grundlage["korrekt_abrechenbar"] = sorted(
            {c for c in abrechenbar if isinstance(c, str) and c in im_fall}
        )
    for eintrag in data.get("vorschlaege") if isinstance(data.get("vorschlaege"), list) else []:
        if isinstance(eintrag, dict) and isinstance(eintrag.get("ziffern"), list):
            schluessel = (eintrag.get("art"), tuple(sorted(map(str, eintrag["ziffern"]))))
            grundlage["vorschlaege"][schluessel] = (
                str(eintrag.get("vorschlag", ""))[:500],
                str(eintrag.get("beleg", ""))[:500],
            )
    for eintrag in data.get("nicht_pruefbar") if isinstance(data.get("nicht_pruefbar"), list) else []:
        if isinstance(eintrag, dict) and eintrag.get("ziffer") in im_fall:
            grundlage["nicht_pruefbar"].append(
                {"ziffer": eintrag["ziffer"], "grund": str(eintrag.get("grund", ""))[:300]}
            )
    fehlende = data.get("fehlende_pruefer")
    if isinstance(fehlende, list):
        grundlage["fehlende_pruefer"] = [str(name)[:60] for name in fehlende]
    return grundlage


def kennzahlen_zaehlen(payload: dict[str, Any], fehler: list[dict[str, Any]]) -> dict[str, Any]:
    """Die Kennzahlen des Berichts. Einzige Stelle, an der gezählt wird."""
    return {"zeilen": len(leistungen(payload)), "fehler_gesamt": len(fehler), "je_art": zaehle_je_art(fehler)}


def fester_teil(quartal: Any, kennzahlen: dict[str, Any], grundlage: dict[str, Any]) -> tuple[str, list[str]]:
    """Der Teil des Berichts, den der Code aus den Ergebnissen baut. Gibt (Text, Belege) zurück."""
    je_art = ", ".join(f"{art}: {kennzahlen['je_art'][art]}" for art in ARTEN if kennzahlen["je_art"][art])
    zeilen = [
        f"Prüfbericht Abrechnung, Quartal {quartal if isinstance(quartal, str) else 'unbekannt'}. "
        "Vereinfachter Beispielauszug; Vorschläge, keine Änderung an der Abrechnung.",
        f"Kennzahlen: {kennzahlen['zeilen']} Zeile(n), {kennzahlen['fehler_gesamt']} Auffälligkeit(en)"
        + (f" ({je_art})." if je_art else "."),
    ]
    belege: list[str] = []
    abrechenbar = grundlage["korrekt_abrechenbar"]
    zeilen.append(
        "Ohne Auffälligkeit abrechenbar: " + (", ".join(abrechenbar) if abrechenbar else "keine Ziffer") + "."
    )
    if grundlage["fehler"]:
        zeilen.append("Auffällig:")
        for eintrag in grundlage["fehler"]:
            vorschlag, beleg = grundlage["vorschlaege"].get(
                (eintrag["art"], tuple(eintrag["ziffern"])), ("", "")
            )
            zeile = f"- {eintrag['art']}, Ziffer(n) {', '.join(eintrag['ziffern'])}"
            if vorschlag:
                zeile += f": {vorschlag}"
            if beleg:
                zeile += f" [Beleg: {beleg}]"
                belege.append(f"{eintrag['art']} {', '.join(eintrag['ziffern'])}: {beleg}"[:500])
            zeilen.append(zeile)
    else:
        zeilen.append("Auffällig: nichts gemeldet.")
    offen = [f"- Ziffer {e['ziffer']}: {e['grund']}" for e in grundlage["nicht_pruefbar"]]
    if not grundlage["vorhanden"]:
        offen.append(f"- Das Ergebnis von {QUELLE} liegt nicht vor; der Fall gilt als nicht geprüft.")
    if grundlage["fehlende_pruefer"]:
        offen.append(
            "- Ohne Ergebnis blieben die Prüfschritte: " + ", ".join(grundlage["fehlende_pruefer"]) + "."
        )
    zeilen.extend(["Nicht prüfbar:", *offen] if offen else ["Nicht prüfbar: nichts gemeldet."])
    return "\n".join(zeilen), belege


def zusammenfassung_aus_code(kennzahlen: dict[str, Any], grundlage: dict[str, Any]) -> str:
    """Fester Satz. Dient dem Mock und als Ersatz für eine unbrauchbare Zusammenfassung des Modells."""
    if not grundlage["vorhanden"] or grundlage["fehlende_pruefer"]:
        return (
            f"Die Prüfung ist unvollständig; gemeldet sind {kennzahlen['fehler_gesamt']} Auffälligkeit(en) "
            f"in {kennzahlen['zeilen']} Zeile(n). Ein Mensch entscheidet über das weitere Vorgehen."
        )
    if kennzahlen["fehler_gesamt"] == 0:
        return (
            f"Die Prüfung der {kennzahlen['zeilen']} Zeile(n) hat nichts beanstandet. "
            "Die Freigabe entscheidet ein Mensch."
        )
    return (
        f"Die Prüfung der {kennzahlen['zeilen']} Zeile(n) meldet {kennzahlen['fehler_gesamt']} Auffälligkeit(en). "
        "Zu jeder liegt ein Korrekturvorschlag vor; über die Vorschläge entscheidet ein Mensch."
    )


def pruefe_zusammenfassung(
    text: str, payload: dict[str, Any], kennzahlen: dict[str, Any], grundlage: dict[str, Any]
) -> str | None:
    """Grund, warum der Text des Modells nicht verwendet wird, oder None, wenn er passt. Grob und streng:
    im Zweifel gilt der feste Satz."""
    if not text:
        return "leer"
    if len(text) > MAX_ZUSAMMENFASSUNG:
        return "zu lang"
    if fremde_ziffern(text, ziffern_des_falls(payload)):
        return "nennt Ziffern, die nicht im Fall stehen"
    if fremde_icd(text, []):
        return "nennt Diagnosecodes"
    if _NAMENSHINWEIS.search(text) or _PSEUDONYM.search(text):
        return "enthält einen Hinweis auf eine Person"
    quartal = payload.get("quartal")
    erlaubte_jahre = {quartal[:4]} if isinstance(quartal, str) else set()
    if set(_JAHR.findall(text)) - erlaubte_jahre:
        return "nennt eine Jahreszahl außerhalb des Quartals"
    unvollstaendig = not grundlage["vorhanden"] or bool(grundlage["fehlende_pruefer"])
    if (
        kennzahlen["fehler_gesamt"] > 0 or unvollstaendig or grundlage["nicht_pruefbar"]
    ) and _ENTWARNUNG.search(text):
        return "behauptet einen Fall ohne Auffälligkeit, obwohl Funde oder Lücken gemeldet sind"
    return None


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Mock: der feste Satz aus den Angaben des Datenblocks."""
    daten = json.loads(req.case_data[BLOCK])
    grundlage = {"vorhanden": daten["grundlage_vorhanden"], "fehlende_pruefer": daten["fehlende_pruefer"]}
    return {"zusammenfassung": zusammenfassung_aus_code(daten["kennzahlen"], grundlage)}


class AbrBericht(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task)["payload"]
        grundlage = grundlage_lesen(self.results(task), ziffern_des_falls(payload))
        kennzahlen = kennzahlen_zaehlen(payload, grundlage["fehler"])
        teil, belege = fester_teil(payload.get("quartal"), kennzahlen, grundlage)

        daten = {
            "quartal": payload.get("quartal") if isinstance(payload.get("quartal"), str) else None,
            "kennzahlen": kennzahlen,
            "fehler": grundlage["fehler"],
            "korrekt_abrechenbar": grundlage["korrekt_abrechenbar"],
            "nicht_pruefbar": grundlage["nicht_pruefbar"],
            "fehlende_pruefer": grundlage["fehlende_pruefer"],
            "grundlage_vorhanden": grundlage["vorhanden"],
        }
        system, version = load_prompt(AGENT_NAME)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Antwort,
            prompt_version=version,
            case_data={BLOCK: json.dumps(daten, ensure_ascii=False, sort_keys=True)},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("abrechnung"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        verworfen = list(grundlage["verworfen"])
        text = " ".join(antwort.zusammenfassung.split())
        grund = pruefe_zusammenfassung(text, payload, kennzahlen, grundlage)
        if grund is not None:
            verworfen.append(f"Zusammenfassung des Modells verworfen: {grund}")
            text = zusammenfassung_aus_code(kennzahlen, grundlage)
        data = {
            "bericht": f"{teil}\nZusammenfassung: {text}",
            "kennzahlen": kennzahlen,
            "grundlage_vollstaendig": grundlage["vorhanden"] and not grundlage["fehlende_pruefer"],
            "belege": belege,
            "verworfen": verworfen[:50],
        }
        return StepResult(data=data, note=f"{kennzahlen['fehler_gesamt']} Auffälligkeit(en) im Bericht")


AGENT = AbrBericht
