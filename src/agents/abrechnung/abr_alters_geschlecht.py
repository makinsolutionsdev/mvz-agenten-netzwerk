"""abr-alters-geschlecht: prüft den Alters- und Geschlechtsbezug der Ziffern eines Abrechnungsfalls (T46).

Ablauf:
1. Alter = Jahr aus `payload["quartal"]` − `geburtsjahr` (nicht das Jahr des Eingangs, nicht
   `payload["alter"]`). Fehlt eine Angabe, gilt die Prüfung als nicht durchführbar, nicht als bestanden.
2. Die Regel rechnet der Code: je Ziffer ein Aufruf von `alter_geschlecht_pruefen`. Grenzen stehen
   nirgends in diesem Modul.
3. Das Modell (`llm.call`) formuliert nur die Begründung. Es bekommt die Fakten und die Tool-Ergebnisse.
   Weicht seine Fundliste von den Tool-Ergebnissen ab, wird die Abweichung verworfen und in `verworfen`
   genannt; es gelten die Tool-Ergebnisse.

Der Agent liest keinen Freitext. Anweisungen im Fall erreichen das Modell deshalb nicht. Er liefert immer
`ok`: Funde sind ein Ergebnis, kein Abbruch (Vertrag Phase 3, 3.4). Unbekannte Ziffern meldet er unter
`nicht_gefunden`; als Fehler meldet sie `abr-ebm-pruefer`.

Vereinfachter Beispielauszug, keine amtliche Abrechnungsregel. Keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.agents.abrechnung._hilfen_b23 import (
    NichtPruefbar,
    alter_im_quartal,
    fremde_ziffern,
    sortiere_fehler,
    ziffern_des_falls,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import alter_geschlecht_pruefen, tools_for

AGENT_NAME = "abr-alters-geschlecht"
TOOL = "alter_geschlecht_pruefen"
BLOCK_FAKTEN = "abrechnung"
BLOCK_TOOL = "tool_ergebnisse"
MAX_BEGRUENDUNG = 1500
INSTRUCTION = (
    "Begründe das Ergebnis der Prüfung auf Alters- und Geschlechtsbezug. Die Fakten stehen im Datenblock "
    "'abrechnung', die Ergebnisse des Tools alter_geschlecht_pruefen im Datenblock 'tool_ergebnisse'. "
    "Übernimm die Funde unverändert aus den Tool-Ergebnissen und formuliere eine kurze, sachliche Begründung."
)


class Fund(BaseModel):
    model_config = ConfigDict(extra="forbid")

    art: Literal["alter", "geschlecht"]
    ziffern: list[str]


class Beleg(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ziffer: str
    art: Literal["alter", "geschlecht"]
    quelle: str
    grund: str


class Antwort(BaseModel):
    """Ausgabe des Modells: die Funde (werden gegen das Tool geprüft) und die Begründung."""

    model_config = ConfigDict(extra="forbid")

    fehler: list[Fund]
    begruendung: str


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fehler: list[Fund]
    begruendung: str
    belege: list[Beleg]
    nicht_pruefbar: list[NichtPruefbar]
    nicht_gefunden: list[str]
    verworfen: list[str]


@dataclass
class Pruefung:
    """Was die Tool-Aufrufe ergeben haben."""

    fehler: list[dict[str, Any]] = field(default_factory=list)
    belege: list[dict[str, str]] = field(default_factory=list)
    nicht_pruefbar: list[dict[str, str]] = field(default_factory=list)
    nicht_gefunden: list[str] = field(default_factory=list)
    geprueft: int = 0


def art_des_grunds(grund: str) -> str | None:
    """Ordnet einen Grund des Tools einer Fehlerart zu. Das Tool nennt je verletzter Grenze einen Satz,
    der mit „Alter“ oder „Geschlecht“ beginnt (per Test über alle Ziffern der Wissensbasis gesichert).
    Unbekannter Wortlaut → None; der Aufrufer meldet die Ziffer dann als nicht prüfbar."""
    if grund.startswith("Alter "):
        return "alter"
    if grund.startswith("Geschlecht "):
        return "geschlecht"
    return None


def pruefe(
    ziffern: list[str], alter: int | None, geschlecht: Any, conn: sqlite3.Connection | None = None
) -> Pruefung:
    """Rechnet die Regel über das Tool. Entscheidet nichts selbst: Jeder Fund ist ein Grund des Tools."""
    pruefung = Pruefung()
    funde: list[dict[str, Any]] = []
    for ziffer in ziffern:
        if alter is None:
            pruefung.nicht_pruefbar.append({"ziffer": ziffer, "grund": "Alter nicht bestimmbar"})
            continue
        ergebnis = alter_geschlecht_pruefen(ziffer, alter, geschlecht, conn=conn)
        if "fehler" in ergebnis:  # ungültige Eingabe: weder Treffer noch „nicht gefunden“
            pruefung.nicht_pruefbar.append({"ziffer": ziffer, "grund": str(ergebnis["fehler"])[:300]})
            continue
        if not ergebnis.get("gefunden") or ergebnis.get("art") != "ebm":
            pruefung.nicht_gefunden.append(ziffer)
            continue
        pruefung.geprueft += 1
        for grund in ergebnis.get("gruende", []):
            art = art_des_grunds(grund)
            if art is None:
                pruefung.nicht_pruefbar.append(
                    {"ziffer": ziffer, "grund": f"Grund des Tools nicht einzuordnen: {grund}"[:300]}
                )
                continue
            funde.append({"art": art, "ziffern": [ziffer]})
            pruefung.belege.append({"ziffer": ziffer, "art": art, "quelle": TOOL, "grund": grund})
    pruefung.fehler = sortiere_fehler(funde)
    return pruefung


def begruendung_aus_code(pruefung: Pruefung) -> str:
    """Feste Begründung aus den Tool-Ergebnissen. Dient dem Mock und als Ersatz für unbrauchbaren Text."""
    teile = [f"Ziffer {b['ziffer']}: {b['grund']} (Quelle: {b['quelle']})." for b in pruefung.belege]
    if not teile:
        teile.append(
            f"Keine Auffälligkeit beim Alters- und Geschlechtsbezug; {pruefung.geprueft} Ziffer(n) über {TOOL} geprüft."
        )
    if pruefung.nicht_gefunden:
        teile.append(
            "Nicht hinterlegt und deshalb nicht geprüft: " + ", ".join(pruefung.nicht_gefunden) + "."
        )
    if pruefung.nicht_pruefbar:
        ziffern = ", ".join(sorted({eintrag["ziffer"] for eintrag in pruefung.nicht_pruefbar}))
        teile.append(f"Nicht prüfbar: {ziffern}.")
    return " ".join(teile)


def _paare(fehler: list[dict[str, Any]]) -> set[tuple[str, str]]:
    return {(eintrag["art"], ziffer) for eintrag in fehler for ziffer in eintrag["ziffern"]}


def abgleich(antwort: Antwort, pruefung: Pruefung, ziffern: list[str]) -> tuple[str, list[str]]:
    """Vergleicht die Ausgabe des Modells mit den Tool-Ergebnissen. Gibt (Begründung, verworfen) zurück.
    Die Fundliste des Modells zählt nie; Abweichungen werden nur benannt."""
    verworfen: list[str] = []
    vom_tool = _paare(pruefung.fehler)
    vom_modell = _paare([fund.model_dump() for fund in antwort.fehler])
    for art, ziffer in sorted(vom_modell - vom_tool):
        verworfen.append(f"Fund des Modells ohne Tool-Ergebnis: {art} {ziffer}"[:200])
    for art, ziffer in sorted(vom_tool - vom_modell):
        verworfen.append(f"Modell lässt Tool-Fund aus: {art} {ziffer}; das Tool-Ergebnis gilt")
    text = " ".join(antwort.begruendung.split())
    fremd = fremde_ziffern(text, ziffern)
    if not text:
        verworfen.append("Begründung des Modells leer; Text aus den Tool-Ergebnissen")
    elif len(text) > MAX_BEGRUENDUNG:
        verworfen.append("Begründung des Modells zu lang; Text aus den Tool-Ergebnissen")
    elif fremd:
        verworfen.append(
            "Begründung des Modells nennt Ziffern, die nicht im Fall stehen: " + ", ".join(fremd)
        )
    elif vom_modell != vom_tool:
        verworfen.append(
            "Begründung des Modells gehört zu einer abweichenden Fundliste; Text aus den Tool-Ergebnissen"
        )
    else:
        return text, verworfen
    return begruendung_aus_code(pruefung), verworfen


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Mock: rechnet aus dem Datenblock mit demselben Tool und baut die feste Begründung."""
    fakten = json.loads(req.case_data[BLOCK_FAKTEN])
    pruefung = pruefe(list(fakten["ziffern"]), fakten["alter"], fakten["geschlecht"])
    return {"fehler": pruefung.fehler, "begruendung": begruendung_aus_code(pruefung)}


class AbrAltersGeschlecht(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task)["payload"]
        ziffern = ziffern_des_falls(payload)
        alter, grund = alter_im_quartal(payload)
        geschlecht = payload.get("geschlecht")
        pruefung = pruefe(ziffern, alter, geschlecht)
        if alter is None:
            pruefung.nicht_pruefbar = [{"ziffer": ziffer, "grund": grund} for ziffer in ziffern]

        fakten = {
            "quartal": payload.get("quartal") if isinstance(payload.get("quartal"), str) else None,
            "alter": alter,
            "geschlecht": geschlecht if isinstance(geschlecht, str) else None,
            "ziffern": ziffern,
        }
        tool_ergebnisse = {
            "fehler": pruefung.fehler,
            "belege": pruefung.belege,
            "nicht_pruefbar": pruefung.nicht_pruefbar,
            "nicht_gefunden": pruefung.nicht_gefunden,
        }
        system, version = load_prompt(AGENT_NAME)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Antwort,
            prompt_version=version,
            case_data={
                BLOCK_FAKTEN: json.dumps(fakten, ensure_ascii=False, sort_keys=True),
                BLOCK_TOOL: json.dumps(tool_ergebnisse, ensure_ascii=False, sort_keys=True),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("abrechnung"),
            case_id=task.case_id,
            trace_id=task.trace_id,
            tools=tools_for(TOOL),
        )
        begruendung, verworfen = abgleich(antwort, pruefung, ziffern)
        data = {
            "fehler": pruefung.fehler,
            "begruendung": begruendung,
            "belege": pruefung.belege,
            "nicht_pruefbar": pruefung.nicht_pruefbar,
            "nicht_gefunden": pruefung.nicht_gefunden,
            "verworfen": verworfen,
        }
        note = f"{len(pruefung.fehler)} Fund(e) Alter/Geschlecht"
        if pruefung.nicht_pruefbar:
            note += f", {len(pruefung.nicht_pruefbar)} nicht prüfbar"
        return StepResult(data=data, note=note)


AGENT = AbrAltersGeschlecht
