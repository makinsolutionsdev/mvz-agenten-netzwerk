# Prüfung B47 – Messung (Eval und Chaos-Test), Phase 4

Unabhängige Prüfung von T63 (Eval) und T64 (Chaos-Test). Ergebnis: [bericht.md](bericht.md).

Dateien:

- `conftest.py`: ein eigener Eval-Lauf (5 Fälle je Typ, 2 Wiederholungen, Mock) mit den Bausteinen von
  `make eval`, in einem eigenen Arbeitsordner; SQLite und Gold bleiben für die Handrechnung liegen.
- `test_b47_handrechnung.py`: Zusage 1, Kennzahlen aus den Rohdaten (SQLite, Gold) unabhängig nachgerechnet
  und mit `kennzahlen_berechnen` verglichen; Stimmigkeit von `docs/eval-report.json`.
- `test_b47_kritiker_messung.py`: Zusage 3, blinder, misstrauischer und abstürzender Test-Kritiker für alle
  sechs Namen; Verfälschungen über Lookup-Tools und Soll nachgeprüft.
- `test_b47_nenner_und_runner.py`: Nenner und Stub, Benennung im Bericht, `eval-runner`.
- `test_b47_chaos.py`: gebaute Zustände gegen die vier Prüfungen und drei Kurzläufe gegen die `net`-Fixture
  (Agent kommt nicht zurück; Sabotage `verlust` mit eigenem Seed; Gegenprobe ohne Sabotage).

Tests mit `xfail(strict=True)` führen einen Befund vor: Sie behaupten die zugesagte Eigenschaft und schlagen
fehl, solange der Mangel besteht. Ein XPASS heißt: behoben, Test umstellen.

Ausführen (Kopie im Container, Zeitgrenze; `COPYFILE_DISABLE=1` verhindert die macOS-Begleitdateien `._*`,
über die ruff sonst stolpert; `-s` druckt die Handrechnung als Zeilen `B47-HAND` und `B47-CHAOS`):

```bash
COPYFILE_DISABLE=1 tar --no-xattrs -C docs/pruefung/phase4/b47 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b47 && tar -x -C /tmp/app/tests/_b47 && cd /tmp/app && timeout 580 pytest -q -s -rxX tests/_b47 -p no:cacheprovider"
```

`./data` wird hier nicht ausgeschlossen: Die Wissensbasis liegt unter `data/knowledge/` und wird gebraucht.

Stand 2026-12-18 auf main (HEAD ed7163d): ruff sauber, `22 passed, 7 xfailed in 63.02s`.
