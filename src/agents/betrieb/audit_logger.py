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
  Alle übernommenen Zeichenketten werden geprüft (B09-16): Typ, Agent, Schritt, Playbook und Art
  müssen ein Bezeichner sein (Kleinbuchstaben, Ziffern, `_ . : # ~ -`, höchstens 64 Zeichen);
  der betroffene Agent muss in der Registry stehen (oder `engine`/`supervisor` sein), die Gruppe
  eine bekannte Gruppe. Alles andere wird durch `[ungueltig]` ersetzt, auch in den Spalten
  `actor` und `action`. Grenze: Ein einzelnes kleingeschriebenes Wort ohne Leerzeichen bestünde
  das Muster; Sätze, Namen mit Großbuchstaben und lange Texte nicht. `case_id` und `trace_id`
  werden unverändert übernommen (sie sind der Schlüssel des Audit-Trails).

Lücken sichtbar machen (B09-15)
- Vor jedem Lesen wird geprüft, ob der Stream vorn über die eigene Leseposition hinaus gekürzt
  wurde (durch `EVENTS_MAXLEN`): Liegt der älteste vorhandene Eintrag hinter der Position der
  Gruppe, fehlen `entries-added − length − entries-read` Ereignisse. Dann entsteht ein
  Audit-Eintrag `audit.luecke` mit Anzahl und Grenzen und ein `ops.alert` „audit-luecke“.
- Zugestellte, aber vor dem Schreiben gelöschte Ereignisse (eigene oder von einem verschwundenen
  Consumer übernommene) bekommen je einen Eintrag `ereignis.verloren` mit ihrer Stream-ID und
  zusammen ein `ops.alert` „events-verloren“.
- Nicht erkannt wird: (1) was zwischen dieser Prüfung und dem unmittelbar folgenden Lesen
  gekürzt wird; (2) eine Lücke, wenn Redis `entries-read` der Gruppe nicht kennt (nach Löschen
  einzelner Einträge mitten im Stream; `stream:events` wird im Betrieb so nicht bearbeitet);
  (3) einzelne gelöschte, noch nicht zugestellte Einträge hinter der Leseposition; (4) Verlust
  durch ein geleertes Redis. Bei mehreren gleichzeitig lesenden Replikaten kann die Anzahl
  ungenau sein.

Kürzen von `stream:events` (B01-11)
- Entfernt wird nur, was **alle** vorhandenen Consumer Groups zugestellt bekommen und bestätigt
  haben, und nie einer der neuesten `KEEP_NEWEST` Einträge (für Dashboard und Nachlesen).
- Solange die Gruppe der Engine (`g:engine`) fehlt, wird gar nicht gekürzt (B09-14): Läuft der
  Audit-Logger vor der Engine, bekommt sie trotzdem alle Ereignisse.
- Grenze für sonstige Leser: Eine Gruppe, die erst später angelegt wird (z. B. Orchestrator,
  Eval), sieht nur noch die neuesten `KEEP_NEWEST` Einträge und alles, was eine andere Gruppe
  noch nicht bestätigt hat. Wer den ganzen Verlauf braucht, liest die Tabelle `audit`.
- Je Gruppe gilt: sicher ist alles bis zur `last-delivered-id`, aber nichts ab dem ältesten
  unbestätigten Eintrag. Erst XINFO, dann XPENDING lesen und das Minimum nehmen: Liest eine Gruppe
  dazwischen weiter, kann die Grenze nur zu vorsichtig ausfallen, nie zu weit.
- Verhältnis zu `EVENTS_MAXLEN` in `bus.py`: `Bus.publish` kürzt bei jedem XADD ungefähr auf
  200 000 Einträge, ohne auf Consumer Groups zu achten. Das bleibt die harte Obergrenze für den
  Speicher. Im Normalbetrieb hält dieser Agent den Stream weit darunter; nur wenn eine Gruppe mehr
  als rund 200 000 Ereignisse zurückliegt, verliert sie durch `EVENTS_MAXLEN` ungelesene Einträge
  (dann auch Lücken im Audit-Trail; sie werden wie oben beschrieben sichtbar gemacht). Davor warnt
  `ops.alert` „events-stau“ mit der Gruppe, die das Kürzen aufhält.
"""

from __future__ import annotations

import re
import time

from pydantic import ValidationError
from redis.exceptions import ResponseError

from src.core import messages as m
from src.core.agent import Agent
from src.core.bus import EVENTS, EVENTS_MAXLEN, group_name
from src.core.messages import Event, StepResult, Task
from src.core.registry import GROUPS

GROUP = group_name("audit-logger")
KEEP_NEWEST = 2000  # so viele neueste Einträge bleiben immer stehen (extras: audit_keep_newest)
TRIM_INTERVAL_S = 10.0  # echte Sekunden zwischen zwei Kürzungen (extras: audit_trim_interval_s)
TRIM_BATCH = 1000  # höchstens so viele Einträge je Kürzung
BATCH = 100
MAX_BATCHES = 20  # je Takt, damit ein großer Rückstand den Agenten nicht blockiert
ALERT_LEN = EVENTS_MAXLEN // 2  # ab dieser Länge wird „events-stau“ gemeldet (extras: audit_alert_len)
ALERT_EVERY_S = 300.0
INVALID = "ereignis.ungueltig"
LOST = "ereignis.verloren"  # zugestellt, aber vor dem Schreiben aus dem Stream gelöscht
GAP = "audit.luecke"  # Ereignisse wurden gekürzt, bevor der Audit-Logger sie lesen konnte
ENGINE_GROUP = group_name("engine")
PLACEHOLDER = "[ungueltig]"
IDENT = re.compile(r"[a-z0-9äöüß_.:#~-]{1,64}")
# Betriebsereignisse: Diese Schlüssel aus event.data sind Kennungen, kein Fallinhalt.
OPS_TYPES = (m.OPS_ALERT, m.AGENT_STALE, m.AGENT_RESTARTED)
OPS_KEYS = {"art": "art", "agent": "betrifft", "gruppe": "gruppe"}


def _id(stream_id: str) -> tuple[int, int]:
    ms, _, seq = stream_id.partition("-")
    return int(ms), int(seq or 0)


def _next(stream_id: str) -> str:
    ms, seq = _id(stream_id)
    return f"{ms}-{seq + 1}"


def ident(value, allowed=None) -> str:
    """Gibt `value` nur zurück, wenn es ein Bezeichner ist (und, falls angegeben, in `allowed`
    steht). Leer bleibt leer, alles andere wird zum Platzhalter: kein Freitext ins Audit."""
    if value == "":
        return ""
    if not isinstance(value, str) or IDENT.fullmatch(value) is None:
        return PLACEHOLDER
    if allowed is not None and value not in allowed:
        return PLACEHOLDER
    return value


def detail(event: Event, stream_id: str, agents=None) -> dict:
    """Inhalt des Audit-Eintrags: nur geprüfte Kennungen, kein Fallinhalt. `agents` sind die
    Namen, die als betroffener Agent gelten dürfen (None = nur das Muster prüfen)."""
    out = {
        "typ": ident(event.type),
        "agent": ident(event.agent),
        "ergebnis": event.outcome,
        "schritt": ident(event.step),
        "playbook": ident(event.playbook),
        "stream_id": stream_id,
    }
    if event.type in OPS_TYPES:
        allowed = {"art": None, "agent": agents, "gruppe": GROUPS}
        for source, target in OPS_KEYS.items():
            if source in event.data:
                out[target] = ident(event.data[source], allowed[source])
    return out


class AuditLogger(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.tick_interval_s = min(1.0, ctx.settings.heartbeat_s)
        self.written = 0
        self.lost = 0  # als verloren protokolliert, noch nicht gemeldet
        self.gaps: list[dict] = []  # erkannte Lücken, noch nicht gemeldet
        self.known_agents = {*ctx.registry.names(), "engine", "supervisor"}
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
        if not fields:
            # Zugestellt, aber nicht mehr im Stream (z. B. durch EVENTS_MAXLEN gekürzt, bevor der
            # Eintrag geschrieben war): Der Inhalt ist weg, die Lücke bekommt einen Eintrag.
            ctx.store.audit(
                self.name,
                LOST,
                ts_sim=ctx.clock.now(),
                detail={"typ": LOST, "stream_id": stream_id},
                dedup_key=stream_id,
            )
            self.lost += 1
        else:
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
                    ident(event.agent) or "unbekannt",
                    ident(event.type),
                    ts_sim=event.ts_sim,
                    case_id=event.case_id,
                    trace_id=event.trace_id,
                    detail=detail(event, stream_id, self.known_agents),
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
            # Direkt statt über bus.claim_stale: Redis nennt hier auch die Kennungen, die es beim
            # Übernehmen nicht mehr im Stream fand. Auch sie bekommen einen Eintrag.
            reply = await ctx.redis.xautoclaim(
                EVENTS, GROUP, self.consumer, min_idle_time=ctx.settings.claim_idle, count=BATCH
            )
            for stream_id, fields in reply[1] if len(reply) > 1 else []:
                await self._record(stream_id, fields or {})
            for stream_id in reply[2] if len(reply) > 2 else []:
                await self._record(stream_id, {})
        # 3. Neue Ereignisse.
        for _ in range(MAX_BATCHES):
            await self._check_gap()
            rows = await ctx.bus.read_new(EVENTS, GROUP, self.consumer, count=BATCH, block_ms=1)
            for stream_id, fields in rows:
                await self._record(stream_id, fields)
            if len(rows) < BATCH:
                break
        while self.gaps:
            await ctx.emit(
                m.OPS_ALERT,
                self.name,
                {
                    "art": "audit-luecke",
                    **self.gaps[0],
                    "hinweis": "Ereignisse wurden aus stream:events gekürzt, bevor sie protokolliert waren",
                },
            )
            self.gaps.pop(0)
        if self.lost:
            lost, self.lost = self.lost, 0
            await ctx.emit(
                m.OPS_ALERT,
                self.name,
                {
                    "art": "events-verloren",
                    "anzahl": lost,
                    "hinweis": "Zugestellte Ereignisse waren vor dem Schreiben aus stream:events gelöscht",
                },
            )
        # 4. Stream kürzen.
        if now - self._last_trim >= ctx.extras.get("audit_trim_interval_s", TRIM_INTERVAL_S):
            self._last_trim = now
            await self.trim()

    # -- Lücken --------------------------------------------------------------------------------
    async def _check_gap(self) -> int:
        """Prüft, ob der Stream über die Leseposition der Gruppe hinaus gekürzt wurde, und macht
        die Lücke sichtbar. Gibt die Zahl der fehlenden Ereignisse zurück (0 = keine erkannt)."""
        ctx = self.ctx
        try:
            groups = await ctx.redis.xinfo_groups(EVENTS)
            stream = await ctx.redis.xinfo_stream(EVENTS)
        except ResponseError:
            return 0
        own = next((g for g in groups if g["name"] == GROUP), None)
        if own is None:
            return 0
        position = own["last-delivered-id"]
        read = own.get("entries-read")
        if read is None:
            if _id(position) != (0, 0):
                return 0  # Redis kennt den Zählerstand nicht: Lücke nicht bezifferbar
            read = 0
        first = stream.get("first-entry")
        first_id = first[0] if first else None
        if first_id is None or _id(first_id) <= _id(position):
            return 0  # leer, oder die Leseposition liegt noch im Stream: vorn fehlt nichts Ungelesenes
        missing = int(stream.get("entries-added") or 0) - int(stream.get("length") or 0) - int(read)
        if missing <= 0:
            return 0
        # Eintrag je Leseposition höchstens einmal (dedup_key): Nach einem Absturz zwischen Eintrag
        # und Weiterlesen entsteht kein zweiter. Die Meldung wird erst am Ende des Takts gesendet:
        # Ein XADD an dieser Stelle könnte selbst weitere ungelesene Einträge aus dem Stream drängen.
        ctx.store.audit(
            self.name,
            GAP,
            ts_sim=ctx.clock.now(),
            detail={"typ": GAP, "anzahl": missing, "nach": position, "vor": first_id or ""},
            dedup_key=f"luecke:{position}",
        )
        self.gaps.append({"anzahl": missing, "nach": position, "vor": first_id or ""})
        return missing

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
        if ENGINE_GROUP not in {info["name"] for info in groups}:
            # Die Engine hat noch nie gelesen: nichts kürzen, sonst fehlten ihr Ereignisse.
            limit, blocker = "0-1", f"{ENGINE_GROUP} (fehlt)"
        for info in groups:
            name = info["name"]
            safe = _next(info["last-delivered-id"])  # erst XINFO ...
            pending = await ctx.redis.xpending(EVENTS, name)  # ... dann XPENDING
            if pending and pending.get("min"):
                safe = min(safe, pending["min"], key=_id)
            if _id(safe) < _id(limit):
                limit, blocker = safe, name
        removed = 0
        if _id(limit) > (0, 1):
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
