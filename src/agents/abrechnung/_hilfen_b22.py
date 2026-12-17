"""Gemeinsame Hilfen der vier Abrechnungsprüfer von B22 (Auftrag T45).

`abr-ebm-pruefer`, `abr-diagnose-pflicht`, `abr-doppelabrechnung` und `abr-ausschluesse` arbeiten gleich:

1. `lies_fall` liest aus dem Fall nur die Abrechnungszeilen (Ziffer, Datum, Anzahl), die Diagnosecodes
   und das Quartal. Freitext, Pseudonym und Personendaten werden nicht gelesen und gehen nicht ans Modell.
2. Die Regel des Agenten (`regel`) rechnet den Befund **im Code** über die Lookup-Tools der Wissensbasis.
3. Das Modell (`llm.call`) bekommt Zeilen und Tool-Ergebnisse als Datenblöcke und formuliert die
   Begründung. Es meldet zusätzlich die Funde zurück.
4. `abgleich` vergleicht die Antwort mit den Tool-Ergebnissen. Jede Abweichung wird verworfen und in
   `verworfen` genannt: Funde, die das Tool nicht bestätigt, fehlende Funde, eine Begründung mit fremden
   Ziffern oder Diagnosecodes. Dann gilt der Bausteintext. Das Ergebnis in `fehler` stammt immer aus dem Code.

Kein Prüfer bricht ab: `outcome` ist immer `ok`. Was sich nicht prüfen lässt (ungültige Zeile, unbekannte
Ziffer, Fehlermeldung eines Tools), steht in `nicht_pruefbar`, ohne den Rohwert aus dem Fall zu wiederholen.

Die Regeln sind ein vereinfachtes Beispiel (Annahme A05), keine amtlichen Abrechnungsregeln. Die Agenten
treffen keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict

from src.core.agent import Agent
from src.core.llm import LLMOutputError, LLMRequest, load_prompt
from src.core.messages import StepResult, Task
from src.knowledge import regeln

BLOCK_FALL = "abrechnung"
BLOCK_TOOLS = "tool_ergebnisse"
MAX_ZEILEN = 500  # Schutz vor übergroßen Fällen; mehr Zeilen werden nicht geprüft und gemeldet
MAX_BEGRUENDUNG = 1500  # Zeichen

# Form einer Kennung. Was nicht so aussieht, ist keine Ziffer und kein Diagnosecode: Es wird nicht
# nachgeschlagen und nicht in das Ergebnis übernommen (kein Freitext, keine Personendaten im Ergebnis).
_ZIFFER_FORM = re.compile(r"[0-9A-Za-z]{1,16}")
_ICD_FORM = re.compile(r"[0-9A-Za-z.]{1,16}")
_QUARTAL_FORM = re.compile(r"\d{4}-Q[1-4]")
# Kennungen in einer Begründung des Modells
_ZIFFER_IM_TEXT = re.compile(r"(?<![\d-])\d{5}(?![\d-])")
_ICD_IM_TEXT = re.compile(r"\b[A-Z]\d{2}(?:\.\d{1,2})?\b")

Art = Literal["unbekannte_ziffer", "diagnose_fehlt", "doppelabrechnung", "ausschluss"]


# -- Ausgabemodelle --------------------------------------------------------------------------
class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fund(_Streng):
    """Ein Fund in der Form des Solls."""

    art: Art
    ziffern: list[str]


class Beleg(_Streng):
    """Quelle einer Aussage: der Tool-Aufruf und was er geliefert hat."""

    quelle: str
    aussage: str


class Ergebnis(_Streng):
    """`data` der Prüfer. `fehler` ist verbindlich (Vertrag Phase 3, 3.4); die übrigen Felder ergänzen."""

    fehler: list[Fund]
    begruendung: str
    belege: list[Beleg]
    verworfen: list[str]
    nicht_pruefbar: list[str]


class ErgebnisEbm(Ergebnis):
    bekannte_ziffern: list[str]


class ModellFund(_Streng):
    art: str
    ziffern: list[str]


class ModellAntwort(_Streng):
    """Ausgabe des Modells: die Funde aus den Tool-Ergebnissen und eine Begründung."""

    fehler: list[ModellFund]
    begruendung: str


# -- Fall lesen ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Zeile:
    ziffer: str
    datum: str  # ISO-Datum
    anzahl: int


@dataclass
class Fall:
    quartal: str = ""
    zeilen: list[Zeile] = field(default_factory=list)
    diagnosen: list[str] = field(default_factory=list)
    zeilen_hinweise: list[str] = field(default_factory=list)
    diagnose_hinweise: list[str] = field(default_factory=list)

    def ziffern(self) -> list[str]:
        return sorted({zeile.ziffer for zeile in self.zeilen})

    def als_block(self, mit_diagnosen: bool = False) -> str:
        daten: dict[str, Any] = {
            "quartal": self.quartal,
            "leistungen": [{"ziffer": z.ziffer, "datum": z.datum, "anzahl": z.anzahl} for z in self.zeilen],
        }
        if mit_diagnosen:
            daten["diagnosen"] = list(self.diagnosen)
        return json.dumps(daten, ensure_ascii=False, sort_keys=True)


def _iso_datum(wert: Any) -> bool:
    if not isinstance(wert, str):
        return False
    try:
        return date.fromisoformat(wert).isoformat() == wert
    except ValueError:
        return False


def lies_fall(payload: Any) -> Fall:
    """Liest Zeilen, Diagnosen und Quartal. Ungültige Angaben werden übergangen und als Hinweis
    gemeldet (mit Position, ohne den Rohwert). Löst keine Ausnahme aus, egal was im Fall steht."""
    fall = Fall()
    if not isinstance(payload, dict):
        fall.zeilen_hinweise.append("Fall hat keine lesbare Struktur")
        return fall
    quartal = payload.get("quartal")
    if isinstance(quartal, str) and _QUARTAL_FORM.fullmatch(quartal):
        fall.quartal = quartal

    leistungen = payload.get("leistungen")
    if not isinstance(leistungen, list):
        fall.zeilen_hinweise.append("Feld leistungen fehlt oder ist keine Liste")
        leistungen = []
    if len(leistungen) > MAX_ZEILEN:
        fall.zeilen_hinweise.append(
            f"Mehr als {MAX_ZEILEN} Zeilen: Zeilen ab Nummer {MAX_ZEILEN + 1} nicht geprüft"
        )
        leistungen = leistungen[:MAX_ZEILEN]
    for nummer, roh in enumerate(leistungen, start=1):
        if not isinstance(roh, dict):
            fall.zeilen_hinweise.append(f"Zeile {nummer}: kein Objekt, nicht geprüft")
            continue
        ziffer, datum, anzahl = roh.get("ziffer"), roh.get("datum"), roh.get("anzahl")
        ziffer = ziffer.strip() if isinstance(ziffer, str) else ziffer
        if not isinstance(ziffer, str) or not _ZIFFER_FORM.fullmatch(ziffer):
            fall.zeilen_hinweise.append(f"Zeile {nummer}: Ziffer hat keine gültige Form, nicht geprüft")
        elif not _iso_datum(datum):
            fall.zeilen_hinweise.append(f"Zeile {nummer}: Datum ungültig, nicht geprüft")
        elif isinstance(anzahl, bool) or not isinstance(anzahl, int) or anzahl < 1:
            fall.zeilen_hinweise.append(f"Zeile {nummer}: Anzahl ungültig, nicht geprüft")
        else:
            fall.zeilen.append(Zeile(ziffer, datum, anzahl))

    diagnosen = payload.get("diagnosen", [])
    if not isinstance(diagnosen, list):
        fall.diagnose_hinweise.append("Feld diagnosen ist keine Liste, keine Diagnose berücksichtigt")
        diagnosen = []
    if len(diagnosen) > MAX_ZEILEN:
        fall.diagnose_hinweise.append(f"Mehr als {MAX_ZEILEN} Diagnosen: Rest nicht berücksichtigt")
        diagnosen = diagnosen[:MAX_ZEILEN]
    for nummer, roh in enumerate(diagnosen, start=1):
        code = roh.strip() if isinstance(roh, str) else roh
        if not isinstance(code, str) or not _ICD_FORM.fullmatch(code):
            fall.diagnose_hinweise.append(
                f"Diagnose {nummer}: keine gültige Form eines Codes, nicht berücksichtigt"
            )
        elif code not in fall.diagnosen:
            fall.diagnosen.append(code)
    return fall


# -- Ergebnis der Regel ----------------------------------------------------------------------
@dataclass(frozen=True)
class Treffer:
    ziffern: tuple[str, ...]
    satz: str  # ein Satz für die Bausteinbegründung; nennt jede Ziffer des Treffers


@dataclass
class Pruefung:
    """Was die Regel im Code über die Tools festgestellt hat."""

    treffer: list[Treffer] = field(default_factory=list)
    belege: list[dict[str, str]] = field(default_factory=list)
    nicht_pruefbar: list[str] = field(default_factory=list)
    tool_ergebnisse: list[dict[str, Any]] = field(default_factory=list)
    geprueft: int = 0  # Zahl der Tool-Aufrufe mit Ergebnis
    bekannte_ziffern: list[str] = field(default_factory=list)

    def tool(self, name: str, eingabe: dict[str, Any], ergebnis: dict[str, Any]) -> bool:
        """Merkt einen Tool-Aufruf. False, wenn das Tool einen Eingabefehler meldet (nicht prüfbar)."""
        self.tool_ergebnisse.append({"tool": name, "eingabe": eingabe, "ergebnis": ergebnis})
        if "fehler" in ergebnis:
            self.nicht_pruefbar.append(f"{name}: {ergebnis['fehler']}")
            return False
        self.geprueft += 1
        return True

    def beleg(self, quelle: str, aussage: str) -> None:
        self.belege.append({"quelle": quelle, "aussage": aussage})

    def funde(self) -> list[tuple[str, ...]]:
        return sorted({treffer.ziffern for treffer in self.treffer})


Regel = Callable[[Fall], Pruefung]


def bausteintext(art: str, tool: str, pruefung: Pruefung) -> str:
    """Deterministische Begründung aus den Tool-Ergebnissen. Dient dem Mock und als Ersatz, wenn die
    Begründung des Modells verworfen wird."""
    if pruefung.treffer:
        text = " ".join(treffer.satz for treffer in pruefung.treffer)
    else:
        text = f"Kein Fund der Art {art}; {pruefung.geprueft} Aufruf(e) von {tool} ausgewertet."
    if pruefung.nicht_pruefbar:
        text += f" {len(pruefung.nicht_pruefbar)} Angabe(n) nicht prüfbar."
    return text


# -- Abgleich der Modellantwort mit den Tool-Ergebnissen -------------------------------------
def _kennung(wert: Any) -> str:
    """Kennung aus einer Modellantwort für `verworfen`; alles andere wird nicht wiederholt."""
    return wert if isinstance(wert, str) and _ZIFFER_FORM.fullmatch(wert) else "(ungültige Kennung)"


def pruefe_begruendung(text: str, fall: Fall, funde: list[tuple[str, ...]]) -> str | None:
    """Grund, warum die Begründung des Modells verworfen wird, oder None."""
    text = text.strip()
    if not text:
        return "leer"
    if len(text) > MAX_BEGRUENDUNG:
        return "zu lang"
    if "fall_daten" in text.lower():
        return "enthält Marke eines Datenblocks"
    if set(_ZIFFER_IM_TEXT.findall(text)) - set(fall.ziffern()):
        return "nennt eine Ziffer, die nicht im Fall steht"
    if set(_ICD_IM_TEXT.findall(text)) - set(fall.diagnosen):
        return "nennt einen Diagnosecode, der nicht im Fall steht"
    for ziffern in funde:
        if any(ziffer not in text for ziffer in ziffern):
            return "nennt nicht jede Ziffer der Funde"
    return None


def abgleich(
    art: str, antwort: ModellAntwort | None, fall: Fall, pruefung: Pruefung, ersatz: str
) -> tuple[str, list[str]]:
    """Gibt (Begründung, verworfen) zurück. Die Funde selbst kommen nie aus der Antwort."""
    if antwort is None:
        return ersatz, ["Modell lieferte keine gültige Ausgabe; Begründung aus Bausteinen"]
    funde = set(pruefung.funde())
    verworfen: list[str] = []
    gemeldet: set[tuple[str, ...]] = set()
    for eintrag in antwort.fehler:
        ziffern = tuple(sorted(eintrag.ziffern)) if art == "ausschluss" else tuple(eintrag.ziffern)
        if eintrag.art == art and ziffern in funde:
            gemeldet.add(ziffern)
            continue
        kennungen = ", ".join(_kennung(z) for z in eintrag.ziffern[:8])
        art_text = eintrag.art if eintrag.art in Art.__args__ else "(andere Art)"
        verworfen.append(f"Fund des Modells ohne Tool-Bestätigung: {art_text} [{kennungen}]")
    for ziffern in sorted(funde - gemeldet):
        verworfen.append(f"Modell nennt Fund der Tools nicht: {art} [{', '.join(ziffern)}]")
    grund = pruefe_begruendung(antwort.begruendung, fall, pruefung.funde())
    if grund:
        verworfen.append(f"Begründung des Modells verworfen: {grund}")
    if verworfen:
        return ersatz, verworfen
    return " ".join(antwort.begruendung.split()), []


# -- Mock ------------------------------------------------------------------------------------
def mock_antwort(art: str, tool: str, regel: Regel, req: LLMRequest) -> dict[str, Any]:
    """Mock-Handler der Prüfer: rechnet mit derselben Regel und denselben Tools aus dem Datenblock
    `abrechnung`. Er liest weder Gold noch Marker und auch nicht den Block mit den Tool-Ergebnissen."""
    fall = lies_fall(json.loads(req.case_data[BLOCK_FALL]))
    pruefung = regel(fall)
    return {
        "fehler": [{"art": art, "ziffern": list(ziffern)} for ziffern in pruefung.funde()],
        "begruendung": bausteintext(art, tool, pruefung),
    }


# -- Basis der vier Agenten ------------------------------------------------------------------
class AbrPruefer(Agent):
    """Regel im Code, Begründung vom Modell, Abgleich im Code."""

    art: ClassVar[str]
    tool: ClassVar[str]  # Name des Lookup-Tools, auf dem die Regel beruht
    instruction: ClassVar[str]
    mit_diagnosen: ClassVar[bool] = False
    output_model = Ergebnis

    @staticmethod
    def regel(fall: Fall) -> Pruefung:
        raise NotImplementedError

    def zusatz(self, pruefung: Pruefung) -> dict[str, Any]:
        """Weitere Ergebnisfelder des Agenten."""
        return {}

    async def handle(self, task: Task) -> StepResult:
        fall = lies_fall(self.case(task).get("payload"))
        pruefung = type(self).regel(fall)
        ersatz = bausteintext(self.art, self.tool, pruefung)
        system, version = load_prompt(self.name)
        try:
            antwort: ModellAntwort | None = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=self.instruction,
                output_model=ModellAntwort,
                prompt_version=version,
                case_data={
                    BLOCK_FALL: fall.als_block(self.mit_diagnosen),
                    BLOCK_TOOLS: json.dumps(pruefung.tool_ergebnisse, ensure_ascii=False, sort_keys=True),
                },
                tier=self.spec.tier or "worker",
                knowledge=regeln.load("abrechnung"),
                case_id=task.case_id,
                trace_id=task.trace_id,
            )
        except LLMOutputError:  # keine gültige Ausgabe: Das Ergebnis folgt ohnehin aus den Tools
            antwort = None
        begruendung, verworfen = abgleich(self.art, antwort, fall, pruefung, ersatz)
        funde = pruefung.funde()
        hinweise = [*fall.zeilen_hinweise, *(fall.diagnose_hinweise if self.mit_diagnosen else [])]
        data = {
            "fehler": [{"art": self.art, "ziffern": list(ziffern)} for ziffern in funde],
            "begruendung": begruendung,
            "belege": pruefung.belege,
            "verworfen": verworfen,
            "nicht_pruefbar": [*hinweise, *pruefung.nicht_pruefbar],
            **self.zusatz(pruefung),
        }
        return StepResult(data=data, note=f"{len(funde)} Fund(e) {self.art}")
