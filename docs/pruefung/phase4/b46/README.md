# B46 – Prüfung Kritiker und Steuerung (Phase 4)

Unabhängige Prüftests gegen Vertrag Phase 4, Abschnitte 2 und 3. Bericht: [bericht.md](bericht.md).

- `test_b46_kritiker.py`: die sechs Kritiker (nie Autor, Sicht, Injection, Fehlalarm, Täuschungsversuche).
- `test_b46_orchestrator.py`: Orchestrator, Runbook-Grenzen, Kernstellen (Pause, `MAX_REPEATS`,
  `orchestrator.command`), Normalpfad im Netz.
- `test_b46_nach_kritiker.py`, `test_b46_nach_orchestrator.py`: Nachprüfung der Behebungen von B46-1 bis
  B46-6 (Umgehungsversuche `test_nach_*`, Gegenproben `test_gegenprobe_*`, Fehlalarm ab Fall 9001).
- `test_b46_nach2_kritiker.py`, `test_b46_nach2_orchestrator.py`: zweite Nachprüfung (B46-4, B46-7 bis
  B46-13), neue Befunde B46-14 bis B46-18.
- `test_b46_schluss_pruefung.py`: Schlussprüfung Phase 4. Ersetzt
  `test_b46_nach_kritiker.py::test_nach_b46_3_kurze_aussage_aus_langem_satz_kein_fehlalarm` (las die entfernten
  Konstanten `MAX_QUELLE_*`, dort jetzt rot). Rote Tests zu B46-15 und B46-16 in `test_b46_nach2_kritiker.py` sind
  inzwischen Grenzen in STAND T60.
- `b46_hilfen.py`: eigene Bausteine (Generatorfälle, Schritte direkt über `handle`, Verfälschen über
  `ctx.store.save_step`, Mitschnitt der Modellaufrufe). Keine Testhilfen der Autoren.

Ein Test behauptet die zugesagte Eigenschaft; ein roter Test ist ein Befund. Ausnahme: Tests mit dem Präfix
`test_bekannt_` führen eine von den Autoren selbst gemeldete Grenze vor und bestehen, wenn die Meldung stimmt.
Die Tests gehören nicht zur Suite und laufen in einer Kopie im Container. Die Wissensbasis (`data/knowledge`)
wird dabei mitkopiert, der Rest von `data/` nicht.

```bash
COPYFILE_DISABLE=1 tar --no-xattrs -C docs/pruefung/phase4/b46 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/data && cp -r /app/data/knowledge /tmp/app/data/ && mkdir -p /tmp/app/tests/_b46 && tar -x -C /tmp/app/tests/_b46 && cd /tmp/app && timeout 900 pytest -q -s tests/_b46 -p no:cacheprovider -rfs"
```
