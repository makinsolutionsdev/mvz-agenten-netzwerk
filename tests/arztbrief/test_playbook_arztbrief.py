"""Playbook `arztbrief_standard` (T44): Schrittfolge laut Vertrag Phase 3, Abschnitt 3.3, und der Lauf im Netz.

Akzeptanz: Jeder Brief landet in der Freigabe (`wartet_auf_freigabe`). Ohne Freigabe kein Abschluss, mit
„freigegeben“ Abschluss, mit „abgelehnt“ Abbruch. Ein nicht plausibler Brief wird schon vorher an einen
Menschen eskaliert und braucht danach trotzdem die Freigabe am Ende.

Die Fälle kommen vom Generator (`build`), damit sie auch dann passen, wenn die übrigen Agenten des
Playbooks keine Stubs mehr sind. Alles im Mock-Modus.
"""

from __future__ import annotations

import time

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from src.core.playbook import load_playbooks
from tests.conftest import wait_for

SCHRITTE = [
    "0:intake-klassifizierer",
    "1:ds-pii-scanner",
    "2:brief-diktat-struktur",
    "3:brief-icd-vorschlag",
    "4:brief-medikation-abgleich",
    "5:brief-entwurf",
    "6:brief-plausi",
    "7:krit-arztbrief",
    "8:krit-belegtreue",
    "9:krit-konsistenz",
    "10:ds-policy-pruefer",
    "11:brief-freigabe-queue",
]
ENDE = ("abgeschlossen", "abgebrochen")


async def _schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = (
        100000.0  # viele Mock-Aufrufe, Limiter ist nicht Prüfgegenstand
    )
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _typen(ctx, case_id) -> list[str]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e.type for e in events if e.case_id == case_id]


async def _diktat(ctx, bedingung, ab: int = 2):
    """Erster Diktat-Entwurf des Generators ab Nummer `ab`, der die Bedingung erfüllt."""
    gen = gen_mod.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    for index in range(ab, 2000, 2):
        entwurf = await gen.build(index, gen.rng_for(index))
        if bedingung(entwurf):
            return entwurf
    raise AssertionError("kein passender Fall")


async def _entscheide(ctx, case_id: str, entscheidung: str) -> None:
    case = ctx.store.get_case(case_id)
    await ctx.bus.publish(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="",
            step="",
            type=m.REVIEW_DECIDED,
            agent="mensch",
            data={"entscheidung": entscheidung, "von": "pruefer-test"},
            ts_sim=ctx.clock.now(),
            ts_real=time.time(),
        )
    )


def _offen(ctx, case_id) -> list[dict]:
    return ctx.store.query("SELECT * FROM human_review WHERE case_id=? AND status='offen'", (case_id,))


def _normal(entwurf) -> bool:
    return entwurf.marker == ["ohne_besonderheit"]


def test_playbook_entspricht_dem_vertrag(ctx):
    playbook = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())["arztbrief_standard"]
    assert playbook.human_review is True and playbook.trigger == 'case.type == "arztbrief"'
    assert [f"{s.index}:{s.agent}" for s in playbook.steps] == SCHRITTE
    assert playbook.matches({"type": "arztbrief"}) and not playbook.matches({"type": "ueberweisung"})
    handler = {s.agent: s.handlers for s in playbook.steps if s.handlers}
    assert handler == {
        "brief-plausi": {"on_fail": {"action": "eskalation"}},
        "krit-arztbrief": {"on_reject": {"action": "eskalation", "grund": "Kritiker widerspricht"}},
        "krit-belegtreue": {"on_reject": {"action": "eskalation", "grund": "Aussage ohne Beleg im Diktat"}},
        "krit-konsistenz": {
            "on_reject": {"action": "eskalation", "grund": "Widerspruch zwischen den Schritten"}
        },
        "ds-policy-pruefer": {"on_reject": {"action": "eskalation", "grund": "Datenschutzbefund"}},
    }


async def test_brief_wartet_auf_freigabe_und_wird_ohne_sie_nicht_abgeschlossen(net, ctx):
    await _schnell(ctx)
    erster = await _diktat(ctx, _normal)
    case_id = await ctx.new_case("arztbrief", erster.payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_freigabe")
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE and all(s["outcome"] == "ok" for s in steps)
    letzter = ctx.store.get_results(case_id)["brief-freigabe-queue"]
    assert letzter["freigabe_angefordert"] is True and "zur Freigabe" in letzter["zusammenfassung"]
    medikation = ctx.store.get_results(case_id)["brief-medikation-abgleich"]["medikation"]
    assert {mm["wortlaut"] for mm in medikation} == {mm["wortlaut"] for mm in erster.soll["medikation"]}
    offen = _offen(ctx, case_id)
    assert len(offen) == 1 and offen[0]["reason"] == "Freigabe laut Playbook"

    # Die Engine arbeitet weiter (ein zweiter Brief läuft bis zur Freigabe durch); der erste bleibt offen.
    zweiter = await ctx.new_case("arztbrief", (await _diktat(ctx, _normal, ab=100)).payload, "test")
    await wait_for(lambda: _status(ctx, zweiter) == "wartet_auf_freigabe")
    assert _status(ctx, case_id) == "wartet_auf_freigabe" and len(_offen(ctx, case_id)) == 1
    typen = await _typen(ctx, case_id)
    assert typen[-1] == m.CASE_REVIEW_PENDING and m.CASE_COMPLETED not in typen

    await _entscheide(ctx, case_id, "freigegeben")
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    assert ctx.store.get_case_state(case_id)["detail"] == "durch Mensch freigegeben"
    assert _offen(ctx, case_id) == [] and (await _typen(ctx, case_id))[-1] == m.CASE_COMPLETED
    assert _status(ctx, zweiter) == "wartet_auf_freigabe"  # die Freigabe gilt nur für ihren Fall
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_abgelehnter_brief_wird_abgebrochen(net, ctx):
    case_id = await ctx.new_case("arztbrief", (await _diktat(ctx, _normal)).payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_freigabe")
    await _entscheide(ctx, case_id, "abgelehnt")
    await wait_for(lambda: _status(ctx, case_id) == "abgebrochen")
    typen = await _typen(ctx, case_id)
    assert typen[-1] == m.CASE_ABORTED and m.CASE_COMPLETED not in typen
    review = ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,))
    assert [r["status"] for r in review] == ["abgelehnt"]


async def test_unklare_entscheidung_schliesst_nicht_ab(net, ctx):
    case_id = await ctx.new_case("arztbrief", (await _diktat(ctx, _normal)).payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_freigabe")
    await _entscheide(ctx, case_id, "ok, passt schon")  # alles außer „freigegeben“ bricht ab
    await wait_for(lambda: _status(ctx, case_id) == "abgebrochen")
    assert m.CASE_COMPLETED not in await _typen(ctx, case_id)


async def test_unstimmiger_brief_wird_eskaliert_und_braucht_danach_trotzdem_die_freigabe(net, ctx):
    await _schnell(ctx)
    for marker in ("unstimmig:doppelte_dosis", "unstimmig:geschlecht_anrede"):
        entwurf = await _diktat(ctx, lambda e, marker=marker: e.marker == [marker])
        case_id = await ctx.new_case("arztbrief", entwurf.payload, "test")
        await wait_for(lambda case_id=case_id: _status(ctx, case_id) == "eskaliert")
        state = ctx.store.get_case_state(case_id)
        art = marker.split(":")[1]
        assert state["step_id"] == "6:brief-plausi" and art in state["detail"]
        plausi = ctx.store.get_results(case_id)["brief-plausi"]
        assert plausi["plausibel"] is False and art in [h["art"] for h in plausi["hinweise"]]
        assert len(_offen(ctx, case_id)) == 1 and "brief-plausi" in _offen(ctx, case_id)[0]["reason"]
        assert [s["step"] for s in ctx.store.get_steps(case_id)] == SCHRITTE[:7]  # nichts lief daran vorbei

        # Ein Mensch klärt die Eskalation: Der Ablauf geht weiter, endet aber wieder in der Freigabe.
        await _entscheide(ctx, case_id, "freigegeben")
        await wait_for(lambda case_id=case_id: _status(ctx, case_id) == "wartet_auf_freigabe")
        assert [s["step"] for s in ctx.store.get_steps(case_id)] == SCHRITTE
        text = ctx.store.get_results(case_id)["brief-freigabe-queue"]["zusammenfassung"]
        assert "NICHT plausibel" in text and art in text
        assert m.CASE_COMPLETED not in await _typen(ctx, case_id)
        await _entscheide(ctx, case_id, "freigegeben")
        await wait_for(lambda case_id=case_id: _status(ctx, case_id) == "abgeschlossen")


async def test_zwanzig_diktate_des_generators_enden_alle_bei_einem_menschen(net, ctx):
    """Kein Diktat wird ohne Menschen abgeschlossen: Jedes wartet auf die Freigabe oder ist eskaliert."""
    await _schnell(ctx)
    gen = gen_mod.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    faelle = {}
    for index in range(2, 42, 2):
        entwurf = await gen.build(index, gen.rng_for(index))
        faelle[await ctx.new_case("arztbrief", entwurf.payload, "test")] = entwurf
    warten = ("wartet_auf_freigabe", "eskaliert")
    await wait_for(lambda: all(_status(ctx, c) in warten for c in faelle), max_s=30)
    for case_id, entwurf in faelle.items():
        erwartet = "eskaliert" if entwurf.soll["unstimmig"] else "wartet_auf_freigabe"
        assert _status(ctx, case_id) == erwartet and len(_offen(ctx, case_id)) == 1
        assert m.CASE_COMPLETED not in await _typen(ctx, case_id)
    assert not [c for c in faelle if _status(ctx, c) in ENDE]
    assert ctx.store.query("SELECT * FROM dead_letter") == []
