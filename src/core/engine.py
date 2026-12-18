"""Playbook-Engine: Zustandsmaschine je Fall, persistiert in SQLite.

Die Engine ist kein Agent und ruft kein Modell auf. Sie liest `stream:events`, schlägt den
nächsten Schritt im Playbook nach und legt den Auftrag in den Stream des zuständigen Agenten.
Der Normalfall braucht deshalb keinen Orchestrator.

Robustheit (jede Regel ist per Test belegt, siehe tests/test_netzwerk.py, tests/test_haertung.py,
tests/test_phase4_kern.py und tests/nachpruefung/test_b02_nach_befunde.py):
- Wirkung vor Zustand: Erst Auftrag senden, Freigabe-Eintrag schreiben und Ereignis melden, zuletzt
  den Zustand ändern. Stirbt die Engine dazwischen, wird das auslösende Ereignis erneut zugestellt
  und die Wirkung wiederholt. Das ist unschädlich: Agenten sind idempotent (case_id + step),
  je Fall gibt es höchstens einen offenen Freigabe-Eintrag, Beobachter vertragen doppelte Ereignisse.
- Ereignisse, die nicht zum aktuellen Schritt eines Falls passen (Dubletten, Nachzügler nach
  einem Timeout), werden ignoriert.
- Unbehandelte Ausgänge (Fehler, Ablehnung, Timeout, Dead Letter) führen zur Eskalation an
  einen Menschen, nie zu stillem Weiterlaufen. Dasselbe gilt, wenn die Engine selbst mit einem
  Ereignis nicht umgehen kann (fehlendes Playbook, nicht auswertbarer Ausdruck, Programmfehler):
  Der Fall wird eskaliert, das Ereignis bestätigt, die Engine läuft weiter.
- Vorübergehende Infrastrukturfehler (Redis kurz weg, Datenbank gesperrt) sind kein Fehler des
  Ereignisses: Die Verarbeitung wird wiederholt; hilft das nicht, bleibt das Ereignis unbestätigt,
  die Engine endet und bekommt es nach dem Neustart erneut.
- Eine Freigabe („freigegeben“) überspringt nichts, was die Engine nicht einordnen kann: Fehlt das
  Playbook, bleibt der Fall eskaliert; wurde es geändert, läuft der aktuelle Schritt neu.
- Ereignisverarbeitung und Fristenprüfung laufen nie gleichzeitig (eine Sperre).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
import time
from typing import Any

from pydantic import ValidationError
from redis.exceptions import BusyLoadingError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from src.core import messages as m
from src.core.bus import EVENTS, group_name
from src.core.messages import Event, Task, step_id
from src.core.playbook import Playbook, Step, case_env, evaluate

log = logging.getLogger("engine")


def _transient(exc: BaseException) -> bool:
    """Fehler der Infrastruktur, die von selbst vergehen können (Redis kurz weg, Datenbank gesperrt).
    Alles andere gilt als Fehler des Ereignisses oder des Programms."""
    if isinstance(exc, RedisConnectionError | RedisTimeoutError | BusyLoadingError | OSError):
        return True
    if isinstance(exc, sqlite3.OperationalError):
        return "locked" in str(exc) or "busy" in str(exc)
    return False


GROUP = group_name("engine")
DEFAULT_HANDLER = {"action": "eskalation"}
HB_KEY = "hb:engine"
HANDLER_TIMEOUT_S = 86400.0  # simulierte Sekunden: Auch ein Behandler darf nicht ewig schweigen
ORCHESTRATOR_AGENT = "orchestrator"  # einziger zulässiger Absender von orchestrator.command (B46-6)
HUMAN_AGENT = "mensch"  # einziger zulässiger Absender von review.decided (B46-18); kein Agent der Registry
MAX_REPEATS = 2  # Wiederholungen eines Schritts auf Anordnung des Orchestrators
REPEAT_COUNTER_TTL_S = 7 * 86400  # echte Sekunden; so lange merkt sich die Engine die Zählung
ORPHAN_REPEAT_S = 60.0  # echte Sekunden, bevor ein Fall ein zweites Mal nachgeholt wird
ORPHAN_GRACE_S = 30.0  # echte Sekunden, bevor ein Fall ohne Zustand nachgeholt wird
OPEN = ("angelegt", "laeuft")
WAITING = ("wartet_auf_freigabe", "eskaliert", "wartet_auf_rueckfrage")
DONE = ("abgeschlossen", "abgebrochen")


class Engine:
    def __init__(self, ctx, playbooks: dict[str, Playbook], consumer: str = "engine-0") -> None:
        self.ctx = ctx
        self.playbooks = playbooks
        self.consumer = consumer
        self.processed = 0
        self.errors = 0
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()
        self._caught_up: dict[str, float] = {}
        # Fall → (Echtzeit der letzten Freigabe eines zurückgestellten Auftrags, dessen Fälligkeit in Simulationszeit)
        self._released: dict[str, tuple[float, float]] = {}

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
        """Verarbeitet ein Ereignis. Kein Ereignis darf die Engine anhalten: Scheitert die
        Verarbeitung, wird der Fall an einen Menschen eskaliert und das Ereignis bestätigt."""
        raw = fields.get("data", "")
        try:
            event = Event.model_validate_json(raw)
        except ValidationError as exc:
            self.ctx.store.add_dead_letter(
                EVENTS, msg_id, "engine", f"Ungültiges Ereignis: {exc}"[:500], raw[:4000]
            )
            await self.ctx.bus.ack(EVENTS, GROUP, msg_id)
            return
        attempt = 0
        while True:
            try:
                await self.process_event(event)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not _transient(exc):
                    await self._poison(msg_id, raw, event, exc)
                    break
                # Redis oder Datenbank kurz nicht erreichbar: Das Ereignis ist nicht schuld. Erneut
                # versuchen (die Verarbeitung ist wiederholbar); hilft das nicht, bleibt das Ereignis
                # UNBESTÄTIGT und die Engine endet. Nach dem Neustart wird es wieder zugestellt.
                attempt += 1
                self.errors += 1
                if attempt >= self.ctx.extras.get("engine_retries", 4):
                    log.error("Ereignis %s bleibt unbestätigt: %s", event.type, exc)
                    raise
                log.warning("Vorübergehender Fehler bei %s (Versuch %s): %s", event.type, attempt, exc)
                await asyncio.sleep(self.ctx.extras.get("engine_retry_s", 0.2) * attempt)
        await self.ctx.bus.ack(EVENTS, GROUP, msg_id)
        self.processed += 1

    async def _poison(self, msg_id: str, raw: str, event: Event, exc: Exception) -> None:
        """Ereignis, mit dem die Engine nicht umgehen kann: festhalten, Fall eskalieren, weiter."""
        self.errors += 1
        reason = f"Engine konnte {event.type} nicht verarbeiten: {type(exc).__name__}: {exc}"[:500]
        log.error("Ereignis %s für Fall %s nicht verarbeitbar", event.type, event.case_id, exc_info=exc)
        self.ctx.store.add_dead_letter(
            EVENTS, msg_id, "engine", reason, raw[:4000], event.case_id, event.step
        )
        with contextlib.suppress(Exception):
            await self._escalate_raw(event.case_id, reason)

    def _note_released(self, task: Task, due_sim: float) -> None:
        self._released[task.case_id] = (time.time(), due_sim)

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
        """Fällige zurückgestellte Aufträge freigeben, Fristen prüfen, verwaiste Fälle nachholen,
        Lebenszeichen senden."""
        now = self.ctx.clock.now()
        try:
            await self.ctx.bus.release_due(now, skip=self._case_done, on_release=self._note_released)
        except Exception:
            # Fristen und Lebenszeichen hängen nicht an den zurückgestellten Aufträgen.
            log.exception("Freigabe zurückgestellter Aufträge fehlgeschlagen")
        # B26-7: Wurde für den Fall eben ein Auftrag freigegeben, der VOR der Frist fällig war (nach
        # Stillstand oder Uhrsprung liegen Fälligkeit und Frist im selben Takt), bekommt der Agent erst
        # Gelegenheit zu antworten. Antwortet er nicht innerhalb der Schonzeit, greift die Frist wie zuvor.
        real = time.time()
        grace_released = self.ctx.extras.get("release_grace_s", self.ctx.settings.step_timeout_s)
        self._released = {c: v for c, v in self._released.items() if real - v[0] < grace_released}
        for state in self.ctx.store.cases_past_deadline(now):
            freigabe = self._released.get(state["case_id"])
            if freigabe is not None and freigabe[1] < state["deadline_sim"]:
                continue
            try:
                async with self._lock:
                    await self._on_timeout(state["case_id"])
            except Exception as exc:
                log.exception("Frist für Fall %s nicht behandelbar", state["case_id"])
                await self._escalate_raw(
                    state["case_id"], f"Fristbehandlung gescheitert: {type(exc).__name__}: {exc}"
                )
        # Fall gespeichert, aber das Ereignis case.created kam nie an (Absturz des Erzeugers dazwischen).
        grace = self.ctx.extras.get("orphan_grace_s", ORPHAN_GRACE_S)
        real = time.time()
        self._caught_up = {c: t for c, t in self._caught_up.items() if real - t < ORPHAN_REPEAT_S}
        for case in self.ctx.store.cases_without_state(real - grace):
            if case["case_id"] in self._caught_up:
                continue  # schon nachgeholt; das Ereignis wartet nur noch auf die Verarbeitung
            self._caught_up[case["case_id"]] = real
            await self.ctx.bus.publish(
                Event(
                    case_id=case["case_id"],
                    trace_id=case["trace_id"],
                    playbook="",
                    step="",
                    type=m.CASE_CREATED,
                    agent="engine",
                    data={"type": case["type"], "nachgeholt": True},
                    ts_sim=now,
                    ts_real=time.time(),
                )
            )
        await self.ctx.redis.set(
            HB_KEY,
            json.dumps(
                {
                    "ts": time.time(),
                    "processed": self.processed,
                    "errors": self.errors,
                    "playbooks": len(self.playbooks),
                }
            ),
            ex=120,
        )

    def _case_done(self, task: Task) -> bool:
        state = self.ctx.store.get_case_state(task.case_id)
        return state is not None and state["status"] in DONE

    # -- Ereignisse --------------------------------------------------------------------------
    async def process_event(self, event: Event) -> None:
        async with self._lock:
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

    async def _escalate_raw(self, case_id: str, reason: str) -> None:
        """Eskalation ohne Playbook-Bezug: für alles, womit die Engine selbst nicht umgehen kann."""
        store = self.ctx.store
        case = store.get_case(case_id)
        if case is None:
            return
        state = store.get_case_state(case_id)
        if state is not None and state["status"] in DONE:
            return
        now = self.ctx.clock.now()
        playbook = state["playbook"] if state else ""
        store.add_human_review(
            case_id,
            reason=f"Eskalation (engine): {reason}"[:500],
            created_sim=now,
            trace_id=case["trace_id"],
            playbook=playbook,
        )
        await self._emit(
            m.CASE_ESCALATED,
            case,
            playbook,
            state["step_id"] if state else "",
            {"anlass": "engine", "grund": reason[:300]},
        )
        fields = {"status": "eskaliert", "deadline_sim": None, "handler": "", "detail": reason[:500]}
        if state is None:
            fields["playbook"] = ""
        store.set_case_state(case_id, now_sim=now, **fields)

    async def _on_case_created(self, event: Event) -> None:
        store = self.ctx.store
        case = store.get_case(event.case_id)
        if case is None:
            log.warning("case.created für unbekannten Fall %s", event.case_id)
            return
        state = store.get_case_state(event.case_id)
        if state is not None and state["status"] != "angelegt":
            return  # Dublette
        if state is not None:
            # Die Engine starb zwischen „angelegt“ und dem ersten Auftrag: hier fortsetzen.
            playbook = self.playbooks.get(state["playbook"])
            if playbook is None:
                await self._escalate_raw(event.case_id, f"Playbook {state['playbook']!r} gibt es nicht mehr")
                return
            await self._advance(case, playbook, 0)
            return
        await self._start_case(case)

    async def _start_case(self, case: dict[str, Any]) -> None:
        """Passendes Playbook suchen und den ersten Schritt senden."""
        store = self.ctx.store
        now = self.ctx.clock.now()
        env = case_env(case)
        matching = [pb for pb in self.playbooks.values() if pb.matches(env)]
        if not matching:
            await self._emit(m.CASE_NO_PLAYBOOK, case, "", "", {"type": case["type"]})
            store.set_case_state(
                case["case_id"],
                now_sim=now,
                playbook="",
                status="ohne_playbook",
                detail=f"Falltyp {case['type']}",
            )
            return
        playbook = matching[0]
        if len(matching) > 1:
            # Deterministisch (Dateiname), aber nie still: Das ist ein Fehler in den Playbooks.
            await self.ctx.emit(
                m.OPS_ALERT,
                "engine",
                {
                    "art": "mehrere-playbooks",
                    "treffer": [pb.name for pb in matching],
                    "gewaehlt": playbook.name,
                },
                case_id=case["case_id"],
                trace_id=case["trace_id"],
            )
        store.set_case_state(
            case["case_id"],
            now_sim=now,
            playbook=playbook.name,
            playbook_version=playbook.version,
            status="angelegt",
        )
        await self._advance(case, playbook, 0)

    async def _load(
        self, case_id: str, want: tuple[str, ...], context: str = ""
    ) -> tuple[dict, dict, Playbook, Step] | None:
        """Fall, Zustand, Playbook und aktuellen Schritt laden. Passt der Zustand nicht zu `want`,
        gibt es None. Fehlt das Playbook oder der Schritt (Playbook geändert), wird eskaliert.
        `context` nennt, was gerade anlag (z. B. die Ablehnung eines Kritikers), damit der Mensch es sieht."""
        extra = f" | {context}" if context else ""
        store = self.ctx.store
        state = store.get_case_state(case_id)
        case = store.get_case(case_id)
        if state is None or case is None or state["status"] not in want:
            return None
        playbook = self.playbooks.get(state["playbook"])
        if playbook is None:
            await self._escalate_raw(case_id, f"Playbook {state['playbook']!r} gibt es nicht mehr{extra}")
            return None
        if playbook.version != state["playbook_version"] or not 0 <= state["step_index"] < len(
            playbook.steps
        ):
            await self._escalate_raw(
                case_id,
                f"Playbook {playbook.name} wurde geändert (Fall begann mit Version {state['playbook_version']}, "
                f"jetzt {playbook.version}); Fortsetzung braucht eine Entscheidung{extra}",
            )
            return None
        return case, state, playbook, playbook.steps[state["step_index"]]

    async def _on_step_done(self, event: Event, outcome: str) -> None:
        state = self.ctx.store.get_case_state(event.case_id)
        if state is None or state["status"] != "laeuft" or state["step_id"] != event.step:
            return  # Dublette oder Nachzügler
        note = event.data.get("reason") or event.data.get("note") or ""
        context = f"Schritt {event.step} endete mit {outcome}" + (f": {note}" if note else "")
        loaded = await self._load(event.case_id, ("laeuft",), "" if outcome == "ok" else context[:200])
        if loaded is None:
            return
        case, state, playbook, step = loaded
        in_handler = bool(state["handler"])
        if outcome == "ok":
            if in_handler and step.handlers.get(state["detail"], {}).get("then", "weiter") == "ende":
                await self._complete(case, playbook)
                return
            await self._advance(case, playbook, step.index + 1)
            return
        kind = {"fail": "on_fail", "reject": "on_reject", "error": "on_error"}.get(outcome, "on_fail")
        reason = event.data.get("reason") or event.data.get("note") or outcome
        if in_handler:
            # Auch die Behandlung ist gescheitert: an einen Menschen.
            reason = f"Behandlung durch {state['handler']} gescheitert: {reason}"
            await self._apply(case, playbook, step, DEFAULT_HANDLER, kind, reason)
            return
        await self._apply(case, playbook, step, step.handlers.get(kind, DEFAULT_HANDLER), kind, reason)

    async def _on_timeout(self, case_id: str) -> None:
        state = self.ctx.store.get_case_state(case_id)  # unter der Sperre neu lesen
        now = self.ctx.clock.now()
        if (
            state is None
            or state["status"] != "laeuft"
            or state["deadline_sim"] is None
            or state["deadline_sim"] > now
        ):
            return
        loaded = await self._load(case_id, ("laeuft",))
        if loaded is None:
            return
        case, state, playbook, step = loaded
        await self._emit(m.STEP_TIMEOUT, case, playbook.name, state["step_id"], {"agent": state["agent"]})
        if state["handler"]:
            await self._apply(
                case,
                playbook,
                step,
                DEFAULT_HANDLER,
                "on_timeout",
                f"Behandler {state['handler']} antwortet nicht",
            )
            return
        handler = step.handlers.get("on_timeout", DEFAULT_HANDLER)
        await self._apply(case, playbook, step, handler, "on_timeout", "Frist abgelaufen")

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
        repeat: bool = False,
    ) -> None:
        now = self.ctx.clock.now()
        sid = step_id(step.index, step.agent, agent if handler_kind else None)
        if repeat:
            # Wiederholung auf Anordnung: eigene Schritt-Kennung, damit der Agent wirklich neu arbeitet
            # und nicht nur sein altes Ergebnis erneut meldet. Das alte Ergebnis bleibt nachvollziehbar.
            nummer = self.ctx.store.count_steps_like(case["case_id"], sid) + 1
            alt = self.ctx.store.get_case_state(case["case_id"])
            while alt and alt["step_id"] == f"{sid}#{nummer}":  # läuft noch: nicht dieselbe Kennung vergeben
                nummer += 1
            sid = f"{sid}#{nummer}"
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
        await self._emit(m.STEP_DISPATCHED, case, playbook.name, sid, {"agent": agent})
        timeout_s = HANDLER_TIMEOUT_S if handler_kind else step.timeout_s
        deadline = now + timeout_s if timeout_s else None
        if repeat and deadline is not None and not handler_kind:
            # B26-8: Eine Wiederholung desselben Schritts verschiebt dessen Frist nicht.
            alt = self.ctx.store.get_case_state(case["case_id"])
            if alt and alt["step_index"] == step.index and not alt["handler"] and alt["deadline_sim"]:
                deadline = min(deadline, alt["deadline_sim"])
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
            data = {"to": handler.get("to", ""), "grund": grund[:300], "mock": True}
            await self._emit(m.CASE_RUECKFRAGE, case, playbook.name, sid, data)
            store.set_case_state(case["case_id"], status="wartet_auf_rueckfrage", **common)
        elif action == "abbruch":
            await self._emit(m.CASE_ABORTED, case, playbook.name, sid, {"grund": grund[:300]})
            store.set_case_state(case["case_id"], status="abgebrochen", **common)
        else:
            store.add_human_review(
                case["case_id"],
                reason=f"Eskalation ({kind}): {detail}",
                created_sim=now,
                trace_id=case["trace_id"],
                playbook=playbook.name,
            )
            data = {"anlass": kind, "grund": grund[:300], "agent": step.agent}
            await self._emit(m.CASE_ESCALATED, case, playbook.name, sid, data)
            store.set_case_state(case["case_id"], status="eskaliert", **common)

    async def _complete(self, case: dict[str, Any], playbook: Playbook) -> None:
        store = self.ctx.store
        now = self.ctx.clock.now()
        common = {"now_sim": now, "deadline_sim": None, "handler": "", "detail": ""}
        if playbook.human_review:
            store.add_human_review(
                case["case_id"],
                reason="Freigabe laut Playbook",
                created_sim=now,
                trace_id=case["trace_id"],
                playbook=playbook.name,
            )
            await self._emit(m.CASE_REVIEW_PENDING, case, playbook.name, "")
            store.set_case_state(case["case_id"], status="wartet_auf_freigabe", **common)
        else:
            await self._emit(m.CASE_COMPLETED, case, playbook.name, "")
            store.set_case_state(case["case_id"], status="abgeschlossen", **common)

    # -- Mensch und Orchestrator -------------------------------------------------------------
    async def _on_review(self, event: Event) -> None:
        """Entscheidung eines Menschen: data.entscheidung = freigegeben | abgelehnt.

        - Fall wartet am Ende auf Freigabe: freigegeben schließt ab.
        - Fall wurde unterwegs eskaliert oder wartet auf Rückfrage: freigegeben heißt „das Hindernis
          ist geklärt“, der Ablauf geht mit dem nächsten Schritt weiter. Kann die Engine den Fall
          nicht einordnen (kein oder geändertes Playbook), wird nichts übersprungen, siehe unten.
        - Alles andere als „freigegeben“ bricht ab (fail-closed).

        Nur der reservierte Absender HUMAN_AGENT darf entscheiden (B46-18). Er steht in keiner Registry;
        kein Agent des Netzes sendet ihn. Der Absender bleibt eine Selbstangabe (Grenze, STAND)."""
        if event.agent != HUMAN_AGENT:
            log.warning("review.decided von %r verworfen (Fall %s)", event.agent, event.case_id)
            return
        store = self.ctx.store
        state = store.get_case_state(event.case_id)
        case = store.get_case(event.case_id)
        if state is None or case is None or state["status"] not in WAITING:
            return
        now = self.ctx.clock.now()
        approved = event.data.get("entscheidung") == "freigegeben"
        # Der offene Eintrag ist damit entschieden (falls das Dashboard ihn nicht schon geschlossen
        # hat). Erst dann kann ein späterer Anlass desselben Falls wieder in die Queue.
        store.decide_review(
            case["case_id"],
            "freigegeben" if approved else "abgelehnt",
            str(event.data.get("von") or event.agent or "mensch")[:100],
            str(event.data.get("notiz", ""))[:500],
        )
        name = state["playbook"]
        playbook = self.playbooks.get(name)
        if not approved:
            await self._emit(m.CASE_ABORTED, case, name, "", {"grund": "durch Mensch abgelehnt"})
            store.set_case_state(
                case["case_id"], now_sim=now, status="abgebrochen", detail="durch Mensch abgelehnt"
            )
        elif state["status"] == "wartet_auf_freigabe":
            await self._emit(m.CASE_COMPLETED, case, name, "", {"freigabe": "mensch"})
            store.set_case_state(
                case["case_id"], now_sim=now, status="abgeschlossen", detail="durch Mensch freigegeben"
            )
        elif not name:
            # Der Fall ist nie angelaufen (die Engine scheiterte schon am Anlegen): jetzt starten.
            await self._start_case(case)
        elif playbook is None:
            # Ohne Playbook kennt die Engine die restlichen Schritte nicht. Abschließen wäre falsch.
            await self._escalate_raw(
                case["case_id"],
                f"Freigabe nicht ausführbar: Playbook {name!r} gibt es nicht. Der Fall kann nur "
                "abgebrochen werden, oder das Playbook wird wiederhergestellt und erneut freigegeben",
            )
        elif playbook.version != state["playbook_version"] or not 0 <= state["step_index"] < len(
            playbook.steps
        ):
            if not 0 <= state["step_index"] < len(playbook.steps):
                await self._escalate_raw(
                    case["case_id"],
                    f"Freigabe nicht ausführbar: Playbook {name} hat in Version {playbook.version} keinen "
                    f"Schritt {state['step_index']}. Der Fall kann nur abgebrochen werden",
                )
                return
            # Der Mensch hat entschieden: weiter mit der neuen Version. Der aktuelle Schritt läuft
            # unter ihr neu, statt ein Ergebnis der alten Version (oder eine Ablehnung) zu übergehen.
            store.set_case_state(case["case_id"], now_sim=now, playbook_version=playbook.version)
            step = playbook.steps[state["step_index"]]
            await self._dispatch(
                case,
                playbook,
                step,
                step.agent,
                None,
                {"anlass": "wiederholung", "grund": "Playbook geändert, durch Mensch freigegeben"},
                repeat=True,
            )
        else:
            await self._advance(case, playbook, state["step_index"] + 1)

    async def _on_command(self, event: Event) -> None:
        """Eingriff des Orchestrators: data.command = eskalieren | wiederholen.

        Grenze: Der Absender ist die Angabe des sendenden Agenten (alle Agenten sind eigener Code im selben
        Netz). Deshalb führt der Kern nur Befehle aus, die in die sichere Richtung gehen: eskalieren (ein
        Mensch entscheidet) und wiederholen (höchstens MAX_REPEATS-mal je Schritt)."""
        if event.agent != ORCHESTRATOR_AGENT:
            # B46-6: Steuerbefehle für Fälle nimmt die Engine nur vom Orchestrator an. Andere Absender
            # werden protokolliert und verworfen, nicht ausgeführt.
            log.warning("orchestrator.command von %r verworfen (Fall %s)", event.agent, event.case_id)
            return
        if event.data.get("command") == "abbrechen":
            # B46-13, Vertrag Phase 4 Abschnitt 3: Fälle abbrechen wird nie ausgeführt, von keinem Absender.
            log.warning("orchestrator.command abbrechen verworfen (Fall %s)", event.case_id)
            return
        store = self.ctx.store
        state = store.get_case_state(event.case_id)
        case = store.get_case(event.case_id)
        if state is None or case is None or state["status"] in DONE:
            return
        command = event.data.get("command")
        grund = str(event.data.get("grund", "Orchestrator"))[:300]
        if command == "eskalieren":
            await self._escalate_raw(case["case_id"], grund)
        elif command == "wiederholen":
            loaded = await self._load(event.case_id, ("laeuft", "eskaliert", "wartet_auf_rueckfrage"))
            if loaded is None:
                return
            case, state, playbook, step = loaded
            # Obergrenze im Kern (B02, T62): Ein Schritt wird auf Anordnung höchstens MAX_REPEATS-mal
            # wiederholt. Danach entscheidet ein Mensch, egal was der Orchestrator anordnet.
            # Gezählt wird jede Anordnung, auch wenn die Wiederholung noch ohne Ergebnis läuft.
            key = f"engine:wiederholt:{case['case_id']}:{step_id(step.index, step.agent)}"
            done = int(await self.ctx.redis.incr(key))
            await self.ctx.redis.expire(key, REPEAT_COUNTER_TTL_S)
            if done > MAX_REPEATS:
                await self._escalate_raw(
                    case["case_id"],
                    f"Schritt {step.agent} wurde schon {MAX_REPEATS}-mal wiederholt; "
                    "weitere Wiederholung abgelehnt",
                )
                return
            await self._dispatch(
                case,
                playbook,
                step,
                step.agent,
                None,
                {"anlass": "wiederholung", "grund": grund},
                repeat=True,
            )
