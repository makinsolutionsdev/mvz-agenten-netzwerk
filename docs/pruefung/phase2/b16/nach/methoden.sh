#!/bin/sh
# NP16 zu B16-8 und „kein schreibender Endpunkt“: jede Methode auf jedem Pfad, eine Zeile je Pfad.
# Aufruf: sh docs/pruefung/phase2/b16/nach/methoden.sh http://127.0.0.1:8082 [case_id]
BASE="${1:-http://127.0.0.1:8082}"
CASE="${2:-UEB-000001}"
printf 'Pfad\tGET\tHEAD(Status/Körperbytes/Dauer)\tPOST\tPUT\tPATCH\tDELETE\tOPTIONS\tTRACE\tCONNECT\tFOO\n'
for p in / /api/health /api/overview /api/agents /api/cases/summary /api/cases "/api/trace/$CASE" /api/trace/gibtsnicht \
         /api/queues /api/costs /api/dlq /api/reviews /api/decisions /api/alerts /api/stream /static/app.js \
         /static/dev/mock_server.py /api/gibtsnicht /gibtsnicht; do
  printf '%s' "$p"
  if [ "$p" = "/api/stream" ]; then
    printf '\t%s' "$(curl -s -m 3 -o /dev/null -w '%{http_code}(Strom, nach 3 s abgebrochen)' "$BASE$p")"
  else
    printf '\t%s' "$(curl -s -m 10 -o /dev/null -w '%{http_code}' "$BASE$p")"
  fi
  printf '\t%s' "$(curl -s -m 10 -I -o /dev/null -w '%{http_code}/%{size_download}/%{time_total}s' "$BASE$p")"
  for m in POST PUT PATCH DELETE OPTIONS TRACE CONNECT FOO; do
    printf '\t%s' "$(curl -s -m 10 -o /dev/null -w '%{http_code}' -X "$m" -H 'Content-Type: application/json' -d '{"status":"x","case_id":"NP16"}' "$BASE$p")"
  done
  printf '\n'
done
echo
echo "Kopfzeilen GET gegen HEAD (ohne date), Pfad /api/cases:"
curl -s -m 10 -D - -o /dev/null "$BASE/api/cases" | grep -vi '^date' | sort > /tmp/np16.get
curl -s -m 10 -I "$BASE/api/cases" | grep -vi '^date' | sort > /tmp/np16.head
diff /tmp/np16.get /tmp/np16.head && echo "gleich"
cat /tmp/np16.head
echo "Methoden-Override per Kopf/Query (soll nichts bewirken):"
curl -s -m 10 -o /dev/null -w 'GET mit X-HTTP-Method-Override: DELETE -> %{http_code}\n' -H 'X-HTTP-Method-Override: DELETE' "$BASE/api/cases"
curl -s -m 10 -o /dev/null -w 'GET /api/cases?_method=DELETE -> %{http_code}\n' "$BASE/api/cases?_method=DELETE"
curl -s -m 10 -w ' <- 405-Antwort POST /api/cases\n' -X POST "$BASE/api/cases"
