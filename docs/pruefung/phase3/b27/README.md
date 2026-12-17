# Prüfung B27 (T50): Abrechnung

Bericht: [bericht.md](bericht.md). Die Tests behaupten die zugesagte Eigenschaft; ein roter Test ist ein Befund.
Sie gehören nicht zur Suite und laufen in einer Kopie im Container unter `tests/_b27` (nur Mock-Modus).

## Ausführen

Aus der Wurzel des Worktrees:

```bash
tar --no-xattrs -C docs/pruefung/phase3/b27 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data/gold --exclude=./docs -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b27 && tar -x -C /tmp/app/tests/_b27 && cd /tmp/app && timeout 900 pytest -q -s tests/_b27 -p no:cacheprovider"
```

Einzelne Datei: am Ende `tests/_b27/test_b27_netz.py` statt `tests/_b27`. Zahl der Fälle im Netztest:
`-e B27_N=300` hinter `run` (Vorgabe 300).

## Dateien

| Datei | Schwerpunkt |
|---|---|
| `test_b27_netz.py` | 1: Generator-Fälle im ganzen Netz gegen das Gold, Entscheidungen eines Menschen |
| `test_b27_eigene_faelle.py` | 2: Fälle, die der Generator nicht erzeugt |
| `test_b27_zusammenfuehrung.py` | 3: Form der Prüfer-Ergebnisse, fehlende/doppelte/fremde Funde |
| `test_b27_aggregator.py` | 4: Quartalsabschluss genau einmal |
| `test_b27_modell.py` | 5: Ersatz-Modell, das erfindet, verschweigt, Zahlen nennt |
| `test_b27_injection.py` | 6: Injection über Freitext und strukturierte Felder |
| `test_b27_regeln.py` | 7: harte Regeln |
| `hilfen_b27.py` | Hilfen (Fall bauen, Kette der Agenten, Netz, Ersatz-Modell) |
