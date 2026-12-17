# B25 – Prüfung Eingang und Datenschutz (T48)

Unabhängige Prüfung der Aufträge T40 (B17) und T47 (B24). Bericht: [bericht.md](bericht.md).
Alle Texte sind synthetisch, alle Namen erkennbar erfunden. Nur Mock-Modus.

Die Tests behaupten die zugesagte Eigenschaft: **Ein roter Test ist ein Befund** (oder eine von den
Bau-Agenten selbst genannte Grenze). Welcher Test zu welchem Befund gehört, steht im Bericht.

## Dateien

| Datei | Inhalt |
|---|---|
| `korpus_b25.py` | eigene Texte: 70 mit PII, 60 ohne PII, 36 Terminanfragen, 16 Injection-Formulierungen, bösartige Eingaben |
| `test_b25_scanner.py` | PII-Scanner: eigene Texte, Gegenbeispiele, Laufzeit, Formen des `payload` |
| `test_b25_eingang.py` | Klassifizierer, Router Fachrichtung, Router Standort, Injection, harte Regeln |
| `test_b25_netz.py` | Netz mit allen echten Agenten, eigene Fälle bis Versand/Freigabe, Policy-Prüfer |
| `netz_b25.py` | Bausteine: Fälle durchs Netz schicken, Modellaufrufe mitschneiden, Ablagen durchsuchen |
| `messung_scanner_b25.py`, `messung_netz_b25.py` | Auszählungen für den Bericht (nur Zählwerte) |
| `zeige_b25.py` | Hilfsskript: zeigt einzelne Generator-Fälle mit allen Schrittergebnissen |

## Ausführen

Die Tests laufen in einer Kopie im Container (wie in `docs/pruefung/README.md`), immer mit Zeitgrenze.
Anders als dort wird `data/` mitkopiert, weil die Generatoren die Wissensbasis brauchen.

Alle Tests (Stand 2026-12-17: `200 failed, 300 passed in 62.22s`):

```bash
tar --no-xattrs -C docs/pruefung/phase3/b25 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b25 && tar -x -C /tmp/app/tests/_b25 && cd /tmp/app && timeout 500 pytest -q tests/_b25 -p no:cacheprovider --tb=no -rf"
```

Auszählung Scanner (eigene Texte, Laufzeit; die Zahlen sind die Größen der bösartigen Eingaben):

```bash
tar --no-xattrs -C docs/pruefung/phase3/b25 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b25 && tar -x -C /tmp/app/tests/_b25 && cd /tmp/app && timeout 400 python -m tests._b25.messung_scanner_b25 8000 16000 32000 64000"
```

Auszählung im Netz (Zahl der Fälle: Termin, Überweisung+Diktat, Abrechnung):

```bash
tar --no-xattrs -C docs/pruefung/phase3/b25 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b25 && tar -x -C /tmp/app/tests/_b25 && cd /tmp/app && timeout 900 python -m tests._b25.messung_netz_b25 100 600 60"
```

Aufräumen: `docker compose --profile test down`.
