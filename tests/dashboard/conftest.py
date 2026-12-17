"""Bausteine für die Dashboard-Tests.

Die App wird direkt über ASGI aufgerufen (kein HTTP-Client-Paket nötig). Während jeder Anfrage ist
ein Wächter aktiv, der jeden Redis-Befehl außerhalb einer Liste lesender Befehle ablehnt und
mitschreibt, was die App tatsächlich gesendet hat.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import pytest

from src.dashboard.api.app import create_app

ZEITGRENZE_S = 10.0
LESEND = {"GET", "MGET", "HGETALL", "XLEN", "XINFO GROUPS", "XPENDING", "XRANGE", "XREVRANGE", "ZCARD"}

_in_anfrage: contextvars.ContextVar[bool] = contextvars.ContextVar("in_anfrage", default=False)


class SchreibVersuch(AssertionError):
    pass


class Waechter:
    """Hängt sich vor `execute_command` des Clients. Geprüft wird nur, was innerhalb einer Anfrage
    an die App läuft; die Tests selbst dürfen Daten anlegen."""

    def __init__(self, client) -> None:
        self.befehle: list[str] = []
        self.abgelehnt: list[str] = []
        original = client.execute_command

        async def execute_command(*args, **kwargs):
            if _in_anfrage.get():
                name = str(args[0]).upper()
                self.befehle.append(name)
                if name not in LESEND:
                    self.abgelehnt.append(name)
                    raise SchreibVersuch(f"Schreibender oder unerwarteter Redis-Befehl: {name}")
            return await original(*args, **kwargs)

        client.execute_command = execute_command


@dataclass
class Antwort:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def text(self) -> str:
        return self.body.decode()


def _scope(method: str, url: str) -> dict[str, Any]:
    path, _, query = url.partition("?")
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(path),
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 50000),
        "server": ("test", 80),
    }


@dataclass
class Strom:
    """Offene SSE-Verbindung: Blöcke lesen, dann die Verbindung abbrechen."""

    task: asyncio.Task
    chunks: asyncio.Queue
    getrennt: asyncio.Event
    start: dict[str, Any]
    puffer: str = ""
    bloecke: list[str] = field(default_factory=list)

    async def naechster_block(self, max_s: float = ZEITGRENZE_S) -> str:
        """Nächster SSE-Block (bis zur Leerzeile), mit Zeitgrenze."""
        while "\n\n" not in self.puffer:
            self.puffer += (await asyncio.wait_for(self.chunks.get(), max_s)).decode()
        block, _, self.puffer = self.puffer.partition("\n\n")
        self.bloecke.append(block)
        return block

    async def naechstes_update(self, max_s: float = ZEITGRENZE_S) -> dict[str, Any]:
        async with asyncio.timeout(max_s):
            while True:
                block = await self.naechster_block(max_s)
                if block.startswith("event: update\n"):
                    return json.loads(block.split("\ndata: ", 1)[1])

    async def trennen(self, max_s: float = ZEITGRENZE_S) -> None:
        self.getrennt.set()
        await asyncio.wait_for(self.task, max_s)


class Api:
    def __init__(self, app, waechter: Waechter | None = None) -> None:
        self.app = app
        self.waechter = waechter

    async def request(self, method: str, url: str) -> Antwort:
        start: dict[str, Any] = {}
        body = bytearray()
        gesendet = False

        async def receive():
            nonlocal gesendet
            if not gesendet:
                gesendet = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.Event().wait()

        async def send(message):
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        async def run():
            _in_anfrage.set(True)
            await self.app(_scope(method, url), receive, send)

        await asyncio.wait_for(asyncio.create_task(run()), ZEITGRENZE_S)
        headers = {k.decode().lower(): v.decode() for k, v in start.get("headers", [])}
        return Antwort(start["status"], headers, bytes(body))

    async def get(self, url: str) -> Antwort:
        return await self.request("GET", url)

    async def json(self, url: str) -> Any:
        antwort = await self.get(url)
        assert antwort.status == 200, f"{url}: {antwort.status} {antwort.text[:300]}"
        return antwort.json()

    async def stream(self, url: str) -> Strom:
        start: dict[str, Any] = {}
        chunks: asyncio.Queue = asyncio.Queue()
        getrennt = asyncio.Event()
        gesendet = False

        async def receive():
            nonlocal gesendet
            if not gesendet:
                gesendet = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await getrennt.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body" and message.get("body"):
                chunks.put_nowait(message["body"])

        async def run():
            _in_anfrage.set(True)
            await self.app(_scope("GET", url), receive, send)

        return Strom(asyncio.create_task(run()), chunks, getrennt, start)


@pytest.fixture
def waechter(redis) -> Waechter:
    return Waechter(redis)


@pytest.fixture
def app(settings, redis, waechter, tmp_path):
    # Eigener, leerer Static-Ordner: unabhängig davon, ob die Oberfläche schon im Repo liegt.
    return create_app(
        settings, redis, stream_interval_s=0.05, keepalive_s=0.12, static_dir=tmp_path / "static"
    )


@pytest.fixture
def api(app, waechter) -> Api:
    return Api(app, waechter)
