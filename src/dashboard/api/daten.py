"""Lesender Zugriff auf die SQLite-Datei des Netzwerks.

- Die Datei wird ausschließlich mit `file:<pfad>?mode=ro` geöffnet, zusätzlich `PRAGMA query_only`.
  Die Klasse `Store` wird hier bewusst nicht benutzt: Sie legt Tabellen an und schreibt.
- Je Aufruf eine eigene, kurzlebige Verbindung. Die Funktionen sind synchron und werden von der App
  in einem Thread ausgeführt (`run_in_threadpool`); so hält keine Abfrage die Ereignisschleife an,
  und keine Verbindung wandert zwischen Threads.
- Fehlt die Datei oder eine Tabelle, liefern die Funktionen leere Listen, 0 oder None. Jeder andere
  Fehler (z. B. beschädigte Datei) wird nicht verschluckt; die App antwortet dann mit 503.
- SQL ist durchgehend parametrisiert. Wo Filter wahlweise gelten, wird der Text nur aus festen
  Bausteinen zusammengesetzt, Werte gehen immer über Platzhalter.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

BUSY_TIMEOUT_S = 1.0
LIMIT_DEFAULT = 50
LIMIT_MAX = 500
ALERT_AKTIONEN = ("ops.alert", "agent.restarted", "agent.stale")
# Listenausschnitt plus Gesamtzahl ohne `limit` (für den Kopf X-Total-Count)
Seite = tuple[list[dict[str, Any]], int]


def connect_ro(path: str) -> sqlite3.Connection:
    """Öffnet die Datenbank nur lesend. Schlägt fehl, wenn die Datei fehlt (mode=ro legt nichts an)."""
    uri = f"file:{quote(os.path.abspath(path))}?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def _fehlt(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "unable to open database file" in text or "no such table" in text


def iso(ts: Any) -> str | None:
    """Simulierte Zeit (Unix-Sekunden in der Datenbank) als ISO-Text, wie `SimClock.iso`."""
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def parse_json(text: Any) -> Any:
    """JSON-Spalte als Objekt. Unlesbares bleibt Text; NaN/Infinity werden zu null (kein gültiges JSON)."""
    if not isinstance(text, str):
        return text
    try:
        return json.loads(text, parse_constant=lambda _name: None)
    except ValueError:
        return text


def _sim(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """Wandelt alle Felder `*_sim` einer Zeile in ISO-Text um."""
    if row is None:
        return None
    return {key: (iso(value) if key.endswith("_sim") else value) for key, value in row.items()}


class Leser:
    """Eine lesende Verbindung für die Dauer eines `with`-Blocks."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.db: sqlite3.Connection | None = None

    def __enter__(self) -> Leser:
        try:
            self.db = connect_ro(self.path)
        except sqlite3.OperationalError as exc:
            if not _fehlt(exc):
                raise
            self.db = None  # Datei gibt es noch nicht
        return self

    def __exit__(self, *_exc) -> None:
        if self.db is not None:
            self.db.close()

    def rows(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        if self.db is None:
            return []
        try:
            return [dict(row) for row in self.db.execute(sql, params).fetchall()]
        except sqlite3.OperationalError as exc:
            if _fehlt(exc):
                return []
            raise

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.rows(sql, params)
        return rows[0] if rows else None

    def count(self, sql: str, params: tuple = ()) -> int:
        row = self.one(sql, params)
        return int(row["n"]) if row else 0


# -- Übersicht -------------------------------------------------------------------------------
def overview_counts(path: str) -> dict[str, Any]:
    with Leser(path) as db:
        je_status = {
            row["status"]: row["n"]
            for row in db.rows("SELECT status, COUNT(*) AS n FROM case_state GROUP BY status ORDER BY status")
        }
        return {
            "cases": {
                "gesamt": db.count("SELECT COUNT(*) AS n FROM cases"),
                "je_status": je_status,
                # Angelegt, aber (noch) nicht von der Engine übernommen. Wächst die Zahl, steht die Engine.
                "ohne_zustand": db.count(
                    "SELECT COUNT(*) AS n FROM cases c LEFT JOIN case_state s ON s.case_id=c.case_id"
                    " WHERE s.case_id IS NULL"
                ),
            },
            "dlq": db.count("SELECT COUNT(*) AS n FROM dead_letter"),
            "offene_freigaben": db.count("SELECT COUNT(*) AS n FROM human_review WHERE status=?", ("offen",)),
        }


def agent_status(path: str) -> dict[str, dict[str, Any]]:
    """Letzter vom Supervisor geschriebener Stand je Agent (Rückfall, wenn das Lebenszeichen fehlt)."""
    with Leser(path) as db:
        return {
            row["agent"]: row
            for row in db.rows(
                "SELECT agent, status, restarts, processed, errors, last_seen_real, detail FROM agent_status"
            )
        }


# -- Fälle -----------------------------------------------------------------------------------
def cases_summary(path: str) -> list[dict[str, Any]]:
    with Leser(path) as db:
        return db.rows(
            "SELECT playbook, status, COUNT(*) AS n FROM case_state"
            " GROUP BY playbook, status ORDER BY playbook, status"
        )


def cases(
    path: str,
    status: str | None = None,
    playbook: str | None = None,
    case_type: str | None = None,
    limit: int = LIMIT_DEFAULT,
) -> Seite:
    """Neueste zuerst nach Anlage. Sortiert wird über die rowid von `cases` (Einfügereihenfolge),
    dafür braucht SQLite weder Index noch Sortierschritt."""
    where: list[str] = []
    params: list[Any] = []
    if status:
        where.append("s.status=?")
        params.append(status)
    if playbook:
        where.append("s.playbook=?")
        params.append(playbook)
    if case_type:
        where.append("c.type=?")
        params.append(case_type)
    quelle = " FROM cases c LEFT JOIN case_state s ON s.case_id=c.case_id"
    if where:
        quelle += " WHERE " + " AND ".join(where)
    sql = (
        "SELECT c.case_id, c.type, c.trace_id, s.playbook, s.status, s.step_id, s.agent, s.detail,"
        " c.created_sim, s.updated_real" + quelle + " ORDER BY c.rowid DESC LIMIT ?"
    )
    with Leser(path) as db:
        total = db.count("SELECT COUNT(*) AS n" + quelle, tuple(params))
        return [_sim(row) for row in db.rows(sql, (*params, limit))], total


def trace(path: str, ident: str) -> dict[str, Any] | None:
    """Fallspur zu `case_id` oder `trace_id`. None, wenn es den Fall nicht gibt."""
    with Leser(path) as db:
        case = db.one("SELECT * FROM cases WHERE case_id=?", (ident,))
        if case is None:
            case = db.one("SELECT * FROM cases WHERE trace_id=? ORDER BY rowid DESC LIMIT 1", (ident,))
        if case is None:
            return None
        case_id = case["case_id"]
        case["payload"] = parse_json(case["payload"])
        steps = db.rows(
            "SELECT step, agent, outcome, note, attempts, duration_ms, finished_sim, result"
            " FROM steps WHERE case_id=? ORDER BY id",
            (case_id,),
        )
        for step in steps:
            step["result"] = parse_json(step["result"])
        # Je Fall sind mehrere Freigabe-Einträge möglich (höchstens einer offen). `reviews` zeigt
        # alle in zeitlicher Reihenfolge, `review` ist der neueste.
        reviews_ = [
            _sim(row) for row in db.rows("SELECT * FROM human_review WHERE case_id=? ORDER BY id", (case_id,))
        ]
        return {
            "case": _sim(case),
            "state": _sim(db.one("SELECT * FROM case_state WHERE case_id=?", (case_id,))),
            "steps": [_sim(step) for step in steps],
            "llm_calls": db.rows("SELECT * FROM llm_calls WHERE case_id=? ORDER BY id", (case_id,)),
            "audit": [
                _sim(row) for row in db.rows("SELECT * FROM audit WHERE case_id=? ORDER BY id", (case_id,))
            ],
            "review": reviews_[-1] if reviews_ else None,
            "reviews": reviews_,
        }


# -- Kosten ----------------------------------------------------------------------------------
def costs(path: str) -> dict[str, list[dict[str, Any]]]:
    """Aufschlüsselung über die ganze Tabelle `llm_calls` (alle Tage), nichts geschätzt."""
    with Leser(path) as db:
        return {
            "je_agent": db.rows(
                "SELECT agent, COUNT(*) AS calls, COALESCE(SUM(cost_usd),0) AS cost_usd,"
                " COALESCE(SUM(input_tokens),0) AS input_tokens,"
                " COALESCE(SUM(output_tokens),0) AS output_tokens,"
                " COALESCE(SUM(cache_read_tokens),0) AS cache_read_tokens"
                " FROM llm_calls GROUP BY agent ORDER BY cost_usd DESC, agent"
            ),
            "je_modell": db.rows(
                "SELECT model, COUNT(*) AS calls, COALESCE(SUM(cost_usd),0) AS cost_usd"
                " FROM llm_calls GROUP BY model ORDER BY cost_usd DESC, model"
            ),
            "je_status": db.rows(
                "SELECT status, COUNT(*) AS n FROM llm_calls GROUP BY status ORDER BY n DESC, status"
            ),
        }


# -- Listen ----------------------------------------------------------------------------------
def dlq(path: str, limit: int = LIMIT_DEFAULT) -> Seite:
    with Leser(path) as db:
        rows = db.rows(
            "SELECT id, ts_real, agent, case_id, step, reason, stream, msg_id FROM dead_letter"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return rows, db.count("SELECT COUNT(*) AS n FROM dead_letter")


def reviews(path: str, status: str | None = None, limit: int = LIMIT_DEFAULT) -> Seite:
    """Alle Einträge, neueste zuerst. Ein Fall kann mehrfach vorkommen (höchstens einmal offen)."""
    quelle = " FROM human_review"
    params: list[Any] = []
    if status:
        quelle += " WHERE status=?"
        params.append(status)
    sql = (
        "SELECT case_id, trace_id, playbook, reason, summary, status, decided_by, decision_note,"
        " created_sim, decided_real" + quelle + " ORDER BY id DESC LIMIT ?"
    )
    with Leser(path) as db:
        total = db.count("SELECT COUNT(*) AS n" + quelle, tuple(params))
        return [_sim(row) for row in db.rows(sql, (*params, limit))], total


def decisions(path: str, limit: int = LIMIT_DEFAULT) -> Seite:
    with Leser(path) as db:
        rows = db.rows(
            "SELECT id, ts_real, ts_sim, trigger, runbook, case_id, decision, reasoning, actions,"
            " human_informed FROM orchestrator_decisions ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        total = db.count("SELECT COUNT(*) AS n FROM orchestrator_decisions")
    for row in rows:
        row["actions"] = parse_json(row["actions"])
        row["human_informed"] = bool(row["human_informed"])
    return [_sim(row) for row in rows], total


def alerts(path: str, limit: int = LIMIT_DEFAULT) -> Seite:
    """Betriebsmeldungen aus dem Audit-Trail, neueste zuerst: `ops.alert`, `agent.restarted`,
    `agent.stale`. Die Tabelle bleibt, auch wenn `stream:events` gekürzt wird. `data` ist der
    Audit-Eintrag (`detail`, vom Audit-Logger als JSON mit Kennungen geschrieben), `art` die Aktion.
    Für `action` gibt es keinen Index; die Abfrage läuft rückwärts über die rowid bis `limit`."""
    marks = ",".join("?" for _ in ALERT_AKTIONEN)
    with Leser(path) as db:
        rows = db.rows(
            f"SELECT ts_real, actor, action, detail FROM audit WHERE action IN ({marks})"
            " ORDER BY id DESC LIMIT ?",
            (*ALERT_AKTIONEN, limit),
        )
        total = db.count(f"SELECT COUNT(*) AS n FROM audit WHERE action IN ({marks})", ALERT_AKTIONEN)
    return [
        {
            "ts_real": row["ts_real"],
            "agent": row["actor"],
            "data": parse_json(row["detail"]),
            "art": row["action"],
        }
        for row in rows
    ], total
