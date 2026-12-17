"""Grenzen für Modellaufrufe: Tagesbudget, Rate-Limit, Circuit Breaker.

Der Zustand liegt in Redis, damit er prozessübergreifend gilt. `llm.call` prüft und bucht hier
selbst. Die Betriebsagenten kosten-waechter und rate-limiter sind die Regler darüber: Sie
beobachten, stellen Drosselstufe und Rate ein und melden Ereignisse. Fällt ein Regler aus,
gelten die harten Grenzen weiter (fail-closed), weil sie hier berechnet werden.

Schlüssel (Vertrag für die Betriebsagenten):
  budget:spent:<YYYY-MM-DD>   Float, heute gebuchte Kosten in USD (echter UTC-Tag)
  budget:delay                Float, Verzögerung in Sekunden je Aufruf bei Drosselung (Regler)
  rl:config                   Hash rate (Aufrufe/s), burst
  rl:bucket                   Hash tokens, ts
  rl:backoff_until            Float, echter Zeitstempel; bis dahin keine Aufrufe (nach 429/529)
  rl:hits                     Liste der letzten 429/529-Treffer (JSON), für den Regler
  cb:<modell>:fails           Zähler aufeinanderfolgender Fehler
  cb:<modell>:open_until      Float, echter Zeitstempel; bis dahin ist der Breaker offen
  chaos:llm429_until          Float; im Mock-Modus antwortet das Modell bis dahin mit 429
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

THROTTLE_AT = 0.8
DEFAULT_RATE = 5.0
DEFAULT_BURST = 10.0
BREAKER_THRESHOLD = 5
BREAKER_OPEN_S = 30.0

_BUCKET_LUA = """
local d = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local rate = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local tokens = tonumber(d[1])
local ts = tonumber(d[2])
if tokens == nil then tokens = cap end
if ts == nil then ts = now end
tokens = math.min(cap, tokens + math.max(0, now - ts) * rate)
local wait = 0
if tokens >= 1 then
  tokens = tokens - 1
else
  wait = (1 - tokens) / rate
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('EXPIRE', KEYS[1], 3600)
return tostring(wait)
"""


class LLMUnavailable(Exception):
    """Vorübergehend kein Modellaufruf möglich. Kein Fehler des Schritts: Der Agent wartet und
    versucht es erneut, ohne einen Wiederholungsversuch zu verbrauchen."""

    status = "gedrosselt"

    def __init__(self, reason: str, retry_after: float = 5.0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


class BudgetStopped(LLMUnavailable):
    """Tagesbudget ausgeschöpft: harter LLM-Stopp bis zum nächsten Tag."""


class RateLimited(LLMUnavailable):
    """Rate-Limit (eigener Token-Bucket oder 429/529 der API)."""


class CircuitOpen(LLMUnavailable):
    """Zu viele Fehler in Folge bei diesem Modell."""


def _num(value, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bytes):
        value = value.decode()
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class Limits:
    def __init__(self, redis, daily_budget_usd: float, time_fn=time.time) -> None:
        self.redis = redis
        self.daily_budget = daily_budget_usd
        self._time = time_fn

    # -- Budget ----------------------------------------------------------------------------
    def day(self) -> str:
        return datetime.fromtimestamp(self._time(), UTC).strftime("%Y-%m-%d")

    def budget_key(self) -> str:
        return f"budget:spent:{self.day()}"

    async def spent(self) -> float:
        return _num(await self.redis.get(self.budget_key()))

    async def budget_level(self) -> str:
        """normal | drossel (ab 80 %) | stopp (ab 100 %)."""
        if self.daily_budget <= 0:
            return "stopp"
        share = await self.spent() / self.daily_budget
        if share >= 1.0:
            return "stopp"
        if share >= THROTTLE_AT:
            return "drossel"
        return "normal"

    async def check_budget(self) -> str:
        level = await self.budget_level()
        if level == "stopp":
            raise BudgetStopped(
                f"Tagesbudget {self.daily_budget:.2f} USD ausgeschöpft, LLM-Stopp", retry_after=30.0
            )
        return level

    async def throttle_delay(self) -> float:
        return _num(await self.redis.get("budget:delay"), 2.0)

    async def book(self, cost_usd: float) -> float:
        key = self.budget_key()
        total = await self.redis.incrbyfloat(key, cost_usd)
        await self.redis.expire(key, 3 * 86400)
        return _num(total)

    # -- Rate-Limit ------------------------------------------------------------------------
    async def rate_config(self) -> tuple[float, float]:
        cfg = await self.redis.hgetall("rl:config")
        cfg = {(k.decode() if isinstance(k, bytes) else k): v for k, v in cfg.items()}
        return max(0.01, _num(cfg.get("rate"), DEFAULT_RATE)), max(1.0, _num(cfg.get("burst"), DEFAULT_BURST))

    async def take_token(self) -> float:
        """Nimmt ein Token. Gibt 0 zurück oder die Wartezeit in Sekunden, wenn keines frei ist.
        Während eines Backoff-Fensters nach 429/529 wird RateLimited ausgelöst."""
        now = self._time()
        backoff_until = _num(await self.redis.get("rl:backoff_until"))
        if backoff_until > now:
            raise RateLimited("Backoff nach 429/529", retry_after=backoff_until - now)
        rate, burst = await self.rate_config()
        wait = await self.redis.eval(_BUCKET_LUA, 1, "rl:bucket", rate, burst, now)
        return _num(wait)

    async def report_rate_limit(self, model: str, status: int, retry_after: float) -> None:
        """Von llm.call bei 429/529 aufgerufen: Backoff-Fenster für alle Prozesse setzen."""
        now = self._time()
        until = max(_num(await self.redis.get("rl:backoff_until")), now + max(1.0, retry_after))
        await self.redis.set("rl:backoff_until", until, ex=3600)
        await self.redis.lpush(
            "rl:hits", json.dumps({"ts": now, "model": model, "status": status, "retry_after": retry_after})
        )
        await self.redis.ltrim("rl:hits", 0, 199)

    # -- Circuit Breaker -------------------------------------------------------------------
    async def breaker_check(self, model: str) -> None:
        open_until = _num(await self.redis.get(f"cb:{model}:open_until"))
        now = self._time()
        if open_until > now:
            raise CircuitOpen(f"Circuit Breaker für {model} offen", retry_after=open_until - now)

    async def breaker_success(self, model: str) -> None:
        await self.redis.delete(f"cb:{model}:fails")

    async def breaker_failure(self, model: str) -> bool:
        """Zählt einen Fehler. True, wenn der Breaker dadurch öffnet."""
        fails = int(await self.redis.incr(f"cb:{model}:fails"))
        await self.redis.expire(f"cb:{model}:fails", 300)
        if fails >= BREAKER_THRESHOLD:
            await self.redis.set(f"cb:{model}:open_until", self._time() + BREAKER_OPEN_S, ex=600)
            await self.redis.delete(f"cb:{model}:fails")
            return True
        return False

    # -- Chaos (nur Mock-Modus) ------------------------------------------------------------
    async def chaos_429_active(self) -> bool:
        return _num(await self.redis.get("chaos:llm429_until")) > self._time()
