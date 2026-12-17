"""abr-alters-geschlecht: prüft den Alters- und Geschlechtsbezug der Ziffern eines Abrechnungsfalls (T46).

Ablauf:
1. Gelesen wird der Fall über `lies_abrechnung` (`_hilfen.py`), wie bei allen Prüfern. Alter = Jahr aus
   `payload["quartal"]` − `geburtsjahr` (nicht das Jahr des Eingangs, nicht `payload["alter"]`). Fehlt eine
   Angabe, ist das Alter negativ oder liegt es über 120 Jahren, gilt die Prüfung als nicht durchführbar,
   nicht als bestanden. Dasselbe gilt für ein Geschlecht außerhalb der Wertemenge der Wissensbasis.
2. Die Regel rechnet der Code: je Ziffer ein Aufruf von `alter_geschlecht_pruefen`. Grenzen stehen
   nirgends in diesem Modul. Geprüft wird jede Ziffer in gültiger Form, auch aus Zeilen, die sonst nicht
   prüfbar sind (der Bezug zu Alter und Geschlecht hängt nicht am Datum).
3. Das Modell (`llm.call`) formuliert nur die Begründung. Weicht seine Fundliste von den Tool-Ergebnissen
   ab oder besteht sein Text die Prüfung im Code nicht (`pruefe_modelltext`), gilt der feste Satz und
   `verworfen` nennt den Grund. Liefert das Modell keine gültige Ausgabe, gilt ebenfalls der feste Satz;
   der Schritt scheitert daran nicht.

Der Modellaufruf enthält das Alter, das Geschlecht und die Ziffern, aber nicht das Quartal: Aus Alter und
Quartal zusammen ließe sich das Geburtsjahr ausrechnen, und zum Formulieren braucht das Modell das Quartal
nicht (die Gründe des Tools nennen das Alter ohnehin). Der Agent liest keinen Freitext. Er liefert immer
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

from src.agents.abrechnung._hilfen import (
    MAX_BEGRUENDUNG,
    NichtPruefbar,
    eindeutig,
    lies_abrechnung,
    pruefe_modelltext,
    sortiere_fehler,
    zahlen_in,
)
from src.core.agent import Agent
from src.core.llm import LLMOutputError, LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import alter_geschlecht_pruefen, tools_for

AGENT_NAME = "abr-alters-geschlecht"
TOOL = "alter_geschlecht_pruefen"
BLOCK_FAKTEN = "abrechnung"
BLOCK_TOOL = "tool_ergebnisse"
GRUND_ALTER = "Alter nicht bestimmbar"
GRUND_GESCHLECHT = "Geschlecht fehlt oder gehört nicht zur Wertemenge der Wissensbasis"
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
    ziffern: list[str],
    alter: int | None,
    geschlecht: Any,
    conn: sqlite3.Connection | None = None,
    alter_grund: str = "",
) -> Pruefung:
    """Rechnet die Regel über das Tool. Entscheidet nichts selbst: Jeder Fund ist ein Grund des Tools.
    Ohne Alter oder ohne Geschlecht aus der Wertemenge ist jede Ziffer nicht prüfbar."""
    pruefung = Pruefung()
    funde: list[dict[str, Any]] = []
    for ziffer in ziffern:
        if alter is None:
            pruefung.nicht_pruefbar.append({"ziffer": ziffer, "grund": alter_grund or GRUND_ALTER})
            continue
        if not geschlecht:
            pruefung.nicht_pruefbar.append({"ziffer": ziffer, "grund": GRUND_GESCHLECHT})
            continue
        ergebnis = alter_geschlecht_pruefen(ziffer, alter, geschlecht, conn=conn)
        if "fehler" in ergebnis:  # ungültige Eingabe: weder Treffer noch „nicht gefunden“
            pruefung.nicht_pruefbar.append(
                {"ziffer": ziffer, "grund": f"{TOOL} hat die Eingabe nicht angenommen; nicht geprüft"}
            )
            continue
        if not ergebnis.get("gefunden") or ergebnis.get("art") != "ebm":
            pruefung.nicht_gefunden.append(ziffer)
            continue
        pruefung.geprueft += 1
        for grund in ergebnis.get("gruende", []):
            art = art_des_grunds(grund)
            if art is None:
                pruefung.nicht_pruefbar.append(
                    {"ziffer": ziffer, "grund": "Grund des Tools nicht einzuordnen"}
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
            f"Kein Fund beim Alters- und Geschlechtsbezug; {pruefung.geprueft} Ziffer(n) über {TOOL} geprüft."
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


def abgleich(antwort: Antwort | None, pruefung: Pruefung, ziffern: list[str]) -> tuple[str, list[str]]:
    """Vergleicht die Ausgabe des Modells mit den Tool-Ergebnissen. Gibt (Begründung, verworfen) zurück.
    Die Fundliste des Modells zählt nie; Abweichungen werden nur benannt. Ohne Fund gibt es nichts zu
    begründen: Dann gilt immer der feste Satz."""
    ersatz = begruendung_aus_code(pruefung)
    if antwort is None:
        return ersatz, ["Modell lieferte keine gültige Ausgabe; Begründung aus den Tool-Ergebnissen"]
    verworfen: list[str] = []
    vom_tool = _paare(pruefung.fehler)
    vom_modell = _paare([fund.model_dump() for fund in antwort.fehler])
    for art, ziffer in sorted(vom_modell - vom_tool):
        kennung = ziffer if ziffer in ziffern else "(ungültige Kennung)"
        verworfen.append(f"Fund des Modells ohne Tool-Ergebnis: {art} {kennung}")
    for art, ziffer in sorted(vom_tool - vom_modell):
        verworfen.append(f"Modell lässt Tool-Fund aus: {art} {ziffer}; das Tool-Ergebnis gilt")
    text = " ".join(antwort.begruendung.split())
    if vom_modell != vom_tool:
        verworfen.append(
            "Begründung des Modells gehört zu einer abweichenden Fundliste; Text aus den Tool-Ergebnissen"
        )
    elif text != ersatz:
        if not vom_tool:
            verworfen.append("Begründung des Modells nicht übernommen: ohne Fund gilt der feste Satz")
        else:
            grund = pruefe_modelltext(
                text,
                ziffern=ziffern,
                zahlen=zahlen_in(ersatz),
                pflicht=sorted({ziffer for _art, ziffer in vom_tool}),
                max_laenge=MAX_BEGRUENDUNG,
            )
            if grund:
                verworfen.append(f"Begründung des Modells verworfen: {grund}")
    if verworfen:
        return ersatz, verworfen
    return text, []


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Mock: rechnet aus dem Datenblock mit demselben Tool und baut die feste Begründung."""
    fakten = json.loads(req.case_data[BLOCK_FAKTEN])
    pruefung = pruefe(
        list(fakten["ziffern"]),
        fakten["alter"],
        fakten["geschlecht"] or "",
        alter_grund=fakten.get("alter_grund") or "",
    )
    return {"fehler": pruefung.fehler, "begruendung": begruendung_aus_code(pruefung)}


class AbrAltersGeschlecht(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        fall = lies_abrechnung(self.case(task).get("payload"))
        ziffern = fall.alle_ziffern()
        pruefung = pruefe(ziffern, fall.alter, fall.geschlecht, alter_grund=fall.alter_grund)

        # Ohne Quartal: Alter und Quartal zusammen ergäben das Geburtsjahr (Modulkopf).
        fakten = {
            "alter": fall.alter,
            "alter_grund": fall.alter_grund,
            "geschlecht": fall.geschlecht or None,
            "ziffern": ziffern,
        }
        tool_ergebnisse = {
            "fehler": pruefung.fehler,
            "belege": pruefung.belege,
            "nicht_pruefbar": pruefung.nicht_pruefbar,
            "nicht_gefunden": pruefung.nicht_gefunden,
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
                    BLOCK_FAKTEN: json.dumps(fakten, ensure_ascii=False, sort_keys=True),
                    BLOCK_TOOL: json.dumps(tool_ergebnisse, ensure_ascii=False, sort_keys=True),
                },
                tier=self.spec.tier or "worker",
                knowledge=regeln.load("abrechnung"),
                case_id=task.case_id,
                trace_id=task.trace_id,
                tools=tools_for(TOOL),
            )
        except LLMOutputError:  # keine gültige Ausgabe: Das Ergebnis folgt ohnehin aus dem Tool
            antwort = None
        begruendung, verworfen = abgleich(antwort, pruefung, ziffern)
        offen = eindeutig([*fall.nicht_pruefbar, *pruefung.nicht_pruefbar])
        data = {
            "fehler": pruefung.fehler,
            "begruendung": begruendung,
            "belege": pruefung.belege,
            "nicht_pruefbar": offen,
            "nicht_gefunden": pruefung.nicht_gefunden,
            "verworfen": verworfen,
        }
        note = f"{len(pruefung.fehler)} Fund(e) Alter/Geschlecht"
        if offen:
            note += f", {len(offen)} nicht prüfbar"
        return StepResult(data=data, note=note)


AGENT = AbrAltersGeschlecht
