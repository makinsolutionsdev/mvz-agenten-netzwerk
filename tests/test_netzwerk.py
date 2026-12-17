"""Abnahme Phase 1: ein Überweisungsfall läuft im Mock Ende-zu-Ende über sein Playbook, und ein
getöteter Agent wird neu gestartet, ohne dass seine Nachricht verloren geht.

Das ganze Netzwerk (Engine, 8 Supervisoren, 40 Agenten) läuft hier in einem Prozess.
"""

from __future__ import annotations

import asyncio
import json

from src.agents.stub import StubAgent
from src.core import messages as m
from src.core.agent import hb_key
from src.core.bus import EVENTS
from src.core.clock import SimClock
from src.core.engine import Engine
from src.core.messages import Event
from src.core.playbook import load_playbooks
from src.core.runner import control_key
from tests.conftest import make_ctx, wait_for

UEB = {"synthetisch": True, "freitext": "Abklärung erbeten", "ziel_fachrichtung": "Kardiologie"}
SCHRITTE = [
    "0:intake-klassifizierer",
    "1:ds-pii-scanner",
    "2:ueb-parser",
    "3:ueb-vollstaendigkeit",
    "4:ueb-facharzt-matcher",
    "5:krit-ueberweisung",
    "6:ueb-versand-kim-mock",
    "7:ueb-befund-ruecklauf",
]


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _events(ctx, case_id=None):
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if case_id is None or e.case_id == case_id]


async def test_alle_40_agenten_laufen_und_melden_sich(net, ctx):
    async def alle_da():
        keys = [k async for k in ctx.redis.scan_iter("hb:*:0") if not k.startswith("hb:proc:")]
        return len(keys) == 40

    await wait_for(alle_da)
    await wait_for(lambda: len(ctx.store.query("SELECT * FROM agent_status")) == 40)
    beat = json.loads(await ctx.redis.get(hb_key("ueb-parser")))
    assert beat["group"] == "ueberweisung" and beat["stub"] is True
    assert json.loads(await ctx.redis.get(hb_key("watchdog")))["stub"] is False


async def test_ueberweisung_laeuft_ende_zu_ende(net, ctx):
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE  # jeder Schritt genau einmal, in Playbook-Reihenfolge
    assert all(s["outcome"] == "ok" and s["attempts"] == 1 for s in steps)
    assert len({s["trace_id"] for s in steps}) == 1
    types = [e.type for e in await _events(ctx, case_id)]
    assert types[0] == m.CASE_CREATED and types[-1] == m.CASE_COMPLETED
    assert types.count(m.STEP_DISPATCHED) == 8 and types.count(m.STEP_COMPLETED) == 8
    # LLM-Schritte liefen über llm.call (Mock) und sind mit Fall und Trace geloggt
    calls = ctx.store.query("SELECT * FROM llm_calls WHERE case_id=?", (case_id,))
    assert sorted(c["agent"] for c in calls) == sorted(
        s.split(":")[1] for s in SCHRITTE if s.split(":")[1] not in ("ds-pii-scanner", "ueb-versand-kim-mock")
    )
    assert {c["tier"] for c in calls if c["agent"] == "krit-ueberweisung"} == {"critic"}
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_fall_ohne_playbook_wird_gemeldet(net, ctx):
    case_id = await ctx.new_case("unbekannter_typ", {"synthetisch": True}, "test")
    await wait_for(lambda: _status(ctx, case_id) == "ohne_playbook")
    assert m.CASE_NO_PLAYBOOK in [e.type for e in await _events(ctx, case_id)]


async def test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren(net, ctx, monkeypatch):
    """ueb-parser hängt mitten im Schritt und wird hart beendet. Der Watchdog bemerkt das fehlende
    Lebenszeichen, der Supervisor startet neu, der neue Agent bearbeitet die offene Nachricht."""
    original = StubAgent.handle
    hanging = asyncio.Event()
    state = {"first": True}

    async def handle(self, task):
        if self.name == "ueb-parser" and state["first"]:
            state["first"] = False
            hanging.set()
            await asyncio.sleep(3600)
        return await original(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await asyncio.wait_for(hanging.wait(), 5)
    assert ctx.store.get_step(case_id, "2:ueb-parser") is None

    await ctx.redis.rpush(control_key("ueberweisung"), json.dumps({"cmd": "kill", "agent": "ueb-parser"}))
    supervisor = net.supervisors["ueberweisung"]
    await wait_for(lambda: supervisor.tasks[("ueb-parser", 0)].done())

    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    assert [s["step"] for s in ctx.store.get_steps(case_id)] == SCHRITTE  # nichts verloren, nichts doppelt
    assert supervisor.agents[("ueb-parser", 0)].restarts == 1
    events = await _events(ctx)
    stale = [e for e in events if e.type == m.AGENT_STALE and e.data["agent"] == "ueb-parser"]
    restarted = [e for e in events if e.type == m.AGENT_RESTARTED and e.data["agent"] == "ueb-parser"]
    assert len(stale) >= 1 and len(restarted) == 1
    # kein anderer Agent wurde grundlos neu gestartet
    assert {e.data["agent"] for e in events if e.type == m.AGENT_RESTARTED} == {"ueb-parser"}


async def test_watchdog_selbst_wird_vom_supervisor_neu_gestartet(net, ctx):
    supervisor = net.supervisors["betrieb"]
    supervisor.tasks[("watchdog", 0)].cancel()
    await wait_for(lambda: supervisor.agents[("watchdog", 0)].restarts == 1)
    assert not supervisor.tasks[("watchdog", 0)].done()


# -- Engine einzeln: Ausnahmen im Ablauf ------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _engine(settings, redis):
    clock_fn = Clock()
    ctx = make_ctx(
        settings, redis, clock=SimClock(factor=1.0, real_anchor=1000.0, sim_anchor=0.0, time_fn=clock_fn)
    )
    return ctx, Engine(ctx, load_playbooks(settings.playbook_dir, ctx.registry.names())), clock_fn


async def _feed(ctx, engine, case_id, step, outcome="ok", type_=m.STEP_COMPLETED, data=None):
    case = ctx.store.get_case(case_id)
    await engine.process_event(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="ueberweisung_standard",
            step=step,
            type=type_,
            outcome=outcome,
            data=data or {},
        )
    )


async def _start(ctx, engine, upto: int):
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await engine.process_event((await _events(ctx, case_id))[0])
    for step in SCHRITTE[:upto]:
        await _feed(ctx, engine, case_id, step)
    return case_id


async def test_unvollstaendige_ueberweisung_fuehrt_zur_rueckfrage(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 3)
    await _feed(
        ctx, engine, case_id, "3:ueb-vollstaendigkeit", outcome="fail", data={"note": "Diagnose fehlt"}
    )
    state = ctx.store.get_case_state(case_id)
    assert state["status"] == "wartet_auf_rueckfrage" and "Diagnose fehlt" in state["detail"]
    event = [e for e in await _events(ctx, case_id) if e.type == m.CASE_RUECKFRAGE][0]
    assert event.data["to"] == "zuweiser" and event.data["mock"] is True


async def test_kritiker_ablehnung_eskaliert_an_menschen(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    await _feed(ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject")
    assert _status(ctx, case_id) == "eskaliert"
    review = ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,))
    assert len(review) == 1 and review[0]["status"] == "offen" and "Kritiker" in review[0]["reason"]
    # Freigabe durch einen Menschen: Der Ablauf geht mit dem nächsten Schritt weiter, nichts wird übersprungen
    await _feed(
        ctx, engine, case_id, "", type_=m.REVIEW_DECIDED, outcome=None, data={"entscheidung": "freigegeben"}
    )
    state = ctx.store.get_case_state(case_id)
    assert (state["status"], state["step_id"]) == ("laeuft", "6:ueb-versand-kim-mock")


async def test_dead_letter_ohne_behandlung_eskaliert(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 2)
    await _feed(
        ctx,
        engine,
        case_id,
        "2:ueb-parser",
        type_=m.STEP_DEAD_LETTER,
        outcome="fail",
        data={"reason": "3 Versuche"},
    )
    assert _status(ctx, case_id) == "eskaliert"


async def test_dubletten_und_nachzuegler_werden_ignoriert(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 3)
    await _feed(ctx, engine, case_id, "1:ds-pii-scanner")  # alt
    await _feed(ctx, engine, case_id, "2:ueb-parser")  # Dublette
    state = ctx.store.get_case_state(case_id)
    assert (state["step_id"], state["status"]) == ("3:ueb-vollstaendigkeit", "laeuft")
    dispatched = [e for e in await _events(ctx, case_id) if e.type == m.STEP_DISPATCHED]
    assert len(dispatched) == 4


async def test_frist_14_tage_ruft_fristenwaechter_dann_weiter(settings, redis):
    ctx, engine, clock_fn = _engine(settings, redis)
    case_id = await _start(ctx, engine, 7)
    state = ctx.store.get_case_state(case_id)
    assert state["step_id"] == "7:ueb-befund-ruecklauf" and state["deadline_sim"] is not None
    clock_fn.t += 13 * 86400
    await engine.tick()
    assert ctx.store.get_case_state(case_id)["step_id"] == "7:ueb-befund-ruecklauf"
    clock_fn.t += 2 * 86400  # Tag 15: Frist abgelaufen
    await engine.tick()
    state = ctx.store.get_case_state(case_id)
    assert (state["agent"], state["step_id"]) == (
        "ueb-fristen-waechter",
        "7:ueb-befund-ruecklauf~ueb-fristen-waechter",
    )
    await engine.tick()  # Frist löst nur einmal aus
    assert len([e for e in await _events(ctx, case_id) if e.type == m.STEP_TIMEOUT]) == 1
    await _feed(ctx, engine, case_id, "7:ueb-befund-ruecklauf")  # Nachzügler des ursprünglichen Schritts
    assert ctx.store.get_case_state(case_id)["status"] == "laeuft"
    await _feed(ctx, engine, case_id, "7:ueb-befund-ruecklauf~ueb-fristen-waechter")
    assert _status(ctx, case_id) == "abgeschlossen"
