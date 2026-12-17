"""B01 Nachprüfung Kern (Phase 1): Sind die Befunde B01-1 … B01-13 wirklich behoben?

Anders als die Originaltests in `docs/pruefung/phase1/b01/` behauptet hier JEDER Test die zugesagte
Eigenschaft. Grün = Eigenschaft hält. Rot = Befund (Restmangel oder Folgefehler der Behebung).
Tests, die einen neuen Befund vorführen, tragen `nX` im Namen (B01-N1 …) und sind zum Zeitpunkt der
Nachprüfung rot.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from src.core import messages as m
from src.core.agent import Agent, Defer, hb_key
from src.core.bus import DELAYED, EVENTS, agent_stream, group_name
from src.core.limits import BudgetStopped, RateLimited
from src.core.messages import Event, StepResult, Task
from src.core.runner import Supervisor, control_key, proc_key
from tests.conftest import wait_for
from tests.test_netzwerk import UEB, _engine

STEP = "0:ueb-parser"


def _task(step=STEP, case="c1", agent="ueb-parser") -> Task:
    return Task(case_id=case, trace_id="t1", playbook="pb", step=step, agent=agent)


async def _events(ctx, type_=None) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if type_ is None or e.type == type_]


def _with(ctx, **overrides):
    """Kontext mit geänderten Einstellungen (Settings ist eingefroren)."""
    return dataclasses.replace(ctx, settings=dataclasses.replace(ctx.settings, **overrides))


def _make(ctx, cls, replica=0, replicas=1, name="ueb-parser") -> Agent:
    spec = ctx.registry.get(name).model_copy(update={"replicas": replicas})
    return cls(ctx, spec, replica)


async def _stop(*pairs) -> None:
    for agent, _run in pairs:
        agent.stop()
    for _agent, run in pairs:
        try:
            await asyncio.wait_for(run, 5)
        except Exception:  # noqa: BLE001
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)


class Ok(Agent):
    calls = 0

    async def handle(self, task):
        type(self).calls += 1
        return StepResult(data={"n": type(self).calls})


@pytest.fixture(autouse=True)
def _reset():
    Ok.calls = 0


# ================================ B01-1 release_due ==========================================
async def test_b01_1_erneutes_zurueckstellen_im_rennen_bleibt_erhalten(ctx):
    """Originalszenario des Prüfers (Agent stellt erneut zurück, bevor die Engine ZREM ausführt),
    aber mit der zugesagten Eigenschaft: Der Auftrag ist danach noch vorhanden."""

    class AlwaysDefers(Agent):
        calls = 0

        async def handle(self, task):
            AlwaysDefers.calls += 1
            raise Defer(self.ctx.clock.now() + 3600, "wartet")

    await ctx.bus.send_task(_task())
    agent = _make(ctx, AlwaysDefers)
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: ctx.redis.zcard(DELAYED))
    orig_zrem = ctx.redis.zrem

    async def slow_zrem(*a, **kw):
        await wait_for(lambda: AlwaysDefers.calls == 2)
        await asyncio.sleep(0.1)
        return await orig_zrem(*a, **kw)

    ctx.redis.zrem = slow_zrem
    try:
        assert await ctx.bus.release_due(ctx.clock.now() + 3601) == 1
    finally:
        ctx.redis.zrem = orig_zrem
    await asyncio.sleep(0.2)
    await _stop((agent, run))
    assert AlwaysDefers.calls == 2
    assert await ctx.redis.zcard(DELAYED) == 1  # die neue Zurückstellung hat das Aufräumen überlebt
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert await ctx.redis.xlen(agent.stream) == 0 and await ctx.redis.hlen(f"deliveries:{agent.stream}") == 0


async def test_b01_1_absturz_zwischen_xadd_und_zrem_doppelt_aber_nicht_verloren(ctx):
    """Engine stirbt nach XADD, vor ZREM: Auftrag kommt doppelt, wird aber genau einmal ausgeführt."""
    await ctx.bus.schedule(_task(), 10.0)
    orig_zrem = ctx.redis.zrem

    async def dies(*a, **kw):
        raise ConnectionError("Engine stirbt hier")

    ctx.redis.zrem = dies
    with pytest.raises(ConnectionError):
        await ctx.bus.release_due(20.0)
    ctx.redis.zrem = orig_zrem
    assert await ctx.bus.release_due(20.0) == 1 and await ctx.redis.zcard(DELAYED) == 0
    agent = _make(ctx, Ok)
    assert await ctx.redis.xlen(agent.stream) == 2
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: _len0(ctx, agent))
    await _stop((agent, run))
    assert Ok.calls == 1 and len(ctx.store.get_steps("c1")) == 1


async def _len0(ctx, agent) -> bool:
    return await ctx.redis.xlen(agent.stream) == 0


async def test_b01_n1_altformat_in_bus_delayed_legt_den_engine_takt_nicht_lahm(settings, redis):
    """Folgefehler der Behebung von B01-1: Das Format der Einträge in `bus:delayed` wurde geändert
    (vorher reines Task-JSON, jetzt {"id","task"}). Redis ist persistent (appendonly, Volume). Liegt
    beim Start der neuen Version noch ein Eintrag im alten Format, darf das die Engine nicht anhalten.
    Zugesagt (engine.py Kopf): „Kein Ereignis darf die Engine anhalten“ – der Takt prüft auch Fristen."""
    ctx, engine, clock_fn = _engine(settings, redis)
    alt = _task(case="alt")
    await redis.zadd(DELAYED, {alt.model_dump_json(): 0.0})  # so schrieb Commit 752a73d
    await ctx.bus.schedule(_task(case="neu"), 0.0)
    await engine.tick()  # darf nicht werfen
    assert await redis.get("hb:engine") is not None  # Lebenszeichen der Engine wird am Ende des Takts gesetzt
    assert await redis.xlen(agent_stream("ueb-parser")) >= 1  # der neue Auftrag wird trotzdem freigegeben


# ================================ B01-2 Watchdog wird neu gestartet ==========================
async def test_b01_2_gekillter_watchdog_kommt_zurueck_ohne_neustart_flut(ctx):
    sup = Supervisor(ctx, "betrieb")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: ("watchdog", 0) in sup.tasks)
    await ctx.redis.rpush(control_key("betrieb"), json.dumps({"cmd": "kill", "agent": "watchdog"}))
    await wait_for(lambda: sup.agents[("watchdog", 0)].restarts >= 1, max_s=6)
    await asyncio.sleep(1.5)
    restarts = sup.agents[("watchdog", 0)].restarts
    alive = not sup.tasks[("watchdog", 0)].done()
    sup.stop()
    await asyncio.wait_for(run, 5)
    assert alive and restarts == 1


async def test_b01_2_watchdog_der_beim_start_scheitert_wird_mit_pause_neu_gestartet(ctx, monkeypatch):
    from src.agents.betrieb import watchdog as wd

    async def boom(self):
        raise RuntimeError("setup kaputt")

    monkeypatch.setattr(wd.Watchdog, "setup", boom)
    sup = Supervisor(ctx, "betrieb")
    run = asyncio.create_task(sup.run())
    await asyncio.sleep(3.3)
    restarts = sup.agents[("watchdog", 0)].restarts
    sup.stop()
    await asyncio.wait_for(run, 5)
    print(f"Watchdog-Neustarts in 3,3 s bei dauerhaft scheiterndem setup(): {restarts}")
    assert 1 <= restarts <= 5  # Pause max(1 s, stale_after_s) zwischen zwei Neustarts


async def test_b01_n2_haengender_watchdog_wird_neu_gestartet(ctx, monkeypatch):
    """runner.py `_heal_watchdog` sagt zu: Neustart „auch, wenn er hängt“. Der Watchdog arbeitet
    ausschließlich in tick(); `busy_since` wird aber nur in `_process` (Nachrichten) gesetzt."""
    from src.agents.betrieb import watchdog as wd

    hanging = asyncio.Event()

    async def hang(self):
        hanging.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(wd.Watchdog, "tick", hang)
    # step_timeout_s so gewählt, dass die Hänger-Grenze (step_timeout_s + 30) bei 0,5 s liegt.
    sup = Supervisor(_with(ctx, step_timeout_s=-29.5), "betrieb")
    run = asyncio.create_task(sup.run())
    await asyncio.wait_for(hanging.wait(), 5)
    await asyncio.sleep(3.0)
    restarts = sup.agents[("watchdog", 0)].restarts
    busy = sup.agents[("watchdog", 0)].busy_since
    sup.stop()
    await asyncio.wait_for(run, 5)
    print(f"Watchdog hing 3 s in tick(): Neustarts={restarts}, busy_since={busy}")
    assert restarts >= 1


async def test_b01_2_kontrolle_haenger_erkennung_greift_wenn_busy_since_gesetzt_ist(ctx):
    """Kontrolle zu n2: Dieselbe Anordnung, aber busy_since ist gesetzt → Supervisor startet neu.
    Zeigt, dass n2 nicht an der Testanordnung scheitert."""
    sup = Supervisor(_with(ctx, step_timeout_s=-29.5), "betrieb")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: ("watchdog", 0) in sup.tasks)

    def neu_gestartet() -> bool:
        # Fällt das Setzen in einen laufenden Takt, setzt Agent.run busy_since danach auf None
        # (W-T62-4). Darum jedes Mal neu setzen, bis der Supervisor den Hänger erkennt. Das Objekt
        # jedes Mal neu holen: Der Neustart ersetzt es.
        dog = sup.agents[("watchdog", 0)]
        if dog.restarts >= 1:
            return True
        if dog.busy_since is None:
            dog.busy_since = time.time() - 5
        return False

    await wait_for(neu_gestartet, max_s=5)
    sup.stop()
    await asyncio.wait_for(run, 5)


# ================================ B01-3 / B01-8 Watchdog-Regeln in simulierter Zeit ==========
def _watchdog(ctx, monkeypatch, t0: float):
    """Watchdog mit Produktionswerten (Heartbeat 2 s, stale 8 s) und gestellter Uhr."""
    from src.agents.betrieb import watchdog as wd

    now = {"t": t0}
    monkeypatch.setattr(wd, "time", SimpleNamespace(time=lambda: now["t"]))
    prod = _with(ctx, heartbeat_s=2.0, stale_after_s=8.0, step_timeout_s=120.0)
    dog = wd.Watchdog(prod, prod.registry.get("watchdog"))
    dog.started = t0 - 100
    return dog, now


async def _commands(ctx) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    async for key in ctx.redis.scan_iter("control:*"):
        for raw in await ctx.redis.lrange(key, 0, -1):
            cmd = json.loads(raw)
            out.setdefault(cmd["agent"], []).append(cmd)
    return out


async def test_b01_3_toter_prozess_keine_gestapelten_befehle_aber_alarm(ctx, monkeypatch):
    """Alle Prozesse sterben bei t=0 (letztes Prozess-Lebenszeichen t=0, keine Agenten-Lebenszeichen).
    Der Watchdog tickt 130 s lang alle 2 s."""
    t0 = 1_000_000.0
    dog, now = _watchdog(ctx, monkeypatch, t0)
    groups = {s.group for s in ctx.registry.agents}
    for group in groups:
        await ctx.redis.set(proc_key(group), json.dumps({"ts": t0, "agents": 5}))
    for dt in range(9, 131, 2):
        now["t"] = t0 + dt
        await dog.tick()
    cmds = await _commands(ctx)
    most = max((len(v) for v in cmds.values()), default=0)
    alerts = [e for e in await _events(ctx, m.OPS_ALERT) if e.data.get("art") == "prozess-ausgefallen"]
    print(
        f"B01-3: Befehle je Agent höchstens {most}, gesamt {sum(len(v) for v in cmds.values())}; "
        f"Alarme prozess-ausgefallen: {len(alerts)} für {len({a.data['gruppe'] for a in alerts})} Gruppen"
    )
    assert most <= 1  # vor der Behebung wuchs die Liste unbegrenzt
    assert {a.data["gruppe"] for a in alerts} == groups


async def test_b01_8_messung_abstand_und_alarm_bei_dauerhaft_ausfallendem_agenten(ctx, monkeypatch):
    """In STAND.md als ungeprüft geführt (Auftrag T25). Hier nur Messung der Regel in gestellter Zeit:
    Prozess lebt, ein Agent sendet nie ein Lebenszeichen. Erwartet laut Zusage: wachsender Abstand,
    `ops.alert` ab 3 Neustarts in 5 min."""
    t0 = 1_000_000.0
    dog, now = _watchdog(ctx, monkeypatch, t0)
    victim = "ueb-parser"
    times: list[int] = []
    for dt in range(9, 901, 2):
        now["t"] = t0 + dt
        for spec in ctx.registry.agents:
            await ctx.redis.set(proc_key(spec.group), json.dumps({"ts": now["t"], "agents": 5}))
            if spec.name != victim:
                await ctx.redis.set(hb_key(spec.name), json.dumps({"ts": now["t"], "status": "bereit"}))
        await dog.tick()
        n = len((await _commands(ctx)).get(victim, []))
        if n > len(times):
            times.append(dt)
    alerts = [e for e in await _events(ctx, m.OPS_ALERT) if e.data.get("art") == "agent-fehlerhaeufung"]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    print(
        f"B01-8: Neustart-Befehle bei t={times}; Abstände={gaps}; Alarme agent-fehlerhaeufung={len(alerts)}"
    )
    assert gaps[:3] == sorted(gaps[:3]) and gaps[2] > gaps[0]  # wächst anfangs
    assert len(alerts) >= 1
    assert set((await _commands(ctx)).keys()) == {victim}  # gesunde Agenten bleiben unberührt


# ================================ B01-5 Zustellzähler =========================================
async def test_b01_5_harte_abbrueche_waehrend_drosselung_fuehren_nicht_in_den_dead_letter(ctx):
    """Wie der Regressionstest des Leads, aber mit hartem Abbruch (kill/cancel) statt stop()."""

    class Throttled(Agent):
        async def handle(self, task):
            raise BudgetStopped("Tagesbudget ausgeschöpft", retry_after=0.05)

    await ctx.bus.send_task(_task())
    for _ in range(ctx.settings.max_deliveries + 4):
        agent = _make(ctx, Throttled)
        run = asyncio.create_task(agent.run())
        await wait_for(lambda agent=agent: agent.status == "gedrosselt")
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 1
    # Danach läuft der Schritt normal durch und der Zähler ist leer.
    ok = _make(ctx, Ok)
    run = asyncio.create_task(ok.run())
    await wait_for(lambda: ctx.store.get_step("c1", STEP))
    await _stop((ok, run))
    assert await ctx.redis.hlen(f"deliveries:{ok.stream}") == 0 and await ctx.redis.xlen(ok.stream) == 0


async def test_b01_5_gegenprobe_giftnachricht_landet_weiterhin_im_dead_letter(ctx):
    """Der Schutz, für den der Zähler da ist, darf durch die Behebung nicht verloren gehen."""
    started = asyncio.Event()

    class Kills(Agent):
        async def handle(self, task):
            started.set()
            await asyncio.sleep(3600)

    await ctx.bus.send_task(_task())
    for _ in range(ctx.settings.max_deliveries + 1):
        started.clear()
        agent = _make(ctx, Kills)
        run = asyncio.create_task(agent.run())
        await wait_for(lambda: started.is_set() or ctx.store.query("SELECT * FROM dead_letter"))
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
    dead = ctx.store.query("SELECT reason FROM dead_letter")
    assert len(dead) == 1 and "Zu oft zugestellt" in dead[0]["reason"]
    assert len(await _events(ctx, m.STEP_DEAD_LETTER)) == 1
    assert await ctx.redis.xlen(agent.stream) == 0 and await ctx.redis.hlen(f"deliveries:{agent.stream}") == 0


# ================================ B01-6 Replikate =============================================
async def test_b01_6_zweites_replikat_uebernimmt_laufende_nachricht_nicht(ctx):
    """Automatische Übernahmefrist (claim_idle_ms=0): Replikat 0 schöpft alle Versuche mit Timeout
    aus. Replikat 1 läuft daneben im Leerlauf und darf die Nachricht nicht anfassen."""
    calls: list[int] = []
    auto = _with(ctx, claim_idle_ms=0, step_timeout_s=0.3)
    assert auto.settings.claim_idle >= (0.3 * 3 + 60) * 1000

    class Hangs(Agent):
        async def handle(self, task):
            calls.append(self.replica)
            await asyncio.sleep(3600)

    await auto.bus.send_task(_task())
    a0 = _make(auto, Hangs, 0, 2)
    r0 = asyncio.create_task(a0.run())
    await wait_for(lambda: calls == [0])
    a1 = _make(auto, Hangs, 1, 2)
    r1 = asyncio.create_task(a1.run())
    await wait_for(lambda: ctx.store.query("SELECT * FROM dead_letter"), max_s=6)
    await asyncio.sleep(0.3)
    await _stop((a0, r0), (a1, r1))
    assert calls == [0, 0, 0]
    assert len(ctx.store.query("SELECT * FROM dead_letter")) == 1
    assert len(await _events(ctx, m.STEP_DEAD_LETTER)) == 1


async def test_b01_6_zwei_replikate_viele_nachrichten_jede_genau_einmal(ctx):
    """Versuch, einen Schritt zu verdoppeln: 2 Replikate, 40 Nachrichten, automatische Frist."""
    auto = _with(ctx, claim_idle_ms=0)
    calls: list[str] = []

    class Count(Agent):
        async def handle(self, task):
            calls.append(task.case_id)
            await asyncio.sleep(0.005)
            return StepResult(data={"r": self.replica})

    for i in range(40):
        await auto.bus.send_task(_task(case=f"c{i}"))
    a0, a1 = _make(auto, Count, 0, 2), _make(auto, Count, 1, 2)
    r0, r1 = asyncio.create_task(a0.run()), asyncio.create_task(a1.run())
    await wait_for(lambda: a0.processed + a1.processed == 40)
    await _stop((a0, r0), (a1, r1))
    assert sorted(calls) == sorted(f"c{i}" for i in range(40))
    assert ctx.store.one("SELECT COUNT(*) AS n FROM steps")["n"] == 40
    assert len(await _events(ctx, m.STEP_COMPLETED)) == 40
    assert await ctx.redis.xlen(a0.stream) == 0 and await ctx.bus.pending_count(a0.stream, a0.group) == 0


async def test_b01_n3_drosselung_laenger_als_uebernahmefrist_fuehrt_nicht_zu_doppelter_arbeit(ctx):
    """Restmangel zu B01-6: Die Übernahmefrist deckt Timeout × Versuche ab, die Drosselschleife
    (agent.py, `except LLMUnavailable`) ist aber unbegrenzt (Tagesbudget: Stunden). Dauert die
    Drosselung länger als die Frist, übernimmt ein zweites Replikat die Nachricht, an der das erste
    noch wartet; beide rufen danach handle (also das Modell) auf. Hier im Kleinen: Frist 100 ms,
    Drosselung 600 ms."""
    calls: list[int] = []
    until = time.monotonic() + 0.6

    class Throttled(Agent):
        async def handle(self, task):
            if time.monotonic() < until:
                raise RateLimited("Budget", retry_after=0.05)
            calls.append(self.replica)
            await asyncio.sleep(0.05)
            return StepResult(data={"r": self.replica})

    await ctx.bus.send_task(_task())
    a0 = _make(ctx, Throttled, 0, 2)
    r0 = asyncio.create_task(a0.run())
    await wait_for(lambda: a0.status == "gedrosselt")
    a1 = _make(ctx, Throttled, 1, 2)
    r1 = asyncio.create_task(a1.run())
    await wait_for(lambda: ctx.store.get_step("c1", STEP))
    await asyncio.sleep(0.3)
    await _stop((a0, r0), (a1, r1))
    done = await _events(ctx, m.STEP_COMPLETED)
    print(f"B01-N3: handle-Aufrufe durch Replikate {calls}; step.completed-Ereignisse: {len(done)}")
    assert len(ctx.store.get_steps("c1")) == 1  # Speicher-Garantie
    assert len(calls) == 1  # keine doppelte Arbeit (doppelte Modellkosten)


# ================================ B01-7 Übernahme bei einem Replikat ==========================
async def test_b01_7_uebernahme_auch_im_laufenden_betrieb_bei_einem_replikat(ctx):
    """Die Nachricht verwaist erst, NACHDEM der Agent gestartet ist (nicht nur Übernahme beim Start)."""
    agent = _make(ctx, Ok)
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: agent.status == "bereit")
    await asyncio.sleep(0.3)
    await ctx.bus.send_task(_task())
    # Ein fremder Consumer derselben Gruppe schnappt sie weg und stirbt. Der Agent kann sie dabei
    # auch selbst zuerst lesen; dann ist nichts zu übernehmen und der Test gilt trotzdem.
    await ctx.bus.read_new(agent.stream, agent.group, "ueb-parser-7", block_ms=1)
    await wait_for(lambda: ctx.store.get_step("c1", STEP), max_s=4)
    await _stop((agent, run))
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 0


async def test_b01_7_fremde_pending_nachricht_wird_uebernommen_und_genau_einmal_bearbeitet(ctx):
    agent = _make(ctx, Ok)
    await ctx.bus.ensure_group(agent.stream, agent.group)
    for i in range(3):
        await ctx.bus.send_task(_task(case=f"c{i}"))
    got = await ctx.redis.xreadgroup(agent.group, "ueb-parser-9", {agent.stream: ">"}, count=3)
    assert len(got[0][1]) == 3
    await asyncio.sleep(ctx.settings.claim_idle / 1000 + 0.05)
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: agent.processed == 3, max_s=4)
    await _stop((agent, run))
    assert Ok.calls == 3 and ctx.store.one("SELECT COUNT(*) AS n FROM steps")["n"] == 3
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 0


# ================================ B01-9 Hänger / Neustart =====================================
async def test_b01_n4_neustart_eines_agenten_der_den_abbruch_schluckt_blockiert_den_supervisor_nicht(
    ctx, monkeypatch
):
    """Folgefehler zu B01-9: „Hängend“ (busy_since älter als step_timeout_s + 30) kann ein Agent nur
    werden, wenn sein handle den Abbruch durch `wait_for` nicht annimmt. Genau dann ordnet der
    Watchdog einen Neustart an. `Supervisor._cancel` wartet aber unbegrenzt auf das Ende der Task:
    Die Supervisor-Schleife steht, die ganze Gruppe bekommt keine Befehle mehr, das
    Prozess-Lebenszeichen bleibt stehen."""
    import src.core.runner as runner

    started, release = asyncio.Event(), asyncio.Event()

    class Stur(Agent):
        async def handle(self, task):
            started.set()
            while not release.is_set():
                try:
                    await asyncio.sleep(0.05)
                except (
                    asyncio.CancelledError
                ):  # schluckt den Abbruch (z. B. pauschales except in einer Schleife)
                    pass
            return StepResult(data={})

    original = runner.resolve_class
    monkeypatch.setattr(
        runner, "resolve_class", lambda spec: (Stur, False) if spec.name == "ueb-parser" else original(spec)
    )
    sup = Supervisor(ctx, "ueberweisung")
    run = asyncio.create_task(sup.run())
    restarts, proc_age = -1, -1.0
    try:
        await wait_for(lambda: ("ueb-parser", 0) in sup.tasks)
        await ctx.bus.send_task(_task())
        await asyncio.wait_for(started.wait(), 5)
        await wait_for(lambda: ctx.redis.get(proc_key("ueberweisung")))  # Supervisor-Schleife läuft
        await ctx.redis.rpush(
            control_key("ueberweisung"),
            json.dumps({"cmd": "restart", "agent": "ueb-parser", "grund": "hängt"}),
        )
        await asyncio.sleep(2.0)
        restarts = sup.agents[("ueb-parser", 0)].restarts
        proc_age = time.time() - json.loads(await ctx.redis.get(proc_key("ueberweisung")))["ts"]
        print(
            f"B01-N4: 2 s nach dem Neustart-Befehl: restarts={restarts}, "
            f"Prozess-Lebenszeichen {proc_age:.2f}s alt"
        )
    finally:
        # Aufräumen: Der geschluckte Abbruch ist verbraucht; ohne zweiten Abbruch wartet der
        # Supervisor ewig auf die alte Task.
        release.set()
        await asyncio.sleep(0.1)
        for task in list(sup.tasks.values()):
            task.cancel()
        sup.stop()
        try:
            await asyncio.wait_for(run, 10)
        except BaseException:  # noqa: BLE001
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
    assert restarts == 1 and proc_age < 1.0


async def test_b01_9_herunterfahren_bringt_laufenden_schritt_zu_ende(ctx, monkeypatch):
    """Sauberes Herunterfahren: Der laufende Schritt wird fertig, gespeichert und bestätigt."""
    import src.core.runner as runner

    started = asyncio.Event()

    class Slow(Agent):
        async def handle(self, task):
            started.set()
            await asyncio.sleep(0.4)
            return StepResult(data={"fertig": True})

    original = runner.resolve_class
    monkeypatch.setattr(
        runner, "resolve_class", lambda spec: (Slow, False) if spec.name == "ueb-parser" else original(spec)
    )
    sup = Supervisor(ctx, "ueberweisung")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: ("ueb-parser", 0) in sup.tasks)
    await ctx.bus.send_task(_task())
    await asyncio.wait_for(started.wait(), 5)
    sup.stop()
    await asyncio.wait_for(run, 5)
    assert ctx.store.get_step("c1", STEP)["result"] == {"fertig": True}
    assert await ctx.bus.pending_count(agent_stream("ueb-parser"), group_name("ueb-parser")) == 0
    assert len(await _events(ctx, m.STEP_COMPLETED)) == 1


# ================================ B01-10 verwaiste Fälle ======================================
async def test_b01_10_nachgeholter_fall_laeuft_genau_einmal_an(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    ctx.extras["orphan_grace_s"] = -1.0
    ctx.store.create_case("verwaist", "ueberweisung", "t9", UEB, 0.0, "test")
    for _ in range(5):
        await engine.tick()
    for event in await _events(ctx, m.CASE_CREATED):
        await engine.process_event(event)
    await engine.tick()
    assert ctx.store.get_case_state("verwaist")["status"] == "laeuft"
    assert len(await _events(ctx, m.STEP_DISPATCHED)) == 1  # Dubletten lösen keinen zweiten Auftrag aus
    assert await redis.xlen(agent_stream("intake-klassifizierer")) == 1


async def test_b01_10_junger_fall_wird_nicht_vorzeitig_nachgeholt(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    ctx.store.create_case("frisch", "ueberweisung", "t9", UEB, 0.0, "test")
    await engine.tick()
    assert await _events(ctx, m.CASE_CREATED) == []


async def test_b01_n5_nachholen_meldet_einen_verwaisten_fall_nicht_bei_jedem_takt_erneut(settings, redis):
    """Folgefehler der Behebung von B01-10: Solange die Engine das nachgeholte Ereignis noch nicht
    verarbeitet hat (Rückstau, Neustart), veröffentlicht JEDER Takt (0,5 s) für JEDEN Fall ohne
    Zustand ein weiteres case.created. Unter Rückstau wächst `stream:events` dadurch zusätzlich."""
    ctx, engine, _ = _engine(settings, redis)
    ctx.extras["orphan_grace_s"] = -1.0
    ctx.store.create_case("verwaist", "ueberweisung", "t9", UEB, 0.0, "test")
    for _ in range(10):
        await engine.tick()
    n = len(await _events(ctx, m.CASE_CREATED))
    print(f"B01-N5: 10 Takte ohne Verarbeitung → {n} case.created für denselben Fall")
    assert n == 1


# ================================ B01-11 Agenten-Streams ======================================
async def test_b01_11_stream_ist_nach_jedem_ausgang_leer(ctx):
    """ok, Dublette, beendeter Fall, Zurückstellung, Dead Letter (Fehler) und ungültige Nachricht."""

    class Mixed(Agent):
        async def handle(self, task):
            if task.case_id == "defer":
                raise Defer(self.ctx.clock.now() + 3600)
            if task.case_id == "boom":
                raise RuntimeError("kaputt")
            return StepResult(data={})

    agent = _make(ctx, Mixed)
    ctx.store.create_case("zu", "ueberweisung", "t", UEB, 0.0)
    ctx.store.set_case_state("zu", now_sim=0, playbook="pb", status="abgeschlossen")
    for case in ("ok", "ok", "zu", "defer", "boom"):
        await ctx.bus.send_task(_task(case=case))
    await ctx.redis.xadd(agent.stream, {"data": "kein json"})
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: len(ctx.store.query("SELECT * FROM dead_letter")) == 2)
    await wait_for(lambda: _len0(ctx, agent))
    await _stop((agent, run))
    assert await ctx.redis.xlen(agent.stream) == 0
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 0
    assert await ctx.redis.hlen(f"deliveries:{agent.stream}") == 0
    assert await ctx.redis.zcard(DELAYED) == 1
    assert len(ctx.store.get_steps("ok")) == 1


async def test_b01_11_rueckstau_stimmt_nach_dem_loeschen_weiter(ctx):
    """Folgefehler-Suche: Backpressure der Generatoren hängt an `Bus.backlog` (lag + pending). Nach
    XDEL kann Redis `lag` als unbekannt (nil) melden; dann würde der Rückstau zu klein gemeldet."""
    agent = _make(ctx, Ok)
    for i in range(3):
        await ctx.bus.send_task(_task(case=f"a{i}"))
    run = asyncio.create_task(agent.run())
    await wait_for(lambda: agent.processed == 3)
    await _stop((agent, run))
    assert await ctx.redis.xlen(agent.stream) == 0
    for i in range(5):
        await ctx.bus.send_task(_task(case=f"b{i}"))
    assert await ctx.bus.backlog(agent.stream, agent.group) == 5
    # eine davon zugestellt, aber unbestätigt: 1 pending + 4 noch nicht zugestellt
    await ctx.bus.read_new(agent.stream, agent.group, agent.consumer, block_ms=1)
    assert await ctx.bus.backlog(agent.stream, agent.group) == 5
    assert await ctx.max_backlog() == 5


async def test_b01_11_loeschen_durch_zweites_replikat_erzeugt_keinen_falschen_dead_letter(ctx):
    """Replikat 1 übernimmt, beendet, bestätigt und LÖSCHT die Nachricht, während Replikat 0 noch
    daran arbeitet. Replikat 0 darf danach weder abstürzen noch einen Dead Letter schreiben, und ein
    Neustart von Replikat 0 findet keine Geister-Nachricht."""
    release = asyncio.Event()

    class First(Agent):
        async def handle(self, task):
            if self.replica == 0:
                await release.wait()
            return StepResult(data={"r": self.replica})

    await ctx.bus.send_task(_task())
    a0 = _make(ctx, First, 0, 2)
    r0 = asyncio.create_task(a0.run())
    await wait_for(lambda: a0.status == "arbeitet")
    a1 = _make(ctx, First, 1, 2)
    r1 = asyncio.create_task(a1.run())
    await wait_for(lambda: a1.processed == 1, max_s=4)
    assert await ctx.redis.xlen(a0.stream) == 0
    release.set()
    await wait_for(lambda: a0.processed == 1)
    await _stop((a0, r0), (a1, r1))
    again = _make(ctx, First, 0, 2)
    run = asyncio.create_task(again.run())
    await asyncio.sleep(0.3)
    await _stop((again, run))
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert ctx.store.get_step("c1", STEP)["result"] == {"r": 1} and len(ctx.store.get_steps("c1")) == 1
    assert {e.outcome for e in await _events(ctx, m.STEP_COMPLETED)} == {"ok"}
    assert await ctx.bus.pending_count(a0.stream, a0.group) == 0


# ================================ B01-12 SQLite ===============================================
def test_b01_12_busy_timeout_ist_kuerzer_als_die_frist_fuer_lebenszeichen(tmp_path):
    from src.core.config import load_settings
    from src.core.store import Store

    prod = load_settings(db_path=str(tmp_path / "x.db"))
    store = Store(prod.db_path)
    busy_ms = store.db.execute("PRAGMA busy_timeout").fetchone()[0]
    store.close()
    print(
        f"B01-12: busy_timeout={busy_ms} ms, heartbeat_s={prod.heartbeat_s}, stale_after_s={prod.stale_after_s}"
    )
    assert busy_ms == 5000
    # Ein blockierter Schreibzugriff hält die Ereignisschleife (und damit den Heartbeat) so lange an.
    assert busy_ms / 1000 + prod.heartbeat_s < prod.stale_after_s


async def test_b01_12_gesperrte_datenbank_verliert_keine_nachricht(ctx):
    """Schreibsperre länger als busy_timeout: Der Agent darf scheitern, die Nachricht muss pending
    bleiben und nach Ende der Sperre genau ein Ergebnis liefern."""
    ctx.store.db.execute("PRAGMA busy_timeout=100")
    other = sqlite3.connect(ctx.settings.db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    await ctx.bus.send_task(_task())
    agent = _make(ctx, Ok)
    run = asyncio.create_task(agent.run())
    done, _ = await asyncio.wait([run], timeout=3)
    crashed = bool(done) and run.exception() is not None
    if not done:
        await _stop((agent, run))
    assert ctx.store.get_step("c1", STEP) is None
    assert await ctx.bus.pending_count(agent.stream, agent.group) == 1
    other.execute("ROLLBACK")
    other.close()
    again = _make(ctx, Ok)
    run = asyncio.create_task(again.run())
    await wait_for(lambda: ctx.store.get_step("c1", STEP))
    await _stop((again, run))
    print(f"B01-12: Agent bei gesperrter DB abgestürzt={crashed}; handle-Aufrufe insgesamt={Ok.calls}")
    assert len(ctx.store.get_steps("c1")) == 1 and await ctx.redis.xlen(again.stream) == 0


# ================================ B01-13 defektes Modul =======================================
def _break(monkeypatch, name="ueb-parser", flag=None):
    import src.core.runner as runner

    original = runner.resolve_class

    def broken(spec):
        if spec.name == name and (flag is None or flag["on"]):
            raise ImportError("Modul defekt")
        return original(spec)

    monkeypatch.setattr(runner, "resolve_class", broken)


async def test_b01_13_gruppe_arbeitet_trotz_defektem_modul(ctx, monkeypatch):
    _break(monkeypatch)
    sup = Supervisor(ctx, "ueberweisung")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: len(sup.tasks) == 5)
    ctx.store.create_case("c1", "ueberweisung", "t1", UEB, 0.0)
    await ctx.bus.send_task(_task(step="3:ueb-vollstaendigkeit", agent="ueb-vollstaendigkeit"))
    await wait_for(lambda: ctx.store.get_step("c1", "3:ueb-vollstaendigkeit"))
    await wait_for(
        lambda: ctx.store.query(
            "SELECT * FROM agent_status WHERE agent='ueb-parser' AND status='ausgefallen'"
        )
    )
    sup.stop()
    await asyncio.wait_for(run, 5)


async def test_b01_n6_gescheiterter_neustart_wird_nicht_als_neustart_gemeldet(ctx, monkeypatch):
    """Folgefehler der Behebung von B01-13: `Supervisor.restart` meldet `agent.restarted` und loggt
    „neu gestartet“, auch wenn `_start` gescheitert ist (Modul inzwischen defekt). Der Agent läuft
    nicht, das Ereignis behauptet das Gegenteil."""
    flag = {"on": False}
    _break(monkeypatch, flag=flag)
    sup = Supervisor(ctx, "ueberweisung")
    run = asyncio.create_task(sup.run())
    await wait_for(lambda: len(sup.tasks) == 6)
    flag["on"] = True
    await ctx.redis.rpush(control_key("ueberweisung"), json.dumps({"cmd": "restart", "agent": "ueb-parser"}))
    await wait_for(lambda: "ueb-parser" in sup.failed)
    await asyncio.sleep(0.4)
    running = not sup.tasks[("ueb-parser", 0)].done()
    restarted = [e for e in await _events(ctx, m.AGENT_RESTARTED) if e.data.get("agent") == "ueb-parser"]
    sup.stop()
    await asyncio.wait_for(run, 5)
    print(f"B01-N6: Agent läuft={running}; agent.restarted-Ereignisse={len(restarted)}")
    assert not running
    assert restarted == []
