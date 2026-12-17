"""B09 / Prüfauftrag 5: Watchdog (T25) und Supervisor.

Neustart ohne Verlust und ohne Dublette (Absturz mitten im Schritt, ganzer Prozess weg), Abstand und
Alarm bei dauerhaft defektem Agenten, langsamer gesunder Agent, Hänger des Watchdogs selbst,
`Supervisor._cancel` ohne Frist, Wachstum von `ops:watchdog:verlauf`.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest

import src.agents.betrieb.watchdog as wd_mod
import src.core.runner as runner_mod
from src.agents.betrieb.watchdog import HANG_GRACE_S, OPS_WATCHDOG, OPS_WATCHDOG_HISTORY, Watchdog
from src.agents.stub import StubAgent
from src.core import messages as m
from src.core.agent import hb_key
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.messages import Event, Task
from src.core.registry import GROUPS
from src.core.runner import Supervisor, control_key, proc_key
from tests.conftest import make_ctx, wait_for

from .hilfen import befund

OPFER = "ueb-parser"
GRUPPE = "ueberweisung"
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
FERN = 4_000_000_000.0  # Lebenszeichen „aus der Zukunft“ bleiben über die ganze Simulation frisch


class Absturz(BaseException):
    """Beendet den Agenten-Task ohne jede Fehlerbehandlung (wie ein Programmfehler außerhalb von handle)."""


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _events(ctx) -> list[Event]:
    return [Event.model_validate_json(f["data"]) for _id, f in await ctx.redis.xrange(EVENTS)]


def _wd(ctx, zeit: dict) -> Watchdog:
    wd = Watchdog(ctx, ctx.registry.get("watchdog"))
    wd.now = lambda: zeit["t"]
    wd.started = zeit["t"] - 10_000
    return wd


async def _alle_gesund(ctx, ausser=()) -> None:
    for spec in ctx.registry.agents:
        if spec.name in ausser:
            await ctx.redis.delete(hb_key(spec.name))
        else:
            await ctx.redis.set(
                hb_key(spec.name), json.dumps({"ts": FERN, "status": "bereit", "busy_since": None})
            )
    for group in GROUPS:
        await ctx.redis.set(proc_key(group), json.dumps({"ts": FERN}))


async def _befehle(ctx, group: str = GRUPPE) -> list[dict]:
    return [json.loads(raw) for raw in await ctx.redis.lrange(control_key(group), 0, -1)]


@pytest.fixture
def prod(settings, redis):
    """Zeitkonstanten wie im Betrieb (Lebenszeichen 2 s, veraltet nach 8 s, Schritt 120 s)."""
    context = make_ctx(
        type(settings)(
            **{**settings.__dict__, "heartbeat_s": 2.0, "stale_after_s": 8.0, "step_timeout_s": 120.0}
        ),
        redis,
    )
    yield context
    context.store.close()


async def _dauerausfall(ctx, stunden: float, takt_s: float = 2.0):
    """Ein Agent ist dauerhaft tot, sein Prozess lebt. Gibt (Neustart-Zeitpunkte, Alarm-Zeitpunkte,
    größte Länge des Verlaufs) zurück. Der Watchdog wird alle 20 Minuten selbst neu gestartet."""
    zeit = {"t": 1_000_000.0}
    start = zeit["t"]
    await _alle_gesund(ctx, ausser=(OPFER,))
    wd = _wd(ctx, zeit)
    neustarts: list[float] = []
    alarme: list[float] = []
    laengste = 0
    gesehen = 0
    for i in range(int(stunden * 3600 / takt_s)):
        if i and i % int(1200 / takt_s) == 0:
            wd = _wd(ctx, zeit)
        await wd.tick()
        n = await ctx.redis.llen(control_key(GRUPPE))
        if n:
            neustarts.extend([zeit["t"] - start] * n)
            await ctx.redis.delete(control_key(GRUPPE))  # der Supervisor „führt aus“, der Agent bleibt tot
            laengste = max(laengste, len(json.loads(await ctx.redis.hget(OPS_WATCHDOG_HISTORY, OPFER))))
        events = await ctx.redis.xrange(EVENTS, min=f"({gesehen}" if gesehen else "-")
        for stream_id, fields in events:
            gesehen = stream_id
            event = Event.model_validate_json(fields["data"])
            if event.type == m.OPS_ALERT and event.data.get("art") == "agent-fehlerhaeufung":
                alarme.append(zeit["t"] - start)
        zeit["t"] += takt_s
    return neustarts, alarme, laengste


# ================================ Abstand und Alarm (B01-8) ========================================
async def test_dauerhaft_defekter_agent_erste_neustarts_mit_wachsendem_abstand(prod):
    neustarts, alarme, _ = await _dauerausfall(prod, stunden=0.05)
    abstaende = [b - a for a, b in zip(neustarts, neustarts[1:], strict=False)]
    assert abstaende[:3] == [16.0, 32.0, 64.0]  # 2x, 4x, 8x stale_after_s
    assert len(alarme) == 1 and alarme[0] == neustarts[2]  # beim dritten Neustart


@befund("B09-9", "Abstand wächst nicht bis zur Obergrenze, er fällt nach 5 Minuten wieder zurück")
async def test_dauerhaft_defekter_agent_abstand_faellt_nie_wieder(prod):
    """T25 meldet „Abstand wächst (2·, 4·, 8·, Obergrenze 300 s)“. Das Fenster des Verlaufs (300 s) ist
    aber so lang wie die Obergrenze: Sobald alte Neustarts aus dem Fenster fallen, sinkt die Zahl im
    Fenster und damit der Abstand. Bei einem dauerhaft defekten Agenten pendelt der Abstand."""
    neustarts, _alarme, _ = await _dauerausfall(prod, stunden=2)
    abstaende = [b - a for a, b in zip(neustarts, neustarts[1:], strict=False)]
    assert abstaende == sorted(abstaende), abstaende
    assert max(abstaende) >= 300.0


async def test_dauerhaft_defekter_agent_wird_genau_einmal_als_haeufung_gemeldet(prod):
    _neustarts, alarme, _ = await _dauerausfall(prod, stunden=2)
    assert len(alarme) == 1, alarme


async def test_verlauf_bleibt_klein_auch_nach_einem_tag_dauerausfall(prod):
    """`ops:watchdog:verlauf` wächst nicht: je Agent höchstens die Neustarts der letzten 300 s."""
    neustarts, _alarme, laengste = await _dauerausfall(prod, stunden=24, takt_s=8.0)
    assert len(neustarts) > 100
    assert laengste <= 6
    assert await prod.redis.hlen(OPS_WATCHDOG_HISTORY) == 1 and await prod.redis.hlen(OPS_WATCHDOG) == 39
    assert len(await prod.redis.hget(OPS_WATCHDOG_HISTORY, OPFER)) < 200


# ================================ langsamer, aber gesunder Agent ====================================
@pytest.mark.parametrize(("ueber", "neustart"), [(-0.5, False), (0.0, False), (0.5, True)])
async def test_haenger_grenze_schritt_timeout_plus_karenz(prod, ueber, neustart):
    zeit = {"t": 2_000_000.0}
    await _alle_gesund(prod)
    grenze = prod.settings.step_timeout_s + HANG_GRACE_S
    await prod.redis.set(
        hb_key(OPFER),
        json.dumps({"ts": zeit["t"], "status": "arbeitet", "busy_since": zeit["t"] - grenze - ueber}),
    )
    await _wd(prod, zeit).tick()
    assert bool(await _befehle(prod)) is neustart
    assert json.loads(await prod.redis.hget(OPS_WATCHDOG, OPFER))["zustand"] == (
        "hängt" if neustart else "ok"
    )


@pytest.fixture
def kurz(settings):
    return type(settings)(**{**settings.__dict__, "step_timeout_s": 1.0})


async def test_langsamer_gesunder_agent_wird_nicht_abgeschossen(kurz, redis, monkeypatch):
    """Jeder Versuch bleibt knapp unter dem Schritt-Timeout, mehrere Fälle direkt nacheinander, dazu ein
    Versuch, der regulär in den Timeout läuft und wiederholt wird. Karenz nur 0,2 s. Kein Neustart."""
    from tests.conftest import Net

    ctx = make_ctx(kurz, redis, hang_grace_s=0.2)
    net = Net(ctx)
    await net.start()
    try:
        original = StubAgent.handle
        state = {"n": 0}

        async def handle(self, task):
            if self.name == OPFER:
                state["n"] += 1
                await asyncio.sleep(
                    3.0 if state["n"] == 2 else 0.85
                )  # der zweite Versuch läuft in den Timeout
            return await original(self, task)

        monkeypatch.setattr(StubAgent, "handle", handle)
        ids = [await ctx.new_case("ueberweisung", UEB, "test") for _ in range(3)]
        await wait_for(lambda: all(_status(ctx, c) == "abgeschlossen" for c in ids), max_s=20)
        assert state["n"] == 4  # drei Fälle, ein wiederholter Versuch
        events = await _events(ctx)
        assert [e for e in events if e.type in (m.AGENT_STALE, m.AGENT_RESTARTED)] == []
        assert net.supervisors[GRUPPE].agents[(OPFER, 0)].restarts == 0
        assert ctx.store.query("SELECT * FROM dead_letter") == []
    finally:
        await net.stop()
        ctx.store.close()


# ================================ Neustart ohne Verlust, ohne Dublette ==============================
async def test_agent_stuerzt_mitten_im_schritt_ab_nachricht_wird_genau_einmal_erledigt(net, ctx, monkeypatch):
    """Anders als der Test der Suite (kill von außen): Der Agenten-Task endet von selbst mit einem
    Fehler, nachdem `handle` schon begonnen hat."""
    original = StubAgent.handle
    state = {"aufrufe": 0}

    async def handle(self, task):
        if self.name == OPFER:
            state["aufrufe"] += 1
            if state["aufrufe"] == 1:
                raise Absturz("mitten im Schritt")
        return await original(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen", max_s=15)
    assert state["aufrufe"] == 2  # at-least-once: der Schritt wurde erneut zugestellt
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE  # genau ein Ergebnis je Schritt
    events = await _events(ctx)
    done = [e.step for e in events if e.type == m.STEP_COMPLETED and e.case_id == case_id]
    assert sorted(done) == sorted(SCHRITTE)  # genau ein Abschluss-Ereignis je Schritt
    assert {e.data["agent"] for e in events if e.type == m.AGENT_RESTARTED} == {OPFER}
    assert len([e for e in events if e.type == m.AGENT_RESTARTED]) == 1
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert await ctx.redis.xlen(agent_stream(OPFER)) == 0
    assert await ctx.redis.hlen(f"deliveries:{agent_stream(OPFER)}") == 0


async def test_ganzer_prozess_weg_keine_befehle_dann_rueckkehr_ohne_verlust_und_dublette(
    net, ctx, monkeypatch
):
    """Die Gruppe ueberweisung verschwindet ohne Aufräumen (wie SIGKILL), während ueb-parser einen
    Schritt bearbeitet. Der Watchdog stapelt keine Befehle und meldet den Prozess. Ein neuer
    Supervisor (wie nach dem Neustart durch Docker) bearbeitet die offene Nachricht genau einmal."""
    monkeypatch.setattr(wd_mod, "PROC_STALE_S", 0.5)
    original = StubAgent.handle
    hanging = asyncio.Event()
    state = {"aufrufe": 0}

    async def handle(self, task):
        if self.name == OPFER:
            state["aufrufe"] += 1
            if state["aufrufe"] == 1:
                hanging.set()
                await asyncio.sleep(3600)
        return await original(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await asyncio.wait_for(hanging.wait(), 5)

    alt = net.supervisors[GRUPPE]

    async def nichts(*a, **k):
        return None

    alt.shutdown = nichts  # kein sauberes Beenden
    sup_task = net.tasks[1 + list(net.supervisors).index(GRUPPE)]
    sup_task.cancel()
    for task in alt.tasks.values():
        task.cancel()
    await asyncio.gather(sup_task, *alt.tasks.values(), return_exceptions=True)

    async def gemeldet():
        return [
            e
            for e in await _events(ctx)
            if e.type == m.OPS_ALERT and e.data.get("art") == "prozess-ausgefallen"
        ]

    alarm = await wait_for(gemeldet, max_s=10)
    assert alarm[0].data["gruppe"] == GRUPPE
    vorher = len(await _befehle(ctx))  # im Übergang angeordnet, siehe B09-13
    await asyncio.sleep(1.0)  # mehrere Takte des Watchdogs bei totem Prozess
    assert len(await _befehle(ctx)) == vorher  # ab der Meldung wird nichts mehr gestapelt
    assert len(await gemeldet()) == 1  # höchstens einmal je Minute
    assert json.loads(await ctx.redis.hget(OPS_WATCHDOG, OPFER))["zustand"] == "ausgefallen"
    assert _status(ctx, case_id) == "laeuft" and ctx.store.get_step(case_id, "2:ueb-parser") is None

    neu = Supervisor(ctx, GRUPPE)
    net.supervisors[GRUPPE] = neu
    net.tasks.append(asyncio.create_task(neu.run()))
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen", max_s=15)
    assert [s["step"] for s in ctx.store.get_steps(case_id)] == SCHRITTE
    events = await _events(ctx)
    done = [e.step for e in events if e.type == m.STEP_COMPLETED and e.case_id == case_id]
    assert sorted(done) == sorted(SCHRITTE)
    assert state["aufrufe"] == 2
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_watchdog_stirbt_zwischen_merken_und_befehl_neustart_kommt_spaeter_nie_doppelt(prod):
    zeit = {"t": 3_000_000.0}
    await _alle_gesund(prod, ausser=(OPFER,))
    wd = _wd(prod, zeit)
    original = prod.emit

    async def emit_stirbt(*a, **k):
        raise ConnectionError("Watchdog stirbt hier")

    prod.emit = emit_stirbt
    with pytest.raises(ConnectionError):
        await wd.tick()
    prod.emit = original
    assert await _befehle(prod) == []
    wd = _wd(prod, zeit)  # neu gestarteter Watchdog
    for _ in range(7):  # 14 s: noch im Abstand von 16 s
        zeit["t"] += 2
        await wd.tick()
    assert await _befehle(prod) == []
    zeit["t"] += 2
    await wd.tick()
    assert len(await _befehle(prod)) == 1
    stand = json.loads(await prod.redis.hget(OPS_WATCHDOG, OPFER))
    assert stand["restarts_gesamt"] == 2  # beschreibend: gezählt wird auch der nie gesendete Befehl


@befund("B09-13", "zwischen veraltetem Agenten- und veraltetem Prozess-Lebenszeichen ordnet der Watchdog Neustarts an")
async def test_prozess_stirbt_keine_neustart_befehle_und_keine_gezaehlten_neustarts(prod):
    """T25 meldet „Bei ausgefallenem Gruppenprozess 0 Befehle in control:<gruppe>“. Das gilt erst, wenn
    das Prozess-Lebenszeichen als veraltet gilt (nach 24 s bei 8 s `stale_after_s`). Die Agenten gelten
    aber schon nach 8 s als ausgefallen. Dazwischen bekommt jeder Agent der Gruppe Neustart-Befehle,
    `agent.stale`-Ereignisse und gezählte Neustarts, die nie stattfinden."""
    zeit = {"t": 6_000_000.0}
    await _alle_gesund(prod)
    gruppe = [s.name for s in prod.registry.group(GRUPPE)]
    for name in gruppe:  # letzter Herzschlag des Prozesses und seiner Agenten: jetzt
        await prod.redis.set(hb_key(name), json.dumps({"ts": zeit["t"], "status": "bereit", "busy_since": None}))
    await prod.redis.set(proc_key(GRUPPE), json.dumps({"ts": zeit["t"]}))
    wd = _wd(prod, zeit)
    for _ in range(60):  # zwei Minuten
        zeit["t"] += 2
        await wd.tick()
    befehle = await _befehle(prod)
    stale = [e for e in await _events(prod) if e.type == m.AGENT_STALE]
    gezaehlt = 0
    for name in gruppe:
        gezaehlt += json.loads(await prod.redis.hget(OPS_WATCHDOG, name))["restarts_gesamt"]
    assert (len(befehle), len(stale), gezaehlt) == (0, 0, 0), (len(befehle), len(stale), gezaehlt, len(gruppe))


# ================================ Watchdog selbst hängt ============================================
async def test_haengender_watchdog_wird_vom_supervisor_neu_gestartet(ctx, monkeypatch):
    """Vor Commit ca7f141 ein Befund (busy_since wurde nur um `handle` gesetzt, der Watchdog arbeitet
    aber nur in `tick()`; die Bedingung „Watchdog hängt“ konnte nie wahr werden). Seit ca7f141 setzt
    die Basisklasse `busy_since` auch um `tick()` (B01-N2). Hier nachgeprüft."""
    haengt = asyncio.Event()

    async def tick(self):
        haengt.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(Watchdog, "tick", tick)
    ctx.extras["self_heal_pause_s"] = 0.0
    sup = Supervisor(ctx, "betrieb")
    task = asyncio.create_task(sup.run())
    try:
        await asyncio.wait_for(haengt.wait(), 5)
        agent = sup.agents[("watchdog", 0)]

        class Spaeter:  # eine Stunde später, für `_heal_watchdog`
            time = staticmethod(lambda: time.time() + 3600)
            monotonic = staticmethod(lambda: time.monotonic() + 3600)

        monkeypatch.setattr(runner_mod, "time", Spaeter)
        await asyncio.sleep(0.3)  # mehrere Runden der Supervisor-Schleife
        beat = json.loads(await ctx.redis.get(hb_key("watchdog")))
        assert time.time() - beat["ts"] < 1.0  # das Lebenszeichen lief die ganze Zeit weiter
        assert sup.agents[("watchdog", 0)] is not agent and sup.agents[("watchdog", 0)].restarts >= 1
    finally:
        sup.stop()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_haenger_in_tick_eines_anderen_agenten_wird_ende_zu_ende_erkannt(kurz, redis, monkeypatch):
    """Seit ca7f141: Ein Agent, dessen `tick()` hängt, wird über `busy_since` erkannt und neu gestartet."""
    from src.agents.betrieb.audit_logger import AuditLogger
    from tests.conftest import Net

    original = AuditLogger.tick
    state = {"first": True}

    async def tick(self):
        if state["first"]:
            state["first"] = False
            await asyncio.sleep(3600)
        return await original(self)

    monkeypatch.setattr(AuditLogger, "tick", tick)
    ctx = make_ctx(kurz, redis, hang_grace_s=0.2)
    net = Net(ctx)
    await net.start()
    try:
        await wait_for(lambda: net.supervisors["betrieb"].agents[("audit-logger", 0)].restarts == 1, max_s=10)
        events = await _events(ctx)
        stale = [e for e in events if e.type == m.AGENT_STALE]
        assert [e.data["agent"] for e in stale] == ["audit-logger"] and "hängt" in stale[0].data["grund"]
    finally:
        await net.stop()
        ctx.store.close()


async def test_langer_aber_gesunder_takt_unter_der_grenze_wird_nicht_abgeschossen(prod):
    """Folge von ca7f141: Auch ein Takt zählt jetzt gegen Schritt-Timeout plus Karenz (150 s)."""
    zeit = {"t": 5_000_000.0}
    await _alle_gesund(prod)
    for dauer, erwartet in ((149.0, "ok"), (151.0, "hängt")):
        await prod.redis.set(
            hb_key("audit-logger"),
            json.dumps({"ts": zeit["t"], "status": "bereit", "busy_since": zeit["t"] - dauer}),
        )
        await _wd(prod, zeit).tick()
        assert json.loads(await prod.redis.hget(OPS_WATCHDOG, "audit-logger"))["zustand"] == erwartet


# ================================ Supervisor._cancel ohne Frist =====================================
@pytest.fixture
async def schlucker(ctx, monkeypatch):
    """Supervisor der Gruppe ueberweisung; ueb-parser hängt in handle und schluckt jeden Abbruch."""
    original = StubAgent.handle
    state = {"haengt": asyncio.Event(), "frei": asyncio.Event(), "abbrueche": 0}

    async def handle(self, task):
        if self.name == OPFER and not state["frei"].is_set():
            state["haengt"].set()
            while not state["frei"].is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    state["abbrueche"] += 1
        return await original(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)
    ctx.store.create_case("c1", "ueberweisung", "t1", UEB, 0.0, "test")
    sup = Supervisor(ctx, GRUPPE)
    task = asyncio.create_task(sup.run())
    await wait_for(lambda: len(sup.tasks) == len(ctx.registry.group(GRUPPE)))
    await ctx.bus.ensure_group(agent_stream(OPFER), group_name(OPFER))
    await ctx.bus.send_task(
        Task(case_id="c1", trace_id="t1", playbook="pb", step="2:ueb-parser", agent=OPFER)
    )
    await asyncio.wait_for(state["haengt"].wait(), 5)
    yield sup, state
    state["frei"].set()
    sup.stop()
    _done, pending = await asyncio.wait([task], timeout=5)
    for t in pending:
        t.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_supervisor_neustart_kehrt_auch_bei_abbruch_schluckendem_agenten_zurueck(schlucker):
    """Vor ca7f141 ein Befund (von B08 aus dem Code gelesen, von mir per Test belegt: `restart` kehrte
    nie zurück). Seit ca7f141 wartet `_cancel` höchstens `cancel_grace_s`. Hier nachgeprüft."""
    sup, state = schlucker
    restart = asyncio.ensure_future(sup.restart(OPFER, reason="B09"))
    await asyncio.sleep(1.5)
    try:
        assert state["abbrueche"] >= 1  # der Abbruch kam an und wurde geschluckt
        assert restart.done()
        assert len(sup.abandoned) == 1
    finally:
        state["frei"].set()
        await asyncio.wait_for(restart, 5)


async def test_supervisor_schleife_laeuft_weiter_waehrend_ein_neustart_haengt(schlucker, ctx):
    sup, state = schlucker
    await ctx.redis.rpush(control_key(GRUPPE), json.dumps({"cmd": "restart", "agent": OPFER, "grund": "B09"}))
    await wait_for(lambda: state["abbrueche"] >= 1)
    await asyncio.sleep(1.3)
    vorher = json.loads(await ctx.redis.get(proc_key(GRUPPE)))["ts"]
    await ctx.redis.rpush(control_key(GRUPPE), json.dumps({"cmd": "restart", "agent": "ueb-vollstaendigkeit"}))
    await wait_for(lambda: sup.agents[("ueb-vollstaendigkeit", 0)].restarts == 1, max_s=3)
    assert json.loads(await ctx.redis.get(proc_key(GRUPPE)))["ts"] > vorher


@befund("B09-11", "eine aufgegebene Task wird nicht gestoppt und läuft als zweiter Agent desselben Namens weiter")
async def test_aufgegebene_task_endet_sobald_ihr_schritt_fertig_ist(schlucker, ctx):
    """Neu mit ca7f141: `_cancel` gibt die Task nach 1 s auf, ruft aber nicht `agent.stop()`. Ein Agent,
    der den Abbruch geschluckt hat und später weiterläuft, bleibt in seiner Hauptschleife: zwei
    Instanzen mit demselben Consumer-Namen lesen denselben Stream und schreiben dasselbe Lebenszeichen
    (`hb:<agent>:0`), die alte mit altem Neustart-Zähler. Der Supervisor kennt die alte nicht mehr
    (kein `agent_status`, kein kill/restart möglich)."""
    sup, state = schlucker
    alt = sup.agents[(OPFER, 0)]
    await sup.restart(OPFER, reason="B09")
    neu = sup.agents[(OPFER, 0)]
    assert neu is not alt and len(sup.abandoned) == 1
    zombie = sup.abandoned[0]
    state["frei"].set()  # der Hänger löst sich
    await wait_for(lambda: ctx.store.get_step("c1", "2:ueb-parser") is not None)
    await asyncio.sleep(0.5)
    assert zombie.done()  # tatsächlich: läuft weiter
    assert alt.status == "gestoppt"
