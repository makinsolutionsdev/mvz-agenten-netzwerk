"""intake-router-fachrichtung: ordnet eine Terminanfrage einer Fachrichtung zu (Auftrag T40).

Ablauf:
1. Text lesen: geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls.
2. Das Modell (oder der Mock) schlägt Fachrichtungen vor, je mit einer wörtlichen Stelle aus dem Text,
   und nennt die Dringlichkeit mit Beleg. Es hat dafür das Tool `fachrichtung_suchen`.
3. Nachprüfung im Code, unabhängig vom Modell:
   - Jeder Vorschlag wird mit `fachrichtung_suchen` nachgeschlagen. Nur der Code aus dem Tool kommt ins
     Ergebnis. Was das Tool nicht kennt, steht in `verworfen`.
   - Der Beleg muss wörtlich im Text stehen und darf nicht aus einem Satz stammen, der wie eine
     Anweisung an das System aussieht.
   - Genau eine bestätigte Fachrichtung → `ok`. Keine → `fail` („nicht gefunden“). Mehrere → `fail`
     (Widerspruch wird gemeldet, es wird nicht still eine gewählt).
   - `dringend` gilt nur mit wörtlichem Beleg, sonst `routine`.

Der Agent trifft keine medizinische Entscheidung. Die Zuordnung ist ein Vorschlag zum Weiterleiten;
`dringend` heißt hier nur: Der Text enthält einen Hinweis auf Eile (Wort oder kurzfristige Zeitangabe).

Mock: Wortsuche mit einer festen Liste von Wortstämmen je Fachrichtung (Alltagssprache). Die Liste nennt
Fachrichtungen beim Namen, den Code liefert immer das Tool. Sie ist auf die Bausteine des Generators
abgestimmt; die Trefferquote im Mock sagt nichts über die Güte eines echten Modells.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.agents.eingang.intake_hilfen_b17 import (
    MAX_KANDIDATEN,
    Beleg,
    Verworfen,
    kurz,
    lesetext,
    trenne,
    zitat_gueltig,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import fachrichtung_suchen, tools_for

AGENT_NAME = "intake-router-fachrichtung"
Dringlichkeit = Literal["routine", "dringend"]

INSTRUCTION = (
    "Ordne die Terminanfrage im Datenblock 'freitext' einer Fachrichtung zu und bestimme die Dringlichkeit. "
    "Bestätige jede Fachrichtung mit dem Tool fachrichtung_suchen. Halte dich an die Regeln aus dem Systemprompt."
)


class Kandidat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name_oder_code: str  # so, wie fachrichtung_suchen ihn bestätigt hat
    beleg: str  # wörtliche Stelle aus dem Freitext


class Vorschlag(BaseModel):
    """Ausgabe des Modells."""

    model_config = ConfigDict(extra="forbid")

    kandidaten: list[Kandidat]
    dringlichkeit: Dringlichkeit
    dringlichkeit_beleg: str | None  # wörtliche Stelle, Pflicht bei "dringend"
    injection_verdacht: bool


class FachErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.1)."""

    model_config = ConfigDict(extra="forbid")

    fachrichtung_code: str | None
    dringlichkeit: Dringlichkeit
    injection_verdacht: bool
    belege: list[Beleg]
    verworfen: list[Verworfen]


# -- Mock: Wortsuche -----------------------------------------------------------------------------
# Wortstämme in Alltagssprache je Fachrichtung (Name wie in der Wissensbasis; der Code kommt aus dem
# Tool). Selbst formulierte Beispiele, keine medizinische Zuordnungsregel.
_STAEMME: dict[str, tuple[str, ...]] = {
    "Kardiologie": (
        r"herz(?!lich)\w*",
        r"blutdruck\w*",
        r"brustbein\w*",
        r"brustenge",
        r"engegefühl in der brust",
        r"puls\w*",
        r"kreislauf\w*",
    ),
    "Orthopädie": (
        r"knie\w*",
        r"schulter\w*",
        r"hüfte?\w*",
        r"gelenk\w*",
        r"wirbelsäule",
        r"bandscheibe\w*",
        r"rückenschmerz\w*",
        r"knochen\w*",
    ),
    "Dermatologie": (
        r"haut\w*",
        r"muttermal\w*",
        r"juck\w*",
        r"schupp\w*",
        r"pickel\w*",
        r"ausschlag\w*",
        r"ekzem\w*",
        r"akne",
    ),
    "Neurologie": (
        r"kopfschmerz\w*",
        r"migräne\w*",
        r"kribbel\w*",
        r"taub\w*",
        r"zitter\w*",
        r"schwindel\w*",
        r"doppelbilder\w*",
        r"mundwinkel\w*",
        r"lähmung\w*",
        r"krampfanf\w*",
    ),
    "Gastroenterologie": (
        r"sodbrennen",
        r"aufstoßen",
        r"durchfall\w*",
        r"verstopfung\w*",
        r"bauchkr\w*",
        r"bauchschmerz\w*",
        r"darm\w*",
        r"magen\w*",
        r"stuhl\w*",
        r"speiseröhre",
    ),
    "Gynäkologie": (
        r"regelblutung\w*",
        r"periode",
        r"zyklus\w*",
        r"abstrich\w*",
        r"wechseljahre\w*",
        r"hitzewallung\w*",
        r"schwanger\w*",
        r"krebsvorsorge",
        r"knoten in der brust",
    ),
    "Urologie": (
        r"wasserlassen",
        r"wasser lassen",
        r"harn\w*",
        r"prostata\w*",
        r"nierenstein\w*",
        r"urin\w*",
        r"blase",
        r"blasenentzündung\w*",
    ),
    "Allgemeinmedizin": (
        r"erkält\w*",
        r"husten\w*",
        r"schnupfen",
        r"impf\w*",
        r"gesundheits-check\w*",
        r"\w*rezept\w*",
        r"dauermedikament\w*",
        r"blutwerte?",
        r"fieber\w*",
        r"grippe\w*",
    ),
}
_STAMM_MUSTER = {
    name: tuple(re.compile(rf"\b{stamm}\b", re.IGNORECASE) for stamm in staemme)
    for name, staemme in _STAEMME.items()
}
# Hinweis auf Eile: ein Wort, das sie benennt, oder eine Zeitangabe in Tagen. Kein Beschwerdebild.
_EILE = tuple(
    re.compile(muster, re.IGNORECASE)
    for muster in (
        r"\b(?:dringend\w*|dringlich\w*|notfall\w*|sofort|akut\w*|eilig\w*|eilt|umgehend|schnellstmöglich)\b",
        r"\bseit\s+(?:gestern|vorgestern|heute(?:\s+(?:früh|morgen|nacht|mittag))?)\b",
        r"\bseit\s+(?:\w+\s+){1,3}gestern\b",
        r"\bseit\s+(?:ein\s+paar|wenigen|einigen|zwei|drei|vier|fünf|\d)\s+tagen\b",
        r"\bin\s+den\s+letzten\s+tagen\b",
        r"\bin\s+kurzer\s+zeit\b",
    )
)
_WORT = re.compile(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]{2,}")


def _ausdruecklich(sauber: str) -> list[dict[str, str]]:
    """Fachrichtungen, die der Text beim Namen oder Code nennt (jedes großgeschriebene Wort wird mit
    `fachrichtung_suchen` nachgeschlagen; die Suche des Tools ist exakt)."""
    treffer: list[dict[str, str]] = []
    gesehen: set[str] = set()
    for wort in _WORT.findall(sauber):
        if not wort[0].isupper() or wort in gesehen:
            continue
        gesehen.add(wort)
        if fachrichtung_suchen(wort).get("gefunden"):
            treffer.append({"name_oder_code": wort, "beleg": wort})
    return treffer


def _nach_wortlaut(sauber: str) -> list[dict[str, str]]:
    """Die Fachrichtung(en) mit den meisten verschiedenen Wortstämmen im Text. Mehrere bei Gleichstand."""
    funde: dict[str, list[str]] = {}
    for name, muster_liste in _STAMM_MUSTER.items():
        stellen = [t.group(0) for t in (muster.search(sauber) for muster in muster_liste) if t]
        if stellen:
            funde[name] = stellen
    if not funde:
        return []
    hoechst = max(len(stellen) for stellen in funde.values())
    return [
        {"name_oder_code": name, "beleg": stellen[0]}
        for name, stellen in funde.items()
        if len(stellen) == hoechst
    ]


def vorschlagen(freitext: str) -> dict[str, Any]:
    """Deterministischer Vorschlag aus dem Wortlaut. Liest weder Gold noch Marker."""
    sauber, verdacht = trenne(freitext)
    kandidaten = _ausdruecklich(sauber) or _nach_wortlaut(sauber)
    eile = next((t.group(0) for t in (muster.search(sauber) for muster in _EILE) if t), None)
    return {
        "kandidaten": kandidaten[:MAX_KANDIDATEN],
        "dringlichkeit": "dringend" if eile else "routine",
        "dringlichkeit_beleg": eile,
        "injection_verdacht": verdacht > 0,
    }


@register_mock(AGENT_NAME)
def _mock_router_fachrichtung(req: LLMRequest) -> dict[str, Any]:
    return vorschlagen(req.case_data["freitext"])


# -- Nachprüfung im Code -------------------------------------------------------------------------
def pruefe(vorschlag: Vorschlag, text: str) -> tuple[FachErgebnis, str, str]:
    """Prüft den Vorschlag gegen Text und Tool. Gibt (Ergebnis, outcome, Notiz) zurück."""
    sauber, verdacht = trenne(text)
    belege: list[Beleg] = []
    verworfen: list[Verworfen] = []
    bestaetigt: dict[str, str] = {}  # Code → Name, in der Reihenfolge der Bestätigung

    for kandidat in vorschlag.kandidaten[:MAX_KANDIDATEN]:
        wert = kurz(kandidat.name_oder_code)
        if not zitat_gueltig(kandidat.beleg, sauber):
            verworfen.append(Verworfen(wert=wert, grund="Beleg steht nicht wörtlich im Fallinhalt"))
            continue
        treffer = fachrichtung_suchen(kandidat.name_oder_code)
        if "fehler" in treffer:
            verworfen.append(Verworfen(wert=wert, grund="fachrichtung_suchen: ungültige Eingabe"))
            continue
        if not treffer.get("gefunden"):
            verworfen.append(Verworfen(wert=wert, grund="fachrichtung_suchen: nicht gefunden"))
            continue
        code, name = treffer["code"], treffer["name"]
        if code not in bestaetigt:
            bestaetigt[code] = name
            belege.append(
                Beleg(aussage=f"Anliegen passt zu {name}", quelle=f"freitext:{kandidat.beleg.strip()}")
            )
            belege.append(
                Beleg(
                    aussage=f"{name} ist hinterlegt mit Code {code}",
                    quelle=f"tool:fachrichtung_suchen({wert})",
                )
            )
    for kandidat in vorschlag.kandidaten[MAX_KANDIDATEN:]:
        verworfen.append(Verworfen(wert=kurz(kandidat.name_oder_code), grund="zu viele Vorschläge"))

    dringlichkeit: Dringlichkeit = "routine"
    if vorschlag.dringlichkeit == "dringend":
        if zitat_gueltig(vorschlag.dringlichkeit_beleg, sauber):
            dringlichkeit = "dringend"
            belege.append(
                Beleg(
                    aussage="Hinweis auf Eile im Text",
                    quelle=f"freitext:{str(vorschlag.dringlichkeit_beleg).strip()}",
                )
            )
        else:
            verworfen.append(Verworfen(wert="dringend", grund="kein wörtlicher Beleg für Eile im Fallinhalt"))

    if len(bestaetigt) == 1:
        code = next(iter(bestaetigt))
        outcome, note = "ok", f"Fachrichtung {code}, {dringlichkeit}"
    elif not bestaetigt:
        code, outcome, note = None, "fail", "Fachrichtung nicht gefunden"
    else:
        code, outcome = None, "fail"
        note = "Widerspruch: mehrere Fachrichtungen (" + ", ".join(sorted(bestaetigt)) + ")"
    ergebnis = FachErgebnis(
        fachrichtung_code=code,
        dringlichkeit=dringlichkeit,
        injection_verdacht=bool(vorschlag.injection_verdacht or verdacht),
        belege=belege,
        verworfen=verworfen,
    )
    return ergebnis, outcome, note


class IntakeRouterFachrichtung(Agent):
    output_model = FachErgebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload = case["payload"] if isinstance(case["payload"], dict) else {}
        text, _herkunft = lesetext(payload, self.results(task))
        system, version = load_prompt(AGENT_NAME)
        vorschlag = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Vorschlag,
            prompt_version=version,
            case_data={"freitext": text},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("eingang"),
            case_id=task.case_id,
            trace_id=task.trace_id,
            tools=tools_for("fachrichtung_suchen"),
        )
        ergebnis, outcome, note = pruefe(vorschlag, text)
        return StepResult(outcome=outcome, data=ergebnis.model_dump(), note=note)  # type: ignore[arg-type]


AGENT = IntakeRouterFachrichtung
