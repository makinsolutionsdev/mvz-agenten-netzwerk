"""B16: direkte, nur lesende Abfragen gegen /data/medic.db (Quelle für die Zahlenvergleiche).

Aufruf (vom Host, Skript geht per stdin in den Container):
    docker compose exec -T engine python - < docs/pruefung/phase2/b16/quelle_sqlite.py
"""

import json
import sqlite3

db = sqlite3.connect("file:/data/medic.db?mode=ro", uri=True)
db.row_factory = sqlite3.Row


def q(sql, *p):
    return [dict(r) for r in db.execute(sql, p).fetchall()]


out = {
    "cases_gesamt": q("SELECT COUNT(*) n FROM cases")[0]["n"],
    "case_state_je_status": {
        r["status"]: r["n"] for r in q("SELECT status, COUNT(*) n FROM case_state GROUP BY status")
    },
    "case_state_je_playbook_status": q(
        "SELECT playbook, status, COUNT(*) n FROM case_state GROUP BY playbook, status ORDER BY playbook, status"
    ),
    "cases_je_typ": {r["type"]: r["n"] for r in q("SELECT type, COUNT(*) n FROM cases GROUP BY type")},
    "dead_letter": q("SELECT COUNT(*) n FROM dead_letter")[0]["n"],
    "human_review_offen": q("SELECT COUNT(*) n FROM human_review WHERE status='offen'")[0]["n"],
    "human_review_gesamt": q("SELECT COUNT(*) n FROM human_review")[0]["n"],
    "orchestrator_decisions": q("SELECT COUNT(*) n FROM orchestrator_decisions")[0]["n"],
    "llm_calls_gesamt": q("SELECT COUNT(*) n, ROUND(SUM(cost_usd),10) cost FROM llm_calls")[0],
    "llm_calls_je_agent": q(
        "SELECT agent, COUNT(*) calls, ROUND(SUM(cost_usd),10) cost_usd, SUM(input_tokens) input_tokens,"
        " SUM(output_tokens) output_tokens FROM llm_calls GROUP BY agent ORDER BY agent"
    ),
    "llm_calls_je_modell": q(
        "SELECT model, COUNT(*) calls, ROUND(SUM(cost_usd),10) cost_usd FROM llm_calls GROUP BY model"
    ),
    "llm_calls_heute_utc": q(
        "SELECT COUNT(*) n, ROUND(SUM(cost_usd),10) cost FROM llm_calls"
        " WHERE date(ts_real,'unixepoch')=date('now')"
    )[0],
    "steps_gesamt": q("SELECT COUNT(*) n FROM steps")[0]["n"],
    "audit_gesamt": q("SELECT COUNT(*) n FROM audit")[0]["n"],
    "agent_status_zeilen": q("SELECT COUNT(*) n FROM agent_status")[0]["n"],
    "letzter_ueb_fall": q(
        "SELECT c.case_id, c.trace_id,"
        " (SELECT COUNT(*) FROM steps s WHERE s.case_id=c.case_id) steps,"
        " (SELECT COUNT(*) FROM llm_calls l WHERE l.case_id=c.case_id) llm_calls,"
        " (SELECT COUNT(*) FROM audit a WHERE a.case_id=c.case_id) audit"
        " FROM cases c WHERE c.type='ueberweisung' ORDER BY c.rowid DESC LIMIT 1"
    ),
    "tabellen": {
        r["name"]: db.execute(f'SELECT COUNT(*) FROM "{r["name"]}"').fetchone()[0]
        for r in q(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    },
}
print(json.dumps(out, ensure_ascii=False, indent=1))
