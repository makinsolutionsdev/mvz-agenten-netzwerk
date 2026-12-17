"""abr-quartals-aggregator: Summen je Quartal in Redis, jeder Fall genau einmal, Quartalsabschluss auf der
simulierten Uhr genau einmal je Quartal, auch nach Neustart und bei gleichzeitigen Takten."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest

from src.agents.abrechnung import abr_quartals_aggregator as qa
from src.agents.abrechnung._hilfen_b23 import ARTEN
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.clock import SimClock
from src.core.messages import Event, Task
from tests.conftest import wait_for

AGENT = qa.AGENT_NAME


def _ts(jahr: int, monat: int, tag: int) -> float:
    return datetime(jahr, monat, tag, tzinfo=UTC).timestamp()


@pytest.fixture
def zeit(ctx):
    """Stellbare simulierte Uhr: `zeit[0]` ist die simulierte Zeit."""
    stand = [_ts(2026, 1, 10)]
    ctx.clock = SimClock(factor=1.0, real_anchor=0.0, sim_anchor=0.0, time_fn=lambda: stand[0])
    return stand


def _agent(ctx):
    return qa.AGENT(ctx, ctx.registry.get(AGENT))


def _kennzahlen(zeilen=3, **je_art) -> dict:
    return {
        "zeilen": zeilen,
        "fehler_gesamt": sum(je_art.values()),
        "je_art": {**dict.fromkeys(ARTEN, 0), **je_art},
    }


async def _zaehle(ctx, agent, case_id, quartal="2025-Q4", kennzahlen=None, bericht=True):
    payload = {"synthetisch": True, "quartal": quartal, "leistungen": []}
    ctx.store.create_case(case_id, "abrechnung", "trace-" + case_id, payload, ctx.clock.now(), "test")
    if bericht:
        data = {"bericht": "x", "kennzahlen": kennzahlen or _kennzahlen()}
        ctx.store.save_step(case_id, f"9:{qa.QUELLE}", qa.QUELLE, "ok", data, finished_sim=ctx.clock.now())
    result = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="trace-" + case_id,
            playbook="abrechnung_quartal",
            step=f"10:{AGENT}",
            agent=AGENT,
        )
    )
    qa.Ergebnis.model_validate(result.data)
    return result


async def _abschluesse(ctx) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.type == m.OPS_ALERT and e.data.get("art") == "quartalsabschluss"]


def test_faelligkeit():
    assert qa.faellig_ab("2025-Q4", 1) == _ts(2026, 4, 1)  # Ende des Folgequartals
    assert qa.faellig_ab("2025-Q4", 0) == _ts(2026, 1, 1)  # wörtlich: Ende des Leistungsquartals
    assert qa.faellig_ab("2026-Q1", 1) == _ts(2026, 7, 1)
    assert qa.faellig_ab("2026-Q3", 1) == _ts(2027, 1, 1)
    assert qa.faellig_ab("2026-Q5") is None and qa.faellig_ab("Quartal") is None
    assert qa.AGENT.tick_interval_s > 0


async def test_summen_je_quartal(ctx, zeit):
    agent = _agent(ctx)
    erster = await _zaehle(ctx, agent, "ABR-1", kennzahlen=_kennzahlen(4, alter=1, ausschluss=1))
    assert erster.outcome == "ok" and erster.data["gezaehlt"] is True
    assert erster.data["quartal"] == "2025-Q4" and erster.data["faelle"] == 1
    zweiter = await _zaehle(ctx, agent, "ABR-2", kennzahlen=_kennzahlen(2))
    dritter = await _zaehle(ctx, agent, "ABR-3", kennzahlen=_kennzahlen(5, alter=2))
    assert zweiter.data["faelle"] == 2 and dritter.data["faelle"] == 3
    assert dritter.data["fehler_je_art"] == {**dict.fromkeys(ARTEN, 0), "alter": 3, "ausschluss": 1}
    assert dritter.data["zeilen"] == 11 and dritter.data["fehler_gesamt"] == 4
    roh = await ctx.redis.hgetall(qa.summen_key("2025-Q4"))  # der Schlüssel aus dem Vertrag
    assert roh["faelle"] == "3" and roh["art:alter"] == "3" and roh["faelle_mit_fehler"] == "2"
    anderes = await _zaehle(ctx, agent, "ABR-4", quartal="2026-Q1", kennzahlen=_kennzahlen(1, geschlecht=1))
    assert anderes.data["faelle"] == 1 and anderes.data["fehler_je_art"]["alter"] == 0
    assert await ctx.redis.smembers(qa.INDEX_KEY) == {"2025-Q4", "2026-Q1"}


async def test_doppelt_zugestellter_fall_zaehlt_einmal(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1", kennzahlen=_kennzahlen(4, alter=1))
    task = Task(case_id="ABR-1", trace_id="t", playbook="abrechnung_quartal", step=f"10:{AGENT}", agent=AGENT)
    nochmal = await agent.handle(task)
    nochmal_neu = await _agent(ctx).handle(task)  # auch eine neue Instanz zählt nicht doppelt
    for result in (nochmal, nochmal_neu):
        assert result.outcome == "ok" and result.data["gezaehlt"] is False
        assert (
            result.data["faelle"] == 1
            and result.data["zeilen"] == 4
            and result.data["fehler_je_art"]["alter"] == 1
        )
    gleichzeitig = await asyncio.gather(*(_zaehle(ctx, agent, "ABR-2") for _ in range(5)))
    assert sum(r.data["gezaehlt"] for r in gleichzeitig) == 1
    assert (await ctx.redis.hgetall(qa.summen_key("2025-Q4")))["faelle"] == "2"


@pytest.mark.parametrize("quartal", [None, "", "Q4/2025", "2025-Q5", 20254])
async def test_ohne_quartal_wird_nichts_gezaehlt(ctx, zeit, quartal):
    result = await _zaehle(ctx, _agent(ctx), "ABR-1", quartal=quartal)
    assert result.outcome == "fail" and result.data["gezaehlt"] is False and "Quartal" in result.note
    assert await ctx.redis.smembers(qa.INDEX_KEY) == set()


@pytest.mark.parametrize(
    "kennzahlen", [None, {"zeilen": -1}, {"zeilen": 1, "fehler_gesamt": 0, "je_art": {"alter": "x"}}]
)
async def test_ohne_gueltigen_bericht_wird_nichts_gezaehlt(ctx, zeit, kennzahlen):
    agent = _agent(ctx)
    if kennzahlen is None:
        result = await _zaehle(ctx, agent, "ABR-1", bericht=False)
    else:
        result = await _zaehle(ctx, agent, "ABR-1", kennzahlen=kennzahlen)
    assert result.outcome == "fail" and result.data["quartal"] == "2025-Q4" and "abr-bericht" in result.note
    assert await ctx.redis.exists(qa.summen_key("2025-Q4")) == 0


async def test_abschluss_genau_einmal_auch_nach_neustart(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1", kennzahlen=_kennzahlen(4, alter=1, ausschluss=1))
    await _zaehle(ctx, agent, "ABR-2", kennzahlen=_kennzahlen(2))
    await agent.tick()
    zeit[0] = _ts(2026, 3, 31) + 86399  # letzte Sekunde des Folgequartals
    await agent.tick()
    assert await _abschluesse(ctx) == []  # vor der Fälligkeit gibt es keinen Abschluss

    zeit[0] = _ts(2026, 4, 1)
    await agent.tick()
    (abschluss,) = await _abschluesse(ctx)
    assert abschluss.agent == AGENT and abschluss.ts_sim == zeit[0] and abschluss.case_id == ""
    assert abschluss.data == {
        "art": "quartalsabschluss",
        "quartal": "2025-Q4",
        "faelle": 2,
        "faelle_mit_fehler": 1,
        "zeilen": 6,
        "fehler_gesamt": 2,
        "fehler_je_art": {**dict.fromkeys(ARTEN, 0), "alter": 1, "ausschluss": 1},
        "abgeschlossen_sim": "2026-04-01T00:00:00+00:00",
        "hinweis": "Zählwerte des Beispielsystems; kein Versand an eine Kasse",
    }
    assert json.loads(await ctx.redis.get(qa.abschluss_key("2025-Q4"))) == abschluss.data

    for _ in range(3):  # weitere Takte derselben Instanz
        await agent.tick()
    zeit[0] = _ts(2026, 9, 1)
    neu = _agent(ctx)  # Neustart: neue Instanz, derselbe Redis
    for _ in range(3):
        await neu.tick()
    assert len(await _abschluesse(ctx)) == 1


async def test_gleichzeitige_takte_mehrerer_instanzen_schliessen_einmal_ab(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1")
    zeit[0] = _ts(2026, 4, 2)
    instanzen = [_agent(ctx) for _ in range(6)]
    await asyncio.gather(*(instanz.tick() for instanz in instanzen))
    await asyncio.gather(*(instanz.tick() for instanz in instanzen))
    assert len(await _abschluesse(ctx)) == 1


async def test_je_quartal_ein_abschluss_und_nur_mit_faellen(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1", quartal="2025-Q4")
    await _zaehle(ctx, agent, "ABR-2", quartal="2026-Q1")
    zeit[0] = _ts(2026, 5, 1)  # 2025-Q4 ist fällig, 2026-Q1 noch nicht
    await agent.tick()
    assert [e.data["quartal"] for e in await _abschluesse(ctx)] == ["2025-Q4"]
    zeit[0] = _ts(2027, 6, 1)  # inzwischen sind auch Quartale ohne Fälle vergangen
    await agent.tick()
    await agent.tick()
    assert [e.data["quartal"] for e in await _abschluesse(ctx)] == ["2025-Q4", "2026-Q1"]


async def test_fall_nach_dem_abschluss_wird_gezaehlt_und_ausgewiesen(ctx, zeit):
    agent = _agent(ctx)
    vorher = await _zaehle(ctx, agent, "ABR-1")
    assert vorher.data["abgeschlossen"] is False
    zeit[0] = _ts(2026, 4, 2)
    await agent.tick()
    spaet = await _zaehle(ctx, agent, "ABR-2")
    assert spaet.outcome == "ok" and spaet.data["abgeschlossen"] is True and spaet.data["faelle"] == 2
    assert (await ctx.redis.hgetall(qa.summen_key("2025-Q4")))["nach_abschluss"] == "1"
    await agent.tick()
    (abschluss,) = await _abschluesse(ctx)  # kein zweiter Abschluss, der erste bleibt, wie er war
    assert abschluss.data["faelle"] == 1


async def test_versatz_null_ist_die_woertliche_lesart(ctx, zeit, monkeypatch):
    monkeypatch.setattr(qa.AGENT, "versatz_quartale", 0)
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1", quartal="2025-Q4")
    await _zaehle(ctx, agent, "ABR-2", quartal="2026-Q1")
    await agent.tick()  # Uhr steht auf dem 10.01.2026: 2025-Q4 ist vorbei, 2026-Q1 läuft
    assert [e.data["quartal"] for e in await _abschluesse(ctx)] == ["2025-Q4"]


async def test_abschluss_im_laufenden_agenten_und_nach_dessen_neustart(ctx, zeit, monkeypatch):
    """Der Abschluss kommt aus der Hauptschleife (`tick_interval_s`), nicht nur aus direktem Aufruf.
    Danach wird der Agent beendet und neu gestartet: Es bleibt bei einem Abschluss."""
    monkeypatch.setattr(qa.AGENT, "tick_interval_s", 0.02)
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "ABR-1")
    lauf = asyncio.create_task(agent.run())
    try:
        await wait_for(lambda: agent.status == "bereit")
        assert await _abschluesse(ctx) == []
        zeit[0] = _ts(2026, 4, 1) + 1
        await wait_for(lambda: _abschluesse(ctx))
    finally:
        agent.stop()
        await asyncio.wait_for(lauf, 5)

    neu = _agent(ctx)
    takte = []
    original = neu.tick

    async def gezaehlter_takt():
        await original()
        takte.append(1)

    neu.tick = gezaehlter_takt
    lauf = asyncio.create_task(neu.run())
    try:
        await wait_for(lambda: len(takte) >= 3)
    finally:
        neu.stop()
        await asyncio.wait_for(lauf, 5)
    assert len(await _abschluesse(ctx)) == 1 and neu.tick_errors == 0 and agent.tick_errors == 0
