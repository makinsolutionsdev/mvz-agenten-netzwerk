"""Watchdog (Grundform, Phase 1): erkennt ausgefallene und hängende Agenten und ordnet Neustarts an.

Regelbasiert, kein Modellaufruf. Jeder Agent schreibt regelmäßig ein Lebenszeichen nach Redis.
Ein Agent gilt als ausgefallen, wenn das Lebenszeichen fehlt oder älter als `stale_after_s` ist,
und als hängend, wenn sein laufender Versuch länger dauert als der Schritt-Timeout erlaubt.
Dann schickt der Watchdog dem Supervisor der Gruppe den Befehl zum Neustart. Unbestätigte
Nachrichten des Agenten bleiben in Redis pending und werden nach dem Neustart zuerst bearbeitet.

Der Watchdog ist die einzige Stelle, die Neustarts einzelner Agenten anordnet. Er selbst wird
vom Supervisor seiner Gruppe neu gestartet.

Grenzen, die er nicht selbst heilen kann, meldet er als `ops.alert`:
- Ein Agent fällt immer wieder aus (Neustarts werden dann mit wachsendem Abstand versucht).
- Ein ganzer Prozess antwortet nicht (das ist Sache von Docker; Befehle würden sich nur stapeln).
"""

from __future__ import annotations

import json
import time

from src.core import messages as m
from src.core.agent import Agent, hb_key
from src.core.messages import StepResult, Task
from src.core.runner import control_key, proc_key

ALERT_AFTER = 3  # Neustarts im Fenster, ab denen gemeldet wird
WINDOW_S = 300.0
MAX_COOLDOWN_S = 300.0
PROC_STALE_S = 20.0


class Watchdog(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.tick_interval_s = ctx.settings.heartbeat_s
        self.started = time.time()
        self.history: dict[tuple[str, int], list[float]] = {}
        self.proc_alert: dict[str, float] = {}

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Watchdog bearbeitet keine Fallschritte"})

    async def _group_down(self, group: str, now: float) -> bool:
        raw = await self.ctx.redis.get(proc_key(group))
        age = now - json.loads(raw)["ts"] if raw else None
        if age is not None and age <= max(PROC_STALE_S, 3 * self.ctx.settings.stale_after_s):
            return False
        if now - self.proc_alert.get(group, 0.0) > 60.0:
            self.proc_alert[group] = now
            await self.ctx.emit(
                m.OPS_ALERT,
                self.name,
                {"art": "prozess-ausgefallen", "gruppe": group, "hinweis": "Neustart ist Sache von Docker"},
            )
        return True

    async def tick(self) -> None:
        settings = self.ctx.settings
        now = time.time()
        if now - self.started < settings.stale_after_s:
            return  # Anlaufzeit: Agenten dürfen erst ihr erstes Lebenszeichen senden
        down: dict[str, bool] = {}
        for spec in self.ctx.registry.agents:
            if spec.name == self.name:
                continue
            for replica in range(spec.replicas):
                raw = await self.ctx.redis.get(hb_key(spec.name, replica))
                beat = json.loads(raw) if raw else None
                if beat and beat.get("status") == "gestoppt":
                    continue  # sauber beendet, z. B. beim Herunterfahren
                age = now - beat["ts"] if beat else None
                busy = beat.get("busy_since") if beat else None
                hung = busy is not None and now - busy > settings.step_timeout_s + 30
                if age is not None and age <= settings.stale_after_s and not hung:
                    continue
                if spec.group not in down:
                    down[spec.group] = await self._group_down(spec.group, now)
                if down[spec.group]:
                    continue  # ganzer Prozess weg: keine Befehle stapeln
                key = (spec.name, replica)
                recent = [t for t in self.history.get(key, []) if now - t < WINDOW_S]
                cooldown = min(MAX_COOLDOWN_S, 2 * settings.stale_after_s * 2 ** max(0, len(recent) - 1))
                if recent and now - recent[-1] < cooldown:
                    continue  # Neustart läuft bereits oder Abstand wächst nach wiederholtem Ausfall
                recent.append(now)
                self.history[key] = recent
                if hung:
                    grund = f"hängt seit {now - busy:.0f}s in einem Schritt"
                elif age is None:
                    grund = "kein Lebenszeichen"
                else:
                    grund = f"Lebenszeichen {age:.1f}s alt"
                await self.ctx.emit(
                    m.AGENT_STALE, self.name, {"agent": spec.name, "replica": replica, "grund": grund}
                )
                if len(recent) == ALERT_AFTER:
                    await self.ctx.emit(
                        m.OPS_ALERT,
                        self.name,
                        {
                            "art": "agent-fehlerhaeufung",
                            "agent": spec.name,
                            "neustarts_im_fenster": len(recent),
                        },
                    )
                await self.ctx.redis.rpush(
                    control_key(spec.group),
                    json.dumps({"cmd": "restart", "agent": spec.name, "replica": replica, "grund": grund}),
                )


AGENT = Watchdog
