"""Kurzer Dauerlauf gegen das ganze Netz in einem Prozess (`net`-Fixture), Sekunden statt Minuten.

Er besteht im gesunden Netz und scheitert nachweisbar bei verlorenem Auftrag, stillstehendem Playbook,
Dead Letter und fehlenden Agenten. Die Störungen setzt jeweils der Test, nie der Dauerlauf."""

from __future__ import annotations

import asyncio
import json

from src.chaos.ablauf import Lauf as ChaosLauf
from src.chaos.ablauf import Plan, Stoerer, sabotiere_verlust
from src.core.agent import Defer
from src.core.registry import resolve_class
from src.dauerlauf import bericht
from src.dauerlauf.ablauf import PLAYBOOKS, beobachte
from tests.conftest import wait_for
from tests.dauerlauf.conftest import bereit, still


def _urteile(lauf) -> dict:
    return {p.nr: (p.name, p.befunde[:3], p.zahlen) for p in lauf.pruefungen if not p.bestanden}


async def test_gesunder_kurzlauf_besteht_und_schreibt_den_bericht(net, ctx, tmp_path):
    await bereit(ctx)
    lauf = await beobachte(ctx, dauer_s=10.0, intervall_s=2.0, settle_s=20.0, log=still)
    assert lauf.bestanden, _urteile(lauf)
    assert len(lauf.pruefungen) == 7
    assert 5 <= len(lauf.stichproben) <= 7
    assert all(s["agenten_frisch"] == 40 for s in lauf.stichproben)
    for pb in PLAYBOOKS:
        assert lauf.playbooks[pb]["erreicht"] >= 1, lauf.playbooks
    p1, p2, p3, p4, p5, p6, p7 = lauf.pruefungen
    assert p1.zahlen["frisch_und_laufend"] == 40 and p2.zahlen["verloren"] == 0
    assert p3.zahlen["doppelte_schritt_ergebnisse"] == 0 and p6.zahlen["dead_letter"] == 0
    assert p7.zahlen["freigaben_im_lauf_entschieden"] == 0
    assert p7.zahlen["simulierte_kosten_usd"] >= 0 and lauf.stichproben[-1]["simulierte_kosten_usd"] >= 0
    assert lauf.faelle["im_lauf_angelegt"] > 0

    parameter = {
        "dauerlauf_minutes": 10 / 60,
        "dauerlauf_intervall_s": 2.0,
        "dauerlauf_settle_s": 20.0,
        "commit": "abc1234-dirty",
    }
    md, js = bericht.schreibe(bericht.als_dict(lauf, parameter, "Test", ctx.settings), str(tmp_path))
    daten = json.loads(js.read_text(encoding="utf-8"))
    assert daten["bestanden"] is True and daten["rueckgabewert"] == 0
    assert len(daten["pruefungen"]) == 7 and len(daten["stichproben"]) == len(lauf.stichproben)
    assert daten["einstellungen_des_netzes"]["llm_mode"] == "mock"
    text = md.read_text(encoding="utf-8")
    for teil in (
        "Gesamturteil: bestanden",
        "DAUERLAUF_MINUTES=0.166667 DAUERLAUF_INTERVALL_S=2 DAUERLAUF_SETTLE_S=20 make dauerlauf",
        "- Commit: `abc1234-dirty` (Arbeitsbaum mit nicht eingecheckten",
        "## Zahlen je Playbook",
        "## Stichproben",
        "## Was dieser Lauf nicht zeigt",
        "Mock gegen Mock",
        "| arztbrief_standard | wartet_auf_freigabe |",
    ):
        assert teil in text, teil


async def test_verlorener_auftrag_laesst_den_lauf_scheitern(net, ctx):
    """Vor dem Lauf löscht der Test (mit der Sabotage des Chaos-Tests) einen unzugestellten Auftrag."""
    await bereit(ctx)
    leer = Plan(seed=0, dauer_s=0.0, kills=[], crash=(0.0, ""), rate_429=(0.0, 0.0))
    info = await sabotiere_verlust(ctx, Stoerer(ctx.redis), ChaosLauf(plan=leer, beginn=0.0), max_s=20.0)
    assert info["ausgefuehrt"], info
    await bereit(ctx)  # der für die Sabotage beendete Agent ist wieder da
    lauf = await beobachte(ctx, dauer_s=3.0, intervall_s=1.0, settle_s=6.0, log=still)
    assert not lauf.bestanden
    p2, p4 = lauf.pruefungen[1], lauf.pruefungen[3]
    assert not p2.bestanden and any(b.startswith(info["case_id"]) for b in p2.befunde), p2.befunde
    assert not p4.bestanden and any(b.startswith(info["case_id"]) for b in p4.befunde), p4.befunde


async def test_stillstehendes_playbook_laesst_den_lauf_scheitern(net, ctx, monkeypatch):
    """Der letzte Schritt des Arztbriefs stellt jeden Auftrag weit in die Zukunft zurück: Kein Arztbrief
    erreicht `wartet_auf_freigabe`. Das Warten sieht für Prüfung 4 erklärt aus; Prüfung 5 findet es."""
    cls, ist_stub = resolve_class(ctx.registry.get("brief-freigabe-queue"))
    assert not ist_stub

    async def zurueckstellen(self, task):
        raise Defer(self.ctx.clock.now() + 10**8, "Test: Playbook steht")

    monkeypatch.setattr(cls, "handle", zurueckstellen)
    await bereit(ctx)
    lauf = await beobachte(ctx, dauer_s=6.0, intervall_s=2.0, settle_s=6.0, log=still)
    assert not lauf.bestanden
    p5 = lauf.pruefungen[4]
    assert not p5.bestanden and any(b.startswith("arztbrief_standard") for b in p5.befunde), p5.befunde
    assert lauf.playbooks["arztbrief_standard"]["neu"] > 0
    assert lauf.playbooks["arztbrief_standard"]["erreicht"] == 0


async def test_dead_letter_im_lauf_laesst_den_lauf_scheitern(net, ctx):
    await bereit(ctx)
    proben: list[str] = []
    lauf_task = asyncio.create_task(
        beobachte(ctx, dauer_s=3.0, intervall_s=1.0, settle_s=4.0, log=lambda text: proben.append(text))
    )
    await wait_for(lambda: proben)  # erste Stichprobe genommen, der Lauf hat begonnen
    ctx.store.add_dead_letter(
        "stream:agent:test", "1-0", "ueb-parser", "Test", "{}", "TEST-1", "2:ueb-parser"
    )
    lauf = await lauf_task
    p6 = lauf.pruefungen[5]
    assert not lauf.bestanden and not p6.bestanden and p6.zahlen["dead_letter"] == 1
    assert lauf.betrieb["dead_letter"] == 1 and lauf.stichproben[-1]["dead_letter"] == 1


async def test_fehlende_agenten_lassen_den_lauf_scheitern(net, ctx):
    """Die Gruppe `betrieb` (mit dem Watchdog) wird beendet und nicht neu gestartet."""
    await bereit(ctx)
    supervisor = net.supervisors["betrieb"]
    supervisor.stop()
    opfer = [t for t in supervisor.tasks.values() if not t.done()]
    for task in opfer:
        task.cancel()
    await asyncio.gather(*opfer, return_exceptions=True)
    lauf = await beobachte(ctx, dauer_s=2.0, intervall_s=1.0, settle_s=3.0, log=still)
    p1 = lauf.pruefungen[0]
    assert not lauf.bestanden and not p1.bestanden
    assert any(b.startswith("watchdog") for b in p1.befunde), p1.befunde
    assert lauf.stichproben[-1]["agenten_frisch"] < 40
