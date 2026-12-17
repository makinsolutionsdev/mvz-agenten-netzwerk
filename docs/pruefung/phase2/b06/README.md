# B06 – Prüfung Wissen (T23)

Originaltests des unabhängigen Prüfers B06 zu T20 (Datenmodell, Beispieldaten), T21 (Lookup-Tools) und
T22 (Regelwissen). Sie gehören nicht zur Suite und sind von ruff ausgenommen.

Die Tests behaupten die zugesagte Eigenschaft. **Ein roter Test ist ein Befund**; welche Tests am
Prüftag rot waren und warum, steht in der Schlussmeldung von B06 (vom Lead in STAND.md unter T23
eingetragen).

Ausführen (per tar in eine Kopie im Container, mit Zeitgrenze; `data/knowledge` wird mitkopiert):

```bash
tar --no-xattrs -C docs/pruefung/phase2/b06 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b06 && tar -x -C /tmp/app/tests/_b06 && cd /tmp/app && timeout 200 pytest -q tests/_b06 -p no:cacheprovider"
```

Stand am Prüftag (2026-12-17, Commit e35bf16 als Grundlage): `14 failed, 163 passed`. Rot waren:
- `test_b06_diagnose_pflicht_wird_nicht_durch_nicht_hinterlegten_code_erfuellt` (7 Fälle) und
  `test_regeltext_und_tool_zu_nicht_gefundenem_code_stimmen_ueberein`: Präfix-Vergleich in `diagnose_pruefen`.
- `test_b06_fachrichtung_name_unicode_verwechslungszeichen` (2 von 3) und
  `test_b06_region_unicode_verwechslungszeichen` (2): `casefold` nimmt U+212A und U+017F als k bzw. s.
- `test_jede_fachrichtung_erreichbar_und_jede_region_besetzt`: Region „Mitte“ hat keinen Standort.
- `test_arztbrief_verlangt_abgleich_der_bezeichnung_nach_icd_lookup`: Der Text verlangt nur, dass der Code existiert.

Mutationsprobe am Prüftag: 25 Mutationen, 16 bemerkt, 9 nicht bemerkt (M13–M17, M20, M22, M24, M25).

`mutationen.sh` wiederholt die Mutationsprobe: Es verändert je Lauf genau eine Stelle im Produktivcode
des Worktrees, lässt `pytest -q tests/knowledge` laufen und setzt die Datei mit `git checkout` zurück.
Nur in einem eigenen Worktree ohne offene Änderungen ausführen.
