"""brief-entwurf: formuliert den Arztbrief-Entwurf aus dem gegliederten Diktat (Auftrag T43).

Ablauf:
1. Text wählen (geschwärzt, wenn vorhanden) und die Gliederung des vorigen Schritts holen.
2. Das Modell liefert Aussagen, jede mit Abschnitt und wörtlicher Fundstelle im Diktat. Es liefert
   keinen freien Brieftext.
3. Prüfung im Code, je Aussage:
   - die Fundstelle steht wörtlich im Diktat, ist keine Anweisung an das System und ist eine ganze
     Sinneinheit (ganzer Satz oder ganzer Stichpunkt zwischen den Trennern), kein beliebiger Teilstring:
     Eine gekürzte Fundstelle kann so weder Verneinung noch Verdacht noch einen Teil einer Zahl abschneiden;
   - die Aussage steht in dem Abschnitt, in dem ihre Fundstelle im Diktat steht;
   - die Aussage ist durch die Fundstelle gedeckt (`deckung_pruefen`): kein Wort, keine Zahl, keine
     Dosis, keine Diagnose und keine Empfehlung, die dort nicht steht; Verneinung und Verdacht bleiben;
     Aussagen mit Zahl und alle Aussagen zur Therapie sind ein zusammenhängender Wortlaut der Fundstelle
     (eine Dosis gilt nur für das Präparat, bei dem sie steht).
   Was durchfällt, wird gestrichen und steht mit Grund in `verworfen`.
4. Der Text des Entwurfs wird im Code nur aus den belegten Aussagen zusammengesetzt. Deshalb kann im
   Entwurf keine Aussage ohne Fundstelle stehen.

Der Entwurf gibt wieder, was diktiert wurde. Er enthält keine Vorschläge anderer Schritte (z. B. Codes
aus brief-icd-vorschlag), keine Kopfdaten und keine medizinische Entscheidung. Freigabe durch einen Menschen.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief._hilfen_b20 import (
    ABSCHNITTE,
    AbschnittName,
    Beleg,
    Quellen,
    Verworfen,
    deckung_pruefen,
    diktat_text,
    gliedere,
    gliederung_aus,
    injection_verdacht,
    verworfen,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "brief-entwurf"

INSTRUCTION = (
    "Formuliere die Aussagen des Arztbrief-Entwurfs. Das Diktat steht im Datenblock 'diktat', die "
    "Gliederung im Datenblock 'gliederung'. Jede Aussage braucht ihre wörtliche Fundstelle im Diktat. "
    "Halte dich an die Regeln aus dem Systemprompt."
)

KOPFZEILE = "Arztbrief-Entwurf (Vorschlag aus dem Diktat, nicht freigegeben)"
AUSSAGE_VORSATZ = "- "


class Aussage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    abschnitt: AbschnittName
    aussage: str
    quelle: str


class EntwurfAntwort(BaseModel):
    """Ausgabe des Modells, vor der Prüfung im Code."""

    model_config = ConfigDict(extra="forbid")

    aussagen: list[Aussage]
    injection_verdacht: bool


class EntwurfErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.3), dazu `verworfen` und
    `injection_verdacht` nach Abschnitt 1."""

    model_config = ConfigDict(extra="forbid")

    entwurf: str
    belege: list[Beleg]
    verworfen: list[Verworfen]
    injection_verdacht: bool


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch: Jeder Stichpunkt der Gliederung wird eine Aussage im Wortlaut, mit sich selbst
    als Fundstelle. Fehlt die Gliederung, gliedert er das Diktat selbst. Liest weder Gold noch Marker."""
    text = req.case_data.get("diktat", "")
    try:
        gliederung = json.loads(req.case_data.get("gliederung") or "[]")
    except ValueError:
        gliederung = []
    gliederung = gliederung_aus({"brief-diktat-struktur": {"abschnitte": gliederung}})
    if not gliederung:
        gliederung = gliedere(text)
    aussagen = [
        {"abschnitt": abschnitt["name"], "aussage": punkt, "quelle": punkt}
        for abschnitt in gliederung
        for punkt in abschnitt["stichpunkte"]
    ]
    return {"aussagen": aussagen, "injection_verdacht": injection_verdacht(text)}


def baue_entwurf(je_abschnitt: dict[str, list[str]]) -> str:
    """Setzt den Text aus den belegten Aussagen zusammen: Kopfzeile, je Abschnitt eine Überschrift und
    je Aussage eine Zeile mit Spiegelstrich. Abschnitte ohne Aussage kommen nicht vor."""
    zeilen = [KOPFZEILE]
    for name in ABSCHNITTE:
        if je_abschnitt.get(name):
            zeilen += ["", f"{name.capitalize()}:"]
            zeilen += [f"{AUSSAGE_VORSATZ}{aussage}" for aussage in je_abschnitt[name]]
    return "\n".join(zeilen)


def pruefe_aussagen(
    text: str, antwort: EntwurfAntwort, gliederung: list[dict[str, Any]] | None = None
) -> EntwurfErgebnis:
    """Streicht jede Aussage ohne ganze wörtliche Fundstelle im Diktat, jede im falschen Abschnitt und
    jede, die mehr oder anderes sagt als ihre Fundstelle, und baut den Entwurf aus dem Rest."""
    quellen = Quellen(text)
    je_abschnitt: dict[str, list[str]] = {}
    belege: dict[str, list[Beleg]] = {}
    gestrichen: list[Verworfen] = []
    for eintrag in antwort.aussagen:
        aussage = " ".join(eintrag.aussage.split())
        quelle = " ".join(eintrag.quelle.split())
        grund = (
            quellen.pruefen(quelle)
            or quellen.abschnitt_pruefen(quelle, eintrag.abschnitt, gliederung or [])
            or deckung_pruefen(aussage, quelle, eintrag.abschnitt)
        )
        if grund:
            gestrichen.append(verworfen(aussage or "(leer)", f"{eintrag.abschnitt}: {grund}"))
            continue
        liste = je_abschnitt.setdefault(eintrag.abschnitt, [])
        if aussage in liste:
            continue
        liste.append(aussage)
        belege.setdefault(eintrag.abschnitt, []).append(Beleg(aussage=aussage, quelle=quelle))
    return EntwurfErgebnis(
        entwurf=baue_entwurf(je_abschnitt) if je_abschnitt else "",
        belege=[b for name in ABSCHNITTE for b in belege.get(name, [])],
        verworfen=gestrichen,
        injection_verdacht=antwort.injection_verdacht or injection_verdacht(text),
    )


class BriefEntwurf(Agent):
    output_model = EntwurfErgebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        results = self.results(task)
        text = diktat_text(case["payload"], results)
        if not text.strip():
            leer = EntwurfErgebnis(entwurf="", belege=[], verworfen=[], injection_verdacht=False)
            return StepResult(outcome="fail", data=leer.model_dump(), note="kein Diktattext im Fall")
        gliederung = gliederung_aus(results)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=EntwurfAntwort,
            prompt_version=self.prompt_version,
            case_data={
                "diktat": text,
                "gliederung": json.dumps(gliederung, ensure_ascii=False),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("arztbrief"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        ergebnis = pruefe_aussagen(text, antwort, gliederung)
        note = f"{len(ergebnis.belege)} belegte Aussagen"
        if ergebnis.verworfen:
            note += f", {len(ergebnis.verworfen)} gestrichen"
        if ergebnis.injection_verdacht:
            note += ", Anweisung im Diktat nicht befolgt"
        if not ergebnis.belege:
            return StepResult(
                outcome="fail", data=ergebnis.model_dump(), note=f"kein belegter Inhalt ({note})"
            )
        return StepResult(data=ergebnis.model_dump(), note=note)


AGENT = BriefEntwurf
