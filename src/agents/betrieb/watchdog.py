"""Watchdog (Grundform, Phase 1): erkennt ausgefallene Agenten und ordnet Neustarts an.

Regelbasiert, kein Modellaufruf. Jeder Agent schreibt regelmäßig ein Lebenszeichen nach Redis.
Fehlt es oder ist es älter als `stale_after_s`, schickt der Watchdog dem Supervisor der Gruppe
den Befehl zum Neustart. Unbestätigte Nachrichten des Agenten bleiben in Redis pending und werden
nach dem Neustart zuerst bearbeitet; es geht nichts verloren.

Der Watchdog ist die einzige Stelle, die Neustarts einzelner Agenten anordnet. Er selbst wird
vom Supervisor seiner Gruppe neu gestartet.
"""

from __future__ import annotations

import json
import time

from src.core import messages as m
from src.core.agent import Agent, hb_key
from src.core.messages import StepResult, Task
from src.core.runner import control_key


class Watchdog(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.tick_interval_s = ctx.settings.heartbeat_s
        self.started = time.time()
        self.commanded: dict[tuple[str, int], float] = {}

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Watchdog bearbeitet keine Fallschritte"})

    async def tick(self) -> None:
        settings = self.ctx.settings
        now = time.time()
        if now - self.started < settings.stale_after_s:
            return  # Anlaufzeit: Agenten dürfen erst ihr erstes Lebenszeichen senden
        for spec in self.ctx.registry.agents:
            for replica in range(spec.replicas):
                if spec.name == self.name:
                    continue
                raw = await self.ctx.redis.get(hb_key(spec.name, replica))
                beat = json.loads(raw) if raw else None
                if beat and beat.get("status") == "gestoppt":
                    continue  # sauber beendet, z. B. beim Herunterfahren
                age = now - beat["ts"] if beat else None
                if age is not None and age <= settings.stale_after_s:
                    continue
                key = (spec.name, replica)
                if now - self.commanded.get(key, 0.0) < 2 * settings.stale_after_s:
                    continue  # Neustart läuft bereits
                self.commanded[key] = now
                grund = "kein Lebenszeichen" if age is None else f"Lebenszeichen {age:.1f}s alt"
                await self.ctx.emit(
                    m.AGENT_STALE, self.name, {"agent": spec.name, "replica": replica, "grund": grund}
                )
                await self.ctx.redis.rpush(
                    control_key(spec.group),
                    json.dumps({"cmd": "restart", "agent": spec.name, "replica": replica, "grund": grund}),
                )


AGENT = Watchdog
