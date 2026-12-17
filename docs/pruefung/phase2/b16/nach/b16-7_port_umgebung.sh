#!/bin/sh
# NP16 zu B16-7: Woran ist der Port gebunden, und welche Umgebungsvariablen sieht der Dashboard-Dienst?
# Es werden nur NAMEN ausgegeben, nie Werte. Die Umgebungsdatei selbst wird nicht gelesen.
# Aufruf aus dem Repo-Wurzelordner: sh docs/pruefung/phase2/b16/nach/b16-7_port_umgebung.sh
echo "\$ docker compose port dashboard 8080"
docker compose port dashboard 8080
echo "\$ docker inspect: HostIp/HostPort"
docker inspect "$(docker compose ps -q dashboard)" --format '{{range $p, $b := .NetworkSettings.Ports}}{{$p}} -> {{range $b}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}'
echo "\$ Namen der Umgebungsvariablen im Prozess (ohne Werte)"
docker compose exec -T dashboard python -c "
import os
namen = sorted(os.environ)
print(' '.join(namen))
verdacht = [n for n in namen if any(t in n.upper() for t in ('KEY', 'TOKEN', 'SECRET', 'PASSW', 'ANTHROPIC', 'CREDENTIAL'))]
print('Namen mit KEY/TOKEN/SECRET/PASSW/ANTHROPIC/CREDENTIAL:', verdacht)
print('davon mit nicht leerem Wert:', [n for n in verdacht if os.environ[n].strip()])
"
echo "\$ Liest der Dashboard-Code eine dieser Variablen? (Namen der in src/dashboard und src/core/config.py gelesenen Variablen)"
docker compose exec -T dashboard sh -c "grep -rhoE '(environ|getenv)[^)]*\)' src/dashboard src/core/config.py | sort -u | head -40"
