"""Nachprüfung B13: Modellaufrufe je Agent im laufenden Netz (nur lesend).

Aufruf: docker compose exec -T betrieb python - <sekunden> < np_live_llm.py
Zählt die Zeilen in `llm_calls` der letzten <sekunden> Sekunden je Agent und nennt den Stand des Token-Buckets.
"""

import asyncio
import json
import os
import sqlite3
import sys
import time

from redis.asyncio import Redis


def zaehle(sekunden: float) -> dict:
    conn = sqlite3.connect(f"file:{os.environ['DB_PATH']}?mode=ro", uri=True, timeout=10)
    seit = time.time() - sekunden
    je_agent = dict(
        conn.execute(
            "SELECT agent, COUNT(*) FROM llm_calls WHERE ts_real >= ? GROUP BY agent", (seit,)
        ).fetchall()
    )
    faelle = dict(
        conn.execute(
            "SELECT type, COUNT(*) FROM cases WHERE created_real >= ? GROUP BY type", (seit,)
        ).fetchall()
        if "created_real" in {z[1] for z in conn.execute("PRAGMA table_info(cases)")}
        else []
    )
    conn.close()
    return {"aufrufe_je_agent": je_agent, "faelle_je_typ": faelle}


async def main(sekunden: float) -> None:
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    stand = zaehle(sekunden)
    summe = sum(stand["aufrufe_je_agent"].values())
    print(
        json.dumps(
            {
                "fenster_s": sekunden,
                **stand,
                "aufrufe_summe": summe,
                "aufrufe_je_s": round(summe / sekunden, 2),
                "rl_config": await redis.hgetall("rl:config"),
                "rl_bucket": await redis.hgetall("rl:bucket"),
                "budget": json.loads(await redis.get("ops:budget") or "null"),
            },
            ensure_ascii=False,
        )
    )
    await redis.aclose()


asyncio.run(main(float(sys.argv[1])))
