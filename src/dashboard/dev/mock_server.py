"""Entwicklungs-Server für die Dashboard-Oberfläche. Nur Python-Standardbibliothek.

Liefert die statischen Dateien und alle Vertragsendpunkte aus docs/vertraege-phase2.md (Abschnitt 4)
mit erkennbar synthetischen Beispielantworten aus mock-daten.json, inklusive SSE. Er ersetzt nicht
die API (src/dashboard/api), sondern dient nur dazu, die Oberfläche ohne laufendes Netz anzusehen.

Start (aus dem Repo-Verzeichnis):
    python3 src/dashboard/dev/mock_server.py [--port 8099] [--leer] [--ohne-sse] [--fehler PFAD] [--stoerung VON-BIS]

    --leer       leeres Netz: keine Fälle, keine Meldungen, alle Agenten ohne Lebenszeichen
    --ohne-sse   /api/stream antwortet mit 503 (die Oberfläche muss dann alle 5 s abfragen)
    --fehler     dieser API-Pfad antwortet mit 500, z. B. --fehler /api/queues
    --stoerung   Datenquelle gestört zwischen VON und BIS Sekunden nach dem Start, z. B. --stoerung 20-45:
                 /api/* antwortet mit 503, der SSE-Strom sendet das Ereignis "fehler" statt "update"
    --alt        ältere API nachstellen: ohne engine, prozesse, ohne_zustand, reviews, X-Total-Count
"""

from __future__ import annotations

import argparse
import calendar
import copy
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
DATA_FILE = Path(__file__).resolve().parent / "mock-daten.json"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}
STARTED = time.time()


def load_data(leer: bool, alt: bool = False) -> dict:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if alt:
        data["overview"].pop("engine", None)
        data["overview"].pop("prozesse", None)
        data["overview"]["cases"].pop("ohne_zustand", None)
        for trace in data["traces"].values():
            trace.pop("reviews", None)
    if not leer:
        return data
    for agent in data["agents"]:
        agent.update(
            status="kein Lebenszeichen",
            stub=None,
            detail="",
            restarts=0,
            processed=0,
            errors=0,
            last_seen_real=None,
            age_s=None,
            backlog=0,
        )
    data["overview"].update(
        agents={"gesamt": len(data["agents"]), "aktiv": 0, "stub": 0, "ausgefallen": len(data["agents"])},
        cases={"gesamt": 0, "je_status": {}, "ohne_zustand": 0},
        engine={"aktiv": False, "alter_s": None},
        prozesse={"gesamt": 8, "aktiv": 0, "ausgefallen": sorted({a["group"] for a in data["agents"]})},
        kosten={"spent_usd": 0.0, "budget_usd": 5.0, "share": 0.0, "level": "normal"},
        dlq=0,
        offene_freigaben=0,
        backpressure={"aktiv": False, "max_backlog": 0, "schwelle": 25},
    )
    data["costs"] = {
        **data["overview"]["kosten"],
        "mode": "mock",
        "je_agent": [],
        "je_modell": [],
        "je_status": [],
    }
    data["queues"] = {"agents": [], "events_length": 0, "delayed": 0}
    for key in ("cases_summary", "cases", "dlq", "reviews", "decisions", "alerts"):
        data[key] = []
    data["traces"] = {}
    return data


def real_times(value, now: float):
    """Rechnet relative *_real-Felder (negative Sekunden) in Unix-Sekunden um."""
    if isinstance(value, dict):
        return {
            key: (
                now + val
                if key.endswith("_real") and isinstance(val, (int, float)) and val < 0
                else real_times(val, now)
            )
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [real_times(item, now) for item in value]
    return value


def sim_now(data: dict) -> str:
    base = calendar.timegm(time.strptime(data["sim_basis"][:19], "%Y-%m-%dT%H:%M:%S"))
    factor = data["overview"]["time_factor"]
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(base + (time.time() - STARTED) * factor))


def limited(rows: list, query: dict) -> list:
    try:
        limit = int(query.get("limit", ["50"])[0])
    except ValueError:
        limit = 50
    return rows[: max(1, min(limit, 500))]


def filtered(rows: list, query: dict, fields: dict) -> list:
    for param, field in fields.items():
        wanted = query.get(param, [""])[0]
        if wanted:
            rows = [row for row in rows if row.get(field) == wanted]
    return rows


class Handler(BaseHTTPRequestHandler):
    server_version = "medic-center-mock"
    protocol_version = "HTTP/1.1"
    data: dict = {}
    ohne_sse = False
    fehler = ""
    alt = False
    stoerung: tuple[float, float] | None = None

    def gestoert(self) -> bool:
        if self.stoerung is None:
            return False
        return self.stoerung[0] <= time.time() - STARTED < self.stoerung[1]

    def log_message(self, format, *args):  # noqa: A002 - Signatur der Basisklasse
        pass

    def send_body(self, status: int, body: bytes, content_type: str, total: int | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if total is not None and not self.alt:
            self.send_header("X-Total-Count", str(total))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload, status: int = 200, total: int | None = None, now: float = STARTED) -> None:
        # Zeitstempel beziehen sich auf den Serverstart und bleiben dann fest (wie echte Einträge);
        # nur Lebenszeichen der Agenten laufen mit der Uhr mit.
        body = json.dumps(real_times(payload, now), ensure_ascii=False).encode("utf-8")
        self.send_body(status, body, MIME[".json"], total)

    def send_list(self, rows: list, query: dict) -> None:
        self.send_json(limited(rows, query), total=len(rows))

    def overview(self) -> dict:
        overview = copy.deepcopy(self.data["overview"])
        overview["sim_time"] = sim_now(self.data)
        return overview

    def do_GET(self) -> None:  # noqa: N802 - Name von http.server vorgegeben
        url = urlparse(self.path)
        path, query = unquote(url.path), parse_qs(url.query)
        if path == "/":
            self.static("index.html")
        elif path.startswith("/static/"):
            self.static(path[len("/static/") :])
        elif path.startswith("/api/"):
            if self.fehler and path == self.fehler:
                self.send_json({"detail": "synthetischer Fehler des Mock-Servers"}, 500)
            elif self.gestoert() and path not in ("/api/health", "/api/stream"):
                self.send_json(
                    {"detail": "Datenquelle nicht lesbar (synthetische Störung des Mock-Servers)"}, 503
                )
            else:
                self.api(path, query)
        else:
            self.send_json({"detail": "nicht gefunden"}, 404)

    def static(self, name: str) -> None:
        target = (STATIC_DIR / name).resolve()
        if not target.is_relative_to(STATIC_DIR) or not target.is_file() or target.suffix not in MIME:
            self.send_json({"detail": "nicht gefunden"}, 404)
            return
        self.send_body(200, target.read_bytes(), MIME[target.suffix])

    def api(self, path: str, query: dict) -> None:
        data = self.data
        if path == "/api/health":
            self.send_json({"ok": True})
        elif path == "/api/overview":
            self.send_json(self.overview())
        elif path == "/api/agents":
            self.send_json(data["agents"], now=time.time())
        elif path == "/api/cases/summary":
            self.send_json(data["cases_summary"])
        elif path == "/api/cases":
            rows = filtered(
                data["cases"], query, {"status": "status", "playbook": "playbook", "type": "type"}
            )
            self.send_list(rows, query)
        elif path.startswith("/api/trace/"):
            wanted = path[len("/api/trace/") :]
            for case_id, trace in data["traces"].items():
                if wanted in (case_id, trace["case"]["trace_id"]):
                    self.send_json(trace)
                    return
            self.send_json({"detail": "unbekannt"}, 404)
        elif path == "/api/queues":
            self.send_json(data["queues"])
        elif path == "/api/costs":
            self.send_json(data["costs"])
        elif path == "/api/dlq":
            self.send_list(data["dlq"], query)
        elif path == "/api/reviews":
            self.send_list(filtered(data["reviews"], query, {"status": "status"}), query)
        elif path == "/api/decisions":
            self.send_list(data["decisions"], query)
        elif path == "/api/alerts":
            self.send_list(data["alerts"], query)
        elif path == "/api/stream":
            self.stream()
        else:
            self.send_json({"detail": "nicht gefunden"}, 404)

    def stream(self) -> None:
        if self.ohne_sse:
            self.send_json({"detail": "SSE im Mock-Server abgeschaltet"}, 503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        last_comment = time.time()
        try:
            self.wfile.write(b": verbunden\n\n")
            while not self.server.stopping:  # type: ignore[attr-defined]
                if self.gestoert():
                    self.wfile.write(b": fehler MockStoerung\n\n")
                    self.wfile.write('event: fehler\ndata: {"fehler": "synthetische Störung"}\n\n'.encode())
                else:
                    body = json.dumps(real_times(self.overview(), time.time()), ensure_ascii=False)
                    self.wfile.write(f"event: update\ndata: {body}\n\n".encode())
                if time.time() - last_comment >= 15:
                    self.wfile.write(b": ping\n\n")
                    last_comment = time.time()
                self.wfile.flush()
                time.sleep(2)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mock-Server für die Dashboard-Oberfläche (nur synthetische Daten)"
    )
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--leer", action="store_true", help="leeres Netz zeigen")
    parser.add_argument("--ohne-sse", action="store_true", help="/api/stream antwortet mit 503")
    parser.add_argument("--fehler", default="", help="API-Pfad, der mit 500 antwortet")
    parser.add_argument(
        "--stoerung", default="", help="VON-BIS in Sekunden nach dem Start: Datenquelle gestört"
    )
    parser.add_argument("--alt", action="store_true", help="ältere API ohne die Felder des Nachtrags")
    args = parser.parse_args()

    Handler.data = load_data(args.leer, args.alt)
    Handler.ohne_sse = args.ohne_sse
    Handler.fehler = args.fehler
    Handler.alt = args.alt
    if args.stoerung:
        von, bis = args.stoerung.split("-")
        Handler.stoerung = (float(von), float(bis))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    server.stopping = False  # type: ignore[attr-defined]
    print(
        f"Mock-Dashboard (synthetische Daten): http://127.0.0.1:{args.port}/  – Ende mit Strg+C", flush=True
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stopping = True  # type: ignore[attr-defined]
        server.server_close()


if __name__ == "__main__":
    main()
