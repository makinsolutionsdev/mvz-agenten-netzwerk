"""Backpressure sichtbar (T25): Der Watchdog schreibt `ops:backpressure` und meldet Beginn und Ende.

Geprüft wird genau an der Schwelle `backpressure_max_len`: knapp darunter und genau erreicht.
"""

from __future__ import annotations

import json

import pytest

from src.agents.betrieb.watchdog import OPS_BACKPRESSURE, Watchdog
from src.core import messages as m
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.messages import Event, Task
from tests.conftest import make_ctx
from tests.test_netzwerk import _events

SCHWELLE = 5


@pytest.fixture
def eng(settings, redis):
    """Kontext mit kleiner Schwelle."""
    context = make_ctx(type(settings)(**{**settings.__dict__, "backpressure_max_len": SCHWELLE}), redis)
    yield context
    context.store.close()


async def _fuellen(ctx, agent: str, n: int) -> None:
    await ctx.bus.ensure_group(agent_stream(agent), group_name(agent))
    for i in range(n):
        await ctx.bus.send_task(
            Task(case_id=f"{agent}-{i}", trace_id="t", playbook="pb", step=f"0:{agent}", agent=agent)
        )


async def _abarbeiten(ctx, agent: str, n: int) -> None:
    """Wie ein Agent: lesen, bestätigen, löschen."""
    stream, group = agent_stream(agent), group_name(agent)
    for _ in range(n):
        rows = await ctx.bus.read_new(stream, group, f"{agent}-0", block_ms=1)
        await ctx.bus.ack(stream, group, rows[0][0], delete=True)


async def _stand(ctx) -> dict:
    return json.loads(await ctx.redis.get(OPS_BACKPRESSURE))


async def _alerts(ctx) -> list[str]:
    return [
        e.data["art"]
        for e in await _events(ctx)
        if e.type == m.OPS_ALERT and e.data.get("art", "").startswith("backpressure")
    ]


def _wd(ctx) -> Watchdog:
    return Watchdog(ctx, ctx.registry.get("watchdog"))


async def test_knapp_unter_der_schwelle_ist_kein_rueckstau(eng):
    await _fuellen(eng, "ueb-parser", SCHWELLE - 1)
    wd = _wd(eng)
    await wd.tick()
    await wd.tick()
    stand = await _stand(eng)
    assert set(stand) == {"max_backlog", "schwelle", "aktiv", "engster_agent", "ts"}
    assert (stand["max_backlog"], stand["schwelle"], stand["aktiv"]) == (SCHWELLE - 1, SCHWELLE, False)
    assert stand["engster_agent"] == "ueb-parser"
    assert await _alerts(eng) == [] and await eng.overloaded() is False


async def test_schwelle_genau_erreicht_meldet_beginn_und_ende_je_einmal(eng):
    await _fuellen(eng, "ueb-parser", SCHWELLE - 1)
    wd = _wd(eng)
    await wd.tick()
    await _fuellen(eng, "ueb-parser", 1)  # genau erreicht
    for _ in range(3):
        await wd.tick()
    stand = await _stand(eng)
    assert (stand["max_backlog"], stand["aktiv"], stand["engster_agent"]) == (SCHWELLE, True, "ueb-parser")
    assert await _alerts(eng) == ["backpressure-an"] and await eng.overloaded() is True
    an = [e for e in await _events(eng) if e.data.get("art") == "backpressure-an"][0]
    assert an.agent == "watchdog" and an.case_id == ""
    assert (an.data["max_backlog"], an.data["schwelle"]) == (SCHWELLE, SCHWELLE)

    # Ein neu gestarteter Watchdog meldet den laufenden Rückstau nicht noch einmal.
    wd = _wd(eng)
    await wd.tick()
    assert await _alerts(eng) == ["backpressure-an"]

    # Ein gelesener, noch unbestätigter Auftrag zählt weiter zum Rückstau.
    stream, group = agent_stream("ueb-parser"), group_name("ueb-parser")
    rows = await eng.bus.read_new(stream, group, "ueb-parser-0", block_ms=1)
    await wd.tick()
    assert (await _stand(eng))["aktiv"] is True
    await eng.bus.ack(stream, group, rows[0][0], delete=True)  # erledigt: knapp darunter
    for _ in range(3):
        await wd.tick()
    stand = await _stand(eng)
    assert (stand["max_backlog"], stand["aktiv"]) == (SCHWELLE - 1, False)
    assert await _alerts(eng) == ["backpressure-an", "backpressure-aus"]
    assert await eng.overloaded() is False


async def test_engster_agent_ist_der_mit_dem_groessten_rueckstau(eng):
    await _fuellen(eng, "ueb-parser", 2)
    await _fuellen(eng, "krit-ueberweisung", SCHWELLE + 2)
    wd = _wd(eng)
    await wd.tick()
    stand = await _stand(eng)
    assert (stand["engster_agent"], stand["max_backlog"], stand["aktiv"]) == (
        "krit-ueberweisung",
        SCHWELLE + 2,
        True,
    )
    await _abarbeiten(eng, "krit-ueberweisung", SCHWELLE + 2)
    await wd.tick()
    stand = await _stand(eng)
    assert (stand["engster_agent"], stand["max_backlog"], stand["aktiv"]) == ("ueb-parser", 2, False)
    assert await _alerts(eng) == ["backpressure-an", "backpressure-aus"]


async def test_ohne_auftraege_kein_rueckstau_und_keine_meldung(eng):
    await _wd(eng).tick()
    stand = await _stand(eng)
    assert (stand["max_backlog"], stand["aktiv"], stand["engster_agent"]) == (0, False, "")
    assert await _alerts(eng) == []


async def test_rueckstau_der_engine_an_den_ereignissen_zaehlt_wie_bei_ctx_overloaded(eng):
    """Seit der Kernänderung zählt `ctx.max_backlog()` auch die Ereignisse, die die Engine noch
    nicht gelesen hat. Die Anzeige des Watchdogs misst dasselbe."""
    await eng.bus.ensure_group(EVENTS, group_name("engine"))
    for i in range(SCHWELLE):
        await eng.bus.publish(Event(case_id=f"c{i}", trace_id="t", playbook="", step="", type=m.CASE_CREATED))
    assert await eng.overloaded() is True
    wd = _wd(eng)
    await wd.tick()
    stand = await _stand(eng)
    assert (stand["engster_agent"], stand["aktiv"]) == ("engine", True)
    assert stand["max_backlog"] == await eng.max_backlog() - 1  # die eigene Meldung kam danach dazu
    assert await _alerts(eng) == ["backpressure-an"]
