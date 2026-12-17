"""Kern-Befunde des Prüfers B26 (Phase 3), behoben durch den Lead. Die Prüfertests dazu liegen unter
`docs/pruefung/phase3/b26/test_b26_ruecklauf.py`; hier steht je Befund ein Test auf Ebene der Engine.

B26-7: Nach einem Stillstand liegen Fälligkeit eines zurückgestellten Auftrags und Frist im selben Takt.
       Der Auftrag, der vor der Frist fällig war, bekommt erst Gelegenheit zu antworten.
B26-8: „wiederholen“ während des Wartens verschiebt die Frist des Schritts nicht.
"""

from __future__ import annotations

from src.core import messages as m
from src.core.messages import Task
from tests.test_netzwerk import _engine, _events, _feed, _start

TAG = 86400
WARTEN = "9:ueb-befund-ruecklauf"


async def _wartender_fall(settings, redis):
    ctx, engine, clock_fn = _engine(settings, redis)
    case_id = await _start(ctx, engine, 9)
    state = ctx.store.get_case_state(case_id)
    assert state["step_id"] == WARTEN and state["deadline_sim"] == ctx.clock.now() + 14 * TAG
    return ctx, engine, clock_fn, case_id


def _auftrag(ctx, case_id) -> Task:
    case = ctx.store.get_case(case_id)
    return Task(
        case_id=case_id,
        trace_id=case["trace_id"],
        playbook="ueberweisung_standard",
        step=WARTEN,
        agent="ueb-befund-ruecklauf",
    )


async def _timeouts(ctx, case_id) -> int:
    return len([e for e in await _events(ctx, case_id) if e.type == m.STEP_TIMEOUT])


async def test_b26_7_vor_der_frist_faelliger_auftrag_geht_der_frist_vor(settings, redis):
    ctx, engine, clock_fn, case_id = await _wartender_fall(settings, redis)
    await ctx.bus.schedule(_auftrag(ctx, case_id), ctx.clock.now() + 3 * TAG)  # Befund an Tag 3
    clock_fn.t += 15 * TAG  # Netz stand bis nach der Frist
    await engine.tick()
    assert await _timeouts(ctx, case_id) == 0  # der Agent darf erst antworten
    await engine.tick()
    assert await _timeouts(ctx, case_id) == 0
    await _feed(ctx, engine, case_id, WARTEN)
    assert ctx.store.get_case_state(case_id)["status"] == "abgeschlossen"
    assert await _timeouts(ctx, case_id) == 0


async def test_b26_7_ohne_antwort_greift_die_frist_nach_der_schonzeit(settings, redis):
    ctx, engine, clock_fn, case_id = await _wartender_fall(settings, redis)
    ctx.extras["release_grace_s"] = 0.0
    await ctx.bus.schedule(_auftrag(ctx, case_id), ctx.clock.now() + 3 * TAG)
    clock_fn.t += 15 * TAG
    await engine.tick()
    await engine.tick()
    assert await _timeouts(ctx, case_id) == 1


async def test_b26_7_nach_der_frist_faelliger_auftrag_haelt_die_frist_nicht_auf(settings, redis):
    ctx, engine, clock_fn, case_id = await _wartender_fall(settings, redis)
    await ctx.bus.schedule(_auftrag(ctx, case_id), ctx.clock.now() + 60 * TAG)  # technische Obergrenze
    clock_fn.t += 61 * TAG
    await engine.tick()
    assert await _timeouts(ctx, case_id) == 1


async def test_b26_8_wiederholen_verschiebt_die_frist_nicht(settings, redis):
    ctx, engine, clock_fn, case_id = await _wartender_fall(settings, redis)
    frist = ctx.store.get_case_state(case_id)["deadline_sim"]
    clock_fn.t += 10 * TAG
    await _feed(
        ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "wiederholen"}
    )
    state = ctx.store.get_case_state(case_id)
    assert state["step_id"] == WARTEN + "#1" and state["deadline_sim"] == frist
    clock_fn.t += 4.5 * TAG
    await engine.tick()
    assert await _timeouts(ctx, case_id) == 1


# -- Hinweise des Prüfers B25 zum Kern ---------------------------------------------------------
def test_b25_3_render_case_data_bleibt_bei_langem_leerraum_schnell():
    import time

    from src.core.llm import render_case_data

    start = time.perf_counter()
    text = render_case_data({"freitext": "<" + " " * 200_000 + "x < / fall_daten"}, nonce="abcd1234")
    assert time.perf_counter() - start < 1.0
    assert "fall-daten-entschaerft" in text and "< / fall_daten" not in text


async def test_b25_stub_gibt_keinen_fallinhalt_an_das_modell(ctx):
    """Ein Stub gibt nur Typ und Feldnamen an das Modell. Seit alle Agenten der Registry gebaut sind,
    läuft der Stub hier unter einem eigenen Namen ohne Mock-Handler; `setup()` registriert dann den
    Stub-Mock, der nach dem Test wieder entfernt wird."""
    from src.agents.stub import StubAgent
    from src.core import llm
    from src.core.registry import AgentSpec

    name = "test-stub-opfer"
    spec = AgentSpec(name=name, group="kritiker", kind="llm", tier="worker", description="Stub im Test")
    assert name not in ctx.registry.names() and not llm.has_mock(name)
    gesehen = []
    original = ctx.llm.call

    async def call(**kwargs):
        gesehen.append(kwargs["case_data"])
        return await original(**kwargs)

    ctx.llm.call = call
    ctx.store.create_case("c1", "termin", "t1", {"freitext": "Frau Testnamer, Tel. 0000 12345"}, 0.0, "test")
    agent = StubAgent(ctx, spec)
    try:
        await agent.setup()
        assert llm.has_mock(name)
        result = await agent.handle(Task(case_id="c1", trace_id="t1", playbook="pb", step=f"4:{name}", agent=name))
    finally:
        llm._MOCKS.pop(name, None)
    assert result.data["stub"] is True and result.data["agent"] == name
    assert gesehen and "Testnamer" not in str(gesehen) and "freitext" in str(gesehen)
