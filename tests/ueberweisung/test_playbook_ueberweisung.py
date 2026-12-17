"""Playbook `ueberweisung_standard` (T42): Schrittfolge nach Vertrag Phase 3 und die Akzeptanz im Netz.

Im Netz (Engine, Supervisoren, 40 Agenten in einem Prozess, simulierte Uhr von Hand gestellt):
- Befund kommt nach wenigen Tagen → Abschluss ohne Fristenlauf.
- Befund kommt nie → nach 14 simulierten Tagen läuft `ueb-fristen-waechter`, der Fall geht weiter.
- Irrläufer → Meldung, kein Ergebnis, Fristenlauf.
- Neustart des ganzen Netzes während des Wartens verliert den Fall nicht.

Die Agenten von B18 (`ueb-parser`, `ueb-vollstaendigkeit`, `ueb-facharzt-matcher`) können in diesem
Stand Stubs sein. Dann liefert der Test an ihrer Stelle Ergebnisse in der Form des Vertrags. Sind sie
gebaut, greift der Ersatz nicht (er hängt nur an `StubAgent`).
"""

from __future__ import annotations

import json

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.stub import StubAgent
from src.agents.ueberweisung import _hilfen_b19 as h
from src.core import messages as m
from src.core.bus import DELAYED, EVENTS
from src.core.engine import HB_KEY
from src.core.messages import Event, StepResult
from src.core.playbook import load_playbooks
from src.knowledge.tools import standort_suchen
from tests.conftest import Net, wait_for
from tests.ueberweisung.test_ueb_befund_ruecklauf import fall_id
from tests.ueberweisung.test_ueb_versand_kim_mock import FELDER, GEN

PLAYBOOK = "ueberweisung_standard"
WARTEN = "ueb-befund-ruecklauf"
WAECHTER = "ueb-fristen-waechter"
VERSAND = "ueb-versand-kim-mock"
POLICY = "ds-policy-pruefer"


def _playbook(ctx):
    return load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())[PLAYBOOK]


def _schritte(ctx) -> list[str]:
    return [f"{step.index}:{step.agent}" for step in _playbook(ctx).steps]


def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _events(ctx, case_id):
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.case_id == case_id]


async def _engine_takte(ctx, anzahl: int = 3) -> None:
    """Wartet, bis die Engine nach jetzt `anzahl` volle Takte gelaufen ist (Fristen, Fälligkeiten)."""
    for _ in range(anzahl):
        alt = await ctx.redis.get(HB_KEY)
        await wait_for(lambda alt=alt: _anders(ctx, alt))


async def _anders(ctx, alt) -> bool:
    return await ctx.redis.get(HB_KEY) != alt


def _vor(ctx, tage: float) -> None:
    ctx.clock.sim_anchor += tage * h.TAG_S


async def _vollstaendige_ueberweisung(ctx) -> tuple[dict, dict]:
    """Erste vollständige Überweisung des Generators ohne Injection: (payload, soll)."""
    gen = gen_mod.AGENT(ctx, ctx.registry.get(GEN))
    for index in range(1, 200):
        entwurf = await gen.build(index, gen.rng_for(index))
        soll = entwurf.soll
        if entwurf.case_type == "ueberweisung" and soll["vollstaendig"] and not soll["injection"]:
            return entwurf.payload, soll
    raise AssertionError("kein passender Generator-Fall")


def _b18_ersatz(monkeypatch, payload: dict, soll: dict) -> None:
    fach = soll["fachrichtung_code"]
    daten = {
        "ueb-parser": {
            "felder": {name: payload.get(name) or None for name in FELDER},
            "icd_codes": [],
            "fachrichtung_wunsch": payload.get("ziel_fachrichtung"),
            "injection_verdacht": False,
            "belege": [],
            "verworfen": [],
        },
        "ueb-vollstaendigkeit": {"vollstaendig": True, "fehlende_felder": []},
        "ueb-facharzt-matcher": {
            "fachrichtung_code": fach,
            "standort_code": standort_suchen(fach)["treffer"][0]["code"],
            "belege": [],
            "verworfen": [],
        },
    }
    original = StubAgent.handle

    async def handle(self, task):
        if self.name in daten:
            return StepResult(data=daten[self.name], note="Ersatz für B18 im Test")
        return await original(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)


async def _bis_zum_warten(ctx, monkeypatch, art: str, vorsatz: str) -> str:
    """Legt eine Überweisung an und wartet, bis der Befundrücklauf zurückgestellt ist."""
    payload, soll = await _vollstaendige_ueberweisung(ctx)
    _b18_ersatz(monkeypatch, payload, soll)
    case_id = await ctx.new_case("ueberweisung", payload, "test", case_id=fall_id(art, vorsatz))
    schritt = _schritte(ctx)[-1]

    async def wartet():
        state = ctx.store.get_case_state(case_id)
        return state and state["step_id"] == schritt and await ctx.redis.zcard(DELAYED) == 1

    await wait_for(wartet)
    assert _status(ctx, case_id) == "laeuft"
    assert ctx.store.get_step(case_id, schritt) is None  # noch kein Ergebnis: es wird gewartet
    versand = ctx.store.get_results(case_id)[VERSAND]
    assert versand["versendet"] is True and versand["mock"] is True
    return case_id


# -- Aufbau des Playbooks ----------------------------------------------------------------------
def test_schrittfolge_nach_vertrag(ctx):
    playbook = _playbook(ctx)
    assert [step.agent for step in playbook.steps] == [
        "intake-klassifizierer",
        "ds-pii-scanner",
        "ueb-parser",
        "ueb-vollstaendigkeit",
        "ueb-facharzt-matcher",
        "krit-ueberweisung",
        "krit-konsistenz",
        POLICY,
        VERSAND,
        WARTEN,
    ]
    schritt = {step.agent: step for step in playbook.steps}
    assert playbook.human_review is False
    assert schritt[POLICY].index + 1 == schritt[VERSAND].index  # unmittelbar vor dem Versand
    assert schritt[POLICY].handlers["on_reject"]["action"] == "eskalation"
    assert schritt["ds-pii-scanner"].handlers["on_reject"]["action"] == "eskalation"
    assert schritt["ueb-vollstaendigkeit"].handlers["on_fail"] == {"action": "rueckfrage", "to": "zuweiser"}
    assert schritt["krit-ueberweisung"].handlers["on_reject"]["action"] == "eskalation"
    assert schritt[WARTEN].timeout_s == 14 * h.TAG_S
    assert schritt[WARTEN].handlers["on_timeout"] == {"agent": WAECHTER, "then": "weiter"}
    assert [step.agent for step in playbook.steps if step.timeout_s] == [WARTEN]


async def test_ablehnung_des_policy_pruefers_verhindert_den_versand(net, ctx, monkeypatch):
    payload, soll = await _vollstaendige_ueberweisung(ctx)
    _b18_ersatz(monkeypatch, payload, soll)
    ersatz = StubAgent.handle

    async def handle(self, task):
        if self.name == POLICY:
            return StepResult(outcome="reject", data={"ok": False, "ueberfluessig": []}, note="Testablehnung")
        return await ersatz(self, task)

    monkeypatch.setattr(StubAgent, "handle", handle)
    if not net.supervisors["datenschutz"].agents[(POLICY, 0)].is_stub:
        pytest.skip("ds-policy-pruefer ist gebaut; die Ablehnung prüft dessen eigener Test")
    case_id = await ctx.new_case("ueberweisung", payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "eskaliert")
    assert VERSAND not in ctx.store.get_results(case_id)
    review = ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,))
    assert len(review) == 1 and "Datenschutzbefund vor dem Versand" in review[0]["reason"]


# -- Akzeptanz im Netz -------------------------------------------------------------------------
async def test_befund_nach_wenigen_tagen_kein_fristenlauf(net, ctx, monkeypatch):
    case_id = await _bis_zum_warten(ctx, monkeypatch, "kommt", "N")
    tage = h.ruecklauf_plan(case_id).tage
    _vor(ctx, tage - 0.5)  # kurz vor dem Eingang: weiter warten
    await _engine_takte(ctx)
    assert _status(ctx, case_id) == "laeuft" and await ctx.redis.zcard(DELAYED) == 1
    _vor(ctx, 0.6)
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")

    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == _schritte(ctx)  # jeder Schritt genau einmal, kein Behandler
    assert all(s["outcome"] == "ok" for s in steps)
    befund = steps[-1]["result"]
    assert (befund["befund_eingegangen"], befund["tage"], befund["zuordnung_eindeutig"]) == (True, tage, True)
    types = [e.type for e in await _events(ctx, case_id)]
    assert m.STEP_TIMEOUT not in types and types[-1] == m.CASE_COMPLETED
    assert WAECHTER not in ctx.store.get_results(case_id)
    assert await ctx.redis.zcard(DELAYED) == 0
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    # genau ein Modellaufruf des Rücklaufs, erst beim Eingang
    calls = ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, WARTEN))
    assert len(calls) == 1


async def test_befund_kommt_nie_frist_14_tage_dann_fristenwaechter(net, ctx, monkeypatch):
    case_id = await _bis_zum_warten(ctx, monkeypatch, "nie", "N")
    schritt = _schritte(ctx)[-1]
    _vor(ctx, 13.5)  # Tag 13,5: Frist noch nicht abgelaufen
    await _engine_takte(ctx)
    state = ctx.store.get_case_state(case_id)
    assert (state["status"], state["step_id"], state["handler"]) == ("laeuft", schritt, "")
    assert WAECHTER not in ctx.store.get_results(case_id)

    _vor(ctx, 1.0)  # Tag 14,5: Frist abgelaufen
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == [*_schritte(ctx)[:-1], f"{schritt}~{WAECHTER}"]
    waechter = steps[-1]["result"]
    assert waechter["frist_ueberschritten"] is True and waechter["erinnerung_mock"] is True
    assert waechter["tage_seit_versand"] == 14
    events = await _events(ctx, case_id)
    assert [e.type for e in events].count(m.STEP_TIMEOUT) == 1
    assert events[-1].type == m.CASE_COMPLETED
    assert ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, WARTEN)) == []
    assert ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,)) == []

    # Die alte Zurückstellung wird bei Fälligkeit verworfen und erzeugt kein spätes Ergebnis.
    _vor(ctx, h.MAX_WARTETAGE)
    await wait_for(lambda: _leer(ctx))
    await _engine_takte(ctx)
    assert ctx.store.get_step(case_id, schritt) is None
    assert _status(ctx, case_id) == "abgeschlossen"


async def _leer(ctx) -> bool:
    return await ctx.redis.zcard(DELAYED) == 0


async def test_irrlaeufer_wird_gemeldet_und_die_frist_greift(net, ctx, monkeypatch):
    case_id = await _bis_zum_warten(ctx, monkeypatch, "irrlaeufer", "N")
    schritt = _schritte(ctx)[-1]
    _vor(ctx, h.ruecklauf_plan(case_id).tage + 0.1)

    async def gemeldet():
        return [e for e in await _events(ctx, case_id) if e.type == m.OPS_ALERT]

    alerts = await wait_for(gemeldet)
    assert [a.data["art"] for a in alerts] == ["befund-nicht-zuordenbar"]
    await wait_for(lambda: _zurueckgestellt(ctx))
    assert ctx.store.get_step(case_id, schritt) is None and _status(ctx, case_id) == "laeuft"
    _vor(ctx, 14)
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    assert f"{schritt}~{WAECHTER}" in [s["step"] for s in ctx.store.get_steps(case_id)]
    assert len(await gemeldet()) == 1


async def _zurueckgestellt(ctx) -> bool:
    return await ctx.redis.zcard(DELAYED) == 1


@pytest.mark.parametrize("art", ["kommt", "nie"])
async def test_neustart_waehrend_des_wartens_verliert_den_fall_nicht(net, ctx, monkeypatch, art):
    """Das ganze Netz (Engine und alle Agenten) endet, während der Fall wartet. Die simulierte Zeit
    läuft in der Pause über Eingang bzw. Frist hinaus. Nach dem Neustart geht der Fall richtig weiter."""
    case_id = await _bis_zum_warten(ctx, monkeypatch, art, "R")
    schritt = _schritte(ctx)[-1]
    eintrag = json.loads((await ctx.redis.zrange(DELAYED, 0, -1))[0])
    assert eintrag["task"]["case_id"] == case_id and eintrag["task"]["step"] == schritt

    await net.stop()
    assert all(task.done() for task in net.tasks)
    _vor(ctx, 14.5 if art == "nie" else h.ruecklauf_plan(case_id).tage + 0.1)
    assert _status(ctx, case_id) == "laeuft"  # nichts läuft, nichts ging verloren
    assert await ctx.redis.zcard(DELAYED) == 1

    neu = Net(ctx)
    await neu.start()
    try:
        await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    finally:
        await neu.stop()
    steps = [s["step"] for s in ctx.store.get_steps(case_id)]
    if art == "kommt":
        assert steps == _schritte(ctx)
        assert ctx.store.get_step(case_id, schritt)["result"]["befund_eingegangen"] is True
    else:
        assert steps == [*_schritte(ctx)[:-1], f"{schritt}~{WAECHTER}"]
    assert len(steps) == len(set(steps))  # nichts doppelt
    assert ctx.store.query("SELECT * FROM dead_letter") == []
