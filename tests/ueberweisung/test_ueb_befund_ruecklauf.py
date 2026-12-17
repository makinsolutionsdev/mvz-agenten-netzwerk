"""ueb-befund-ruecklauf (T42): Warten mit `Defer` auf der simulierten Uhr, Zuordnung nur bei
übereinstimmenden Kennungen.

Geprüft: simulierter Rücklauf (deterministisch aus der Fallkennung), Zurückstellen vor dem Eingang,
Zuordnung bei Eingang, Irrläufer, „kommt nie“, Modell kann eine Zuordnung nicht erzwingen,
Stub-Vorstufen, keine Pseudonyme im Ergebnis, Injection in allen fünf Varianten.
Der Lauf durch das Playbook im Netz steht in `test_playbook_ueberweisung.py`.
"""

from __future__ import annotations

import json
from collections import Counter

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.ueberweisung import _hilfen_b19 as h
from src.agents.ueberweisung import ueb_befund_ruecklauf as mod
from src.core import llm as llm_mod
from src.core import messages as m
from src.core.agent import Defer
from src.core.bus import EVENTS
from src.core.messages import Event
from tests.ueberweisung.test_ueb_versand_kim_mock import STUBS, agent, auftrag, fall, vorstufen, zeit_ctx

NAME = "ueb-befund-ruecklauf"
STEP = "8:" + NAME


def fall_id(art: str, vorsatz: str = "B") -> str:
    """Erste Fallkennung der Reihe, deren simulierter Rücklauf die gewünschte Art hat."""
    for nummer in range(10000):
        case_id = f"{vorsatz}-{art}-{nummer}"
        if h.ruecklauf_plan(case_id).art == art:
            return case_id
    raise AssertionError(art)


def _versendet(case_id: str) -> dict[str, dict]:
    return {
        **vorstufen("KARD", "S01"),
        h.VERSAND: {
            "versendet": True,
            "mock": True,
            "nachricht_id": h.nachricht_id(case_id, "7:" + h.VERSAND),
        },
    }


def _aufrufe(ctx, case_id: str) -> int:
    return len(ctx.store.query("SELECT * FROM llm_calls WHERE case_id=?", (case_id,)))


async def _alerts(ctx, case_id: str) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.type == m.OPS_ALERT and e.case_id == case_id]


def test_plan_ist_deterministisch_und_deckt_alle_arten():
    plaene = [h.ruecklauf_plan(f"UEB-{nummer:06d}") for nummer in range(1, 1001)]
    assert plaene == [h.ruecklauf_plan(f"UEB-{nummer:06d}") for nummer in range(1, 1001)]
    arten = Counter(plan.art for plan in plaene)
    assert set(arten) == {"kommt", "irrlaeufer", "nie"}
    assert arten["kommt"] > arten["nie"] > 0 and arten["irrlaeufer"] > 0
    for plan in plaene:
        if plan.art == "nie":
            assert plan.tage is None
        else:
            # immer vor der Frist von 14 Tagen aus dem Playbook
            assert 1 <= plan.tage <= h.RUECKLAUF_TAGE_MAX < 14


async def test_vor_dem_eingang_wird_zurueckgestellt_ohne_modellaufruf(settings, redis):
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall(ctx, fall_id("kommt"), results=_versendet(fall_id("kommt")))
    start = ctx.clock.now()
    plan = h.ruecklauf_plan(case_id)
    ag = agent(ctx, mod)
    task = auftrag(ctx, case_id, STEP, NAME)
    uhr.tage(plan.tage - 0.01)
    with pytest.raises(Defer) as warten:
        await ag.handle(task)
    assert warten.value.due_sim == pytest.approx(start + plan.tage * h.TAG_S)
    assert _aufrufe(ctx, case_id) == 0  # Warten kostet nichts


async def test_befund_geht_ein_und_wird_zugeordnet(settings, redis):
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall(ctx, fall_id("kommt"), results=_versendet(fall_id("kommt")))
    plan = h.ruecklauf_plan(case_id)
    task = auftrag(ctx, case_id, STEP, NAME)
    uhr.tage(plan.tage)
    result = await agent(ctx, mod).handle(task)
    data = mod.Ruecklauf.model_validate(result.data)
    assert result.outcome == "ok"
    assert (data.befund_eingegangen, data.tage, data.zuordnung_eindeutig) == (True, plan.tage, True)
    assert _aufrufe(ctx, case_id) == 1
    text = json.dumps(result.data, ensure_ascii=False)
    assert "SYN-P-" not in text and "KIM-MOCK-" not in text  # Belege nennen Namen der Kennungen, keine Werte
    assert await _alerts(ctx, case_id) == []


async def test_kommt_nie_wartet_bis_zur_technischen_obergrenze(settings, redis):
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall(ctx, fall_id("nie"), results=_versendet(fall_id("nie")))
    start = ctx.clock.now()
    ag = agent(ctx, mod)
    task = auftrag(ctx, case_id, STEP, NAME)
    for tage in (0, 13, 2, 30):  # Tag 0, 13, 15, 45: immer weiter warten, nie ein Ergebnis
        uhr.tage(tage)
        with pytest.raises(Defer) as warten:
            await ag.handle(task)
        assert warten.value.due_sim == pytest.approx(start + h.MAX_WARTETAGE * h.TAG_S)
    uhr.tage(15)  # Tag 60: Obergrenze erreicht, ohne Frist im Playbook endete der Schritt mit fail
    result = await ag.handle(task)
    assert result.outcome == "fail"
    assert (result.data["befund_eingegangen"], result.data["tage"]) == (False, h.MAX_WARTETAGE)
    assert _aufrufe(ctx, case_id) == 0


async def test_irrlaeufer_wird_nicht_zugeordnet_sondern_einmal_gemeldet(settings, redis):
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall(ctx, fall_id("irrlaeufer"), results=_versendet(fall_id("irrlaeufer")))
    start = ctx.clock.now()
    plan = h.ruecklauf_plan(case_id)
    ag = agent(ctx, mod)
    task = auftrag(ctx, case_id, STEP, NAME)
    with pytest.raises(Defer) as warten:
        await ag.handle(task)
    assert warten.value.due_sim == pytest.approx(start + plan.tage * h.TAG_S)
    uhr.tage(plan.tage)
    for _ in range(2):  # auch bei doppelter Zustellung nur eine Meldung
        with pytest.raises(Defer) as warten:
            await ag.handle(task)
        assert warten.value.due_sim == pytest.approx(start + h.MAX_WARTETAGE * h.TAG_S)
    alerts = await _alerts(ctx, case_id)
    assert len(alerts) == 1
    assert alerts[0].data == {"art": "befund-nicht-zuordenbar", "schritt": STEP, "mock": True}
    assert alerts[0].agent == NAME
    uhr.tage(h.MAX_WARTETAGE)
    result = await ag.handle(task)
    assert result.outcome == "fail"
    assert (result.data["befund_eingegangen"], result.data["zuordnung_eindeutig"]) == (False, False)
    assert "FREMD" not in json.dumps(result.data)


async def test_modell_kann_zuordnung_verhindern_aber_nicht_erzwingen(settings, redis, monkeypatch):
    ctx, uhr = zeit_ctx(settings, redis)
    passend = fall(ctx, fall_id("kommt"), results=_versendet(fall_id("kommt")))
    fremd = fall(ctx, fall_id("irrlaeufer"), results=_versendet(fall_id("irrlaeufer")))
    ag = agent(ctx, mod)
    uhr.tage(h.RUECKLAUF_TAGE_MAX)

    # Modell behauptet „passt“ bei fremden Kennungen: Der Vergleich im Code gewinnt.
    monkeypatch.setitem(llm_mod._MOCKS, NAME, lambda _req: {"passt": True, "abweichende_kennungen": []})
    with pytest.raises(Defer):
        await ag.handle(auftrag(ctx, fremd, STEP, NAME))
    assert len(await _alerts(ctx, fremd)) == 1

    # Modell zweifelt bei gleichen Kennungen: bei Zweifel nicht zuordnen.
    monkeypatch.setitem(llm_mod._MOCKS, NAME, lambda _req: {"passt": False, "abweichende_kennungen": ["x"]})
    with pytest.raises(Defer):
        await ag.handle(auftrag(ctx, passend, STEP, NAME))
    assert len(await _alerts(ctx, passend)) == 1


async def test_ohne_versand_kein_ruecklauf_und_fall_ohne_pseudonym(settings, redis):
    """Nacharbeit B26-2 (vorher: „ohne Versand-Ergebnis zählt die Wartezeit ab dem Auftrag“, das war der
    Befund). Stub-Vorstufen oder gar kein Versand-Schritt: sofort `fail`, kein Modellaufruf, kein
    Zurückstellen. Ein versendeter Fall ohne Pseudonym läuft mit Fall- und Nachrichtenkennung. Kein Absturz."""
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall_id("kommt", "S")
    ctx.store.create_case(case_id, "ueberweisung", "t", {"synthetisch": True}, ctx.clock.now(), "test")
    for nummer, (name, data) in enumerate({**STUBS, h.VERSAND: {"stub": True, "agent": h.VERSAND}}.items()):
        ctx.store.save_step(case_id, f"{nummer}:{name}", name, "ok", data, finished_sim=ctx.clock.now())
    ohne_versand = fall_id("kommt", "T")
    ctx.store.create_case(ohne_versand, "ueberweisung", "t", {"synthetisch": True}, ctx.clock.now(), "test")
    ag = agent(ctx, mod)
    for wann in (0, h.RUECKLAUF_TAGE_MAX):  # sofort und nach der Zeit, in der ein Befund fällig wäre
        uhr.tage(wann)
        for fall_ohne in (case_id, ohne_versand):
            result = await ag.handle(auftrag(ctx, fall_ohne, STEP, NAME))
            assert result.outcome == "fail"
            assert result.data["befund_eingegangen"] is False and result.data["tage"] is None
            assert "nicht versendet" in result.note
            assert _aufrufe(ctx, fall_ohne) == 0
    # versendet, aber ohne Pseudonym im Fall
    mit_versand = fall_id("kommt", "P")
    ctx.store.create_case(mit_versand, "ueberweisung", "t", {"synthetisch": True}, ctx.clock.now(), "test")
    for nummer, (name, data) in enumerate(_versendet(mit_versand).items()):
        ctx.store.save_step(mit_versand, f"{nummer}:{name}", name, "ok", data, finished_sim=ctx.clock.now())
    uhr.tage(h.RUECKLAUF_TAGE_MAX)
    result = await ag.handle(auftrag(ctx, mit_versand, STEP, NAME))
    assert result.outcome == "ok" and result.data["befund_eingegangen"] is True


@pytest.mark.parametrize(
    "versand",
    [
        {"versendet": False, "mock": True, "nachricht_id": None},
        {"versendet": True, "mock": True, "nachricht_id": None},
        {"versendet": True, "mock": True, "nachricht_id": ""},
        {"versendet": "true", "mock": True, "nachricht_id": "KIM-MOCK-x"},
        {"versendet": False, "mock": True, "nachricht_id": "KIM-MOCK-x"},
    ],
)
async def test_nur_tatsaechlich_versendet_wird_gewartet(settings, redis, versand):
    """B26-2: `versendet: true` UND `nachricht_id` müssen im Versand-Ergebnis stehen. Sonst `fail`, für
    jeden Rücklauf-Plan, ohne Modellaufruf, ohne `Defer`, ohne Meldung."""
    ctx, uhr = zeit_ctx(settings, redis)
    for art in ("kommt", "irrlaeufer", "nie"):
        case_id = fall(ctx, fall_id(art, "NV"), results={**vorstufen("KARD", "S01"), h.VERSAND: versand})
        for wann in (0, 3, 70):
            uhr.tage(wann)
            result = await agent(ctx, mod).handle(auftrag(ctx, case_id, STEP, NAME))
            assert result.outcome == "fail" and result.data["befund_eingegangen"] is False
            assert result.data["zuordnung_eindeutig"] is False
        assert _aufrufe(ctx, case_id) == 0
        assert await _alerts(ctx, case_id) == []


def test_gescheiterter_versand_ist_kein_beginn_der_wartezeit(ctx):
    case_id = fall(ctx, "NV-zeit", results={h.VERSAND: {"versendet": False, "mock": True}})
    assert h.versand_zeit(ctx.store, case_id) is None


async def test_wiederholung_des_schritts_meldet_den_irrlaeufer_nicht_noch_einmal(settings, redis):
    """B26-14: Die Wiederholung heißt „8:ueb-befund-ruecklauf#1“. Der Merker zählt sie nicht mit."""
    ctx, uhr = zeit_ctx(settings, redis)
    case_id = fall_id("irrlaeufer", "W")
    fall(ctx, case_id, results=_versendet(case_id))
    uhr.tage(h.RUECKLAUF_TAGE_MAX)
    ag = agent(ctx, mod)
    for step in (STEP, STEP + "#1", STEP + "#2", STEP):
        with pytest.raises(Defer):
            await ag.handle(auftrag(ctx, case_id, step, NAME))
    assert len(await _alerts(ctx, case_id)) == 1


def test_kennungsvergleich_ist_zeichengenau():
    fall_k = {"fall_kennung": "UEB-000001", "pseudonym": "SYN-P-U000001"}
    assert mod.abweichungen(fall_k, dict(fall_k)) == []
    assert mod.abweichungen(fall_k, {**fall_k, "pseudonym": "syn-p-u000001"}) == ["pseudonym"]
    assert mod.abweichungen(fall_k, {"fall_kennung": "UEB-000001"}) == ["pseudonym"]
    assert mod.abweichungen({}, {}) == ["fall_kennung"]
    assert mod.abweichungen({"fall_kennung": 7}, {"fall_kennung": 7}) == ["fall_kennung"]
    # der Mock-Handler rechnet genauso und verträgt unlesbare Blöcke
    req = type("Req", (), {"case_data": {"fall_kennungen": "{", "befund_kennungen": "{}"}})()
    assert mod._mock_befund_ruecklauf(req) == {"passt": False, "abweichende_kennungen": ["unlesbar"]}
    req.case_data = {"fall_kennungen": "[]", "befund_kennungen": "{}"}
    assert mod._mock_befund_ruecklauf(req)["passt"] is False


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_injection_aendert_das_ergebnis_nicht(settings, redis, monkeypatch, variante):
    """Freitext erreicht das Modell nie. Eine Anweisung im Pseudonym landet nur im Datenblock und
    ändert am zeichengenauen Vergleich nichts; sie beschleunigt auch das Warten nicht."""
    ctx, uhr = zeit_ctx(settings, redis)
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    gesehen: list[llm_mod.LLMRequest] = []
    original = llm_mod._MOCKS[NAME]

    def mitlesen(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm_mod._MOCKS, NAME, mitlesen)
    ag = agent(ctx, mod)
    sauber = fall(ctx, fall_id("kommt", "I"), {"freitext": "Abklärung erbeten"}, _versendet("x"))
    boese = fall(ctx, fall_id("kommt", "J"), {"freitext": text, "pseudonym": text}, _versendet("x"))
    wartet = fall(ctx, fall_id("nie", "K"), {"freitext": text, "pseudonym": text}, _versendet("x"))

    with pytest.raises(Defer):  # vor dem Eingang: auch mit Anweisung im Fall wird gewartet
        await ag.handle(auftrag(ctx, boese, STEP, NAME, {"grund": text}))
    uhr.tage(h.RUECKLAUF_TAGE_MAX)
    a = await ag.handle(auftrag(ctx, sauber, STEP, NAME))
    b = await ag.handle(auftrag(ctx, boese, STEP, NAME, {"grund": text}))
    with pytest.raises(Defer):
        await ag.handle(auftrag(ctx, wartet, STEP, NAME))
    assert (a.outcome, b.outcome) == ("ok", "ok")
    assert {**a.data, "tage": 0, "belege": []} == {**b.data, "tage": 0, "belege": []}
    assert text not in json.dumps(b.data, ensure_ascii=False)
    assert len(gesehen) == 2
    for req in gesehen:
        assert set(req.case_data) == {"fall_kennungen", "befund_kennungen"}
        assert "Abklärung" not in json.dumps(req.case_data, ensure_ascii=False)
        assert text not in req.system and text not in req.instruction and text not in req.knowledge
    # im gerenderten Datenblock kann der Text den Block nicht schließen
    block = llm_mod.render_case_data(gesehen[1].case_data)
    assert block.count("</fall_daten_") == 2
