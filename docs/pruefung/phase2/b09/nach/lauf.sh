#!/bin/sh
# Nachprüfung zu B09 (NP-Betrieb): führt die Tests dieses Ordners in einer Kopie im Container aus.
#   sh docs/pruefung/phase2/b09/nach/lauf.sh                 fakeredis
#   sh docs/pruefung/phase2/b09/nach/lauf.sh real            echtes Redis (DB 12), danach: docker compose down
#   sh docs/pruefung/phase2/b09/nach/lauf.sh fake -k kern    weitere pytest-Argumente
#   sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen      Mutationsprobe gegen die Suite tests/ (mutationen_np.py)
#   NP_EIGENE=1 sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen N01   dieselben Mutationen gegen diese Tests
set -e
MODE="${1:-fake}"
[ $# -gt 0 ] && shift
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../../../.." && pwd)"
cd "$ROOT"
COPY="mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_np09 && tar -x -C /tmp/app/tests/_np09 && cd /tmp/app"
case "$MODE" in
  fake)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm --no-deps -T test \
      sh -c "$COPY && timeout 900 pytest -q tests/_np09 -p no:cacheprovider $*" ;;
  real)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm -T \
      -e TEST_REDIS_URL=redis://redis:6379/12 test \
      sh -c "$COPY && timeout 900 pytest -q tests/_np09 -p no:cacheprovider $*" ;;
  mutationen)
    tar --no-xattrs -C "$HERE" -cf - . | docker compose --profile test run --rm --no-deps -T test \
      sh -c "$COPY && NP_EIGENE=$NP_EIGENE python tests/_np09/mutationen_np.py $*" ;;
  *) echo "unbekannter Modus: $MODE" >&2; exit 2 ;;
esac
