# Prüfung B28 – Regel-Audit über alle Agenten und Prompts (T51), 2026-12-17

Geprüft: alle 40 Agenten der Registry (32 mit Modul, 8 Stubs), 23 Prompt-Dateien, 4 Playbooks, 5 Regeltexte.
Stand: Branch `worktree-agent-a27da14de2367853d`, ausgehend von `3e005b5`. Der Prüfer hat keinen
Produktivcode und keinen bestehenden Test geändert. Nur Mock-Modus, nur synthetische Daten.

Ergebnis und Befunde: [bericht.md](bericht.md).

## Dateien

| Datei | Inhalt |
|---|---|
| `b28_hilfen.py` | Registry/Module/Quelltext je Agent, Kontext mit stehender Uhr, Mitschnitt jedes `llm.call`, Durchlauf eines Falls Agent für Agent, Wächter über Python-Audit-Ereignisse |
| `b28_regeln.py` | Statische Regelprüfungen am Syntaxbaum (Regeln 1, 2, 3, 4, 5, 6, 7, 8, 11, 13), je Agent ein Urteil mit Fundstelle |
| `b28_lauf.py` | Gemeinsamer Laufzeit-Durchgang: 10 Generator-Fälle je Falltyp, je Fall vier Varianten |
| `test_b28_statisch.py` | Regeln 1, 2, 3, 4, 6, 7, 8, 11 statisch |
| `test_b28_laufzeit.py` | Regeln 4, 6, 7, 8, 9 zur Laufzeit |
| `test_b28_texte.py` | Regeln 5, 10, 12, 13 (Prompts, Regeltexte, synthetische Daten, Einheitlichkeit) |
| `tabelle.py` | Gibt die Tabelle Agent × Regel als Markdown aus |

Die Tests behaupten die Regel. Ein roter Test ist ein Befund; die Zuordnung steht im Bericht.

## Ausführen

Die Tests laufen in einer Kopie des Repos im Container (wie in `docs/pruefung/README.md`), als Paket
`tests/_b28`. Alle Befehle aus dem Wurzelverzeichnis des Repos.

```sh
# Alle Tests des Prüfers (Ergebnis dieses Laufs: 41 failed, 528 passed)
tar --no-xattrs --no-mac-metadata -C docs/pruefung/phase3/b28 -cf - . \
  | docker compose --profile test run --rm --no-deps -T test sh -c "
      mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app &&
      mkdir -p /tmp/app/tests/_b28 && tar -x -C /tmp/app/tests/_b28 && cd /tmp/app &&
      LLM_MODE=mock timeout 500 pytest -q tests/_b28 -p no:cacheprovider --tb=line"

# Tabelle Agent × Regel: letzte Zeile im sh -c ersetzen durch
#     LLM_MODE=mock timeout 200 python -m tests._b28.tabelle
# Eine Datei allein: pytest -q tests/_b28/test_b28_statisch.py   (3 failed, 313 passed)
#                    pytest -q tests/_b28/test_b28_laufzeit.py   (5 failed, 69 passed)
#                    pytest -q tests/_b28/test_b28_texte.py      (33 failed, 146 passed)

# Registry und Playbooks (Ergebnis: „OK: 40 Agenten, 4 Playbooks“, Rückgabewert 0)
docker compose --profile test run --rm --no-deps -T test python -m src.core.runner --check

docker compose --profile test down
```

`--no-mac-metadata` verhindert auf macOS Begleitdateien (`._*`) im Archiv; unter Linux weglassen.
Kann Docker kein Netz mehr anlegen: `docker run --rm --network none -v "$PWD":/app -w /app -e LLM_MODE=mock
-e DB_PATH=/tmp/test.db -i medic-center:dev sh -c "…"` mit demselben Inhalt.

## Übernahme als Dauerwächter

Die Dateien lassen sich unverändert nach `tests/regelaudit/` legen (relative Importe, keine Abhängigkeit
vom Ordnernamen). Bis die Befunde behoben sind, wären die roten Tests mit `xfail(strict=True)` und der
Befundnummer zu markieren; nach der Behebung fällt die Markierung auf. Grün und ohne Auflage übernehmbar
sind schon jetzt: alle Tests zu den Regeln 1, 2, 3, 4, 5, 6, 8, 10, 11 und der Wächter zu Regel 7 für die
Fachagenten.
