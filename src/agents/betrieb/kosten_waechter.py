"""Kosten-Wächter: Regler und Melder über dem Tagesbudget.

Regelbasiert, kein Modellaufruf. Die harten Grenzen (Drosselung ab 80 %, Stopp ab 100 %, atomare
Reservierung) rechnet `src/core/limits.py` bei jedem Aufruf selbst. Fällt dieser Agent aus, gelten
sie unverändert weiter. Der Agent tut darüber vier Dinge:

1. Abgleich (Annahme A07): Beim Start und danach regelmäßig vergleicht er den Tageszähler in Redis
   mit dem, was er mindestens enthalten muss: der Summe der Kosten in `llm_calls` für den echten
   UTC-Tag plus den offenen Reservierungen (`budget:reserviert:<tag>`, führt der Kern). Liegt der
   Zähler darunter, wird er genau auf diesen Wert angehoben. Es wird nie addiert und nie gesenkt;
   ein zweiter Abgleich ändert deshalb nichts mehr. Ein höherer Zähler ist kein Fehler.
   Einen unlesbaren oder negativen Zähler fasst er nicht an: Der Kern wertet ihn als ausgeschöpft
   (fail-closed), und diese Sperre hebt der Regler nicht auf.
2. Drosselstufe: Er stellt `budget:delay` nach Auslastung ein, nie unter der Vorgabe, die der Kern
   ohne Regler anwendet (2 s). Maßgeblich ist der volle Zähler, mit dem auch der Kern rechnet.
3. Meldung: Jeder Stufenwechsel wird genau einmal als `ops.alert` gemeldet (`budget-drossel`,
   `budget-stopp`, `budget-normal`). Der zuletzt gemeldete Stand liegt in Redis; Meldung und Stand
   werden in einer Transaktion geschrieben, deshalb gibt es auch nach einem Neustart weder eine
   doppelte noch eine verlorene Meldung. Verschärfungen werden sofort gemeldet, Entwarnungen erst,
   wenn die niedrigere Stufe eine Haltezeit lang bestand.
4. Stand: `ops:budget` (JSON: `spent_usd`, `budget_usd`, `share`, `level`, `delay_s`, `ts`).

Zwei Sichten auf die Auslastung:
- Die Stufe in `ops:budget` und in den Meldungen beruht auf dem VERBRAUCH: Zähler minus offene
  Reservierungen. Eine Reservierung ist die Obergrenze eines laufenden Aufrufs und wird beim
  Abrechnen durch die tatsächlichen Kosten ersetzt; ein einzelner laufender Aufruf knapp unter einer
  Grenze ist deshalb kein Stufenwechsel.
- Der Kern drosselt und stoppt nach dem VOLLEN Zähler (Verbrauch plus Reservierungen). Diese Sicht
  steht in `ops:budget:kern`. Weicht `level` dort von `ops:budget.level` ab, hält der Kern gerade
  Aufrufe strenger zurück, als es der Verbrauch allein verlangt.

Jede Zahl stammt aus Redis oder aus `llm_calls`. Bei unlesbarem Zähler oder ungültigem Budget stehen
`spent_usd` bzw. `share` auf `null`, die Stufe ist dann `stopp`.

Technische Timer laufen in echter Zeit (E11). Die Zeitquelle ist austauschbar (`time_fn` oder
`ctx.extras["time_fn"]`), der Tag kommt immer aus `ctx.limits.day()`.

Eigene Schlüssel neben dem Vertrag:
  ops:budget:gemeldet   JSON, zuletzt gemeldete Stufe und Beginn einer laufenden Haltezeit
  ops:budget:abgleich   JSON, Ergebnis des letzten Abgleichs
  ops:budget:kern       JSON, Sicht des Kerns: `zaehler_usd`, `reserviert_usd`, `share`, `level`, `ts`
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
from src.core.limits import THROTTLE_AT
from src.core.messages import Event, StepResult, Task

log = logging.getLogger("kosten-waechter")

KEY_STAND = "ops:budget"
KEY_GEMELDET = "ops:budget:gemeldet"
KEY_ABGLEICH = "ops:budget:abgleich"
KEY_KERN = "ops:budget:kern"
KEY_DELAY = "budget:delay"

TICK_S = 1.0  # Takt des Reglers
ABGLEICH_S = 60.0  # Abstand zwischen zwei Abgleichen mit llm_calls
ENTWARNUNG_S = 30.0  # so lange muss eine niedrigere Stufe bestehen, bevor sie gemeldet wird
DELAY_KERN_S = 2.0  # Vorgabe des Kerns ohne Regler (limits.throttle_delay); darunter stellt er nie
DELAY_MAX_S = 5.0  # Verzögerung je Aufruf kurz vor 100 %
DELAY_KERN_MAX_S = 60.0  # Obergrenze des Kerns für budget:delay
EPS_USD = 1e-6  # Toleranz für Rundung beim Vergleich Zähler gegen Log

RANG = {"normal": 0, "drossel": 1, "stopp": 2}

# Hebt den Zähler auf Log-Summe plus offene Reservierungen an, wenn er darunter liegt. Addiert
# nie, senkt nie. Ein unlesbarer oder negativer Zähler bleibt unberührt. Atomar, damit keine
# gleichzeitige Reservierung verloren geht.
# KEYS: Tageszähler, Summe offener Reservierungen. ARGV: Summe aus dem Log, Toleranz.
_ABGLEICH_LUA = """
local raw = redis.call('GET', KEYS[1])
local cur = 0
if raw then cur = tonumber(raw) end
if cur == nil or cur ~= cur or cur < 0 or cur == math.huge then
  return {'unlesbar', tostring(raw), '0'}
end
local open = tonumber(redis.call('GET', KEYS[2]) or '0')
if open == nil or open ~= open or open < 0 or open == math.huge then open = 0 end
local target = tonumber(ARGV[1]) + open
if cur < target - tonumber(ARGV[2]) then
  redis.call('INCRBYFLOAT', KEYS[1], string.format('%.17g', target - cur))
  redis.call('EXPIRE', KEYS[1], 259200)
  return {'angehoben', tostring(cur), string.format('%.17g', open)}
end
return {'ok', tostring(cur), string.format('%.17g', open)}
"""


def open_key(budget_key: str) -> str:
    """Schlüssel der offenen Reservierungen zum Tageszähler (führt `limits.py`)."""
    return budget_key.replace("budget:spent:", "budget:reserviert:", 1)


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
    """Verzögerung je Aufruf nach Auslastung: bis 80 % die Vorgabe des Kerns (sie gilt für den
    ersten gedrosselten Aufruf), von 80 % bis 100 % linear bis zum Höchstwert, bei Stopp oder
    unbekannter Auslastung der Höchstwert. Nie unter der Vorgabe des Kerns: Der Regler darf die
    Drosselung verschärfen, nicht lockern. Der Höchstwert bleibt nach Möglichkeit unter einem Viertel
    des Schritt-Limits, damit ein Schritt nicht allein durch die Verzögerung in sein Zeitlimit läuft;
    die Vorgabe des Kerns geht aber vor."""
    upper = min(DELAY_KERN_MAX_S, max(DELAY_KERN_S, min(DELAY_MAX_S, step_timeout_s / 4)))
    if share is None or share >= 1.0:
        value = upper
    elif share < THROTTLE_AT:
        value = DELAY_KERN_S
    else:
        value = DELAY_KERN_S + (share - THROTTLE_AT) / (1.0 - THROTTLE_AT) * (upper - DELAY_KERN_S)
    return max(DELAY_KERN_S, round(value, 3))


def level_for(share: float | None) -> str:
    if share is None or share >= 1.0:
        return "stopp"
    return "drossel" if share >= THROTTLE_AT else "normal"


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
        ergebnis, vorher, offen = (
            _s(v)
            for v in await self.ctx.redis.eval(
                _ABGLEICH_LUA, 2, key, open_key(key), repr(log_sum), repr(EPS_USD)
            )
        )
        nachher = _s(await self.ctx.redis.get(key))
        stand = {
            "ts": self._time(),
            "tag": day,
            "ergebnis": ergebnis,
            "verfahren": "log-plus-reserviert",
            "log_usd": log_sum,
            "reserviert_usd": float(offen),
            "log_aufrufe": calls,
            "zaehler_vorher": vorher,
            "zaehler_nachher": nachher,
        }
        await self.ctx.redis.set(KEY_ABGLEICH, json.dumps(stand))
        if ergebnis == "angehoben":
            log.warning(
                "Tageszähler %s lag unter llm_calls plus Reservierungen (%s < %s + %s USD), angehoben auf %s",
                day,
                vorher,
                log_sum,
                offen,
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
        counter = await limits.spent()  # inf = unlesbar, wie der Kern es wertet
        readable = math.isfinite(counter)
        try:
            reserved = float(_s(await redis.get(open_key(limits.budget_key()))) or 0.0)
        except (TypeError, ValueError):
            reserved = 0.0
        if not readable or not math.isfinite(reserved) or reserved < 0:
            reserved = 0.0
        reserved = min(reserved, counter) if readable else 0.0
        spent = counter - reserved  # Verbrauch ohne die Obergrenzen laufender Aufrufe
        usable = budget_ok and readable
        share = spent / budget if usable else None
        core_share = counter / budget if usable else None
        level, core_level = level_for(share), level_for(core_share)

        # Die Verzögerung folgt der Sicht des Kerns: Er entscheidet mit dem vollen Zähler, ob gedrosselt wird.
        delay = delay_for(core_share, self.ctx.settings.step_timeout_s)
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
        await redis.set(
            KEY_KERN,
            json.dumps(
                {
                    "zaehler_usd": counter if readable else None,
                    "reserviert_usd": reserved,
                    "share": core_share,
                    "level": core_level,
                    "ts": now,
                }
            ),
        )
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
