#!/bin/sh
# NP16: Antwortzeiten der Endpunkte (je 5 Anfragen nacheinander, kleinste und größte Gesamtzeit laut curl).
# Aufruf: sh docs/pruefung/phase2/b16/nach/zeiten.sh http://127.0.0.1:8082 <case_id> <trace_id>
BASE="${1:-http://127.0.0.1:8082}"
CASE="${2:-NP-0000005}"
TRACE="${3:-trace0000005}"
printf 'min_s\tmax_s\tStatus\tBytes\tPfad\n'
for p in /api/overview /api/agents /api/cases/summary /api/cases "/api/cases?limit=500" "/api/cases?status=ohne_playbook&limit=500" \
         "/api/cases?status=abgeschlossen&limit=50" "/api/cases?type=arztbrief" "/api/cases?status=gibtsnicht" \
         "/api/trace/$CASE" "/api/trace/$TRACE" /api/trace/gibtsnicht /api/queues /api/costs "/api/dlq?limit=500" /api/reviews \
         /api/decisions /api/alerts "/api/alerts?limit=500"; do
  MIN=999; MAX=0
  for i in 1 2 3 4 5; do
    R=$(curl -s -m 60 -o /dev/null -w '%{time_total} %{http_code} %{size_download}' "$BASE$p")
    T=${R%% *}
    MIN=$(python3 -c "print(min($MIN, $T))"); MAX=$(python3 -c "print(max($MAX, $T))")
  done
  printf '%s\t%s\t%s\t%s\t%s\n' "$MIN" "$MAX" "$(echo "$R" | cut -d' ' -f2)" "$(echo "$R" | cut -d' ' -f3)" "$p"
done
