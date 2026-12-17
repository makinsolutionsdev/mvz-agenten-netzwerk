"""ueb-fristen-waechter (T42): läuft als `on_timeout`-Behandler des Befundrücklaufs.

Regelbasiert, ohne Modell. Der Wächter entscheidet nichts: Er hält fest, dass die Frist abgelaufen
ist, und „erinnert“ als Mock (es verlässt keine Nachricht das System). Danach geht der Fall laut
Playbook weiter.

Zwei Fristen, die offen nebeneinander stehen:
- Die Frist, deren Ablauf diesen Lauf auslöst, steht im Playbook (`timeout`) und wird von der
  Engine auf der simulierten Uhr überwacht. Ruft die Engine den Wächter mit `anlass: on_timeout`,
  ist `frist_ueberschritten` wahr.
- `frist_tage` ist die Befundfrist der Fachrichtung aus `ueberweisungsregel`. Sie wird nie geschätzt;
  ohne bestätigte Fachrichtung oder ohne Regel bleibt sie `null` („nicht gefunden“).
Weichen beide ab, steht das in `belege`.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from src.agents.ueberweisung import _hilfen_b19 as h
from src.core.agent import Agent
from src.core.messages import StepResult, Task


class Fristlauf(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frist_ueberschritten: bool
    frist_tage: int | None
    erinnerung_mock: bool
    tage_seit_versand: int | None
    belege: list[str]


class UebFristenWaechter(Agent):
    output_model = Fristlauf

    async def handle(self, task: Task) -> StepResult:
        results = self.results(task)
        belege: list[str] = []

        fach = h.bestaetigte_fachrichtung(results)
        regel = h.regel(fach)
        frist_tage = regel["befund_frist_tage"] if regel else None
        if not isinstance(frist_tage, int) or isinstance(frist_tage, bool):
            frist_tage = None
        if fach is None:
            belege.append(f"{h.MATCHER}.fachrichtung_code: von fachrichtung_suchen nicht bestätigt")
        elif frist_tage is None:
            belege.append(f"ueberweisungsregel({fach}): nicht gefunden")
        else:
            belege.append(f"ueberweisungsregel({fach}): befund_frist_tage={frist_tage}")

        start = h.versand_zeit(self.ctx.store, task.case_id)
        tage = int((self.ctx.clock.now() - start) // h.TAG_S) if start is not None else None
        if tage is not None:
            belege.append(f"simulierte Uhr: {tage} Tage seit dem Versand (Mock)")

        if task.payload.get("anlass") == "on_timeout":
            ueberschritten = True
            belege.append("Engine: Frist des Playbooks abgelaufen (on_timeout)")
            if frist_tage is not None and tage is not None and tage < frist_tage:
                belege.append("Hinweis: Frist des Playbooks ist kürzer als die Befundfrist der Regel")
        else:
            ueberschritten = frist_tage is not None and tage is not None and tage >= frist_tage

        return StepResult(
            data={
                "frist_ueberschritten": ueberschritten,
                "frist_tage": frist_tage,
                "erinnerung_mock": ueberschritten,
                "tage_seit_versand": tage,
                "belege": belege,
            },
            note=(
                "Frist überschritten, Erinnerung als Mock (keine Nachricht verlässt das System)"
                if ueberschritten
                else "Frist nicht überschritten, keine Erinnerung"
            ),
        )


AGENT = UebFristenWaechter
