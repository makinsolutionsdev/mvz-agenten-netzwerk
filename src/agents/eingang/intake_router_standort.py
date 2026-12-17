"""intake-router-standort: ordnet eine Terminanfrage einem Standort zu (Auftrag T40).

Standortregel (Vertrag Phase 2, Nachtrag zu Abschnitt 2; Regelwissen Eingang):
- Bietet ein Standort der Wunschregion die bestätigte Fachrichtung an, ist er das Ergebnis.
- Sonst gilt der Standort mit dem kleinsten Code, der die Fachrichtung anbietet; der Wunsch ist dann
  nicht erfüllt.
- Gibt es keinen Standort mit der Fachrichtung oder keine bestätigte Fachrichtung: `standort_code` ist
  `null`, der Schritt endet mit `fail`. Es wird kein Standort ohne Treffer gesetzt.

Das Ergebnis folgt vollständig aus `standort_suchen`. Der Code rechnet die Regel deshalb selbst
(`standort_regel`). Das Modell wird für die Begründung trotzdem über `llm.call` gefragt (die Registry
führt den Agenten als `llm`); weicht es vom Tool-Ergebnis ab, wird seine Angabe verworfen und in
`verworfen` genannt.

Die Fachrichtung kommt aus dem Ergebnis von `intake-router-fachrichtung`, die Wunschregion aus dem Feld
`wunschregion` des Falls. Freitext liest dieser Agent nicht.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.eingang.intake_hilfen_b17 import Beleg, Verworfen, kurz
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import standort_suchen, tools_for

AGENT_NAME = "intake-router-standort"
VORGAENGER = "intake-router-fachrichtung"

INSTRUCTION = (
    "Bestimme den Standort für die Fachrichtung und die Wunschregion aus dem Datenblock 'anfrage'. "
    "Nutze dafür ausschließlich das Tool standort_suchen. Halte dich an die Regeln aus dem Systemprompt."
)


class StandortVorschlag(BaseModel):
    """Ausgabe des Modells."""

    model_config = ConfigDict(extra="forbid")

    standort_code: str | None
    wunschregion_erfuellt: bool
    begruendung: str


class StandortErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.1)."""

    model_config = ConfigDict(extra="forbid")

    standort_code: str | None
    wunschregion_erfuellt: bool
    belege: list[Beleg]
    verworfen: list[Verworfen]


def standort_regel(fach: Any, region: Any) -> tuple[str | None, bool, list[Beleg]]:
    """Rechnet die Standortregel nur über `standort_suchen`. Gibt (Code, Wunsch erfüllt, Belege) zurück."""
    belege: list[Beleg] = []
    if not isinstance(fach, str) or not fach:
        belege.append(Beleg(aussage="keine bestätigte Fachrichtung", quelle=f"ergebnis:{VORGAENGER}"))
        return None, False, belege

    if isinstance(region, str) and region.strip():
        region = region.strip()
        in_region = standort_suchen(fach, region)
        # Der Wortlaut des Felds kommt nur in den Beleg, wenn das Tool ihn als Region kennt. Sonst stünde
        # beliebiger Fallinhalt (auch eine Personenangabe) im Ergebnis (B25-10).
        bekannt = "fehler" not in in_region
        aufruf = (
            f"tool:standort_suchen({kurz(fach, 20)}, {kurz(region, 20) if bekannt else 'unbekannte Region'})"
        )
        if not bekannt:
            belege.append(Beleg(aussage="Wunschregion ist keine bekannte Region", quelle=aufruf))
        elif not in_region.get("fachrichtung_gefunden"):
            belege.append(Beleg(aussage="Fachrichtung ist nicht hinterlegt", quelle=aufruf))
            return None, False, belege
        elif in_region["treffer"]:
            code = min(zeile["code"] for zeile in in_region["treffer"])
            belege.append(Beleg(aussage=f"Standort {code} liegt in der Wunschregion", quelle=aufruf))
            return code, True, belege
        else:
            belege.append(
                Beleg(aussage="kein Standort mit der Fachrichtung in der Wunschregion", quelle=aufruf)
            )
    else:
        belege.append(Beleg(aussage="keine Wunschregion angegeben", quelle="feld:wunschregion"))

    aufruf = f"tool:standort_suchen({kurz(fach, 20)}, null)"
    ueberall = standort_suchen(fach)
    if "fehler" in ueberall:
        belege.append(Beleg(aussage="Fachrichtung ist keine gültige Eingabe", quelle=aufruf))
        return None, False, belege
    if not ueberall.get("fachrichtung_gefunden"):
        belege.append(Beleg(aussage="Fachrichtung ist nicht hinterlegt", quelle=aufruf))
        return None, False, belege
    if not ueberall["treffer"]:
        belege.append(Beleg(aussage="kein Standort bietet die Fachrichtung an", quelle=aufruf))
        return None, False, belege
    code = min(zeile["code"] for zeile in ueberall["treffer"])
    belege.append(
        Beleg(aussage=f"Standort {code} hat den kleinsten Code mit der Fachrichtung", quelle=aufruf)
    )
    return code, False, belege


@register_mock(AGENT_NAME)
def _mock_router_standort(req: LLMRequest) -> dict[str, Any]:
    anfrage = json.loads(req.case_data["anfrage"])
    fach = anfrage.get("fachrichtung_code") or None
    region = anfrage.get("wunschregion") or None
    code, erfuellt, belege = standort_regel(fach, region)
    return {
        "standort_code": code,
        "wunschregion_erfuellt": erfuellt,
        "begruendung": "; ".join(beleg.aussage for beleg in belege),
    }


class IntakeRouterStandort(Agent):
    output_model = StandortErgebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload = case["payload"] if isinstance(case["payload"], dict) else {}
        fach = (self.results(task).get(VORGAENGER) or {}).get("fachrichtung_code")
        region = payload.get("wunschregion")
        region = region if isinstance(region, str) else None

        code, erfuellt, belege = standort_regel(fach, region)
        verworfen: list[Verworfen] = []
        if isinstance(fach, str) and fach:
            system, version = load_prompt(AGENT_NAME)
            vorschlag = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=INSTRUCTION,
                output_model=StandortVorschlag,
                prompt_version=version,
                case_data={
                    "anfrage": json.dumps(
                        {"fachrichtung_code": fach, "wunschregion": region or ""},
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                },
                tier=self.spec.tier or "worker",
                knowledge=regeln.load("eingang"),
                case_id=task.case_id,
                trace_id=task.trace_id,
                tools=tools_for("standort_suchen"),
            )
            # Das Tool-Ergebnis gilt. Jede Abweichung des Modells wird verworfen und genannt.
            if vorschlag.standort_code != code:
                verworfen.append(
                    Verworfen(
                        wert=kurz(vorschlag.standort_code),
                        grund=f"weicht vom Ergebnis von standort_suchen ab ({code})",
                    )
                )
            if vorschlag.wunschregion_erfuellt != erfuellt:
                verworfen.append(
                    Verworfen(
                        wert=f"wunschregion_erfuellt={vorschlag.wunschregion_erfuellt}",
                        grund="weicht vom Ergebnis von standort_suchen ab",
                    )
                )

        ergebnis = StandortErgebnis(
            standort_code=code, wunschregion_erfuellt=erfuellt, belege=belege, verworfen=verworfen
        )
        if code is None:
            return StepResult(outcome="fail", data=ergebnis.model_dump(), note="kein Standort gefunden")
        note = f"Standort {code}" + ("" if erfuellt else ", Wunschregion nicht erfüllt")
        return StepResult(data=ergebnis.model_dump(), note=note)


AGENT = IntakeRouterStandort
