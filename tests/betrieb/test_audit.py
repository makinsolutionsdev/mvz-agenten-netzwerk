"""Audit-Logger (T25): lückenloser Audit-Trail je Fall, keine Dubletten, Nachholen nach Absturz,
Datenminimierung, Kürzen von `stream:events` (B01-11)."""

from __future__ import annotations

import json

import pytest

from src.agents.betrieb.audit_logger import GROUP, INVALID, AuditLogger
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from tests.conftest import wait_for
from tests.test_netzwerk import UEB, _events, _status

FREMD = "g:langsam"


def _logger(ctx) -> AuditLogger:
    return AuditLogger(ctx, ctx.registry.get("audit-logger"))


def _audit(ctx, case_id: str | None = None) -> list[dict]:
    if case_id is None:
        return ctx.store.query("SELECT * FROM audit ORDER BY id")
    return ctx.store.query("SELECT * FROM audit WHERE case_id=? ORDER BY id", (case_id,))


async def _publish(ctx, n: int, case_id: str = "c1", **fields) -> list[str]:
    values = {"type": m.STEP_COMPLETED, "agent": "ueb-parser", "outcome": "ok", **fields}
    return [
        await ctx.bus.publish(
            Event(
                case_id=case_id,
                trace_id="t1",
                playbook="pb",
                step=f"{i}:ueb-parser",
                ts_sim=float(i),
                **values,
            )
        )
        for i in range(n)
    ]


async def _ids(ctx) -> list[str]:
    return [stream_id for stream_id, _fields in await ctx.redis.xrange(EVENTS)]


async def _read(ctx, group: str, count: int) -> list[str]:
    return [
        stream_id for stream_id, _f in await ctx.bus.read_new(EVENTS, group, "leser", count=count, block_ms=1)
    ]


# ================================ Audit-Trail =================================================
async def test_audit_trail_ist_lueckenlos_je_fall(net, ctx):
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")

    async def im_stream() -> dict[str, Event]:
        rows = await ctx.redis.xrange(EVENTS)
        events = {stream_id: Event.model_validate_json(fields["data"]) for stream_id, fields in rows}
        return {stream_id: e for stream_id, e in events.items() if e.case_id == case_id}

    async def vollstaendig():
        return len(_audit(ctx, case_id)) == len(await im_stream())

    await wait_for(vollstaendig)
    events = await im_stream()
    rows = _audit(ctx, case_id)
    assert len(events) >= 18  # angelegt, 8x gesendet, 8x erledigt, abgeschlossen
    # Zu jedem Ereignis des Falls genau ein Eintrag, in der Reihenfolge des Streams.
    assert [r["dedup_key"] for r in rows] == list(events)
    for row in rows:
        event = events[row["dedup_key"]]
        assert (row["action"], row["actor"], row["trace_id"]) == (event.type, event.agent, event.trace_id)
        assert row["ts_sim"] == event.ts_sim
        detail = json.loads(row["detail"])
        assert detail == {
            "typ": event.type,
            "agent": event.agent,
            "ergebnis": event.outcome,
            "schritt": event.step,
            "playbook": event.playbook,
            "stream_id": row["dedup_key"],
        }
        assert UEB["freitext"] not in row["detail"]
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0


async def test_kein_doppelter_eintrag_nach_absturz_zwischen_schreiben_und_bestaetigen(ctx, monkeypatch):
    ids = await _publish(ctx, 3)
    logger = _logger(ctx)

    async def absturz(*args, **kwargs):
        raise RuntimeError("Absturz vor dem Bestätigen")

    with monkeypatch.context() as patch:
        patch.setattr(ctx.bus, "ack", absturz)
        with pytest.raises(RuntimeError):
            await logger.tick()
    assert [r["dedup_key"] for r in _audit(ctx)] == ids[:1]  # geschrieben, aber nicht bestätigt
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 3

    neu = _logger(ctx)  # Neustart
    await neu.tick()
    assert [r["dedup_key"] for r in _audit(ctx)] == ids  # das erste nicht doppelt, die anderen nachgeholt
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0
    await neu.tick()
    assert len(_audit(ctx)) == 3


async def test_unbestaetigte_eintraege_werden_nach_neustart_nachgeholt(ctx):
    ids = await _publish(ctx, 2)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    # Der frühere Audit-Logger hat gelesen und ist vor dem Schreiben gestorben.
    assert len(await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-0", count=10, block_ms=1)) == 2
    ids += await _publish(ctx, 1, case_id="c2")
    assert _audit(ctx) == []
    await _logger(ctx).tick()
    assert [r["dedup_key"] for r in _audit(ctx)] == ids
    assert [r["case_id"] for r in _audit(ctx)] == ["c1", "c1", "c2"]
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0


async def test_eintraege_eines_verschwundenen_consumers_werden_uebernommen(ctx):
    ids = await _publish(ctx, 1)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    assert len(await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-7", count=10, block_ms=1)) == 1
    logger = _logger(ctx)

    async def uebernommen():
        await logger.tick()
        return [r["dedup_key"] for r in _audit(ctx)] == ids

    await wait_for(uebernommen)  # nach der Leerlaufzeit claim_idle
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0


async def test_ereignisse_ohne_fallbezug_werden_mit_leerer_case_id_protokolliert(ctx):
    await ctx.emit(m.OPS_ALERT, "watchdog", {"art": "backpressure-an", "max_backlog": 7})
    await ctx.emit(
        m.AGENT_STALE, "watchdog", {"agent": "ueb-parser", "replica": 0, "grund": "kein Lebenszeichen"}
    )
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert [(r["action"], r["actor"], r["case_id"]) for r in rows] == [
        (m.OPS_ALERT, "watchdog", ""),
        (m.AGENT_STALE, "watchdog", ""),
    ]
    alert, stale = (json.loads(r["detail"]) for r in rows)
    assert alert["art"] == "backpressure-an" and alert["typ"] == m.OPS_ALERT
    assert stale["betrifft"] == "ueb-parser" and "grund" not in stale


async def test_detail_enthaelt_keinen_fallinhalt(ctx):
    geheim = "Patientin SYN-P-0001, Diagnose Beispielhusten"
    await _publish(ctx, 1, data={"note": geheim, "art": geheim, "agent": geheim, "reason": geheim})
    await _publish(ctx, 1, type=m.OPS_ALERT, outcome=None, data={"art": "x" * 81, "agent": {"a": geheim}})
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert len(rows) == 2 and all("SYN-P" not in r["detail"] and "xxx" not in r["detail"] for r in rows)
    assert set(json.loads(rows[0]["detail"])) == {
        "typ",
        "agent",
        "ergebnis",
        "schritt",
        "playbook",
        "stream_id",
    }
    assert json.loads(rows[0]["detail"])["schritt"] == "0:ueb-parser"


async def test_ungueltiges_ereignis_haelt_den_audit_logger_nicht_an(ctx):
    kaputt = await ctx.redis.xadd(EVENTS, {"data": "kein json"})
    ids = await _publish(ctx, 1)
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert [(r["dedup_key"], r["action"]) for r in rows] == [(kaputt, INVALID), (ids[0], m.STEP_COMPLETED)]
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0


async def test_audit_logger_laeuft_in_der_agentenschleife(ctx):
    import asyncio

    logger = _logger(ctx)
    run = asyncio.create_task(logger.run())
    ids = await _publish(ctx, 5)
    await wait_for(lambda: [r["dedup_key"] for r in _audit(ctx)] == ids)
    logger.stop()
    await asyncio.wait_for(run, 3)
    assert logger.tick_errors == 0


# ================================ Kürzen (B01-11) =============================================
@pytest.fixture
def kurz(ctx):
    """Kleine Grenze, Kürzen in jedem Takt."""
    ctx.extras.update(audit_keep_newest=5, audit_trim_interval_s=0.0)
    return ctx


async def test_kuerzen_laesst_die_neuesten_eintraege_stehen(kurz):
    ctx = kurz
    ids = await _publish(ctx, 20)
    await ctx.bus.ensure_group(EVENTS, "g:engine")
    for stream_id in await _read(ctx, "g:engine", 100):
        await ctx.bus.ack(EVENTS, "g:engine", stream_id)
    logger = _logger(ctx)
    await logger.tick()
    assert await _ids(ctx) == ids[-5:]  # alle Gruppen fertig: bis auf die neuesten 5 gekürzt
    assert len(_audit(ctx)) == 20  # der Audit-Trail ist vollständig, bevor gekürzt wird
    await logger.tick()
    assert await _ids(ctx) == ids[-5:]


async def test_kuerzen_wartet_auf_eine_langsame_zweite_gruppe(kurz):
    ctx = kurz
    ids = await _publish(ctx, 20)
    await ctx.bus.ensure_group(EVENTS, FREMD)
    logger = _logger(ctx)
    await logger.tick()
    assert await _ids(ctx) == ids  # die zweite Gruppe hat noch nichts gelesen: nichts wird entfernt

    gelesen = await _read(ctx, FREMD, 8)
    for stream_id in gelesen[:3]:
        await ctx.bus.ack(EVENTS, FREMD, stream_id)
    await logger.tick()
    assert await _ids(ctx) == ids[3:]  # nur die 3 bestätigten; zugestellt, aber unbestätigt bleibt

    for stream_id in gelesen[3:]:
        await ctx.bus.ack(EVENTS, FREMD, stream_id)
    await logger.tick()
    assert await _ids(ctx) == ids[8:]  # 12 Einträge: mehr als die Grenze 5, aber noch ungelesen

    assert await _read(ctx, FREMD, 100) == ids[8:]  # die langsame Gruppe bekommt alles Ungelesene
    await logger.tick()
    assert await _ids(ctx) == ids[8:]  # zugestellt, aber unbestätigt
    for stream_id in ids[8:]:
        await ctx.bus.ack(EVENTS, FREMD, stream_id)
    await logger.tick()
    assert await _ids(ctx) == ids[-5:]
    assert [r["dedup_key"] for r in _audit(ctx)] == ids


async def test_kuerzen_entfernt_nichts_was_der_audit_logger_selbst_nicht_bestaetigt_hat(kurz):
    ctx = kurz
    ids = await _publish(ctx, 12)
    logger = _logger(ctx)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    assert len(await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-7", count=4, block_ms=1)) == 4
    assert await logger.trim() == 0 and await _ids(ctx) == ids  # eigene Gruppe hat 4 offen, 8 ungelesen


async def test_stau_durch_eine_blockierende_gruppe_wird_gemeldet(kurz):
    ctx = kurz
    ctx.extras["audit_alert_len"] = 10
    await _publish(ctx, 12)
    await ctx.bus.ensure_group(EVENTS, FREMD)
    logger = _logger(ctx)
    await logger.tick()
    await logger.tick()
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT]
    assert len(alerts) == 1 and alerts[0].data["art"] == "events-stau"
    assert alerts[0].data["gruppe"] == FREMD and alerts[0].data["laenge"] == 12
