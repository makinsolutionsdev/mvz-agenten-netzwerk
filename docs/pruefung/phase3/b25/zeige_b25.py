"""Hilfsskript B25: zeigt zu einem Generator-Fall payload, Soll und die Ergebnisse (nur synthetische Daten)."""
import asyncio, json, sys, tempfile
import fakeredis
from tests.conftest import Net, make_ctx
from . import netz_b25 as n
from .messung_netz_b25 import einstellungen

async def main(wieviele):
    with tempfile.TemporaryDirectory() as tmp:
        ctx = make_ctx(einstellungen(tmp), fakeredis.FakeAsyncRedis(decode_responses=True))
        netz = Net(ctx); await netz.start()
        try:
            daten = await n.lauf(ctx, 1, wieviele, 0)
        finally:
            await netz.stop(); ctx.store.close()
    for cid, f in daten["faelle"].items():
        print("=====", cid, f["type"], f["status"], f["marker"])
        print(json.dumps(f["payload"], ensure_ascii=False, indent=1))
        print("SOLL", json.dumps(f["soll"], ensure_ascii=False))
        for s in f["steps"]:
            print("--", s["step"], s["outcome"], "|", s["note"])
            print("   ", json.dumps(s["result"], ensure_ascii=False)[:1500])

asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 2))
