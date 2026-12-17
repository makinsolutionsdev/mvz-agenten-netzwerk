"""NP-Betrieb / Kern `runner.py`: B09-11 (`_cancel` ruft `agent.stop()` vor dem Aufgeben).

In der Suite gibt es dafür keinen Test. Hier: Läuft nach dem Aufgeben wirklich kein zweiter Agent
weiter? Was geschieht, solange die alte Instanz noch hängt? Was, wenn `stop()` wirft?
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.agents.betrieb.watchdog import OPS_WATCHDOG, Watchdog
from src.core.agent import hb_key
from src.core.bus import agent_stream, group_name
from src.core.messages import Task
from src.core.registry import resolve_class
from src.core.runner import Supervisor, control_key
from tests.conftest import wait_for

from .hilfen_np import np_befund

OPFER = "krit-ueberweisung"
GRUPPE = "kritiker"
UEB = {"synthetisch": True, "freitext": "Abklärung erbeten", "ziel_fachrichtung": "Kardiologie"}


def _task(case_id: str) -> Task:
    return Task(case_id=case_id, trace_id="t1", playbook="pb", step="2:krit-ueberweisung", agent=OPFER)


@pytest.fixture
async def lage(ctx, monkeypatch):
    """Supervisor der Gruppe kritiker. Die ERSTE Instanz von krit-ueberweisung hängt in `handle` und
    schluckt jeden Abbruch, bis der Test sie freigibt. Spätere Instanzen arbeiten normal.

    Gepatcht wird die echte Klasse des Opfers (kein Stub mehr). Ohne Vorergebnisse endet ihr Schritt
    fachlich mit `fail` (nichts prüfbar); auch das ist ein gespeicherter Schritt, wie zuvor beim Stub."""
    ctx.extras["cancel_grace_s"] = 0.2
    cls, ist_stub = resolve_class(ctx.registry.get(OPFER))
    assert not ist_stub
    original = cls.handle
    state = {
        "haengt": asyncio.Event(),
        "frei": asyncio.Event(),
        "erste": None,
        "abbrueche": 0,
        "handle": [],  # (id der Instanz, case_id)
        "vorab": [],
    }

    async def handle(self, task):
        if self.name == OPFER:
            if state["erste"] is None:
                state["erste"] = self
            state["handle"].append((id(self), task.case_id))
            if self is state["erste"] and not state["frei"].is_set():
                state["haengt"].set()
                while not state["frei"].is_set():
                    try:
                        await asyncio.sleep(0.02)
                    except asyncio.CancelledError:
                        state["abbrueche"] += 1
        return await original(self, task)

    monkeypatch.setattr(cls, "handle", handle)
    for case in ("c1", "c2", "c3", "c4"):
        ctx.store.create_case(case, "ueberweisung", "t1", UEB, 0.0, "test")
    await ctx.bus.ensure_group(agent_stream(OPFER), group_name(OPFER))
    sup = Supervisor(ctx, GRUPPE)
    state["sup"] = sup
    state["lauf"] = None

    async def start(vorab_zugestellt: int = 0):
        """Startet den Supervisor. `vorab_zugestellt`: so viele Aufträge stehen schon in der
        Pending-Liste des Consumers (wie nach einem früheren Absturz)."""
        await ctx.bus.send_task(_task("c1"))
        for i in range(1, vorab_zugestellt):
            await ctx.bus.send_task(_task(f"c{i + 1}"))
        if vorab_zugestellt:
            await ctx.bus.read_new(
                agent_stream(OPFER), group_name(OPFER), f"{OPFER}-0", count=vorab_zugestellt, block_ms=1
            )
        state["lauf"] = asyncio.create_task(sup.run())
        await asyncio.wait_for(state["haengt"].wait(), 5)

    state["start"] = start
    yield state
    state["frei"].set()
    sup.stop()
    if state["lauf"] is not None:
        _done, pending = await asyncio.wait([state["lauf"]], timeout=5)
        for t in pending:
            t.cancel()
        await asyncio.gather(state["lauf"], return_exceptions=True)


# ================================ B09-11: die alte Instanz endet ====================================
async def test_b09_11_alte_instanz_endet_nach_ihrem_schritt_und_liest_nicht_weiter(lage, ctx):
    sup = lage["sup"]
    await lage["start"]()
    alt = sup.agents[(OPFER, 0)]
    await sup.restart(OPFER, reason="NP09")
    neu = sup.agents[(OPFER, 0)]
    assert neu is not alt and lage["abbrueche"] >= 1 and len(sup.abandoned) == 1
    zombie = sup.abandoned[0]
    assert alt._stop.is_set() and not neu._stop.is_set()
    await wait_for(lambda: ctx.store.get_step("c1", "2:krit-ueberweisung") is not None)  # die neue erledigt c1
    lage["frei"].set()
    await wait_for(zombie.done, max_s=3)
    assert alt.status == "gestoppt"
    # Neue Aufträge gehen nur noch an die neue Instanz.
    for case in ("c2", "c3", "c4"):
        await ctx.bus.send_task(_task(case))
    await wait_for(lambda: all(ctx.store.get_step(c, "2:krit-ueberweisung") for c in ("c2", "c3", "c4")))
    assert {c for i, c in lage["handle"] if i == id(alt)} == {"c1"}
    assert {c for i, c in lage["handle"] if i == id(neu)} == {"c1", "c2", "c3", "c4"}
    rows = ctx.store.query("SELECT case_id, COUNT(*) AS n FROM steps GROUP BY case_id")
    assert {r["case_id"]: r["n"] for r in rows} == {"c1": 1, "c2": 1, "c3": 1, "c4": 1}
    assert ctx.store.query("SELECT 1 FROM dead_letter") == []
    assert await ctx.redis.xlen(agent_stream(OPFER)) == 0
    # Das Lebenszeichen gehört danach wieder allein der neuen Instanz.
    await asyncio.sleep(0.2)
    assert json.loads(await ctx.redis.get(hb_key(OPFER)))["status"] != "gestoppt"


async def test_b09_11_aufgeben_haelt_die_gruppe_nicht_an(lage, ctx):
    sup = lage["sup"]
    await lage["start"]()
    await ctx.redis.rpush(control_key(GRUPPE), json.dumps({"cmd": "restart", "agent": OPFER, "grund": "NP"}))
    await wait_for(lambda: len(sup.abandoned) == 1, max_s=3)
    await ctx.redis.rpush(
        control_key(GRUPPE), json.dumps({"cmd": "restart", "agent": "krit-eingang"})
    )
    await wait_for(lambda: sup.agents[("krit-eingang", 0)].restarts == 1, max_s=3)
    assert not lage["lauf"].done()


@np_befund("NP09-7", "aufgegebene Instanz schreibt weiter das Lebenszeichen der neuen (hb:<agent>:0)")
async def test_b09_11_lebenszeichen_gehoert_waehrend_des_haengers_nur_der_neuen_instanz(lage, ctx):
    """`stop()` beendet nur die Hauptschleife, und erst nach dem hängenden Schritt. Die Lebenszeichen-
    Schleife der alten Instanz läuft so lange weiter und überschreibt `hb:krit-ueberweisung:0` abwechselnd mit
    der neuen: alter Neustart-Zähler, altes `busy_since`."""
    sup = lage["sup"]
    await lage["start"]()
    await sup.restart(OPFER, reason="NP09")
    await wait_for(lambda: ctx.store.get_step("c1", "2:krit-ueberweisung") is not None)
    gesehen = set()
    for _ in range(60):
        beat = json.loads(await ctx.redis.get(hb_key(OPFER)))
        gesehen.add((beat["restarts"], beat["busy_since"] is not None))
        await asyncio.sleep(0.01)
    assert gesehen == {(1, False)}, gesehen  # tatsächlich zusätzlich (0, True) von der alten Instanz


# NP09-7 (Folge) ist behoben: Marke in dieser Kopie entfernt.
async def test_b09_11_watchdog_startet_die_gesunde_neue_instanz_nicht_erneut(lage, ctx):
    sup = lage["sup"]
    await lage["start"]()
    await sup.restart(OPFER, reason="NP09")
    neu = sup.agents[(OPFER, 0)]
    await wait_for(lambda: ctx.store.get_step("c1", "2:krit-ueberweisung") is not None)
    assert neu.busy_since is None and neu.restarts == 1  # die neue Instanz ist gesund und frei
    ctx.extras["hang_grace_s"] = 0.3 - ctx.settings.step_timeout_s  # Hänger-Grenze 0,3 s
    wd = Watchdog(ctx, ctx.registry.get("watchdog"))
    wd.started -= 10_000
    await asyncio.sleep(0.4)
    for _ in range(40):
        await wd.tick()
        await asyncio.sleep(0.01)
    eintrag = json.loads(await ctx.redis.hget(OPS_WATCHDOG, OPFER))
    assert eintrag["restarts_gesamt"] == 0, eintrag  # tatsächlich >= 1, Grund „hängt seit …“
    assert sup.agents[(OPFER, 0)] is neu


# ================================ B09-11: Stapel =====================================================
@np_befund("NP09-8", "gestoppte alte Instanz arbeitet erst ihren ganzen Stapel ab (bis zu 10 Nachrichten)")
async def test_b09_11_kill_alte_instanz_arbeitet_nach_dem_haenger_nichts_weiteres_ab(lage, ctx):
    """`kill` ohne Neustart: Es gibt keine neue Instanz. Die alte hatte beim Start drei eigene
    unbestätigte Nachrichten gelesen (ein Stapel). `stop()` wird erst an der Schleifenbedingung
    geprüft; der Stapel läuft vorher zu Ende. Zugesagt ist: endet nach ihrem laufenden Schritt."""
    sup = lage["sup"]
    await lage["start"](vorab_zugestellt=3)
    alt = sup.agents[(OPFER, 0)]
    await sup.kill(OPFER)
    assert len(sup.abandoned) == 1 and alt._stop.is_set()
    zombie = sup.abandoned[0]
    lage["frei"].set()
    await wait_for(zombie.done, max_s=3)
    assert [c for i, c in lage["handle"] if i == id(alt)] == ["c1"]  # tatsächlich c1, c2, c3


# ================================ stop() wirft ======================================================
@np_befund("NP09-10", "wirft agent.stop(), endet die Befehlsschleife des Supervisors (ganze Gruppe)")
async def test_b09_11_fehler_in_stop_reisst_die_gruppe_nicht_mit(lage, ctx):
    """Heute überschreibt kein Agent `stop()`; die Basisklasse setzt nur ein Ereignis. Der Aufruf steht
    aber ungeschützt in `_cancel`: Wirft er, endet `Supervisor.run` und fährt die Gruppe herunter."""
    sup = lage["sup"]
    await lage["start"]()
    alt = sup.agents[(OPFER, 0)]

    def kaputt():
        raise RuntimeError("stop() wirft")

    alt.stop = kaputt
    await ctx.redis.rpush(control_key(GRUPPE), json.dumps({"cmd": "restart", "agent": OPFER, "grund": "NP"}))
    await asyncio.sleep(1.0)
    assert not lage["lauf"].done()  # tatsächlich: beendet mit RuntimeError
