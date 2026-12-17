"""Hilfen der Prüfer-Tests B09 (T26)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest


TAG = "2033-06-07"
TAG_START = datetime(2033, 6, 7, tzinfo=UTC).timestamp()
MITTAG = TAG_START + 12 * 3600
BUDGET = 5.0

# Kennzeichnung bestätigter Befunde: Der Test behauptet die zugesagte Eigenschaft und schlägt
# erwartet fehl. Nach einer Behebung meldet pytest XPASS(strict) = rot, dann kann die Marke weg.
befund = lambda nr, text: pytest.mark.xfail(strict=True, reason=f"{nr}: {text}")  # noqa: E731


class Uhr:
    def __init__(self, start: float) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def vor(self, seconds: float) -> None:
        self.t += seconds
