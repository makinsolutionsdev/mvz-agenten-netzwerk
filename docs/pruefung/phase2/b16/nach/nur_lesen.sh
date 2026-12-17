#!/bin/sh
# NP16 (angepasste Kopie von ../nur_lesen.sh: Fallkennung, zusätzlich OPTIONS): Schreibt der Dashboard-Dienst etwas? Vorher/Nachher-Vergleich bei gestopptem restlichen Netz.
# Voraussetzung: nur redis und dashboard laufen (alle anderen Dienste mit `docker compose stop ...` angehalten).
# Aufruf aus dem Repo-Wurzelordner:  sh docs/pruefung/phase2/b16/nur_lesen.sh http://localhost:8081 [sekunden]
# Nutzt nur lesende Redis-Befehle (DBSIZE, SCAN, TYPE, DUMP, INFO) und SQLite mit mode=ro.
BASE="${1:-http://localhost:8080}"
DAUER="${2:-60}"
OUT="${TMPDIR:-/tmp}/np16-nur-lesen.$$"
mkdir -p "$OUT"

R() { docker compose exec -T redis redis-cli "$@"; }

redis_stand() {
  echo "DBSIZE $(R DBSIZE)"
  R --scan | sort | while read -r k; do
    printf '%s %s %s\n' "$k" "$(R TYPE "$k")" "$(R --no-raw DUMP "$k" | md5 2>/dev/null || R --no-raw DUMP "$k" | md5sum)"
  done
}

sqlite_stand() {
  docker compose exec -T dashboard python - <<'PY'
import hashlib, os, sqlite3
db = sqlite3.connect("file:/data/medic.db?mode=ro", uri=True)
for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
    print(name, db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
db.close()
for f in sorted(os.listdir("/data")):
    p = os.path.join("/data", f)
    if f.startswith("medic.db"):
        st = os.stat(p)
        print(f, st.st_size, int(st.st_mtime), hashlib.md5(open(p, "rb").read()).hexdigest())
PY
}

befehle() { R INFO commandstats | tr -d '\r' | sed -E 's/^cmdstat_([^:]+):calls=([0-9]+).*/\1 \2/' | grep -v '^#' | sort; }

redis_stand > "$OUT/redis.vor"; sqlite_stand > "$OUT/sqlite.vor"; befehle > "$OUT/cmd.vor"

ENDE=$(( $(date +%s) + DAUER )); N=0
curl -s -N -m "$DAUER" "$BASE/api/stream" > "$OUT/sse.txt" &
while [ "$(date +%s)" -lt "$ENDE" ]; do
  for p in / /api/health /api/overview /api/agents /api/cases/summary "/api/cases?limit=500" \
           "/api/cases?status=abgeschlossen" /api/trace/UEB-000167 /api/trace/gibtsnicht /api/queues /api/costs \
           "/api/dlq?limit=500" "/api/reviews?limit=500" "/api/decisions?limit=500" "/api/alerts?limit=500" \
           /static/app.js "/api/cases?limit=0"; do
    curl -s -o /dev/null "$BASE$p"; N=$((N+1))
  done
  for m in POST PUT PATCH DELETE OPTIONS; do curl -s -o /dev/null -X "$m" -d '{"status":"x"}' "$BASE/api/cases"; N=$((N+1)); done
done
wait
echo "Anfragen: $N in ${DAUER}s, SSE-Ereignisse: $(grep -c '^event: update' "$OUT/sse.txt")"

befehle > "$OUT/cmd.nach"; redis_stand > "$OUT/redis.nach"; sqlite_stand > "$OUT/sqlite.nach"

echo "== Redis-Schlüssel (Typ, Inhalt als md5 von DUMP): Unterschiede vorher/nachher"
diff "$OUT/redis.vor" "$OUT/redis.nach" && echo "keine"
echo "== SQLite (Zeilen je Tabelle, Größe/mtime/md5 der Dateien): Unterschiede vorher/nachher"
diff "$OUT/sqlite.vor" "$OUT/sqlite.nach" && echo "keine"
echo "== Redis-Befehle im Messfenster (Differenz aus INFO commandstats; enthält die Befehle dieses Skripts: dbsize, scan, type, dump, info)"
join -a 2 "$OUT/cmd.vor" "$OUT/cmd.nach" | awk 'NF==3 && $3-$2>0 {print $1, $3-$2} NF==2 {print $1, $2, "(neu)"}'
echo "Dateien: $OUT"
