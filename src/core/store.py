"""SQLite-Speicher für Fälle, Zustand, Schritte, Modellaufrufe, Audit, Freigaben und Betrieb.

Eine Datei, WAL-Modus, mehrere Prozesse schreiben mit kurzem Busy-Timeout. Alle Operationen
sind kurz und synchron. Idempotenz hängt an UNIQUE-Schlüsseln, nicht an Disziplin im Code:
ein Schritt-Ergebnis (case_id, step) kann genau einmal existieren.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    created_sim REAL NOT NULL,
    created_real REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS case_state (
    case_id TEXT PRIMARY KEY REFERENCES cases(case_id),
    playbook TEXT NOT NULL,
    playbook_version INTEGER NOT NULL DEFAULT 1,
    step_index INTEGER NOT NULL DEFAULT -1,
    step_id TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    handler TEXT NOT NULL DEFAULT '',
    deadline_sim REAL,
    detail TEXT NOT NULL DEFAULT '',
    updated_sim REAL NOT NULL,
    updated_real REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_state_status ON case_state(status);
CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    step TEXT NOT NULL,
    agent TEXT NOT NULL,
    outcome TEXT NOT NULL,
    result TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 1,
    trace_id TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    finished_sim REAL NOT NULL,
    finished_real REAL NOT NULL,
    UNIQUE(case_id, step)
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_real REAL NOT NULL,
    agent TEXT NOT NULL,
    model TEXT NOT NULL,
    tier TEXT NOT NULL,
    mode TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    case_id TEXT NOT NULL DEFAULT '',
    trace_id TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_case ON llm_calls(case_id);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_real REAL NOT NULL,
    ts_sim REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    case_id TEXT NOT NULL DEFAULT '',
    trace_id TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    dedup_key TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_audit_case ON audit(case_id);
CREATE TABLE IF NOT EXISTS human_review (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    trace_id TEXT NOT NULL DEFAULT '',
    playbook TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'offen',
    decided_by TEXT NOT NULL DEFAULT '',
    decision_note TEXT NOT NULL DEFAULT '',
    created_sim REAL NOT NULL,
    created_real REAL NOT NULL,
    decided_real REAL
);
CREATE TABLE IF NOT EXISTS dead_letter (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_real REAL NOT NULL,
    stream TEXT NOT NULL,
    msg_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    case_id TEXT NOT NULL DEFAULT '',
    step TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL,
    payload TEXT NOT NULL,
    UNIQUE(stream, msg_id)
);
CREATE TABLE IF NOT EXISTS agent_status (
    agent TEXT PRIMARY KEY,
    grp TEXT NOT NULL,
    status TEXT NOT NULL,
    restarts INTEGER NOT NULL DEFAULT 0,
    processed INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    last_seen_real REAL NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS orchestrator_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_real REAL NOT NULL,
    ts_sim REAL NOT NULL,
    trigger TEXT NOT NULL,
    runbook TEXT NOT NULL,
    case_id TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL,
    reasoning TEXT NOT NULL,
    actions TEXT NOT NULL DEFAULT '[]',
    human_informed INTEGER NOT NULL DEFAULT 0
);
"""

TERMINAL = ("abgeschlossen", "abgebrochen")
WAITING = ("wartet_auf_freigabe", "wartet_auf_rueckfrage", "eskaliert", "blockiert", "ohne_playbook")


def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA busy_timeout=5000")  # bewusst kürzer als die Heartbeat-Frist
        self._migrate_human_review()
        self.db.executescript(SCHEMA)
        # Je Fall höchstens EIN offener Eintrag, aber beliebig viele entschiedene (Verlauf).
        self.db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_review_offen ON human_review(case_id) WHERE status='offen'"
        )

    def _migrate_human_review(self) -> None:
        """Ältere Datenbanken hatten UNIQUE(case_id): Ein Fall konnte nur einmal in die Queue.
        SQLite kann die Bedingung nicht entfernen, also Tabelle umbenennen und Zeilen übernehmen."""
        row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='human_review'"
        ).fetchone()
        if row is None or "case_id TEXT NOT NULL UNIQUE" not in row["sql"]:
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            again = self.db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='human_review'"
            ).fetchone()
            if again is not None and "case_id TEXT NOT NULL UNIQUE" in again["sql"]:
                self.db.execute("DROP TABLE IF EXISTS human_review_alt")
                self.db.execute("ALTER TABLE human_review RENAME TO human_review_alt")
                self.db.execute(again["sql"].replace("case_id TEXT NOT NULL UNIQUE", "case_id TEXT NOT NULL"))
                self.db.execute("INSERT INTO human_review SELECT * FROM human_review_alt")
                self.db.execute("DROP TABLE human_review_alt")
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.db.close()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.db.execute(sql, params)

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        with self._lock:
            return _row(self.db.execute(sql, params).fetchone())

    # -- Fälle -----------------------------------------------------------------------------
    def create_case(
        self,
        case_id: str,
        case_type: str,
        trace_id: str,
        payload: dict,
        created_sim: float,
        source: str = "",
    ) -> bool:
        cur = self._exec(
            "INSERT OR IGNORE INTO cases(case_id,type,trace_id,payload,source,created_sim,created_real)"
            " VALUES(?,?,?,?,?,?,?)",
            (
                case_id,
                case_type,
                trace_id,
                json.dumps(payload, ensure_ascii=False),
                source,
                created_sim,
                time.time(),
            ),
        )
        return cur.rowcount == 1

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM cases WHERE case_id=?", (case_id,))
        if row:
            row["payload"] = json.loads(row["payload"])
        return row

    # -- Zustand ---------------------------------------------------------------------------
    def set_case_state(self, case_id: str, *, now_sim: float, **fields: Any) -> None:
        """Legt den Zustand an oder ändert einzelne Felder."""
        allowed = {
            "playbook",
            "playbook_version",
            "step_index",
            "step_id",
            "agent",
            "status",
            "handler",
            "deadline_sim",
            "detail",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unbekannte Zustandsfelder: {unknown}")
        with self._lock:
            exists = self.db.execute("SELECT 1 FROM case_state WHERE case_id=?", (case_id,)).fetchone()
            if exists:
                sets = ", ".join(f"{k}=?" for k in fields)
                self.db.execute(
                    f"UPDATE case_state SET {sets}, updated_sim=?, updated_real=? WHERE case_id=?",  # noqa: S608
                    (*fields.values(), now_sim, time.time(), case_id),
                )
            else:
                cols = ["case_id", *fields.keys(), "updated_sim", "updated_real"]
                marks = ",".join("?" for _ in cols)
                self.db.execute(
                    f"INSERT INTO case_state({','.join(cols)}) VALUES({marks})",  # noqa: S608
                    (case_id, *fields.values(), now_sim, time.time()),
                )

    def get_case_state(self, case_id: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM case_state WHERE case_id=?", (case_id,))

    def cases_without_state(self, older_than_real: float) -> list[dict[str, Any]]:
        """Fälle, die gespeichert, aber nie von der Engine übernommen wurden (Ereignis ging verloren)."""
        return self.query(
            "SELECT c.case_id, c.trace_id, c.type, c.source FROM cases c LEFT JOIN case_state s"
            " ON s.case_id=c.case_id WHERE s.case_id IS NULL AND c.created_real<?",
            (older_than_real,),
        )

    def count_steps_like(self, case_id: str, prefix: str) -> int:
        row = self.one(
            "SELECT COUNT(*) AS n FROM steps WHERE case_id=? AND (step=? OR step LIKE ?)",
            (case_id, prefix, prefix + "#%"),
        )
        return int(row["n"]) if row else 0

    def cases_past_deadline(self, now_sim: float) -> list[dict[str, Any]]:
        return self.query(
            "SELECT * FROM case_state WHERE status='laeuft' AND deadline_sim IS NOT NULL AND deadline_sim<=?",
            (now_sim,),
        )

    # -- Schritte --------------------------------------------------------------------------
    def save_step(
        self,
        case_id: str,
        step: str,
        agent: str,
        outcome: str,
        result: dict,
        *,
        finished_sim: float,
        note: str = "",
        attempts: int = 1,
        trace_id: str = "",
        duration_ms: int = 0,
    ) -> bool:
        """Speichert ein Schritt-Ergebnis genau einmal. False, wenn es schon existiert."""
        cur = self._exec(
            "INSERT OR IGNORE INTO steps(case_id,step,agent,outcome,result,note,attempts,trace_id,"
            "duration_ms,finished_sim,finished_real) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                case_id,
                step,
                agent,
                outcome,
                json.dumps(result, ensure_ascii=False),
                note,
                attempts,
                trace_id,
                duration_ms,
                finished_sim,
                time.time(),
            ),
        )
        return cur.rowcount == 1

    def get_step(self, case_id: str, step: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM steps WHERE case_id=? AND step=?", (case_id, step))
        if row:
            row["result"] = json.loads(row["result"])
        return row

    def get_steps(self, case_id: str) -> list[dict[str, Any]]:
        rows = self.query("SELECT * FROM steps WHERE case_id=? ORDER BY id", (case_id,))
        for row in rows:
            row["result"] = json.loads(row["result"])
        return rows

    def get_results(self, case_id: str) -> dict[str, dict]:
        """Ergebnisse der bisherigen Schritte, je Agent das jüngste."""
        return {row["agent"]: row["result"] for row in self.get_steps(case_id)}

    # -- Modellaufrufe ---------------------------------------------------------------------
    def log_llm_call(self, **fields: Any) -> None:
        fields.setdefault("ts_real", time.time())
        cols = ",".join(fields)
        marks = ",".join("?" for _ in fields)
        self._exec(f"INSERT INTO llm_calls({cols}) VALUES({marks})", tuple(fields.values()))  # noqa: S608

    # -- Audit -----------------------------------------------------------------------------
    def audit(
        self,
        actor: str,
        action: str,
        *,
        ts_sim: float,
        case_id: str = "",
        trace_id: str = "",
        detail: str | dict = "",
        dedup_key: str | None = None,
    ) -> None:
        if isinstance(detail, dict):
            detail = json.dumps(detail, ensure_ascii=False)
        self._exec(
            "INSERT OR IGNORE INTO audit(ts_real,ts_sim,actor,action,case_id,trace_id,detail,dedup_key)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (time.time(), ts_sim, actor, action, case_id, trace_id, detail, dedup_key),
        )

    # -- Freigaben -------------------------------------------------------------------------
    def add_human_review(
        self,
        case_id: str,
        *,
        reason: str,
        created_sim: float,
        trace_id: str = "",
        playbook: str = "",
        summary: str = "",
    ) -> bool:
        """Legt einen offenen Eintrag an. Gibt es für den Fall schon einen offenen, bleibt der
        bestehen (False): Der Mensch sieht den ersten Anlass, der spätere steht im Fallzustand."""
        cur = self._exec(
            "INSERT OR IGNORE INTO human_review(case_id,trace_id,playbook,reason,summary,created_sim,created_real)"
            " VALUES(?,?,?,?,?,?,?)",
            (case_id, trace_id, playbook, reason, summary, created_sim, time.time()),
        )
        return cur.rowcount == 1

    def decide_review(self, case_id: str, status: str, decided_by: str, note: str = "") -> bool:
        cur = self._exec(
            "UPDATE human_review SET status=?, decided_by=?, decision_note=?, decided_real=?"
            " WHERE case_id=? AND status='offen'",
            (status, decided_by, note, time.time(), case_id),
        )
        return cur.rowcount == 1

    # -- Dead Letter -----------------------------------------------------------------------
    def add_dead_letter(
        self,
        stream: str,
        msg_id: str,
        agent: str,
        reason: str,
        payload: str,
        case_id: str = "",
        step: str = "",
    ) -> bool:
        cur = self._exec(
            "INSERT OR IGNORE INTO dead_letter(ts_real,stream,msg_id,agent,case_id,step,reason,payload)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (time.time(), stream, msg_id, agent, case_id, step, reason, payload),
        )
        return cur.rowcount == 1

    # -- Agentenstatus ---------------------------------------------------------------------
    def set_agent_status(self, agent: str, grp: str, status: str, **fields: Any) -> None:
        data = {
            "restarts": 0,
            "processed": 0,
            "errors": 0,
            "last_seen_real": 0.0,
            "detail": "",
            **fields,
        }
        self._exec(
            "INSERT INTO agent_status(agent,grp,status,restarts,processed,errors,last_seen_real,detail)"
            " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(agent) DO UPDATE SET grp=excluded.grp,"
            " status=excluded.status, restarts=excluded.restarts, processed=excluded.processed,"
            " errors=excluded.errors, last_seen_real=excluded.last_seen_real, detail=excluded.detail",
            (
                agent,
                grp,
                status,
                data["restarts"],
                data["processed"],
                data["errors"],
                data["last_seen_real"],
                data["detail"],
            ),
        )

    # -- Orchestrator ----------------------------------------------------------------------
    def add_orchestrator_decision(
        self,
        *,
        trigger: str,
        runbook: str,
        decision: str,
        reasoning: str,
        ts_sim: float,
        case_id: str = "",
        actions: list | None = None,
        human_informed: bool = False,
    ) -> None:
        self._exec(
            "INSERT INTO orchestrator_decisions(ts_real,ts_sim,trigger,runbook,case_id,decision,reasoning,"
            "actions,human_informed) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                time.time(),
                ts_sim,
                trigger,
                runbook,
                case_id,
                decision,
                reasoning,
                json.dumps(actions or [], ensure_ascii=False),
                int(human_informed),
            ),
        )
