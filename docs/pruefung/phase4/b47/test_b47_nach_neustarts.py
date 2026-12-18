"""Nachprüfung Punkt 3: Warum zählt der Chaos-Bericht weniger `agent.restarted` als der Watchdog anordnet?

Befund (Code): `_ereignisse` in `src/chaos/ablauf.py` zählt am Ende des Laufs, was noch in `stream:events` steht.
Der Audit-Logger kürzt diesen Stream alle 10 s auf die neuesten 2000 Einträge (`KEEP_NEWEST`), sobald alle
Gruppen gelesen haben. Frühe Ereignisse fehlen im Bericht; im Audit-Trail (`audit`) stehen sie.

Nachgestellt mit der `net`-Fixture und kleinem `audit_keep_newest`, damit die Kürzung im Kurzlauf greift.
"""

from __future__ import annotations

import dataclasses
import re
import shutil

import pytest

from src.agents.betrieb.orchestrator_runbooks import RUNBOOK_DIR
from src.chaos.ablauf import Stoerer, fuehre_aus, plane
from src.chaos.vorbedingung import warte_auf_netz
from src.core import messages as m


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
    ctx.extras["audit_keep_newest"] = 40
    ctx.extras["audit_trim_interval_s"] = 0.5
    return ctx


class OhneCrash(Stoerer):
    async def crash(self, gruppe: str) -> None:
        return None


@pytest.mark.xfail(
    strict=True, reason="B47-12: Bericht zählt nur den nach der Kürzung verbliebenen Teil des Streams"
)
async def test_bericht_zaehlt_alle_neustart_ereignisse_des_laufs(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 10000.0
    ok, grund = await warte_auf_netz(ctx, max_s=20.0)
    assert ok, grund
    plan = plane(4711, 3.0, ctx.registry)
    lauf = await fuehre_aus(ctx, plan, stoerer=OhneCrash(ctx.redis), settle_max_s=20.0, log=lambda *_: None)
    b = lauf.betrieb
    im_audit = {
        r["action"]: r["n"]
        for r in ctx.store.query(
            "SELECT action, COUNT(*) AS n FROM audit WHERE ts_real>=? GROUP BY action", (lauf.beginn,)
        )
    }
    faelle = ctx.store.one("SELECT COUNT(*) AS n FROM cases WHERE created_real>=?", (lauf.beginn,))["n"]
    print(
        "B47-NACH neustarts:",
        {
            "kills": b["kills_gesendet"],
            "kills_mit_neustart": b["kills_mit_beobachtetem_neustart"],
            "watchdog_angeordnet": b["neustarts_vom_watchdog_angeordnet"],
            "bericht_agent_restarted": b["neustarts_ereignis_agent_restarted"],
            "audit_agent_restarted": im_audit.get(m.AGENT_RESTARTED, 0),
            "bericht_case_created": b["ereignisse"].get(m.CASE_CREATED, 0),
            "faelle_angelegt": faelle,
        },
    )
    assert b["neustarts_ereignis_agent_restarted"] == im_audit.get(m.AGENT_RESTARTED, 0)
