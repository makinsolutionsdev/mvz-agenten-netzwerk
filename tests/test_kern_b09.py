"""Tests des Leads zu den Kernbehebungen nach der Prüfung B09 (B09-4, -5, -12, -17).

Vom Autor der Behebung geschrieben, also kein unabhängiger Nachweis. Die Tests des Prüfers liegen
unter docs/pruefung/phase2/b09/.
"""

import pytest

from src.core.bus import agent_stream, group_name
from src.core.limits import DEFAULT_BURST, DEFAULT_RATE, MIN_THROTTLE_S
from src.core.messages import Task


@pytest.mark.parametrize("wert", ["inf", "1e12", "86400"])
async def test_budget_delay_bleibt_unter_dem_schritt_timeout(ctx, redis, wert):
    await redis.set("budget:delay", wert)
    assert await ctx.limits.throttle_delay() == ctx.settings.step_timeout_s / 2


@pytest.mark.parametrize(
    ("wert", "erwartet"), [("nan", MIN_THROTTLE_S), ("0", MIN_THROTTLE_S), ("unsinn", 2.0)]
)
async def test_budget_delay_unsinn_schaltet_die_drosselung_nicht_ab(ctx, redis, wert, erwartet):
    await redis.set("budget:delay", wert)
    assert await ctx.limits.throttle_delay() == erwartet


@pytest.mark.parametrize(
    "cfg",
    [
        {"burst": "100000"},
        {"rate": "100000", "burst": "100000"},
        {"burst": "inf"},
        {"rate": "inf"},
        {"rate": "nan"},
    ],
)
async def test_rl_config_kann_die_vorgabe_nicht_ueberschreiten(ctx, redis, cfg):
    await redis.hset("rl:config", mapping=cfg)
    rate, burst = await ctx.limits.rate_config()
    assert rate <= DEFAULT_RATE and burst <= DEFAULT_BURST


@pytest.mark.parametrize("kaputt", ["unsinn", "-3", ""])
async def test_abrechnung_laesst_einen_unlesbaren_zaehler_stehen(ctx, redis, kaputt):
    key = ctx.limits.budget_key()
    await redis.set(key, kaputt)
    await ctx.limits.settle(0.5, 0.1, key=key)
    raw = await redis.get(key)
    assert (raw.decode() if isinstance(raw, bytes) else raw) == kaputt
    assert await ctx.limits.budget_level() == "stopp"


async def test_backlog_zaehlt_bestaetigte_reste_nicht_mit(ctx, redis):
    a = "ueb-parser"
    stream, group = agent_stream(a), group_name(a)

    async def send(i):
        task = Task(case_id=f"C-{i}", trace_id="t", playbook="pb", step=f"0:{a}", agent=a)
        return await ctx.bus.send_task(task)

    ids = [await send(i) for i in range(8)]
    await ctx.bus.ensure_group(stream, group)
    await ctx.bus.read_new(stream, group, f"{a}-0", count=8, block_ms=1)
    for sid in ids[:5]:
        await redis.xack(stream, group, sid)  # bestätigt, aber nie gelöscht
    for sid in ids[5:]:
        await ctx.bus.ack(stream, group, sid, delete=True)
    await send(99)
    assert await ctx.bus.backlog(stream, group) == 1
