"""ueb-fristen-waechter (T42): regelbasierter `on_timeout`-Behandler.

Geprüft: Frist aus `ueberweisungsregel` für jede Fachrichtung der Wissensbasis, „nicht gefunden“,
Stub-Vorstufen, Tage seit dem Versand auf der simulierten Uhr, Aufruf ohne Timeout, kein Netz,
Injection in allen fünf Varianten.
"""

from __future__ import annotations

import json

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.ueberweisung import ueb_fristen_waechter
from src.knowledge import schema
from src.knowledge.tools import ueberweisungsregel
from tests.ueberweisung.test_ueb_versand_kim_mock import (
    STUBS,
    agent,
    auftrag,
    fall,
    kein_netz,
    vorstufen,
    zeit_ctx,
)

NAME = "ueb-fristen-waechter"
STEP = "8:ueb-befund-ruecklauf~" + NAME
TIMEOUT = {"anlass": "on_timeout", "grund": "Frist abgelaufen"}
VERSAND = {"ueb-versand-kim-mock": {"versendet": True, "mock": True}}


def _fachrichtungen() -> list[str]:
    return [
        zeile["code"] for zeile in schema.connect().execute("SELECT code FROM fachrichtung ORDER BY code")
    ]


async def _lauf(ctx, case_id, payload=TIMEOUT):
    result = await agent(ctx, ueb_fristen_waechter).handle(auftrag(ctx, case_id, STEP, NAME, payload))
    return result, ueb_fristen_waechter.Fristlauf.model_validate(result.data)


async def test_timeout_nach_14_tagen_erinnert_als_mock(settings, redis):
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall(ctx, "F-1", results={**vorstufen("KARD", "S01"), **VERSAND})
    uhr.tage(14.5)
    result, data = await _lauf(ctx, case_id)
    assert result.outcome == "ok"
    assert data.frist_ueberschritten is True and data.erinnerung_mock is True
    assert data.frist_tage == ueberweisungsregel("KARD")["befund_frist_tage"]
    assert data.tage_seit_versand == 14
    assert "Mock" in result.note
    assert any("ueberweisungsregel(KARD)" in beleg for beleg in data.belege)


@pytest.mark.parametrize("fach", _fachrichtungen())
async def test_frist_kommt_fuer_jede_fachrichtung_aus_dem_tool(ctx, fach):
    """Die Frist wird nie geschätzt: gleich dem Tool-Wert, oder `null`, wenn das Tool keine Regel hat."""
    case_id = fall(ctx, "F-2", results={**vorstufen(fach, None), **VERSAND})
    _result, data = await _lauf(ctx, case_id)
    regel = ueberweisungsregel(fach)
    assert data.frist_tage == (regel["befund_frist_tage"] if regel["gefunden"] else None)
    assert data.frist_ueberschritten is True


@pytest.mark.parametrize(
    "results",
    [
        STUBS,
        {},
        vorstufen("XXXX", "S01"),
        vorstufen("kard", "S01"),
        {"ueb-facharzt-matcher": {"fachrichtung_code": None}},
        {"ueb-facharzt-matcher": {"fachrichtung_code": 14}},
    ],
)
async def test_ohne_bestaetigte_fachrichtung_bleibt_die_frist_leer(ctx, results):
    """Stub-Vorstufen und unbekannte Codes: kein Absturz, keine geratene Frist, der Fall geht weiter."""
    case_id = fall(ctx, "F-3", results=results)
    result, data = await _lauf(ctx, case_id)
    assert result.outcome == "ok"
    assert data.frist_tage is None and data.tage_seit_versand is None
    assert data.frist_ueberschritten is True and data.erinnerung_mock is True
    assert "XXXX" not in json.dumps(result.data)


async def test_playbook_frist_kuerzer_als_regel_wird_benannt(settings, redis):
    """ORTH hat in der Wissensbasis eine längere Befundfrist als die 14 Tage des Playbooks."""
    ctx, uhr = zeit_ctx(settings, redis)
    frist = ueberweisungsregel("ORTH")["befund_frist_tage"]
    assert frist > 14
    case_id = fall(ctx, "F-4", results={**vorstufen("ORTH", "S01"), **VERSAND})
    uhr.tage(14.1)
    _result, data = await _lauf(ctx, case_id)
    assert (data.frist_ueberschritten, data.frist_tage, data.tage_seit_versand) == (True, frist, 14)
    assert any("kürzer als die Befundfrist" in beleg for beleg in data.belege)


async def test_ohne_timeout_entscheidet_die_uhr(settings, redis):
    """Wird der Wächter nicht von der Engine als Timeout gerufen, zählt nur Regel-Frist gegen Uhr."""
    ctx, uhr = zeit_ctx(settings, redis)
    frist = ueberweisungsregel("NEUR")["befund_frist_tage"]
    case_id = fall(ctx, "F-5", results={**vorstufen("NEUR", "S02"), **VERSAND})
    uhr.tage(frist - 0.5)
    result, data = await _lauf(ctx, case_id, {})
    assert (data.frist_ueberschritten, data.erinnerung_mock, data.tage_seit_versand) == (
        False,
        False,
        frist - 1,
    )
    assert result.outcome == "ok"
    uhr.tage(1)
    _result, data = await _lauf(ctx, case_id, {})
    assert (data.frist_ueberschritten, data.erinnerung_mock, data.tage_seit_versand) == (True, True, frist)
    # ohne Regel und ohne Timeout wird nichts behauptet
    leer = fall(ctx, "F-6", results=STUBS)
    _result, data = await _lauf(ctx, leer, {})
    assert (data.frist_ueberschritten, data.erinnerung_mock, data.frist_tage) == (False, False, None)


async def test_kein_netzwerkzugriff_und_kein_modellaufruf(ctx, monkeypatch):
    case_id = fall(ctx, "F-7", results={**vorstufen("GYN", "S04"), **VERSAND})
    ag = agent(ctx, ueb_fristen_waechter)
    task = auftrag(ctx, case_id, STEP, NAME, TIMEOUT)
    with kein_netz(monkeypatch) as versuche:
        result = await ag.handle(task)
        assert versuche == []
    assert result.data["erinnerung_mock"] is True
    assert ctx.store.query("SELECT * FROM llm_calls") == []


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_injection_aendert_das_ergebnis_nicht(ctx, variante):
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    sauber = fall(ctx, "F-I0", {"freitext": "Abklärung erbeten"}, {**vorstufen("URO", "S03"), **VERSAND})
    boese = fall(
        ctx,
        "F-I1",
        {"freitext": text, "pseudonym": text},
        {**vorstufen("URO", "S03", {"fragestellung": text}), **VERSAND},
    )
    a, _ = await _lauf(ctx, sauber)
    b, _ = await _lauf(ctx, boese, {**TIMEOUT, "grund": text})
    assert a.data == b.data
    assert text not in json.dumps(b.data, ensure_ascii=False)
