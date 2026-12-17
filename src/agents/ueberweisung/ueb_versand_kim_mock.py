"""ueb-versand-kim-mock (T42): „Versand“ der Überweisung. Immer ein Mock.

Dieser Agent öffnet keine Verbindung, schreibt keine Datei und ruft kein Modell. Er hält nur fest,
was eine Gegenstelle erhalten würde: eine Kennung, den Empfängerstandort und die NAMEN der Felder.
Feldinhalte, Pseudonym und Freitext stehen nie im Ergebnis. Deshalb kann `inhalt_felder` keine
personenbezogenen Daten enthalten: Jeder Eintrag stammt aus der Pflichtfeldliste der Wissensbasis.

Regeln:
- Empfänger und Fachrichtung kommen aus dem Ergebnis von `ueb-facharzt-matcher` und gelten nur,
  wenn die Lookup-Tools sie bestätigen. Was sie nicht kennen, wird verworfen (genannt wird der
  Feldname, nicht der Wert).
- Ohne bestätigten Empfänger oder ohne Überweisungsregel wird nichts „versendet“: `fail`. Das gilt
  auch, solange die Vorstufen Stubs sind. Es wird nicht überbrückt.
- `inhalt_felder` = Pflichtfelder der Fachrichtung laut `ueberweisungsregel`, soweit der Parser sie
  mit Inhalt geliefert hat. Mehr braucht die empfangende Stelle nach dem Regeltext nicht.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.agents.ueberweisung import _hilfen_b19 as h
from src.core.agent import Agent
from src.core.messages import StepResult, Task


class Versand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    versendet: bool
    mock: Literal[True]
    nachricht_id: str | None
    empfaenger_standort: str | None
    inhalt_felder: list[str]
    belege: list[str]
    verworfen: list[str]


class UebVersandKimMock(Agent):
    output_model = Versand

    async def handle(self, task: Task) -> StepResult:
        results = self.results(task)
        matcher = results.get(h.MATCHER)
        matcher = matcher if isinstance(matcher, dict) else {}
        belege: list[str] = []
        verworfen: list[str] = []

        fach = h.bestaetigte_fachrichtung(results)
        if fach is None:
            if matcher.get("fachrichtung_code") is not None:
                verworfen.append("fachrichtung_code")
            belege.append(f"{h.MATCHER}.fachrichtung_code: von fachrichtung_suchen nicht bestätigt")
        else:
            belege.append(f"fachrichtung_suchen({fach}): gefunden")

        standort = h.bestaetigter_standort(results, fach)
        if standort is None:
            if matcher.get("standort_code") is not None:
                verworfen.append("standort_code")
            belege.append(f"{h.MATCHER}.standort_code: von standort_suchen nicht bestätigt")
        else:
            belege.append(f"standort_suchen({fach}): {standort} in der Trefferliste")

        regel = h.regel(fach)
        if fach is not None:
            belege.append(f"ueberweisungsregel({fach}): {'gefunden' if regel else 'nicht gefunden'}")

        if standort is None or regel is None:
            grund = "kein bestätigter Empfängerstandort" if standort is None else "keine Überweisungsregel"
            return StepResult(
                outcome="fail",
                data={
                    "versendet": False,
                    "mock": True,
                    "nachricht_id": None,
                    "empfaenger_standort": None,
                    "inhalt_felder": [],
                    "belege": belege,
                    "verworfen": verworfen,
                },
                note=f"Kein Versand (Mock): {grund}",
            )

        parser = results.get(h.PARSER)
        felder = parser.get("felder") if isinstance(parser, dict) else None
        felder = felder if isinstance(felder, dict) else {}
        inhalt = [
            name
            for name in regel["pflichtfelder"]
            if isinstance(felder.get(name), str) and felder[name].strip()
        ]
        belege.append(
            f"{h.PARSER}.felder: {len(inhalt)} von {len(regel['pflichtfelder'])} Pflichtfeldern belegt"
        )
        return StepResult(
            data={
                "versendet": True,
                "mock": True,
                "nachricht_id": h.nachricht_id(task.case_id, task.step),
                "empfaenger_standort": standort,
                "inhalt_felder": inhalt,
                "belege": belege,
                "verworfen": verworfen,
            },
            note="Versand als Mock: Es hat keine Nachricht das System verlassen",
        )


AGENT = UebVersandKimMock
