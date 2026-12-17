"""Playbook `termin_standard` im Netz (T40): Termin-Fälle des Generators laufen im Mock bis `abgeschlossen`,
das Ergebnis stimmt mit dem Gold überein; Fehlerfälle enden in Rückfrage oder Eskalation.

`ds-pii-scanner` und `krit-eingang` gehören anderen Aufträgen; in diesem Worktree laufen sie als Stub.
"""

from __future__ import annotations

from src.agents.fallstrom.basis import read_gold
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from src.core.playbook import load_playbooks
from tests.conftest import wait_for
from tests.eingang.hilfen_b17 import FACH, KLASSIFIZIERER, STANDORT, TERMIN_PAYLOAD, agent, schnell

SCHRITTE = [
    f"0:{KLASSIFIZIERER}",
    "1:ds-pii-scanner",
    f"2:{FACH}",
    f"3:{STANDORT}",
    "4:krit-eingang",
]
N_NETZ = 30


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _ereignisse(ctx, case_id):
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.case_id == case_id]


def test_playbook_entspricht_dem_vertrag(ctx):
    playbook = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())["termin_standard"]
    assert playbook.human_review is False
    assert [f"{s.index}:{s.agent}" for s in playbook.steps] == SCHRITTE
    handler = {s.agent: s.handlers for s in playbook.steps}
    assert handler[KLASSIFIZIERER] == {}
    assert handler["ds-pii-scanner"]["on_reject"]["action"] == "eskalation"
    assert handler[FACH]["on_fail"]["action"] == "rueckfrage"
    assert handler[STANDORT]["on_fail"]["action"] == "rueckfrage"
    assert handler["krit-eingang"]["on_reject"]["action"] == "eskalation"


async def test_terminfaelle_des_generators_laufen_bis_abgeschlossen_und_treffen_das_gold(net, ctx):
    await schnell(ctx)
    generator = agent(ctx, "gen-termin")
    ids = [await generator.generate_one() for _ in range(N_NETZ)]
    assert len(set(ids)) == N_NETZ

    def alle_fertig():
        return all(_status(ctx, case_id) == "abgeschlossen" for case_id in ids)

    await wait_for(alle_fertig, max_s=60.0)
    gold = read_gold(ctx.settings.gold_path)
    for case_id in ids:
        steps = ctx.store.get_steps(case_id)
        assert [s["step"] for s in steps] == SCHRITTE  # jeder Schritt genau einmal, in Reihenfolge
        assert all(s["outcome"] == "ok" and s["attempts"] == 1 for s in steps)
        ergebnis = ctx.store.get_results(case_id)
        soll = gold[case_id]["soll"]
        assert ergebnis[KLASSIFIZIERER]["falltyp"] == soll["falltyp"] == "termin"
        assert ergebnis[FACH]["fachrichtung_code"] == soll["fachrichtung_code"]
        assert ergebnis[FACH]["dringlichkeit"] == soll["dringlichkeit"]
        assert ergebnis[STANDORT]["standort_code"] == soll["standort_code"]
    typen = [e.type for e in await _ereignisse(ctx, ids[0])]
    assert typen[0] == m.CASE_CREATED and typen[-1] == m.CASE_COMPLETED
    # Die drei Eingangs-Agenten riefen das Modell über llm.call (Mock), mit Fall, Stufe und Prompt-Version.
    aufrufe = ctx.store.query(
        "SELECT agent, tier, prompt_version, mode FROM llm_calls WHERE case_id=? AND agent LIKE 'intake-%'",
        (ids[0],),
    )
    assert sorted(a["agent"] for a in aufrufe) == sorted([KLASSIFIZIERER, FACH, STANDORT])
    assert {(a["tier"], a["prompt_version"], a["mode"]) for a in aufrufe} == {("worker", "v1", "mock")}
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_ohne_erkennbare_fachrichtung_geht_der_fall_in_die_rueckfrage(net, ctx):
    payload = {
        **TERMIN_PAYLOAD,
        "freitext": "Terminanfrage: Ich bitte um einen Termin, am besten vormittags.",
    }
    case_id = await ctx.new_case("termin", payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_rueckfrage")
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE[:3]
    assert steps[-1]["outcome"] == "fail" and steps[-1]["result"]["fachrichtung_code"] is None
    assert m.CASE_RUECKFRAGE in [e.type for e in await _ereignisse(ctx, case_id)]


async def test_falscher_falltyp_wird_am_ersten_schritt_eskaliert(net, ctx):
    """Als Termin angelegt, dem Inhalt nach eine Abrechnung: Der Klassifizierer meldet `fail`, ein Mensch sieht nach."""
    payload = {
        "synthetisch": True,
        "quartal": "2025-Q4",
        "leistungen": [{"ziffer": "90030", "datum": "2025-10-02", "anzahl": 1}],
        "freitext": "Behandlungsfall, Quartal 2025-Q4. Erfasste Ziffern: 90030 am 2025-10-02 (1x).",
    }
    case_id = await ctx.new_case("termin", payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "eskaliert")
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE[:1]
    assert steps[0]["outcome"] == "fail" and steps[0]["result"]["falltyp"] == "abrechnung"
    assert m.CASE_ESCALATED in [e.type for e in await _ereignisse(ctx, case_id)]
