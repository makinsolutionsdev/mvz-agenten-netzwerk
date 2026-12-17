"""Bus auf Redis Streams.

- Ein Stream pro Agent (`stream:agent:<name>`) plus `stream:events` für alle Ereignisse.
- Jeder Leser hat eine Consumer Group. Eine Nachricht gilt erst nach XACK als erledigt;
  bis dahin steht sie in der Pending-Liste der Gruppe.
- Stirbt ein Agent mitten im Schritt, bleibt die Nachricht pending. Beim Neustart liest der
  Agent zuerst seine eigene Pending-Liste; Nachrichten anderer, toter Consumer derselben Gruppe
  (Replikate) holt XAUTOCLAIM nach einer Leerlaufzeit zurück.
- Zurückgestellte Aufträge (Agent wartet auf simulierte Zeit) liegen in einem Sorted Set und
  werden von der Engine bei Fälligkeit wieder in den Stream gelegt.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from redis.exceptions import ResponseError

from src.core.messages import Event, Task

EVENTS = "stream:events"
DELAYED = "bus:delayed"
DELAYED_BAD = "bus:delayed:unlesbar"
log = logging.getLogger("bus")
EVENTS_MAXLEN = 200_000


def agent_stream(name: str) -> str:
    return f"stream:agent:{name}"


def group_name(reader: str) -> str:
    return f"g:{reader}"


def _decode(value: Any) -> Any:
    return value.decode() if isinstance(value, bytes) else value


_COUNT_CAP = 5000  # Obergrenze für das Nachzählen in Bus.backlog


class Bus:
    def __init__(self, redis) -> None:
        self.redis = redis

    # -- Gruppen ---------------------------------------------------------------------------
    async def ensure_group(self, stream: str, group: str, start: str = "0") -> None:
        try:
            await self.redis.xgroup_create(stream, group, id=start, mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    # -- Senden ----------------------------------------------------------------------------
    async def send_task(self, task: Task) -> str:
        return _decode(await self.redis.xadd(agent_stream(task.agent), {"data": task.model_dump_json()}))

    async def publish(self, event: Event) -> str:
        return _decode(
            await self.redis.xadd(
                EVENTS, {"data": event.model_dump_json()}, maxlen=EVENTS_MAXLEN, approximate=True
            )
        )

    # -- Lesen -----------------------------------------------------------------------------
    @staticmethod
    def _rows(reply) -> list[tuple[str, dict[str, str]]]:
        rows: list[tuple[str, dict[str, str]]] = []
        for _stream, messages in reply or []:
            for msg_id, fields in messages:
                if fields is None:  # gelöschte Nachricht in der Pending-Liste
                    rows.append((_decode(msg_id), {}))
                    continue
                rows.append((_decode(msg_id), {_decode(k): _decode(v) for k, v in fields.items()}))
        return rows

    async def read_new(
        self, stream: str, group: str, consumer: str, count: int = 1, block_ms: int = 1000
    ) -> list[tuple[str, dict[str, str]]]:
        """Neue, noch niemandem zugestellte Nachrichten."""
        reply = await self.redis.xreadgroup(group, consumer, {stream: ">"}, count=count, block=block_ms)
        return self._rows(reply)

    async def read_own_pending(
        self, stream: str, group: str, consumer: str, count: int = 10
    ) -> list[tuple[str, dict[str, str]]]:
        """Nachrichten, die diesem Consumer zugestellt, aber nie bestätigt wurden (z. B. nach Absturz)."""
        reply = await self.redis.xreadgroup(group, consumer, {stream: "0"}, count=count)
        return self._rows(reply)

    async def claim_stale(
        self, stream: str, group: str, consumer: str, min_idle_ms: int, count: int = 10
    ) -> list[tuple[str, dict[str, str]]]:
        """XAUTOCLAIM: Nachrichten toter Consumer derselben Gruppe übernehmen."""
        reply = await self.redis.xautoclaim(stream, group, consumer, min_idle_time=min_idle_ms, count=count)
        messages = reply[1] if len(reply) > 1 else []
        return self._rows([(stream, messages)])

    async def touch(self, stream: str, group: str, consumer: str, msg_id: str) -> None:
        """Wartezeit einer eigenen, noch offenen Nachricht zurücksetzen. Wer länger an einer Nachricht
        wartet (Drosselung), behält sie so; sonst übernähme sie ein anderes Replikat (B01-N3)."""
        await self.redis.xclaim(stream, group, consumer, min_idle_time=0, message_ids=[msg_id], justid=True)

    async def ack(self, stream: str, group: str, msg_id: str, delete: bool = False) -> None:
        """Bestätigt eine Nachricht. `delete=True` entfernt sie danach aus dem Stream; das ist nur
        bei Agenten-Streams richtig (genau eine Gruppe je Stream), damit sie nicht endlos wachsen."""
        if not delete:
            await self.redis.xack(stream, group, msg_id)
            return
        # Bestätigen und Löschen in einer Transaktion: Ein Abbruch dazwischen ließe sonst einen
        # bestätigten Rest für immer im Stream, den der Rückstau mitzählen kann (B09-17).
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.xack(stream, group, msg_id)
            pipe.xdel(stream, msg_id)
            await pipe.execute()

    # -- Zustellzähler (Schutz vor Nachrichten, die den Prozess immer wieder töten) ---------
    async def count_delivery(self, stream: str, msg_id: str) -> int:
        return int(await self.redis.hincrby(f"deliveries:{stream}", msg_id, 1))

    async def clear_delivery(self, stream: str, msg_id: str) -> None:
        await self.redis.hdel(f"deliveries:{stream}", msg_id)

    # -- Kennzahlen ------------------------------------------------------------------------
    async def length(self, stream: str) -> int:
        return int(await self.redis.xlen(stream))

    async def pending_count(self, stream: str, group: str) -> int:
        try:
            info = await self.redis.xpending(stream, group)
        except ResponseError:
            return 0
        if isinstance(info, dict):
            return int(info.get("pending", 0))
        return int(info[0]) if info else 0

    async def backlog(self, stream: str, group: str) -> int:
        """Unbearbeitete Nachrichten einer Gruppe: noch nicht zugestellt plus unbestätigt."""
        try:
            groups = await self.redis.xinfo_groups(stream)
        except ResponseError:
            return 0
        for info in groups:
            name = _decode(info.get("name") if isinstance(info, dict) else None)
            if name == group:
                lag = info.get("lag")
                if lag is None:
                    # Redis kennt den Abstand nicht mehr (z. B. nach Löschen mitten im Stream).
                    # Dann wird gezählt: Einträge hinter dem zuletzt zugestellten plus unbestätigte.
                    # Bestätigte Reste im Stream zählen so nicht mit (B09-17). Ist das Zählen zu
                    # teuer oder scheitert es, gilt die Stream-Länge: nie zu niedrig, lieber zu
                    # früh drosseln als zu spät.
                    last = _decode(info.get("last-delivered-id"))
                    pending = int(info.get("pending") or 0)
                    try:
                        rest = await self.redis.xrange(stream, min=f"({last}", max="+", count=_COUNT_CAP)
                    except ResponseError:
                        return await self.length(stream)
                    if not last or len(rest) >= _COUNT_CAP:
                        return await self.length(stream)
                    return len(rest) + pending
                pending = info.get("pending") or 0
                return int(lag) + int(pending)
        # Stream vorhanden, Gruppe noch nicht: Alles darin wartet auf den Agenten.
        return await self.length(stream)

    # -- Zurückgestellte Aufträge ----------------------------------------------------------
    async def schedule(self, task: Task, due_sim: float) -> None:
        # Jede Zurückstellung ist ein eigener Eintrag (eigene Kennung). So kann das Aufräumen
        # einer alten Zurückstellung nie eine neue desselben Auftrags löschen.
        entry = json.dumps({"id": uuid.uuid4().hex, "task": task.model_dump(mode="json")})
        await self.redis.zadd(DELAYED, {entry: due_sim})

    async def release_due(self, now_sim: float, limit: int = 100, skip=None, on_release=None) -> int:
        """Fällige Aufträge in ihre Streams legen. Erst XADD, dann ZREM: lieber doppelt als verloren,
        Dubletten fängt die Idempotenz der Agenten ab. `skip(task)` → True verwirft den Auftrag
        (z. B. weil der Fall inzwischen beendet ist). `on_release(task, due_sim)` erfährt jede Freigabe
        mit ihrer Fälligkeit."""
        due = await self.redis.zrangebyscore(DELAYED, "-inf", now_sim, start=0, num=limit, withscores=True)
        for raw, due_sim in due:
            try:
                obj = json.loads(_decode(raw))
                # Altformat (reines Auftrags-JSON ohne Hülle) bleibt lesbar: Redis ist persistent.
                body = obj["task"] if isinstance(obj, dict) and isinstance(obj.get("task"), dict) else obj
                task = Task.model_validate(body)
            except (ValueError, TypeError) as exc:
                # Ein unlesbarer Eintrag darf die anderen nicht aufhalten. Er wird nicht still
                # gelöscht, sondern zur Ansicht beiseitegelegt (begrenzte Liste).
                log.error("Unlesbarer zurückgestellter Auftrag beiseitegelegt: %s", exc)
                await self.redis.lpush(DELAYED_BAD, _decode(raw)[:4000])
                await self.redis.ltrim(DELAYED_BAD, 0, 99)
                await self.redis.zrem(DELAYED, raw)
                continue
            if skip is None or not skip(task):
                await self.send_task(task)
                if on_release is not None:
                    on_release(task, float(due_sim))
            await self.redis.zrem(DELAYED, raw)
        return len(due)
