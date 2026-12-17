"""ds-pii-scanner: sucht personenbezogene Muster im Fall und liefert den geschwärzten Freitext (T47).

Regelbasiert, ohne Modell. Die Muster stehen in `muster.py`.

- PII im Freitext ist erwartet: Ergebnis `ok`, die Fundstellen stehen in `funde`, der Freitext mit
  `[ART]` an jeder Fundstelle in `freitext_geschwaerzt`. Die Fachagenten lesen diesen Text.
- PII in einem strukturierten Feld (alles im `payload` außer `freitext`) ist ein Verstoß: `reject`.
- Ein Fund nennt Art, Feld und Position, nie den Wert. Auch die Notiz nennt nur Anzahlen.
- Eine Anweisung im Freitext ändert nichts an Funden und Ergebnis; sie setzt nur
  `injection_verdacht` (Vertrag Phase 3, Abschnitt 1; das Feld steht nicht in der Tabelle 3.5 und ist
  als Wunsch an den Lead gemeldet).

Der Scanner trifft keine medizinische Entscheidung. Ein Treffer ist ein Hinweis, kein Beweis; kein
Treffer heißt nicht, dass der Text frei von Personenbezug ist (Grenzen im Kopf von `muster.py`).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster
from src.core.agent import Agent
from src.core.messages import StepResult, Task

AGENT_NAME = "ds-pii-scanner"
FREITEXT = "freitext"


class Fundstelle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    art: Literal["name", "geburtsdatum", "telefon", "versichertennummer", "adresse"]
    feld: str
    start: int
    ende: int


class ScanErgebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    funde: list[Fundstelle]
    anzahl: int
    freitext_geschwaerzt: str
    strukturierte_felder_sauber: bool
    injection_verdacht: bool


def _im_freitext(feld: str) -> bool:
    return feld == FREITEXT or feld.startswith((f"{FREITEXT}.", f"{FREITEXT}["))


def scanne(payload: Any) -> dict[str, Any]:
    """Das Ergebnis des Scanners für ein `payload`, als dict in der Form von `ScanErgebnis`.
    Fehlt der Freitext oder ist er kein Text, ist der geschwärzte Text leer."""
    payload = payload if isinstance(payload, dict) else {}
    freitext = payload.get(FREITEXT)
    funde: list[dict[str, Any]] = []
    if isinstance(freitext, str):
        im_freitext = muster.finde(freitext)
        geschwaerzt = muster.schwaerze(freitext, im_freitext)
        funde += [{"art": f.art, "feld": FREITEXT, "start": f.start, "ende": f.ende} for f in im_freitext]
        verdacht = muster.injection_verdacht(freitext)
    else:
        # Freitext in anderer Form (Liste, Objekt): Funde werden gemeldet, einen geschwärzten Text gibt es nicht.
        geschwaerzt = ""
        teile = list(muster.blaetter(freitext, FREITEXT)) if freitext is not None else []
        for feld, fund in muster.finde_in_daten(freitext, FREITEXT) if teile else []:
            funde.append({"art": fund.art, "feld": feld, "start": fund.start, "ende": fund.ende})
        verdacht = any(muster.injection_verdacht(text) for _pfad, _key, _eltern, text in teile)
    struktur = muster.finde_in_daten({key: wert for key, wert in payload.items() if key != FREITEXT})
    funde += [{"art": f.art, "feld": feld, "start": f.start, "ende": f.ende} for feld, f in struktur]
    return {
        "funde": funde,
        "anzahl": len(funde),
        "freitext_geschwaerzt": geschwaerzt,
        "strukturierte_felder_sauber": not struktur,
        "injection_verdacht": verdacht,
    }


class DsPiiScanner(Agent):
    output_model = ScanErgebnis

    async def handle(self, task: Task) -> StepResult:
        data = scanne(self.case(task).get("payload"))
        im_freitext = sum(1 for fund in data["funde"] if _im_freitext(fund["feld"]))
        if data["strukturierte_felder_sauber"]:
            return StepResult(outcome="ok", data=data, note=f"{im_freitext} Fundstellen im Freitext")
        felder = sorted({fund["feld"] for fund in data["funde"] if not _im_freitext(fund["feld"])})
        return StepResult(
            outcome="reject",
            data=data,
            note=f"Personenbezug in strukturierten Feldern: {', '.join(felder)}"[:300],
        )


AGENT = DsPiiScanner
