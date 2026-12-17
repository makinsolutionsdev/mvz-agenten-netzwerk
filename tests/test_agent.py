"""Agenten-Basisklasse: Idempotenz, Wiederholung, Dead Letter, Absturz vor der Bestätigung."""

from __future__ import annotations

import asyncio

from pydantic import BaseModel

from src.core import messages as m
from src.core.agent import Agent, Defer
from src.core.bus import EVENTS, agent_stream
from src.core.limits import RateLimited
from src.core.messages import Event, StepResult, Task
from tests.conftest import wait_for


def _task(step="0:ueb-parser", case="c1") -> Task:
    return Task(case_id=case, trace_id="t1", playbook="pb", step=step, agent="ueb-parser")


async def _events(ctx) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    return [Event.model_validate_json(fields["data"]) for _id, fields in rows]


def _make(ctx, cls) -> Agent:
    return cls(ctx, ctx.registry.get("ueb-parser"))


class Ok(Agent):
    calls = 0

    async def handle(self, task):
        type(self).calls += 1
        return StepResult(data={"n": type(self).calls})


async def _run_until(agent: Agent, predicate):
    task = asyncio.create_task(agent.run())
    try:
        await wait_for(predicate)
    finally:
        agent.stop()
        await asyncio.wait_for(task, 3)


async def test_doppelte_nachricht_erzeugt_kein_zweites_ergebnis(ctx):
    Ok.calls = 0
    await ctx.bus.send_task(_task())
    await ctx.bus.send_task(_task())  # Dublette: gleicher Fall, gleicher Schritt
    agent = _make(ctx, Ok)

    async def both_acked():
        events = [e for e in await _events(ctx) if e.type == m.STEP_COMPLETED]
        return len(events) == 2 and await ctx.bus.backlog(agent.stream, agent.group) == 0

    await _run_until(agent, both_acked)
    assert Ok.calls == 1
    assert len(ctx.store.get_steps("c1")) == 1
    assert ctx.store.get_step("c1", "0:ueb-parser")["result"] == {"n": 1}


async def test_fehler_wird_wiederholt_dann_erfolg(ctx):
    class Flaky(Agent):
        calls = 0

        async def handle(self, task):
            Flaky.calls += 1
            if Flaky.calls < 3:
                raise RuntimeError("vorübergehend")
            return StepResult(data={"ok": True})

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Flaky)
    await _run_until(agent, lambda: ctx.store.get_step("c1", "0:ueb-parser"))
    assert Flaky.calls == 3
    assert ctx.store.get_step("c1", "0:ueb-parser")["attempts"] == 3
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_nach_drei_fehlversuchen_dead_letter_mit_grund(ctx):
    class Broken(Agent):
        calls = 0

        async def handle(self, task):
            Broken.calls += 1
            raise ValueError("kaputt")

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Broken)
    await _run_until(agent, lambda: ctx.store.query("SELECT * FROM dead_letter"))
    dead = ctx.store.query("SELECT * FROM dead_letter")
    assert Broken.calls == 3
    assert len(dead) == 1 and "kaputt" in dead[0]["reason"] and dead[0]["case_id"] == "c1"
    assert ctx.store.get_step("c1", "0:ueb-parser") is None
    assert [e.type for e in await _events(ctx)] == [m.STEP_DEAD_LETTER]
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 0


async def test_ungueltiges_ergebnis_wird_nicht_gespeichert(ctx):
    class Out(BaseModel):
        zahl: int

    class Wrong(Agent):
        output_model = Out

        async def handle(self, task):
            return StepResult(data={"zahl": "keine Zahl"})

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Wrong)
    await _run_until(agent, lambda: ctx.store.query("SELECT * FROM dead_letter"))
    assert ctx.store.get_step("c1", "0:ueb-parser") is None


async def test_ungueltige_nachricht_geht_in_dead_letter(ctx):
    await ctx.redis.xadd(agent_stream("ueb-parser"), {"data": "{kein json"})
    agent = _make(ctx, Ok)
    await _run_until(agent, lambda: ctx.store.query("SELECT * FROM dead_letter"))
    assert "Ungültige Nachricht" in ctx.store.query("SELECT * FROM dead_letter")[0]["reason"]


async def test_absturz_vor_ack_nachricht_geht_nicht_verloren(ctx):
    """Agent stirbt mitten im Schritt. Der neu gestartete Agent bearbeitet die Nachricht genau einmal."""
    started = asyncio.Event()

    class Hangs(Agent):
        async def handle(self, task):
            started.set()
            await asyncio.sleep(3600)

    Ok.calls = 0
    await ctx.bus.send_task(_task())
    first = _make(ctx, Hangs)
    run = asyncio.create_task(first.run())
    await asyncio.wait_for(started.wait(), 3)
    assert await ctx.bus.pending_count(first.stream, first.group) == 1
    run.cancel()  # harter Tod, kein ack
    await asyncio.gather(run, return_exceptions=True)
    assert ctx.store.get_step("c1", "0:ueb-parser") is None
    assert await ctx.bus.pending_count(first.stream, first.group) == 1

    second = _make(ctx, Ok)  # Neustart: gleicher Consumer-Name
    await _run_until(second, lambda: ctx.store.get_step("c1", "0:ueb-parser"))
    assert Ok.calls == 1
    assert await ctx.bus.pending_count(second.stream, second.group) == 0


async def test_absturz_nach_speichern_vor_ack_kein_doppeltes_ergebnis(ctx):
    """Ergebnis ist gespeichert, aber ack fehlt: nach Neustart nur Ereignis erneut, keine zweite Bearbeitung."""
    Ok.calls = 0
    ctx.store.save_step("c1", "0:ueb-parser", "ueb-parser", "ok", {"n": 99}, finished_sim=1.0)
    await ctx.bus.send_task(_task())
    agent = _make(ctx, Ok)
    await _run_until(agent, lambda: _events(ctx))
    assert Ok.calls == 0
    assert ctx.store.get_step("c1", "0:ueb-parser")["result"] == {"n": 99}


async def test_drosselung_verbraucht_keine_versuche(ctx):
    class Throttled(Agent):
        calls = 0

        async def handle(self, task):
            Throttled.calls += 1
            if Throttled.calls <= 5:
                raise RateLimited("429", retry_after=0.01)
            return StepResult(data={})

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Throttled)
    await _run_until(agent, lambda: ctx.store.get_step("c1", "0:ueb-parser"))
    assert Throttled.calls == 6  # mehr als max_retries, trotzdem kein Dead Letter
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_zurueckstellen_bis_simulierte_zeit(ctx):
    class Waits(Agent):
        calls = 0

        async def handle(self, task):
            Waits.calls += 1
            if Waits.calls == 1:
                raise Defer(self.ctx.clock.now() + 3600, "wartet auf Befund")
            return StepResult(data={"da": True})

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Waits)
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: ctx.redis.zcard("bus:delayed"))
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 0
    assert await ctx.bus.release_due(ctx.clock.now() + 3601) == 1
    await wait_for(lambda: ctx.store.get_step("c1", "0:ueb-parser"))
    agent.stop()
    await asyncio.wait_for(run, 3)
    assert Waits.calls == 2
