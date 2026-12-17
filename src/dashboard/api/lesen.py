"""Lesender Zugriff auf Redis.

Die App spricht Redis ausschließlich über `NurLesen` an. Die Fassade reicht nur lesende Befehle
durch (GET, MGET, HGETALL, XLEN, XINFO GROUPS, XPENDING, XRANGE, XREVRANGE, ZCARD); jeder andere
Zugriff scheitert sofort mit AttributeError. Schreibende Befehle sind damit nicht nur unterlassen,
sondern aus diesem Paket heraus nicht erreichbar.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from typing import Any

from redis.exceptions import ResponseError

from src.core.agent import hb_key
from src.core.bus import DELAYED, EVENTS, agent_stream, group_name
from src.core.clock import ANCHOR_KEY
from src.core.limits import Limits
from src.core.messages import OPS_ALERT
from src.core.registry import Registry
from src.dashboard.api.daten import iso

ERLAUBT = frozenset(
    {"get", "mget", "hgetall", "xlen", "xinfo_groups", "xpending", "xrange", "xrevrange", "zcard"}
)
KEIN_LEBENSZEICHEN = "kein Lebenszeichen"
BACKPRESSURE_KEY = "ops:backpressure"
# Obergrenze beim Nachzählen, falls Redis für eine Gruppe keinen `lag` nennt.
LAG_ZAEHLGRENZE = 10_000
# So viele Einträge von stream:events werden für /api/alerts höchstens rückwärts durchsucht.
ALERT_SUCHTIEFE = 5_000
ALERT_BLOCK = 500
PARALLEL = 8


class NurLesen:
    def __init__(self, redis) -> None:
        self._redis = redis

    def __getattr__(self, name: str):
        if name not in ERLAUBT:
            raise AttributeError(f"Das Dashboard liest nur: Redis-Befehl {name!r} ist nicht erlaubt")
        return getattr(self._redis, name)


def _text(value: Any) -> Any:
    return value.decode() if isinstance(value, bytes) else value


def _json(raw: Any) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(_text(raw), parse_constant=lambda _name: None)
    except (TypeError, ValueError):
        return None


def _next_id(stream_id: str) -> str:
    """Kleinste Stream-ID nach `stream_id` (statt der Schreibweise mit Klammer, die nicht jede
    Redis-Nachbildung kennt)."""
    ms, _, seq = stream_id.partition("-")
    return f"{ms}-{int(seq or 0) + 1}"


# -- Uhr -------------------------------------------------------------------------------------
async def sim_time(r: NurLesen, factor: float, now: float | None = None) -> str | None:
    """Simulierte Zeit aus dem gemeinsamen Anker. Nur GET: Anders als `SimClock.shared` wird kein
    Anker gesetzt. Ohne Anker (Netz lief noch nie) gibt es keine simulierte Zeit: None."""
    anchor = _json(await r.get(ANCHOR_KEY))
    if not isinstance(anchor, dict):
        return None
    try:
        real, sim = float(anchor["real"]), float(anchor["sim"])
    except (KeyError, TypeError, ValueError):
        return None
    now = time.time() if now is None else now
    return iso(sim + (now - real) * factor)


# -- Lebenszeichen ---------------------------------------------------------------------------
async def heartbeats(r: NurLesen, registry: Registry) -> dict[str, list[dict[str, Any]]]:
    """Je Agent die vorhandenen Lebenszeichen aller Replikate (ein MGET für alle)."""
    keys: list[str] = []
    owner: list[str] = []
    for spec in registry.agents:
        for replica in range(spec.replicas):
            keys.append(hb_key(spec.name, replica))
            owner.append(spec.name)
    beats: dict[str, list[dict[str, Any]]] = {spec.name: [] for spec in registry.agents}
    if not keys:
        return beats
    for name, raw in zip(owner, await r.mget(keys), strict=True):
        beat = _json(raw)
        if isinstance(beat, dict) and isinstance(beat.get("ts"), int | float):
            beats[name].append(beat)
    return beats


def is_fresh(beat: dict[str, Any], now: float, stale_after_s: float) -> bool:
    return now - beat["ts"] <= stale_after_s


# -- Streams ---------------------------------------------------------------------------------
async def stream_stats(r: NurLesen, agent: str, with_length: bool = True) -> dict[str, Any]:
    """Länge, unbestätigte Nachrichten und Rückstau des Streams eines Agenten.

    Rückstau wie `Bus.backlog`: noch nicht zugestellt (`lag`) plus unbestätigt (`pending`).
    Zwei Fälle behandelt diese Funktion genauer als `Bus.backlog`, damit das Dashboard keinen
    Rückstau unterschlägt: Nennt Redis keinen `lag`, werden die Einträge hinter der zuletzt
    zugestellten ID gezählt (XRANGE, begrenzt). Gibt es den Stream, aber die Gruppe noch nicht,
    zählt die ganze Länge als Rückstau.
    """
    stream, group = agent_stream(agent), group_name(agent)
    stats = {"agent": agent, "length": 0, "pending": 0, "backlog": 0}
    length: int | None = None
    if with_length:
        length = stats["length"] = int(await r.xlen(stream))
    try:
        groups = await r.xinfo_groups(stream)
    except ResponseError:
        return stats  # Stream gibt es nicht
    for info in groups:
        if not isinstance(info, dict) or _text(info.get("name")) != group:
            continue
        pending = int(info.get("pending") or 0)
        lag = info.get("lag")
        if lag is None:
            last = _text(info.get("last-delivered-id")) or "0-0"
            lag = len(await r.xrange(stream, min=_next_id(last), max="+", count=LAG_ZAEHLGRENZE))
        stats["pending"] = pending
        stats["backlog"] = int(lag) + pending
        return stats
    if length is None:
        length = int(await r.xlen(stream))
    stats["backlog"] = length
    return stats


async def all_stream_stats(r: NurLesen, registry: Registry, with_length: bool = True) -> list[dict[str, Any]]:
    """Kennzahlen aller Agenten-Streams, höchstens PARALLEL Abfragen gleichzeitig."""
    gate = asyncio.Semaphore(PARALLEL)

    async def one(name: str) -> dict[str, Any]:
        async with gate:
            return await stream_stats(r, name, with_length)

    return list(await asyncio.gather(*(one(spec.name) for spec in registry.agents)))


async def queues(r: NurLesen, registry: Registry) -> dict[str, Any]:
    agents = await all_stream_stats(r, registry)
    return {
        "agents": agents,
        "events_length": int(await r.xlen(EVENTS)),
        "delayed": int(await r.zcard(DELAYED)),
    }


async def backpressure(r: NurLesen, registry: Registry, schwelle: int) -> dict[str, Any]:
    """Stand des Watchdogs aus `ops:backpressure`, wenn vorhanden und lesbar; sonst aus dem größten
    Rückstau berechnet (gleiche Regel wie `Context.overloaded`: Rückstau >= Schwelle)."""
    stand = _json(await r.get(BACKPRESSURE_KEY))
    if isinstance(stand, dict):
        try:
            return {
                "aktiv": bool(stand["aktiv"]),
                "max_backlog": int(stand["max_backlog"]),
                "schwelle": int(stand["schwelle"]),
            }
        except (KeyError, TypeError, ValueError):
            pass
    stats = await all_stream_stats(r, registry, with_length=False)
    worst = max((s["backlog"] for s in stats), default=0)
    return {"aktiv": worst >= schwelle, "max_backlog": worst, "schwelle": schwelle}


# -- Kosten ----------------------------------------------------------------------------------
async def budget(r: NurLesen, daily_budget_usd: float) -> dict[str, Any]:
    """Tageszähler und Stufe über `Limits.spent` und `Limits.budget_level` (beide nur GET).
    Ist der Zähler unlesbar, meldet `Limits` unendlich und Stufe `stopp`; in der Antwort steht
    dann `spent_usd: null` und `share: null`, weil JSON kein Unendlich kennt."""
    limits = Limits(r, daily_budget_usd)
    spent = await limits.spent()
    level = await limits.budget_level()
    lesbar = math.isfinite(spent)
    gueltig = math.isfinite(daily_budget_usd) and daily_budget_usd > 0
    return {
        "spent_usd": spent if lesbar else None,
        "budget_usd": daily_budget_usd,
        "share": spent / daily_budget_usd if lesbar and gueltig else None,
        "level": level,
    }


# -- Meldungen -------------------------------------------------------------------------------
async def alerts(r: NurLesen, limit: int) -> list[dict[str, Any]]:
    """Die letzten `ops.alert`-Ereignisse, neueste zuerst. Durchsucht rückwärts höchstens
    ALERT_SUCHTIEFE Einträge von stream:events; ältere Meldungen erscheinen nicht."""
    found: list[dict[str, Any]] = []
    upper = "+"
    seen = 0
    while len(found) < limit and seen < ALERT_SUCHTIEFE:
        block = await r.xrevrange(EVENTS, max=upper, min="-", count=ALERT_BLOCK)
        fresh = [(msg_id, fields) for msg_id, fields in block if _text(msg_id) != upper]
        if not fresh:
            break
        for _msg_id, fields in fresh:
            seen += 1
            raw = next((v for k, v in (fields or {}).items() if _text(k) == "data"), None)
            event = _json(raw)
            if isinstance(event, dict) and event.get("type") == OPS_ALERT:
                found.append(
                    {
                        "ts_real": event.get("ts_real"),
                        "agent": event.get("agent", ""),
                        "data": event.get("data"),
                    }
                )
                if len(found) >= limit:
                    break
        upper = _text(fresh[-1][0])
    return found
