"""Gemeinsame Test-Bausteine. Alle Tests laufen im Mock-Modus.

Standard: fakeredis (kein Dienst nötig). Mit TEST_REDIS_URL läuft dieselbe Suite gegen echtes
Redis (`make test-int`), damit das Verhalten der Streams nicht nur gegen die Nachbildung geprüft ist.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time

import pytest

from src.core.agent import Context
from src.core.bus import Bus
from src.core.clock import SimClock
from src.core.config import load_settings
from src.core.engine import Engine
from src.core.limits import Limits
from src.core.llm import LLM
from src.core.playbook import load_playbooks
from src.core.registry import GROUPS, load_registry
from src.core.runner import Supervisor
from src.core.store import Store


@pytest.fixture
async def redis():
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        from redis.asyncio import Redis

        client = Redis.from_url(url, decode_responses=True)
        await client.flushdb()
    else:
        import fakeredis

        client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    with contextlib.suppress(Exception):
        await client.flushdb()
    await client.aclose()


@pytest.fixture
def settings(tmp_path):
    return load_settings(
        db_path=str(tmp_path / "test.db"),
        llm_mode="mock",
        daily_budget_usd=5.0,
        cases_per_hour=0,
        time_factor=1.0,
        max_retries=3,
        retry_base_s=0.01,
        step_timeout_s=5.0,
        heartbeat_s=0.05,
        stale_after_s=0.4,
        claim_idle_ms=100,
        gold_path=str(tmp_path / "gold.jsonl"),
    )


def make_ctx(settings, redis, store=None, clock=None, **extras) -> Context:
    store = store or Store(settings.db_path)
    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)
    return Context(
        settings=settings,
        redis=redis,
        bus=Bus(redis),
        store=store,
        clock=clock or SimClock(factor=settings.time_factor),
        limits=limits,
        llm=LLM(settings, store, limits),
        registry=load_registry(settings.registry_path),
        read_block_ms=20,
        extras={"engine_tick_s": 0.05, "status_interval_s": 0.2, "grace_s": 1.0, **extras},
    )


@pytest.fixture
def ctx(settings, redis):
    context = make_ctx(settings, redis)
    yield context
    context.store.close()


async def wait_for(predicate, max_s: float = 8.0, interval: float = 0.02):
    """Wartet, bis predicate() wahr ist (auch async). Schlägt nach max_s Sekunden fehl."""
    deadline = time.monotonic() + max_s
    while time.monotonic() < deadline:
        value = predicate()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        await asyncio.sleep(interval)
    raise AssertionError("Bedingung nicht rechtzeitig erfüllt")


class Net:
    """Das ganze Netzwerk in einem Prozess: Engine plus ein Supervisor je Gruppe."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
        self.supervisors = {group: Supervisor(ctx, group) for group in GROUPS}
        self.tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        self.tasks = [asyncio.create_task(self.engine.run())]
        self.tasks += [asyncio.create_task(s.run()) for s in self.supervisors.values()]
        await wait_for(lambda: sum(len(s.tasks) for s in self.supervisors.values()) == 40)

    async def stop(self) -> None:
        self.engine.stop()
        for supervisor in self.supervisors.values():
            supervisor.stop()
        _done, pending = await asyncio.wait(self.tasks, timeout=5)
        for task in pending:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)


@pytest.fixture
async def net(ctx):
    network = Net(ctx)
    await network.start()
    yield network
    await network.stop()
