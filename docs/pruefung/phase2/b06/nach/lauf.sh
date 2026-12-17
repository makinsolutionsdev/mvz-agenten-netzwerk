#!/bin/sh
# NP06: kopiert das Repo und diesen Ordner in den Test-Container und startet dort pytest mit Zeitgrenze.
# Aufruf aus der Worktree-Wurzel:
#   sh docs/pruefung/phase2/b06/nach/lauf.sh tests      → eigene Tests (np06_wissen.py)
#   sh docs/pruefung/phase2/b06/nach/lauf.sh messung    → Messungen mit Ausgabe (np06_messung.py)
set -u
case "${1:-tests}" in
    tests) ZIEL="tests/_np06/np06_wissen.py --durations=3" ;;
    messung) ZIEL="-s tests/_np06/np06_messung.py" ;;
    *) echo "tests oder messung"; exit 2 ;;
esac
tar --no-xattrs -C docs/pruefung/phase2/b06/nach -cf - . |
    docker compose --profile test run --rm --no-deps -T test sh -c \
        "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_np06 && tar -x -C /tmp/app/tests/_np06 && cd /tmp/app && timeout 550 pytest -q $ZIEL -p no:cacheprovider"
