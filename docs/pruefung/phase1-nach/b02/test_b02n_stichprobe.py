"""B02 Nachprüfung, Teil 2: Stichproben zu Originaltests, die bestehen. Frage: Bestehen sie aus dem
richtigen Grund, und hält die Eigenschaft auch an den Stellen, die das Original nicht trifft?
Alle Tests hier müssen bestehen. Wo ein Test ein bewusst hingenommenes Verhalten festhält
(doppelte Ereignisse nach Absturz), steht das im Namen und im Bericht.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from pydantic import BaseModel

from src.core import messages as m
from src.core.bus import EVENTS, agent_stream
from src.core.engine import Engine
from src.core.limits import BudgetStopped
from src.core.llm import LLM, cost_usd, load_prices, register_mock
from src.core.messages import Event
from src.core.playbook import PlaybookError, evaluate, load_playbooks, parse_expr
from tests.conftest import make_ctx, wait_for
from tests.test_netzwerk import SCHRITTE, UEB, _engine, _events, _feed, _start, _status


class Crash(Exception):
    pass


# ---- zu test_absturz_zwischen_angelegt_und_erstem_auftrag (B02-1) -------------------------------------
async def test_s1_absturz_nach_angelegt_genau_ein_auftrag_nach_neustart(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    ev = (await _events(ctx, case_id))[0]
    orig = ctx.bus.send_task

    async def boom(task):
        raise Crash

    ctx.bus.send_task = boom
    with pytest.raises(Crash):
        await engine.process_event(ev)
    assert _status(ctx, case_id) == "angelegt"  # genau der Zustand, in dem der Fall früher liegen blieb
    ctx.bus.send_task = orig
    engine2 = Engine(ctx, load_playbooks(settings.playbook_dir, ctx.registry.names()))  # neuer Prozess
    await engine2.process_event(ev)
    await engine2.process_event(ev)  # und noch eine Dublette
    state = ctx.store.get_case_state(case_id)
    assert (state["status"], state["step_id"]) == ("laeuft", SCHRITTE[0])
    assert await redis.xlen(agent_stream("intake-klassifizierer")) == 1


# ---- zu test_absturz_zwischen_eskaliert_und_freigabe_eintrag (B02-2) ---------------------------------
@pytest.mark.parametrize("stelle", ["add_human_review", "publish", "set_case_state"])
async def test_s2_absturz_an_jeder_stelle_der_eskalation(settings, redis, stelle):
    """Das Original stürzt IN add_human_review ab (vor jeder Wirkung). Hier zusätzlich nach dem Eintrag
    (in publish) und nach dem Ereignis (in set_case_state). Immer gilt: genau ein Freigabe-Eintrag,
    Zustand am Ende 'eskaliert'. Hingenommen (Wirkung vor Zustand): case.escalated kann doppelt kommen."""
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    ziel = ctx.bus if stelle == "publish" else ctx.store
    orig = getattr(ziel, stelle)

    def boom(*a, **k):
        raise Crash

    setattr(ziel, stelle, boom)
    with pytest.raises(Crash):
        await _feed(ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject")
    assert _status(ctx, case_id) == "laeuft"  # Zustand unverändert → erneute Zustellung wirkt
    setattr(ziel, stelle, orig)
    await _feed(ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject")
    await _feed(
        ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject"
    )  # Dublette danach: ohne Wirkung
    reviews = ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,))
    esc = [e for e in await _events(ctx, case_id) if e.type == m.CASE_ESCALATED]
    print(stelle, "→ Einträge:", len(reviews), "| case.escalated:", len(esc))
    assert _status(ctx, case_id) == "eskaliert" and len(reviews) == 1
    assert len(esc) == (2 if stelle == "set_case_state" else 1)  # doppelt nur bei Absturz nach dem Ereignis


# ---- zu test_ausdruck_..._abgelehnt_oder_ist_harmlos (B02-3) -----------------------------------------
ENV = {
    "type": "x",
    "liste": [1, [2]],
    "zahl": 3,
    "text": "abc",
    "nichts": None,
    "obj": {"a": {"b": 1}},
    "wahr": True,
}
BOESE = [
    "case[[1]] == 1",
    "case[[]]",
    "results[case.liste] == 1",
    "case.liste in case.obj",
    "case.obj in case.liste",
    "case.liste in case.text",
    "case.zahl in case.text",
    "case.text in case.zahl",
    "case.obj < case.liste",
    "case.nichts >= 1",
    "case.text < 1 < case.obj",
    "case.liste[99]",
    "case.liste[-99]",
    "case.liste[true]",
    'case.liste["x"]',
    "case.text[0]",
    "case.zahl.x.y.z",
    "case[case]",
    "case[results]",
    "results[results] in results",
    "case.liste[1][0] == 2",
    "not case",
    "case == case",
    "(case, results) in [[case, results]]",
    "case.x == 1e999",
    "case.zahl < 1j",
    "case[...]",
    "case[None]",
    "case.liste[1.5]",
    'case.text == "a" "b"',
    "[] in []",
    "() == []",
    "case.obj.a.b in (1, 2)",
    "true and (false or not null)",
    "case.wahr == 1",
    "case.liste not in case.zahl",
    "((((((((((((((((((((((((((((((((((((((((case))))))))))))))))))))))))))))))))))))))))",
    "not " * 70 + "true",
    "case" + ".a" * 140,
    "case" + "[0]" * 90,
]
VERBOTEN = [
    "not " * 1500 + "true",
    "case.__class__",
    "case._x",
    "1 + 1",
    "-1 < case.zahl",
    "case.zahl * 2 > 1",
    "case[1:2]",
    "[c for c in case]",
    "(lambda: 1)()",
    "case.get('x')",
    "x == 1",
    "case if case else results",
    "case is None",
    "f'{case}'",
    "[*case]",
    "(a := 1)",
    "case; results",
    "",
    "   ",
    "case ==",
    "__import__('os')",
    "~case",
    "case @ case",
]


@pytest.mark.parametrize("expr", BOESE)
def test_s3_ausdruck_abgelehnt_oder_harmlos(expr):
    try:
        parse_expr(expr)
    except PlaybookError:
        return
    assert evaluate(expr, ENV, {"ueb-parser": {"fehlend": ["x"]}}) in (True, False)


@pytest.mark.parametrize("expr", VERBOTEN)
def test_s3_verbotene_sprachmittel_scheitern_beim_laden(expr):
    with pytest.raises(PlaybookError):
        parse_expr(expr)


# ---- zu test_kaputter_ausdruck_toetet_engine_dauerhaft (B02-4) ----------------------------------------
async def test_s4_wirklich_nicht_verarbeitbares_ereignis_haelt_engine_run_nicht_an(
    settings, redis, monkeypatch
):
    """Das Original besteht heute, weil sein Ausdruck harmlos geworden ist (B02-3), nicht weil die
    Poison-Schleife weg ist. Hier wirft die Verarbeitung für EINEN Fall wirklich; geprüft wird engine.run()."""
    ctx, engine, _ = _engine(settings, redis)
    ctx.extras["engine_tick_s"] = 0.01
    kaputt = await ctx.new_case("ueberweisung", UEB, "test")
    gut = await ctx.new_case("ueberweisung", UEB, "test")
    orig = engine._on_case_created

    async def manchmal(event):
        if event.case_id == kaputt:
            raise RuntimeError("Programmfehler")
        return await orig(event)

    monkeypatch.setattr(engine, "_on_case_created", manchmal)
    for runde in (1, 2):  # zweimal starten: kein erneutes Sterben am selben Ereignis
        eng = engine if runde == 1 else Engine(ctx, engine.playbooks)
        run = asyncio.create_task(eng.run())
        await wait_for(lambda: _status(ctx, gut) == "laeuft" and _status(ctx, kaputt) == "eskaliert")

        async def leer():
            return await ctx.bus.pending_count(EVENTS, "g:engine") == 0

        await wait_for(leer)
        assert not run.done()
        eng.stop()
        await asyncio.wait_for(run, 5)
        assert await ctx.bus.pending_count(EVENTS, "g:engine") == 0  # nichts bleibt unbestätigt liegen
    assert len(ctx.store.query("SELECT * FROM dead_letter WHERE agent='engine'")) == 1
    assert len(ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (kaputt,))) == 1


# ---- zu test_budget_ueberziehung_bei_gleichzeitigen_aufrufen (B02-7) -----------------------------------
class Out(BaseModel):
    ok: bool


GATE = asyncio.Event()


@register_mock("b02n-langsam")
async def _slow(req):
    await asyncio.wait_for(GATE.wait(), 5)
    return {"ok": True}


async def test_s5_budget_wird_auch_waehrend_des_flugs_nie_ueberzogen(settings, redis):
    """Das Original besteht mit Budget 2e-5 USD trivial: Kein einziger Aufruf passt (0 von 50 erfolgreich).
    Hier passt eine Handvoll; geprüft wird der Zähler, WÄHREND alle Aufrufe offen sind, und danach."""
    budget = 0.03
    s = type(settings)(**{**settings.__dict__, "daily_budget_usd": budget})
    ctx = make_ctx(s, redis)
    await redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})
    GATE.clear()

    async def kurz(_sekunden):  # Drosselpause (ab 80 %) nicht wirklich abwarten, nur abgeben
        await asyncio.sleep(0)

    llm = LLM(s, ctx.store, ctx.limits, sleep=kurz)
    tasks = [
        asyncio.create_task(
            llm.call(agent="b02n-langsam", system="S", instruction="I", output_model=Out, prompt_version="v1")
        )
        for _ in range(50)
    ]
    await asyncio.sleep(0.3)
    im_flug = await ctx.limits.spent()
    GATE.set()
    res = await asyncio.gather(*tasks, return_exceptions=True)
    ok = sum(1 for r in res if isinstance(r, Out))
    spent = await ctx.limits.spent()
    booked = ctx.store.one("SELECT COALESCE(SUM(cost_usd),0) AS c FROM llm_calls")["c"]
    ctx.store.close()
    print(f"Budget {budget}, im Flug reserviert {im_flug:.6f}, erfolgreich {ok}/50, danach {spent:.8f}")
    assert 0 < ok < 50 and all(isinstance(r, (Out, BudgetStopped)) for r in res)
    assert im_flug <= budget and spent <= budget
    assert spent == pytest.approx(booked, abs=1e-9)  # nichts bleibt reserviert


# ---- zu test_live_request_mit_effort_und_sdk_vorgaben (B02-16) und B02-24 ------------------------------
def test_s6_sdk_client_ohne_eigene_wiederholungen_mit_eigenem_zeitlimit(settings, redis):
    live = type(settings)(
        **{**settings.__dict__, "llm_mode": "live", "model_worker": "m", "step_timeout_s": 120.0}
    )
    ctx = make_ctx(live, redis)
    client = LLM(live, ctx.store, ctx.limits)._get_client()
    ctx.store.close()
    assert client.max_retries == 0
    assert client.timeout == 105.0  # Schritt-Timeout 120 s minus 15 s


def test_s6_preisstufe_ueber_100k(settings):
    prices = load_prices(settings.prices_path)
    stufe = [name for name, rate in prices["modelle"].items() if "ueber_100k" in rate]
    assert stufe, "keine Preisstufe hinterlegt"
    name = stufe[0]
    rate = prices["modelle"][name]
    unter = cost_usd(prices, name, 100_000, 1000)
    ueber = cost_usd(prices, name, 100_001, 1000)
    assert unter == pytest.approx((100_000 * rate["input"] + 1000 * rate["output"]) / 1e6)
    hoch = rate["ueber_100k"]
    assert ueber == pytest.approx((100_001 * hoch["input"] + 1000 * hoch["output"]) / 1e6)
    assert (
        cost_usd(prices, name, 50_000, 0, cache_read=50_001)
        > cost_usd(prices, name, 50_000, 0, cache_read=50_000) * 2
    )
    print(
        "Preisstufe über 100K hinterlegt für:",
        stufe,
        "| ohne Stufe:",
        [n for n in prices["modelle"] if n not in stufe],
    )


# ---- Durchsatz der Engine mit der einen Sperre (B02-9), nur Messung ------------------------------------
async def test_s7_durchsatz_engine_mit_sperre_und_timer(settings, redis):
    """300 Fälle x (case.created + 8 Ergebnisse) = 2700 Ereignisse durch engine.run(), Timer alle 5 ms,
    100 weitere Fälle mit abgelaufener Frist. Kein Leistungsversprechen, nur: kein Stillstand, Zahl im Bericht."""
    ctx, engine, clock_fn = _engine(settings, redis)
    ctx.extras["engine_tick_s"] = 0.005
    run = asyncio.create_task(engine.run())
    try:
        ids = [await ctx.new_case("ueberweisung", UEB, "test") for _ in range(400)]
        await wait_for(lambda: all(_status(ctx, c) == "laeuft" for c in ids), max_s=60)
        cases = {c: ctx.store.get_case(c) for c in ids}
        t0 = time.monotonic()
        for step in SCHRITTE:
            for c in ids[:300]:
                await ctx.bus.publish(
                    Event(
                        case_id=c,
                        trace_id=cases[c]["trace_id"],
                        playbook="ueberweisung_standard",
                        step=step,
                        type=m.STEP_COMPLETED,
                        outcome="ok",
                    )
                )
            if step == SCHRITTE[3]:
                for c in ids[300:]:  # 100 Fälle bekommen eine abgelaufene Frist, während der Strom läuft
                    ctx.store.set_case_state(c, now_sim=ctx.clock.now(), deadline_sim=ctx.clock.now() - 1)
        await wait_for(lambda: all(_status(ctx, c) == "abgeschlossen" for c in ids[:300]), max_s=120)
        await wait_for(lambda: all(_status(ctx, c) == "eskaliert" for c in ids[300:]), max_s=60)
        dauer = time.monotonic() - t0
        print(
            f"DURCHSATZ: 2400 Ergebnis-Ereignisse + 100 Fristen in {dauer:.2f} s = {2400 / dauer:.0f} Ereignisse/s"
        )
        assert not run.done()
    finally:
        engine.stop()
        await asyncio.wait_for(run, 10)
    assert await ctx.bus.pending_count(EVENTS, "g:engine") == 0
