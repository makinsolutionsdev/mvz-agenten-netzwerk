"""gen-ueberweisung-diktat (Grundform, Phase 1): speist synthetische Überweisungen ein.

Nur damit das Gerüst einen Fallstrom hat. Diese Grundform nutzt feste, frei erfundene Bausteine
und noch kein Modell; Auftrag T31 ersetzt sie durch den vollständigen Generator (auch Diktate).
Alle Daten sind synthetisch. Keine echten Personen, Praxen oder Kassennummern.
"""

from __future__ import annotations

import random
import time

from src.core.agent import Agent
from src.core.messages import StepResult, Task

FACH = ["Kardiologie", "Orthopädie", "Dermatologie", "Neurologie", "Gastroenterologie"]
ANLASS = [
    "Belastungsdyspnoe seit einigen Wochen, Abklärung erbeten",
    "Anhaltende Knieschmerzen rechts nach Sport, Bildgebung erbeten",
    "Unklare Hautveränderung am Unterarm, Mitbeurteilung erbeten",
    "Wiederkehrende Kopfschmerzen, neurologische Abklärung erbeten",
    "Oberbauchbeschwerden, weitere Diagnostik erbeten",
]


class GenUeberweisungGrundform(Agent):
    tick_interval_s = 1.0

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.rng = random.Random(20261217)  # noqa: S311 - reproduzierbare Testdaten, keine Kryptografie
        self.count = 0
        self.next_at = time.monotonic() + 2.0

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Generator bearbeitet keine Fallschritte"})

    async def tick(self) -> None:
        rate = self.ctx.settings.cases_per_hour / 3  # drei Generatoren teilen sich den Fallstrom
        if rate <= 0 or time.monotonic() < self.next_at:
            return
        self.next_at = time.monotonic() + 3600 / rate
        if await self.ctx.overloaded():
            self._set("bereit", "Backpressure: Einspeisung pausiert")
            return
        self.count += 1
        index = self.rng.randrange(len(FACH))
        await self.ctx.new_case(
            "ueberweisung",
            {
                "synthetisch": True,
                "patient": {
                    "pseudonym": f"SYN-P-{self.count:05d}",
                    "geburtsjahr": self.rng.randint(1940, 2005),
                },
                "zuweiser": f"Synthetische Hausarztpraxis {self.rng.randint(1, 20):02d}",
                "ziel_fachrichtung": FACH[index],
                "freitext": ANLASS[index],
                "eingang_sim": self.ctx.clock.iso(),
            },
            source=self.name,
        )


AGENT = GenUeberweisungGrundform
