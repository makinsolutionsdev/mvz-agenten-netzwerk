#!/bin/sh
# Führt die Prüfer-Tests B09 in einer Kopie im Container aus (siehe docs/pruefung/README.md).
#   sh docs/pruefung/phase2/b09/lauf.sh                 fakeredis
#   sh docs/pruefung/phase2/b09/lauf.sh real            echtes Redis (danach: docker compose down)
#   sh docs/pruefung/phase2/b09/lauf.sh fake -k budget  weitere pytest-Argumente
#   sh docs/pruefung/phase2/b09/lauf.sh mutationen      Mutationsprobe (mutationen.py)
set -e
MODE="${1:-fake}"
[ $# -gt 0 ] && shift
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
cd "$ROOT"
COPY="mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b09 && tar -x -C /tmp/app/tests/_b09 && cd /tmp/app"
case "$MODE" in
  fake)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm --no-deps -T test \
      sh -c "$COPY && timeout 300 pytest -q tests/_b09 -p no:cacheprovider $*" ;;
  real)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm -T \
      -e TEST_REDIS_URL=redis://redis:6379/13 test \
      sh -c "$COPY && timeout 300 pytest -q tests/_b09 -p no:cacheprovider $*" ;;
  mutationen)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm --no-deps -T test \
      sh -c "$COPY && B09_EIGENE=$B09_EIGENE python tests/_b09/mutationen.py $*" ;;
  *) echo "unbekannter Modus: $MODE" >&2; exit 2 ;;
esac
