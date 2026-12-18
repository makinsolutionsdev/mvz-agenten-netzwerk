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

Erste Runde 2026-12-18 auf main (HEAD d005c06): ruff sauber, `22 passed, 7 xfailed in 63.02s`.

Nachprüfung 2026-12-18 auf main (80c2780, während des Laufs 7c18e59): ruff sauber, `7 failed, 31 passed, 4 xfailed in
77.75s`. Die 7 failed sind die strikten xfail-Tests der ersten Runde als `XPASS(strict)` (behoben); ihre positiven
Fassungen stehen in `test_b47_nach_behebungen.py`. Neu: `test_b47_nach_umgehungen.py` (B47-10, B47-11, B47-13),
`test_b47_nach_neustarts.py` (B47-12).

Schlussprüfung 2026-12-18 auf main (05fb4f8, während des Laufs 6855b8b): ruff sauber, `11 failed, 35 passed in
101.88s`. Die 11 failed sind die strikten xfail-Tests zu B47-2 bis B47-13 als `XPASS(strict)` (alle behoben); ihre
positiven Fassungen stehen in `test_b47_nach_behebungen.py` und `test_b47_schluss_behebungen.py` und bestehen.
