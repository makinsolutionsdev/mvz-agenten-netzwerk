"""Watchdog Ende-zu-Ende (B01-9): Ein Agent hängt in `handle`, sein Lebenszeichen läuft weiter.

Das ganze Netzwerk läuft in einem Prozess (`net`). Der Hänger wird über `busy_since` erkannt,
der Supervisor startet neu, die offene Nachricht wird danach bearbeitet: nichts verloren,
kein Schritt doppelt.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.agents.betrieb.watchdog import OPS_WATCHDOG
from src.core import messages as m
from src.core.agent import hb_key
from tests.conftest import wait_for
from tests.test_netzwerk import (
    SCHRITTE,
    STUB_GRUPPE,
    STUB_OPFER,
    _events,
    bis_abschluss,
    neue_ueberweisung,
)

OPFER = STUB_OPFER  # seit Phase 3 ein Agent, der noch Stub ist; ueb-parser ist gebaut


@pytest.fixture
def settings(settings):
    """Kurzer Schritt-Timeout, damit der Hänger schnell als solcher gilt."""
    return type(settings)(**{**settings.__dict__, "step_timeout_s": 1.0})


async def test_b01_9_haenger_wird_neu_gestartet_nachricht_geht_nicht_verloren(net, ctx, monkeypatch):
    ctx.extras["hang_grace_s"] = 0.2
    supervisor = net.supervisors[STUB_GRUPPE]
    cls = type(supervisor.agents[(OPFER, 0)])
    original = cls.handle
    hanging = asyncio.Event()
    state = {"first": True, "timeouts": 0}

    async def handle(self, task):
        if self.name == OPFER and state["first"]:
            state["first"] = False
            hanging.set()
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                # Der Schritt-Timeout des Agenten greift nicht: Der Schritt hängt weiter.
                state["timeouts"] += 1
            await asyncio.sleep(3600)  # endet erst mit dem Neustart durch den Supervisor
        return await original(self, task)

    monkeypatch.setattr(cls, "handle", handle)
    case_id = await neue_ueberweisung(ctx)
    await asyncio.wait_for(hanging.wait(), 5)
    alt = supervisor.agents[(OPFER, 0)]

    # Während des Hängers: Lebenszeichen frisch, busy_since gesetzt, Watchdog zeigt „hängt“.
    async def haengt():
        raw = await ctx.redis.hget(OPS_WATCHDOG, OPFER)
        return raw and json.loads(raw)["restarts_gesamt"] == 1

    await wait_for(haengt, max_s=10)
    assert state["timeouts"] == 1 and alt.busy_since is not None

    await bis_abschluss(ctx, case_id)
    steps = ctx.store.get_steps(case_id)
    assert [s["step"] for s in steps] == SCHRITTE  # nichts verloren, nichts doppelt
    assert supervisor.agents[(OPFER, 0)].restarts == 1 and supervisor.agents[(OPFER, 0)] is not alt
    assert ctx.store.query("SELECT * FROM dead_letter") == []

    events = await _events(ctx)
    stale = [e for e in events if e.type == m.AGENT_STALE]
    restarted = [e for e in events if e.type == m.AGENT_RESTARTED]
    assert len(stale) == 1 and stale[0].data["agent"] == OPFER
    assert stale[0].data["grund"].startswith("hängt seit")
    assert len(restarted) == 1 and restarted[0].data["agent"] == OPFER
    done = [e for e in events if e.type == m.STEP_COMPLETED and e.case_id == case_id]
    assert sorted(e.step for e in done) == sorted(SCHRITTE)  # je Schritt genau ein Abschluss

    async def neu_gestartet():
        return json.loads(await ctx.redis.hget(OPS_WATCHDOG, OPFER))["zustand"] == "neu gestartet"

    await wait_for(neu_gestartet)
    stand = json.loads(await ctx.redis.hget(OPS_WATCHDOG, OPFER))
    assert stand["restarts_gesamt"] == 1 and stand["letzter_grund"].startswith("hängt seit")

    # Mit wait_for statt einer Momentaufnahme: Ein Lebenszeichen mitten in einem Takt trägt kurz
    # busy_since (auch ein Takt gilt als Arbeit). Unter Last schlug die Momentaufnahme fehl (F26).
    async def nicht_mehr_beschaeftigt():
        return json.loads(await ctx.redis.get(hb_key(OPFER)))["busy_since"] is None

    await wait_for(nicht_mehr_beschaeftigt)
    # Den Zähler in agent_status führt weiterhin der Supervisor.
    await wait_for(
        lambda: ctx.store.query("SELECT * FROM agent_status WHERE agent=? AND restarts=1", (OPFER,))
    )
