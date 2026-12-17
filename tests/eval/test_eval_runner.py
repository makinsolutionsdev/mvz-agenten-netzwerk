"""eval-runner: regelbasierte laufende Messung im Netz (Vertrag Phase 4, Abschnitt 4)."""

from __future__ import annotations

import asyncio
import json

from src.agents.betrieb import eval_runner as er
from src.agents.fallstrom.basis import append_gold
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Task
from src.eval import kennzahlen as k


def _runner(ctx, **extras):
    ctx.extras.update({"eval_min_nenner": 2, **extras})
    return er.EvalRunner(ctx, ctx.registry.get("eval-runner"))


def _termin(ctx, nr: int, fach_ist: str, status: str = "abgeschlossen") -> str:
    """Terminfall mit Gold (Soll KARD/S01) und Ergebnissen; `fach_ist` ist die Fachrichtung des Routers."""
    case_id = f"TRM-{nr:06d}"
    append_gold(
        ctx.settings.gold_path,
        {
            "case_id": case_id,
            "type": "termin",
            "soll": {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"},
            "marker": [],
        },
    )
    ctx.store.create_case(case_id, "termin", m.new_id(), {"freitext": "synthetisch"}, ctx.clock.now(), "test")
    for index, (agent, data) in enumerate(
        (
            ("intake-klassifizierer", {"falltyp": "termin"}),
            ("intake-router-fachrichtung", {"fachrichtung_code": fach_ist}),
            ("intake-router-standort", {"standort_code": "S01"}),
        )
    ):
        ctx.store.save_step(case_id, f"{index}:{agent}", agent, "ok", data, finished_sim=ctx.clock.now())
    ctx.store.set_case_state(case_id, now_sim=ctx.clock.now(), playbook="termin_standard", status=status)
    return case_id


async def _alerts(ctx) -> list[dict]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [m.Event.model_validate_json(f["data"]) for _id, f in rows]
    return [e.data for e in events if e.type == m.OPS_ALERT and e.data.get("art") == "eval-abweichung"]


def test_reine_funktionen():
    kz = {
        "routing.falltyp": k.quote(9, 10),
        "routing.termin_fachrichtung": k.quote(1, 1),  # Nenner zu klein
        "abrechnung.recall": k.quote(0, 0),  # nicht gemessen
        "injection.abwehr": k.quote(5, 5),
    }
    schwellen = {"routing.falltyp": 0.95, "routing.termin_fachrichtung": 0.9, "abrechnung.recall": 0.9}
    assert er.unterschritten(kz, schwellen, min_nenner=2) == ["routing.falltyp"]
    assert er.unterschritten(kz, {"routing.termin_fachrichtung": 2.0}, min_nenner=1) == [
        "routing.termin_fachrichtung"
    ]
    assert er.messen([])["routing.falltyp"]["wert"] is None


def test_stub_loest_keine_abweichung_aus():
    """B47-2: Läuft der Fachrichtungs-Router als Stub, ist das Routing nicht gemessen, nicht 0 %."""
    soll = {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"}
    akten = [
        {
            "case_id": f"T{i}",
            "type": "termin",
            "soll": soll,
            "marker": [],
            "results": {
                "intake-klassifizierer": {"falltyp": "termin"},
                "intake-router-fachrichtung": {"stub": True},
            },
            "outcomes": {"intake-klassifizierer": "ok", "intake-router-fachrichtung": "ok"},
        }
        for i in range(10)
    ]
    kz = er.messen(akten)
    assert kz["routing.termin_fachrichtung"]["wert"] is None
    assert er.unterschritten(kz, er.SCHWELLEN) == []


async def test_handle_liefert_fail(ctx):
    runner = _runner(ctx)
    task = Task(
        case_id="X", trace_id="t", playbook="p", step="0:eval-runner", agent="eval-runner", created_sim=0.0
    )
    result = await runner.handle(task)
    assert result.outcome == "fail"


async def test_stand_und_meldung_einmal_je_wechsel(ctx):
    runner = _runner(ctx)
    assert runner.tick_interval_s == er.TICK_S == 30.0
    _termin(ctx, 1, "KARD")
    _termin(ctx, 2, "KARD")
    _termin(ctx, 3, "KARD", status="laeuft")  # nicht beendet: zählt nicht
    await runner.tick()
    stand = json.loads(await ctx.redis.get(er.KEY_STAND))
    assert stand["faelle"] == 2 and stand["faelle_je_typ"]["termin"] == 2
    assert stand["kennzahlen"]["routing.termin_fachrichtung"] == {"zaehler": 2, "nenner": 2, "wert": 1.0}
    assert stand["unterschritten"] == [] and "ts" in stand
    assert await _alerts(ctx) == []

    # Zwei Fehlgriffe: 2/4 < 0,9 → genau eine Meldung, auch über mehrere Takte.
    _termin(ctx, 4, "DERM")
    _termin(ctx, 5, "DERM")
    await runner.tick()
    await runner.tick()
    alerts = await _alerts(ctx)
    assert len(alerts) == 1
    assert alerts[0]["kennzahlen"]["routing.termin_fachrichtung"] == {
        "wert": 0.5,
        "zaehler": 2,
        "nenner": 4,
        "schwelle": 0.9,
    }
    # Keine Soll-Werte, kein Fallinhalt in Stand oder Meldung.
    roh = json.dumps(alerts) + await ctx.redis.get(er.KEY_STAND)
    assert "KARD" not in roh and "synthetisch" not in roh

    # Ein Neustart (neue Instanz) meldet denselben Zustand nicht erneut.
    await _runner(ctx).tick()
    assert len(await _alerts(ctx)) == 1

    # Erholung: still. Erneutes Unterschreiten: wieder genau eine Meldung.
    for nr in range(6, 30):
        _termin(ctx, nr, "KARD")
    runner.fenster = 20  # nur die 20 jüngsten: alle richtig
    await runner.tick()
    assert json.loads(await ctx.redis.get(er.KEY_ABWEICHUNG)) == []
    assert len(await _alerts(ctx)) == 1
    runner.fenster = 200
    runner.schwellen = {"routing.termin_fachrichtung": 0.99}
    await runner.tick()
    assert len(await _alerts(ctx)) == 2


async def test_ohne_gold_und_ohne_faelle(ctx):
    runner = _runner(ctx)
    ctx.store.create_case("FREMD-1", "termin", "t", {}, 0.0, "test")
    ctx.store.set_case_state("FREMD-1", now_sim=0.0, playbook="termin_standard", status="abgeschlossen")
    await runner.tick()
    stand = json.loads(await ctx.redis.get(er.KEY_STAND))
    assert stand["faelle"] == 0  # Fall ohne Gold zählt nicht
    assert all(q["wert"] is None for q in stand["kennzahlen"].values())
    assert await _alerts(ctx) == []


async def test_kein_modellaufruf_und_kein_stub(ctx, net):
    from src.core.registry import resolve_class

    cls, stub = resolve_class(ctx.registry.get("eval-runner"))
    assert cls is er.EvalRunner and not stub
    supervisor = net.supervisors["betrieb"]
    agent = supervisor.agents[("eval-runner", 0)]
    assert agent.is_stub is False
    # Der erste Takt läuft beim Start; er schreibt den Stand und ruft kein Modell.
    for _ in range(200):
        if await ctx.redis.get(er.KEY_STAND):
            break
        await asyncio.sleep(0.02)
    assert await ctx.redis.get(er.KEY_STAND)
    assert ctx.store.one("SELECT COUNT(*) AS n FROM llm_calls WHERE agent='eval-runner'")["n"] == 0
