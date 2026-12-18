"""Kernänderungen des Leads für Phase 4 (Vertrag Phase 4, Abschnitt 1)."""

from __future__ import annotations

import time

from src.agents.kritiker._basis import Befund, beleg_vorhanden, ergebnis, quelle, sicht
from src.core import messages as m
from src.core.agent import INTAKE_PAUSE_KEY, INTAKE_PAUSE_MAX_S
from src.core.engine import MAX_REPEATS
from tests.test_netzwerk import _engine, _feed, _start


async def test_einspeisepause_wirkt_und_ist_im_kern_begrenzt(ctx):
    assert not await ctx.intake_paused() and not await ctx.overloaded()
    await ctx.redis.set(INTAKE_PAUSE_KEY, time.time() + 30)
    assert await ctx.intake_paused() and await ctx.overloaded()
    await ctx.redis.set(INTAKE_PAUSE_KEY, time.time() - 1)
    assert not await ctx.overloaded()
    # Ein Wert jenseits der Grenze wirkt gar nicht: Kein Regler kann die Einspeisung dauerhaft anhalten.
    await ctx.redis.set(INTAKE_PAUSE_KEY, time.time() + INTAKE_PAUSE_MAX_S + 60)
    assert not await ctx.intake_paused()
    await ctx.redis.set(INTAKE_PAUSE_KEY, "kein-zeitstempel")
    assert not await ctx.intake_paused()


async def test_wiederholen_hat_eine_obergrenze_im_kern(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 2)
    kennungen = []
    for _ in range(MAX_REPEATS):
        await _feed(
            ctx,
            engine,
            case_id,
            "",
            type_=m.ORCHESTRATOR_COMMAND,
            outcome=None,
            data={"command": "wiederholen"},
        )
        state = ctx.store.get_case_state(case_id)
        assert state["status"] == "laeuft"
        kennungen.append(state["step_id"])
    assert len(set(kennungen)) == MAX_REPEATS  # jede Wiederholung bekommt eine eigene Kennung
    await _feed(
        ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "wiederholen"}
    )
    state = ctx.store.get_case_state(case_id)
    assert state["status"] == "eskaliert" and "wiederholt" in state["detail"]


async def test_befehle_nimmt_die_engine_nur_vom_orchestrator_an(settings, redis):
    """B46-6: Ein Agent, der nicht der Orchestrator ist, kann keinen Fall abbrechen, eskalieren oder
    wiederholen lassen. Gegenprobe: Derselbe Befehl vom Orchestrator wirkt."""
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 2)
    vorher = ctx.store.get_case_state(case_id)
    for absender in ("", "krit-eingang", "ueb-parser", "Orchestrator"):
        for command in ("abbrechen", "eskalieren", "wiederholen"):
            await _feed(
                ctx,
                engine,
                case_id,
                "",
                type_=m.ORCHESTRATOR_COMMAND,
                outcome=None,
                data={"command": command},
                agent=absender,
            )
            state = ctx.store.get_case_state(case_id)
            assert (state["status"], state["step_id"]) == (vorher["status"], vorher["step_id"])
    # Abbrechen führt der Kern von keinem Absender aus, auch nicht vom Orchestrator (B46-13).
    await _feed(
        ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "abbrechen"}
    )
    assert ctx.store.get_case_state(case_id)["status"] == vorher["status"]
    # Gegenprobe: Eskalieren vom Orchestrator wirkt.
    await _feed(
        ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "eskalieren"}
    )
    assert ctx.store.get_case_state(case_id)["status"] == "eskaliert"


async def test_entscheidungen_nimmt_die_engine_nur_vom_menschen_an(settings, redis):
    """B46-18: Kein Agent kann einen eskalierten Fall freigeben oder ablehnen. Gegenprobe: Der
    reservierte Absender „mensch“ wirkt; er ist kein Name der Registry."""
    ctx, engine, _ = _engine(settings, redis)
    assert "mensch" not in {s.name for s in ctx.registry.agents}
    case_id = await _start(ctx, engine, 2)
    await _feed(
        ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "eskalieren"}
    )
    assert ctx.store.get_case_state(case_id)["status"] == "eskaliert"
    for absender in ("", "gen-termin", "orchestrator", "Mensch"):
        for entscheidung in ("freigegeben", "abgelehnt"):
            await _feed(
                ctx,
                engine,
                case_id,
                "",
                type_=m.REVIEW_DECIDED,
                outcome=None,
                data={"entscheidung": entscheidung},
                agent=absender,
            )
            assert ctx.store.get_case_state(case_id)["status"] == "eskaliert"
    await _feed(
        ctx, engine, case_id, "", type_=m.REVIEW_DECIDED, outcome=None, data={"entscheidung": "freigegeben"}
    )
    assert ctx.store.get_case_state(case_id)["status"] == "laeuft"


def test_kritiker_sicht_entfernt_die_begruendung_des_autors():
    results = {
        "a": {"code": "X", "begruendung": "weil", "liste": [{"hinweis": "h", "wert": 1}], "geprueft": ["x"]},
        "b": {"y": 2},
    }
    assert sicht(results, ("a", "fehlt")) == {"a": {"code": "X", "liste": [{"wert": 1}]}}
    assert results["a"]["begruendung"] == "weil"  # Original bleibt unverändert


def test_kritiker_quelle_nur_geschwaerzt():
    case = {"payload": {"freitext": "Frau Testnamer ruft an", "fragestellung": "roh", "quartal": "2026-Q1"}}
    assert quelle(case, {}) is None
    scan = {"freitext_geschwaerzt": "[NAME] ruft an", "felder_geschwaerzt": {"fragestellung": "sauber"}}
    assert quelle(case, {"ds-pii-scanner": scan}) == {
        "freitext": "[NAME] ruft an",
        "fragestellung": "sauber",
        "quartal": "2026-Q1",
    }


def test_kritiker_ergebnis_und_beleg():
    assert beleg_vorhanden("Dosis 5 mg", "… Dosis 5 mg täglich …") and not beleg_vorhanden("x", "x")
    assert not beleg_vorhanden("steht nicht da", {"a": "anderes"})
    assert ergebnis([], ["a"]).outcome == "ok"
    assert ergebnis([], [], nicht_pruefbar=["a"]).outcome == "fail"
    befund = Befund(art="icd_unbekannt", schritt="a", feld="icd_codes", detail="Code fehlt", beleg="Z99")
    res = ergebnis([befund], ["a"])
    assert res.outcome == "reject" and res.data["urteil"] == "ablehnung" and "icd_unbekannt" in res.note
