# Prüfung B09 (T26): Team Betrieb

Geprüft: T24 (Kosten-Wächter, Rate-Limiter), T25 (Watchdog, Audit-Logger, Backpressure) und die
Kern-Behebungen des Leads (`Bus.backlog`, Abrechnung auf dem Tag der Reservierung, `Context.new_case`,
dazu die Änderungen aus ca7f141). Der Prüfer hat keinen Produktivcode geändert. Kein Live-Lauf.

## Ausführen

Die Tests liegen außerhalb der Suite und laufen in einer Kopie im Container, immer mit Zeitgrenze:

```sh
sh docs/pruefung/phase2/b09/lauf.sh                # fakeredis
sh docs/pruefung/phase2/b09/lauf.sh real           # echtes Redis (DB 13), danach: docker compose down
sh docs/pruefung/phase2/b09/lauf.sh fake --runxfail   # Befunde als rote Tests sehen
sh docs/pruefung/phase2/b09/lauf.sh mutationen     # Mutationsprobe gegen die Suite
B09_EIGENE=1 sh docs/pruefung/phase2/b09/lauf.sh mutationen M01 M02   # dieselben Mutationen gegen diese Tests
```

## Lesart

Jeder Test behauptet die zugesagte Eigenschaft. Ein bestätigter Befund trägt `@befund("B09-n", ...)`
(`xfail(strict=True)`): Der Test ist heute rot und wird als `xfailed` gezählt; ist der Befund behoben,
meldet pytest `XPASS` als Fehler und die Markierung kann weg. Tests ohne Markierung sind grün und belegen,
dass die Eigenschaft hält. Tests mit „Einordnung“ oder „beschreibend“ im Docstring halten Verhalten fest,
das kein Befund ist.

## Dateien

| Datei | Inhalt |
|---|---|
| `test_b09_budget.py` | Budgetgrenzen über `ctx.llm.call` im Mock: 80 %/100 %, Regel B02-N5, Gleichzeitigkeit, ungültiges Budget, kaputter Zähler, Tageswechsel UTC über `llm.call`, hängende Reservierung, Abbruch beim Abrechnen |
| `test_b09_regler.py` | Regler gegen harte Grenzen (fail-closed, lockern), Abgleich A07, „genau eine Meldung je Wechsel“, Form der Meldung, Haltezeit, Flattern, Rate-Limiter |
| `test_b09_breaker.py` | Nachprüfung Circuit Breaker nach ca7f141 (Probeplatz, ungültige Ausgabe) |
| `test_b09_watchdog.py` | Neustart ohne Verlust und Dublette, Abstand und Häufungsmeldung, Hänger, langsamer gesunder Agent, Verlauf, `Supervisor._cancel` |
| `test_b09_audit_backpressure.py` | Audit lückenlos und ohne Dubletten, Kürzen, `EVENTS_MAXLEN`, Datenminimierung, `Bus.backlog` gegen offene Aufträge, `Context.new_case` |
| `mutationen.py` | 25 gezielte Mutationen, laufen nur in der Kopie im Container |
| `conftest.py`, `hilfen.py`, `lauf.sh` | Fixtures, Markierung `befund`, Aufruf |

## Ergebnis (Stand des Zweigs nach `git merge main`, enthält ca7f141 und 12ed95a)

Die Zahlen und Befunde stehen im Schlussbericht des Prüfers an den Lead. Hier nur die Befehle, aus
denen sie stammen:

- Suite: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
  und `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q`
- Wiederholung: `pytest -q tests/betrieb` je zehnmal mit denselben beiden Aufrufen
- Prüfer-Tests: `lauf.sh fake` und `lauf.sh real`
- Mutationen: `lauf.sh mutationen` (Suite) und `B09_EIGENE=1 lauf.sh mutationen ...` (diese Tests)

## Grenzen dieser Prüfung

- Alles läuft in einem Prozess gegen fakeredis oder Redis 7.4 im Test-Container. Mehrere Prozesse, ein echter
  Neustart von Redis, Replikate > 1 und echte 429/529 der API sind nicht geprüft.
- Der Wettlauf zu B09-1 (Abbruch während des Abrechnens) ist durch einen gezielt gesetzten Abbruch nachgestellt,
  nicht im freien Lauf beobachtet.
- Die Mutationsprobe lässt `tests/knowledge`, drei Generator-Testdateien und zwei Tests aus, die Punkt-Dateien
  brauchen (in der Kopie nicht vorhanden).
