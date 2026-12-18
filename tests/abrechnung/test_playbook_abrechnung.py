"""Playbook `abrechnung_quartal`: gültig, Schrittfolge wie im Vertrag, und ein Abrechnungsfall des Generators
läuft im Mock durch das ganze Netz. Korrekturen sind Vorschläge: Der Fall endet in `wartet_auf_freigabe`,
die Abrechnung im Fall bleibt unverändert, ohne Freigabe gibt es keinen Abschluss.

Die vier Prüfschritte von B22 sind in diesem Worktree Stubs (ihr Ergebnis hat kein Feld `fehler`). Die
Prüfungen hier gelten in beiden Lagen: mit Stubs und mit den echten Agenten nach dem Zusammenführen.
"""

from __future__ import annotations

import copy

from src.agents.abrechnung import abr_quartals_aggregator as qa
from src.agents.abrechnung._hilfen import PRUEFER
from src.agents.fallstrom import gen_abrechnung as ga
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.config import ROOT, load_settings
from src.core.messages import Event
from src.core.playbook import load_playbooks
from src.core.registry import load_registry
from tests.conftest import wait_for

SCHRITTE = [
    "intake-klassifizierer",
    "ds-pii-scanner",
    "abr-ebm-pruefer",
    "abr-diagnose-pflicht",
    "abr-doppelabrechnung",
    "abr-ausschluesse",
    "abr-alters-geschlecht",
    "abr-korrektur-vorschlag",
    "abr-bericht",
    "krit-abrechnung",  # B28-7: nach dem Bericht, vor den Quartalssummen (Playbook Version 2)
    "krit-konsistenz",  # Phase 4: nach dem Fachkritiker (Playbook Version 3)
    "abr-quartals-aggregator",
]


def _playbook():
    namen = load_registry(load_settings().registry_path).names()
    return load_playbooks(str(ROOT / "playbooks"), namen)["abrechnung_quartal"]


def test_playbook_ist_gueltig_und_folgt_dem_vertrag():
    pb = _playbook()
    assert pb.human_review is True and pb.version == 3
    assert pb.matches({"type": "abrechnung"})
    assert not any(pb.matches({"type": typ}) for typ in ("termin", "ueberweisung", "arztbrief", "unbekannt"))
    assert [step.agent for step in pb.steps] == SCHRITTE
    je_schritt = {step.agent: step.handlers for step in pb.steps}
    assert je_schritt["krit-abrechnung"]["on_reject"]["action"] == "eskalation"
    # Kein Prüfschritt bricht ab: Die Prüfer und der Korrekturschritt haben keine eigene Behandlung.
    assert all(not je_schritt[name] for name in (*PRUEFER, "abr-korrektur-vorschlag", "abr-bericht"))


def test_nur_ein_playbook_greift_fuer_abrechnung():
    namen = load_registry(load_settings().registry_path).names()
    treffer = [
        pb.name
        for pb in load_playbooks(str(ROOT / "playbooks"), namen).values()
        if pb.matches({"type": "abrechnung"})
    ]
    assert treffer == ["abrechnung_quartal"]


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _ereignisse(ctx, case_id):
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.case_id == case_id]


def _index_mit(bedingung) -> int:
    """Erste Fallnummer des Generators, deren Soll die Bedingung erfüllt (dieselbe Zufallsfolge wie im Betrieb)."""
    import random

    for index in range(1, 2000):
        rng = random.Random(f"{ga.GenAbrechnung.seed}:{ga.AGENT_NAME}:{index}")  # noqa: S311 - wie Generator.rng_for
        if bedingung(ga.erzeuge_fakten(rng, "2025-Q4").soll["fehler"]):
            return index
    raise AssertionError("kein passender Generatorfall gefunden")


async def test_abrechnungsfaelle_laufen_durch_das_ganze_playbook(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    gen = ga.GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    nummern = {
        "fehlerfrei": _index_mit(lambda fehler: fehler == []),
        "alter": _index_mit(lambda fehler: [f["art"] for f in fehler] == ["alter"]),
        "geschlecht": _index_mit(lambda fehler: [f["art"] for f in fehler] == ["geschlecht"]),
    }
    faelle = {}
    for name, index in nummern.items():
        entwurf = await gen.build(index, gen.rng_for(index))
        assert entwurf.payload["quartal"] == "2025-Q4"  # Vorquartal des Simulationsbeginns
        case_id = await ctx.new_case(
            "abrechnung", copy.deepcopy(entwurf.payload), "test", case_id=f"ABR-T-{name}"
        )
        faelle[name] = (case_id, entwurf)

    for case_id, _entwurf in faelle.values():
        await wait_for(lambda case_id=case_id: _status(ctx, case_id) == "wartet_auf_freigabe", max_s=30)

    for name, (case_id, entwurf) in faelle.items():
        steps = ctx.store.get_steps(case_id)
        assert [s["step"] for s in steps] == [f"{i}:{agent}" for i, agent in enumerate(SCHRITTE)], name
        assert all(s["outcome"] == "ok" for s in steps), [(s["step"], s["outcome"], s["note"]) for s in steps]
        results = ctx.store.get_results(case_id)

        # Die Abrechnung im Fall ist unverändert; Korrekturen stehen nur als Vorschläge in den Ergebnissen.
        assert ctx.store.get_case(case_id)["payload"] == entwurf.payload
        state = ctx.store.get_case_state(case_id)
        assert state["playbook"] == "abrechnung_quartal"
        offen = ctx.store.query("SELECT * FROM human_review WHERE case_id=? AND status='offen'", (case_id,))
        assert len(offen) == 1 and offen[0]["playbook"] == "abrechnung_quartal"
        typen = [e.type for e in await _ereignisse(ctx, case_id)]
        assert (
            m.CASE_REVIEW_PENDING in typen and m.CASE_COMPLETED not in typen
        )  # ohne Freigabe kein Abschluss

        # Alter und Geschlecht: der eigene Prüfer trifft das Soll.
        soll_ag = [f for f in entwurf.soll["fehler"] if f["art"] in ("alter", "geschlecht")]
        assert results["abr-alters-geschlecht"]["fehler"] == soll_ag, name
        korrektur = results["abr-korrektur-vorschlag"]
        fehlende = korrektur["fehlende_pruefer"]
        assert set(fehlende) <= set(PRUEFER[:4])  # höchstens die Stubs von B22 fehlen
        assert [f for f in korrektur["fehler"] if f["art"] in ("alter", "geschlecht")] == soll_ag
        assert len(korrektur["vorschlaege"]) == len(korrektur["fehler"])
        if fehlende:  # Lage mit Stubs: Ohne alle fünf Prüfungen gilt keine Ziffer als abrechenbar.
            assert korrektur["pruefung_vollstaendig"] is False and korrektur["korrekt_abrechenbar"] == []
        else:  # Lage nach dem Zusammenführen mit B22
            assert korrektur["fehler"] == entwurf.soll["fehler"]
            assert korrektur["korrekt_abrechenbar"] == entwurf.soll["korrekt_abrechenbar"]
        bericht = results["abr-bericht"]
        assert bericht["kennzahlen"]["zeilen"] == len(entwurf.payload["leistungen"])
        assert bericht["kennzahlen"]["fehler_gesamt"] == len(korrektur["fehler"])
        assert entwurf.payload["pseudonym"] not in bericht["bericht"]
        assert results["abr-quartals-aggregator"]["quartal"] == "2025-Q4"

    summen = qa.summen_lesen(await ctx.redis.hgetall(qa.summen_key("2025-Q4")))
    assert summen["faelle"] == 3
    assert summen["fehler_je_art"]["alter"] >= 1 and summen["fehler_je_art"]["geschlecht"] >= 1
    assert ctx.store.query("SELECT * FROM dead_letter") == []

    # Erst die Entscheidung eines Menschen schließt den Fall ab. Die Abrechnung bleibt auch dann unverändert.
    case_id, entwurf = faelle["alter"]
    case = ctx.store.get_case(case_id)
    await ctx.bus.publish(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="",
            step="",
            type=m.REVIEW_DECIDED,
            agent="mensch",
            data={"entscheidung": "freigegeben"},
        )
    )
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    assert ctx.store.get_case(case_id)["payload"] == entwurf.payload
    assert _status(ctx, faelle["fehlerfrei"][0]) == "wartet_auf_freigabe"
