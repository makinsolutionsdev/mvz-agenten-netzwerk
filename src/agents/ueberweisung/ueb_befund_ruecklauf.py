"""ueb-befund-ruecklauf (T42): wartet auf den Befund und ordnet ihn dem Fall zu.

Warten: Der Agent blockiert nie. Ist der Befund noch nicht da, stellt er den Auftrag mit
`Defer(due_sim)` auf die simulierte Uhr zurück. Die Zurückstellung liegt in Redis und übersteht
einen Neustart. Die Frist (14 Tage) steht im Playbook und wird von der Engine überwacht; läuft sie
ab, ruft die Engine `ueb-fristen-waechter`. Dieser Agent kennt die Frist nicht und braucht sie nicht.

Der Rücklauf ist simuliert, im Mock wie im Live-Modus: Das Beispielsystem hat keine Gegenstelle.
`ruecklauf_plan(case_id)` legt deterministisch fest, ob nach 1 bis 10 simulierten Tagen ein Befund
kommt, ob ein Irrläufer kommt (Befund mit fremden Kennungen) oder nie etwas. Gezählt wird ab dem
gespeicherten Versand-Schritt, ersatzweise ab dem Auftrag.

Nur für eine tatsächlich versendete Überweisung (B26-2): Meldet das Ergebnis des Versand-Schritts nicht
`versendet: true` mit einer `nachricht_id`, endet der Agent sofort mit `fail`, ohne Modellaufruf und
ohne Zurückstellen. Für etwas, das nie versendet wurde, gibt es keinen Befund und keinen Abschluss.

Zuordnung: Erst wenn ein Befund vorliegt, wird das Modell gefragt (`llm.call`), und nur mit
Kennungen in Datenblöcken, nie mit Freitext. Danach vergleicht der Agent die Kennungen selbst im
Code. Zugeordnet wird nur, wenn Code UND Modell übereinstimmen; bei Zweifel nicht. Ein nicht
zuordenbarer Befund wird einmal als `ops.alert` gemeldet, und der Agent wartet weiter.

Ergebnis ohne Klarnamen und ohne Pseudonym: `belege` nennt nur die Namen der Kennungen.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.ueberweisung import _hilfen_b19 as h
from src.core import messages as m
from src.core.agent import Agent, Defer
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "ueb-befund-ruecklauf"
INSTRUCTION = (
    "Prüfe, ob der zurückgelaufene Befund eindeutig zu dem Fall gehört. Vergleiche dafür nur die "
    "Kennungen aus den Datenblöcken 'fall_kennungen' und 'befund_kennungen' nach den Regeln aus dem "
    "Systemprompt."
)


class Zuordnung(BaseModel):
    """Ausgabe des Modells."""

    model_config = ConfigDict(extra="forbid")

    passt: bool
    abweichende_kennungen: list[str]


class Ruecklauf(BaseModel):
    model_config = ConfigDict(extra="forbid")

    befund_eingegangen: bool
    tage: int | None
    zuordnung_eindeutig: bool
    belege: list[str]


def abweichungen(fall: dict[str, Any], befund: dict[str, Any]) -> list[str]:
    """Namen der Kennungen des Falls, die im Befund fehlen oder nicht zeichengenau gleich sind.
    Ohne Fallkennung ist nichts eindeutig."""
    namen = [name for name, wert in fall.items() if not isinstance(wert, str) or befund.get(name) != wert]
    if not fall.get("fall_kennung") and "fall_kennung" not in namen:
        namen.append("fall_kennung")
    return namen


@register_mock(AGENT_NAME)
def _mock_befund_ruecklauf(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus den Datenblöcken: zeichengenauer Vergleich der Kennungen."""
    try:
        fall = json.loads(req.case_data["fall_kennungen"])
        befund = json.loads(req.case_data["befund_kennungen"])
    except (KeyError, ValueError):
        return {"passt": False, "abweichende_kennungen": ["unlesbar"]}
    if not isinstance(fall, dict) or not isinstance(befund, dict):
        return {"passt": False, "abweichende_kennungen": ["unlesbar"]}
    namen = abweichungen(fall, befund)
    return {"passt": not namen, "abweichende_kennungen": namen}


def simulierter_befund(fall: dict[str, str], plan: h.RuecklaufPlan) -> dict[str, str]:
    """Kopf des simulierten Befunds. Ein Irrläufer trägt erkennbar fremde, erfundene Kennungen."""
    if plan.art == "irrlaeufer":
        return {name: f"FREMD-{name.upper()}-000000" for name in fall}
    return dict(fall)


class UebBefundRuecklauf(Agent):
    output_model = Ruecklauf

    def _kennungen(self, task: Task) -> dict[str, str]:
        """Kennungen des Falls: Fallkennung, Pseudonym (falls vorhanden), Kennung der Mock-Nachricht
        (falls der Versand sie geliefert hat). Nur Texte; alles andere zählt als nicht vorhanden."""
        fall = {"fall_kennung": task.case_id}
        pseudonym = self.case(task)["payload"].get("pseudonym")
        if isinstance(pseudonym, str) and pseudonym:
            fall["pseudonym"] = pseudonym
        versand = self.results(task).get(h.VERSAND)
        nachricht = versand.get("nachricht_id") if isinstance(versand, dict) else None
        if isinstance(nachricht, str) and nachricht:
            fall["nachricht_id"] = nachricht
        return fall

    async def _melde_irrlaeufer(self, task: Task) -> None:
        """Genau eine Meldung je Fall und Schritt, auch wenn der Auftrag mehrfach zugestellt oder der
        Schritt wiederholt wird: Der Merker nimmt die Schrittkennung ohne den Zähler der Wiederholung
        („8:ueb-befund-ruecklauf#1“ wird zu „8:ueb-befund-ruecklauf“, B26-14)."""
        key = f"ueb:befund:nicht-zuordenbar:{task.case_id}:{task.step.split('#', 1)[0]}"
        if await self.ctx.redis.set(key, "1", nx=True, ex=int(h.MAX_WARTETAGE * h.TAG_S)):
            await self.ctx.emit(
                m.OPS_ALERT,
                self.name,
                {"art": "befund-nicht-zuordenbar", "schritt": task.step, "mock": True},
                case_id=task.case_id,
                trace_id=task.trace_id,
            )

    def _kein_befund(self, tage: int | None, belege: list[str]) -> StepResult:
        if tage is None:
            note = "Kein Befundrücklauf: Die Überweisung wurde nicht versendet"
        else:
            note = f"Kein zuordenbarer Befund nach {tage} simulierten Tagen"
        return StepResult(
            outcome="fail",
            data={"befund_eingegangen": False, "tage": tage, "zuordnung_eindeutig": False, "belege": belege},
            note=note,
        )

    async def handle(self, task: Task) -> StepResult:
        if not h.tatsaechlich_versendet(self.results(task).get(h.VERSAND)):
            return self._kein_befund(
                None, [f"{h.VERSAND}: kein Ergebnis mit versendet=true und nachricht_id, daher kein Rücklauf"]
            )
        plan = h.ruecklauf_plan(task.case_id)
        start = h.versand_zeit(self.ctx.store, task.case_id)
        if start is None:
            if task.created_sim <= 0:
                raise ValueError("Beginn der Wartezeit unbekannt: weder Versand-Schritt noch created_sim")
            start = task.created_sim
        now = self.ctx.clock.now()
        gewartet = int((now - start) // h.TAG_S)
        ende = start + h.MAX_WARTETAGE * h.TAG_S

        if plan.tage is None:
            if now >= ende:
                return self._kein_befund(gewartet, ["simulierter Rücklauf: kein Befund eingegangen"])
            raise Defer(ende, "kein Befund eingegangen")
        faellig = start + plan.tage * h.TAG_S
        if now < faellig:
            raise Defer(faellig, "Befund noch nicht eingegangen")

        fall = self._kennungen(task)
        befund = simulierter_befund(fall, plan)
        system, version = load_prompt(AGENT_NAME)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Zuordnung,
            prompt_version=version,
            case_data={
                "fall_kennungen": json.dumps(fall, ensure_ascii=False, sort_keys=True),
                "befund_kennungen": json.dumps(befund, ensure_ascii=False, sort_keys=True),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("ueberweisung"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        # Der Vergleich im Code entscheidet mit: Das Modell kann eine Zuordnung nur verhindern, nie erzwingen.
        abweichend = abweichungen(fall, befund)
        eindeutig = not abweichend and antwort.passt is True
        belege = [f"simulierter Rücklauf: Befund nach {plan.tage} Tagen (simulierte Uhr)"]
        belege.append(
            "Kennungen im Code verglichen: "
            + (
                f"abweichend {', '.join(sorted(abweichend))}"
                if abweichend
                else f"gleich {', '.join(sorted(fall))}"
            )
        )
        belege.append(f"Modell: passt={antwort.passt}")
        if eindeutig:
            return StepResult(
                data={
                    "befund_eingegangen": True,
                    "tage": plan.tage,
                    "zuordnung_eindeutig": True,
                    "belege": belege,
                },
                note=f"Befund nach {plan.tage} simulierten Tagen zugeordnet",
            )
        # Zweifel: nicht zuordnen, melden, weiter warten. Die Frist im Playbook greift.
        await self._melde_irrlaeufer(task)
        if now >= ende:
            return self._kein_befund(gewartet, belege)
        raise Defer(ende, "eingegangener Befund nicht eindeutig zuordenbar")


AGENT = UebBefundRuecklauf
