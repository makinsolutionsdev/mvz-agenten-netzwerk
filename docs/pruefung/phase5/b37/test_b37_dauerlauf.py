"""Gegentests B37 zur Dauerlauf-Messung (T72, `src/dauerlauf`). Kann die Messung scheitern?

Jeder Test behauptet die Eigenschaft, die ein Leser von „1 h ohne Eingriff, alle 4 Playbooks laufen“ erwartet:
Der Lauf soll NICHT bestehen, wenn das Netz gestört ist. Ein roter Test ist ein Befund (Muster B02).
Die Störung setzt immer der Test, nie der Dauerlauf.

Ausführen (Kopie im Container, Befehl in README.md dieses Ordners).
"""

from __future__ import annotations

import asyncio
import time

from src.core import messages as m
from src.core.agent import Defer
from src.core.engine import Engine
from src.core.messages import Event
from src.core.playbook import load_playbooks
from src.core.registry import resolve_class
from src.dauerlauf.ablauf import beobachte
from tests.conftest import wait_for
from tests.dauerlauf.conftest import bereit, still


def _rot(lauf) -> dict:
    return {p.nr: (p.name, p.befunde[:3]) for p in lauf.pruefungen if not p.bestanden}


def _gruen(lauf) -> dict:
    return {p.nr: p.name for p in lauf.pruefungen if p.bestanden}


async def _engine_stillstand(
    net, ctx, dauer_s: float, still_ab_s: float, still_fuer_s: float, settle_s: float
):
    """Die Engine (eigener Dienst, kein Agent) steht ab `still_ab_s` für `still_fuer_s` Sekunden. In dieser Zeit
    bewegt sich kein Fall. Danach startet sie neu (wie Docker nach einem Absturz) und holt auf."""
    await bereit(ctx)
    proben: list[str] = []
    lauf_task = asyncio.create_task(
        beobachte(ctx, dauer_s=dauer_s, intervall_s=1.0, settle_s=settle_s, log=proben.append)
    )
    await wait_for(lambda: proben)
    await asyncio.sleep(still_ab_s)
    net.engine.stop()
    await asyncio.wait_for(asyncio.shield(net.tasks[0]), 10)
    gestoppt = time.time()
    await asyncio.sleep(still_fuer_s)
    neu = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    net.engine = neu
    net.tasks.append(asyncio.create_task(neu.run()))
    still_s = time.time() - gestoppt
    lauf = await lauf_task
    rueckstau_engine = max(s["queues"]["ereignisse_engine"] for s in lauf.stichproben)
    print(
        f"Fenster {dauer_s} s, Engine still {still_s:.1f} s; größter Rückstau vor der Engine {rueckstau_engine}; "
        f"grün {_gruen(lauf)}; rot {_rot(lauf)}"
    )
    assert rueckstau_engine > 0  # die Stichproben haben den Stillstand gesehen
    assert not lauf.bestanden, (
        f"Engine stand {still_s:.1f} s von {dauer_s} s still, Rückstau vor der Engine bis {rueckstau_engine}; "
        f"der Dauerlauf besteht trotzdem (alle 7 Prüfungen grün)"
    )


async def test_engine_steht_am_ende_des_fensters_still(net, ctx):
    """Stillstand t≈1–9 s in einem 12-s-Fenster: kaum Zeit zum Aufholen. Erwartet: Lauf besteht nicht."""
    await _engine_stillstand(net, ctx, dauer_s=12.0, still_ab_s=0.0, still_fuer_s=8.0, settle_s=12.0)


async def test_engine_steht_mitten_im_fenster_still(net, ctx):
    """Stillstand t≈2–14 s in einem 30-s-Fenster (40 %), danach 16 s Normalbetrieb. Entspricht im 1-h-Lauf
    etwa 24 Minuten Stillstand in der Mitte. Erwartet: Lauf besteht nicht."""
    await _engine_stillstand(net, ctx, dauer_s=30.0, still_ab_s=1.0, still_fuer_s=12.0, settle_s=20.0)


async def test_ein_fall_bleibt_dauerhaft_mitten_im_playbook_stehen(net, ctx, monkeypatch):
    """`brief-entwurf` (Schritt 6 von 12, kein Warteschritt) stellt genau EINEN Arztbrief auf ewig zurück;
    alle anderen laufen normal. Der Fall steht für immer mitten im Playbook.
    Erwartet: Der Lauf besteht nicht."""
    cls, ist_stub = resolve_class(ctx.registry.get("brief-entwurf"))
    assert not ist_stub
    original = cls.handle
    opfer: dict[str, str] = {}

    async def handle(self, task):
        if not opfer or opfer.get("id") == task.case_id:  # brief-entwurf sieht nur Arztbriefe
            opfer["id"] = task.case_id
            raise Defer(self.ctx.clock.now() + 10**8, "B37: Fall bleibt stehen")
        return await original(self, task)

    monkeypatch.setattr(cls, "handle", handle)
    await bereit(ctx)
    # Fenster lang genug, dass die übrigen Arztbriefe ihr Ende erreichen (wie der gesunde Kurzlauf von B38).
    # Erster Lauf (12 s) erreichte bei hoher Last kein Arztbrief-Ende in der Zeit; deshalb 30 s wie beim
    # Engine-Test, in dem alle Playbooks ihr Ende erreichten.
    lauf = await beobachte(ctx, dauer_s=30.0, intervall_s=2.0, settle_s=20.0, log=still)
    assert opfer, "kein Arztbrief beim Entwurf angekommen"
    zustand = ctx.store.get_case_state(opfer["id"])
    print(
        f"Opfer {opfer['id']}: {dict(zustand)}; Arztbrief: {lauf.playbooks['arztbrief_standard']}; "
        f"grün {_gruen(lauf)}; rot {_rot(lauf)}; P4 {lauf.pruefungen[3].zahlen}"
    )
    assert zustand["status"] == "laeuft" and zustand["agent"] == "brief-entwurf"
    assert not lauf.bestanden, (
        f"{opfer['id']} steht dauerhaft bei brief-entwurf (zurückgestellt um 10^8 s), der Lauf besteht trotzdem"
    )


async def test_agent_haengt_bei_einem_fall(net, ctx, monkeypatch):
    """Gegenprobe: `brief-entwurf` hängt bei genau einem Arztbrief (kein Ergebnis, keine Bestätigung).
    Erwartet: Der Lauf besteht nicht (Prüfung 2/4 oder Dead Letter)."""
    cls, _ = resolve_class(ctx.registry.get("brief-entwurf"))
    original = cls.handle
    opfer: dict[str, str] = {}

    async def handle(self, task):
        if not opfer or opfer.get("id") == task.case_id:
            opfer["id"] = task.case_id
            await asyncio.sleep(3600)
        return await original(self, task)

    monkeypatch.setattr(cls, "handle", handle)
    await bereit(ctx)
    lauf = await beobachte(ctx, dauer_s=6.0, intervall_s=2.0, settle_s=12.0, log=still)
    print(f"Opfer {opfer.get('id')}; rot {_rot(lauf)}")
    assert opfer and not lauf.bestanden


async def test_doppelter_versand_im_lauf(net, ctx):
    """Gegenprobe: Während des Fensters bekommt eine versendete Überweisung ein zweites Versandergebnis
    (eigene Schritt-Kennung, wie bei einer Wiederholung). Erwartet: Prüfung 3 scheitert."""
    await bereit(ctx)
    proben: list[str] = []
    lauf_task = asyncio.create_task(
        beobachte(ctx, dauer_s=6.0, intervall_s=1.0, settle_s=8.0, log=proben.append)
    )

    def versendet():
        return ctx.store.one(
            "SELECT case_id, step, result, trace_id FROM steps WHERE agent='ueb-versand-kim-mock'"
            " AND result LIKE '%\"versendet\": true%' LIMIT 1"
        )

    row = await wait_for(versendet, max_s=15.0)
    import json

    ctx.store.save_step(
        row["case_id"],
        "99:ueb-versand-kim-mock",
        "ueb-versand-kim-mock",
        "ok",
        json.loads(row["result"]),
        finished_sim=ctx.clock.now(),
        trace_id=row["trace_id"],
    )
    lauf = await lauf_task
    p3 = lauf.pruefungen[2]
    print(f"P3 {p3.bestanden} {p3.befunde[:2]}")
    assert not lauf.bestanden and not p3.bestanden


async def test_freigabe_durch_mensch_im_lauf(net, ctx):
    """Gegenprobe: Ein Mensch gibt im Fenster einen Arztbrief frei (`review.decided`, Absender `mensch`).
    Erwartet: Prüfung 7 scheitert."""
    await bereit(ctx)
    proben: list[str] = []
    lauf_task = asyncio.create_task(
        beobachte(ctx, dauer_s=6.0, intervall_s=1.0, settle_s=8.0, log=proben.append)
    )
    await wait_for(lambda: proben)
    row = await wait_for(
        lambda: ctx.store.one(
            "SELECT s.case_id, s.playbook, c.trace_id FROM case_state s JOIN cases c ON c.case_id=s.case_id"
            " WHERE s.status='wartet_auf_freigabe' LIMIT 1"
        ),
        max_s=15.0,
    )
    await ctx.bus.publish(
        Event(
            case_id=row["case_id"],
            trace_id=row["trace_id"],
            playbook=row["playbook"],
            step="",
            type=m.REVIEW_DECIDED,
            agent="mensch",
            data={"entscheidung": "freigegeben"},
            ts_sim=ctx.clock.now(),
            ts_real=time.time(),
        )
    )
    await wait_for(
        lambda: ctx.store.get_case_state(row["case_id"])["status"] != "wartet_auf_freigabe", max_s=10.0
    )
    lauf = await lauf_task
    p7 = lauf.pruefungen[6]
    print(f"P7 {p7.bestanden} {p7.befunde[:2]}")
    assert not lauf.bestanden and not p7.bestanden


async def test_einspeisung_versiegt_nach_wenigen_sekunden(net, ctx, monkeypatch):
    """Nach 3 s eines 20-s-Fensters erzeugen die Generatoren keine Fälle mehr (Fehler im Generator, Agenten
    bleiben am Leben, kein Dead Letter). Entspricht im 1-h-Lauf: nach 9 Minuten keine Einspeisung mehr.
    Erwartet: Der Lauf besteht nicht, weil die Playbooks nicht 1 h lang laufen."""
    from src.agents.fallstrom.basis import Generator

    await bereit(ctx)
    proben: list[str] = []
    lauf_task = asyncio.create_task(
        beobachte(ctx, dauer_s=20.0, intervall_s=1.0, settle_s=20.0, log=proben.append)
    )
    await wait_for(lambda: proben)
    await asyncio.sleep(3.0)
    versiegt = time.time()

    async def nichts(self):
        return None

    monkeypatch.setattr(Generator, "generate_one", nichts)
    lauf = await lauf_task
    nach = ctx.store.one("SELECT COUNT(*) AS n FROM cases WHERE created_real>?", (versiegt + 1.0,))["n"]
    print(
        f"Fälle im Lauf {lauf.faelle['im_lauf_angelegt']}, nach dem Versiegen {nach}; "
        f"grün {_gruen(lauf)}; rot {_rot(lauf)}"
    )
    assert nach == 0
    assert not lauf.bestanden, "Einspeisung stand 17 von 20 s still, der Dauerlauf besteht trotzdem"
