"""Gemeinsame Fixtures der Prüfer-Tests B09 (T26). Ergänzt `tests/conftest.py`."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.limits import Limits
from src.core.llm import LLM
from tests.conftest import make_ctx

from .hilfen import MITTAG, TAG, Uhr


@pytest.fixture
def welt(settings, redis):
    """Kontext mit stellbarer Uhr für Limits und Betriebsagenten; Pausen von llm.call werden notiert."""
    uhr = Uhr(MITTAG)
    ctx = make_ctx(settings, redis, time_fn=uhr)
    ctx.limits = Limits(redis, settings.daily_budget_usd, time_fn=uhr)
    pausen: list[float] = []

    async def notiere(seconds: float) -> None:
        pausen.append(seconds)

    ctx.llm = LLM(settings, ctx.store, ctx.limits, sleep=notiere)
    yield SimpleNamespace(
        ctx=ctx, uhr=uhr, pausen=pausen, redis=redis, key=f"budget:spent:{TAG}", settings=settings
    )
    ctx.store.close()
