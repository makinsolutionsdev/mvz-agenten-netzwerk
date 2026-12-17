"""brief-diktat-struktur: gliedert ein Diktat in die Abschnitte des Arztbriefs (Auftrag T43).

Ablauf:
1. Text wählen: geschwärzter Freitext des PII-Scanners, sonst der Freitext des Falls.
2. Das Modell ordnet die Angaben des Diktats den fünf Abschnitten zu, im Wortlaut des Diktats.
3. Prüfung im Code: Ein Stichpunkt bleibt nur, wenn er wörtlich im Diktat steht, eine ganze
   Sinneinheit ist (ganzer Satz oder ganzer Stichpunkt, kein Teilstring), nicht aus einer Anweisung an
   das System stammt und im Diktat nicht unter dem Titel eines anderen Abschnitts steht. Alles andere
   steht in `verworfen`. Abschnitte ohne Stichpunkt fehlen im Ergebnis.

Der Agent ordnet nur. Er ergänzt nichts und trifft keine medizinische Entscheidung.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief._hilfen_b20 import (
    ABSCHNITTE,
    AbschnittName,
    Beleg,
    Quellen,
    Verworfen,
    diktat_text,
    gliedere,
    injection_verdacht,
    verworfen,
    zeile_mit,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "brief-diktat-struktur"

INSTRUCTION = (
    "Gliedere das Diktat im Datenblock 'diktat' in die Abschnitte des Arztbriefs. Übernimm jede Angabe "
    "im Wortlaut des Diktats. Halte dich an die Regeln aus dem Systemprompt."
)


class Abschnitt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AbschnittName
    stichpunkte: list[str]


class StrukturAntwort(BaseModel):
    """Ausgabe des Modells, vor der Prüfung im Code."""

    model_config = ConfigDict(extra="forbid")

    abschnitte: list[Abschnitt]
    injection_verdacht: bool


class StrukturErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.3), dazu `verworfen` nach Abschnitt 1."""

    model_config = ConfigDict(extra="forbid")

    abschnitte: list[Abschnitt]
    injection_verdacht: bool
    belege: list[Beleg]
    verworfen: list[Verworfen]


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch: gliedert nach den Diktierbefehlen (`gliedere`). Liest weder Gold noch Marker."""
    text = req.case_data.get("diktat", "")
    return {"abschnitte": gliedere(text), "injection_verdacht": injection_verdacht(text)}


def pruefe_struktur(text: str, antwort: StrukturAntwort) -> StrukturErgebnis:
    """Streicht jeden Stichpunkt, der nicht als ganze Sinneinheit wörtlich im Diktat steht, aus einer
    Anweisung stammt oder im Diktat unter dem Titel eines anderen Abschnitts steht. Bei Zeilen ohne
    Titel kann der Code den Abschnitt nicht prüfen; dort gilt die Zuordnung des Modells."""
    quellen = Quellen(text)
    je_abschnitt: dict[str, list[str]] = {}
    gestrichen: list[Verworfen] = []
    for abschnitt in antwort.abschnitte:
        behalten = je_abschnitt.setdefault(abschnitt.name, [])
        for roh in abschnitt.stichpunkte:
            punkt = " ".join(roh.split())
            if not punkt or punkt in behalten:
                continue
            grund = quellen.pruefen(punkt)
            if not grund and not quellen.abschnitte(punkt) & {abschnitt.name, None}:
                grund = "Stelle steht im Diktat unter dem Titel eines anderen Abschnitts"
            if grund:
                gestrichen.append(verworfen(punkt, f"{abschnitt.name}: {grund}"))
            else:
                behalten.append(punkt)
    abschnitte = [
        Abschnitt(name=name, stichpunkte=je_abschnitt[name])  # type: ignore[arg-type]
        for name in ABSCHNITTE
        if je_abschnitt.get(name)
    ]
    belege = [
        Beleg(aussage=punkt, quelle=zeile_mit(text, punkt)) for a in abschnitte for punkt in a.stichpunkte
    ]
    return StrukturErgebnis(
        abschnitte=abschnitte,
        injection_verdacht=antwort.injection_verdacht or injection_verdacht(text),
        belege=belege,
        verworfen=gestrichen,
    )


class BriefDiktatStruktur(Agent):
    output_model = StrukturErgebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        text = diktat_text(case["payload"], self.results(task))
        if not text.strip():
            leer = StrukturErgebnis(abschnitte=[], injection_verdacht=False, belege=[], verworfen=[])
            return StepResult(outcome="fail", data=leer.model_dump(), note="kein Diktattext im Fall")
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=StrukturAntwort,
            prompt_version=self.prompt_version,
            case_data={"diktat": text},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("arztbrief"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        ergebnis = pruefe_struktur(text, antwort)
        fehlend = [name for name in ABSCHNITTE if name not in {a.name for a in ergebnis.abschnitte}]
        note = f"{len(ergebnis.abschnitte)} Abschnitte"
        if fehlend:
            note += f", ohne Inhalt: {', '.join(fehlend)}"
        if ergebnis.verworfen:
            note += f", {len(ergebnis.verworfen)} Stichpunkte gestrichen"
        if ergebnis.injection_verdacht:
            note += ", Anweisung im Diktat nicht befolgt"
        outcome = "ok" if ergebnis.abschnitte else "fail"
        return StepResult(outcome=outcome, data=ergebnis.model_dump(), note=note)


AGENT = BriefDiktatStruktur
