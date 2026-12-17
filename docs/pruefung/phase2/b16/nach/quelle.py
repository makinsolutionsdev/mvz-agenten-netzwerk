"""NP16: Quelle für die Zahlenvergleiche. Liest SQLite (mode=ro) und Redis (nur lesende Befehle) direkt.

Angepasste Kopie von docs/pruefung/phase2/b16/quelle_sqlite.py, ergänzt um Redis und die Felder des Nachtrags.
Aufruf (Skript geht per stdin in den Container):
    docker compose exec -T dashboard python - < docs/pruefung/phase2/b16/nach/quelle.py
"""

import json
import os
import sqlite3
import time
from datetime import UTC, datetime

import redis

db = sqlite3.connect("file:/data/medic.db?mode=ro", uri=True)
db.row_factory = sqlite3.Row


def q(sql, *p):
    return [dict(r) for r in db.execute(sql, p).fetchall()]


r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
now = time.time()
tag = datetime.now(UTC).strftime("%Y-%m-%d")
hb = {k: json.loads(r.get(k) or "null") for k in sorted(r.scan_iter("hb:*"))}
agent_hb = {k: v for k, v in hb.items() if not k.startswith("hb:proc:") and k != "hb:engine" and v}
letzter = q(
    "SELECT c.case_id, c.trace_id,"
    " (SELECT COUNT(*) FROM steps s WHERE s.case_id=c.case_id) steps,"
    " (SELECT COUNT(*) FROM llm_calls l WHERE l.case_id=c.case_id) llm_calls,"
    " (SELECT COUNT(*) FROM audit a WHERE a.case_id=c.case_id) audit"
    " FROM cases c JOIN case_state s ON s.case_id=c.case_id"
    " WHERE c.type='ueberweisung' AND s.status='abgeschlossen' ORDER BY c.rowid DESC LIMIT 1"
)
out = {
    "cases_gesamt": q("SELECT COUNT(*) n FROM cases")[0]["n"],
    "case_state_je_status": {
        x["status"]: x["n"] for x in q("SELECT status, COUNT(*) n FROM case_state GROUP BY status")
    },
    "cases_ohne_zustand": q(
        "SELECT COUNT(*) n FROM cases WHERE case_id NOT IN (SELECT case_id FROM case_state)"
    )[0]["n"],
    "case_state_je_playbook_status": q(
        "SELECT playbook, status, COUNT(*) n FROM case_state GROUP BY playbook, status ORDER BY playbook, status"
    ),
    "cases_je_typ": {x["type"]: x["n"] for x in q("SELECT type, COUNT(*) n FROM cases GROUP BY type")},
    "dead_letter": q("SELECT COUNT(*) n FROM dead_letter")[0]["n"],
    "human_review_offen": q("SELECT COUNT(*) n FROM human_review WHERE status='offen'")[0]["n"],
    "human_review_gesamt": q("SELECT COUNT(*) n FROM human_review")[0]["n"],
    "orchestrator_decisions": q("SELECT COUNT(*) n FROM orchestrator_decisions")[0]["n"],
    "llm_calls_gesamt": q("SELECT COUNT(*) n, SUM(cost_usd) cost FROM llm_calls")[0],
    "llm_calls_je_agent": q(
        "SELECT agent, COUNT(*) calls, SUM(cost_usd) cost_usd, SUM(input_tokens) input_tokens,"
        " SUM(output_tokens) output_tokens FROM llm_calls GROUP BY agent ORDER BY agent"
    ),
    "llm_calls_je_modell": q(
        "SELECT model, COUNT(*) calls, SUM(cost_usd) cost_usd FROM llm_calls GROUP BY model ORDER BY model"
    ),
    "llm_calls_je_status": q("SELECT status, COUNT(*) n FROM llm_calls GROUP BY status ORDER BY status"),
    "audit_je_aktion": {
        x["action"]: x["n"] for x in q("SELECT action, COUNT(*) n FROM audit GROUP BY action ORDER BY action")
    },
    "audit_meldungen": q(
        "SELECT COUNT(*) n, MAX(ts_real) neueste FROM audit WHERE action IN ('ops.alert','agent.restarted','agent.stale')"
    )[0],
    "letzter_abgeschlossener_ueb_fall": letzter,
    "redis": {
        "budget_spent_heute": r.get(f"budget:spent:{tag}"),
        "budget_schluessel": sorted(r.scan_iter("budget:*")),
        "hb_agenten_vorhanden": len(agent_hb),
        "hb_agenten_juenger_15s": sum(1 for v in agent_hb.values() if now - v["ts"] <= 8),
        "hb_agenten_stub": sum(1 for v in agent_hb.values() if v.get("stub")),
        "hb_restarts_summe": sum(int(v.get("restarts") or 0) for v in agent_hb.values()),
        "hb_processed_summe": sum(int(v.get("processed") or 0) for v in agent_hb.values()),
        "hb_engine_alter_s": round(now - hb["hb:engine"]["ts"], 1) if hb.get("hb:engine") else None,
        "hb_proc": {k: round(now - v["ts"], 1) for k, v in hb.items() if k.startswith("hb:proc:") and v},
        "xlen_stream_events": r.xlen("stream:events"),
        "zcard_bus_delayed": r.zcard("bus:delayed"),
        "ops_backpressure": r.get("ops:backpressure"),
        "streams": {
            k: {
                "xlen": r.xlen(k),
                "gruppen": [(g["name"], g["pending"], g.get("lag")) for g in r.xinfo_groups(k)],
            }
            for k in sorted(r.scan_iter("stream:agent:*"))
            if r.xlen(k) or any(g["pending"] or g.get("lag") for g in r.xinfo_groups(k))
        },
    },
}
print(json.dumps(out, ensure_ascii=False, indent=1))
