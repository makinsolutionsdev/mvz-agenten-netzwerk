"""Der Dauerlauf greift nicht ein. Zwei Belege:

1. statisch: Im Quelltext von `src/dauerlauf/` steht kein schreibender Aufruf an Redis oder den Store und kein
   schreibendes SQL;
2. im Lauf: Redis und Store werden durch Stellvertreter ersetzt, die nur reine Lesebefehle durchlassen und jeden
   anderen Zugriff festhalten. Ein kurzer Lauf gegen das Netz darf keinen solchen Zugriff haben. Damit sind auch
   die wiederverwendeten Prüfungen aus `src/chaos/` erfasst, soweit der Dauerlauf sie aufruft.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from src.core.bus import Bus
from src.dauerlauf.ablauf import beobachte
from tests.dauerlauf.conftest import bereit, still

PAKET = Path(__file__).resolve().parents[2] / "src" / "dauerlauf"

LESEBEFEHLE = {
    "get",
    "mget",
    "exists",
    "ttl",
    "type",
    "keys",
    "scan_iter",
    "hget",
    "hgetall",
    "hkeys",
    "smembers",
    "scard",
    "sismember",
    "lrange",
    "llen",
    "zrange",
    "zrangebyscore",
    "zcard",
    "zscore",
    "xrange",
    "xrevrange",
    "xlen",
    "xinfo_groups",
    "xinfo_stream",
    "xinfo_consumers",
    "xpending",
    "xpending_range",
}

SCHREIBEND = re.compile(
    r"\.(set|setex|setnx|getset|getdel|delete|unlink|expire|pexpire|persist|rename|incr\w*|decr\w*|"
    r"hset\w*|hdel|hincr\w*|sadd|srem|spop|smove|lpush\w*|rpush\w*|lpop|rpop|lrem|ltrim|lset|linsert|"
    r"zadd|zrem\w*|zincrby|zpop\w*|xadd|xdel|xack|xclaim|xautoclaim|xtrim|xgroup_\w+|xreadgroup|"
    r"publish|eval|evalsha|flushdb|flushall|"
    r"set_case_state|create_case|save_step|add_human_review|decide_review|add_dead_letter|set_agent_status|"
    r"add_orchestrator_decision|log_llm_call|audit|new_case|send_task|schedule|emit|_exec|execute\w*)\("
)
SQL_SCHREIBEND = re.compile(r"\b(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE)\b")


def test_quelltext_enthaelt_keinen_schreibenden_aufruf():
    dateien = sorted(PAKET.glob("*.py"))
    assert {d.name for d in dateien} >= {"__main__.py", "ablauf.py", "bericht.py"}
    funde = []
    for datei in dateien:
        for nr, zeile in enumerate(datei.read_text(encoding="utf-8").splitlines(), 1):
            if SCHREIBEND.search(zeile) or SQL_SCHREIBEND.search(zeile):
                funde.append(f"{datei.name}:{nr}: {zeile.strip()}")
    assert not funde, funde


def test_muster_finden_schreibende_aufrufe():
    """Gegenprobe: Die Muster erkennen, was sie erkennen sollen."""
    for zeile in (
        "await ctx.redis.xadd(EVENTS, {})",
        "await redis.rpush(control_key(g), x)",
        "await ctx.redis.set(ANCHOR_KEY, x)",
        "ctx.store.set_case_state(c, now_sim=0)",
        "await ctx.bus.emit(event)",
    ):
        assert SCHREIBEND.search(zeile), zeile
    assert SQL_SCHREIBEND.search("UPDATE human_review SET status='freigegeben'")
    assert not SCHREIBEND.search("await redis.get(INTAKE_PAUSE_KEY)")
    assert not SCHREIBEND.search("out.setdefault(k, {})")


class Protokoll:
    def __init__(self) -> None:
        self.lesend: set[str] = set()
        self.verboten: list[str] = []
        self.sql: list[str] = []


class LesePipeline:
    def __init__(self, inner, protokoll: Protokoll) -> None:
        self._inner = inner
        self._p = protokoll

    async def __aenter__(self):
        await self._inner.__aenter__()
        return self

    async def __aexit__(self, *args):
        return await self._inner.__aexit__(*args)

    async def execute(self):
        return await self._inner.execute()

    def __getattr__(self, name):
        if name not in LESEBEFEHLE:
            self._p.verboten.append(f"pipeline.{name}")
            raise AssertionError(f"Dauerlauf ruft in einer Pipeline {name} auf")
        self._p.lesend.add(f"pipeline.{name}")
        return getattr(self._inner, name)


class LeseRedis:
    def __init__(self, inner, protokoll: Protokoll) -> None:
        self._inner = inner
        self._p = protokoll

    def pipeline(self, *args, **kwargs):
        return LesePipeline(self._inner.pipeline(*args, **kwargs), self._p)

    def __getattr__(self, name):
        if name not in LESEBEFEHLE:
            self._p.verboten.append(name)
            raise AssertionError(f"Dauerlauf ruft Redis.{name} auf")
        self._p.lesend.add(name)
        return getattr(self._inner, name)


class LeseStore:
    def __init__(self, inner, protokoll: Protokoll) -> None:
        self._inner = inner
        self._p = protokoll

    def _pruefe(self, sql: str) -> None:
        self._p.sql.append(sql)
        if not sql.lstrip().upper().startswith("SELECT"):
            self._p.verboten.append(f"SQL: {sql[:60]}")
            raise AssertionError(f"Dauerlauf schreibt in den Store: {sql[:60]}")

    def query(self, sql: str, params: tuple = ()):
        self._pruefe(sql)
        return self._inner.query(sql, params)

    def one(self, sql: str, params: tuple = ()):
        self._pruefe(sql)
        return self._inner.one(sql, params)

    def __getattr__(self, name):
        self._p.verboten.append(f"store.{name}")
        raise AssertionError(f"Dauerlauf ruft Store.{name} auf")


async def test_lauf_liest_nur(net, ctx):
    await bereit(ctx)
    protokoll = Protokoll()
    lesend = LeseRedis(ctx.redis, protokoll)
    nur_lesen = dataclasses.replace(ctx, redis=lesend, bus=Bus(lesend), store=LeseStore(ctx.store, protokoll))
    lauf = await beobachte(nur_lesen, dauer_s=3.0, intervall_s=1.0, settle_s=3.0, log=still)
    assert protokoll.verboten == []
    assert len(lauf.pruefungen) == 7 and len(lauf.stichproben) >= 3
    # Der Lauf hat wirklich gelesen, auch die Wege der wiederverwendeten Chaos-Prüfungen.
    assert {
        "get",
        "xinfo_groups",
        "xrange",
        "zrange",
        "zcard",
        "hgetall",
        "xpending_range",
    } <= protokoll.lesend
    assert protokoll.sql and all(s.lstrip().upper().startswith("SELECT") for s in protokoll.sql)
