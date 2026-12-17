"""Nachprüfung B13: Beobachtung im laufenden Netz (`make mock`). Liest nur aus Redis und der Datenbank.

Aufruf: docker compose exec -T betrieb python - <sekunden> <schritt> < np_live.py
Druckt je Schritt eine JSON-Zeile: Zähler der drei Generatoren, Rückstau der Engine, `ops:backpressure`,
Statustexte der Generatoren, Anzahl `ops.alert` mit Rückstau-Bezug.
"""

import asyncio
import json
import os
import sys
import time

from redis.asyncio import Redis

from src.agents.fallstrom.basis import read_gold
from src.core.bus import EVENTS, Bus, group_name

GENS = ("gen-termin", "gen-ueberweisung-diktat", "gen-abrechnung")


def gold_zeilen(pfad: str) -> list[bytes]:
    with open(pfad, "rb") as datei:
        return datei.read().split(b"\n")


async def main(sekunden: float, schritt: float) -> None:
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    bus = Bus(redis)
    start = time.time()
    while True:
        zaehler = [int(v or 0) for v in await redis.mget([f"gen:{g}:count" for g in GENS])]
        status = []
        for g in GENS:
            roh = await redis.get(f"hb:{g}:0")
            status.append(json.loads(roh)["detail"] if roh else None)
        alerts = 0
        for _id, felder in await redis.xrevrange(EVENTS, count=3000):
            ereignis = json.loads(felder["data"])
            if ereignis["type"] == "ops.alert" and str(ereignis["data"].get("art", "")).startswith(
                "backpressure"
            ):
                alerts += 1
        print(
            json.dumps(
                {
                    "t": round(time.time() - start, 1),
                    "zaehler": zaehler,
                    "summe": sum(zaehler),
                    "engine_rueckstau": await bus.backlog(EVENTS, group_name("engine")),
                    "ops_backpressure": json.loads(await redis.get("ops:backpressure") or "null"),
                    "status": status,
                    "backpressure_alerts_in_letzten_3000": alerts,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if time.time() - start >= sekunden:
            break
        await asyncio.sleep(schritt)
    gold = read_gold(os.environ["GOLD_PATH"])
    zeilen = gold_zeilen(os.environ["GOLD_PATH"])
    print(
        json.dumps(
            {
                "gold_faelle": len(gold),
                "gold_zeilen": len([z for z in zeilen if z]),
                "zaehler_summe": sum(int(v or 0) for v in await redis.mget([f"gen:{g}:count" for g in GENS])),
            }
        )
    )
    await redis.aclose()


asyncio.run(main(float(sys.argv[1]), float(sys.argv[2])))
