#!/bin/sh
# NP16: Alle Endpunkte einmal abfragen: Status, X-Total-Count, Typ und Länge des Körpers, Feldnamen des ersten Eintrags.
# Aufruf: sh docs/pruefung/phase2/b16/nach/endpunkte.sh http://127.0.0.1:8082 [case_id für die Fallspur]
BASE="${1:-http://127.0.0.1:8082}"
CASE="${2:-UEB-000001}"
for p in / /api/health /api/overview /api/agents /api/cases/summary /api/cases "/api/cases?limit=500" \
         "/api/cases?status=ohne_playbook&limit=3" "/api/cases?status=abgeschlossen&limit=3" \
         "/api/cases?playbook=ueberweisung_standard&limit=3" "/api/cases?type=termin&limit=3" \
         "/api/cases?status=&playbook=&type=&limit=" "/api/trace/$CASE" /api/trace/gibtsnicht /api/queues /api/costs \
         /api/dlq /api/reviews "/api/reviews?status=offen" /api/decisions /api/alerts "/api/alerts?limit=500" \
         "/api/cases?limit=0" "/api/cases?limit=501" "/api/cases?limit=-1" "/api/cases?limit=abc" "/api/cases?limit=1.5" \
         "/api/alerts?limit=0" "/api/dlq?limit=501" /static/app.js /static/style.css /static/index.html \
         /static/dev/mock_server.py /static/dev/mock-daten.json /static/DEV/mock_server.py "/static/%64ev/mock_server.py" \
         "/static//dev/mock_server.py" "/static/x/../dev/mock_server.py" /dev/mock_server.py /docs /openapi.json /api/gibtsnicht; do
  curl -s -m 10 --path-as-is -D /tmp/np16.h -o /tmp/np16.b "$BASE$p"
  printf '%s\t' "$p"
  python3 - <<'PY'
import json
h = open("/tmp/np16.h", encoding="latin-1").read().splitlines()
status = h[0].split(" ", 2)[1] if h and " " in h[0] else "?"
kopf = {z.split(":", 1)[0].lower(): z.split(":", 1)[1].strip() for z in h[1:] if ":" in z}
b = open("/tmp/np16.b", "rb").read()
teile = [status, "ct=" + kopf.get("content-type", "-"), "total=" + kopf.get("x-total-count", "-"), "bytes=%d" % len(b)]
try:
    d = json.loads(b)
    if isinstance(d, list):
        teile.append("liste n=%d" % len(d))
        if d and isinstance(d[0], dict):
            teile.append("felder=" + ",".join(d[0].keys()))
    elif isinstance(d, dict):
        teile.append("objekt felder=" + ",".join(d.keys()))
        if set(d) == {"detail"}:
            teile.append("detail=%r" % (d["detail"],))
except ValueError:
    pass
print("\t".join(teile))
PY
done
