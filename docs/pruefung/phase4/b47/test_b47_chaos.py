"""Zusagen 4 und 5: Der Chaos-Test kann scheitern; die Einspeisepause verdeckt keinen Stillstand.

Teil A: gebaute Zustände gegen die reinen Prüfungen (`src/chaos/pruefungen.py`).
Teil B: eigene Kurzläufe mit `fuehre_aus` gegen die `net`-Fixture (Sekunden statt Minuten):
  - ein Agent, der nach dem kill nicht zurückkommt (Neustart verweigert),
  - die Sabotage `verlust` mit eigenem Seed, dazu derselbe Plan ohne Sabotage als Gegenprobe.
Tests mit `xfail(strict=True)` führen einen Befund vor (die zugesagte Eigenschaft fehlt).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
import shutil
import time
import types

import pytest

from src.agents.betrieb.orchestrator_runbooks import RUNBOOK_DIR
from src.chaos import bericht
from src.chaos.ablauf import Plan, Stoerer, fuehre_aus, plane
from src.chaos.pruefungen import pruefe_fortschritt, pruefe_verlust, zustandsmarken
from src.chaos.vorbedingung import warte_auf_netz
from src.core.agent import INTAKE_PAUSE_KEY
from src.core.messages import Task

INTAKE = "intake-klassifizierer"
SCHRITT = f"0:{INTAKE}"


@pytest.fixture
def settings(settings):
    return dataclasses.replace(settings, cases_per_hour=5400.0)


@pytest.fixture
def ctx(ctx, tmp_path):
    kopie = tmp_path / "runbooks"
    shutil.copytree(RUNBOOK_DIR, kopie)
    for datei in kopie.glob("*.md"):
        text = re.sub(r"(pause_sekunden(?:_max)?): \d+", r"\1: 4", datei.read_text(encoding="utf-8"))
        datei.write_text(text, encoding="utf-8")
    ctx.extras["runbook_dir"] = str(kopie)
    return ctx


def _fall(ctx, case_id, status="laeuft", step=SCHRITT, agent=INTAKE):
    ctx.store.create_case(case_id, "termin", f"t-{case_id}", {"synthetisch": True}, 0.0, "b47")
    if status is not None:
        ctx.store.set_case_state(
            case_id,
            now_sim=0.0,
            playbook="termin_standard",
            status=status,
            step_index=0,
            step_id=step,
            agent=agent,
        )


# -- Teil A: gebaute Zustände ------------------------------------------------------------------
@pytest.mark.xfail(strict=True, reason="B47-4: überfälliger zurückgestellter Auftrag zählt als „wartet“")
async def test_ueberfaelliger_zurueckgestellter_auftrag_ist_kein_warten(ctx):
    """Ein Auftrag in `bus:delayed`, dessen Fälligkeit (simulierte Zeit) längst vorbei ist, wird nie mehr
    freigegeben, wenn die Freigabe ausfällt. Prüfung 2 und 4 zählen ihn trotzdem als erklärte Wartezeit."""
    _fall(ctx, "B47-UEBERF", step="5:ueb-befund-ruecklauf", agent="ueb-befund-ruecklauf")
    task = Task(
        case_id="B47-UEBERF",
        trace_id="t",
        playbook="ueberweisung_standard",
        step="5:ueb-befund-ruecklauf",
        agent="ueb-befund-ruecklauf",
    )
    await ctx.bus.schedule(task, due_sim=ctx.clock.now() - 30 * 86400)  # seit 30 simulierten Tagen fällig
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    p2 = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    _fall(ctx, "B47-NEU", status="abgeschlossen")  # damit nur der stehende Fall zählt
    ctx.store._exec("UPDATE cases SET created_real=? WHERE case_id='B47-NEU'", (t_ende + 1,))
    p4 = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende)
    print("B47-CHAOS ueberfaellig:", p2.zahlen, p4.zahlen)
    assert not (p2.bestanden and p4.bestanden), "überfälliger Auftrag gilt als Warten auf simulierte Zeit"


@pytest.mark.xfail(
    strict=True, reason="B47-5: Fall ohne Zustand am Störungsende, danach dauerhaft „angelegt“"
)
async def test_fall_der_nach_dem_stoerungsende_in_angelegt_haengen_bleibt(ctx):
    _fall(ctx, "B47-ANG", status=None)
    vorher = zustandsmarken(ctx.store)  # am Ende der Störungen noch ohne Zustand
    ctx.store.set_case_state("B47-ANG", now_sim=0.0, playbook="termin_standard", status="angelegt")
    t_ende = time.time() - 1
    _fall(ctx, "B47-NEU", status="abgeschlossen")
    erste = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende)
    zweite = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende, frueher=set(erste.merkmale)
    )
    p2 = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, schonfrist_s=0)
    print("B47-CHAOS angelegt:", zweite.zahlen, p2.zahlen)
    assert not (zweite.bestanden and p2.bestanden), "Fall steht dauerhaft in angelegt und fällt nicht auf"


async def test_einspeisepause_verdeckt_keinen_stehenden_fall(ctx):
    _fall(ctx, "B47-STEHT")
    vorher = zustandsmarken(ctx.store)
    await asyncio.sleep(0.01)
    t_ende = time.time()  # B47-STEHT liegt vor dem Ende der Störungen
    await ctx.redis.set(INTAKE_PAUSE_KEY, time.time() + 60)
    _fall(ctx, "B47-NACH-PAUSE", status="abgeschlossen")
    ctx.store._exec("UPDATE cases SET created_real=? WHERE case_id='B47-NACH-PAUSE'", (time.time() + 61,))
    pause_ende = time.time() + 60
    p4 = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, pause_ende=pause_ende)
    assert not p4.bestanden and any(b.startswith("B47-STEHT") for b in p4.befunde)
    assert float(await ctx.redis.get(INTAKE_PAUSE_KEY)) > time.time()  # nur gelesen


@pytest.mark.xfail(
    strict=True,
    reason="B47-6: nach dem Störungsende angelegte Fälle werden einzeln nicht auf Fortschritt geprüft",
)
async def test_neue_faelle_eines_typs_stehen_alle(ctx):
    """Nach dem Ende der Störungen bleiben alle neuen Terminfälle dauerhaft auf einem Schritt stehen (Auftrag
    im Stream, niemand holt ihn ab). Ein einziger neuer Abrechnungsfall erreicht die Freigabe. Prüfung 2
    sieht einen Auftrag, Prüfung 4 sieht „ein neuer Fall regulär beendet“ – beide bestehen."""
    t_ende = time.time() - 120
    vorher = zustandsmarken(ctx.store)
    for i in range(9):
        cid = f"B47-TRM-{i}"
        _fall(ctx, cid, step="2:intake-router-standort", agent="intake-router-standort")
        task = Task(
            case_id=cid,
            trace_id="t",
            playbook="termin_standard",
            step="2:intake-router-standort",
            agent="intake-router-standort",
        )
        await ctx.bus.send_task(task)
    _fall(ctx, "B47-ABR", status="wartet_auf_freigabe")
    ctx.store._exec(
        "UPDATE case_state SET updated_real=?", (t_ende + 1,)
    )  # seit fast zwei Minuten unverändert
    erste = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende)
    p4 = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende, frueher=set(erste.merkmale)
    )
    p2 = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    print("B47-CHAOS neue_stehen:", p4.zahlen, p2.zahlen)
    assert not (p2.bestanden and p4.bestanden), "9 von 10 neuen Fällen stehen, trotzdem bestanden"


def test_chaos_code_schreibt_die_pause_nie():
    for pfad in (
        "src/chaos/ablauf.py",
        "src/chaos/pruefungen.py",
        "src/chaos/__main__.py",
        "src/chaos/bericht.py",
    ):
        text = open(pfad, encoding="utf-8").read()
        for zeile in text.splitlines():
            if "INTAKE_PAUSE_KEY" in zeile:
                assert not re.search(r"\.(set|delete|expire|getdel|incr\w*)\(", zeile), (pfad, zeile)


# -- Teil B: Kurzläufe gegen das Netz ------------------------------------------------------------
class OhneCrash(Stoerer):
    """kill und 429 wie im echten Lauf; crash tut hier nichts (nicht Gegenstand dieser Läufe)."""

    async def crash(self, gruppe: str) -> None:
        return None


async def _bereit(ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 10000.0
    ok, grund = await warte_auf_netz(ctx, max_s=20.0)
    assert ok, grund


async def test_kurzlauf_agent_kommt_nicht_zurueck(net, ctx):
    await _bereit(ctx)
    opfer = "intake-router-standort"
    sup = net.supervisors[ctx.registry.get(opfer).group]
    original = sup.restart

    async def verweigert(self, name, replica=0, reason=""):
        if name == opfer:
            return None  # Neustart bleibt aus: der Agent kommt nicht zurück
        return await original(name, replica, reason)

    sup.restart = types.MethodType(verweigert, sup)
    plan = Plan(seed=4747, dauer_s=6.0, kills=[(1.0, opfer)], crash=(3.0, "betrieb"), rate_429=(0.5, 0.5))
    lauf = await fuehre_aus(ctx, plan, stoerer=OhneCrash(ctx.redis), settle_max_s=12.0, log=lambda *_: None)
    p1, p2, p3, p4 = lauf.pruefungen
    print("B47-CHAOS nicht_zurueck:", {p.nr: (p.bestanden, p.befunde[:3]) for p in lauf.pruefungen})
    print("B47-CHAOS nicht_zurueck p4:", p4.zahlen, "p2:", p2.zahlen)
    assert not lauf.bestanden
    assert not p1.bestanden and any(b.startswith(opfer) for b in p1.befunde)
    # Prüfung 4 sieht die Terminfälle, die sich nach dem Ende der Störungen vor dem fehlenden Agenten
    # stauen, nicht als Stillstand (siehe test_neue_faelle_eines_typs_stehen_alle): Erkannt wird der Fehler
    # hier allein durch Prüfung 1.
    assert any("kein-neustart-beobachtet" == e["art"] for e in lauf.zeitleiste)
    daten = bericht.als_dict(
        lauf,
        {
            "chaos_minutes": 0.1,
            "chaos_seed": 4747,
            "seed_aus_uhrzeit": False,
            "chaos_settle_s": 12.0,
            "chaos_sabotage": "",
        },
        "b47",
    )
    assert daten["rueckgabewert"] == 1


async def test_kurzlauf_sabotage_verlust_eigener_seed(net, ctx):
    await _bereit(ctx)
    plan = plane(4711, 3.0, ctx.registry)
    lauf = await fuehre_aus(
        ctx,
        plan,
        stoerer=OhneCrash(ctx.redis),
        settle_max_s=6.0,
        sabotage="verlust",
        sabotage_max_s=20.0,
        log=lambda *_: None,
    )
    print("B47-CHAOS sabotage:", lauf.sabotage, {p.nr: (p.bestanden, p.befunde[:2]) for p in lauf.pruefungen})
    assert lauf.sabotage["ausgefuehrt"], lauf.sabotage
    p1, p2, p3, p4 = lauf.pruefungen
    fall = lauf.sabotage["case_id"]
    assert not lauf.bestanden
    assert not p2.bestanden and [b.split(":")[0] for b in p2.befunde] == [fall]
    assert not p4.bestanden and any(b.startswith(fall) for b in p4.befunde)


async def test_kurzlauf_gegenprobe_ohne_sabotage_besteht(net, ctx):
    """Derselbe Plan ohne Sabotage besteht: Das Scheitern oben kommt von der Sabotage, nicht vom Plan."""
    await _bereit(ctx)
    plan = plane(4711, 3.0, ctx.registry)
    lauf = await fuehre_aus(ctx, plan, stoerer=OhneCrash(ctx.redis), settle_max_s=20.0, log=lambda *_: None)
    print("B47-CHAOS gegenprobe:", {p.nr: (p.bestanden, p.befunde[:2], p.zahlen) for p in lauf.pruefungen})
    assert lauf.bestanden, {p.nr: p.befunde[:3] for p in lauf.pruefungen}
    print("B47-CHAOS gegenprobe beruhigung:", json.dumps(lauf.beruhigung))
    b = lauf.betrieb
    print(
        "B47-CHAOS gegenprobe neustarts:",
        {
            k: b[k]
            for k in (
                "kills_gesendet",
                "kills_mit_beobachtetem_neustart",
                "neustarts_ereignis_agent_restarted",
                "neustarts_vom_watchdog_angeordnet",
            )
        },
    )
    await asyncio.sleep(0)


@pytest.mark.xfail(
    strict=True, reason="B47-7: „Beginn der Störungen“ ist die Zeit des ersten Zeitleisten-Eintrags"
)
def test_bericht_beginn_ist_der_beginn_des_laufs():
    from src.chaos.ablauf import Lauf

    t0 = 1_800_000_000.0
    plan = Plan(seed=1, dauer_s=60.0, kills=[], crash=(30.0, "betrieb"), rate_429=(0.0, 1.0))
    lauf = Lauf(plan=plan, beginn=t0, ende_stoerungen=t0 + 60, ende=t0 + 70)
    lauf.eintrag("kill", "x", ts=t0 + 36.7)  # erster Eintrag erst 36,7 s nach Beginn
    daten = bericht.als_dict(
        lauf,
        {
            "chaos_minutes": 1,
            "chaos_seed": 1,
            "seed_aus_uhrzeit": False,
            "chaos_settle_s": 10,
            "chaos_sabotage": "",
        },
        "b47",
    )
    assert daten["beginn"].startswith("2027-01-15T08:00:00"), daten["beginn"]
