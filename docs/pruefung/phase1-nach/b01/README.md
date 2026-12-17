# B01 Nachprüfung Kern (Phase 1)

Unabhängige Nachprüfung der Behebung der Befunde B01-1 … B01-13 (Bus, Basisklasse, Idempotenz,
Retry/Dead Letter, Herunterfahren, Supervisor/Watchdog). Die Tests gehören nicht zur Suite und sind
von ruff ausgenommen (`docs/pruefung`).

**Lesart:** Jeder Test behauptet die zugesagte Eigenschaft. Grün = Eigenschaft hält, rot = Befund.
Tests mit `_nX_` im Namen führen einen neuen Befund (B01-N1 …) vor und waren bei der Nachprüfung rot.
Das ist umgekehrt zu den Originaltests in `../../phase1/b01/` (die bestehen, wenn der Mangel da ist).

Ausführen (immer mit Zeitgrenze, in einer Kopie im Container), Mock/fakeredis:

```bash
tar --no-xattrs -C docs/pruefung/phase1-nach/b01 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_nach && tar -x -C /tmp/app/tests/_nach && cd /tmp/app && timeout 200 pytest -q -s tests/_nach -p no:cacheprovider"
```

Gegen echtes Redis (danach `docker compose down`):

```bash
tar --no-xattrs -C docs/pruefung/phase1-nach/b01 -cf - . | docker compose --profile test run --rm -T -e TEST_REDIS_URL=redis://redis:6379/15 test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_nach && tar -x -C /tmp/app/tests/_nach && cd /tmp/app && timeout 200 pytest -q -s tests/_nach -p no:cacheprovider"
```

`-s` zeigt die Messwerte (Zeilen, die mit `B01-` beginnen). Ergebnis und Einordnung stehen in der
Meldung des Prüfers an den Lead bzw. in STAND.md unter T16.
