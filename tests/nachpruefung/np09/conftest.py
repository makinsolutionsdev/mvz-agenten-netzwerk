"""Fixtures der Nachprüfung NP-Betrieb. Anders als die Vorrichtung von B09 baut `welt` die Grenzen
so, wie `runner.build_context` es im Betrieb tut: mit `max_throttle_s = step_timeout_s / 2`."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.core.limits import Limits
from src.core.llm import LLM
from tests.conftest import make_ctx

from .hilfen_np import MITTAG, TAG, Uhr


@pytest.fixture
def welt(settings, redis):
    uhr = Uhr(MITTAG)
    ctx = make_ctx(settings, redis, time_fn=uhr)
    ctx.limits = Limits(
        redis, settings.daily_budget_usd, time_fn=uhr, max_throttle_s=settings.step_timeout_s / 2
    )
    pausen: list[float] = []

    async def notiere(seconds: float) -> None:
        pausen.append(seconds)

    ctx.llm = LLM(settings, ctx.store, ctx.limits, sleep=notiere)
    yield SimpleNamespace(
        ctx=ctx, uhr=uhr, pausen=pausen, redis=redis, key=f"budget:spent:{TAG}", settings=settings
    )
    ctx.store.close()
