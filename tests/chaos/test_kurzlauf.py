"""Kurzlauf des Chaos-Tests: dieselbe Ablaufsteuerung wie `python -m src.chaos`, gegen das ganze Netz in
einem Prozess (`net`-Fixture), mit Sekunden statt Minuten.

- kill über die Steuerliste `control:<gruppe>` (wie im echten Lauf),
- „Gruppe hart beenden“ als Abbruch des Supervisors samt seiner Agenten und Neustart eines neuen
  Supervisors (ein `crash` beendete hier den Testprozess),
- 429 über `chaos:llm429_until` (wie im echten Lauf).

Dazu: Plan aus dem Seed, Vorbedingung Mock, Bericht, und die Sabotage `verlust`, die den Lauf scheitern
lassen muss.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
import shutil
import time

import pytest

from src.agents.betrieb.orchestrator_runbooks import RUNBOOK_DIR
from src.chaos import bericht
from src.chaos.__main__ import parameter_aus_umgebung
from src.chaos.ablauf import ANZAHL_KILLS, CHAOS_429_KEY, Stoerer, fuehre_aus, plane
from src.chaos.vorbedingung import mock_urteil, warte_auf_netz
from src.core.agent import INTAKE_PAUSE_KEY
from src.core.registry import GROUPS
from src.core.runner import Supervisor

DAUER_S = 6.0
SETTLE_S = 20.0
PAUSE_TEST_S = 4  # Einspeisepause des Orchestrators im Kurzlauf (im Betrieb 30 bis 300 s je Runbook)


@pytest.fixture
def settings(settings):
    # Generatoren speisen ein (zusammen 1,5 Fälle je Sekunde), damit während und nach den Störungen
    # Fälle laufen. Die Zeit läuft wie im Test üblich 1:1; Überweisungen warten deshalb auf den Befund.
    return dataclasses.replace(settings, cases_per_hour=5400.0)


@pytest.fixture
def ctx(ctx, tmp_path):
    """Der echte Orchestrator läuft mit, mit einer Kopie der Runbooks, in der jede Einspeisepause
    PAUSE_TEST_S dauert (Standard und Obergrenze). Sonst wartete jeder Kurzlauf 60 s auf das Ende der
    Pause aus `api-stoerung`. Die Pause wirkt weiter und wird vom Chaos-Test genauso behandelt."""
    kopie = tmp_path / "runbooks"
    shutil.copytree(RUNBOOK_DIR, kopie)
    for datei in kopie.glob("*.md"):
        text = re.sub(
            r"(pause_sekunden(?:_max)?): \d+", rf"\1: {PAUSE_TEST_S}", datei.read_text(encoding="utf-8")
        )
        datei.write_text(text, encoding="utf-8")
    ctx.extras["runbook_dir"] = str(kopie)
    return ctx


class NetzStoerer(Stoerer):
    """Wie im echten Lauf, nur `crash` anders: Supervisor und Agenten der Gruppe werden abgebrochen
    (laufende Schritte enden ohne Ergebnis, ihre Nachrichten bleiben unbestätigt), nach einer Pause
    startet ein neuer Supervisor, so wie Docker den Prozess neu startet."""

    def __init__(self, net, pause_s: float = 0.6) -> None:
        super().__init__(net.ctx.redis)
        self.net = net
        self.pause_s = pause_s
        self.crashes: list[str] = []
        self._neustarts: list[asyncio.Task] = []

    async def crash(self, gruppe: str) -> None:
        self.crashes.append(gruppe)
        alt = self.net.supervisors[gruppe]
        alt.stop()
        opfer = [t for t in alt.tasks.values() if not t.done()]
        for task in opfer:
            task.cancel()
        await asyncio.gather(*opfer, return_exceptions=True)
        self._neustarts.append(asyncio.create_task(self._neu(gruppe)))

    async def _neu(self, gruppe: str) -> None:
        await asyncio.sleep(self.pause_s)
        neu = Supervisor(self.net.ctx, gruppe)
        self.net.supervisors[gruppe] = neu
        self.net.tasks.append(asyncio.create_task(neu.run()))


def _schnell(ctx) -> None:
    # Viele Mock-Aufrufe in kurzer Zeit: Grenze des Kerns für den Test anheben (siehe CLAUDE.md).
    ctx.limits.max_rate = ctx.limits.max_burst = 10000.0


def test_plan_ist_durch_den_seed_bestimmt_und_vollstaendig(ctx):
    a = plane(42, 600.0, ctx.registry)
    assert a.as_dict() == plane(42, 600.0, ctx.registry).as_dict()
    assert a.as_dict() != plane(43, 600.0, ctx.registry).as_dict()
    opfer = [agent for _t, agent in a.kills]
    assert len(opfer) == ANZAHL_KILLS == len(set(opfer))  # zehn verschiedene Agenten
    assert all(0 < t < 600 for t, _a in a.kills)
    assert a.crash[1] in GROUPS and 0 < a.crash[0] < 600
    beginn, dauer = a.rate_429
    assert dauer == 120.0 and 0 <= beginn and beginn + dauer <= 600  # zwei Minuten, innerhalb der Störzeit


def test_parameter_aus_der_umgebung():
    p = parameter_aus_umgebung({"CHAOS_SEED": "7"})
    assert p["chaos_minutes"] == 10 and p["chaos_settle_s"] == 180 and p["chaos_seed"] == 7
    assert not p["seed_aus_uhrzeit"] and p["chaos_sabotage"] == ""
    assert parameter_aus_umgebung({})["seed_aus_uhrzeit"]
    with pytest.raises(ValueError):
        parameter_aus_umgebung({"CHAOS_SABOTAGE": "alles"})
    with pytest.raises(ValueError):
        parameter_aus_umgebung({"CHAOS_MINUTES": "0"})


def test_vorbedingung_nur_im_mock():
    assert not mock_urteil("live", {"mock": 5})[0]
    assert not mock_urteil("mock", {"mock": 5, "live": 1})[0]
    assert not mock_urteil("mock", {})[0]  # Mock des Netzes nicht belegt
    assert mock_urteil("mock", {"mock": 5})[0]


async def test_vorbedingung_bricht_im_live_modus_sofort_ab(ctx):
    live = dataclasses.replace(ctx, settings=dataclasses.replace(ctx.settings, llm_mode="live"))
    ok, grund = await warte_auf_netz(live, max_s=30.0)
    assert not ok and "nur im Mock" in grund


async def _bereit(net, ctx) -> None:
    _schnell(ctx)
    ok, grund = await warte_auf_netz(ctx, max_s=20.0)
    assert ok, grund


async def test_kurzlauf_besteht_und_schreibt_den_bericht(net, ctx, tmp_path):
    await _bereit(net, ctx)
    stoerer = NetzStoerer(net)
    plan = plane(20261217, DAUER_S, ctx.registry)
    lauf = await fuehre_aus(
        ctx, plan, stoerer=stoerer, settle_max_s=SETTLE_S, proc_luecke_s=0.3, log=lambda *_: None
    )
    urteile = {p.nr: (p.bestanden, p.befunde[:3]) for p in lauf.pruefungen}
    assert lauf.bestanden, urteile
    arten = [e["art"] for e in lauf.zeitleiste]
    assert arten.count("kill") == ANZAHL_KILLS and arten.count("crash") == 1
    assert "429-beginn" in arten and stoerer.crashes == [plan.crash[1]]
    assert "prozess-zurueck" in arten  # der Ausfall der Gruppe wurde beobachtet
    assert lauf.betrieb["kills_mit_beobachtetem_neustart"] >= 1
    assert lauf.faelle["im_test_angelegt"] > 0
    p1, p2, p3, p4 = lauf.pruefungen
    assert p1.zahlen["frisch_und_laufend"] == 40
    assert p2.zahlen["verloren"] == 0 and p4.zahlen["davon_regulaer_beendet"] > 0
    assert p3.zahlen["doppelte_schritt_ergebnisse"] == 0
    pause = lauf.einspeisepause
    if pause["wirkte_ueber_ende_der_stoerungen"]:
        # Dann zählt nur ein Fall, der nach dem Ende der Pause angelegt und beendet wurde.
        assert p4.zahlen["davon_regulaer_beendet_nach_ende_der_pause"] > 0
    for e in pause["pausen_entscheidungen"]:
        assert e["massnahme"] == "einspeisung_pausieren" and e["sekunden"] == PAUSE_TEST_S

    parameter = {
        "chaos_minutes": DAUER_S / 60,
        "chaos_seed": plan.seed,
        "seed_aus_uhrzeit": False,
        "chaos_settle_s": SETTLE_S,
        "chaos_sabotage": "",
        "commit": "abc1234-dirty",
    }
    md, js = bericht.schreibe(bericht.als_dict(lauf, parameter, "Test"), str(tmp_path))
    daten = json.loads(js.read_text(encoding="utf-8"))
    assert daten["bestanden"] is True and daten["rueckgabewert"] == 0
    assert daten["parameter"]["chaos_seed"] == 20261217 and len(daten["pruefungen"]) == 4
    text = md.read_text(encoding="utf-8")
    teile = ("CHAOS_SEED=20261217", "## Zeitleiste", "## Grenzen", "Gesamturteil: bestanden", "B01-3")
    teile += ("- Commit: `abc1234-dirty` (Arbeitsbaum mit nicht eingecheckten", "Beginn des Laufs (t = 0): ")
    for teil in (*teile, "## Einspeisepause des Orchestrators"):
        assert teil in text


async def test_kurzlauf_mit_sabotage_verlust_scheitert(net, ctx, tmp_path):
    """Der Test muss scheitern können: Ein gelöschter Auftrag wird als Verlust (2) und als stehender
    Fall (4) erkannt, der Lauf ist nicht bestanden."""
    await _bereit(net, ctx)
    plan = plane(7, 3.0, ctx.registry)
    lauf = await fuehre_aus(
        ctx,
        plan,
        stoerer=NetzStoerer(net),
        settle_max_s=4.0,
        sabotage="verlust",
        sabotage_max_s=20.0,
        proc_luecke_s=0.3,
        log=lambda *_: None,
    )
    assert lauf.sabotage and lauf.sabotage["ausgefuehrt"], lauf.sabotage
    case_id = lauf.sabotage["case_id"]
    p1, p2, p3, p4 = lauf.pruefungen
    assert not lauf.bestanden
    assert not p2.bestanden and any(b.startswith(case_id) for b in p2.befunde)
    assert not p4.bestanden and any(b.startswith(case_id) for b in p4.befunde)
    state = ctx.store.get_case_state(case_id)
    assert state["status"] == "laeuft" and state["step_id"] == lauf.sabotage["step"]
    parameter = {
        "chaos_minutes": 0.05,
        "chaos_seed": 7,
        "seed_aus_uhrzeit": False,
        "chaos_settle_s": 4.0,
        "chaos_sabotage": "verlust",
    }
    daten = bericht.als_dict(lauf, parameter, "Test")
    assert daten["rueckgabewert"] == 1 and "CHAOS_SABOTAGE=verlust" in daten["befehl"]


async def test_429_schluessel_wird_gesetzt_und_laeuft_ab(ctx):
    await Stoerer(ctx.redis).rate_429(0.5)
    assert await ctx.limits.chaos_429_active()
    await asyncio.sleep(0.6)
    assert not await ctx.limits.chaos_429_active()
    assert await ctx.redis.get(CHAOS_429_KEY) is not None  # Schlüssel bleibt, wirkt aber nicht mehr


class PausenStoerer(NetzStoerer):
    """Stellt eine Einspeisepause her, die sicher über das Ende der Störungen hinaus wirkt (so wie sie der
    Orchestrator nach dem 429 anordnet). Nur dieser Test setzt den Schlüssel selbst; der Chaos-Test liest ihn nur."""

    def __init__(self, net, bis: float) -> None:
        super().__init__(net)
        self.bis = bis

    async def rate_429(self, dauer_s: float) -> None:
        await super().rate_429(dauer_s)
        await self.redis.set(INTAKE_PAUSE_KEY, self.bis, ex=700)


async def test_kurzlauf_wartet_eine_einspeisepause_ab_und_verlangt_danach_einen_fertigen_fall(net, ctx):
    await _bereit(net, ctx)
    plan = plane(20261217, DAUER_S, ctx.registry)
    bis = time.time() + DAUER_S + 5.0  # endet 5 s nach dem geplanten Ende der Störungen
    lauf = await fuehre_aus(
        ctx,
        plan,
        stoerer=PausenStoerer(net, bis),
        settle_max_s=SETTLE_S,
        proc_luecke_s=0.3,
        log=lambda *_: None,
    )
    urteile = {p.nr: (p.bestanden, p.befunde[:3]) for p in lauf.pruefungen}
    assert lauf.bestanden, urteile
    assert lauf.einspeisepause["wirkte_ueber_ende_der_stoerungen"]
    p4 = lauf.pruefungen[3]
    ende = p4.zahlen["einspeisepause_bis"]
    assert ende >= bis - 0.1 and p4.zahlen["davon_regulaer_beendet_nach_ende_der_pause"] > 0
    assert lauf.ende > ende  # die Beruhigung lief über das Ende der Pause hinaus
    assert 0 < lauf.beruhigung["verlaengert_um_s_wegen_einspeisepause"] <= 600
    # Die Pause wurde nicht verändert: Der Schlüssel trägt (mindestens) das gesetzte Ende.
    assert float(await ctx.redis.get(INTAKE_PAUSE_KEY)) >= bis
    assert "einspeisepause" in [e["art"] for e in lauf.zeitleiste]
