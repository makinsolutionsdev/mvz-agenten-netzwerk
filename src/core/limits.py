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
import math
import time
from datetime import UTC, datetime

THROTTLE_AT = 0.8
DEFAULT_RATE = 5.0
DEFAULT_BURST = 10.0
BREAKER_THRESHOLD = 5
BREAKER_OPEN_S = 30.0

MAX_WAIT_S = 2.0
MIN_THROTTLE_S = 0.2
MAX_THROTTLE_S = 60.0
# Die Vorgabe ist zugleich die Obergrenze: Ein Regler darf die Bremse anziehen, nie lockern (B09-4).
MAX_RATE = DEFAULT_RATE
MAX_BURST = DEFAULT_BURST

# Nimmt immer ein Token, auch auf Vorschuss: Der Bucket darf ins Minus, die Wartezeit ist die
# Schuld geteilt durch die Rate. Wer warten muss, hat sein Token also schon bezahlt. Wird die
# Wartezeit zu lang, wird nichts abgebucht und der Aufrufer bekommt die Wartezeit zurück.
_BUCKET_LUA = """
local d = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local rate = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local max_wait = tonumber(ARGV[4])
local tokens = tonumber(d[1])
local ts = tonumber(d[2])
if tokens == nil then tokens = cap end
if ts == nil then ts = now end
tokens = math.min(cap, tokens + math.max(0, now - ts) * rate)
local after = tokens - 1
local wait = 0
local taken = 1
if after < 0 then
  wait = -after / rate
  if wait > max_wait then
    taken = 0
    after = tokens
  end
end
redis.call('HSET', KEYS[1], 'tokens', tostring(after), 'ts', tostring(now))
redis.call('EXPIRE', KEYS[1], 3600)
return {tostring(wait), taken}
"""

# Prüfen und Reservieren in einem Schritt: Jeder Aufruf bucht seine Obergrenze vorab atomar.
# KEYS[1] Tageszähler (Verbrauch + offene Reservierungen), KEYS[2] Summe offener Reservierungen.
# Passt die Obergrenze nicht mehr ganz hinein, darf trotzdem EIN Aufruf laufen, solange das Budget
# nicht erreicht und keine andere Reservierung offen ist. Sonst wäre bei einer Obergrenze von
# max_tokens schon weit vor 100 % Schluss und ein kleines Budget gar nicht nutzbar (B02-N5).
# Folge: Das Budget kann um höchstens die Obergrenze eines einzelnen Aufrufs überzogen werden.
_RESERVE_LUA = """
local spent = tonumber(redis.call('GET', KEYS[1]) or '0')
if spent == nil then return 0 end
local open = tonumber(redis.call('GET', KEYS[2]) or '0') or 0
local amount = tonumber(ARGV[1])
local budget = tonumber(ARGV[2])
if spent + amount > budget and not (spent < budget and open <= 0.0000001) then return 0 end
redis.call('INCRBYFLOAT', KEYS[1], amount)
redis.call('EXPIRE', KEYS[1], 259200)
redis.call('INCRBYFLOAT', KEYS[2], amount)
redis.call('EXPIRE', KEYS[2], 900)
return 1
"""

# Reservierung durch die tatsächlichen Kosten ersetzen. Der Zähler wird dabei nie negativ: Ging er
# während des Aufrufs verloren (Redis geleert), zählen ab dann die tatsächlichen Kosten (B02-N4).
_SETTLE_LUA = """
local reserved = tonumber(ARGV[1])
local actual = tonumber(ARGV[2])
local value
if redis.call('EXISTS', KEYS[1]) == 0 then
  value = actual
else
  local raw = redis.call('GET', KEYS[1])
  local cur = tonumber(raw)
  -- Lua liest auch Hexadezimalzahlen ('0x1'), Python nicht: gilt hier wie dort als unlesbar (NP09-5).
  if type(raw) == 'string' and string.find(raw, '[xX]') then cur = nil end
  -- Unlesbarer oder negativer Zähler gilt als ausgeschöpft (fail-closed). Eine Abrechnung darf
  -- diesen Stopp nicht aufheben (B09-12): Zähler bleibt, wie er ist.
  if cur == nil or cur < 0 or cur ~= cur then return 'unveraendert' end
  value = cur + actual - reserved
end
if value < 0 then value = 0 end
redis.call('SET', KEYS[1], tostring(value), 'EX', 259200)
local open = (tonumber(redis.call('GET', KEYS[2]) or '0') or 0) - reserved
if open <= 0.0000001 then redis.call('DEL', KEYS[2]) else redis.call('SET', KEYS[2], tostring(open), 'EX', 900) end
return tostring(value)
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


def _open_key(budget_key: str) -> str:
    return budget_key.replace("budget:spent:", "budget:reserviert:", 1)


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
    def __init__(
        self, redis, daily_budget_usd: float, time_fn=time.time, max_throttle_s: float = MAX_THROTTLE_S
    ) -> None:
        self.redis = redis
        self.daily_budget = daily_budget_usd
        self._time = time_fn
        self.max_throttle_s = max(MIN_THROTTLE_S, min(MAX_THROTTLE_S, max_throttle_s))
        # Obergrenzen für rl:config. Nur im Code verstellbar (Tests mit vielen Aufrufen), nie über Redis.
        self.max_rate = MAX_RATE
        self.max_burst = MAX_BURST

    # -- Budget ----------------------------------------------------------------------------
    def day(self) -> str:
        return datetime.fromtimestamp(self._time(), UTC).strftime("%Y-%m-%d")

    def budget_key(self) -> str:
        return f"budget:spent:{self.day()}"

    async def spent(self) -> float:
        """Heute gebuchte Kosten. Ein unlesbarer Zähler zählt als ausgeschöpft (fail-closed)."""
        raw = await self.redis.get(self.budget_key())
        if raw is None:
            return 0.0
        value = _num(raw, math.inf)
        return value if math.isfinite(value) and value >= 0 else math.inf

    async def budget_level(self) -> str:
        """normal | drossel (ab 80 %) | stopp (ab 100 %)."""
        if not math.isfinite(self.daily_budget) or self.daily_budget <= 0:
            return "stopp"  # 0, negativ, nan oder inf: kein gültiges Budget, also kein Aufruf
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
        # Der Regler kann die Verzögerung erhöhen, aber nicht abschalten.
        delay = _num(await self.redis.get("budget:delay"), 2.0)
        if math.isnan(delay):
            delay = MIN_THROTTLE_S
        # Obergrenze deutlich unter dem Schritt-Timeout, sonst endet Drosselung im Dead Letter (B09-5).
        return min(self.max_throttle_s, max(MIN_THROTTLE_S, delay))

    async def reserve(self, amount_usd: float, key: str | None = None) -> bool:
        """Reserviert einen Betrag gegen das Tagesbudget. False, wenn er nicht mehr hineinpasst.
        `key` ist der Tagesschlüssel, den der Aufrufer sich für die Abrechnung merkt."""
        if not math.isfinite(self.daily_budget) or self.daily_budget <= 0:
            return False
        if await self.spent() == math.inf:
            return False
        key = key or self.budget_key()
        return bool(
            await self.redis.eval(_RESERVE_LUA, 2, key, _open_key(key), amount_usd, self.daily_budget)
        )

    async def settle(self, reserved_usd: float, actual_usd: float, key: str | None = None) -> None:
        """Ersetzt eine Reservierung durch die tatsächlichen Kosten, auf dem Tagesschlüssel der
        Reservierung. Ohne `key` träfe eine Abrechnung nach Mitternacht UTC den neuen Tag, dessen
        Zähler dadurch negativ würde und als ausgeschöpft gälte (B07-K1)."""
        key = key or self.budget_key()
        await self.redis.eval(_SETTLE_LUA, 2, key, _open_key(key), reserved_usd, actual_usd)

    async def book(self, cost_usd: float) -> float:
        key = self.budget_key()
        total = await self.redis.incrbyfloat(key, cost_usd)
        await self.redis.expire(key, 3 * 86400)
        return _num(total)

    # -- Rate-Limit ------------------------------------------------------------------------
    async def rate_config(self) -> tuple[float, float]:
        cfg = await self.redis.hgetall("rl:config")
        cfg = {(k.decode() if isinstance(k, bytes) else k): v for k, v in cfg.items()}
        # Unter- und Obergrenzen im Kern: Ein Regler (oder ein Fehler in ihm) kann die Bremse
        # verstellen, aber nicht abschalten (B09-4). nan und inf fallen auf die Vorgabe zurück.
        rate = _num(cfg.get("rate"), DEFAULT_RATE)
        burst = _num(cfg.get("burst"), DEFAULT_BURST)
        rate = rate if math.isfinite(rate) else DEFAULT_RATE
        burst = burst if math.isfinite(burst) else DEFAULT_BURST
        return min(self.max_rate, max(0.01, rate)), min(self.max_burst, max(1.0, burst))

    async def take_token(self) -> float:
        """Nimmt ein Token und gibt die Wartezeit zurück, die der Aufrufer davor einhalten muss
        (0 = sofort). Ist der Bucket zu weit im Minus oder läuft ein Backoff-Fenster nach
        429/529, wird RateLimited ausgelöst und kein Token genommen."""
        now = self._time()
        backoff_until = _num(await self.redis.get("rl:backoff_until"))
        if backoff_until > now:
            raise RateLimited("Backoff nach 429/529", retry_after=backoff_until - now)
        rate, burst = await self.rate_config()
        wait, taken = await self.redis.eval(_BUCKET_LUA, 1, "rl:bucket", rate, burst, now, MAX_WAIT_S)
        if not int(taken):
            raise RateLimited("Aufrufrate ausgeschöpft", retry_after=_num(wait))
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
    async def breaker_check(self, model: str) -> bool:
        """Offen: kein Aufruf. Danach halb offen: genau ein Probeaufruf darf durch; scheitert
        er, öffnet der Breaker sofort wieder, gelingt er, schließt er. True heißt: Dieser Aufruf
        ist der Probeaufruf und muss den Platz am Ende zurückgeben (`breaker_release`), falls er
        weder Erfolg noch Fehler meldet."""
        now = self._time()
        open_until = _num(await self.redis.get(f"cb:{model}:open_until"))
        if open_until > now:
            raise CircuitOpen(f"Circuit Breaker für {model} offen", retry_after=open_until - now)
        if await self.redis.get(f"cb:{model}:half"):
            if not await self.redis.set(f"cb:{model}:probe", "1", nx=True, ex=int(BREAKER_OPEN_S)):
                raise CircuitOpen(
                    f"Circuit Breaker für {model} halb offen, Probeaufruf läuft", retry_after=2.0
                )
            return True
        return False

    async def breaker_release(self, model: str) -> None:
        """Probeplatz zurückgeben, ohne den Zustand zu ändern (Aufruf endete ohne Aussage über die API)."""
        await self.redis.delete(f"cb:{model}:probe")

    async def breaker_success(self, model: str) -> None:
        await self.redis.delete(f"cb:{model}:fails", f"cb:{model}:half", f"cb:{model}:probe")

    async def _open(self, model: str) -> None:
        await self.redis.set(f"cb:{model}:open_until", self._time() + BREAKER_OPEN_S, ex=600)
        await self.redis.set(f"cb:{model}:half", "1", ex=3600)
        await self.redis.delete(f"cb:{model}:fails", f"cb:{model}:probe")

    async def breaker_failure(self, model: str) -> bool:
        """Zählt einen Fehler. True, wenn der Breaker dadurch öffnet. Gezählt werden Fehler in
        Folge je Modell; ein Erfolg setzt den Zähler zurück."""
        if await self.redis.get(f"cb:{model}:half"):
            await self._open(model)  # Probeaufruf gescheitert
            return True
        fails = int(await self.redis.incr(f"cb:{model}:fails"))
        await self.redis.expire(f"cb:{model}:fails", 300)
        if fails >= BREAKER_THRESHOLD:
            await self._open(model)
            return True
        return False

    # -- Chaos (nur Mock-Modus) ------------------------------------------------------------
    async def chaos_429_active(self) -> bool:
        return _num(await self.redis.get("chaos:llm429_until")) > self._time()
