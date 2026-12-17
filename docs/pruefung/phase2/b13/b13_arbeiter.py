"""B13 (T30): Ein eigener Prozess, der einen echten Generator ohne Pause Fälle erzeugen lässt.
Aufruf: python b13_arbeiter.py <termin|abr|ueb> <anzahl>. Redis, Datenbank und Gold kommen aus der Umgebung.
"""

from __future__ import annotations

import asyncio
import importlib
import sys

from redis.asyncio import Redis

from src.core.config import load_settings
from tests.conftest import make_ctx

MODULE = {
    "termin": "src.agents.fallstrom.gen_termin",
    "ueb": "src.agents.fallstrom.gen_ueberweisung_diktat",
    "abr": "src.agents.fallstrom.gen_abrechnung",
}


async def main(kurz: str, anzahl: int) -> None:
    settings = load_settings(llm_mode="mock", cases_per_hour=0)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    ctx = make_ctx(settings, redis)
    mod = importlib.import_module(MODULE[kurz])
    gen = mod.AGENT(ctx, ctx.registry.get(mod.AGENT_NAME))
    for _ in range(anzahl):
        await gen.generate_one()
    ctx.store.close()
    await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], int(sys.argv[2])))
