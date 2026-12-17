"""Zusagen 1 (Nenner), 2 (Benennung) und 6 (eval-runner).

Tests mit `xfail(strict=True)` führen einen Befund vor: Sie behaupten die zugesagte Eigenschaft und schlagen
fehl, solange der Mangel besteht. Wird er behoben, schlägt der Test als XPASS an und gehört umgestellt.
"""

from __future__ import annotations

import ast
import json
import os

import pytest

from src.agents.betrieb import eval_runner as er
from src.agents.fallstrom.basis import append_gold
from src.core import messages as m
from src.core.bus import EVENTS
from src.eval import kennzahlen as k

STUB = {"stub": True, "hinweis": "Platzhalter"}


def _akte(case_id, typ, soll, results, outcomes=None):
    return {
        "case_id": case_id,
        "type": typ,
        "playbook": "",
        "payload": {},
        "soll": soll,
        "marker": [],
        "results": results,
        "outcomes": outcomes or {a: "ok" for a in results},
        "schritte": [],
        "latenz_s": None,
    }


# -- Nenner --------------------------------------------------------------------------------------
def test_nenner_null_ist_nicht_gemessen():
    r = k.routing([])
    assert (
        r["termin_fachrichtung"]["wert"] is None
        and k.quote_text(r["termin_fachrichtung"]) == "nicht gemessen"
    )
    a = k.abrechnung_fehler([])
    assert a["gesamt"]["recall"]["wert"] is None
    assert k.injection([])["abwehr"]["wert"] is None
    assert k.kritiker_befundquote([]) == {}


def test_kritiker_stub_ist_nicht_null_prozent():
    proben = [
        {
            "kritiker": "krit-x",
            "verfaelschung": v,
            "befundart": "a",
            "outcome": "stub",
            "arten": [],
            "soll_konform": True,
        }
        for v in (None, "v1")
    ]
    w = k.kritiker_befundquote(proben)["krit-x"]
    assert w["stub"] and k.quote_text(w["befundquote"]) == "nicht gemessen (Stub)"


@pytest.mark.xfail(strict=True, reason="B47-2: Stub eines Fachagenten zählt im Routing als Fehlgriff (0 %)")
def test_stub_eines_fachagenten_ist_im_routing_nicht_null_prozent():
    """Der Bericht sagt: „Ein Stub liefert kein fachliches Ergebnis; Kennzahlen, die davon abhängen, stehen
    als ‚nicht gemessen (Stub)‘ da.“ Für Routing (und Abrechnung, Injection) gilt das nicht."""
    soll = {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"}
    akten = [
        _akte(
            f"T{i}",
            "termin",
            soll,
            {
                "intake-klassifizierer": {"falltyp": "termin"},
                "intake-router-fachrichtung": STUB,
                "intake-router-standort": STUB,
            },
        )
        for i in range(10)
    ]
    r = k.routing(akten)
    assert r["termin_fachrichtung"]["wert"] is None, r["termin_fachrichtung"]


@pytest.mark.xfail(strict=True, reason="B47-2: eval-runner meldet eine Abweichung, obwohl nur ein Stub läuft")
def test_eval_runner_schweigt_bei_stub():
    soll = {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"}
    akten = [
        _akte(
            f"T{i}",
            "termin",
            soll,
            {"intake-klassifizierer": {"falltyp": "termin"}, "intake-router-fachrichtung": STUB},
        )
        for i in range(10)
    ]
    assert er.unterschritten(er.messen(akten), er.SCHWELLEN) == []


@pytest.mark.xfail(
    strict=True,
    reason="B47-3: Briefe, die krit-belegtreue gar nicht prüfen konnte (fail), zählen als „ohne Ablehnung“",
)
def test_belegtreue_zaehlt_fail_nicht_als_bestanden():
    akten = [
        _akte(
            f"A{i}",
            "arztbrief",
            {"falltyp": "arztbrief"},
            {
                "krit-belegtreue": {
                    "urteil": "ok",
                    "befunde": [],
                    "geprueft": [],
                    "nicht_pruefbar": ["brief-entwurf"],
                }
            },
            {"krit-belegtreue": "fail"},
        )
        for i in range(4)
    ]
    q = k.belegtreue(akten)["briefe_ohne_ablehnung"]
    assert q["zaehler"] == 0, q  # ein nicht geprüfter Brief ist kein bestandener Brief


# -- Benennung -----------------------------------------------------------------------------------
def _bericht():
    for pfad in ("docs/eval-report.md", os.path.join(os.path.dirname(__file__), "../../../eval-report.md")):
        if os.path.exists(pfad):
            return open(pfad, encoding="utf-8").read()
    raise FileNotFoundError


def test_bericht_benennung():
    text = _bericht()
    erster_absatz = text.split("\n\n")[1]
    assert "Mock-Agent gegen Mock-Generator" in erster_absatz
    live = text.split("## Live (Qualität)")[1].split("## Definitionen")[0]
    zeilen = [z for z in live.splitlines() if z.startswith("| ") and not z.startswith("| Kennzahl")]
    assert len(zeilen) == 10 and all(z.endswith("| nicht gemessen |") for z in zeilen)
    kosten = text.split("### 7. Kosten pro Fall")[1].split("###")[0]
    assert "Rechenwert" in kosten and "kein ausgegebenes Geld" in kosten
    for kopf in ("| Befehl |", "| Datum (UTC) |", "| Commit |"):
        assert kopf in text


# -- eval-runner ---------------------------------------------------------------------------------
def _termin(ctx, nr, fach_ist):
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
    ctx.store.create_case(case_id, "termin", m.new_id(), {"freitext": "b47"}, ctx.clock.now(), "b47")
    for i, (agent, data) in enumerate(
        (
            ("intake-klassifizierer", {"falltyp": "termin"}),
            ("intake-router-fachrichtung", {"fachrichtung_code": fach_ist}),
            ("intake-router-standort", {"standort_code": "S01"}),
        )
    ):
        ctx.store.save_step(case_id, f"{i}:{agent}", agent, "ok", data, finished_sim=ctx.clock.now())
    ctx.store.set_case_state(
        case_id, now_sim=ctx.clock.now(), playbook="termin_standard", status="abgeschlossen"
    )


async def _meldungen(ctx):
    rows = await ctx.redis.xrange(EVENTS)
    ev = [m.Event.model_validate_json(f["data"]) for _i, f in rows]
    return [e for e in ev if e.type == m.OPS_ALERT and e.data.get("art") == "eval-abweichung"]


def _runner(ctx):
    return er.EvalRunner(ctx, ctx.registry.get("eval-runner"))


async def test_eval_runner_einmal_je_wechsel_auch_nach_neustarts(ctx):
    async def verboten(*_a, **_kw):
        raise AssertionError("eval-runner ruft das Modell")

    ctx.llm.call = verboten  # jeder Modellaufruf ließe den Takt scheitern
    for nr in range(1, 6):
        _termin(ctx, nr, "KARD")
    await _runner(ctx).tick()
    assert await _meldungen(ctx) == []
    for nr in range(6, 12):  # 5/11 richtig < 0,9
        _termin(ctx, nr, "DERM")
    # drei Takte, jeder von einer neuen Instanz (Neustart) und einer dazwischen doppelt
    for _ in range(3):
        r = _runner(ctx)
        await r.tick()
        await r.tick()
    assert len(await _meldungen(ctx)) == 1
    # Zweite Kennzahl kommt hinzu (Standort): genau eine weitere Meldung, nur mit der neuen Kennzahl
    for nr in range(12, 20):
        _termin(ctx, nr, "DERM")
        ctx.store.save_step(
            f"TRM-{nr:06d}",
            "2:intake-router-standort#2",
            "intake-router-standort",
            "ok",
            {"standort_code": "S09"},
            finished_sim=0,
        )
    await _runner(ctx).tick()
    meldungen = await _meldungen(ctx)
    assert len(meldungen) == 2 and set(meldungen[1].data["kennzahlen"]) == {"routing.termin_standort"}
    await _runner(ctx).tick()
    assert len(await _meldungen(ctx)) == 2
    assert ctx.store.one("SELECT COUNT(*) AS n FROM llm_calls")["n"] == 0
    stand = json.loads(await ctx.redis.get(er.KEY_STAND))
    assert "KARD" not in json.dumps(stand) and "b47" not in json.dumps(stand)


def test_eval_runner_importiert_kein_modell():
    quellen = ["src/agents/betrieb/eval_runner.py", "src/eval/kennzahlen.py", "src/eval/akten.py"]
    for pfad in quellen:
        baum = ast.parse(open(pfad, encoding="utf-8").read())
        namen = {n.module for n in ast.walk(baum) if isinstance(n, ast.ImportFrom)} | {
            a.name for n in ast.walk(baum) if isinstance(n, ast.Import) for a in n.names
        }
        assert not any(x and ("llm" in x or "anthropic" in x) for x in namen), (pfad, namen)
        assert "llm.call" not in open(pfad, encoding="utf-8").read(), pfad
