"""B02: Widerlegungsversuche Engine/Playbook. Jeder Test behauptet die VERSPROCHENE Eigenschaft;
ein roter Test ist ein Befund."""
from __future__ import annotations

import asyncio

import pytest

from src.core import messages as m
from src.core.bus import agent_stream
from src.core.config import ROOT, load_settings
from src.core.engine import Engine
from src.core.messages import Task
from src.core.playbook import PlaybookError, evaluate, load_playbooks, parse_expr
from src.core.registry import load_registry
from tests.test_netzwerk import UEB, _engine, _events, _feed, _start, _status

AGENTS = load_registry(load_settings().registry_path).names()
SCHEMA = str(ROOT / "playbooks" / "schema.json")


class Crash(Exception):
    pass


def _pb(tmp_path, files):
    for name, body in files.items():
        (tmp_path / f"{name}.yaml").write_text(body)
    return load_playbooks(str(tmp_path), AGENTS, SCHEMA)


# ---- 4: Absturz --------------------------------------------------------------------------
async def test_absturz_zwischen_angelegt_und_erstem_auftrag(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await ctx.new_case("ueberweisung", UEB, "test")
    ev = (await _events(ctx, case_id))[0]
    orig = ctx.bus.send_task

    async def boom(task):
        raise Crash

    ctx.bus.send_task = boom
    with pytest.raises(Crash):
        await engine.process_event(ev)  # Engine stirbt, Ereignis bleibt unbestätigt
    ctx.bus.send_task = orig
    await engine.process_event(ev)  # erneute Zustellung nach Neustart
    state = ctx.store.get_case_state(case_id)
    print("STATE", state["status"], repr(state["step_id"]), "tasks:", await redis.xlen(agent_stream("intake-klassifizierer")))
    assert state["status"] == "laeuft"


async def test_absturz_zwischen_eskaliert_und_freigabe_eintrag(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    orig = ctx.store.add_human_review

    def boom(*a, **k):
        raise Crash

    ctx.store.add_human_review = boom
    with pytest.raises(Crash):
        await _feed(ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject")
    ctx.store.add_human_review = orig
    await _feed(ctx, engine, case_id, "5:krit-ueberweisung", outcome="reject")  # erneute Zustellung
    reviews = ctx.store.query("SELECT * FROM human_review WHERE case_id=?", (case_id,))
    esc = [e for e in await _events(ctx, case_id) if e.type == m.CASE_ESCALATED]
    print("STATUS", _status(ctx, case_id), "reviews:", len(reviews), "case.escalated:", len(esc))
    assert len(reviews) == 1 and len(esc) == 1


# ---- 1/2: Ausdrücke ----------------------------------------------------------------------
BAD_EXPRS = ["case[[1]] == 1", "case[[]]", "results[case.liste] == 1", "not " * 1500 + "true"]


@pytest.mark.parametrize("expr", BAD_EXPRS, ids=["subscript-liste", "subscript-leer", "subscript-wert", "not-kette"])
def test_ausdruck_der_zur_laufzeit_abstuerzt_wird_beim_start_abgelehnt_oder_ist_harmlos(expr):
    try:
        parse_expr(expr)
    except PlaybookError:
        return  # beim Start abgelehnt: gut
    # Startprüfung bestanden -> dann darf die Auswertung nicht abstürzen
    try:
        evaluate(expr, {"type": "x", "liste": [1]}, {})
    except BaseException as exc:  # noqa: BLE001
        pytest.fail(f"besteht Startprüfung, stürzt zur Laufzeit ab: {type(exc).__name__}: {str(exc)[:80]}")


async def test_kaputter_ausdruck_toetet_engine_dauerhaft(settings, redis, tmp_path):
    ctx, _, _ = _engine(settings, redis)
    pbs = _pb(tmp_path, {"b02_expr": 'name: b02_expr\nversion: 1\ntrigger: case[[1]] == 1\nsteps:\n  - agent: ueb-parser\n'})
    await ctx.new_case("irgendwas", {"synthetisch": True}, "test")
    for runde in (1, 2):
        engine = Engine(ctx, pbs)
        task = asyncio.create_task(engine.run())
        done, _p = await asyncio.wait([task], timeout=1.0)
        if not done:
            engine.stop()
            await task
            return
        print(f"RUNDE {runde}: engine.run() beendet mit", repr(task.exception()))
    pytest.fail("engine.run() stirbt bei jedem Start erneut am selben Ereignis (Poison-Schleife)")


def test_mehrere_passende_playbooks(tmp_path):
    body = 'name: {n}\nversion: 1\ntrigger: case.type == "b02"\nsteps:\n  - agent: {a}\n'
    pbs = _pb(tmp_path, {"b_zweites": body.format(n="b_zweites", a="ueb-parser"), "a_erstes": body.format(n="a_erstes", a="ds-pii-scanner")})
    treffer = [p.name for p in pbs.values() if p.matches({"type": "b02"})]
    print("TREFFER", treffer)
    assert len(treffer) == 1, "zwei Playbooks passen auf denselben Fall, kein Startfehler, keine Meldung"


def test_timeout_null_mit_on_timeout(tmp_path):
    pbs = _pb(tmp_path, {"b02_t": 'name: b02_t\nversion: 1\ntrigger: case.type == "b02"\nsteps:\n  - agent: ueb-parser\n    timeout: 0s\n    on_timeout: {action: abbruch}\n'})
    print("timeout_s", pbs["b02_t"].steps[0].timeout_s)
    assert pbs["b02_t"].steps[0].timeout_s, "timeout 0s wird akzeptiert, on_timeout kann nie feuern (engine.py:263)"


# ---- 3/4: Zustandsmaschine ---------------------------------------------------------------
RACE = 'name: b02_race\nversion: 1\ntrigger: case.type == "b02"\nsteps:\n  - agent: ueb-parser\n    timeout: 1d\n  - agent: ueb-vollstaendigkeit\n'


async def test_timeout_feuert_waehrend_ergebnis_verarbeitet_wird(settings, redis, tmp_path):
    ctx, _, clock_fn = _engine(settings, redis)
    engine = Engine(ctx, _pb(tmp_path, {"b02_race": RACE}))
    case_id = await ctx.new_case("b02", {"synthetisch": True}, "test")
    await engine.process_event((await _events(ctx, case_id))[0])
    clock_fn.t += 2 * 86400  # Frist von Schritt 0 abgelaufen, Timer hat noch nicht getickt
    orig = ctx.bus.send_task
    fired = []

    async def send(task):  # Timer-Task läuft genau am await in _dispatch (engine.py:262)
        if not fired:
            fired.append(1)
            await engine.tick()
        return await orig(task)

    ctx.bus.send_task = send
    await _feed(ctx, engine, case_id, "0:ueb-parser")  # Ergebnis war rechtzeitig in der Verarbeitung
    state = ctx.store.get_case_state(case_id)
    reviews = ctx.store.query("SELECT status, reason FROM human_review WHERE case_id=?", (case_id,))
    types = [e.type for e in await _events(ctx, case_id)]
    print("STATE", state["status"], state["step_id"], "REVIEWS", reviews, "EVENTS", types)
    assert not (state["status"] == "laeuft" and reviews), "Fall läuft weiter UND steht als Eskalation in der Freigabe-Queue"


async def test_zurueckgestellter_auftrag_nach_abbruch(settings, redis):
    ctx, engine, clock_fn = _engine(settings, redis)
    case_id = await _start(ctx, engine, 7)
    case = ctx.store.get_case(case_id)
    task = Task(case_id=case_id, trace_id=case["trace_id"], playbook="ueberweisung_standard", step="7:ueb-befund-ruecklauf", agent="ueb-befund-ruecklauf")
    await ctx.bus.schedule(task, ctx.clock.now() + 86400)  # Agent hat Defer ausgelöst
    await _feed(ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "abbrechen"})
    assert _status(ctx, case_id) == "abgebrochen"
    stream = agent_stream("ueb-befund-ruecklauf")
    before = await redis.xlen(stream)
    clock_fn.t += 2 * 86400
    await engine.tick()
    after = await redis.xlen(stream)
    print("XLEN vorher/nachher", before, after, "delayed:", await redis.zcard("bus:delayed"))
    assert after == before, "Auftrag eines abgebrochenen Falls wird wieder zugestellt (Agent prüft Fallstatus nicht)"


async def test_ereignis_fuer_fall_dessen_playbook_fehlt(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    engine2 = Engine(ctx, {})  # Neustart, Playbook wurde entfernt/umbenannt
    await _feed(ctx, engine2, case_id, "5:krit-ueberweisung")
    print("STATUS", _status(ctx, case_id), "reviews", ctx.store.query("SELECT * FROM human_review"))
    assert _status(ctx, case_id) != "laeuft", "Fall bleibt still auf 'laeuft' hängen, keine Eskalation"


async def test_ereignis_fuer_fall_dessen_playbook_kuerzer_wurde(settings, redis, tmp_path):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    kurz = _pb(tmp_path, {"ueberweisung_standard": 'name: ueberweisung_standard\nversion: 2\ntrigger: case.type == "ueberweisung"\nsteps:\n  - agent: intake-klassifizierer\n  - agent: ds-pii-scanner\n'})
    engine2 = Engine(ctx, kurz)
    try:
        await _feed(ctx, engine2, case_id, "5:krit-ueberweisung")
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"process_event wirft {type(exc).__name__}: {exc} -> engine.run() stirbt, Ereignis bleibt pending")


async def test_wiederholen_nach_gespeichertem_fehlschlag(settings, redis):
    """Herleitung agent.py:313-318: vorhandenes Ergebnis wird nur erneut gemeldet."""
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 2)
    ctx.store.save_step(case_id, "2:ueb-parser", "ueb-parser", "fail", {}, finished_sim=0, note="kaputt")
    await _feed(ctx, engine, case_id, "2:ueb-parser", outcome="fail", data={"note": "kaputt"})
    assert _status(ctx, case_id) == "eskaliert"
    await _feed(ctx, engine, case_id, "", type_=m.ORCHESTRATOR_COMMAND, outcome=None, data={"command": "wiederholen"})
    state = ctx.store.get_case_state(case_id)
    print("nach wiederholen:", state["status"], state["step_id"], "gespeichertes Ergebnis:", ctx.store.get_step(case_id, "2:ueb-parser")["outcome"])
    # Der Agent findet das gespeicherte 'fail' und meldet es nur erneut -> wieder Eskalation, nie Neuausführung.
    assert ctx.store.get_step(case_id, "2:ueb-parser") is None, "gespeichertes Ergebnis bleibt; 'wiederholen' kann den Schritt nie neu ausführen"
