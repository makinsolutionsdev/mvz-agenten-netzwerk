"""Basisklasse aller Laufzeit-Agenten.

Ablauf je Nachricht:
  lesen → Heartbeat → Idempotenz-Check (case_id + step) → bearbeiten → validieren →
  speichern → Ereignis senden → ack

Garantien:
- At-least-once vom Bus, genau ein gespeichertes Ergebnis je (case_id, step) durch den
  UNIQUE-Schlüssel im Speicher. Eine doppelt zugestellte Nachricht erzeugt kein zweites Ergebnis.
- XACK erst nach gespeichertem, validiertem Ergebnis und gesendetem Ereignis. Stirbt der Agent
  vorher, bleibt die Nachricht pending und wird nach dem Neustart erneut bearbeitet.
- Fehler: bis zu `max_retries` Versuche mit exponentiellem Backoff und Jitter, danach
  Dead-Letter-Queue mit Grund und Ereignis an die Engine.
- Drosselung (Budget, Rate-Limit, Circuit Breaker) ist kein Fehler: Der Agent wartet und
  versucht es erneut, ohne Versuche zu verbrauchen.

Laufzeit-Agenten starten keine Subagenten. Mehr Durchsatz gibt es nur über Replikate
(mehrere Consumer derselben Gruppe auf demselben Stream).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError

from src.core import messages as m
from src.core.bus import EVENTS, Bus, agent_stream, group_name
from src.core.clock import SimClock
from src.core.config import Settings
from src.core.limits import Limits, LLMUnavailable
from src.core.llm import LLM
from src.core.messages import Event, StepResult, Task
from src.core.registry import AgentSpec, Registry
from src.core.store import Store

log = logging.getLogger("agent")


INTAKE_PAUSE_KEY = "ops:orchestrator:einspeisung_pause_bis"
INTAKE_PAUSE_MAX_S = 600.0


def hb_key(name: str, replica: int = 0) -> str:
    return f"hb:{name}:{replica}"


class Defer(Exception):  # noqa: N818 - kein Fehler, sondern Steuerfluss
    """Der Schritt kann erst zu einer späteren simulierten Zeit weiterlaufen (z. B. Befundrücklauf).
    Die Nachricht wird zurückgestellt und bei Fälligkeit erneut zugestellt."""

    def __init__(self, due_sim: float, reason: str = "") -> None:
        super().__init__(reason)
        self.due_sim = due_sim
        self.reason = reason


@dataclass
class Context:
    """Alles, was ein Agent von der Plattform bekommt."""

    settings: Settings
    redis: Any
    bus: Bus
    store: Store
    clock: SimClock
    limits: Limits
    llm: LLM
    registry: Registry
    read_block_ms: int = 1000
    extras: dict[str, Any] = field(default_factory=dict)

    async def new_case(self, case_type: str, payload: dict, source: str, case_id: str | None = None) -> str:
        """Legt einen Fall an und meldet ihn. Die Engine wählt das Playbook."""
        case_id = case_id or m.new_id()[:16]
        trace_id = m.new_id()
        now = self.clock.now()
        if not self.store.create_case(case_id, case_type, trace_id, payload, now, source):
            return case_id  # Fall gibt es schon: kein zweites case.created (Engine holt Verwaiste nach)
        await self.bus.publish(
            Event(
                case_id=case_id,
                trace_id=trace_id,
                playbook="",
                step="",
                type=m.CASE_CREATED,
                agent=source,
                data={"type": case_type},
                ts_sim=now,
                ts_real=time.time(),
            )
        )
        return case_id

    async def emit(
        self, type_: str, agent: str, data: dict | None = None, case_id: str = "", trace_id: str = ""
    ) -> None:
        """Betriebsereignis ohne Schrittbezug (z. B. ops.alert)."""
        await self.bus.publish(
            Event(
                case_id=case_id,
                trace_id=trace_id,
                playbook="",
                step="",
                type=type_,
                agent=agent,
                data=data or {},
                ts_sim=self.clock.now(),
                ts_real=time.time(),
            )
        )

    async def max_backlog(self) -> int:
        """Größter Rückstau über alle Agenten-Streams und die Ereignisse der Engine (für Backpressure
        der Generatoren). Jeder neue Fall ist zuerst ein Ereignis, das die Engine lesen muss: Kommt
        sie nicht nach, darf die Einspeisung den Stau nicht vergrößern (B13-2)."""
        worst = await self.bus.backlog(EVENTS, group_name("engine"))
        for spec in self.registry.agents:
            worst = max(worst, await self.bus.backlog(agent_stream(spec.name), group_name(spec.name)))
        return worst

    async def overloaded(self) -> bool:
        if await self.intake_paused():
            return True
        return await self.max_backlog() >= self.settings.backpressure_max_len

    async def intake_paused(self) -> bool:
        """Vom Orchestrator angeordnete Pause der Einspeisung (Runbooks rueckstau, budget-knapp,
        api-stoerung). Der Schlüssel trägt das Ende in echter Zeit. Grenze im Kern: Eine Pause wirkt
        höchstens INTAKE_PAUSE_MAX_S ab jetzt, auch wenn ein größerer Wert im Schlüssel steht."""
        try:
            until = float(await self.redis.get(INTAKE_PAUSE_KEY) or 0)
        except (TypeError, ValueError):
            return False
        now = time.time()
        return now < until <= now + INTAKE_PAUSE_MAX_S


class Agent:
    """Ein Agent bearbeitet genau einen Schritt. Unterklassen überschreiben `handle`."""

    # Pydantic-Modell des Ergebnisses; None = keine zusätzliche Validierung.
    output_model: ClassVar[type[BaseModel] | None] = None
    # > 0: `tick()` wird in diesem Abstand (echte Sekunden) aufgerufen.
    tick_interval_s: ClassVar[float] = 0.0
    is_stub: ClassVar[bool] = False

    def __init__(self, ctx: Context, spec: AgentSpec, replica: int = 0) -> None:
        self.ctx = ctx
        self.spec = spec
        self.name = spec.name
        self.replica = replica
        self.stream = agent_stream(spec.name)
        self.group = group_name(spec.name)
        self.consumer = f"{spec.name}-{replica}"
        self.status = "startet"
        self.detail = ""
        self.processed = 0
        self.errors = 0
        self.restarts = 0
        self._stop = asyncio.Event()
        self._last_tick = 0.0
        self._last_claim = 0.0
        self.busy_since: float | None = None
        self._retired = False
        self.tick_errors = 0

    # -- von Unterklassen zu überschreiben ---------------------------------------------------
    async def handle(self, task: Task) -> StepResult:
        raise NotImplementedError

    async def tick(self) -> None:
        """Periodische Arbeit ohne Nachricht (Generatoren, Wächter)."""

    async def setup(self) -> None:
        """Einmal beim Start."""

    # -- Hilfen für Unterklassen -------------------------------------------------------------
    def case(self, task: Task) -> dict[str, Any]:
        case = self.ctx.store.get_case(task.case_id)
        if case is None:
            raise LookupError(f"Fall {task.case_id} nicht gefunden")
        return case

    def results(self, task: Task) -> dict[str, dict]:
        """Ergebnisse der bisherigen Schritte dieses Falls, je Agent."""
        return self.ctx.store.get_results(task.case_id)

    def stop(self) -> None:
        self._stop.set()

    def retire(self) -> None:
        """Für eine aufgegebene Instanz, deren Task den Abbruch nicht annimmt: Sie endet nach ihrem
        laufenden Schritt und schreibt kein Lebenszeichen mehr. Sonst überschriebe sie das der neuen
        Instanz, und der Watchdog hielte die gesunde neue für hängend (NP09-7)."""
        self._retired = True
        self._stop.set()

    # -- Heartbeat ---------------------------------------------------------------------------
    async def beat(self) -> None:
        if self._retired:
            return
        await self.ctx.redis.set(
            hb_key(self.name, self.replica),
            json.dumps(
                {
                    "ts": time.time(),
                    "agent": self.name,
                    "group": self.spec.group,
                    "kind": self.spec.kind,
                    "replica": self.replica,
                    "status": self.status,
                    "detail": self.detail,
                    "processed": self.processed,
                    "errors": self.errors,
                    "restarts": self.restarts,
                    "stub": self.is_stub,
                    # Beginn des laufenden Versuchs: Daran erkennt der Watchdog hängende Agenten,
                    # auch wenn dieses Lebenszeichen selbst weiterläuft.
                    "busy_since": self.busy_since,
                }
            ),
            ex=120,
        )

    async def _beat_loop(self) -> None:
        while True:
            with contextlib.suppress(Exception):
                await self.beat()
            await asyncio.sleep(self.ctx.settings.heartbeat_s)

    def _set(self, status: str, detail: str = "") -> None:
        self.status, self.detail = status, detail

    # -- Hauptschleife -----------------------------------------------------------------------
    async def run(self) -> None:
        ctx = self.ctx
        await ctx.bus.ensure_group(self.stream, self.group)
        beat = asyncio.create_task(self._beat_loop(), name=f"hb-{self.consumer}")
        try:
            await self.setup()
            # 1. Eigene unbestätigte Nachrichten zuerst (nach Absturz oder Neustart).
            while not self._stop.is_set():
                own = await ctx.bus.read_own_pending(self.stream, self.group, self.consumer)
                if not own:
                    break
                for msg_id, fields in own:
                    await self._process(msg_id, fields)
            # 2. Normalbetrieb.
            while not self._stop.is_set():
                self._set("bereit")
                now = time.monotonic()
                # Liegengebliebene Nachrichten anderer Consumer derselben Gruppe übernehmen (totes
                # Replikat, entfernter oder umbenannter Consumer). Einmal beim Start, dann regelmäßig.
                if now - self._last_claim > min(ctx.settings.claim_idle / 1000, 60.0):
                    self._last_claim = now
                    for msg_id, fields in await ctx.bus.claim_stale(
                        self.stream, self.group, self.consumer, ctx.settings.claim_idle
                    ):
                        await self._process(msg_id, fields)
                if self.tick_interval_s > 0 and now - self._last_tick >= self.tick_interval_s:
                    self._last_tick = now
                    # Auch ein Takt gilt als Arbeit: Hängt tick(), sieht es der Watchdog an busy_since.
                    took_over = self.busy_since is None
                    if took_over:
                        self.busy_since = time.time()
                    try:
                        await self.tick()
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # ein Fehler im Takt darf den Agenten nicht beenden
                        self.errors += 1
                        self.tick_errors += 1
                        log.exception("%s: tick() fehlgeschlagen", self.name)
                        self._set("bereit", f"tick-Fehler: {type(exc).__name__}: {exc}"[:200])
                    finally:
                        if took_over:
                            self.busy_since = None
                block = ctx.read_block_ms
                if self.tick_interval_s > 0:
                    block = max(1, min(block, int(self.tick_interval_s * 1000)))
                for msg_id, fields in await ctx.bus.read_new(
                    self.stream, self.group, self.consumer, block_ms=block
                ):
                    await beat_safe(self)
                    await self._process(msg_id, fields)
            self._set("gestoppt")
            with contextlib.suppress(Exception):
                await self.beat()
        finally:
            beat.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await beat

    async def _dead_letter(self, msg_id: str, raw: str, reason: str, task: Task | None) -> None:
        ctx = self.ctx
        ctx.store.add_dead_letter(
            self.stream,
            msg_id,
            self.name,
            reason,
            raw,
            case_id=task.case_id if task else "",
            step=task.step if task else "",
        )
        if task is not None:
            await ctx.bus.publish(
                Event(
                    case_id=task.case_id,
                    trace_id=task.trace_id,
                    playbook=task.playbook,
                    step=task.step,
                    type=m.STEP_DEAD_LETTER,
                    agent=self.name,
                    outcome="fail",
                    data={"reason": reason[:500]},
                    ts_sim=ctx.clock.now(),
                    ts_real=time.time(),
                )
            )
        await ctx.bus.ack(self.stream, self.group, msg_id, delete=True)
        await ctx.bus.clear_delivery(self.stream, msg_id)

    async def _publish_done(self, task: Task, outcome: str, note: str) -> None:
        await self.ctx.bus.publish(
            Event(
                case_id=task.case_id,
                trace_id=task.trace_id,
                playbook=task.playbook,
                step=task.step,
                type=m.STEP_COMPLETED,
                agent=self.name,
                outcome=outcome,  # type: ignore[arg-type]
                data={"note": note[:500]},
                ts_sim=self.ctx.clock.now(),
                ts_real=time.time(),
            )
        )

    async def _process(self, msg_id: str, fields: dict[str, str]) -> None:
        ctx = self.ctx
        raw = fields.get("data", "")
        try:
            task = Task.model_validate_json(raw)
        except ValidationError as exc:
            self.errors += 1
            await self._dead_letter(msg_id, raw, f"Ungültige Nachricht: {exc}"[:500], None)
            return

        # Schutz vor Nachrichten, die den Agenten immer wieder zum Absturz bringen.
        deliveries = await ctx.bus.count_delivery(self.stream, msg_id)
        if deliveries > ctx.settings.max_deliveries:
            self.errors += 1
            await self._dead_letter(msg_id, raw, f"Zu oft zugestellt ({deliveries}x) ohne Abschluss", task)
            return

        # Idempotenz: Ergebnis schon vorhanden → nur Ereignis erneut senden und bestätigen.
        existing = ctx.store.get_step(task.case_id, task.step)
        if existing is not None:
            await self._publish_done(task, existing["outcome"], existing["note"])
            await ctx.bus.ack(self.stream, self.group, msg_id, delete=True)
            await ctx.bus.clear_delivery(self.stream, msg_id)
            return

        # Der Fall ist inzwischen beendet (abgebrochen oder abgeschlossen): keine Arbeit, keine Kosten.
        state = ctx.store.get_case_state(task.case_id)
        if state is not None and state["status"] in ("abgeschlossen", "abgebrochen"):
            await ctx.bus.ack(self.stream, self.group, msg_id, delete=True)
            await ctx.bus.clear_delivery(self.stream, msg_id)
            return

        started = time.monotonic()
        attempt = 0
        while True:
            attempt += 1
            self._set("arbeitet", f"{task.case_id} {task.step}")
            self.busy_since = time.time()
            try:
                result = await asyncio.wait_for(self.handle(task), timeout=ctx.settings.step_timeout_s)
                if not isinstance(result, StepResult):
                    raise TypeError("handle() muss ein StepResult zurückgeben")
                if self.output_model is not None:
                    result.data = self.output_model.model_validate(result.data).model_dump(mode="json")
                break
            except Defer as wait:
                # Erst zurückstellen, dann bestätigen: lieber doppelt als verloren.
                self.busy_since = None
                await ctx.bus.schedule(task, wait.due_sim)
                await ctx.bus.ack(self.stream, self.group, msg_id, delete=True)
                await ctx.bus.clear_delivery(self.stream, msg_id)
                self._set("bereit")
                return
            except LLMUnavailable as exc:
                # Kein Fehler des Schritts: warten, ohne einen Versuch zu verbrauchen.
                attempt -= 1
                self.busy_since = None
                self._set("gedrosselt", exc.reason)
                # Warten auf Budget oder Rate ist keine gescheiterte Zustellung: Zähler zurücksetzen,
                # sonst landet die Nachricht nach mehreren Neustarts grundlos im Dead Letter.
                await ctx.bus.clear_delivery(self.stream, msg_id)
                await beat_safe(self)
                # In Scheiben warten und die Nachricht dabei behalten: Sonst übernimmt ein anderes
                # Replikat sie nach der Übernahmefrist und beide rufen danach das Modell auf.
                wait_s = min(max(exc.retry_after, 0.05), 10.0)
                slice_s = max(0.02, min(wait_s, ctx.settings.claim_idle / 3000))
                waited = 0.0
                while waited < wait_s and not self._stop.is_set():
                    with contextlib.suppress(Exception):
                        await ctx.bus.touch(self.stream, self.group, self.consumer, msg_id)
                    await asyncio.sleep(min(slice_s, wait_s - waited))
                    waited += slice_s
                if self._stop.is_set():
                    return  # Nachricht bleibt pending und wird nach dem Neustart bearbeitet
                continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.errors += 1
                reason = (
                    f"{type(exc).__name__}: {exc}"
                    if not isinstance(exc, TimeoutError)
                    else "Zeitüberschreitung"
                )
                log.warning(
                    "%s: Versuch %s für %s/%s fehlgeschlagen: %s",
                    self.name,
                    attempt,
                    task.case_id,
                    task.step,
                    reason,
                )
                self.busy_since = None
                if attempt >= ctx.settings.max_retries:
                    await self._dead_letter(msg_id, raw, f"{attempt} Versuche: {reason}"[:800], task)
                    self._set("bereit")
                    return
                self._set("wiederholt", reason[:200])
                delay = ctx.settings.retry_base_s * (2 ** (attempt - 1))
                await asyncio.sleep(delay + random.uniform(0, delay / 2))  # noqa: S311 - Jitter, keine Kryptografie

        self.busy_since = None
        saved = ctx.store.save_step(
            task.case_id,
            task.step,
            self.name,
            result.outcome,
            result.data,
            finished_sim=ctx.clock.now(),
            note=result.note,
            attempts=attempt,
            trace_id=task.trace_id,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        if saved:
            await self._publish_done(task, result.outcome, result.note)
        else:
            # Ein anderes Replikat war schneller: Es zählt das gespeicherte Ergebnis, nicht das eigene.
            stored = ctx.store.get_step(task.case_id, task.step)
            await self._publish_done(task, stored["outcome"], stored["note"])
        await ctx.bus.ack(self.stream, self.group, msg_id, delete=True)
        await ctx.bus.clear_delivery(self.stream, msg_id)
        self.processed += 1
        self._set("bereit")


async def beat_safe(agent: Agent) -> None:
    with contextlib.suppress(Exception):
        await agent.beat()
