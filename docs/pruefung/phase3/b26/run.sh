#!/bin/sh
# Prüfertests von B26 in einer Kopie im Test-Container ausführen (Mock-Modus, kein Netz nötig).
# Aufruf aus dem Wurzelordner des Repos:
#   sh docs/pruefung/phase3/b26/run.sh <zeitgrenze_s> <pytest-argumente ...>
# Beispiel:
#   sh docs/pruefung/phase3/b26/run.sh 600 -q -s tests/_b26
# B26_N (Fälle je Falltyp im Ende-zu-Ende-Test, Standard 200) wird durchgereicht.
# B26_DOCKER=run nimmt `docker run --network none` statt Compose (wenn Docker kein Netz mehr anlegen kann).
set -eu
GRENZE="$1"
shift
INNEN="mkdir -p /tmp/app/data && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app \
&& cp -r /app/data/knowledge /tmp/app/data/knowledge \
&& mkdir -p /tmp/app/tests/_b26 && tar -x -C /tmp/app/tests/_b26 && cd /tmp/app \
&& timeout $GRENZE pytest $* -p no:cacheprovider"
if [ "${B26_DOCKER:-compose}" = "run" ]; then
  tar --no-xattrs -C docs/pruefung/phase3/b26 -cf - . | docker run --rm -i --network none -v "$PWD":/app:ro -w /app \
    -e LLM_MODE=mock -e DB_PATH=/tmp/test.db -e B26_N="${B26_N:-200}" medic-center:dev sh -c "$INNEN"
else
  tar --no-xattrs -C docs/pruefung/phase3/b26 -cf - . | docker compose --profile test run --rm --no-deps -T \
    -e B26_N="${B26_N:-200}" test sh -c "$INNEN"
fi
