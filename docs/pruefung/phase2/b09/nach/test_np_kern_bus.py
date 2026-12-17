"""NP-Betrieb / Kern `bus.py` und `agent.py`: B09-17 (`ack(delete=True)` als Transaktion, `backlog`
bei unbekanntem `lag`) und die Frage, ob `max_backlog` die Generatoren dauerhaft anhalten kann.

Läuft gegen fakeredis und gegen echtes Redis (`lauf.sh real`).
"""

from __future__ import annotations

import asyncio
import os
import random

import pytest

import src.core.bus as bus_mod
from src.agents.betrieb.audit_logger import AuditLogger
from src.core import messages as m
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.engine import GROUP as ENGINE_GROUP
from src.core.engine import Engine
from src.core.messages import Event, Task
from src.core.playbook import load_playbooks
from tests.conftest import make_ctx

from .hilfen_np import np_befund

A = "ueb-parser"
STREAM, GROUP = agent_stream(A), group_name(A)


@pytest.fixture
def eng(settings, redis):
    context = make_ctx(type(settings)(**{**settings.__dict__, "backpressure_max_len": 5}), redis)
    yield context
    context.store.close()


async def _send(ctx, i: int, agent: str = A) -> str:
    return await ctx.bus.send_task(
        Task(case_id=f"{agent}-{i}", trace_id="t", playbook="pb", step=f"0:{agent}", agent=agent)
    )


async def _publish(ctx, n: int, start: int = 0) -> list[str]:
    return [
        await ctx.bus.publish(
            Event(
                case_id=f"c{i}",
                trace_id="t",
                playbook="pb",
                step=f"{i}:x",
                ts_sim=float(i),
                type=m.STEP_COMPLETED,
                agent=A,
                outcome="ok",
            )
        )
        for i in range(start, start + n)
    ]


async def _lag(ctx, stream: str, group: str):
    return next(g for g in await ctx.redis.xinfo_groups(stream) if g["name"] == group).get("lag")


# ================================ ack(delete=True) ==================================================
async def test_b09_17_ack_und_loeschen_sind_ein_schritt(eng):
    """Würden XACK und XDEL einzeln über den Client laufen, bräche dieser Test zwischen beiden ab und
    der Eintrag bliebe im Stream. In einer Transaktion gibt es dieses Dazwischen nicht."""
    ctx = eng
    sid = await _send(ctx, 1)
    await ctx.bus.ensure_group(STREAM, GROUP)
    await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", block_ms=1)
    original = ctx.redis.xdel

    async def xdel(*a, **k):
        raise asyncio.CancelledError  # Abbruch genau zwischen Bestätigen und Löschen

    ctx.redis.xdel = xdel
    try:
        await ctx.bus.ack(STREAM, GROUP, sid, delete=True)
    finally:
        ctx.redis.xdel = original
    assert await ctx.redis.xlen(STREAM) == 0
    assert (await ctx.redis.xpending(STREAM, GROUP))["pending"] == 0


async def test_b09_17_abbruch_vor_der_transaktion_laesst_die_nachricht_unbestaetigt(eng):
    """Die andere Seite: Wird vor dem Ausführen abgebrochen, ist nichts geschehen (pending bleibt)."""
    ctx = eng
    sid = await _send(ctx, 1)
    await ctx.bus.ensure_group(STREAM, GROUP)
    await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", block_ms=1)
    task = asyncio.ensure_future(ctx.bus.ack(STREAM, GROUP, sid, delete=True))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await ctx.redis.xlen(STREAM) == 1
    assert (await ctx.redis.xpending(STREAM, GROUP))["pending"] == 1
    assert await ctx.bus.backlog(STREAM, GROUP) == 1


async def test_ack_ohne_delete_laesst_den_eintrag_stehen(eng):
    ctx = eng
    ids = await _publish(ctx, 3)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=3, block_ms=1)
    await ctx.bus.ack(EVENTS, ENGINE_GROUP, ids[0])
    assert await ctx.redis.xlen(EVENTS) == 3
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 2


# ================================ backlog: Zählung ==================================================
@pytest.mark.parametrize("seed", [1, 2, 3, 4])
@pytest.mark.parametrize("gruppe_spaet", [False, True])
async def test_b09_17_backlog_gegen_wahrheit_zufallsfolge(eng, seed, gruppe_spaet):
    """Zufallsfolge aus Senden, Lesen (zwei Consumer), Bestätigen mit Löschen, Bestätigen OHNE Löschen
    (bestätigter Rest, wie nach einem Abbruch vor der Behebung), Löschen noch nicht zugestellter
    Einträge. Wahrheit: gesendet, noch vorhanden oder zugestellt, und nicht bestätigt."""
    ctx = eng
    rng = random.Random(seed)
    offen: list[str] = []  # gesendet, nicht bestätigt, nicht vor der Zustellung gelöscht
    wartend: list[str] = []  # noch nicht zugestellt
    zugestellt: list[str] = []
    n = 0
    if gruppe_spaet:
        for _ in range(4):
            n += 1
            sid = await _send(ctx, n)
            offen.append(sid)
            wartend.append(sid)
    await ctx.bus.ensure_group(STREAM, GROUP)
    zweige = set()
    for schritt in range(400):
        op = rng.choice(["send", "send", "read", "read", "done", "done", "rest", "xdel"])
        if op == "send":
            n += 1
            sid = await _send(ctx, n)
            offen.append(sid)
            wartend.append(sid)
        elif op == "read":
            rows = await ctx.bus.read_new(
                STREAM, GROUP, f"{A}-{rng.randint(0, 1)}", count=rng.randint(1, 3), block_ms=1
            )
            for sid, _f in rows:
                wartend.remove(sid)
                zugestellt.append(sid)
        elif op in ("done", "rest") and zugestellt:
            sid = zugestellt.pop(rng.randrange(len(zugestellt)))
            if op == "done":
                await ctx.bus.ack(STREAM, GROUP, sid, delete=True)
            else:
                await ctx.redis.xack(STREAM, GROUP, sid)  # bestätigter Rest bleibt im Stream
            offen.remove(sid)
        elif op == "xdel" and wartend and rng.random() < 0.3:
            sid = wartend.pop(rng.randrange(len(wartend)))
            await ctx.redis.xdel(STREAM, sid)  # nie zugestellt, gelöscht
            offen.remove(sid)
        zweige.add(await _lag(ctx, STREAM, GROUP) is None)
        assert await ctx.bus.backlog(STREAM, GROUP) == len(offen), (schritt, op)
    assert True in zweige, "der Zweig lag=None kam nicht vor"


async def test_backlog_leerer_stream_fehlender_stream_fehlende_gruppe(eng):
    ctx = eng
    assert await ctx.bus.backlog("stream:agent:gibt-es-nicht", "g:x") == 0
    await ctx.bus.ensure_group(STREAM, GROUP)  # leerer Stream mit Gruppe
    assert await ctx.bus.backlog(STREAM, GROUP) == 0
    assert await ctx.bus.backlog(STREAM, "g:andere") == 0  # leerer Stream, Gruppe fehlt
    sid = await _send(ctx, 1)
    assert await ctx.bus.backlog(STREAM, "g:andere") == 1  # Gruppe fehlt: alles wartet
    await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", block_ms=1)
    await ctx.bus.ack(STREAM, GROUP, sid, delete=True)
    assert await ctx.bus.backlog(STREAM, GROUP) == 0
    await ctx.redis.delete(STREAM)
    assert await ctx.bus.backlog(STREAM, GROUP) == 0


async def test_backlog_mehrere_gruppen_auf_stream_events_mit_kuerzen(eng):
    """`stream:events` hat mehrere Gruppen, und der Audit-Logger kürzt vorn. Der Rückstau der Engine
    ist danach weiter genau: ungelesen plus unbestätigt."""
    ctx = eng
    ctx.extras.update(audit_keep_newest=2, audit_trim_interval_s=0.0)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    logger = AuditLogger(ctx, ctx.registry.get("audit-logger"))
    await _publish(ctx, 30)
    await logger.tick()  # liest alles; kürzt nichts, die Engine hat nichts gelesen
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 30
    rows = await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=20, block_ms=1)
    for sid, _f in rows[:12]:
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 18  # 10 ungelesen + 8 unbestätigt
    removed = await logger.trim()
    assert removed == 12
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 18
    assert await ctx.bus.backlog(EVENTS, group_name("audit-logger")) == 0
    await _publish(ctx, 5, start=30)
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 23
    assert await ctx.bus.backlog(EVENTS, group_name("audit-logger")) == 5


async def test_backlog_nach_maxlen_kuerzung_ueber_die_leseposition(eng):
    """MAXLEN kürzt Ungelesenes der Engine weg: Der Rückstau ist dann, was noch im Stream steht.
    fakeredis rechnet `lag` nach einem XTRIM nicht neu und meldet deshalb mehr (10 statt 7): zu hoch,
    nie zu niedrig. Genau geprüft wird nur gegen echtes Redis."""
    ctx = eng
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await _publish(ctx, 10)
    await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=3, block_ms=1)
    await ctx.redis.xtrim(EVENTS, maxlen=4, approximate=False)
    wert = await ctx.bus.backlog(EVENTS, ENGINE_GROUP)
    if os.environ.get("TEST_REDIS_URL"):
        assert wert == 4 + 3  # 4 ungelesen im Stream, 3 unbestätigt
    else:
        assert wert >= 4 + 3


# ================================ backlog: Kappung ==================================================
async def test_kappung_kann_die_bremse_nicht_aushebeln(eng, monkeypatch):
    """Ist das Nachzählen gekappt, gilt die Stream-Länge. Sie ist nie kleiner als der wahre Rückstau."""
    ctx = eng
    monkeypatch.setattr(bus_mod, "_COUNT_CAP", 6)
    ids = [await _send(ctx, i) for i in range(4)]
    await ctx.bus.ensure_group(STREAM, GROUP)
    await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", count=2, block_ms=1)
    await ctx.redis.xdel(STREAM, ids[3])  # Lücke hinter der Leseposition: lag wird unbekannt
    assert await _lag(ctx, STREAM, GROUP) is None
    assert await ctx.bus.backlog(STREAM, GROUP) == 3  # 2 unbestätigt, 1 wartet
    for i in range(10, 22):
        await _send(ctx, i)
        wahr = 3 + (i - 9)
        assert await ctx.bus.backlog(STREAM, GROUP) >= wahr
    assert await ctx.overloaded() is True


async def test_kappung_haelt_die_bremse_nicht_dauerhaft(eng, monkeypatch):
    """Nach dem Abarbeiten fällt der Wert wieder auf den wahren Rückstau, auch wenn bestätigte Reste
    im Stream liegen und die Kappung vorher gegriffen hat."""
    ctx = eng
    monkeypatch.setattr(bus_mod, "_COUNT_CAP", 6)
    ids = [await _send(ctx, i) for i in range(12)]
    await ctx.bus.ensure_group(STREAM, GROUP)
    await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", count=1, block_ms=1)
    await ctx.redis.xdel(STREAM, ids[5])
    assert await _lag(ctx, STREAM, GROUP) is None
    assert await ctx.bus.backlog(STREAM, GROUP) == 11  # gekappt: Stream-Länge (hier gleich der Wahrheit)
    rows = await ctx.bus.read_new(STREAM, GROUP, f"{A}-0", count=20, block_ms=1)
    assert len(rows) == 10
    for sid in [ids[0]] + [sid for sid, _f in rows]:
        await ctx.redis.xack(STREAM, GROUP, sid)  # bestätigt, nicht gelöscht: elf Reste
    assert await ctx.redis.xlen(STREAM) == 11
    assert await ctx.bus.backlog(STREAM, GROUP) == 0
    assert await ctx.overloaded() is False


# ================================ max_backlog und die Engine ========================================
async def test_fehlende_engine_gruppe_haelt_an_und_gibt_nach_engine_start_wieder_frei(eng):
    """Ohne `g:engine` zählt die ganze Länge von `stream:events` (und der Audit-Logger kürzt dann
    nicht, B09-14). Das hält die Generatoren an, solange die Engine fehlt, und nur so lange."""
    ctx = eng
    ctx.extras.update(audit_keep_newest=0, audit_trim_interval_s=0.0)
    logger = AuditLogger(ctx, ctx.registry.get("audit-logger"))
    await _publish(ctx, 5)
    await logger.tick()
    assert await ctx.overloaded() is True  # 5 Ereignisse, die die Engine noch lesen muss
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    rows = await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=10, block_ms=1)
    assert len(rows) == 5
    for sid, _f in rows:
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
    assert await ctx.max_backlog() == 0 and await ctx.overloaded() is False


async def test_engine_holt_nach_neustart_ihre_unbestaetigten_ereignisse(eng):
    """Die Engine stirbt mit zugestellten, unbestätigten Ereignissen. Nach dem Neustart (gleicher
    Consumer-Name) arbeitet sie sie ab; der Rückstau fällt auf 0."""
    ctx = eng
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await ctx.emit(m.OPS_ALERT, "watchdog", {"art": "np09"})
    for _ in range(6):
        await ctx.emit(m.OPS_ALERT, "watchdog", {"art": "np09"})
    await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=7, block_ms=1)  # Engine stirbt
    assert await ctx.overloaded() is True
    engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    task = asyncio.create_task(engine.run())
    try:
        for _ in range(200):
            if await ctx.max_backlog() == 0:
                break
            await asyncio.sleep(0.02)
        assert await ctx.max_backlog() == 0
    finally:
        engine.stop()
        await asyncio.wait([task], timeout=3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@np_befund("NP09-9", "Unbestätigtes eines fremden Consumers in g:engine übernimmt niemand: Bremse bleibt an")
async def test_unbestaetigtes_eines_fremden_engine_consumers_haelt_nicht_dauerhaft_an(eng):
    """Die Engine liest nur ihre eigene Pending-Liste (`engine-0`) und übernimmt nichts von anderen
    Consumern ihrer Gruppe. Liegen dort Ereignisse eines Consumers, der nicht wiederkommt (zweite
    Engine-Instanz, anderer Consumer-Name), zählen sie für immer als Rückstau der Engine."""
    ctx = eng
    ctx.settings = type(ctx.settings)(**{**ctx.settings.__dict__, "claim_idle_ms": 1})
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    for _ in range(6):
        await ctx.emit(m.OPS_ALERT, "watchdog", {"art": "np09"})
    await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-1", count=6, block_ms=1)  # kommt nie wieder
    engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    task = asyncio.create_task(engine.run())
    try:
        await asyncio.sleep(1.0)
        assert await ctx.max_backlog() == 0  # tatsächlich 6: overloaded() bleibt wahr
    finally:
        engine.stop()
        await asyncio.wait([task], timeout=3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
