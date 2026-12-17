"""ueb-facharzt-matcher: schlägt Fachrichtung und Standort vor (T41, Vertrag Phase 3, Abschnitt 3.2).

Nur Lookup-Tools: Kein Code im Ergebnis stammt aus dem Kopf des Modells.
- Grundlage ist die in der Überweisung genannte Fachrichtung (`fachrichtung_wunsch` des Parsers), nicht
  eine Einschätzung aus Diagnose oder Beschwerden. Das Modell sieht deshalb nur den Wunsch und, falls
  vorhanden, die Wunschregion.
- Das Modell ordnet den Wunsch einer Fachrichtung zu und darf einen Standort nennen.
- Der Code prüft beides nach:
  * Fachrichtung: Sie gilt nur, wenn `fachrichtung_suchen` sie kennt; sonst steht sie unter `verworfen`.
    Steht der Wunsch selbst als Code oder Name in der Wissensbasis, gilt er, und ein abweichender
    Vorschlag des Modells wird verworfen.
  * Standort: nur aus der Trefferliste von `standort_suchen`. Regel wie beim Termin (Vertrag Phase 2):
    Standort der Wunschregion, wenn er die Fachrichtung hat, sonst der kleinste Code mit der
    Fachrichtung. Eine Überweisung des Generators nennt keine Wunschregion; dann gilt der kleinste Code.
    Ein Standort des Modells, der nicht in der Trefferliste steht oder von der Regel abweicht, wird
    verworfen.
- Keine bestätigte Fachrichtung → `fail` (nicht gefunden, an einen Menschen). Kein Standort → `null`.
- Hat `ueb-vollstaendigkeit` die Pflichtfelder für eine andere Fachrichtung geprüft, ist das ein
  Widerspruch → `fail`.

Es bleibt ein Vorschlag mit Begründung, keine medizinische Entscheidung.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.ueberweisung._hilfen_b18 import (
    fachrichtung_bestaetigen,
    kurz,
    mock_fachrichtung,
    text_oder_none,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import standort_suchen, tools_for

AGENT_NAME = "ueb-facharzt-matcher"

INSTRUCTION = (
    "Ordne die gewünschte Fachrichtung im Datenblock 'fachrichtung_wunsch' einer hinterlegten Fachrichtung "
    "zu und nenne einen Standort, der sie anbietet (Datenblock 'wunschregion' beachten, falls nicht leer). "
    "Halte dich an die Regeln aus dem Systemprompt."
)


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Beleg(_Streng):
    aussage: str
    quelle: str


class Verworfen(_Streng):
    wert: str
    grund: str


class MatcherVorschlag(_Streng):
    """Was das Modell meldet. `fachrichtung` ist Code oder vollständiger Name aus `fachrichtung_suchen`."""

    fachrichtung: str | None
    standort_code: str | None


class MatcherErgebnis(_Streng):
    fachrichtung_code: str | None
    standort_code: str | None
    belege: list[Beleg]
    verworfen: list[Verworfen]


def _treffer(fachrichtung_code: str, region: str | None = None) -> list[str] | None:
    """Standort-Codes aus `standort_suchen`; None, wenn das Tool die Eingabe ablehnt (z. B. Region unbekannt)."""
    ergebnis = standort_suchen(fachrichtung_code, region)
    if "fehler" in ergebnis:
        return None
    return [t["code"] for t in ergebnis["treffer"]]


def standort_nach_regel(fachrichtung_code: str, region: str | None) -> tuple[str | None, list[str], Beleg]:
    """Gibt (Standort oder None, alle Standorte der Fachrichtung, Beleg) zurück."""
    alle = _treffer(fachrichtung_code) or []
    if region is not None:
        in_region = _treffer(fachrichtung_code, region)
        if in_region:
            quelle = f"standort_suchen({fachrichtung_code}, {kurz(region)})"
            return (
                min(in_region),
                alle,
                Beleg(aussage=f"Standort {min(in_region)} in der Wunschregion", quelle=quelle),
            )
    if not alle:
        return (
            None,
            alle,
            Beleg(
                aussage="kein Standort mit dieser Fachrichtung (nicht gefunden)",
                quelle=f"standort_suchen({fachrichtung_code})",
            ),
        )
    zusatz = "" if region is None else "; Wunschregion ohne Standort mit dieser Fachrichtung"
    return (
        min(alle),
        alle,
        Beleg(
            aussage=f"Standort {min(alle)}: kleinster Code mit der Fachrichtung{zusatz}",
            quelle=f"standort_suchen({fachrichtung_code})",
        ),
    )


def pruefe(vorschlag: MatcherVorschlag, wunsch: str | None, region: str | None) -> MatcherErgebnis:
    belege: list[Beleg] = []
    verworfen: list[Verworfen] = []

    # 1. Fachrichtung: nur, was das Tool kennt. Der Wunsch aus dem Fall geht vor.
    direkt = fachrichtung_bestaetigen(wunsch)
    vom_modell = text_oder_none(vorschlag.fachrichtung)
    modell = fachrichtung_bestaetigen(vom_modell)
    if vom_modell is not None and modell is None:
        verworfen.append(Verworfen(wert=kurz(vom_modell), grund="Fachrichtung nicht in der Wissensbasis"))
    code: str | None = None
    if direkt is not None:
        code = direkt["code"]
        belege.append(
            Beleg(aussage=f"Fachrichtung {code}", quelle="fachrichtung_suchen(fachrichtung_wunsch)")
        )
        if modell is not None and modell["code"] != code:
            verworfen.append(
                Verworfen(wert=kurz(vom_modell), grund="weicht von der im Fall genannten Fachrichtung ab")
            )
    elif modell is not None and wunsch is not None:
        code = modell["code"]
        belege.append(
            Beleg(
                aussage=f"Fachrichtung {code}",
                quelle="Zuordnung des Modells zum fachrichtung_wunsch, bestätigt durch fachrichtung_suchen",
            )
        )
    elif modell is not None:
        verworfen.append(Verworfen(wert=kurz(vom_modell), grund="im Fall ist keine Fachrichtung genannt"))
    if code is None:
        belege.append(
            Beleg(aussage="Fachrichtung nicht bestätigt (nicht gefunden)", quelle="fachrichtung_suchen")
        )

    # 2. Standort: Regel über das Tool; ein Vorschlag des Modells zählt nur, wenn er ihr entspricht.
    standort: str | None = None
    alle: list[str] = []
    if code is not None:
        standort, alle, beleg = standort_nach_regel(code, region)
        belege.append(beleg)
    genannt = text_oder_none(vorschlag.standort_code)
    if genannt is not None and genannt != standort:
        if genannt not in alle:
            grund = "Standort steht nicht in der Trefferliste von standort_suchen"
        else:
            grund = "weicht von der Standortregel ab"
        verworfen.append(Verworfen(wert=kurz(genannt), grund=grund))

    return MatcherErgebnis(fachrichtung_code=code, standort_code=standort, belege=belege, verworfen=verworfen)


def eingaben(payload: dict[str, Any], results: dict[str, dict]) -> tuple[str | None, str | None]:
    """(Wunsch-Fachrichtung, Wunschregion). Der Wunsch kommt vom Parser, sonst aus dem Fall."""
    parser = results.get("ueb-parser") or {}
    if "fachrichtung_wunsch" in parser:
        wunsch = text_oder_none(parser.get("fachrichtung_wunsch"))
    else:
        wunsch = text_oder_none(payload.get("ziel_fachrichtung"))
    return wunsch, text_oder_none(payload.get("wunschregion"))


# -- Mock -------------------------------------------------------------------------------------
@register_mock(AGENT_NAME)
def _mock_ueb_facharzt_matcher(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, ohne Gold und Marker: Fachrichtung über `mock_fachrichtung` (Tool, dann Wortstämme),
    Standort über `standort_suchen` nach der Regel."""
    fachrichtung = mock_fachrichtung(req.case_data.get("fachrichtung_wunsch", ""))
    standort = None
    bestaetigt = fachrichtung_bestaetigen(fachrichtung)
    if bestaetigt is not None:
        standort = standort_nach_regel(bestaetigt["code"], text_oder_none(req.case_data.get("wunschregion")))[
            0
        ]
    return {"fachrichtung": fachrichtung, "standort_code": standort}


class UebFacharztMatcher(Agent):
    output_model = MatcherErgebnis

    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task)["payload"]
        results = self.results(task)
        wunsch, region = eingaben(payload, results)
        system, version = load_prompt(AGENT_NAME)
        vorschlag = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=MatcherVorschlag,
            prompt_version=version,
            case_data={"fachrichtung_wunsch": wunsch or "", "wunschregion": region or ""},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("ueberweisung"),
            case_id=task.case_id,
            trace_id=task.trace_id,
            tools=tools_for("fachrichtung_suchen", "standort_suchen"),
        )
        ergebnis = pruefe(vorschlag, wunsch, region)
        data = ergebnis.model_dump()
        if ergebnis.fachrichtung_code is None:
            return StepResult(outcome="fail", data=data, note="Fachrichtung nicht gefunden")
        geprueft = (results.get("ueb-vollstaendigkeit") or {}).get("fachrichtung_code")
        if isinstance(geprueft, str) and geprueft != ergebnis.fachrichtung_code:
            data["belege"].append(
                {
                    "aussage": f"Widerspruch: Pflichtfelder wurden für {kurz(geprueft)} geprüft",
                    "quelle": "Ergebnis von ueb-vollstaendigkeit",
                }
            )
            return StepResult(
                outcome="fail", data=data, note="Fachrichtung widerspricht der Vollständigkeitsprüfung"
            )
        return StepResult(
            data=data, note=f"{ergebnis.fachrichtung_code} / {ergebnis.standort_code or 'kein Standort'}"
        )


AGENT = UebFacharztMatcher
