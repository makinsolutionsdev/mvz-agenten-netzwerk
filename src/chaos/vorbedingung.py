"""Vorbedingungen des Chaos-Tests: Das Netz läuft im Mock und alle Agenten melden sich.

Der Chaos-Schlüssel wirkt nur im Mock, und ein Test, der Agenten beendet, hat in einem Netz mit
echten Modellaufrufen nichts verloren. Geprüft wird deshalb zweierlei: die eigene Einstellung
(`LLM_MODE`) und was das Netz tatsächlich tut (Spalte `mode` der letzten Modellaufrufe in `llm_calls`).
"""

from __future__ import annotations

import asyncio
import time

from src.chaos.pruefungen import pruefe_agenten

FENSTER_S = 300.0


def modus_des_netzes(store, seit: float) -> dict[str, int]:
    """Modellaufrufe seit `seit`, gezählt nach Modus (`mock`, `live`)."""
    rows = store.query("SELECT mode, COUNT(*) AS n FROM llm_calls WHERE ts_real>=? GROUP BY mode", (seit,))
    return {r["mode"]: r["n"] for r in rows}


def mock_urteil(llm_mode: str, aufrufe: dict[str, int]) -> tuple[bool, str]:
    """(in Ordnung, Grund). Fail-closed: Ohne einen einzigen Mock-Aufruf im Fenster gilt der Modus
    des Netzes als unbelegt."""
    if llm_mode != "mock":
        return False, f"LLM_MODE ist {llm_mode!r}, der Chaos-Test läuft nur im Mock"
    fremd = {mode: n for mode, n in aufrufe.items() if mode != "mock"}
    if fremd:
        return False, f"Das Netz macht Modellaufrufe außerhalb des Mock-Modus: {fremd}"
    if not aufrufe.get("mock"):
        return False, "Kein Modellaufruf des Netzes im Fenster: Mock-Modus des Netzes nicht belegt"
    return True, f"{aufrufe['mock']} Modellaufrufe im Fenster, alle im Mock"


async def warte_auf_netz(ctx, max_s: float = 90.0, fenster_s: float = FENSTER_S) -> tuple[bool, str]:
    """Wartet höchstens `max_s`, bis das Netz im Mock arbeitet und alle Agenten laufen. Ein Aufruf
    außerhalb des Mock-Modus bricht sofort ab."""
    frist = time.monotonic() + max_s
    while True:
        aufrufe = modus_des_netzes(ctx.store, time.time() - fenster_s)
        ok, grund = mock_urteil(ctx.settings.llm_mode, aufrufe)
        if not ok and (ctx.settings.llm_mode != "mock" or any(mode != "mock" for mode in aufrufe)):
            return False, grund
        agenten = await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, ctx.settings.stale_after_s)
        if ok and agenten.bestanden:
            return True, f"{grund}; {agenten.zahlen['frisch_und_laufend']} Agenten laufen"
        if time.monotonic() >= frist:
            if ok:
                grund = "Nicht alle Agenten laufen vor Beginn: " + "; ".join(agenten.befunde[:5])
            return False, grund
        await asyncio.sleep(min(2.0, max(0.05, max_s / 20)))
