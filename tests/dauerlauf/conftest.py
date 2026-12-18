"""Gemeinsame Bausteine der Dauerlauf-Tests gegen das Netz in einem Prozess (`net`-Fixture)."""

from __future__ import annotations

import dataclasses
import re
import shutil

import pytest

from src.agents.betrieb.orchestrator_runbooks import RUNBOOK_DIR
from src.chaos.vorbedingung import warte_auf_netz

PAUSE_TEST_S = 4  # Einspeisepause des Orchestrators in den Tests (im Betrieb 30 bis 300 s je Runbook)


@pytest.fixture
def settings(settings):
    # Generatoren speisen zusammen vier Fälle je Sekunde ein, damit jedes der vier Playbooks in wenigen
    # Sekunden Fälle hat. Die Zeit läuft wie im Test üblich 1:1.
    return dataclasses.replace(settings, cases_per_hour=14400.0)


@pytest.fixture
def ctx(ctx, tmp_path):
    """Wie im Chaos-Kurzlauf: Der echte Orchestrator läuft mit einer Kopie der Runbooks, in der jede
    Einspeisepause PAUSE_TEST_S dauert."""
    kopie = tmp_path / "runbooks"
    shutil.copytree(RUNBOOK_DIR, kopie)
    for datei in kopie.glob("*.md"):
        text = re.sub(
            r"(pause_sekunden(?:_max)?): \d+", rf"\1: {PAUSE_TEST_S}", datei.read_text(encoding="utf-8")
        )
        datei.write_text(text, encoding="utf-8")
    ctx.extras["runbook_dir"] = str(kopie)
    return ctx


async def bereit(ctx) -> None:
    # Viele Mock-Aufrufe in kurzer Zeit: Grenze des Kerns für den Test anheben (siehe CLAUDE.md).
    ctx.limits.max_rate = ctx.limits.max_burst = 10000.0
    ok, grund = await warte_auf_netz(ctx, max_s=20.0)
    assert ok, grund


def still(*_args) -> None:
    return None
