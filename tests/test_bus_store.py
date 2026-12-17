"""Bus und Speicher: Bestätigung, Wiederzustellung, Idempotenz."""

from __future__ import annotations

import asyncio

from src.core.bus import Bus, agent_stream
from src.core.clock import SimClock, parse_duration
from src.core.messages import Task
from src.core.store import Store


def _task(step="0:a", case="c1") -> Task:
    return Task(case_id=case, trace_id="t1", playbook="pb", step=step, agent="a")


async def test_nachricht_bleibt_bis_ack_pending(redis):
    bus = Bus(redis)
    stream = agent_stream("a")
    await bus.ensure_group(stream, "g:a")
    await bus.ensure_group(stream, "g:a")  # zweiter Aufruf darf nicht scheitern
    await bus.send_task(_task())
    rows = await bus.read_new(stream, "g:a", "a-0", block_ms=10)
    assert len(rows) == 1
    assert await bus.read_new(stream, "g:a", "a-0", block_ms=10) == []
    # ohne ack: nach "Neustart" desselben Consumers wieder da
    again = await bus.read_own_pending(stream, "g:a", "a-0")
    assert [r[0] for r in again] == [rows[0][0]]
    assert await bus.backlog(stream, "g:a") == 1
    await bus.ack(stream, "g:a", rows[0][0])
    assert await bus.read_own_pending(stream, "g:a", "a-0") == []
    assert await bus.pending_count(stream, "g:a") == 0


async def test_xautoclaim_uebernimmt_von_totem_replikat(redis):
    bus = Bus(redis)
    stream = agent_stream("a")
    await bus.ensure_group(stream, "g:a")
    await bus.send_task(_task())
    assert len(await bus.read_new(stream, "g:a", "a-0", block_ms=10)) == 1  # a-0 stirbt danach
    await asyncio.sleep(0.06)
    claimed = await bus.claim_stale(stream, "g:a", "a-1", min_idle_ms=50)
    assert len(claimed) == 1
    assert Task.model_validate_json(claimed[0][1]["data"]).case_id == "c1"


async def test_zurueckgestellte_auftraege_werden_bei_faelligkeit_zugestellt(redis):
    bus = Bus(redis)
    stream = agent_stream("a")
    await bus.ensure_group(stream, "g:a")
    await bus.schedule(_task(), due_sim=1000.0)
    assert await bus.release_due(999.0) == 0
    assert await bus.release_due(1000.0) == 1
    assert await bus.release_due(2000.0) == 0
    assert len(await bus.read_new(stream, "g:a", "a-0", block_ms=10)) == 1


def test_schritt_ergebnis_gibt_es_genau_einmal(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    assert store.save_step("c1", "0:a", "a", "ok", {"x": 1}, finished_sim=1.0) is True
    assert store.save_step("c1", "0:a", "a", "ok", {"x": 2}, finished_sim=2.0) is False
    assert store.get_step("c1", "0:a")["result"] == {"x": 1}
    assert len(store.get_steps("c1")) == 1


def test_zustand_anlegen_und_aendern(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    store.create_case("c1", "ueberweisung", "t1", {"a": 1}, 0.0)
    assert store.create_case("c1", "ueberweisung", "t1", {"a": 1}, 0.0) is False
    store.set_case_state("c1", now_sim=1.0, playbook="pb", status="angelegt")
    store.set_case_state("c1", now_sim=2.0, status="laeuft", deadline_sim=5.0)
    assert store.get_case_state("c1")["status"] == "laeuft"
    assert store.cases_past_deadline(4.0) == []
    assert len(store.cases_past_deadline(5.0)) == 1


def test_simulierte_uhr():
    now = [1000.0]
    clock = SimClock(factor=168, real_anchor=1000.0, sim_anchor=0.0, time_fn=lambda: now[0])
    now[0] += 3600  # eine echte Stunde
    assert clock.now() == 7 * 86400  # eine simulierte Woche
    assert parse_duration("14d") == 14 * 86400
    assert clock.real_seconds(parse_duration("14d")) == 7200


async def test_backlog_zaehlt_auch_ohne_gruppe_und_ohne_lag(redis):
    """Fehlt die Gruppe oder kennt Redis den Abstand nicht mehr, zählt die Stream-Länge
    (Befund B08 und B14: Backpressure maß sonst zu niedrig)."""
    from src.core.bus import Bus

    bus = Bus(redis)
    assert await bus.backlog("stream:agent:x", "g:x") == 0  # kein Stream
    ids = [await redis.xadd("stream:agent:x", {"k": str(i)}) for i in range(5)]
    assert await bus.backlog("stream:agent:x", "g:x") == 5  # Stream ohne Gruppe
    await bus.ensure_group("stream:agent:x", "g:x")
    assert await bus.backlog("stream:agent:x", "g:x") == 5
    await redis.xreadgroup("g:x", "c", {"stream:agent:x": ">"}, count=2)
    assert await bus.backlog("stream:agent:x", "g:x") == 5  # 3 unzugestellt + 2 unbestätigt
    await redis.xack("stream:agent:x", "g:x", ids[1])
    await redis.xdel("stream:agent:x", ids[1])  # Löschen mitten im Stream
    assert await bus.backlog("stream:agent:x", "g:x") == 4
