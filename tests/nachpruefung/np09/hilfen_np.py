"""Hilfen der Nachprüfung NP-Betrieb (zu B09)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

TAG = "2034-03-14"
TAG_START = datetime(2034, 3, 14, tzinfo=UTC).timestamp()
MITTAG = TAG_START + 12 * 3600
BUDGET = 5.0

# In dieser Kopie (Suite): Für behobene Befunde entfällt die Marke, der Test muss bestehen. Offene
# Befunde bleiben erwartete Fehlschläge, nicht strikt, damit ein zeitabhängiger Test die Suite nicht kippt.
BEHOBEN = {"NP09-1", "NP09-5", "NP09-10"}


def np_befund(nr, text):
    if nr in BEHOBEN:
        return lambda test: test
    return pytest.mark.xfail(strict=False, reason=f"{nr}: {text}")


class Uhr:
    def __init__(self, start: float) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def vor(self, seconds: float) -> None:
        self.t += seconds


def offen_key(key: str) -> str:
    return key.replace("budget:spent:", "budget:reserviert:", 1)
