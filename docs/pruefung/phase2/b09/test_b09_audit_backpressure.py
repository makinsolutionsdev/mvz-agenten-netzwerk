"""B09 / Prüfauftrag 6 und 7 sowie Lead-Behebungen `Bus.backlog` und `Context.new_case`.

Audit-Logger: lückenlos, keine Dubletten, Kürzen von `stream:events`, `EVENTS_MAXLEN`, Datenminimierung.
Backpressure: `ops:backpressure` gegen `ctx.overloaded()` gegen die tatsächliche Zahl offener Aufträge.
"""

from __future__ import annotations

import asyncio
import json
import random

import pytest

import src.core.bus as bus_mod
from src.agents.betrieb.audit_logger import GROUP, AuditLogger
from src.agents.betrieb.watchdog import OPS_BACKPRESSURE, Watchdog
from src.agents.stub import StubAgent
from src.core import messages as m
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.engine import GROUP as ENGINE_GROUP
from src.core.engine import Engine
from src.core.messages import Event, Task
from src.core.playbook import load_playbooks
from tests.conftest import make_ctx

from .hilfen import befund

MARKE = "GEHEIMER-FALLINHALT-4711"


def _logger(ctx, replica: int = 0) -> AuditLogger:
    return AuditLogger(ctx, ctx.registry.get("audit-logger"), replica)


def _audit(ctx) -> list[dict]:
    return ctx.store.query("SELECT * FROM audit ORDER BY id")


async def _publish(ctx, n: int, start: int = 0, **fields) -> list[str]:
    values = {"type": m.STEP_COMPLETED, "agent": "ueb-parser", "outcome": "ok", **fields}
    return [
        await ctx.bus.publish(
            Event(case_id=f"c{i % 7}", trace_id="t", playbook="pb", step=f"{i}:x", ts_sim=float(i), **values)
        )
        for i in range(start, start + n)
    ]


async def _ids(ctx) -> list[str]:
    return [sid for sid, _f in await ctx.redis.xrange(EVENTS)]


# ================================ lückenlos, keine Dubletten ========================================
async def test_zwei_instanzen_mit_abstuerzen_jedes_ereignis_genau_einmal(ctx):
    """Zwei Replikate lesen gleichzeitig, jedes stürzt zufällig zwischen Schreiben und Bestätigen oder
    zwischen Lesen und Schreiben ab und wird neu gestartet. Am Ende: je Ereignis genau ein Eintrag."""
    rng = random.Random(26)
    ctx.settings = type(ctx.settings)(**{**ctx.settings.__dict__, "claim_idle_ms": 1})
    ctx.extras.update(audit_keep_newest=50, audit_trim_interval_s=0.0)
    alle: list[str] = []
    original_ack = ctx.bus.ack
    original_audit = ctx.store.audit

    async def ack(stream, group, msg_id, delete=False):
        if stream == EVENTS and group == GROUP and rng.random() < 0.03:
            raise ConnectionError("Absturz vor dem Bestätigen")
        return await original_ack(stream, group, msg_id, delete=delete)

    def audit(*a, **k):
        if rng.random() < 0.03:
            raise RuntimeError("Absturz vor dem Schreiben")
        return original_audit(*a, **k)

    ctx.bus.ack = ack
    ctx.store.audit = audit
    logger = [_logger(ctx, 0), _logger(ctx, 1)]
    abstuerze = 0
    for runde in range(40):
        alle += await _publish(ctx, rng.randint(0, 60), start=len(alle))
        for i in (0, 1):
            try:
                await logger[i].tick()
            except (ConnectionError, RuntimeError):
                abstuerze += 1
                logger[i] = _logger(ctx, i)  # Neustart
        if runde % 5 == 0:
            await asyncio.sleep(0.002)
    ctx.bus.ack, ctx.store.audit = original_ack, original_audit
    for _ in range(3):
        await asyncio.sleep(0.005)
        for one in logger:
            one._last_foreign = float("-inf")
            await one.tick()
    assert abstuerze > 5
    keys = [r["dedup_key"] for r in _audit(ctx)]
    assert len(keys) == len(set(keys)) == len(alle)
    assert sorted(keys) == sorted(alle)
    pending = await ctx.redis.xpending(EVENTS, GROUP)
    assert pending["pending"] == 0
    assert len(await _ids(ctx)) == 50  # und gekürzt wurde trotzdem


async def test_reihenfolge_je_fall_bleibt_im_normalbetrieb_stream_reihenfolge(ctx):
    ids = await _publish(ctx, 250)
    await _logger(ctx).tick()
    assert [r["dedup_key"] for r in _audit(ctx)] == ids


# ================================ Kürzen ============================================================
async def test_kuerzen_zufallsfolge_keine_gruppe_verliert_ein_ereignis(ctx):
    """Engine-Gruppe und eine weitere Gruppe lesen und bestätigen in zufälligem Tempo, auch in anderer
    Reihenfolge; der Audit-Logger kürzt in jedem Takt bis auf die neuesten 3. Jede Gruppe bekommt
    trotzdem jede ID genau einmal zugestellt, und Unbestätigtes steht noch im Stream."""
    rng = random.Random(7)
    ctx.extras.update(audit_keep_newest=3, audit_trim_interval_s=0.0)
    gruppen = [ENGINE_GROUP, "g:spaeter-leser"]
    for g in gruppen:
        await ctx.bus.ensure_group(EVENTS, g)
    logger = _logger(ctx)
    alle: list[str] = []
    gelesen = {g: [] for g in gruppen}
    offen = {g: [] for g in gruppen}
    for _ in range(300):
        op = rng.choice(["pub", "read", "read", "ack", "ack", "tick"])
        g = rng.choice(gruppen)
        if op == "pub":
            alle += await _publish(ctx, rng.randint(1, 8), start=len(alle))
        elif op == "read":
            rows = await ctx.bus.read_new(EVENTS, g, "c", count=rng.randint(1, 10), block_ms=1)
            assert all(fields for _sid, fields in rows)  # nie ein gelöschter Eintrag
            gelesen[g] += [sid for sid, _f in rows]
            offen[g] += [sid for sid, _f in rows]
        elif op == "ack" and offen[g]:
            sid = offen[g].pop(rng.randrange(len(offen[g])))  # auch außer der Reihe
            await ctx.bus.ack(EVENTS, g, sid)
        else:
            await logger.tick()
            im_stream = set(await _ids(ctx))
            for gg in gruppen:
                assert set(offen[gg]) <= im_stream  # Unbestätigtes wurde nicht gelöscht
                assert set(alle) - set(gelesen[gg]) <= im_stream  # Ungelesenes wurde nicht gelöscht
    for g in gruppen:
        while rows := await ctx.bus.read_new(EVENTS, g, "c", count=100, block_ms=1):
            gelesen[g] += [sid for sid, _f in rows]
        assert gelesen[g] == alle
    await logger.tick()
    assert [r["dedup_key"] for r in _audit(ctx)] == alle


async def test_kuerzen_wettlauf_gruppe_liest_zwischen_xinfo_und_xpending(ctx):
    """Die Gruppe liest und bestätigt genau zwischen den beiden Abfragen des Kürzens: Die Grenze fällt
    dann zu vorsichtig aus, nie zu weit."""
    ctx.extras.update(audit_keep_newest=0, audit_trim_interval_s=0.0)
    ids = await _publish(ctx, 30)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    logger = _logger(ctx)
    await logger.tick()  # Audit hat alles; die Engine-Gruppe hat nichts gelesen
    assert await _ids(ctx) == ids
    rows = await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "e", count=10, block_ms=1)
    original = ctx.redis.xpending
    einmal = {"an": True}

    async def xpending(stream, group, *a, **k):
        if einmal["an"] and group == ENGINE_GROUP:
            einmal["an"] = False
            for sid, _f in rows[:5]:
                await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
            await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "e", count=10, block_ms=1)  # liest weiter
        return await original(stream, group, *a, **k)

    ctx.redis.xpending = xpending
    await logger.trim()
    ctx.redis.xpending = original
    assert await _ids(ctx) == ids[5:]  # 5 bestätigte weg, 15 unbestätigte und 10 ungelesene stehen


@befund(
    "B09-14",
    "eine später angelegte Gruppe (auch g:engine nach Redis-Verlust der Gruppe) sieht Gekürztes nicht mehr",
)
async def test_spaeter_angelegte_engine_gruppe_bekommt_alle_ereignisse(ctx):
    """Der Vertrag sagt „alle vorhandenen Consumer Groups“. Läuft der Audit-Logger vor dem ersten Start
    der Engine (Reihenfolge der Container ist nicht festgelegt) oder legt später jemand eine Gruppe an,
    sind alle Einträge jenseits der neuesten 2000 für sie weg. Für `case.created` holt die Engine
    verwaiste Fälle nach; für andere Leser (Orchestrator, Eval) gibt es keinen solchen Weg."""
    ctx.extras.update(audit_keep_newest=5, audit_trim_interval_s=0.0)
    ids = await _publish(ctx, 20)
    await _logger(ctx).tick()
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    rows = await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1)
    assert [sid for sid, _f in rows] == ids  # tatsächlich nur die neuesten 5


async def test_b09_14_einordnung_case_created_wird_von_der_engine_nachgeholt(ctx):
    """Für die Engine selbst ist B09-14 abgefedert: Fälle ohne Zustand werden nachgeholt."""
    ctx.extras.update(audit_keep_newest=1, audit_trim_interval_s=0.0, orphan_grace_s=0.0)
    case_id = await ctx.new_case("ueberweisung", {"synthetisch": True}, "test")
    await _publish(ctx, 5)
    await _logger(ctx).tick()
    assert m.CASE_CREATED not in [
        Event.model_validate_json(f["data"]).type for _i, f in await ctx.redis.xrange(EVENTS)
    ]
    engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await asyncio.sleep(0.01)
    await engine.tick()
    for msg_id, fields in await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1):
        await engine._consume(msg_id, fields)
    assert ctx.store.get_case_state(case_id)["status"] == "laeuft"


# ================================ EVENTS_MAXLEN =====================================================
@befund("B09-15", "EVENTS_MAXLEN kürzt ohne Rücksicht auf Gruppen: Lücke im Audit-Trail, ohne jede Spur")
async def test_maxlen_luecke_im_audit_trail_wird_wenigstens_sichtbar(ctx, monkeypatch):
    """Belegt die Annahme von B08 (dort nur aus dem Code gelesen). Der Audit-Logger steht, es kommen mehr
    Ereignisse als `EVENTS_MAXLEN`. Danach fehlen Einträge im Audit-Trail; weder ein Audit-Eintrag noch
    eine Meldung zeigt, dass etwas fehlt (die Meldung „events-stau“ kommt nur vom laufenden Logger)."""
    monkeypatch.setattr(bus_mod, "EVENTS_MAXLEN", 100)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    ids = await _publish(ctx, 1500)
    laenge = await ctx.redis.xlen(EVENTS)
    assert laenge < 1500  # MAXLEN hat gekürzt, obwohl g:audit-logger nichts gelesen hat
    logger = _logger(ctx)
    await logger.tick()
    rows = _audit(ctx)
    luecke_sichtbar = any("verloren" in r["action"] or "luecke" in r["action"] for r in rows) or any(
        Event.model_validate_json(f["data"]).data.get("art") in ("audit-luecke", "events-verloren")
        for _i, f in await ctx.redis.xrange(EVENTS)
    )
    assert len(rows) == len(ids) or luecke_sichtbar  # tatsächlich: Einträge fehlen, nichts zeigt es


@befund("B09-15", "zugestellte, aber von MAXLEN gelöschte Ereignisse werden still bestätigt")
async def test_geloeschtes_unbestaetigtes_ereignis_hinterlaesst_einen_audit_eintrag(ctx):
    """Der Logger hat ein Ereignis gelesen und stürzt vor dem Schreiben ab; bis zum Neustart löscht
    MAXLEN den Eintrag. `_record` bestätigt ihn dann ohne Eintrag (`if fields:`)."""
    ids = await _publish(ctx, 3)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-0", count=3, block_ms=1)  # Absturz danach
    await ctx.redis.xdel(EVENTS, ids[1])  # wie durch MAXLEN gekürzt
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert {r["dedup_key"] for r in rows} == set(ids)  # tatsächlich fehlt ids[1] ohne Spur


# ================================ Datenminimierung ==================================================
async def test_detail_enthaelt_keinen_fallinhalt_aus_event_data(ctx):
    inhalt = {
        "note": MARKE, "reason": MARKE, "grund": MARKE, "hinweis": MARKE, "to": MARKE, "freitext": MARKE,
        "treffer": [MARKE], "verschachtelt": {"x": MARKE}, "anlass": MARKE, "type": MARKE,
    }  # fmt: skip
    typen = [
        m.CASE_CREATED, m.CASE_COMPLETED, m.CASE_ESCALATED, m.CASE_RUECKFRAGE, m.CASE_ABORTED, m.STEP_DISPATCHED,
        m.STEP_COMPLETED, m.STEP_DEAD_LETTER, m.STEP_TIMEOUT, m.REVIEW_DECIDED, m.ORCHESTRATOR_COMMAND,
        m.OPS_ALERT, m.AGENT_STALE, m.AGENT_RESTARTED, "unbekannter.typ",
    ]  # fmt: skip
    for typ in typen:
        await ctx.bus.publish(
            Event(case_id="c1", trace_id="t1", playbook="pb", step="0:x", type=typ, agent="a", data=inhalt)
        )
    await ctx.redis.xadd(EVENTS, {"data": json.dumps({"kaputt": MARKE})})  # ungültiges Ereignis
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert len(rows) == len(typen) + 1
    assert MARKE not in json.dumps(rows, ensure_ascii=False)


@befund(
    "B09-16",
    "kurzer Freitext in data.art/agent/gruppe und beliebig langer in agent/step/playbook/type landet im Audit",
)
@pytest.mark.parametrize(
    "felder",
    [
        {"type": m.OPS_ALERT, "data": {"art": MARKE}},
        {"type": m.AGENT_STALE, "data": {"agent": MARKE}},
        {"type": m.STEP_COMPLETED, "agent": MARKE * 50},
        {"type": m.STEP_COMPLETED, "step": MARKE * 50},
        {"type": MARKE * 50},
    ],
)
async def test_detail_uebernimmt_keine_freien_zeichenketten(ctx, felder):
    """Datenminimierung hängt daran, dass kein Absender Inhalt in diese Felder schreibt. Geprüft wird
    das nirgends: keine Liste erlaubter Werte, bei `agent`, `step`, `playbook`, `type` auch keine
    Längengrenze. Heute schreibt kein Agent dort Fallinhalt hinein (aus dem Code gelesen)."""
    werte = {"case_id": "c1", "trace_id": "t1", "playbook": "pb", "step": "0:x", "agent": "a", **felder}
    await ctx.bus.publish(Event(**werte))
    await _logger(ctx).tick()
    assert MARKE not in json.dumps(_audit(ctx), ensure_ascii=False)


# ================================ Backpressure ======================================================
@pytest.fixture
def eng(settings, redis):
    context = make_ctx(type(settings)(**{**settings.__dict__, "backpressure_max_len": 5}), redis)
    yield context
    context.store.close()


async def _send(ctx, agent: str, i: int) -> str:
    return await ctx.bus.send_task(
        Task(case_id=f"{agent}-{i}", trace_id="t", playbook="pb", step=f"0:{agent}", agent=agent)
    )


async def test_backlog_ist_immer_die_zahl_offener_auftraege_zufallsfolge(eng):
    """Zwei Consumer je Stream (wie Replikate), Bestätigen und Löschen außer der Reihe: `Bus.backlog`
    ist nach jedem Schritt genau die Zahl gesendeter, noch nicht erledigter Aufträge, und
    `ops:backpressure` stimmt mit `ctx.overloaded()` überein. Beide Zweige (lag bekannt / unbekannt)
    kommen vor."""
    ctx = eng
    rng = random.Random(99)
    agenten = ["ueb-parser", "intake-klassifizierer"]
    offen = {a: [] for a in agenten}  # gesendet, nicht erledigt
    zugestellt = {a: [] for a in agenten}
    for a in agenten:
        await ctx.bus.ensure_group(agent_stream(a), group_name(a))
    wd = Watchdog(ctx, ctx.registry.get("watchdog"))
    zweige = set()
    n = 0
    for _ in range(500):
        a = rng.choice(agenten)
        stream, group = agent_stream(a), group_name(a)
        op = rng.choice(["send", "send", "read", "read", "done", "done"])
        if op == "send":
            n += 1
            offen[a].append(await _send(ctx, a, n))
        elif op == "read":
            rows = await ctx.bus.read_new(stream, group, f"{a}-{rng.randint(0, 1)}", block_ms=1)
            zugestellt[a] += [sid for sid, _f in rows]
        elif zugestellt[a]:
            sid = zugestellt[a].pop(rng.randrange(len(zugestellt[a])))
            await ctx.bus.ack(stream, group, sid, delete=True)
            offen[a].remove(sid)
        for b in agenten:
            info = [g for g in await ctx.redis.xinfo_groups(agent_stream(b)) if g["name"] == group_name(b)][0]
            zweige.add(info.get("lag") is None)
            assert await ctx.bus.backlog(agent_stream(b), group_name(b)) == len(offen[b])
        await wd._backpressure(1.0)
        stand = json.loads(await ctx.redis.get(OPS_BACKPRESSURE))
        assert stand["max_backlog"] == max(len(v) for v in offen.values()) == await ctx.max_backlog()
        assert stand["aktiv"] is await ctx.overloaded()
    assert zweige == {True, False}, zweige


async def test_stream_ohne_gruppe_und_fehlender_stream(eng):
    ctx = eng
    assert await ctx.bus.backlog(agent_stream("gibt-es-nicht"), "g:x") == 0
    assert (
        await ctx.max_backlog() == 0 and await ctx.overloaded() is False
    )  # 40 Streams fehlen: kein Rückstau
    for i in range(5):
        await _send(ctx, "ueb-parser", i)  # Agent lief noch nie: Stream ohne Gruppe
    assert await ctx.bus.backlog(agent_stream("ueb-parser"), group_name("ueb-parser")) == 5
    assert await ctx.overloaded() is True  # berechtigt: fünf Aufträge warten


async def test_dead_letter_beendeter_fall_und_dublette_hinterlassen_nichts_im_stream(eng):
    """Alle Wege, auf denen ein Agent eine Nachricht ohne Ergebnis abschließt, löschen sie auch."""
    ctx = eng
    agent = StubAgent(ctx, ctx.registry.get("ds-pii-scanner"))
    stream, group = agent.stream, agent.group
    await ctx.bus.ensure_group(stream, group)
    ctx.store.create_case("fertig", "ueberweisung", "t", {"synthetisch": True}, 0.0, "test")
    ctx.store.set_case_state("fertig", now_sim=0.0, playbook="pb", status="abgeschlossen")
    ctx.store.create_case("doppelt", "ueberweisung", "t", {"synthetisch": True}, 0.0, "test")
    ctx.store.save_step("doppelt", "1:ds-pii-scanner", agent.name, "ok", {}, finished_sim=0.0)
    await ctx.redis.xadd(stream, {"data": "kein json"})  # ungültig -> Dead Letter
    await ctx.redis.xadd(stream, {"falsch": "x"})  # ohne data -> Dead Letter
    for case in ("fertig", "doppelt", "unbekannter-fall"):
        await ctx.bus.send_task(
            Task(case_id=case, trace_id="t", playbook="pb", step="1:ds-pii-scanner", agent=agent.name)
        )
    assert await ctx.bus.backlog(stream, group) == 5
    while rows := await ctx.bus.read_new(stream, group, agent.consumer, block_ms=1):
        await agent._process(*rows[0])
    assert await ctx.redis.xlen(stream) == 0 and await ctx.bus.backlog(stream, group) == 0
    assert await ctx.redis.hlen(f"deliveries:{stream}") == 0


@befund(
    "B09-17",
    "bestätigt, aber nicht gelöscht (Abbruch zwischen XACK und XDEL): zählt bei unbekanntem lag dauerhaft mit",
)
async def test_abbruch_zwischen_ack_und_loeschen_drosselt_nicht_dauerhaft(eng):
    """`Bus.ack(delete=True)` sind zwei Befehle. Wird der Agent dazwischen abgebrochen (Neustart durch
    den Watchdog, Prozessende), bleibt der Eintrag für immer im Stream: bestätigt, also nie wieder
    zugestellt, und niemand löscht ihn. Solange Redis den Abstand kennt, zählt er nicht. Unbekannt wird
    `lag` (Probe gegen fakeredis und Redis 7, beide gleich), wenn die Gruppe erst angelegt wurde, als
    schon Aufträge im Stream lagen (Engine verteilt, bevor der Agentenprozess läuft), und dann ein
    Eintrag gelöscht wird. Ab da zählt `Bus.backlog` die Stream-Länge und damit die Reste: fünf Reste
    bei Schwelle fünf drosseln den Fallstrom, obwohl nur ein Auftrag wartet."""
    ctx = eng
    a = "ueb-parser"
    stream, group = agent_stream(a), group_name(a)
    ids = [await _send(ctx, a, i) for i in range(8)]  # Aufträge liegen schon da
    await ctx.bus.ensure_group(stream, group)  # der Agent startet später
    await ctx.bus.read_new(stream, group, f"{a}-0", count=8, block_ms=1)
    for sid in ids[:5]:
        await ctx.redis.xack(stream, group, sid)  # Abbruch vor XDEL
    for sid in ids[5:]:
        await ctx.bus.ack(stream, group, sid, delete=True)
    await _send(ctx, a, 99)  # ein Auftrag wartet
    info = (await ctx.redis.xinfo_groups(stream))[0]
    assert info["lag"] is None and info["pending"] == 0  # Voraussetzung des Befunds
    assert await ctx.bus.backlog(stream, group) == 1  # tatsächlich 6
    assert await ctx.overloaded() is False


async def test_lag_bleibt_bekannt_wenn_die_gruppe_vor_den_auftraegen_angelegt_wurde(eng):
    """Einordnung: Im üblichen Fall (Agent legt die Gruppe an, bevor Aufträge kommen) bleibt `lag` auch
    beim Löschen außer der Reihe bekannt; der neue Zweig von `Bus.backlog` greift dann nicht."""
    ctx = eng
    a = "ueb-parser"
    stream, group = agent_stream(a), group_name(a)
    await ctx.bus.ensure_group(stream, group)
    ids = [await _send(ctx, a, i) for i in range(8)]
    await ctx.bus.read_new(stream, group, f"{a}-0", count=6, block_ms=1)
    for sid in (ids[3], ids[1], ids[4]):
        await ctx.bus.ack(stream, group, sid, delete=True)
        assert (await ctx.redis.xinfo_groups(stream))[0]["lag"] == 2
    assert await ctx.bus.backlog(stream, group) == 5


# ================================ Context.new_case (Lead-Behebung) ==================================
async def test_new_case_meldet_nur_beim_ersten_anlegen_auch_gleichzeitig(ctx):
    ids = await asyncio.gather(
        *(ctx.new_case("ueberweisung", {"n": i}, "test", case_id="fall-1") for i in range(25))
    )
    assert set(ids) == {"fall-1"}
    await ctx.new_case("ueberweisung", {"n": 99}, "test", case_id="fall-1")
    events = [Event.model_validate_json(f["data"]) for _i, f in await ctx.redis.xrange(EVENTS)]
    assert [e.type for e in events] == [m.CASE_CREATED]
    case = ctx.store.get_case("fall-1")
    assert events[0].trace_id == case["trace_id"]  # das Ereignis gehört zum gespeicherten Fall
    assert case["payload"] in ({"n": 0}, json.dumps({"n": 0}))  # der erste gewinnt, spätere Inhalte verfallen


async def test_new_case_absturz_zwischen_speichern_und_melden_wird_von_der_engine_nachgeholt(ctx):
    """Kehrseite der Behebung: Ein erneuter Aufruf mit derselben Kennung meldet nicht mehr. Der Fall
    kommt nur noch über das Nachholen der Engine in Gang (nach `ORPHAN_GRACE_S`), genau einmal."""
    ctx.extras["orphan_grace_s"] = 0.0
    original = ctx.bus.publish

    async def weg(event):
        raise ConnectionError("Absturz vor dem Melden")

    ctx.bus.publish = weg
    with pytest.raises(ConnectionError):
        await ctx.new_case("ueberweisung", {"synthetisch": True}, "test", case_id="fall-2")
    ctx.bus.publish = original
    assert await ctx.new_case("ueberweisung", {"synthetisch": True}, "test", case_id="fall-2") == "fall-2"
    assert await ctx.redis.xlen(EVENTS) == 0  # der Wiederholungsaufruf meldet nichts
    engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await asyncio.sleep(0.01)
    for _ in range(3):
        await engine.tick()
        for msg_id, fields in await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=50, block_ms=1):
            await engine._consume(msg_id, fields)
    events = [Event.model_validate_json(f["data"]) for _i, f in await ctx.redis.xrange(EVENTS)]
    assert [e.type for e in events].count(m.CASE_CREATED) == 1
    assert [e.type for e in events].count(m.STEP_DISPATCHED) == 1
    assert ctx.store.get_case_state("fall-2")["status"] == "laeuft"
