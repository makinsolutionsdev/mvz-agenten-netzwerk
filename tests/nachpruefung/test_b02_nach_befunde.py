"""B02 Nachprüfung, Teil 3: neue Befunde (Folgefehler der Behebung). Wie bei den Originaltests von B02
behauptet jeder Test die ERWARTETE Eigenschaft; ein roter Test ist ein Befund (B02-N1 ...).
Stand bei Abgabe: alle Tests in dieser Datei sind rot (N6 nur mit echtem Redis, sonst übersprungen).
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import textwrap

import pytest
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError

from src.core import messages as m
from src.core.bus import DELAYED, EVENTS, agent_stream
from src.core.config import ROOT, load_settings
from src.core.engine import Engine
from src.core.limits import BudgetStopped, CircuitOpen, Limits
from src.core.llm import LLM, LLMOutputError, register_mock
from src.core.messages import Event
from src.core.playbook import load_playbooks
from src.core.registry import load_registry
from tests.conftest import make_ctx
from tests.test_llm import FakeClient, _resp, _tool
from tests.test_netzwerk import _engine, _events, _feed, _start, _status

AGENTS = load_registry(load_settings().registry_path).names()
SCHEMA = str(ROOT / "playbooks" / "schema.json")


def _pb(tmp_path, files):
    for name, body in files.items():
        (tmp_path / f"{name}.yaml").write_text(body)
    return load_playbooks(str(tmp_path), AGENTS, SCHEMA)


class Out(BaseModel):
    ok: bool


@register_mock("b02n")
def _mock(req):
    return {"ok": True}


def _call(llm, agent="b02n", model=Out):
    return llm.call(agent=agent, system="S", instruction="I", output_model=model, prompt_version="v1")


async def _freigeben(ctx, engine, case_id):
    await _feed(
        ctx, engine, case_id, "", type_=m.REVIEW_DECIDED, outcome=None, data={"entscheidung": "freigegeben"}
    )


# ---- N1: Freigabe-Queue kennt je Fall nur einen Eintrag, für immer ---------------------------------
N1 = (
    'name: b02n_review\nversion: 1\ntrigger: case.type == "b02n"\nhuman_review: true\nsteps:\n'
    "  - agent: ueb-parser\n  - agent: krit-ueberweisung\n    on_reject: {action: eskalation, grund: Kritiker widerspricht}\n"
    "  - agent: ueb-versand-kim-mock\n"
)


@pytest.mark.parametrize(
    "dashboard_entscheidet", [True, False], ids=["eintrag-entschieden", "eintrag-noch-offen"]
)
async def test_n1_freigabe_am_ende_nach_frueherer_eskalation(
    settings, redis, tmp_path, dashboard_entscheidet
):
    """Fall wird unterwegs eskaliert, ein Mensch gibt frei (B02-13: Ablauf geht weiter), am Ende verlangt
    das Playbook eine Freigabe. Erwartet: In der Freigabe-Queue steht ein OFFENER Eintrag mit dem Anlass
    'Freigabe laut Playbook'. human_review hat aber UNIQUE(case_id) und add_human_review ist INSERT OR IGNORE."""
    ctx, _, _ = _engine(settings, redis)
    engine = Engine(ctx, _pb(tmp_path, {"b02n_review": N1}))
    case_id = await ctx.new_case("b02n", {"synthetisch": True}, "test")
    await engine.process_event((await _events(ctx, case_id))[0])
    await _feed(ctx, engine, case_id, "0:ueb-parser")
    await _feed(ctx, engine, case_id, "1:krit-ueberweisung", outcome="reject")
    assert _status(ctx, case_id) == "eskaliert"
    if dashboard_entscheidet:
        assert ctx.store.decide_review(case_id, "freigegeben", "mensch") is True
    await _freigeben(ctx, engine, case_id)
    await _feed(ctx, engine, case_id, "2:ueb-versand-kim-mock")
    assert _status(ctx, case_id) == "wartet_auf_freigabe"
    rows = ctx.store.query("SELECT status, reason FROM human_review WHERE case_id=?", (case_id,))
    print("FREIGABE-QUEUE:", rows)
    offen = [r for r in rows if r["status"] == "offen" and "Freigabe laut Playbook" in r["reason"]]
    assert offen, f"Fall wartet auf Freigabe, aber die Queue zeigt dafür keinen offenen Eintrag: {rows}"


# ---- N2: 'freigegeben' auf eine Engine-Eskalation schließt den Fall ab oder verdeckt eine Ablehnung ----
async def test_n2a_freigabe_bei_fehlendem_playbook_schliesst_fall_ohne_restschritte_ab(settings, redis):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    engine2 = Engine(ctx, {})  # Neustart, Playbook wurde entfernt/umbenannt (Szenario B02-5)
    await _feed(ctx, engine2, case_id, "5:krit-ueberweisung")
    assert _status(ctx, case_id) == "eskaliert"
    await _freigeben(ctx, engine2, case_id)
    steps = [s["step"] for s in ctx.store.get_steps(case_id)]
    types = [e.type for e in await _events(ctx, case_id)]
    print(
        "STATUS",
        _status(ctx, case_id),
        "| gespeicherte Schritte:",
        steps,
        "| case.completed:",
        types.count(m.CASE_COMPLETED),
    )
    assert _status(ctx, case_id) != "abgeschlossen", (
        "Fall gilt als abgeschlossen, obwohl Versand (6) und Befundrücklauf (7) nie gelaufen sind"
    )


async def test_n2b_freigabe_eines_falls_ohne_zustand_schliesst_ihn_ohne_einen_schritt_ab(
    settings, redis, monkeypatch
):
    ctx, engine, _ = _engine(settings, redis)
    case_id = await ctx.new_case("ueberweisung", {"synthetisch": True}, "test")
    created = (await _events(ctx, case_id))[0]

    async def boom(event):
        raise TypeError("Programmfehler beim Anlegen")

    monkeypatch.setattr(engine, "_on_case_created", boom)
    await ctx.bus.ensure_group(EVENTS, "g:engine")
    await engine._consume("0-1", {"data": created.model_dump_json()})
    assert _status(ctx, case_id) == "eskaliert"
    await _freigeben(ctx, engine, case_id)
    dispatched = [e for e in await _events(ctx, case_id) if e.type == m.STEP_DISPATCHED]
    print("STATUS", _status(ctx, case_id), "| gestartete Schritte:", len(dispatched))
    assert not (_status(ctx, case_id) == "abgeschlossen" and not dispatched), (
        "Fall ist 'abgeschlossen', ohne dass ein einziger Schritt gelaufen ist"
    )


async def test_n2c_geaendertes_playbook_verdeckt_die_ablehnung_des_kritikers(settings, redis):
    """Fall läuft mit Playbook-Version 1, die Engine startet mit Version 2 neu. Der Kritiker lehnt ab.
    Erwartet: Der Mensch, der entscheidet, sieht die Ablehnung. Tatsächlich nennt der Eintrag nur
    'Playbook wurde geändert'; nach 'freigegeben' geht der Fall in den Versand."""
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 5)
    v2 = {
        name: type(pb)(**{**pb.__dict__, "version": pb.version + 1}) for name, pb in engine.playbooks.items()
    }
    engine2 = Engine(ctx, v2)
    await _feed(
        ctx, engine2, case_id, "5:krit-ueberweisung", outcome="reject", data={"note": "falsche Fachrichtung"}
    )
    review = ctx.store.query("SELECT reason FROM human_review WHERE case_id=?", (case_id,))[0]["reason"]
    await _freigeben(ctx, engine2, case_id)
    state = ctx.store.get_case_state(case_id)
    print("ANLASS:", review, "| danach:", state["status"], state["step_id"])
    assert any(wort in review for wort in ("reject", "Kritiker", "falsche Fachrichtung", "abgelehnt")), (
        f"Ablehnung des Kritikers taucht im Freigabe-Eintrag nicht auf; Fall steht jetzt bei {state['step_id']}"
    )


# ---- N3: vorübergehender Infrastrukturfehler: Ereignis bestätigt, Fall hängt für immer -----------------
async def test_n3_voruebergehender_redis_fehler_laesst_fall_haengen(settings, redis):
    """bus.publish scheitert zweimal (z. B. Redis kurz nicht erreichbar oder OOM bei XADD), alles andere
    geht. Erwartet: Das Ereignis bleibt unbestätigt (wird erneut zugestellt) ODER der Fall kommt weiter
    ODER er ist als eskaliert sichtbar. Nicht: bestätigt, Zustand alt, Folgeauftrag unterwegs."""
    ctx, engine, _ = _engine(settings, redis)
    case_id = await _start(ctx, engine, 2)  # wartet auf 2:ueb-parser
    await ctx.bus.ensure_group(EVENTS, "g:engine")
    case = ctx.store.get_case(case_id)
    event = Event(
        case_id=case_id,
        trace_id=case["trace_id"],
        playbook="ueberweisung_standard",
        step="2:ueb-parser",
        type=m.STEP_COMPLETED,
        outcome="ok",
    )
    orig = ctx.bus.publish
    fehler = {"n": 0}

    async def flaky(ev):
        if fehler["n"] < 2:
            fehler["n"] += 1
            raise RedisConnectionError("kurz weg")
        return await orig(ev)

    ctx.bus.publish = flaky
    acked = []
    orig_ack = ctx.bus.ack

    async def ack(stream, group, msg_id, delete=False):
        acked.append(msg_id)
        return await orig_ack(stream, group, msg_id, delete)

    ctx.bus.ack = ack
    try:
        await engine._consume("0-1", {"data": event.model_dump_json()})
    except RedisConnectionError:
        return  # Engine stirbt, Ereignis bleibt pending: in Ordnung
    ctx.bus.publish = orig
    # Der Folgeauftrag ist längst beim Agenten; sein Ergebnis trifft ein:
    await _feed(ctx, engine, case_id, "3:ueb-vollstaendigkeit")
    state = ctx.store.get_case_state(case_id)
    print(
        "bestätigt:",
        acked,
        "| Zustand:",
        state["status"],
        state["step_id"],
        "| Auftrag für Schritt 3 im Stream:",
        await redis.xlen(agent_stream("ueb-vollstaendigkeit")),
        "| Freigabe-Einträge:",
        ctx.store.query("SELECT status, reason FROM human_review WHERE case_id=?", (case_id,)),
    )
    assert not (acked and state["status"] == "laeuft" and state["step_id"] == "2:ueb-parser"), (
        "Ereignis bestätigt, Fall steht weiter auf Schritt 2 'laeuft' (ohne Frist) und ignoriert das Ergebnis von Schritt 3"
    )


# ---- N4: negativer Budgetzähler (Tageswechsel oder Redis-Verlust während eines Aufrufs) → Stopp --------
async def test_n4_aufruf_ueber_mitternacht_stoppt_das_budget_des_neuen_tages(settings, redis):
    """Reserviert wird auf dem Zähler von Tag D, abgerechnet (Differenz, negativ) auf dem von Tag D+1.
    Der neue Zähler wird negativ; spent() wertet das als unlesbar = ausgeschöpft."""
    tag = 86400.0 * 20000
    now = [tag - 1.0]  # 23:59:59 UTC
    limits = Limits(redis, 5.0, time_fn=lambda: now[0])
    ctx = make_ctx(settings, redis)

    @register_mock("b02n-mitternacht")
    async def _ueber_mitternacht(req):
        now[0] = tag + 1.0  # der Aufruf dauert 2 Sekunden
        return {"ok": True}

    llm = LLM(settings, ctx.store, limits)
    assert (await _call(llm, agent="b02n-mitternacht")).ok is True
    roh = await redis.get(limits.budget_key())
    level = await limits.budget_level()
    print("Zähler des neuen Tages:", roh, "| Stufe:", level)
    try:
        await _call(llm)
        naechster = "ok"
    except BudgetStopped as exc:
        naechster = f"BudgetStopped: {exc.reason}"
    ctx.store.close()
    assert level != "stopp" and naechster == "ok", (
        f"neuer Tag beginnt mit LLM-Stopp (Zähler {roh}); nächster Aufruf: {naechster}"
    )


async def test_n4_redis_verlust_waehrend_eines_aufrufs_stoppt_das_budget(settings, redis):
    ctx = make_ctx(settings, redis)

    @register_mock("b02n-flush")
    async def _flush(req):
        await redis.delete(ctx.limits.budget_key())  # Zähler geht verloren (Szenario A07), Aufruf läuft noch
        return {"ok": True}

    assert (await _call(ctx.llm, agent="b02n-flush")).ok is True
    roh = await redis.get(ctx.limits.budget_key())
    level = await ctx.limits.budget_level()
    ctx.store.close()
    assert level != "stopp", (
        f"Zähler {roh} ist negativ und gilt als ausgeschöpft: LLM-Stopp bis zum Tageswechsel"
    )


# ---- N5: Reservierung in Höhe von max_tokens: Stopp weit vor 100 %, kleine Budgets unbenutzbar -----------
async def test_n5_stopp_schon_unter_100_prozent(settings, redis):
    """Budget 5 USD, 94 % verbraucht: budget_level() sagt 'drossel', ein Aufruf (wenige Tokens) würde passen.
    Die Reservierung verlangt aber die Kosten von 16000 Ausgabe-Tokens (0,32 USD beim teuersten Satz)."""
    live = type(settings)(
        **{**settings.__dict__, "llm_mode": "live", "model_worker": "m", "daily_budget_usd": 5.0}
    )
    ctx = make_ctx(live, redis)

    async def kein_schlaf(_s):
        return None

    await ctx.limits.book(4.70)
    level = await ctx.limits.budget_level()
    client = FakeClient([_resp([_tool({"ok": True})])])
    try:
        await _call(LLM(live, ctx.store, ctx.limits, client=client, sleep=kein_schlaf))
        ergebnis = "ok"
    except BudgetStopped as exc:
        ergebnis = f"BudgetStopped: {exc.reason}"
    ctx.store.close()
    print("Stufe bei 94 %:", level, "| Aufruf:", ergebnis, "| Anfragen an die API:", len(client.requests))
    assert level == "drossel"
    assert ergebnis == "ok", f"bei 94 % (Stufe {level}) ist bereits Schluss: {ergebnis}"


async def test_n5_kleines_budget_laesst_keinen_einzigen_aufruf_zu(settings, redis):
    live = type(settings)(
        **{**settings.__dict__, "llm_mode": "live", "model_worker": "m", "daily_budget_usd": 0.25}
    )
    ctx = make_ctx(live, redis)
    client = FakeClient([_resp([_tool({"ok": True})])])
    try:
        await _call(LLM(live, ctx.store, ctx.limits, client=client))
        ergebnis = "ok"
    except BudgetStopped as exc:
        ergebnis = f"BudgetStopped: {exc.reason}"
    level, spent = await ctx.limits.budget_level(), await ctx.limits.spent()
    ctx.store.close()
    assert ergebnis == "ok", f"Budget 0,25 USD, ausgegeben {spent}, Stufe {level}, trotzdem: {ergebnis}"


# ---- N6: Reservierung überlebt einen hart beendeten Prozess (nur mit echtem Redis prüfbar) -------------
KIND = """
import asyncio, os, sys
from types import SimpleNamespace
from pydantic import BaseModel
from redis.asyncio import Redis
from src.core.config import load_settings
from src.core.limits import Limits
from src.core.llm import LLM
from src.core.store import Store

class Out(BaseModel):
    ok: bool

async def main():
    redis = Redis.from_url(os.environ["TEST_REDIS_URL"], decode_responses=True)
    s = load_settings(db_path=sys.argv[1], llm_mode="live", model_worker="m", daily_budget_usd=5.0)
    async def create(**kw):
        os._exit(9)  # Prozess stirbt mitten im API-Aufruf (kill -9, OOM, Stromausfall)
    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    await LLM(s, Store(s.db_path), Limits(redis, 5.0), client=client).call(
        agent="x", system="S", instruction="I", output_model=Out, prompt_version="v1")

asyncio.run(main())
"""


@pytest.mark.xfail(reason="B02-N6 ist offen (STAND.md): Reservierung überlebt harten Prozessabbruch", strict=False)
@pytest.mark.skipif(
    not os.environ.get("TEST_REDIS_URL"),
    reason="braucht echtes Redis (TEST_REDIS_URL): Kindprozess wird hart beendet",
)
async def test_n6_reservierung_bleibt_nach_hartem_prozessende_haengen(redis, tmp_path):
    proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", textwrap.dedent(KIND), str(tmp_path / "kind.db")],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(ROOT),
    )
    assert proc.returncode == 9, proc.stderr[-2000:]
    limits = Limits(redis, 5.0)
    spent = await limits.spent()
    print(
        f"nach hartem Ende: Zähler {spent:.4f} USD von 5.00; so viele solcher Abstürze bis zum LLM-Stopp: {int(5.0 // spent) if spent else 'nie'}"
    )
    assert spent == pytest.approx(0.0, abs=1e-9), (
        f"{spent:.4f} USD bleiben bis zum Tageswechsel reserviert, obwohl kein Aufruf abgerechnet wurde"
    )


# ---- N7: Mock nimmt Ausgabemodelle an, die der Live-Pfad ablehnt -----------------------------------------
class MitFreiemDict(BaseModel):
    ok: bool
    merkmale: dict[str, int] = {}


@register_mock("b02n-dict")
def _mock_dict(req):
    return {"ok": True, "merkmale": {"a": 1}}


async def test_n7_mock_und_live_behandeln_dasselbe_ausgabemodell_gleich(settings, redis):
    """strict_schema läuft nur im Live-Pfad (llm.py, _call_live). Ein Agent mit dict- oder Tupel-Feld im
    Ausgabemodell ist im Mock grün (ganze Suite, make mock) und scheitert live bei JEDEM Aufruf."""
    ctx = make_ctx(settings, redis)
    try:
        await _call(ctx.llm, agent="b02n-dict", model=MitFreiemDict)
        mock = "ok"
    except Exception as exc:  # noqa: BLE001
        mock = type(exc).__name__
    live_s = type(settings)(**{**settings.__dict__, "llm_mode": "live", "model_worker": "m"})
    client = FakeClient([_resp([_tool({"ok": True, "merkmale": {"a": 1}})])])
    try:
        await _call(LLM(live_s, ctx.store, ctx.limits, client=client), agent="b02n-dict", model=MitFreiemDict)
        live = "ok"
    except Exception as exc:  # noqa: BLE001
        live = type(exc).__name__
    rows = ctx.store.query("SELECT mode, status, error FROM llm_calls ORDER BY id")
    ctx.store.close()
    print("Mock:", mock, "| Live:", live, "|", rows)
    assert mock == live, f"Mock: {mock}, Live: {live}"


# ---- N8: ein unlesbarer Eintrag in bus:delayed legt Fristen und Lebenszeichen der Engine lahm -----------
@pytest.mark.parametrize(
    "eintrag",
    ["kein json", '{"id": "x", "task": {"case_id": "c"}}'],
    ids=["kein-json", "ungueltiger-auftrag"],
)
async def test_n8_unlesbarer_zurueckgestellter_eintrag_blockiert_die_fristen(settings, redis, eintrag):
    ctx, engine, clock_fn = _engine(settings, redis)
    case_id = await _start(ctx, engine, 7)  # 7:ueb-befund-ruecklauf mit 14 Tagen Frist
    await redis.zadd(DELAYED, {eintrag: 0})
    clock_fn.t += 15 * 86400
    fehler = []
    for _ in range(3):  # wie die Timer-Schleife: Fehler wird geloggt, nächster Versuch
        try:
            await engine.tick()
        except Exception as exc:  # noqa: BLE001
            fehler.append(type(exc).__name__)
    state = ctx.store.get_case_state(case_id)
    hb = await redis.get("hb:engine")
    print(
        "tick-Fehler:",
        fehler,
        "| Zustand:",
        state["step_id"],
        "| Lebenszeichen der Engine:",
        hb,
        "| delayed:",
        await redis.zcard(DELAYED),
    )
    assert state["agent"] == "ueb-fristen-waechter", (
        f"Frist wird nie behandelt, jeder tick() scheitert: {fehler}"
    )
    assert hb is not None


# ---- N9: halb offener Breaker: Probeaufruf endet ohne Erfolg/Fehler-Meldung → 30 s Sperre ---------------
async def test_n9_probeaufruf_mit_ungueltiger_ausgabe_sperrt_weitere_aufrufe(settings, redis):
    live = type(settings)(**{**settings.__dict__, "llm_mode": "live", "model_worker": "m"})
    ctx = make_ctx(live, redis)
    for _ in range(5):
        await ctx.limits.breaker_failure("m")
    await redis.delete("cb:m:open_until")  # Öffnungszeit ist um → halb offen
    client = FakeClient([_resp([], stop="refusal"), _resp([_tool({"ok": True})])])
    llm = LLM(live, ctx.store, ctx.limits, client=client)
    with pytest.raises(LLMOutputError):
        await _call(llm)  # Probeaufruf: Die API hat geantwortet, nur das Ergebnis war unbrauchbar
    try:
        await _call(llm)
        zweiter = "ok"
    except CircuitOpen as exc:
        zweiter = f"CircuitOpen: {exc.reason} (retry_after {exc.retry_after})"
    ttl = await redis.ttl("cb:m:probe")
    ctx.store.close()
    assert zweiter == "ok", f"{zweiter}; Sperre läuft noch {ttl} s, 'halb offen' bleibt bis zu 1 h bestehen"
