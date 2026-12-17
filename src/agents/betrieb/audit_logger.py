"""Audit-Logger: schreibt jedes Ereignis von `stream:events` in den Audit-Trail und kürzt den Stream.

Regelbasiert, kein Modellaufruf, keine eigenen Tasks: alles läuft in `tick()`.

Audit-Trail
- Eigene Consumer Group `g:audit-logger` auf `stream:events` (ab Anfang des Streams).
- Je Ereignis genau ein Eintrag über `store.audit(...)` mit `dedup_key=<Stream-ID>`. Ereignisse
  ohne Fallbezug (z. B. `ops.alert`, `agent.stale`) werden mit leerer `case_id` protokolliert.
- Erst schreiben, dann bestätigen. Stirbt der Agent dazwischen, bleibt das Ereignis pending und
  wird nach dem Neustart zuerst nachgeholt; der eindeutige `dedup_key` verhindert die Dublette.
- Datenminimierung: `detail` enthält nur Typ, Agent, Ergebnis, Schritt, Playbook und Stream-ID,
  bei Betriebsereignissen zusätzlich die Art der Meldung und den betroffenen Agenten. Der Inhalt
  von `event.data` (Notizen, Gründe, also möglicher Fallinhalt) wird nicht übernommen.

Kürzen von `stream:events` (B01-11)
- Entfernt wird nur, was **alle** vorhandenen Consumer Groups zugestellt bekommen und bestätigt
  haben, und nie einer der neuesten `KEEP_NEWEST` Einträge (für Dashboard und Nachlesen).
- Je Gruppe gilt: sicher ist alles bis zur `last-delivered-id`, aber nichts ab dem ältesten
  unbestätigten Eintrag. Erst XINFO, dann XPENDING lesen und das Minimum nehmen: Liest eine Gruppe
  dazwischen weiter, kann die Grenze nur zu vorsichtig ausfallen, nie zu weit.
- Verhältnis zu `EVENTS_MAXLEN` in `bus.py`: `Bus.publish` kürzt bei jedem XADD ungefähr auf
  200 000 Einträge, ohne auf Consumer Groups zu achten. Das bleibt die harte Obergrenze für den
  Speicher. Im Normalbetrieb hält dieser Agent den Stream weit darunter; nur wenn eine Gruppe mehr
  als rund 200 000 Ereignisse zurückliegt, verliert sie durch `EVENTS_MAXLEN` ungelesene Einträge
  (dann auch Lücken im Audit-Trail möglich). Davor warnt `ops.alert` „events-stau“ mit der Gruppe,
  die das Kürzen aufhält.
"""

from __future__ import annotations

import time

from pydantic import ValidationError
from redis.exceptions import ResponseError

from src.core import messages as m
from src.core.agent import Agent
from src.core.bus import EVENTS, EVENTS_MAXLEN, group_name
from src.core.messages import Event, StepResult, Task

GROUP = group_name("audit-logger")
KEEP_NEWEST = 2000  # so viele neueste Einträge bleiben immer stehen (extras: audit_keep_newest)
TRIM_INTERVAL_S = 10.0  # echte Sekunden zwischen zwei Kürzungen (extras: audit_trim_interval_s)
TRIM_BATCH = 1000  # höchstens so viele Einträge je Kürzung
BATCH = 100
MAX_BATCHES = 20  # je Takt, damit ein großer Rückstand den Agenten nicht blockiert
ALERT_LEN = EVENTS_MAXLEN // 2  # ab dieser Länge wird „events-stau“ gemeldet (extras: audit_alert_len)
ALERT_EVERY_S = 300.0
INVALID = "ereignis.ungueltig"
# Betriebsereignisse: Diese Schlüssel aus event.data sind Kennungen, kein Fallinhalt.
OPS_TYPES = (m.OPS_ALERT, m.AGENT_STALE, m.AGENT_RESTARTED)
OPS_KEYS = {"art": "art", "agent": "betrifft", "gruppe": "gruppe"}


def _id(stream_id: str) -> tuple[int, int]:
    ms, _, seq = stream_id.partition("-")
    return int(ms), int(seq or 0)


def _next(stream_id: str) -> str:
    ms, seq = _id(stream_id)
    return f"{ms}-{seq + 1}"


def detail(event: Event, stream_id: str) -> dict:
    """Inhalt des Audit-Eintrags: nur Kennungen, kein Fallinhalt."""
    out = {
        "typ": event.type,
        "agent": event.agent,
        "ergebnis": event.outcome,
        "schritt": event.step,
        "playbook": event.playbook,
        "stream_id": stream_id,
    }
    if event.type in OPS_TYPES:
        for source, target in OPS_KEYS.items():
            value = event.data.get(source)
            if isinstance(value, str) and len(value) <= 80:
                out[target] = value
    return out


class AuditLogger(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.tick_interval_s = min(1.0, ctx.settings.heartbeat_s)
        self.written = 0
        # -inf statt 0: time.monotonic() kann kurz nach dem Start des Rechners klein sein.
        self._last_trim = float("-inf")
        self._last_foreign = float("-inf")
        self._last_alert = float("-inf")

    async def setup(self) -> None:
        await self.ctx.bus.ensure_group(EVENTS, GROUP)

    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Der Audit-Logger bearbeitet keine Fallschritte"})

    # -- Audit-Trail ---------------------------------------------------------------------------
    async def _record(self, stream_id: str, fields: dict[str, str]) -> None:
        ctx = self.ctx
        if fields:  # leer = Eintrag ist nicht mehr im Stream, nur noch bestätigen
            try:
                event = Event.model_validate_json(fields.get("data", ""))
            except ValidationError:
                ctx.store.audit(
                    self.name,
                    INVALID,
                    ts_sim=ctx.clock.now(),
                    detail={"typ": INVALID, "stream_id": stream_id},
                    dedup_key=stream_id,
                )
            else:
                ctx.store.audit(
                    event.agent or "unbekannt",
                    event.type,
                    ts_sim=event.ts_sim,
                    case_id=event.case_id,
                    trace_id=event.trace_id,
                    detail=detail(event, stream_id),
                    dedup_key=stream_id,
                )
            self.written += 1
        await ctx.bus.ack(EVENTS, GROUP, stream_id)  # kein Löschen: andere Gruppen lesen denselben Stream

    async def tick(self) -> None:
        ctx = self.ctx
        await ctx.bus.ensure_group(EVENTS, GROUP)  # auch nach einem geleerten Redis wieder da
        # 1. Eigene unbestätigte Einträge zuerst (Absturz zwischen Lesen und Bestätigen).
        for _ in range(MAX_BATCHES):
            own = await ctx.bus.read_own_pending(EVENTS, GROUP, self.consumer, count=BATCH)
            for stream_id, fields in own:
                await self._record(stream_id, fields)
            if len(own) < BATCH:
                break
        # 2. Einträge eines anderen, verschwundenen Consumers dieser Gruppe übernehmen.
        now = time.monotonic()
        if now - self._last_foreign > min(ctx.settings.claim_idle / 1000, 60.0):
            self._last_foreign = now
            for stream_id, fields in await ctx.bus.claim_stale(
                EVENTS, GROUP, self.consumer, ctx.settings.claim_idle, count=BATCH
            ):
                await self._record(stream_id, fields)
        # 3. Neue Ereignisse.
        for _ in range(MAX_BATCHES):
            rows = await ctx.bus.read_new(EVENTS, GROUP, self.consumer, count=BATCH, block_ms=1)
            for stream_id, fields in rows:
                await self._record(stream_id, fields)
            if len(rows) < BATCH:
                break
        # 4. Stream kürzen.
        if now - self._last_trim >= ctx.extras.get("audit_trim_interval_s", TRIM_INTERVAL_S):
            self._last_trim = now
            await self.trim()

    # -- Kürzen --------------------------------------------------------------------------------
    async def trim(self) -> int:
        """Kürzt `stream:events` und gibt die Zahl der entfernten Einträge zurück."""
        ctx = self.ctx
        keep = max(0, int(ctx.extras.get("audit_keep_newest", KEEP_NEWEST)))
        length = int(await ctx.redis.xlen(EVENTS))
        excess = length - keep
        if excess <= 0:
            return 0
        try:
            groups = await ctx.redis.xinfo_groups(EVENTS)
        except ResponseError:
            return 0
        # Kandidaten: die ältesten Einträge jenseits der geschützten neuesten.
        oldest = await ctx.redis.xrange(EVENTS, count=min(excess, TRIM_BATCH))
        if not oldest:
            return 0
        limit = _next(oldest[-1][0])  # entfernt wird alles mit kleinerer ID
        blocker = ""
        for info in groups:
            name = info["name"]
            safe = _next(info["last-delivered-id"])  # erst XINFO ...
            pending = await ctx.redis.xpending(EVENTS, name)  # ... dann XPENDING
            if pending and pending.get("min"):
                safe = min(safe, pending["min"], key=_id)
            if _id(safe) < _id(limit):
                limit, blocker = safe, name
        removed = int(await ctx.redis.xtrim(EVENTS, minid=limit, approximate=False))
        alert_len = ctx.extras.get("audit_alert_len", ALERT_LEN)
        if blocker and length - removed >= alert_len and time.monotonic() - self._last_alert > ALERT_EVERY_S:
            self._last_alert = time.monotonic()
            await ctx.emit(
                m.OPS_ALERT,
                self.name,
                {
                    "art": "events-stau",
                    "gruppe": blocker,
                    "laenge": length - removed,
                    "hinweis": "Diese Gruppe hält das Kürzen von stream:events auf",
                },
            )
        return removed


AGENT = AuditLogger
