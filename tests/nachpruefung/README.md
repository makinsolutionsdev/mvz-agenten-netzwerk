# Regressionstests aus der Nachprüfung von Phase 1

Kopien der Prüfertests von B01 und B02 (Original und Bericht: `docs/pruefung/phase1-nach/`).
Geschrieben von den Prüfern, nicht vom Lead, der die Befunde behoben hat. Von ruff ausgenommen,
damit sie unverändert bleiben. Einzige Änderung: `test_n6_*` ist als erwarteter Fehlschlag markiert
(B02-N6 ist offen, siehe STAND.md).

## `np09/`: Nachprüfung Betrieb und Kern (Phase 2)

Kopien der Kerntests des Nachprüfers zu B09 (Original und Bericht: `docs/pruefung/phase2/b09/nach/`,
`nachpruefung.md`): `test_np_kern_llm.py`, `test_np_kern_limits.py`, `test_np_kern_bus.py`,
`test_np_runner.py`. Geschrieben vom Prüfer, nicht vom Lead, der die Befunde behoben hat.
Änderungen gegenüber dem Original: Für die behobenen Befunde NP09-1, NP09-5, NP09-10 und den Folgetest
zu NP09-7 ist die Marke „erwarteter Fehlschlag“ entfernt; die offenen Befunde sind nicht mehr strikt markiert.
