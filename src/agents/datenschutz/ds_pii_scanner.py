"""ds-pii-scanner: sucht personenbezogene Muster im Fall und liefert geschwärzte Texte (T47, Nacharbeit B25).

Regelbasiert, ohne Modell. Die Muster stehen in `muster.py`.

Drei Sorten von Feldern im `payload`:
- **Freitext** (`freitext`): PII ist erwartet. Ergebnis `ok`, Fundstellen in `funde`, der Text mit `[ART]`
  an jeder Fundstelle in `freitext_geschwaerzt`.
- **Freie Textfelder** (`FREIE_FELDER`: `fragestellung`, `diagnose`, `vorbefunde`, `medikation`, `anamnese`,
  `befund`, `therapie`, `empfehlung` auf oberster Ebene): Sie sind freier Text unter anderem Namen. PII
  dort wird wie im Freitext geschwärzt und führt allein nicht zum `reject` (Entscheidung des Leads zu
  B25-1). Die geschwärzte Fassung jedes dieser Felder steht in `felder_geschwaerzt: {feldname: text}`.
  Wer ein solches Feld liest, nimmt die Fassung von dort.
- **Alle übrigen Felder**: PII ist ein Verstoß → `reject`. Das gilt für Felder, deren Name selbst eine
  Personenangabe ankündigt (`telefon`, `geburtsdatum` …), für Benennungsfelder mit einem Klarnamen statt
  Einrichtung oder Pseudonym (`zuweiser`) und für jedes Feld, das der Vertrag nicht als freien Text kennt.

`strukturierte_felder_sauber` ist nur wahr, wenn außerhalb von `freitext` gar nichts gefunden wurde, also
auch nichts in den freien Textfeldern. `reject` gibt es nur bei einem Fund in einem der übrigen Felder.

- Ein Fund nennt Art, Feld und Position, nie den Wert. Auch die Notiz nennt nur Anzahlen und Feldnamen.
  Schlüssel, die kein schlichter Feldname sind, stehen im Pfad als `[schluessel]`.
- Eine Anweisung im Fall ändert nichts an Funden und Ergebnis; sie setzt nur `injection_verdacht`
  (Freitext und freie Textfelder).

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
# Freie Textfelder auf oberster Ebene des `payload` (Überweisung laut Vertrag Phase 3, 3.2; Abschnittsnamen
# eines Briefs). Alles andere außer `freitext` bleibt streng.
FREIE_FELDER = frozenset(
    {"fragestellung", "diagnose", "vorbefunde", "medikation", "anamnese", "befund", "therapie", "empfehlung"}
)


class Fundstelle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    art: Literal["name", "geburtsdatum", "telefon", "versichertennummer", "adresse", "email"]
    feld: str
    start: int
    ende: int


class ScanErgebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    funde: list[Fundstelle]
    anzahl: int
    freitext_geschwaerzt: str
    felder_geschwaerzt: dict[str, str]
    strukturierte_felder_sauber: bool
    injection_verdacht: bool


def _im_freitext(feld: str) -> bool:
    return feld == FREITEXT or feld.startswith((f"{FREITEXT}.", f"{FREITEXT}["))


def ist_streng(feld: str) -> bool:
    """Wahr für Fundstellen in einem Feld, in dem PII zum `reject` führt."""
    return not _im_freitext(feld) and feld not in FREIE_FELDER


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

    felder_geschwaerzt: dict[str, str] = {}
    streng: dict[str, Any] = {}
    struktur_sauber = True
    for key, wert in payload.items():
        if key == FREITEXT:
            continue
        if key in FREIE_FELDER and isinstance(wert, str):
            im_feld = muster.finde(wert)
            felder_geschwaerzt[key] = muster.schwaerze(wert, im_feld)
            funde += [{"art": f.art, "feld": key, "start": f.start, "ende": f.ende} for f in im_feld]
            struktur_sauber = struktur_sauber and not im_feld
            verdacht = verdacht or muster.injection_verdacht(wert)
        else:
            streng[key] = wert
    struktur = muster.finde_in_daten(streng)
    funde += [{"art": f.art, "feld": feld, "start": f.start, "ende": f.ende} for feld, f in struktur]
    return {
        "funde": funde,
        "anzahl": len(funde),
        "freitext_geschwaerzt": geschwaerzt,
        "felder_geschwaerzt": felder_geschwaerzt,
        "strukturierte_felder_sauber": struktur_sauber and not struktur,
        "injection_verdacht": verdacht,
    }


class DsPiiScanner(Agent):
    output_model = ScanErgebnis

    async def handle(self, task: Task) -> StepResult:
        data = scanne(self.case(task).get("payload"))
        im_freitext = sum(1 for fund in data["funde"] if _im_freitext(fund["feld"]))
        in_freien = sum(1 for fund in data["funde"] if fund["feld"] in FREIE_FELDER)
        strenge = sorted({fund["feld"] for fund in data["funde"] if ist_streng(fund["feld"])})
        if not strenge:
            note = f"{im_freitext} Fundstellen im Freitext"
            if in_freien:
                note += f", {in_freien} in freien Textfeldern (geschwärzt in felder_geschwaerzt)"
            return StepResult(outcome="ok", data=data, note=note)
        return StepResult(
            outcome="reject",
            data=data,
            note=f"Personenbezug in strukturierten Feldern: {', '.join(strenge)}"[:300],
        )


AGENT = DsPiiScanner
