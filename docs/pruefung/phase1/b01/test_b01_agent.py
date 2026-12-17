"""B01 Prüfer Kern: Versuche, die Garantien zu widerlegen. Jeder Test ist so geschrieben, dass er
BESTEHT, wenn der Mangel vorhanden ist (Nachweis), und im Docstring steht, was er zeigt."""

from __future__ import annotations

import asyncio
import json

from src.core import messages as m
from src.core.agent import Agent, Defer
from src.core.bus import DELAYED, EVENTS, agent_stream, group_name
from src.core.limits import BudgetStopped
from src.core.messages import Event, StepResult, Task
from src.core.runner import Supervisor, control_key
from tests.conftest import wait_for


def _task(step="0:ueb-parser", case="c1") -> Task:
    return Task(case_id=case, trace_id="t1", playbook="pb", step=step, agent="ueb-parser")


async def _events(ctx) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    return [Event.model_validate_json(fields["data"]) for _id, fields in rows]


def _make(ctx, cls, replica=0, replicas=1) -> Agent:
    spec = ctx.registry.get("ueb-parser").model_copy(update={"replicas": replicas})
    return cls(ctx, spec, replica)


async def test_b01_1_defer_race_release_due_verliert_nachricht(ctx):
    """release_due: XADD, dann ZREM. Bearbeitet der Agent die freigegebene Nachricht und stellt sie
    ERNEUT zurück (gleiches Task-JSON = gleiches ZSET-Mitglied), bevor die Engine ZREM ausführt,
    löscht ZREM den neuen Eintrag. Nachricht ist dann weder im Stream (ack) noch im ZSET."""

    class AlwaysDefers(Agent):
        calls = 0

        async def handle(self, task):
            AlwaysDefers.calls += 1
            raise Defer(self.ctx.clock.now() + 3600, "wartet")

    await ctx.bus.send_task(_task())
    agent = _make(ctx, AlwaysDefers)
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: ctx.redis.zcard(DELAYED))
    assert AlwaysDefers.calls == 1

    # Engine-Seite verzögern: zwischen XADD und ZREM vergeht Zeit (anderer Prozess, GC, SQLite-Sperre).
    orig_zrem = ctx.redis.zrem

    async def slow_zrem(*a, **kw):
        await wait_for(lambda: AlwaysDefers.calls == 2)  # Agent hat erneut zurückgestellt
        await asyncio.sleep(0.1)
        return await orig_zrem(*a, **kw)

    ctx.redis.zrem = slow_zrem
    try:
        assert await ctx.bus.release_due(ctx.clock.now() + 3601) == 1
    finally:
        ctx.redis.zrem = orig_zrem
    await asyncio.sleep(0.2)
    agent.stop()
    await asyncio.wait_for(run, 3)
    delayed = await ctx.redis.zcard(DELAYED)
    backlog = await ctx.bus.backlog(agent.stream, agent.group)
    print(f"B01-1: calls={AlwaysDefers.calls} delayed={delayed} backlog={backlog} "
          f"step={ctx.store.get_step('c1', '0:ueb-parser')} dead={ctx.store.query('SELECT * FROM dead_letter')}")
    assert delayed == 0 and backlog == 0  # VERLOREN: nirgends mehr vorhanden
    assert ctx.store.get_step("c1", "0:ueb-parser") is None
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_b01_2_gekillter_watchdog_wird_nie_neu_gestartet(ctx):
    """Chaos-Befehl kill auf den Watchdog: Supervisor trägt ihn in `killed` ein und heilt ihn nicht;
    der Watchdog überspringt sich selbst. Danach startet niemand mehr irgendeinen Agenten neu."""
    sup = Supervisor(ctx, "betrieb")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: ("watchdog", 0) in sup.tasks)
    await ctx.redis.rpush(control_key("betrieb"), json.dumps({"cmd": "kill", "agent": "watchdog"}))
    await wait_for(lambda: sup.tasks[("watchdog", 0)].done())
    await asyncio.sleep(2.0)  # stale_after_s=0.4 → 5x Frist
    done = sup.tasks[("watchdog", 0)].done()
    restarts = sup.agents[("watchdog", 0)].restarts
    print(f"B01-2: watchdog done={done} restarts={restarts} nach 2.0s (stale_after_s=0.4)")
    sup.stop()
    await asyncio.wait_for(run, 5)
    assert done and restarts == 0


async def test_b01_3_watchdog_tick_fehler_neustart_flut(ctx, monkeypatch):
    """Ausnahme in tick() beendet den Agenten. Beim Watchdog startet der Supervisor ohne Pause/Limit neu."""
    from src.agents.betrieb import watchdog as wd

    async def boom(self):
        raise RuntimeError("tick kaputt")

    monkeypatch.setattr(wd.Watchdog, "tick", boom)
    sup = Supervisor(ctx, "betrieb")
    run = asyncio.create_task(sup.run())
    await asyncio.sleep(2.0)
    restarts = sup.agents[("watchdog", 0)].restarts
    n_events = len([e for e in await _events(ctx) if e.type == m.AGENT_RESTARTED])
    print(f"B01-3: watchdog-Neustarts in 2.0s: {restarts}, agent.restarted-Ereignisse: {n_events}")
    sup.stop()
    await asyncio.wait_for(run, 5)
    assert restarts >= 10


async def test_b01_4_replikat_stiehlt_laufende_nachricht_doppelte_bearbeitung(ctx):
    """claim_idle_ms (Standard 15 s) < step_timeout_s (120 s): Replikat 1 übernimmt per XAUTOCLAIM eine
    Nachricht, an der Replikat 0 noch arbeitet. handle läuft zweimal; save_step(False) wird ignoriert und
    das zweite Ereignis trägt ein anderes outcome als das gespeicherte Ergebnis."""
    calls = []

    class Slow(Agent):
        async def handle(self, task):
            calls.append(self.replica)
            await asyncio.sleep(0.5)  # > claim_idle_ms=100 im Test
            return StepResult(outcome="ok" if self.replica == 0 else "reject", data={"r": self.replica})

    await ctx.bus.send_task(_task())
    a0 = _make(ctx, Slow, 0, 2)
    r0 = asyncio.create_task(a0.run())
    await wait_for(lambda: calls == [0])
    a1 = _make(ctx, Slow, 1, 2)
    r1 = asyncio.create_task(a1.run())
    await wait_for(lambda: a0.processed + a1.processed == 2, max_s=5)
    for a in (a0, a1):
        a.stop()
    await asyncio.wait_for(asyncio.gather(r0, r1), 5)
    stored = ctx.store.get_step("c1", "0:ueb-parser")
    outs = [e.outcome for e in await _events(ctx) if e.type == m.STEP_COMPLETED]
    print(f"B01-4: handle-Aufrufe durch Replikate {calls}; gespeichert outcome={stored['outcome']} "
          f"result={stored['result']}; Ereignisse outcome={outs}; Zeilen={len(ctx.store.get_steps('c1'))}")
    assert calls == [0, 1]
    assert len(ctx.store.get_steps("c1")) == 1  # Garantie 2 (Speicher) hält
    assert stored["outcome"] == "ok" and outs == ["ok", "reject"]  # Ereignis widerspricht Speicher


async def test_b01_5_verwaiste_pending_nachricht_bei_replicas_1(ctx):
    """Nachricht pending bei Consumer 'ueb-parser-1' (früheres Replikat). Mit replicas=1 läuft kein
    XAUTOCLAIM → Nachricht bleibt für immer pending."""

    class Ok(Agent):
        async def handle(self, task):
            return StepResult()

    stream, group = agent_stream("ueb-parser"), group_name("ueb-parser")
    await ctx.bus.ensure_group(stream, group)
    await ctx.bus.send_task(_task())
    assert len(await ctx.bus.read_new(stream, group, "ueb-parser-1", block_ms=10)) == 1  # Replikat 1 stirbt
    agent = _make(ctx, Ok, 0, 1)
    run = asyncio.create_task(agent.run())
    await asyncio.sleep(1.0)  # claim_idle_ms=100 → 10x Frist
    agent.stop()
    await asyncio.wait_for(run, 3)
    pending = await ctx.bus.pending_count(stream, group)
    print(f"B01-5: pending={pending} step={ctx.store.get_step('c1', '0:ueb-parser')}")
    assert pending == 1 and ctx.store.get_step("c1", "0:ueb-parser") is None


async def test_b01_6_drosselung_plus_neustarts_fuehrt_zu_dead_letter(ctx):
    """Budget-Stopp über längere Zeit: Jeder Neustart (sauber!) während der Drosselung erhöht den
    Zustellzähler. Nach max_deliveries=6 Neustarts → Dead Letter, obwohl handle nie fehlschlug."""

    class Throttled(Agent):
        async def handle(self, task):
            raise BudgetStopped("Tagesbudget ausgeschöpft", retry_after=0.05)

    await ctx.bus.send_task(_task())
    n = 0
    while not ctx.store.query("SELECT * FROM dead_letter") and n < 20:
        n += 1
        agent = _make(ctx, Throttled)
        run = asyncio.create_task(agent.run())
        await asyncio.sleep(0.15)
        agent.stop()  # sauberes Herunterfahren
        await asyncio.wait_for(run, 3)
    dead = ctx.store.query("SELECT reason FROM dead_letter")
    print(f"B01-6: Dead Letter nach {n} sauberen Starts: {dead}")
    assert dead and "Zu oft zugestellt" in dead[0]["reason"] and n == ctx.settings.max_deliveries + 1


async def test_b01_7_haengender_agent_heartbeat_laeuft_weiter(ctx):
    """handle hängt (await), Heartbeat-Task läuft weiter → Watchdog sieht 'frisch'. Einzige Rettung ist
    step_timeout_s (hier 5 s, Standard 120 s) x max_retries."""
    from src.core.agent import hb_key

    started = asyncio.Event()

    class Hangs(Agent):
        async def handle(self, task):
            started.set()
            await asyncio.sleep(3600)

    await ctx.bus.send_task(_task())
    agent = _make(ctx, Hangs)
    run = asyncio.create_task(agent.run())
    await asyncio.wait_for(started.wait(), 3)
    await asyncio.sleep(1.5)  # > 3x stale_after_s
    import time

    beat = json.loads(await ctx.redis.get(hb_key("ueb-parser")))
    age = time.time() - beat["ts"]
    print(f"B01-7: nach 1.5s Hängen: Heartbeat-Alter={age:.2f}s status={beat['status']} (stale_after_s=0.4)")
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    assert age < ctx.settings.stale_after_s and beat["status"] == "arbeitet"


async def test_b01_8_setup_fehler_endlose_neustarts(ctx, monkeypatch):
    """Agent, dessen setup() immer scheitert: Watchdog ordnet alle 2*stale_after_s einen Neustart an,
    ohne Obergrenze, ohne Alarm (nur agent.stale/agent.restarted)."""
    from src.agents import stub

    async def boom(self):
        raise RuntimeError("setup kaputt")

    monkeypatch.setattr(stub.StubAgent, "setup", boom)
    sups = [Supervisor(ctx, g) for g in ("betrieb", "datenschutz")]
    runs = [asyncio.create_task(s.run()) for s in sups]
    await asyncio.sleep(4.0)
    victim = next(k for k, a in sups[1].agents.items() if a.is_stub)
    restarts = sups[1].agents[victim].restarts
    types = [e.type for e in await _events(ctx)]
    print(f"B01-8: {victim[0]} Neustarts in 4s: {restarts}; Ereignistypen: "
          f"{ {t: types.count(t) for t in set(types)} }")
    for s in sups:
        s.stop()
    await asyncio.wait_for(asyncio.gather(*runs), 8)
    assert restarts >= 2 and m.OPS_ALERT not in types


async def test_b01_ok_kill_mitten_im_schritt_dann_neustart(ctx):
    """Positivkontrolle: Tod nach save_step, vor publish → nach Neustart Ereignis + ack, ein Ergebnis."""

    class Ok(Agent):
        calls = 0

        async def handle(self, task):
            Ok.calls += 1
            return StepResult(data={"n": Ok.calls})

    await ctx.bus.send_task(_task())
    a = _make(ctx, Ok)
    orig = ctx.bus.publish

    async def die(event):
        raise asyncio.CancelledError

    ctx.bus.publish = die
    run = asyncio.create_task(a.run())
    await asyncio.gather(run, return_exceptions=True)
    ctx.bus.publish = orig
    assert ctx.store.get_step("c1", "0:ueb-parser")["result"] == {"n": 1}
    assert await ctx.bus.pending_count(a.stream, a.group) == 1 and await _events(ctx) == []
    b = _make(ctx, Ok)
    run = asyncio.create_task(b.run())
    await wait_for(lambda: _events(ctx))
    b.stop()
    await asyncio.wait_for(run, 3)
    assert Ok.calls == 1 and len(ctx.store.get_steps("c1")) == 1
    assert await ctx.bus.pending_count(a.stream, a.group) == 0
    assert await ctx.redis.hlen(f"deliveries:{a.stream}") == 0
