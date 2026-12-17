#!/bin/sh
# NP16 zu B16-1, Gegenprobe mit einem eigenen Platzhalter statt des fremden Dienstes:
# Ein eigener Prozess belegt 127.0.0.1:<port>, dann wird das Dashboard auf denselben Port gelegt.
# Scheitert der Start laut? Wer antwortet danach auf dem Port?
# Aufruf aus dem Repo-Wurzelordner: sh docs/pruefung/phase2/b16/nach/b16-1_belegter_port.sh 8092
PORT="${1:-8092}"
python3 -c "
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'NP16-PLATZHALTER, nicht das Dashboard\n')
    def log_message(self, *a): pass
http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
" "$PORT" &
PLATZ=$!
python3 -c "import time; time.sleep(1)"
echo "\$ lsof vor dem Start"
lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | awk '{print $1, $5, $9}'
echo "\$ DASHBOARD_PORT=$PORT LLM_MODE=mock docker compose up -d redis dashboard"
DASHBOARD_PORT="$PORT" LLM_MODE=mock docker compose up -d redis dashboard 2>&1 | tail -6
echo "Exitcode von docker compose up: $?"
python3 -c "import time; time.sleep(8)"
echo "\$ docker compose ps dashboard"
docker compose ps -a dashboard --format '{{.Service}} {{.State}} {{.Status}} {{.Ports}}'
echo "\$ lsof nach dem Start"
lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | awk '{print $1, $5, $9}'
echo "\$ curl http://127.0.0.1:$PORT/api/health"
curl -s -m 5 "http://127.0.0.1:$PORT/api/health"
echo
echo "\$ curl http://localhost:$PORT/api/health"
curl -s -m 5 "http://localhost:$PORT/api/health"
echo
kill "$PLATZ"
python3 -c "import time; time.sleep(3)"
echo "\$ nach Ende des Platzhalters: curl http://127.0.0.1:$PORT/api/health"
curl -s -m 5 "http://127.0.0.1:$PORT/api/health" || echo "(keine Antwort, curl-Exit $?)"
echo
docker compose down 2>&1 | tail -1
