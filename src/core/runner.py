"""Prozessstart: ein Prozess je Agentengruppe (Supervisor) oder die Engine.

    python -m src.core.runner --group ueberweisung
    python -m src.core.runner --engine

Der Supervisor führt die Agenten seiner Gruppe als asyncio-Tasks und führt Befehle aus der Liste
`control:<gruppe>` aus. Neustarts einzelner Agenten ordnet allein der Watchdog an (eine Stelle,
ein Protokoll). Der Supervisor startet von sich aus nur den Watchdog selbst neu; ganze Prozesse
startet Docker neu (`restart: unless-stopped`).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
import time

from src.core import messages as m
from src.core.agent import Agent, Context
from src.core.bus import Bus
from src.core.clock import SimClock
from src.core.config import Settings, get_settings
from src.core.engine import Engine
from src.core.limits import Limits
from src.core.llm import LLM
from src.core.playbook import PlaybookError, load_playbooks
from src.core.registry import GROUPS, load_registry, resolve_class
from src.core.store import Store

log = logging.getLogger("runner")

SELF_HEALING = "watchdog"  # einziger Agent, den der Supervisor ohne Befehl neu startet


def control_key(group: str) -> str:
    return f"control:{group}"


def proc_key(group: str) -> str:
    return f"hb:proc:{group}"


async def build_context(
    settings: Settings | None = None, redis=None, store: Store | None = None, **kwargs
) -> Context:
    settings = settings or get_settings()
    if redis is None:
        from redis.asyncio import Redis

        redis = Redis.from_url(settings.redis_url, decode_responses=True)
    store = store or Store(settings.db_path)
    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)
    return Context(
        settings=settings,
        redis=redis,
        bus=Bus(redis),
        store=store,
        clock=await SimClock.shared(redis, settings.time_factor),
        limits=limits,
        llm=LLM(settings, store, limits),
        registry=load_registry(settings.registry_path),
        **kwargs,
    )


class Supervisor:
    def __init__(self, ctx: Context, group: str) -> None:
        self.ctx = ctx
        self.group = group
        self.agents: dict[tuple[str, int], Agent] = {}
        self.tasks: dict[tuple[str, int], asyncio.Task] = {}
        self.killed: dict[tuple[str, int], float] = {}
        self.failed: dict[str, str] = {}
        self.abandoned: list[asyncio.Task] = []
        self._last_self_heal = 0.0
        self._stop = asyncio.Event()
        self._last_status = 0.0

    def stop(self) -> None:
        self._stop.set()

    def _start(self, name: str, replica: int, restarts: int = 0) -> None:
        spec = self.ctx.registry.get(name)
        try:
            cls, is_stub = resolve_class(spec)
            agent = cls(self.ctx, spec, replica)
        except Exception as exc:  # defektes Agentenmodul darf nicht die ganze Gruppe mitreißen
            log.exception("Agent %s lässt sich nicht starten", name)
            self.failed[name] = f"Start fehlgeschlagen: {type(exc).__name__}: {exc}"[:300]
            return
        self.failed.pop(name, None)
        agent.is_stub = is_stub or cls.is_stub
        agent.restarts = restarts
        self.agents[(name, replica)] = agent
        self.tasks[(name, replica)] = asyncio.create_task(agent.run(), name=f"agent-{name}-{replica}")
        self.killed.pop((name, replica), None)

    async def _cancel(self, key: tuple[str, int]) -> None:
        """Task abbrechen und höchstens `cancel_grace_s` auf ihr Ende warten. Nimmt sie den Abbruch
        nicht an (genau das macht einen Agenten „hängend“), wird sie aufgegeben statt die ganze
        Gruppe anzuhalten. Sie kann dann noch zu Ende laufen; doppelte Arbeit fängt die Idempotenz ab."""
        task = self.tasks.get(key)
        if task and not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=self.ctx.extras.get("cancel_grace_s", 1.0))
            if not task.done():
                # Die alte Instanz soll nach ihrem laufenden Schritt enden und nicht als zweiter
                # Agent mit demselben Consumer-Namen weiterlesen (B09-11).
                # Ohne Lebenszeichen, damit sie das der neuen Instanz nicht überschreibt (NP09-7).
                agent = self.agents.get(key)
                if agent is not None:
                    try:
                        agent.retire()
                    except Exception:  # ein Fehler hier darf die Gruppe nicht beenden (NP09-10)
                        log.exception("Agent %s: retire() fehlgeschlagen", key[0])
                self.abandoned.append(task)
                log.error("Agent %s nimmt den Abbruch nicht an, Task wird aufgegeben", key[0])
        self.abandoned = [t for t in self.abandoned if not t.done()]

    async def restart(self, name: str, replica: int = 0, reason: str = "") -> None:
        key = (name, replica)
        if key not in self.agents:
            return
        restarts = self.agents[key].restarts + 1
        await self._cancel(key)
        self._start(name, replica, restarts)
        if name in self.failed:
            # Nichts behaupten, was nicht stimmt: Der Agent läuft nicht.
            log.error("Neustart von %s gescheitert (%s): %s", name, reason, self.failed[name])
            await self.ctx.emit(
                m.OPS_ALERT,
                "supervisor",
                {
                    "art": "neustart-gescheitert",
                    "agent": name,
                    "replica": replica,
                    "grund": self.failed[name],
                },
            )
            return
        log.warning("Agent %s neu gestartet (%s), Neustart Nr. %s", name, reason, restarts)
        await self.ctx.emit(
            m.AGENT_RESTARTED,
            "supervisor",
            {"agent": name, "replica": replica, "grund": reason, "neustarts": restarts},
        )

    async def kill(self, name: str, replica: int = 0) -> None:
        """Agenten hart beenden, ohne Neustart (für Chaos-Tests). Den Neustart ordnet der Watchdog an."""
        key = (name, replica)
        if key in self.agents:
            self.killed[key] = time.monotonic()
            await self._cancel(key)
            log.warning("Agent %s beendet (kill)", name)

    async def _command(self, raw: str) -> None:
        try:
            cmd = json.loads(raw)
            action, name, replica = cmd["cmd"], cmd.get("agent", ""), int(cmd.get("replica", 0))
        except (ValueError, KeyError, TypeError):
            log.warning("Unlesbarer Steuerbefehl: %r", raw)
            return
        if action == "restart":
            await self.restart(name, replica, cmd.get("grund", "Watchdog"))
        elif action == "kill":
            await self.kill(name, replica)
        elif action == "crash":
            log.error("Prozess %s wird auf Befehl hart beendet (Chaos-Test)", self.group)
            os._exit(1)

    def _write_status(self) -> None:
        for name, detail in self.failed.items():
            self.ctx.store.set_agent_status(
                name, self.group, "ausgefallen", last_seen_real=time.time(), detail=detail
            )
        for (name, replica), agent in self.agents.items():
            if replica != 0:
                continue
            task = self.tasks[(name, replica)]
            status, detail = agent.status, agent.detail
            if task.done():
                status = "ausgefallen"
                if not task.cancelled() and task.exception() is not None:
                    detail = f"{type(task.exception()).__name__}: {task.exception()}"[:300]
            if agent.is_stub:
                detail = f"[Stub] {detail}".strip()
            self.ctx.store.set_agent_status(
                name,
                self.group,
                status,
                restarts=agent.restarts,
                processed=agent.processed,
                errors=agent.errors,
                last_seen_real=time.time(),
                detail=detail,
            )

    async def run(self) -> None:
        ctx = self.ctx
        await ctx.redis.delete(
            control_key(self.group)
        )  # alte Befehle aus einem früheren Prozessleben verwerfen
        for spec in ctx.registry.group(self.group):
            # Neustart-Zähler überlebt auch einen Absturz des ganzen Prozesses.
            previous = ctx.store.one("SELECT restarts FROM agent_status WHERE agent=?", (spec.name,))
            for replica in range(spec.replicas):
                self._start(spec.name, replica, previous["restarts"] if previous else 0)
        log.info("Gruppe %s: %s Agenten gestartet", self.group, len(self.tasks))
        block_s = max(0.02, ctx.read_block_ms / 1000)
        try:
            while not self._stop.is_set():
                item = await ctx.redis.blpop(control_key(self.group), timeout=block_s)
                if item:
                    await self._command(item[1])
                await self._heal_watchdog()
                await ctx.redis.set(
                    proc_key(self.group), json.dumps({"ts": time.time(), "agents": len(self.tasks)}), ex=120
                )
                if time.monotonic() - self._last_status > ctx.extras.get("status_interval_s", 3.0):
                    self._last_status = time.monotonic()
                    self._write_status()
        finally:
            await self.shutdown()

    async def _heal_watchdog(self) -> None:
        """Der Watchdog ist der einzige Agent, den der Supervisor ohne Befehl neu startet, auch nach
        einem gezielten `kill` (dann nach kurzer Frist) und auch, wenn er hängt. Zwischen zwei
        Neustarts liegt eine Pause, damit ein defekter Watchdog keine Schleife dreht."""
        stale_s = self.ctx.settings.stale_after_s
        pause = self.ctx.extras.get("self_heal_pause_s", max(1.0, stale_s))
        now = time.monotonic()
        for key, task in list(self.tasks.items()):
            if key[0] != SELF_HEALING or self._stop.is_set() or now - self._last_self_heal < pause:
                continue
            agent = self.agents[key]
            killed_at = self.killed.get(key)
            dead = task.done() and (killed_at is None or now - killed_at > 2 * stale_s)
            limit = self.ctx.settings.step_timeout_s + 30
            hung = not task.done() and agent.busy_since is not None and time.time() - agent.busy_since > limit
            if dead or hung:
                self._last_self_heal = now
                await self.restart(key[0], key[1], "Watchdog ausgefallen" if dead else "Watchdog hängt")

    async def shutdown(self, grace_s: float = 30.0) -> None:
        """Sauberes Beenden: laufende Schritte zu Ende bringen, dann stoppen."""
        for agent in self.agents.values():
            agent.stop()
        pending = [t for t in self.tasks.values() if not t.done()]
        if pending:
            _done, still = await asyncio.wait(pending, timeout=self.ctx.extras.get("grace_s", grace_s))
            for task in still:
                task.cancel()
            if still:
                await asyncio.wait(still, timeout=self.ctx.extras.get("cancel_grace_s", 5.0))
        with contextlib.suppress(Exception):
            self._write_status()


def _install_signals(stop) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop)


async def run_group(group: str) -> None:
    ctx = await build_context()
    supervisor = Supervisor(ctx, group)
    _install_signals(supervisor.stop)
    await supervisor.run()


async def run_engine() -> int:
    ctx = await build_context()
    try:
        playbooks = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())
    except PlaybookError as exc:
        log.error("%s", exc)
        return 2
    log.info("Engine: %s Playbooks geprüft: %s", len(playbooks), ", ".join(sorted(playbooks)))
    engine = Engine(ctx, playbooks)
    _install_signals(engine.stop)
    await engine.run()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Startet eine Agentengruppe oder die Engine.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--group", choices=GROUPS)
    target.add_argument("--engine", action="store_true")
    target.add_argument("--check", action="store_true", help="Nur Registry und Playbooks prüfen")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.check:
        settings = get_settings()
        registry = load_registry(settings.registry_path)
        try:
            playbooks = load_playbooks(settings.playbook_dir, registry.names())
        except PlaybookError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"OK: {len(registry.agents)} Agenten, {len(playbooks)} Playbooks")
        return 0
    if args.engine:
        return asyncio.run(run_engine())
    asyncio.run(run_group(args.group))
    return 0


if __name__ == "__main__":
    sys.exit(main())
