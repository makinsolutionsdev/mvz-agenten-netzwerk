"""Orchestrator im ganzen Netz (Vertrag Phase 4, Abschnitt 3, „Test Normalfall“): Fälle aller vier Typen
laufen ohne Störung durch, und der Orchestrator greift nicht ein: kein Modellaufruf, keine Entscheidung.
"""

from __future__ import annotations

import copy

from src.agents.fallstrom import gen_abrechnung, gen_termin, gen_ueberweisung_diktat
from src.agents.ueberweisung import _hilfen_b19 as rl
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from tests.conftest import wait_for

JE_TYP = 5
ENDE = ("abgeschlossen", "abgebrochen", "wartet_auf_freigabe", "wartet_auf_rueckfrage", "eskaliert")
RUECKLAUF = "9:ueb-befund-ruecklauf"


def _status(ctx, case_id: str) -> str | None:
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


def _kennung_mit_befund(nummer: int) -> str:
    """Fallkennung, deren simulierter Befund nach wenigen Tagen eingeht (kein Fristenlauf)."""
    for zusatz in range(10000):
        case_id = f"ORCH-N{nummer}-{zusatz}"
        if rl.ruecklauf_plan(case_id).art == "kommt":
            return case_id
    raise AssertionError(nummer)


async def _orchestrator_hat_alles_gelesen(ctx) -> bool:
    for info in await ctx.redis.xinfo_groups(EVENTS):
        if info["name"] == "g:orchestrator":
            return info.get("lag") == 0 and int(info.get("pending") or 0) == 0
    return False


async def test_normalfall_ohne_eingriff_des_orchestrators(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # viele Mock-Aufrufe; Limiter nicht Prüfgegenstand
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    faelle: dict[str, str] = {}

    termin = gen_termin.AGENT(ctx, ctx.registry.get(gen_termin.AGENT_NAME))
    for _ in range(JE_TYP):
        faelle[await termin.generate_one()] = "termin"

    diktat = gen_ueberweisung_diktat.AGENT(ctx, ctx.registry.get(gen_ueberweisung_diktat.AGENT_NAME))
    briefe = ueberweisungen = 0
    for index in range(1, 400):
        if briefe == JE_TYP and ueberweisungen == JE_TYP:
            break
        entwurf = await diktat.build(index, diktat.rng_for(index))
        soll = entwurf.soll
        if entwurf.case_type == "arztbrief" and briefe < JE_TYP and not soll["unstimmig"]:
            briefe += 1
            faelle[await ctx.new_case("arztbrief", entwurf.payload, "test")] = "arztbrief"
        elif (
            entwurf.case_type == "ueberweisung"
            and ueberweisungen < JE_TYP
            and soll["vollstaendig"]
            and not soll["injection"]
        ):
            ueberweisungen += 1
            case_id = _kennung_mit_befund(ueberweisungen)
            faelle[await ctx.new_case("ueberweisung", entwurf.payload, "test", case_id=case_id)] = (
                "ueberweisung"
            )
    assert briefe == ueberweisungen == JE_TYP

    abrechnung = gen_abrechnung.AGENT(ctx, ctx.registry.get(gen_abrechnung.AGENT_NAME))
    for index in range(1, JE_TYP + 1):
        entwurf = await abrechnung.build(index, abrechnung.rng_for(index))
        faelle[await ctx.new_case("abrechnung", copy.deepcopy(entwurf.payload), "test")] = "abrechnung"

    assert len(faelle) == 4 * JE_TYP and set(faelle.values()) == {
        "termin",
        "ueberweisung",
        "arztbrief",
        "abrechnung",
    }
    ueb = [c for c, typ in faelle.items() if typ == "ueberweisung"]
    andere = [c for c, typ in faelle.items() if typ != "ueberweisung"]

    # Erst alle anderen Fälle bis zu ihrem Ende, dann die Uhr für die Befunde der Überweisungen stellen.
    await wait_for(lambda: all(_status(ctx, c) in ENDE for c in andere), max_s=90)
    await wait_for(
        lambda: all(
            ctx.store.get_case_state(c) and ctx.store.get_case_state(c)["step_id"] == RUECKLAUF for c in ueb
        ),
        max_s=60,
    )
    ctx.clock.sim_anchor += (max(rl.ruecklauf_plan(c).tage for c in ueb) + 0.1) * rl.TAG_S
    await wait_for(lambda: all(_status(ctx, c) == "abgeschlossen" for c in ueb), max_s=30)
    await wait_for(lambda: _orchestrator_hat_alles_gelesen(ctx), max_s=10)

    # Der Ablauf war ungestört ...
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    rows = await ctx.redis.xrange(EVENTS)
    typen = [Event.model_validate_json(f["data"]).type for _id, f in rows]
    assert m.STEP_TIMEOUT not in typen and m.CASE_NO_PLAYBOOK not in typen
    assert all(_status(ctx, c) in ENDE for c in faelle)
    # ... und der Orchestrator griff nicht ein.
    assert ctx.store.query("SELECT * FROM llm_calls WHERE agent='orchestrator'") == []
    assert ctx.store.query("SELECT * FROM orchestrator_decisions") == []
    assert m.ORCHESTRATOR_DECISION not in typen and m.ORCHESTRATOR_COMMAND not in typen
    assert not await ctx.intake_paused()


async def test_im_netz_laeuft_der_echte_orchestrator_und_greift_bei_stoerung_ein(net, ctx):
    """Gegenprobe zum Normalfall: Derselbe Aufbau entscheidet, sobald ein Auslöser kommt."""
    import json

    from src.core.agent import hb_key

    await wait_for(lambda: _orchestrator_hat_alles_gelesen(ctx))
    raw = await wait_for(lambda: ctx.redis.get(hb_key("orchestrator")))
    beat = json.loads(raw)
    assert beat["stub"] is False and beat["group"] == "betrieb"
    await ctx.emit(m.OPS_ALERT, "kosten-waechter", {"art": "budget-stopp", "share": 1.0})
    await wait_for(lambda: len(ctx.store.query("SELECT * FROM orchestrator_decisions")) == 1)
    (zeile,) = ctx.store.query("SELECT * FROM orchestrator_decisions")
    assert (zeile["runbook"], zeile["decision"]) == ("budget-knapp", "einspeisung_pausieren")
    assert await ctx.intake_paused() and await ctx.overloaded()
