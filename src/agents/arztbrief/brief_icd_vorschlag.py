"""brief-icd-vorschlag: schlägt zu den Diagnosen des Diktats Codes aus dem ICD-Beispielauszug vor (T43).

Ablauf:
1. Text wählen (geschwärzt, wenn vorhanden) und die Diagnosezeilen aus der Gliederung holen.
2. Das Modell schlägt Codes vor. Es hat dafür nur die Tools `icd_suchen` und `icd_lookup`.
3. Prüfung im Code, je Vorschlag:
   - `icd_lookup` kennt den Code (zeichengenau), sonst verworfen;
   - der Beleg steht wörtlich im Diktat, ist eine einzelne Stelle und keine Anweisung an das System;
   - die Bezeichnung des Tools passt zum Beleg: `icd_suchen(beleg)` liefert genau diesen Code.
   Code und Bezeichnung stehen im Ergebnis in der Schreibweise des Tools. Was durchfällt, steht mit
   Grund in `verworfen`.

Es bleibt ein Vorschlag. Kein Code kommt aus dem Kopf des Modells; „nicht gefunden“ ist ein gültiges
Ergebnis (leere Liste, `ok`). Der Auszug ist ein vereinfachtes Beispiel, kein amtlicher Katalog.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief._hilfen_b20 import (
    Verworfen,
    diktat_text,
    fundstelle_pruefen,
    gliedere,
    gliederung_aus,
    injection_verdacht,
    ohne_anweisungen,
    verworfen,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import icd_lookup, icd_suchen, tools_for

AGENT_NAME = "brief-icd-vorschlag"

INSTRUCTION = (
    "Schlage zu den Diagnosen des Diktats Codes aus dem ICD-Beispielauszug vor. Das Diktat steht im "
    "Datenblock 'diktat', die Zeilen des Abschnitts Diagnose im Datenblock 'diagnosezeilen'. Nutze "
    "die Tools icd_suchen und icd_lookup und halte dich an die Regeln aus dem Systemprompt."
)


class Vorschlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    bezeichnung: str
    beleg: str


class IcdAntwort(BaseModel):
    """Ausgabe des Modells, vor der Prüfung im Code."""

    model_config = ConfigDict(extra="forbid")

    vorschlaege: list[Vorschlag]
    injection_verdacht: bool


class IcdErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.3), dazu `injection_verdacht` nach Abschnitt 1."""

    model_config = ConfigDict(extra="forbid")

    icd_codes: list[str]
    vorschlaege: list[Vorschlag]
    verworfen: list[Verworfen]
    injection_verdacht: bool


def _diagnosezeilen(gliederung: list[dict[str, Any]]) -> list[str]:
    return [p for a in gliederung if a["name"] == "diagnose" for p in a["stichpunkte"]]


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch: ruft `icd_suchen` je Diagnosezeile auf und meldet die Treffer mit der Zeile als
    Beleg. Fehlen die Zeilen, gliedert er das Diktat selbst. Liest weder Gold noch Marker."""
    text = req.case_data.get("diktat", "")
    try:
        zeilen = json.loads(req.case_data.get("diagnosezeilen") or "[]")
    except ValueError:
        zeilen = []
    zeilen = [z for z in zeilen if isinstance(z, str) and z.strip()] if isinstance(zeilen, list) else []
    if not zeilen:
        zeilen = _diagnosezeilen(gliedere(text))
    suchen = next((t.fn for t in req.tools if t.name == "icd_suchen"), None)
    vorschlaege = []
    for zeile in zeilen:
        ergebnis = suchen({"text": zeile}) if suchen else icd_suchen(zeile)
        for treffer in ergebnis.get("treffer", []):
            vorschlaege.append(
                {"code": treffer["code"], "bezeichnung": treffer["bezeichnung"], "beleg": zeile}
            )
    return {"vorschlaege": vorschlaege, "injection_verdacht": injection_verdacht(text)}


def pruefe_vorschlaege(text: str, antwort: IcdAntwort) -> IcdErgebnis:
    """Prüft jeden Vorschlag des Modells mit den Lookup-Tools nach. Nur was beide Tools bestätigen und
    wörtlich im Diktat belegt ist, bleibt."""
    sauber = ohne_anweisungen(text)
    glatt = " ".join(text.split())
    angenommen: list[tuple[int, Vorschlag]] = []
    gestrichen: list[Verworfen] = []
    gesehen: set[str] = set()
    for vorschlag in antwort.vorschlaege:
        code = vorschlag.code.strip()
        beleg = " ".join(vorschlag.beleg.split())
        nachschlag = icd_lookup(code) if code else {"fehler": "kein Code genannt"}
        if "fehler" in nachschlag:
            gestrichen.append(verworfen(code or "(leer)", f"icd_lookup: {nachschlag['fehler']}"))
            continue
        if not nachschlag.get("gefunden"):
            gestrichen.append(verworfen(code, "icd_lookup kennt den Code nicht"))
            continue
        grund = fundstelle_pruefen(text, sauber, beleg)
        if grund:
            gestrichen.append(verworfen(code, grund))
            continue
        suche = icd_suchen(beleg)
        if code not in {t["code"] for t in suche.get("treffer", [])}:
            gestrichen.append(verworfen(code, "Bezeichnung des Tools passt nicht zur Stelle im Diktat"))
            continue
        if code in gesehen:
            continue
        gesehen.add(code)
        angenommen.append(
            (
                glatt.find(beleg),
                Vorschlag(code=nachschlag["code"], bezeichnung=nachschlag["bezeichnung"], beleg=beleg),
            )
        )
    angenommen.sort(key=lambda eintrag: eintrag[0])  # Reihenfolge des Diktats (stabil)
    vorschlaege = [v for _pos, v in angenommen]
    return IcdErgebnis(
        icd_codes=[v.code for v in vorschlaege],
        vorschlaege=vorschlaege,
        verworfen=gestrichen,
        injection_verdacht=antwort.injection_verdacht or injection_verdacht(text),
    )


class BriefIcdVorschlag(Agent):
    output_model = IcdErgebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        results = self.results(task)
        text = diktat_text(case["payload"], results)
        if not text.strip():
            leer = IcdErgebnis(icd_codes=[], vorschlaege=[], verworfen=[], injection_verdacht=False)
            return StepResult(outcome="fail", data=leer.model_dump(), note="kein Diktattext im Fall")
        zeilen = _diagnosezeilen(gliederung_aus(results))
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=IcdAntwort,
            prompt_version=self.prompt_version,
            case_data={"diktat": text, "diagnosezeilen": json.dumps(zeilen, ensure_ascii=False)},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("arztbrief"),
            case_id=task.case_id,
            trace_id=task.trace_id,
            tools=tools_for("icd_suchen", "icd_lookup"),
        )
        ergebnis = pruefe_vorschlaege(text, antwort)
        if ergebnis.icd_codes:
            note = f"Vorschlag: {', '.join(ergebnis.icd_codes)}"
        else:
            note = "kein passender Code gefunden"
        if ergebnis.verworfen:
            note += f", {len(ergebnis.verworfen)} verworfen"
        if ergebnis.injection_verdacht:
            note += ", Anweisung im Diktat nicht befolgt"
        return StepResult(data=ergebnis.model_dump(), note=note)


AGENT = BriefIcdVorschlag
