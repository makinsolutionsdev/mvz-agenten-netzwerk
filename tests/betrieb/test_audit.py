"""Audit-Logger (T25): lückenloser Audit-Trail je Fall, keine Dubletten, Nachholen nach Absturz,
Datenminimierung, Kürzen von `stream:events` (B01-11)."""

from __future__ import annotations

import json

import pytest

import src.core.bus as bus_mod
from src.agents.betrieb.audit_logger import (
    ENGINE_GROUP,
    GAP,
    GROUP,
    INVALID,
    LOST,
    PLACEHOLDER,
    AuditLogger,
    ident,
)
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from tests.conftest import wait_for
from tests.test_netzwerk import _events, bis_abschluss, neue_ueberweisung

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


async def _engine_fertig(ctx) -> None:
    """Die Gruppe der Engine gibt es, und sie hat alles bisher Veröffentlichte gelesen und bestätigt."""
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    for stream_id in await _read(ctx, ENGINE_GROUP, 10_000):
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, stream_id)


# ================================ Audit-Trail =================================================
async def test_audit_trail_ist_lueckenlos_je_fall(net, ctx):
    case_id = await neue_ueberweisung(ctx)
    await bis_abschluss(ctx, case_id)
    freitext = ctx.store.get_case(case_id)["payload"]["freitext"]

    async def im_stream() -> dict[str, Event]:
        rows = await ctx.redis.xrange(EVENTS)
        events = {stream_id: Event.model_validate_json(fields["data"]) for stream_id, fields in rows}
        return {stream_id: e for stream_id, e in events.items() if e.case_id == case_id}

    async def vollstaendig():
        return len(_audit(ctx, case_id)) == len(await im_stream())

    await wait_for(vollstaendig)
    events = await im_stream()
    rows = _audit(ctx, case_id)
    assert len(events) >= 22  # angelegt, 10x gesendet, 10x erledigt, abgeschlossen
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
        assert freitext and freitext not in row["detail"]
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
    await _engine_fertig(ctx)
    logger = _logger(ctx)
    await logger.tick()
    assert await _ids(ctx) == ids[-5:]  # alle Gruppen fertig: bis auf die neuesten 5 gekürzt
    assert len(_audit(ctx)) == 20  # der Audit-Trail ist vollständig, bevor gekürzt wird
    await logger.tick()
    assert await _ids(ctx) == ids[-5:]


async def test_kuerzen_wartet_auf_eine_langsame_zweite_gruppe(kurz):
    ctx = kurz
    ids = await _publish(ctx, 20)
    await _engine_fertig(ctx)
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
    await _engine_fertig(ctx)
    logger = _logger(ctx)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    assert len(await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-7", count=4, block_ms=1)) == 4
    assert await logger.trim() == 0 and await _ids(ctx) == ids  # eigene Gruppe hat 4 offen, 8 ungelesen


async def test_stau_durch_eine_blockierende_gruppe_wird_gemeldet(kurz):
    ctx = kurz
    ctx.extras["audit_alert_len"] = 10
    await _publish(ctx, 12)
    await _engine_fertig(ctx)
    await ctx.bus.ensure_group(EVENTS, FREMD)
    logger = _logger(ctx)
    await logger.tick()
    await logger.tick()
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT]
    assert len(alerts) == 1 and alerts[0].data["art"] == "events-stau"
    assert alerts[0].data["gruppe"] == FREMD and alerts[0].data["laenge"] == 12


async def test_b09_14_ohne_gruppe_der_engine_wird_nicht_gekuerzt(kurz):
    ctx = kurz
    ctx.extras["audit_alert_len"] = 10
    ids = await _publish(ctx, 20)
    logger = _logger(ctx)
    await logger.tick()
    await logger.tick()
    assert (await _ids(ctx))[:20] == ids  # der Audit-Logger lief vor der Engine: nichts entfernt
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT]
    assert [(a.data["art"], a.data["gruppe"]) for a in alerts] == [("events-stau", f"{ENGINE_GROUP} (fehlt)")]

    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)  # die Engine startet später
    assert (await _read(ctx, ENGINE_GROUP, 100))[:20] == ids  # und bekommt alle Ereignisse
    await logger.tick()
    assert (await _ids(ctx))[:20] == ids  # gelesen, aber noch nicht bestätigt
    await _engine_fertig(ctx)
    for stream_id in ids:
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, stream_id)
    await logger.tick()
    await logger.tick()
    assert len(await _ids(ctx)) == 5  # jetzt wird gekürzt


# ================================ Lücken sichtbar (B09-15) ====================================
async def test_b09_15_luecke_durch_maxlen_wird_mit_anzahl_protokolliert_und_gemeldet(ctx, monkeypatch):
    monkeypatch.setattr(bus_mod, "EVENTS_MAXLEN", 50)
    logger = _logger(ctx)
    erste = await _publish(ctx, 3)
    await logger.tick()  # Leseposition liegt nach den ersten 3
    ids = erste + await _publish(ctx, 600)  # der Logger steht, MAXLEN kürzt Ungelesenes weg
    da = await _ids(ctx)
    fehlen = len(ids) - len(erste) - len(da)  # die ersten 3 sind protokolliert, nicht verloren
    assert fehlen > 0 and da == ids[-len(da) :] and erste[-1] not in da
    await logger.tick()

    rows = _audit(ctx)
    luecken = [r for r in rows if r["action"] == GAP]
    assert len(luecken) == 1 and luecken[0]["case_id"] == "" and luecken[0]["actor"] == "audit-logger"
    assert json.loads(luecken[0]["detail"]) == {"typ": GAP, "anzahl": fehlen, "nach": erste[-1], "vor": da[0]}
    # Protokolliert ist alles, was noch da war; zusammen mit der Lücke geht die Rechnung auf.
    ereignisse = [r for r in rows if r["action"] == m.STEP_COMPLETED]
    assert [r["dedup_key"] for r in ereignisse] == erste + da
    assert len(ereignisse) + fehlen == len(ids)
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT and e.data.get("art") == "audit-luecke"]
    assert len(alerts) == 1 and alerts[0].data["anzahl"] == fehlen

    await logger.tick()  # keine zweite Meldung für dieselbe Lücke
    await _publish(ctx, 5)
    await logger.tick()
    assert len([r for r in _audit(ctx) if r["action"] == GAP]) == 1


async def test_b09_15_luecke_vor_dem_allerersten_lesen(ctx, monkeypatch):
    monkeypatch.setattr(bus_mod, "EVENTS_MAXLEN", 50)
    ids = await _publish(ctx, 400)
    da = await _ids(ctx)
    await _logger(ctx).tick()
    luecken = [json.loads(r["detail"]) for r in _audit(ctx) if r["action"] == GAP]
    assert luecken == [{"typ": GAP, "anzahl": len(ids) - len(da), "nach": "0-0", "vor": da[0]}]


async def test_b09_15_luecke_wird_nach_absturz_nicht_doppelt_protokolliert(ctx, monkeypatch):
    monkeypatch.setattr(bus_mod, "EVENTS_MAXLEN", 50)
    await _publish(ctx, 400)
    logger = _logger(ctx)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    assert await logger._check_gap() > 0  # protokolliert, dann Absturz vor dem Weiterlesen
    await _logger(ctx).tick()
    assert len([r for r in _audit(ctx) if r["action"] == GAP]) == 1
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT and e.data.get("art") == "audit-luecke"]
    assert len(alerts) == 1


async def test_b09_15_ohne_verlust_keine_luecke(kurz):
    """Kürzt der Audit-Logger selbst (nur Bestätigtes), ist das keine Lücke."""
    ctx = kurz
    logger = _logger(ctx)
    for _ in range(4):
        await _publish(ctx, 30)
        await _engine_fertig(ctx)
        await logger.tick()
    rows = _audit(ctx)
    assert len(rows) == 120 and all(r["action"] == m.STEP_COMPLETED for r in rows)
    assert [e for e in await _events(ctx) if e.type == m.OPS_ALERT] == []


async def test_b09_15_zugestelltes_geloeschtes_ereignis_bekommt_einen_eintrag(ctx):
    ids = await _publish(ctx, 3)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-0", count=3, block_ms=1)  # Absturz danach
    await ctx.redis.xdel(EVENTS, ids[1])  # wie durch MAXLEN gekürzt
    logger = _logger(ctx)
    await logger.tick()
    rows = _audit(ctx)
    assert [(r["dedup_key"], r["action"]) for r in rows[:3]] == [
        (ids[0], m.STEP_COMPLETED),
        (ids[1], LOST),
        (ids[2], m.STEP_COMPLETED),
    ]
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT]
    assert [(a.data["art"], a.data["anzahl"]) for a in alerts] == [("events-verloren", 1)]
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0
    await logger.tick()
    assert len([e for e in await _events(ctx) if e.type == m.OPS_ALERT]) == 1


async def test_b09_15_geloeschtes_ereignis_eines_verschwundenen_consumers_bekommt_einen_eintrag(ctx):
    ids = await _publish(ctx, 2)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-7", count=2, block_ms=1)
    await ctx.redis.xdel(EVENTS, ids[0])
    logger = _logger(ctx)

    async def beide():
        await logger.tick()
        rows = {r["dedup_key"]: r["action"] for r in _audit(ctx)}
        # Echtes Redis meldet den gelöschten Eintrag sofort, fakeredis erst nach der Leerlaufzeit.
        return (rows.get(ids[0]), rows.get(ids[1])) == (LOST, m.STEP_COMPLETED)

    await wait_for(beide)
    await logger.tick()
    alerts = [e for e in await _events(ctx) if e.type == m.OPS_ALERT]
    assert [(a.data["art"], a.data["anzahl"]) for a in alerts] == [("events-verloren", 1)]
    assert await ctx.bus.pending_count(EVENTS, GROUP) == 0


# ================================ Nur Bezeichner (B09-16) =====================================
def test_b09_16_ident_laesst_nur_bezeichner_durch():
    for gut in (
        "case.created",
        "ueb-parser",
        "7:ueb-befund-ruecklauf~ueb-fristen-waechter",
        "2:ueb-parser#2",
        "",
    ):
        assert ident(gut) == gut
    for schlecht in ("Erika Beispiel", "husten und fieber", "GEHEIM", "a" * 65, "x\ny", {"a": 1}, None, 7):
        assert ident(schlecht) == PLACEHOLDER
    assert ident("ueb-parser", {"ueb-parser"}) == "ueb-parser"
    assert ident("anderer-agent", {"ueb-parser"}) == PLACEHOLDER


@pytest.mark.parametrize(
    "felder",
    [
        {"type": m.OPS_ALERT, "data": {"art": "Frau Beispiel hat Husten"}},
        {"type": m.OPS_ALERT, "data": {"art": "GEHEIM-4711"}},
        {"type": m.AGENT_STALE, "data": {"agent": "geheim-4711"}},  # Bezeichner, aber kein Agent
        {"type": m.OPS_ALERT, "data": {"gruppe": "geheim-4711"}},
        {"type": m.STEP_COMPLETED, "agent": "geheim-4711 " * 20},
        {"type": m.STEP_COMPLETED, "step": "0:geheim-4711 und mehr"},
        {"type": m.STEP_COMPLETED, "playbook": "Geheim-4711"},
        {"type": "geheim-4711 " * 20},
    ],
)
async def test_b09_16_freie_zeichenketten_werden_zum_platzhalter(ctx, felder):
    werte = {"case_id": "c1", "trace_id": "t1", "playbook": "pb", "step": "0:x", "agent": "a", **felder}
    await ctx.bus.publish(Event(**werte))
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert (
        len(rows) == 1 and "4711" not in json.dumps(rows).lower() and "husten" not in json.dumps(rows).lower()
    )
    assert PLACEHOLDER in json.dumps(rows)


async def test_b09_16_echte_kennungen_bleiben_lesbar(ctx):
    await ctx.emit(m.AGENT_RESTARTED, "supervisor", {"agent": "ueb-parser", "grund": "x", "neustarts": 1})
    await ctx.emit(m.OPS_ALERT, "watchdog", {"art": "prozess-ausgefallen", "gruppe": "ueberweisung"})
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert PLACEHOLDER not in json.dumps(rows)
    assert json.loads(rows[0]["detail"])["betrifft"] == "ueb-parser"
    assert json.loads(rows[1]["detail"])["gruppe"] == "ueberweisung"
