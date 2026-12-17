"""Kosten-Wächter: Regler und Melder über dem Tagesbudget.

Regelbasiert, kein Modellaufruf. Die harten Grenzen (Drosselung ab 80 %, Stopp ab 100 %, atomare
Reservierung) rechnet `src/core/limits.py` bei jedem Aufruf selbst. Fällt dieser Agent aus, gelten
sie unverändert weiter. Der Agent tut darüber vier Dinge:

1. Abgleich (Annahme A07): Beim Start und danach regelmäßig vergleicht er den Tageszähler in Redis
   mit der Summe der Kosten in `llm_calls` für den echten UTC-Tag. Liegt der Zähler darunter, wird
   er angehoben, nie gesenkt. Ein höherer Zähler ist kein Fehler: Er enthält die laufenden
   Reservierungen.
   - Kennt Redis für diesen Tag noch keinen Abgleich (erster Abgleich des Tages oder Redis hat
     seinen Inhalt verloren), kann der Rest im Zähler eine Reservierung sein, die nach dem Verlust
     entstand. Dann wird die Summe aus dem Log addiert (Zähler + Log): eher etwas zu hoch als zu
     niedrig.
   - Gab es heute schon einen Abgleich, ist Redis nicht leer gewesen; dann wird genau auf die Summe
     aus dem Log angehoben.
   Einen unlesbaren oder negativen Zähler fasst er nicht an: Der Kern wertet ihn als ausgeschöpft
   (fail-closed), und diese Sperre hebt der Regler nicht auf.
2. Drosselstufe: Er stellt `budget:delay` nach Auslastung ein, nie unter dem Minimum des Kerns.
3. Meldung: Jeder Stufenwechsel wird genau einmal als `ops.alert` gemeldet (`budget-drossel`,
   `budget-stopp`, `budget-normal`). Der zuletzt gemeldete Stand liegt in Redis; Meldung und Stand
   werden in einer Transaktion geschrieben, deshalb gibt es auch nach einem Neustart weder eine
   doppelte noch eine verlorene Meldung. Verschärfungen werden sofort gemeldet, Entwarnungen erst,
   wenn die niedrigere Stufe eine Haltezeit lang bestand (Reservierungen lassen den Zähler an der
   Grenze sonst hin- und herspringen).
4. Stand: `ops:budget` (JSON: `spent_usd`, `budget_usd`, `share`, `level`, `delay_s`, `ts`).

Jede Zahl stammt aus Redis oder aus `llm_calls`. Bei unlesbarem Zähler oder ungültigem Budget stehen
`spent_usd` bzw. `share` auf `null`, die Stufe ist dann `stopp`.

Technische Timer laufen in echter Zeit (E11). Die Zeitquelle ist austauschbar (`time_fn` oder
`ctx.extras["time_fn"]`), der Tag kommt immer aus `ctx.limits.day()`.

Eigene Schlüssel neben dem Vertrag:
  ops:budget:gemeldet   JSON, zuletzt gemeldete Stufe und Beginn einer laufenden Haltezeit
  ops:budget:abgleich   JSON, Ergebnis des letzten Abgleichs
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from redis.exceptions import WatchError

from src.core import messages as m
from src.core.agent import Agent
from src.core.bus import EVENTS, EVENTS_MAXLEN
from src.core.limits import MIN_THROTTLE_S, THROTTLE_AT
from src.core.messages import Event, StepResult, Task

log = logging.getLogger("kosten-waechter")

KEY_STAND = "ops:budget"
KEY_GEMELDET = "ops:budget:gemeldet"
KEY_ABGLEICH = "ops:budget:abgleich"
KEY_DELAY = "budget:delay"

TICK_S = 1.0  # Takt des Reglers
ABGLEICH_S = 60.0  # Abstand zwischen zwei Abgleichen mit llm_calls
ENTWARNUNG_S = 30.0  # so lange muss eine niedrigere Stufe bestehen, bevor sie gemeldet wird
DELAY_START_S = 1.0  # Verzögerung je Aufruf bei 80 %
DELAY_MAX_S = 5.0  # Verzögerung je Aufruf kurz vor 100 %
EPS_USD = 1e-6  # Toleranz für Rundung beim Vergleich Zähler gegen Log

RANG = {"normal": 0, "drossel": 1, "stopp": 2}

# Hebt den Zähler an, wenn er unter der Summe aus dem Log liegt. Senkt nie. Ein unlesbarer oder
# negativer Zähler bleibt unberührt. Atomar, damit keine gleichzeitige Reservierung verloren geht.
# ARGV: Summe aus dem Log, Toleranz, '1' = heute gab es schon einen Abgleich (auf die Summe anheben),
# sonst '0' (Summe addieren).
_ABGLEICH_LUA = """
local raw = redis.call('GET', KEYS[1])
local cur = 0
if raw then cur = tonumber(raw) end
if cur == nil or cur ~= cur or cur < 0 or cur == math.huge then
  return {'unlesbar', tostring(raw)}
end
local log_sum = tonumber(ARGV[1])
if cur < log_sum - tonumber(ARGV[2]) then
  if ARGV[3] == '1' then
    redis.call('INCRBYFLOAT', KEYS[1], string.format('%.17g', log_sum - cur))
  else
    redis.call('INCRBYFLOAT', KEYS[1], ARGV[1])
  end
  redis.call('EXPIRE', KEYS[1], 259200)
  return {'angehoben', tostring(cur)}
end
return {'ok', tostring(cur)}
"""


def _s(value: Any) -> Any:
    return value.decode() if isinstance(value, bytes) else value


def _json(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(_s(raw)) if raw else {}
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


async def write_with_event(
    redis,
    key: str,
    expected: Any,
    new_value: str,
    event: Event | None = None,
    more: Callable[[Any], None] | None = None,
) -> bool:
    """Schreibt `key` nur, wenn er noch den gelesenen Wert `expected` hat, und sendet in derselben
    Transaktion das Ereignis. Entweder geschieht beides oder nichts. False, wenn jemand anderes den
    Schlüssel inzwischen geändert hat (der Aufrufer bewertet im nächsten Takt neu).

    Das Ereignis geht in derselben Form wie `Bus.publish` auf `stream:events`."""
    async with redis.pipeline(transaction=True) as pipe:
        await pipe.watch(key)
        if _s(await pipe.get(key)) != _s(expected):
            await pipe.unwatch()
            return False
        pipe.multi()
        if event is not None:
            pipe.xadd(EVENTS, {"data": event.model_dump_json()}, maxlen=EVENTS_MAXLEN, approximate=True)
        pipe.set(key, new_value)
        if more is not None:
            more(pipe)
        try:
            await pipe.execute()
        except WatchError:
            return False
    return True


def ops_alert(agent: str, data: dict[str, Any], ts_sim: float, ts_real: float) -> Event:
    return Event(
        case_id="",
        trace_id="",
        playbook="",
        step="",
        type=m.OPS_ALERT,
        agent=agent,
        data=data,
        ts_sim=ts_sim,
        ts_real=ts_real,
    )


def delay_for(share: float | None, step_timeout_s: float) -> float:
    """Verzögerung je Aufruf nach Auslastung: unter 80 % der Startwert (er gilt für den ersten
    gedrosselten Aufruf), von 80 % bis 100 % linear bis zum Höchstwert, bei Stopp oder unbekannter
    Auslastung der Höchstwert. Nie unter dem Minimum des Kerns und nie so lang, dass ein Schritt
    allein durch die Verzögerung in sein Zeitlimit liefe."""
    upper = max(MIN_THROTTLE_S, min(DELAY_MAX_S, step_timeout_s / 4))
    lower = max(MIN_THROTTLE_S, min(DELAY_START_S, upper))
    if share is None or share >= 1.0:
        value = upper
    elif share < THROTTLE_AT:
        value = lower
    else:
        value = lower + (share - THROTTLE_AT) / (1.0 - THROTTLE_AT) * (upper - lower)
    return max(MIN_THROTTLE_S, round(value, 3))


class KostenWaechter(Agent):
    def __init__(self, ctx, spec, replica: int = 0, time_fn: Callable[[], float] | None = None) -> None:
        super().__init__(ctx, spec, replica)
        extras = ctx.extras
        self._time = time_fn or extras.get("time_fn") or time.time
        self.tick_interval_s = float(extras.get("kosten_tick_s", TICK_S))
        self.abgleich_s = float(extras.get("kosten_abgleich_s", ABGLEICH_S))
        self.entwarnung_s = float(extras.get("kosten_entwarnung_s", ENTWARNUNG_S))
        self._last_abgleich: float | None = None

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Kosten-Wächter bearbeitet keine Fallschritte"})

    async def setup(self) -> None:
        # Abgleich vor dem ersten Takt. Ein Fehler hier darf den Agenten nicht am Start hindern:
        # Die harten Grenzen gelten ohnehin, der nächste Takt versucht es erneut.
        try:
            await self.tick()
        except Exception:
            self.errors += 1
            log.exception("Erster Abgleich fehlgeschlagen")

    # -- Abgleich mit llm_calls (A07) --------------------------------------------------------
    def _log_sum(self, day: str) -> tuple[float, int]:
        start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
        row = self.ctx.store.one(
            "SELECT COALESCE(SUM(cost_usd), 0.0) AS summe, COUNT(*) AS anzahl FROM llm_calls"
            " WHERE ts_real >= ? AND ts_real < ?",
            (start, start + 86400.0),
        )
        return float(row["summe"]), int(row["anzahl"])

    async def reconcile(self) -> dict[str, Any]:
        """Gleicht den Tageszähler mit `llm_calls` ab und gibt das Ergebnis zurück."""
        limits = self.ctx.limits
        day, key = limits.day(), limits.budget_key()
        log_sum, calls = self._log_sum(day)
        bekannt = _json(await self.ctx.redis.get(KEY_ABGLEICH)).get("tag") == day
        ergebnis, vorher = (
            _s(v)
            for v in await self.ctx.redis.eval(
                _ABGLEICH_LUA, 1, key, repr(log_sum), repr(EPS_USD), "1" if bekannt else "0"
            )
        )
        nachher = _s(await self.ctx.redis.get(key))
        stand = {
            "ts": self._time(),
            "tag": day,
            "ergebnis": ergebnis,
            "verfahren": "auf-log" if bekannt else "log-plus-zaehler",
            "log_usd": log_sum,
            "log_aufrufe": calls,
            "zaehler_vorher": vorher,
            "zaehler_nachher": nachher,
        }
        await self.ctx.redis.set(KEY_ABGLEICH, json.dumps(stand))
        if ergebnis == "angehoben":
            log.warning(
                "Tageszähler %s lag unter llm_calls (%s < %s USD) und wurde auf %s angehoben",
                day,
                vorher,
                log_sum,
                nachher,
            )
        elif ergebnis == "unlesbar":
            log.error("Tageszähler %s ist unlesbar oder negativ (%s): LLM-Stopp bleibt bestehen", day, vorher)
        return stand

    # -- Takt --------------------------------------------------------------------------------
    async def tick(self) -> None:
        now = self._time()
        if self._last_abgleich is None or now - self._last_abgleich >= self.abgleich_s:
            self._last_abgleich = now
            try:
                await self.reconcile()
            except Exception:  # ohne Abgleich weiterregeln; der Fehler wird gezählt und geloggt
                self.errors += 1
                log.exception("Abgleich mit llm_calls fehlgeschlagen")
        await self.regulate(now)

    async def regulate(self, now: float) -> dict[str, Any]:
        limits = self.ctx.limits
        redis = self.ctx.redis
        budget = limits.daily_budget
        budget_ok = math.isfinite(budget) and budget > 0
        spent = await limits.spent()  # inf = unlesbar, wie der Kern es wertet
        readable = math.isfinite(spent)
        share = spent / budget if budget_ok and readable else None
        if share is None or share >= 1.0:
            level = "stopp"
        elif share >= THROTTLE_AT:
            level = "drossel"
        else:
            level = "normal"

        delay = delay_for(share, self.ctx.settings.step_timeout_s)
        if _s(await redis.get(KEY_DELAY)) != repr(delay):
            await redis.set(KEY_DELAY, repr(delay))

        stand = {
            "spent_usd": spent if readable else None,
            "budget_usd": budget if math.isfinite(budget) else None,
            "share": share,
            "level": level,
            "delay_s": delay,
            "ts": now,
        }
        await self._report(level, stand, limits.day(), readable, budget_ok)
        await redis.set(KEY_STAND, json.dumps(stand))
        return stand

    async def _report(
        self, level: str, stand: dict[str, Any], day: str, readable: bool, budget_ok: bool
    ) -> None:
        """Meldet einen Stufenwechsel genau einmal. Verschärfung sofort, Entwarnung nach Haltezeit."""
        redis = self.ctx.redis
        now = stand["ts"]
        raw = await redis.get(KEY_GEMELDET)
        state = _json(raw)
        reported = state.get("level") if state.get("level") in RANG else "normal"
        calm_since = state.get("ruhe_seit")

        if RANG[level] == RANG[reported]:
            if calm_since is not None:  # Stufe ist zurück: Haltezeit verwerfen
                await write_with_event(redis, KEY_GEMELDET, raw, json.dumps({**state, "ruhe_seit": None}))
            return
        if RANG[level] < RANG[reported]:
            if calm_since is None:
                await write_with_event(
                    redis, KEY_GEMELDET, raw, json.dumps({**state, "level": reported, "ruhe_seit": now})
                )
                return
            if now - float(calm_since) < self.entwarnung_s:
                return

        data = {
            "art": f"budget-{level}",
            "von": reported,
            "nach": level,
            "spent_usd": stand["spent_usd"],
            "budget_usd": stand["budget_usd"],
            "share": stand["share"],
            "delay_s": stand["delay_s"],
            "tag": day,
        }
        if not budget_ok:
            data["grund"] = "kein gültiges Tagesbudget"
        elif not readable:
            data["grund"] = "Tageszähler unlesbar oder negativ"
        await write_with_event(
            redis,
            KEY_GEMELDET,
            raw,
            json.dumps({"level": level, "ruhe_seit": None, "tag": day, "ts": now}),
            ops_alert(self.name, data, self.ctx.clock.now(), now),
        )


AGENT = KostenWaechter
