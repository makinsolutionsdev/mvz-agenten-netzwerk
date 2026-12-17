"""Hilfen der Nachprüfung NP-Betrieb (zu B09)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

TAG = "2034-03-14"
TAG_START = datetime(2034, 3, 14, tzinfo=UTC).timestamp()
MITTAG = TAG_START + 12 * 3600
BUDGET = 5.0

# Neuer Befund der Nachprüfung: Der Test behauptet die zugesagte Eigenschaft und schlägt erwartet fehl
# (xfail strict). Ist der Befund behoben, meldet pytest XPASS als Fehler und die Marke kann weg.
np_befund = lambda nr, text: pytest.mark.xfail(strict=True, reason=f"{nr}: {text}")  # noqa: E731


class Uhr:
    def __init__(self, start: float) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def vor(self, seconds: float) -> None:
        self.t += seconds


def offen_key(key: str) -> str:
    return key.replace("budget:spent:", "budget:reserviert:", 1)
