"""Rate-Limiter: Regler und Melder über der Aufrufrate.

Regelbasiert, kein Modellaufruf. Token-Bucket und Backoff-Fenster rechnet `src/core/limits.py`
bei jedem Aufruf selbst; `llm.call` trägt jeden 429/529 in `rl:hits` ein und setzt
`rl:backoff_until`. Fällt dieser Agent aus, gelten Bucket und Backoff unverändert weiter, nur die
Rate wird dann nicht mehr nachgestellt.

Der Agent regelt `rl:config.rate` nach dem Muster „schnell senken, langsam heben“:
- Neuer Treffer (429/529) außerhalb eines schon behandelten Backoff-Fensters: Rate halbieren und
  genau eine Meldung `ops.alert` mit `art: rate-backoff`. Weitere Treffer im selben Fenster (noch
  laufende Aufrufe) senken und melden nicht erneut; das Fenster wird nur mitgeführt.
- Ohne Treffer und ohne laufendes Backoff: nach jeder Erholungszeit einen Schritt nach oben.
- Die Rate, die der Agent schreibt, liegt immer zwischen 0,5 und 5 Aufrufen/s. Einen Wert über 5
  kürzt er sofort. Einen `burst` über der Obergrenze des Kerns (100) setzt er auf die Vorgabe (10)
  zurück; einen gültigen `burst` und den Bucket selbst verändert er nicht. Zu kleine oder unlesbare
  Werte lässt er stehen: Der Kern wertet sie bereits streng, Anheben wäre Lockern.

Das Ende eines Backoff-Fensters rechnet der Agent aus den Treffern selbst (Zeitpunkt plus
`retry_after`, wie der Kern), begrenzt durch das aktuelle `rl:backoff_until`. Treffer mit einem
Zeitstempel in der Zukunft (Unsinn in Redis oder eine zurückgestellte Uhr) zählen einmal als Treffer
von jetzt und werden über ihren Inhalt wiedererkannt; ihr Zeitstempel geht nie in den gemerkten
Stand ein. So kann kein Eintrag den Regler für spätere echte Treffer blind machen.

Senkung, Meldung und der gemerkte Stand werden in einer Transaktion geschrieben. Deshalb gibt es
je Backoff genau eine Meldung, auch wenn der Agent dazwischen neu startet.

Stand: `ops:rate` (JSON: `rate`, `burst`, `backoff_until`, `hits_5min`, `ts`). Jede Zahl stammt aus
Redis. Technische Timer laufen in echter Zeit (E11); die Zeitquelle ist austauschbar (`time_fn`
oder `ctx.extras["time_fn"]`).

Eigener Schlüssel neben dem Vertrag:
  ops:rate:stand   JSON: `letzter_treffer_ts`, `episode_bis`, `letzte_aenderung_ts`, `zukunft`
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections.abc import Callable
from typing import Any

from src.agents.betrieb.kosten_waechter import _json, _s, ops_alert, write_with_event
from src.core.agent import Agent
from src.core.limits import DEFAULT_BURST
from src.core.messages import StepResult, Task

log = logging.getLogger("rate-limiter")

KEY_STAND = "ops:rate"
KEY_STATE = "ops:rate:stand"
KEY_CONFIG = "rl:config"
KEY_HITS = "rl:hits"
KEY_BACKOFF = "rl:backoff_until"

RATE_MIN = 0.5
RATE_MAX = 5.0
BURST_KERN_MAX = 100.0  # Obergrenze des Kerns für burst; darüber ist der Wert unsinnig
SENKEN_FAKTOR = 0.5
HEBEN_SCHRITT = 0.5
ERHOLUNG_S = 30.0  # so lange ohne Treffer, bevor die Rate einen Schritt steigt
FENSTER_S = 300.0  # Zeitraum für hits_5min; ältere Treffer lösen nach einem Neustart nichts mehr aus
ZUKUNFT_TOLERANZ_S = 5.0  # so weit darf ein Zeitstempel vor der eigenen Uhr liegen
TICK_S = 1.0


def _num(value: Any, default: float = 0.0) -> float:
    try:
        number = float(_s(value))
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def lowered(rate: float) -> float:
    """Halbiert, aber nie unter die Untergrenze und nie über den bisherigen Wert."""
    return min(rate, max(RATE_MIN, min(rate, RATE_MAX) * SENKEN_FAKTOR))


def raised(rate: float) -> float:
    """Ein Schritt nach oben, innerhalb der Grenzen."""
    return min(RATE_MAX, max(RATE_MIN, rate + HEBEN_SCHRITT))


class RateLimiter(Agent):
    def __init__(self, ctx, spec, replica: int = 0, time_fn: Callable[[], float] | None = None) -> None:
        super().__init__(ctx, spec, replica)
        extras = ctx.extras
        self._time = time_fn or extras.get("time_fn") or time.time
        self.tick_interval_s = float(extras.get("rate_tick_s", TICK_S))
        self.erholung_s = float(extras.get("rate_erholung_s", ERHOLUNG_S))

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Rate-Limiter bearbeitet keine Fallschritte"})

    async def _hits(self, now: float) -> list[dict[str, Any]]:
        """Treffer aus `rl:hits`, älteste zuerst. `ts` ist nie später als jetzt; `zukunft` markiert
        Einträge mit Zeitstempel in der Zukunft, `kennung` ist der Abdruck des Eintrags."""
        hits = []
        for raw in await self.ctx.redis.lrange(KEY_HITS, 0, -1):
            text = _s(raw)
            entry = _json(text)
            ts = _num(entry.get("ts"), -1.0)
            if ts < 0:
                continue
            future = ts > now + ZUKUNFT_TOLERANZ_S
            hits.append(
                {
                    **entry,
                    "ts": now if future else ts,
                    "zukunft": future,
                    "kennung": hashlib.sha256(text.encode()).hexdigest()[:16],
                    "dauer": max(1.0, _num(entry.get("retry_after"), 1.0)),  # wie limits.report_rate_limit
                }
            )
        return sorted(hits, key=lambda h: h["ts"])

    async def _too_large_burst(self) -> bool:
        raw = _s(await self.ctx.redis.hget(KEY_CONFIG, "burst"))
        try:
            return raw is not None and float(raw) > BURST_KERN_MAX  # auch inf
        except ValueError:
            return False

    async def tick(self) -> None:
        redis = self.ctx.redis
        now = self._time()
        hits = await self._hits(now)
        newest = max((h["ts"] for h in hits if not h["zukunft"]), default=0.0)
        hits_5min = sum(1 for h in hits if h["ts"] > now - FENSTER_S)
        backoff_until = _num(await redis.get(KEY_BACKOFF))
        rate, _burst = await self.ctx.limits.rate_config()
        fix_burst = await self._too_large_burst()

        raw = await redis.get(KEY_STATE)
        state = _json(raw)
        if raw is None:
            # Erster Start: Die Erholungszeit beginnt jetzt, eine vorgefundene Rate wird nicht sofort
            # angehoben.
            state = {"letzter_treffer_ts": 0.0, "episode_bis": 0.0, "letzte_aenderung_ts": now, "zukunft": []}
        # Gemerkte Zeitpunkte werden nur geglaubt, wenn sie möglich sind: ein letzter Treffer nicht nach
        # der eigenen Uhr, ein Fensterende nicht nach dem Backoff des Kerns (der Kern setzt es bei
        # jedem Treffer mindestens so weit). Sonst gilt der Stand als unbrauchbar und die Treffer
        # der letzten Minuten werden neu bewertet.
        seen = _num(state.get("letzter_treffer_ts"))
        if seen > now + ZUKUNFT_TOLERANZ_S:
            seen = 0.0
        episode_until = _num(state.get("episode_bis"))
        if episode_until > backoff_until + 0.001:
            episode_until = 0.0
        known = [k for k in state.get("zukunft") or [] if isinstance(k, str)]

        # Ein einmal als Zukunftstreffer gezählter Eintrag zählt nie wieder, auch nicht, wenn die Uhr
        # seinen Zeitstempel später erreicht.
        fresh = [
            h
            for h in hits
            if h["kennung"] not in known and (h["zukunft"] or h["ts"] > max(seen, now - FENSTER_S))
        ]
        new_state = dict(state)
        new_rate = rate
        event = None
        if fresh:
            new_episode = False
            for h in fresh:  # älteste zuerst: ein Treffer nach dem Ende des Fensters beginnt ein neues
                if h["ts"] > episode_until:
                    new_episode = True
                episode_until = max(episode_until, h["ts"] + h["dauer"])
            new_state["letzter_treffer_ts"] = max([seen] + [h["ts"] for h in fresh if not h["zukunft"]])
            new_state["episode_bis"] = episode_until
            # nur merken, was noch in der Liste steht
            new_state["zukunft"] = sorted(
                {h["kennung"] for h in hits if h["zukunft"] or h["kennung"] in known}
            )
            if new_episode:
                new_rate = lowered(rate)
                new_state["letzte_aenderung_ts"] = now
                last = fresh[-1]
                event = ops_alert(
                    self.name,
                    {
                        "art": "rate-backoff",
                        "status": last.get("status"),
                        "modell": last.get("model"),
                        "rate_alt": rate,
                        "rate_neu": new_rate,
                        "backoff_until": backoff_until,
                        "hits_5min": hits_5min,
                        "treffer_neu": len(fresh),
                    },
                    self.ctx.clock.now(),
                    now,
                )
        elif rate > RATE_MAX:
            new_rate = RATE_MAX
            new_state["letzte_aenderung_ts"] = now
        elif (
            rate < RATE_MAX
            and now >= backoff_until
            and now - max(newest, _num(new_state.get("letzte_aenderung_ts"))) >= self.erholung_s
        ):
            new_rate = raised(rate)
            new_state["letzte_aenderung_ts"] = now

        if new_state != state or raw is None or new_rate != rate or fix_burst:

            def more(pipe, value=new_rate, changed=new_rate != rate) -> None:
                if changed:
                    pipe.hset(KEY_CONFIG, "rate", repr(value))
                if fix_burst:
                    pipe.hset(KEY_CONFIG, "burst", repr(DEFAULT_BURST))

            if not await write_with_event(redis, KEY_STATE, raw, json.dumps(new_state), event, more):
                log.info("Stand wurde gleichzeitig geändert, Neubewertung im nächsten Takt")
            elif fix_burst:
                log.warning(
                    "rl:config.burst lag über %s und wurde auf %s gesetzt", BURST_KERN_MAX, DEFAULT_BURST
                )

        rate, burst = await self.ctx.limits.rate_config()
        await redis.set(
            KEY_STAND,
            json.dumps(
                {
                    "rate": rate,
                    "burst": burst,
                    "backoff_until": _num(await redis.get(KEY_BACKOFF)),
                    "hits_5min": hits_5min,
                    "ts": now,
                }
            ),
        )


AGENT = RateLimiter
