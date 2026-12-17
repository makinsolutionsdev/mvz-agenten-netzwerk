#!/bin/sh
# NP16: Wer antwortet auf 127.0.0.1:<port>, nachdem `make mock` mit belegtem Port gelaufen ist?
# Aufruf aus dem Repo-Wurzelordner: sh docs/pruefung/phase2/b16/nach/b16-1_wer_antwortet.sh [port]
# Genau EINE lesende Anfrage an den Port (der fremde Dienst wird sonst in Ruhe gelassen).
PORT="${1:-8080}"
echo "\$ lsof -nP -iTCP:$PORT -sTCP:LISTEN   (Befehl, Typ, Adresse)"
lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | awk '{print $1, $5, $9}'
echo "\$ curl -s -m 5 -i http://127.0.0.1:$PORT/api/health"
curl -s -m 5 -i "http://127.0.0.1:$PORT/api/health" | head -12
echo
echo "\$ docker compose ps dashboard"
docker compose ps dashboard --format '{{.Service}} {{.State}} {{.Status}} {{.Ports}}'
echo "\$ /api/health von innen (im Container)"
docker compose exec -T dashboard python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8080/api/health',timeout=3).read())"
