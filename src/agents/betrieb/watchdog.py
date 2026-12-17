"""Watchdog: erkennt ausgefallene und hängende Agenten, ordnet Neustarts an, zeigt Rückstau.

Regelbasiert, kein Modellaufruf. Jeder Agent schreibt regelmäßig ein Lebenszeichen nach Redis.
Ein Agent gilt als ausgefallen, wenn das Lebenszeichen fehlt oder älter als `stale_after_s` ist,
und als hängend, wenn sein laufender Versuch länger dauert als der Schritt-Timeout erlaubt
(`busy_since` im Lebenszeichen). Dann schickt der Watchdog dem Supervisor der Gruppe den Befehl
zum Neustart. Unbestätigte Nachrichten des Agenten bleiben in Redis pending und werden nach dem
Neustart zuerst bearbeitet.

Der Watchdog ist die einzige Stelle, die Neustarts einzelner Agenten anordnet (E10). Er selbst
wird vom Supervisor seiner Gruppe neu gestartet. Die Tabelle `agent_status` schreibt weiterhin
nur der Supervisor; der Watchdog schreibt ausschließlich nach Redis.

Zustand in Redis (überlebt einen Neustart des Watchdogs):
- `ops:watchdog` (Hash, Feld = Agent, bei Replikat > 0 `agent#replikat`): JSON mit
  `restarts_gesamt` (vom Watchdog angeordnete Neustarts), `letzter_neustart_ts`, `letzter_grund`,
  `zustand` (`ok` / `neu gestartet` / `hängt` / `ausgefallen`).
- `ops:watchdog:verlauf` (Hash, gleiche Felder): JSON-Liste der Zeitpunkte der Neustarts im
  Fenster. Auch der Verlauf liegt in Redis: Aus ihm folgen der wachsende Abstand und die Meldung
  „agent-fehlerhaeufung“. Läge er nur im Speicher, würde ein Watchdog, der selbst neu startet
  (Supervisor, Docker), bei einem dauerhaft defekten Agenten wieder mit dem kleinsten Abstand
  beginnen und die Häufung nie melden.
  Das Fenster (`WINDOW_S`, eine Stunde) ist deutlich länger als der größte Abstand
  (`MAX_COOLDOWN_S`): Solange ein Agent immer wieder ausfällt, fällt kein Neustart aus dem Fenster
  und der Abstand sinkt nie wieder (B09-9). Erst nach einer Stunde ohne Neustart beginnt er neu.
  Der Verlauf bleibt trotzdem klein: Gespeichert werden höchstens so viele Zeitpunkte, wie zum
  Erreichen der Obergrenze nötig sind (`history_cap`).
- `ops:backpressure`: JSON mit `max_backlog`, `schwelle`, `aktiv`, `engster_agent`, `ts`.
  Beginn und Ende des Rückstaus werden je einmal als `ops.alert` gemeldet; maßgeblich ist das
  gespeicherte `aktiv`, deshalb meldet auch ein neu gestarteter Watchdog nicht doppelt.

Reihenfolge beim Neustart: erst Zustand speichern, dann melden und den Befehl senden. Stirbt der
Watchdog dazwischen, kommt der Neustart um einen Abstand verspätet, aber nie doppelt.
Beim Rückstau umgekehrt: erst melden, dann speichern (lieber eine Meldung doppelt als keine).

Gruppenprozess (B09-13): Einen Neustart ordnet der Watchdog nur an, wenn der Prozess der Gruppe
selbst ein frisches Lebenszeichen hat (höchstens `stale_after_s / 2` alt). Stirbt ein ganzer
Prozess, verstummen Agenten und Prozess fast gleichzeitig; das Lebenszeichen des Prozesses ist
dann schon älter als die halbe Frist, bevor der erste Agent als ausgefallen gilt. So entstehen
weder Befehle noch gezählte Neustarts, die nie stattfinden. Voraussetzung: Supervisor und Agenten
melden sich öfter als alle `stale_after_s / 2` (im Betrieb 1 s bzw. 2 s bei 8 s Frist).
Die Meldung „prozess-ausgefallen“ kommt weiterhin erst nach der längeren Frist.

Grenzen, die er nicht selbst heilen kann, meldet er als `ops.alert`:
- Ein Agent fällt immer wieder aus (Neustarts werden dann mit wachsendem Abstand versucht).
- Ein ganzer Prozess antwortet nicht (das ist Sache von Docker; Befehle würden sich nur stapeln).
"""

from __future__ import annotations

import json
import time

from src.core import messages as m
from src.core.agent import Agent, hb_key
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.messages import StepResult, Task
from src.core.runner import control_key, proc_key

ALERT_AFTER = 3  # Neustarts im Fenster, ab denen gemeldet wird
MAX_COOLDOWN_S = 300.0
WINDOW_S = 3600.0  # deutlich länger als MAX_COOLDOWN_S, sonst fällt der Abstand wieder (B09-9)
PROC_STALE_S = 20.0
HANG_GRACE_S = 30.0  # Zuschlag auf den Schritt-Timeout, bevor ein Schritt als Hänger gilt
FRESH_S = 60.0  # so lange heißt ein wieder gesunder Agent nach dem Neustart „neu gestartet“

OPS_WATCHDOG = "ops:watchdog"
OPS_WATCHDOG_HISTORY = "ops:watchdog:verlauf"
OPS_BACKPRESSURE = "ops:backpressure"

OK, NEU, HAENGT, AUSGEFALLEN = "ok", "neu gestartet", "hängt", "ausgefallen"


def field(agent: str, replica: int = 0) -> str:
    """Feldname in `ops:watchdog`."""
    return agent if replica == 0 else f"{agent}#{replica}"


def cooldown_s(restarts_in_window: int, stale_after_s: float) -> float:
    """Mindestabstand zum letzten Neustart: verdoppelt sich mit jedem Neustart im Fenster."""
    return min(MAX_COOLDOWN_S, 2 * stale_after_s * 2 ** max(0, restarts_in_window - 1))


def history_cap(stale_after_s: float) -> int:
    """So viele Zeitpunkte genügen im Verlauf: Mit ihnen ist die Obergrenze des Abstands erreicht
    (und die Häufungsmeldung möglich). Mehr zu speichern änderte nichts."""
    n = 1
    while n < 64 and cooldown_s(n, stale_after_s) < MAX_COOLDOWN_S:
        n += 1
    return max(n, ALERT_AFTER)


def _json(raw, default):
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


class Watchdog(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.tick_interval_s = ctx.settings.heartbeat_s
        self.started = self.now()
        self.proc_alert: dict[str, float] = {}

    def now(self) -> float:
        """Echte Zeit (Lebenszeichen sind echte Sekunden). Eigene Methode, damit Tests sie stellen."""
        return time.time()

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Watchdog bearbeitet keine Fallschritte"})

    # -- Rückstau ------------------------------------------------------------------------------
    async def _backpressure(self, now: float) -> None:
        """Größten Rückstau messen (dasselbe Maß wie `ctx.overloaded()`), Stand schreiben,
        Wechsel melden."""
        ctx = self.ctx
        # Wie `ctx.max_backlog()`: auch der Rückstau der Engine an den Ereignissen zählt.
        worst, engster = await ctx.bus.backlog(EVENTS, group_name("engine")), "engine"
        if worst == 0:
            engster = ""
        for spec in ctx.registry.agents:
            backlog = await ctx.bus.backlog(agent_stream(spec.name), group_name(spec.name))
            if backlog > worst:
                worst, engster = backlog, spec.name
        schwelle = ctx.settings.backpressure_max_len
        aktiv = worst >= schwelle
        previous = _json(await ctx.redis.get(OPS_BACKPRESSURE), {})
        stand = {
            "max_backlog": worst,
            "schwelle": schwelle,
            "aktiv": aktiv,
            "engster_agent": engster,
            "ts": now,
        }
        if aktiv != bool(previous.get("aktiv", False)):
            await ctx.emit(
                m.OPS_ALERT,
                self.name,
                {
                    "art": "backpressure-an" if aktiv else "backpressure-aus",
                    "max_backlog": worst,
                    "schwelle": schwelle,
                    "engster_agent": engster,
                },
            )
        await ctx.redis.set(OPS_BACKPRESSURE, json.dumps(stand, ensure_ascii=False))

    # -- Ausfälle ------------------------------------------------------------------------------
    async def _group_fresh(self, group: str, now: float) -> bool:
        """True, wenn der Prozess der Gruppe ein frisches Lebenszeichen hat. Nur dann sind
        Neustart-Befehle sinnvoll. Nach der längeren Frist wird der Ausfall gemeldet."""
        stale = self.ctx.settings.stale_after_s
        raw = await self.ctx.redis.get(proc_key(group))
        age = now - json.loads(raw)["ts"] if raw else None
        if age is not None and age <= stale / 2:
            return True
        if age is not None and age <= max(PROC_STALE_S, 3 * stale):
            return False  # still, aber noch nicht als ausgefallen gemeldet
        if now - self.proc_alert.get(group, 0.0) > 60.0:
            self.proc_alert[group] = now
            await self.ctx.emit(
                m.OPS_ALERT,
                self.name,
                {"art": "prozess-ausgefallen", "gruppe": group, "hinweis": "Neustart ist Sache von Docker"},
            )
        return False

    async def tick(self) -> None:
        ctx = self.ctx
        settings = ctx.settings
        now = self.now()
        await self._backpressure(now)
        if now - self.started < settings.stale_after_s:
            return  # Anlaufzeit: Agenten dürfen erst ihr erstes Lebenszeichen senden
        states = await ctx.redis.hgetall(OPS_WATCHDOG)
        histories = await ctx.redis.hgetall(OPS_WATCHDOG_HISTORY)
        hang_limit = settings.step_timeout_s + ctx.extras.get("hang_grace_s", HANG_GRACE_S)
        fresh_s = ctx.extras.get("watchdog_fresh_s", FRESH_S)
        cap = history_cap(settings.stale_after_s)
        fresh: dict[str, bool] = {}
        for spec in ctx.registry.agents:
            if spec.name == self.name:
                continue
            for replica in range(spec.replicas):
                key = field(spec.name, replica)
                raw = await ctx.redis.get(hb_key(spec.name, replica))
                beat = json.loads(raw) if raw else None
                if beat and beat.get("status") == "gestoppt":
                    continue  # sauber beendet, z. B. beim Herunterfahren
                before = states.get(key)
                entry = {
                    "restarts_gesamt": 0,
                    "letzter_neustart_ts": None,
                    "letzter_grund": "",
                    "zustand": OK,
                    **_json(before, {}),
                }
                age = now - beat["ts"] if beat else None
                busy = beat.get("busy_since") if beat else None
                hung = busy is not None and now - busy > hang_limit
                order = None
                if age is not None and age <= settings.stale_after_s and not hung:
                    last = entry["letzter_neustart_ts"]
                    entry["zustand"] = NEU if last is not None and now - last < fresh_s else OK
                else:
                    entry["zustand"] = HAENGT if hung else AUSGEFALLEN
                    if spec.group not in fresh:
                        fresh[spec.group] = await self._group_fresh(spec.group, now)
                    # Prozess der Gruppe selbst still: keine Befehle stapeln, nichts zählen,
                    # nur den Zustand zeigen.
                    if fresh[spec.group]:
                        recent = [t for t in _json(histories.get(key), []) if now - t < WINDOW_S]
                        wait = cooldown_s(len(recent), settings.stale_after_s)
                        # Sonst: Neustart läuft bereits oder Abstand wächst nach wiederholtem Ausfall.
                        if not recent or now - recent[-1] >= wait:
                            if hung:
                                grund = f"hängt seit {now - busy:.0f}s in einem Schritt"
                            elif age is None:
                                grund = "kein Lebenszeichen"
                            else:
                                grund = f"Lebenszeichen {age:.1f}s alt"
                            recent.append(now)
                            entry["restarts_gesamt"] = int(entry["restarts_gesamt"]) + 1
                            entry["letzter_neustart_ts"] = now
                            entry["letzter_grund"] = grund
                            order = (grund, len(recent))
                            await ctx.redis.hset(OPS_WATCHDOG_HISTORY, key, json.dumps(recent[-cap:]))
                after = json.dumps(entry, ensure_ascii=False)
                if after != before:
                    await ctx.redis.hset(OPS_WATCHDOG, key, after)
                if order is None:
                    continue
                grund, count = order
                await ctx.emit(
                    m.AGENT_STALE, self.name, {"agent": spec.name, "replica": replica, "grund": grund}
                )
                if count == ALERT_AFTER:
                    await ctx.emit(
                        m.OPS_ALERT,
                        self.name,
                        {"art": "agent-fehlerhaeufung", "agent": spec.name, "neustarts_im_fenster": count},
                    )
                await ctx.redis.rpush(
                    control_key(spec.group),
                    json.dumps({"cmd": "restart", "agent": spec.name, "replica": replica, "grund": grund}),
                )


AGENT = Watchdog
