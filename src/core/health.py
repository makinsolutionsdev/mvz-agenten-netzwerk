"""Healthcheck und Kurzstatus für Compose.

python -m src.core.health <gruppe|engine>   Exit 0, wenn der Prozess ein frisches Lebenszeichen hat
python -m src.core.health status             Kurzübersicht: Agenten, Fälle, Kosten
"""

from __future__ import annotations

import json
import sys
import time

from redis import Redis

from src.core.config import get_settings

MAX_AGE_S = 20.0


def check(target: str) -> int:
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    raw = redis.get("hb:engine" if target == "engine" else f"hb:proc:{target}")
    if not raw:
        print(f"{target}: kein Lebenszeichen")
        return 1
    age = time.time() - json.loads(raw)["ts"]
    print(f"{target}: Lebenszeichen vor {age:.1f}s")
    return 0 if age < MAX_AGE_S else 1


def status() -> int:
    from src.core.store import Store

    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    now = time.time()
    beats = [
        json.loads(redis.get(key)) for key in redis.scan_iter("hb:*:*") if not key.startswith("hb:proc:")
    ]
    alive = [b for b in beats if now - b["ts"] < settings.stale_after_s]
    print(
        f"Agenten mit frischem Lebenszeichen: {len(alive)} (davon Stubs: {sum(1 for b in alive if b.get('stub'))})"
    )
    store = Store(settings.db_path)
    for row in store.query("SELECT status, COUNT(*) AS n FROM case_state GROUP BY status ORDER BY status"):
        print(f"Fälle {row['status']}: {row['n']}")
    row = store.one("SELECT COUNT(*) AS n, COALESCE(SUM(cost_usd),0) AS c FROM llm_calls")
    print(f"Modellaufrufe: {row['n']}, Kosten laut Log: {row['c']:.4f} USD (Modus {settings.llm_mode})")
    print(f"Dead Letter: {store.one('SELECT COUNT(*) AS n FROM dead_letter')['n']}")
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "status"
    sys.exit(status() if arg == "status" else check(arg))
