"""Playbook-Engine: Zustandsmaschine je Fall, persistiert in SQLite.

Die Engine ist kein Agent und ruft kein Modell auf. Sie liest `stream:events`, schlägt den
nächsten Schritt im Playbook nach und legt den Auftrag in den Stream des zuständigen Agenten.
Der Normalfall braucht deshalb keinen Orchestrator.

Robustheit:
- Erst Auftrag senden (XADD), dann Zustand schreiben. Stirbt die Engine dazwischen, wird das
  auslösende Ereignis erneut zugestellt und der Auftrag doppelt gesendet; die Idempotenz der
  Agenten (case_id + step) fängt das ab.
- Ereignisse, die nicht zum aktuellen Schritt eines Falls passen (Dubletten, Nachzügler nach
  einem Timeout), werden ignoriert.
- Unbehandelte Ausgänge (Fehler, Ablehnung, Timeout, Dead Letter) führen zur Eskalation an
  einen Menschen, nie zu stillem Weiterlaufen.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from typing import Any

from pydantic import ValidationError

from src.core import messages as m
from src.core.bus import EVENTS, group_name
from src.core.messages import Event, Task, step_id
from src.core.playbook import Playbook, Step, case_env, evaluate

log = logging.getLogger("engine")

GROUP = group_name("engine")
DEFAULT_HANDLER = {"action": "eskalation"}
HB_KEY = "hb:engine"


class Engine:
    def __init__(self, ctx, playbooks: dict[str, Playbook], consumer: str = "engine-0") -> None:
        self.ctx = ctx
        self.playbooks = playbooks
        self.consumer = consumer
        self.processed = 0
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    # -- Schleifen ---------------------------------------------------------------------------
    async def run(self) -> None:
        bus = self.ctx.bus
        await bus.ensure_group(EVENTS, GROUP)
        timers = asyncio.create_task(self._timer_loop(), name="engine-timer")
        try:
            while not self._stop.is_set():
                own = await bus.read_own_pending(EVENTS, GROUP, self.consumer, count=50)
                if not own:
                    break
                for msg_id, fields in own:
                    await self._consume(msg_id, fields)
            while not self._stop.is_set():
                rows = await bus.read_new(
                    EVENTS, GROUP, self.consumer, count=20, block_ms=self.ctx.read_block_ms
                )
                for msg_id, fields in rows:
                    await self._consume(msg_id, fields)
        finally:
            timers.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await timers

    async def _consume(self, msg_id: str, fields: dict[str, str]) -> None:
        try:
            event = Event.model_validate_json(fields.get("data", ""))
        except ValidationError as exc:
            self.ctx.store.add_dead_letter(
                EVENTS, msg_id, "engine", f"Ungültiges Ereignis: {exc}"[:500], str(fields)
            )
            await self.ctx.bus.ack(EVENTS, GROUP, msg_id)
            return
        await self.process_event(event)
        await self.ctx.bus.ack(EVENTS, GROUP, msg_id)
        self.processed += 1

    async def _timer_loop(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Engine-Timer fehlgeschlagen")
            await asyncio.sleep(self.ctx.extras.get("engine_tick_s", 0.5))

    async def tick(self) -> None:
        """Fällige zurückgestellte Aufträge freigeben, Fristen prüfen, Lebenszeichen senden."""
        now = self.ctx.clock.now()
        await self.ctx.bus.release_due(now)
        for state in self.ctx.store.cases_past_deadline(now):
            await self._on_timeout(state)
        await self.ctx.redis.set(
            HB_KEY,
            json.dumps({"ts": time.time(), "processed": self.processed, "playbooks": len(self.playbooks)}),
            ex=120,
        )

    # -- Ereignisse --------------------------------------------------------------------------
    async def process_event(self, event: Event) -> None:
        if event.type == m.CASE_CREATED:
            await self._on_case_created(event)
        elif event.type == m.STEP_COMPLETED:
            await self._on_step_done(event, event.outcome or "fail")
        elif event.type == m.STEP_DEAD_LETTER:
            await self._on_step_done(event, "error")
        elif event.type == m.REVIEW_DECIDED:
            await self._on_review(event)
        elif event.type == m.ORCHESTRATOR_COMMAND:
            await self._on_command(event)
        # alle anderen Ereignisse sind für Beobachter (Audit, Dashboard, Orchestrator)

    async def _emit(
        self, type_: str, case: dict[str, Any], playbook: str, step: str, data: dict | None = None
    ) -> None:
        await self.ctx.bus.publish(
            Event(
                case_id=case["case_id"],
                trace_id=case["trace_id"],
                playbook=playbook,
                step=step,
                type=type_,
                agent="engine",
                data=data or {},
                ts_sim=self.ctx.clock.now(),
                ts_real=time.time(),
            )
        )

    async def _on_case_created(self, event: Event) -> None:
        store = self.ctx.store
        case = store.get_case(event.case_id)
        if case is None:
            log.warning("case.created für unbekannten Fall %s", event.case_id)
            return
        if store.get_case_state(event.case_id) is not None:
            return  # Dublette
        env = case_env(case)
        playbook = next((pb for pb in self.playbooks.values() if pb.matches(env)), None)
        now = self.ctx.clock.now()
        if playbook is None:
            store.set_case_state(
                event.case_id,
                now_sim=now,
                playbook="",
                status="ohne_playbook",
                detail=f"Falltyp {case['type']}",
            )
            await self._emit(m.CASE_NO_PLAYBOOK, case, "", "", {"type": case["type"]})
            return
        store.set_case_state(
            event.case_id,
            now_sim=now,
            playbook=playbook.name,
            playbook_version=playbook.version,
            status="angelegt",
        )
        await self._advance(case, playbook, 0)

    def _load(self, case_id: str) -> tuple[dict, dict, Playbook] | None:
        store = self.ctx.store
        state = store.get_case_state(case_id)
        case = store.get_case(case_id)
        if state is None or case is None:
            return None
        playbook = self.playbooks.get(state["playbook"])
        if playbook is None:
            return None
        return case, state, playbook

    async def _on_step_done(self, event: Event, outcome: str) -> None:
        loaded = self._load(event.case_id)
        if loaded is None:
            return
        case, state, playbook = loaded
        if state["status"] != "laeuft" or state["step_id"] != event.step:
            return  # Dublette oder Nachzügler
        step = playbook.steps[state["step_index"]]
        in_handler = bool(state["handler"])
        if outcome == "ok":
            if in_handler:
                then = self._handler_for(step, state["detail"]).get("then", "weiter")
                if then == "ende":
                    await self._complete(case, playbook)
                    return
            await self._advance(case, playbook, step.index + 1)
            return
        kind = {"fail": "on_fail", "reject": "on_reject", "error": "on_error"}.get(outcome, "on_fail")
        reason = event.data.get("reason") or event.data.get("note") or outcome
        if in_handler:
            # Auch die Behandlung ist gescheitert: an einen Menschen.
            await self._apply(
                case,
                playbook,
                step,
                DEFAULT_HANDLER,
                kind,
                f"Behandlung durch {state['handler']} gescheitert: {reason}",
            )
            return
        await self._apply(case, playbook, step, step.handlers.get(kind, DEFAULT_HANDLER), kind, reason)

    @staticmethod
    def _handler_for(step: Step, kind: str) -> dict[str, Any]:
        return step.handlers.get(kind, {})

    async def _on_timeout(self, state: dict[str, Any]) -> None:
        loaded = self._load(state["case_id"])
        if loaded is None:
            return
        case, state, playbook = loaded
        if state["status"] != "laeuft" or state["deadline_sim"] is None:
            return
        step = playbook.steps[state["step_index"]]
        self.ctx.store.set_case_state(case["case_id"], now_sim=self.ctx.clock.now(), deadline_sim=None)
        await self._emit(m.STEP_TIMEOUT, case, playbook.name, state["step_id"], {"agent": state["agent"]})
        await self._apply(
            case,
            playbook,
            step,
            step.handlers.get("on_timeout", DEFAULT_HANDLER),
            "on_timeout",
            "Frist abgelaufen",
        )

    # -- Übergänge ---------------------------------------------------------------------------
    async def _advance(self, case: dict[str, Any], playbook: Playbook, index: int) -> None:
        """Nächsten Schritt ab `index` senden, dessen Bedingung zutrifft; sonst Fall abschließen."""
        env = case_env(case)
        results = self.ctx.store.get_results(case["case_id"])
        while index < len(playbook.steps):
            step = playbook.steps[index]
            if step.when is None or evaluate(step.when, env, results):
                await self._dispatch(case, playbook, step, step.agent, None, {})
                return
            index += 1
        await self._complete(case, playbook)

    async def _dispatch(
        self,
        case: dict[str, Any],
        playbook: Playbook,
        step: Step,
        agent: str,
        handler_kind: str | None,
        payload: dict,
    ) -> None:
        now = self.ctx.clock.now()
        sid = step_id(step.index, step.agent, agent if handler_kind else None)
        task = Task(
            case_id=case["case_id"],
            trace_id=case["trace_id"],
            playbook=playbook.name,
            step=sid,
            agent=agent,
            payload=payload,
            created_sim=now,
        )
        await self.ctx.bus.send_task(task)
        deadline = now + step.timeout_s if (step.timeout_s and not handler_kind) else None
        self.ctx.store.set_case_state(
            case["case_id"],
            now_sim=now,
            step_index=step.index,
            step_id=sid,
            agent=agent,
            status="laeuft",
            handler=agent if handler_kind else "",
            detail=handler_kind or "",
            deadline_sim=deadline,
        )
        await self._emit(m.STEP_DISPATCHED, case, playbook.name, sid, {"agent": agent})

    async def _apply(
        self,
        case: dict[str, Any],
        playbook: Playbook,
        step: Step,
        handler: dict[str, Any],
        kind: str,
        reason: str,
    ) -> None:
        store = self.ctx.store
        now = self.ctx.clock.now()
        sid = step_id(step.index, step.agent)
        if "agent" in handler:
            await self._dispatch(
                case, playbook, step, handler["agent"], kind, {"anlass": kind, "grund": str(reason)[:500]}
            )
            return
        action = handler.get("action", "eskalation")
        grund = handler.get("grund") or str(reason)
        detail = f"{step.agent}: {grund}"[:500]
        common = {"now_sim": now, "deadline_sim": None, "handler": "", "detail": detail}
        if action == "rueckfrage":
            store.set_case_state(case["case_id"], status="wartet_auf_rueckfrage", **common)
            await self._emit(
                m.CASE_RUECKFRAGE,
                case,
                playbook.name,
                sid,
                {"to": handler.get("to", ""), "grund": grund, "mock": True},
            )
        elif action == "abbruch":
            store.set_case_state(case["case_id"], status="abgebrochen", **common)
            await self._emit(m.CASE_ABORTED, case, playbook.name, sid, {"grund": grund})
        else:
            store.set_case_state(case["case_id"], status="eskaliert", **common)
            store.add_human_review(
                case["case_id"],
                reason=f"Eskalation ({kind}): {detail}",
                created_sim=now,
                trace_id=case["trace_id"],
                playbook=playbook.name,
            )
            await self._emit(
                m.CASE_ESCALATED,
                case,
                playbook.name,
                sid,
                {"anlass": kind, "grund": grund, "agent": step.agent},
            )

    async def _complete(self, case: dict[str, Any], playbook: Playbook) -> None:
        store = self.ctx.store
        now = self.ctx.clock.now()
        common = {"now_sim": now, "deadline_sim": None, "handler": "", "detail": ""}
        if playbook.human_review:
            store.set_case_state(case["case_id"], status="wartet_auf_freigabe", **common)
            store.add_human_review(
                case["case_id"],
                reason="Freigabe laut Playbook",
                created_sim=now,
                trace_id=case["trace_id"],
                playbook=playbook.name,
            )
            await self._emit(m.CASE_REVIEW_PENDING, case, playbook.name, "")
        else:
            store.set_case_state(case["case_id"], status="abgeschlossen", **common)
            await self._emit(m.CASE_COMPLETED, case, playbook.name, "")

    # -- Mensch und Orchestrator -------------------------------------------------------------
    async def _on_review(self, event: Event) -> None:
        """Entscheidung eines Menschen aus der Freigabe-Queue: data.entscheidung = freigegeben | abgelehnt."""
        loaded = self._load(event.case_id)
        if loaded is None:
            return
        case, state, playbook = loaded
        if state["status"] not in ("wartet_auf_freigabe", "eskaliert", "wartet_auf_rueckfrage"):
            return
        now = self.ctx.clock.now()
        if event.data.get("entscheidung") == "freigegeben":
            self.ctx.store.set_case_state(
                case["case_id"], now_sim=now, status="abgeschlossen", detail="durch Mensch freigegeben"
            )
            await self._emit(m.CASE_COMPLETED, case, playbook.name, "", {"freigabe": "mensch"})
        else:
            self.ctx.store.set_case_state(
                case["case_id"], now_sim=now, status="abgebrochen", detail="durch Mensch abgelehnt"
            )
            await self._emit(m.CASE_ABORTED, case, playbook.name, "", {"grund": "durch Mensch abgelehnt"})

    async def _on_command(self, event: Event) -> None:
        """Eingriff des Orchestrators: data.command = abbrechen | eskalieren | wiederholen."""
        loaded = self._load(event.case_id)
        if loaded is None:
            return
        case, state, playbook = loaded
        if state["status"] in ("abgeschlossen", "abgebrochen"):
            return
        command = event.data.get("command")
        grund = str(event.data.get("grund", "Orchestrator"))[:300]
        step = playbook.steps[max(state["step_index"], 0)]
        if command == "abbrechen":
            await self._apply(
                case, playbook, step, {"action": "abbruch", "grund": grund}, "orchestrator", grund
            )
        elif command == "eskalieren":
            await self._apply(
                case, playbook, step, {"action": "eskalation", "grund": grund}, "orchestrator", grund
            )
        elif command == "wiederholen":
            # Aktuellen Schritt neu senden. Liegt schon ein Ergebnis vor, meldet der Agent es erneut.
            await self._dispatch(case, playbook, step, step.agent, None, {"anlass": "wiederholung"})
