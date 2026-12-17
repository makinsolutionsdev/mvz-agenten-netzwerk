"""Dashboard-API: rein lesend, nur GET, dazu ein SSE-Strom.

Vertrag: docs/vertraege-phase2.md Abschnitt 4. Die App ändert nichts: SQLite wird nur lesend
geöffnet (`daten.py`), Redis nur über die Fassade `NurLesen` angesprochen (`lesen.py`).

Ereignisschleife: Jede SQLite-Abfrage läuft über `run_in_threadpool` in einem Thread mit eigener
Verbindung. Die Abfragen sind kurz (Primärschlüssel, vorhandene Indizes, rowid-Reihenfolge,
`LIMIT` höchstens 500); die wenigen Gruppierungen über ganze Tabellen blockieren so höchstens
einen Thread, nie die Schleife, in der auch der SSE-Strom läuft.

Fallinhalt (payload, result, Freitexte) wird unverändert als JSON-Daten ausgeliefert. Er ist nicht
vertrauenswürdig; die Oberfläche setzt ihn ausschließlich als Text ein.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool

from src.core.config import Settings, get_settings
from src.core.registry import load_registry
from src.dashboard.api import daten, lesen

log = logging.getLogger("dashboard")

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
STREAM_INTERVAL_S = 2.0
KEEPALIVE_S = 15.0

HINWEISSEITE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><title>medic-center Dashboard</title></head>
<body><h1>medic-center Dashboard</h1>
<p>Die Oberfläche (<code>src/dashboard/static/index.html</code>) ist noch nicht vorhanden.</p>
<p>Die API läuft, zum Beispiel <a href="/api/overview">/api/overview</a> und
<a href="/api/agents">/api/agents</a>. Alle Daten sind synthetisch.</p>
</body></html>
"""


class NurLesendeMethoden:
    """ASGI-Schicht vor dem Routing: Alles außer GET und HEAD endet mit 405, auf jedem Pfad,
    auch auf unbekannten und unter /static. Die App hat damit keinen schreibenden Eingang."""

    ERLAUBT = ("GET", "HEAD")

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] not in self.ERLAUBT:
            response = JSONResponse(
                {"detail": "Nur GET: Das Dashboard ist rein lesend"},
                status_code=405,
                headers={"Allow": ", ".join(self.ERLAUBT)},
            )
            await response(scope, receive, send)
            return
        if scope["type"] == "http" and scope["method"] == "HEAD":
            # HEAD: Status und Kopfzeilen wie bei GET, aber nie ein Körper.
            async def send_ohne_koerper(message) -> None:
                if message["type"] == "http.response.body":
                    message = {"type": "http.response.body", "body": b"", "more_body": False}
                await send(message)

            await self.app(scope, receive, send_ohne_koerper)
            return
        await self.app(scope, receive, send)


class Ordner(StaticFiles):
    """Statische Dateien. Fehlt der Ordner (Oberfläche noch nicht gebaut), gibt es 404 statt eines
    Laufzeitfehlers. Der Unterordner `dev/` (Entwicklungshilfen der Oberfläche) wird nie ausgeliefert."""

    GESPERRT = ("dev",)

    async def check_config(self) -> None:
        with contextlib.suppress(RuntimeError):
            await super().check_config()

    async def get_response(self, path: str, scope):
        # `path` ist hier bereits normalisiert (kein `..`, kein `./`).
        erster = Path(path).parts[0].lower() if Path(path).parts else ""
        if erster in self.GESPERRT:
            raise HTTPException(404)
        return await super().get_response(path, scope)


def limit_param(limit: Annotated[str | None, Query()] = None) -> int:
    """`limit`: fehlt oder leer → 50; ganze Zahl von 1 bis 500; alles andere → 422."""
    if limit is None or limit.strip() == "":
        return daten.LIMIT_DEFAULT
    try:
        value = int(limit)
    except ValueError:
        raise HTTPException(422, "limit muss eine ganze Zahl sein") from None
    if not 1 <= value <= daten.LIMIT_MAX:
        raise HTTPException(422, f"limit muss zwischen 1 und {daten.LIMIT_MAX} liegen")
    return value


Limit = Annotated[int, Depends(limit_param)]


def create_app(
    settings: Settings | None = None,
    redis=None,
    *,
    stream_interval_s: float = STREAM_INTERVAL_S,
    keepalive_s: float = KEEPALIVE_S,
    static_dir: str | Path | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    own_redis = redis is None
    if own_redis:
        from redis.asyncio import Redis

        redis = Redis.from_url(settings.redis_url, decode_responses=True)
    r = lesen.NurLesen(redis)
    registry = load_registry(settings.registry_path)
    db_path = settings.db_path
    static = Path(static_dir) if static_dir is not None else STATIC_DIR

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        if own_redis:
            await redis.aclose()

    # Keine automatischen Doku-Routen: Die App bietet genau die Pfade aus dem Vertrag.
    app = FastAPI(
        title="medic-center Dashboard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(NurLesendeMethoden)
    app.state.sse_clients = 0

    @app.exception_handler(RedisError)
    async def _redis_error(_request, exc: RedisError):
        log.warning("Redis nicht lesbar: %s", type(exc).__name__)
        return JSONResponse({"detail": f"Redis nicht lesbar ({type(exc).__name__})"}, status_code=503)

    @app.exception_handler(sqlite3.Error)
    async def _sqlite_error(_request, exc: sqlite3.Error):
        log.warning("Datenbank nicht lesbar: %s", exc)
        return JSONResponse({"detail": f"Datenbank nicht lesbar ({type(exc).__name__})"}, status_code=503)

    # -- Bausteine ---------------------------------------------------------------------------
    async def build_overview() -> dict[str, Any]:
        now = time.time()
        beats = await lesen.heartbeats(r, registry)
        fresh = {
            name: [b for b in items if lesen.is_fresh(b, now, settings.stale_after_s)]
            for name, items in beats.items()
        }
        aktiv = sum(1 for items in fresh.values() if items)
        counts = await run_in_threadpool(daten.overview_counts, db_path)
        betrieb = await lesen.prozesse(r, registry, settings.stale_after_s, now)
        return {
            "engine": betrieb["engine"],
            "prozesse": betrieb["prozesse"],
            "sim_time": await lesen.sim_time(r, settings.time_factor, now),
            "llm_mode": settings.llm_mode,
            "time_factor": settings.time_factor,
            "cases_per_hour": settings.cases_per_hour,
            "agents": {
                "gesamt": len(registry.agents),
                "aktiv": aktiv,
                "stub": sum(1 for items in fresh.values() if items and any(b.get("stub") for b in items)),
                "ausgefallen": len(registry.agents) - aktiv,
            },
            "cases": counts["cases"],
            "kosten": await lesen.budget(r, settings.daily_budget_usd),
            "dlq": counts["dlq"],
            "offene_freigaben": counts["offene_freigaben"],
            "backpressure": await lesen.backpressure(r, registry, settings.backpressure_max_len),
        }

    # Mehrere SSE-Verbindungen teilen sich einen Schnappschuss je halbem Intervall, damit die
    # Last auf Redis und SQLite nicht mit der Zahl offener Browserfenster wächst.
    snapshot: dict[str, Any] = {"at": 0.0, "value": None}
    snapshot_lock = asyncio.Lock()

    async def shared_overview() -> dict[str, Any]:
        async with snapshot_lock:
            if snapshot["value"] is None or time.monotonic() - snapshot["at"] >= stream_interval_s / 2:
                snapshot["value"] = await build_overview()
                snapshot["at"] = time.monotonic()
            return snapshot["value"]

    # -- Endpunkte ---------------------------------------------------------------------------
    def route(path: str):
        """GET und HEAD (HEAD liefert dieselben Kopfzeilen ohne Körper, siehe NurLesendeMethoden)."""
        return app.api_route(path, methods=["GET", "HEAD"])

    def liste(response: Response, ergebnis: tuple[list[dict[str, Any]], int]) -> list[dict[str, Any]]:
        """Körper bleibt die Liste; die Gesamtzahl (ohne `limit`) steht im Kopf X-Total-Count."""
        rows, total = ergebnis
        response.headers["X-Total-Count"] = str(total)
        return rows

    @route("/api/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @route("/api/overview")
    async def overview() -> dict[str, Any]:
        return await build_overview()

    @route("/api/agents")
    async def agents(response: Response) -> list[dict[str, Any]]:
        now = time.time()
        beats = await lesen.heartbeats(r, registry)
        backlog = {s["agent"]: s["backlog"] for s in await lesen.all_stream_stats(r, registry, False)}
        table = await run_in_threadpool(daten.agent_status, db_path)
        result = []
        for spec in registry.agents:
            items = beats[spec.name]
            row = table.get(spec.name)
            entry: dict[str, Any] = {
                "agent": spec.name,
                "group": spec.group,
                "kind": spec.kind,
                "tier": spec.tier,
                "description": spec.description,
                "status": lesen.KEIN_LEBENSZEICHEN,
                "detail": "",
                "stub": None,
                "restarts": 0,
                "processed": 0,
                "errors": 0,
                "last_seen_real": None,
                "age_s": None,
                "backlog": backlog.get(spec.name, 0),
            }
            if items:
                # Jüngstes Lebenszeichen bestimmt Status und Alter; Zähler sind die Summe der Replikate.
                newest = max(items, key=lambda b: b["ts"])
                entry["detail"] = str(newest.get("detail") or "")
                entry["stub"] = bool(newest.get("stub"))
                entry["restarts"] = sum(int(b.get("restarts") or 0) for b in items)
                entry["processed"] = sum(int(b.get("processed") or 0) for b in items)
                entry["errors"] = sum(int(b.get("errors") or 0) for b in items)
                entry["last_seen_real"] = newest["ts"]
                if lesen.is_fresh(newest, now, settings.stale_after_s):
                    entry["status"] = str(newest.get("status") or "")
            if entry["status"] == lesen.KEIN_LEBENSZEICHEN and row:
                # Ohne frisches Lebenszeichen: letzter Stand des Supervisors (z. B. der Ausfallgrund).
                entry["detail"] = row["detail"] or entry["detail"]
                if not items:
                    entry["restarts"] = row["restarts"]
                    entry["processed"] = row["processed"]
                    entry["errors"] = row["errors"]
                    entry["last_seen_real"] = row["last_seen_real"] or None
            if entry["last_seen_real"] is not None:
                entry["age_s"] = round(max(0.0, now - entry["last_seen_real"]), 1)
            result.append(entry)
        return liste(response, (result, len(result)))

    @route("/api/cases/summary")
    async def cases_summary(response: Response) -> list[dict[str, Any]]:
        rows = await run_in_threadpool(daten.cases_summary, db_path)
        return liste(response, (rows, len(rows)))

    @route("/api/cases")
    async def cases(
        response: Response,
        limit: Limit,
        status: str | None = None,
        playbook: str | None = None,
        type: str | None = None,  # noqa: A002 - Parametername aus dem Vertrag
    ) -> list[dict[str, Any]]:
        return liste(response, await run_in_threadpool(daten.cases, db_path, status, playbook, type, limit))

    @route("/api/trace/{ident}")
    async def trace(ident: str) -> dict[str, Any]:
        found = await run_in_threadpool(daten.trace, db_path, ident)
        if found is None:
            raise HTTPException(404, "Kein Fall mit dieser trace_id oder case_id")
        return found

    @route("/api/queues")
    async def queues() -> dict[str, Any]:
        return await lesen.queues(r, registry)

    @route("/api/costs")
    async def costs() -> dict[str, Any]:
        stand = await lesen.budget(r, settings.daily_budget_usd)
        return {**stand, "mode": settings.llm_mode, **await run_in_threadpool(daten.costs, db_path)}

    @route("/api/dlq")
    async def dlq(response: Response, limit: Limit) -> list[dict[str, Any]]:
        return liste(response, await run_in_threadpool(daten.dlq, db_path, limit))

    @route("/api/reviews")
    async def reviews(response: Response, limit: Limit, status: str | None = None) -> list[dict[str, Any]]:
        return liste(response, await run_in_threadpool(daten.reviews, db_path, status, limit))

    @route("/api/decisions")
    async def decisions(response: Response, limit: Limit) -> list[dict[str, Any]]:
        return liste(response, await run_in_threadpool(daten.decisions, db_path, limit))

    @route("/api/alerts")
    async def alerts(response: Response, limit: Limit) -> list[dict[str, Any]]:
        # Aus der Tabelle `audit`, nicht aus stream:events: Der Strom wird gekürzt (B16-2).
        return liste(response, await run_in_threadpool(daten.alerts, db_path, limit))

    sse_headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

    @route("/api/stream")
    async def stream(request: Request) -> Response:
        if request.method == "HEAD":  # kein endloser Strom für eine Anfrage ohne Körper
            return Response(media_type="text/event-stream", headers=sse_headers)

        async def events():
            # Bricht die Verbindung ab, beendet Starlette diesen Generator (Abbruch im `sleep`);
            # `finally` läuft in jedem Fall.
            app.state.sse_clients += 1
            try:
                yield ": verbunden\n\n"
                next_update = time.monotonic()
                next_ping = next_update + keepalive_s
                while True:
                    now = time.monotonic()
                    if now >= next_update:
                        next_update = now + stream_interval_s
                        try:
                            data = json.dumps(await shared_overview(), ensure_ascii=False)
                            yield f"event: update\ndata: {data}\n\n"
                        except (RedisError, sqlite3.Error) as exc:
                            # Der Strom bleibt offen. Kommentar wie bisher, dazu ein benanntes Ereignis,
                            # das die Oberfläche auswerten kann (B16-5).
                            quelle = "Redis" if isinstance(exc, RedisError) else "Datenbank"
                            text = json.dumps(
                                {"fehler": f"{quelle} nicht lesbar ({type(exc).__name__})"},
                                ensure_ascii=False,
                            )
                            yield f": fehler {type(exc).__name__}\n\nevent: fehler\ndata: {text}\n\n"
                    if now >= next_ping:
                        next_ping = now + keepalive_s
                        yield ": ping\n\n"
                    await asyncio.sleep(max(0.0, min(next_update, next_ping) - time.monotonic()))
            finally:
                app.state.sse_clients -= 1

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers=sse_headers,
        )

    @route("/")
    async def index():
        page = static / "index.html"
        if page.is_file():
            return FileResponse(page, media_type="text/html")
        return HTMLResponse(HINWEISSEITE)

    app.mount("/static", Ordner(directory=static, check_dir=False), name="static")
    return app
