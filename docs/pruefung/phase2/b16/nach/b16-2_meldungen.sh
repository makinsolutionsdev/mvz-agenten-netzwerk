#!/bin/sh
# NP16 zu B16-2: Stehen die Meldungen noch in /api/alerts, wenn sie aus stream:events verschwunden sind?
# Nur lesende Redis-Befehle (XLEN, XRANGE, XINFO). Aufruf: sh docs/pruefung/phase2/b16/nach/b16-2_meldungen.sh http://127.0.0.1:8082
BASE="${1:-http://127.0.0.1:8082}"
date +"%H:%M:%S (Ortszeit)"
echo "XLEN stream:events: $(docker compose exec -T redis redis-cli XLEN stream:events)"
echo "ältester Eintrag im Strom (ID = Unix-ms): $(docker compose exec -T redis redis-cli XRANGE stream:events - + COUNT 1 | head -1)"
echo "Einträge im Strom mit agent.stale / agent.restarted / ops.alert: $(docker compose exec -T redis redis-cli XRANGE stream:events - + | grep -c -E 'agent\.stale|agent\.restarted|ops\.alert')"
curl -s -D /tmp/np16.h "$BASE/api/alerts?limit=500" > /tmp/np16.b
grep -i '^x-total-count' /tmp/np16.h | tr -d '\r'
python3 - <<'PY'
import json, time
d = json.load(open("/tmp/np16.b"))
for z in d:
    print(f"  {z['art']:16s} agent={z['agent']:12s} alter={time.time() - z['ts_real']:.0f} s  data={json.dumps(z['data'], ensure_ascii=False)[:150]}")
PY
