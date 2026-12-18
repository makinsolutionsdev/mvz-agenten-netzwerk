# B02 Nachprüfung (Ablauf), Phase 1

Unabhängige Nachprüfung der Behebung von B02-1 bis B02-24 (Stand des Codes: Commit e97bf39).
Die Tests gehören nicht zur Suite und sind von ruff ausgenommen (`docs/pruefung` in `pyproject.toml`).

| Datei | Inhalt | Erwartung |
|---|---|---|
| `test_b02n_angepasst.py` | Die 9 Originaltests, die nach der Behebung nicht mehr bestehen (8 rot, 1 hängt), gegen die heutige Form neu formuliert. Gleiche Eigenschaft, nicht abgeschwächt. | alle grün (27) |
| `test_b02n_stichprobe.py` | Stichproben zu bestehenden Originaltests: Bestehen sie aus dem richtigen Grund? Dazu eine Durchsatzmessung der Engine. | alle grün (72) |
| `test_b02n_neue_befunde.py` | Neue Befunde B02-N1 bis B02-N9. Jeder Test behauptet die erwartete Eigenschaft; **rot = Befund**. | alle rot (14, mit echtem Redis 15) |

Gemessen am 2026-12-17: Gegenprobe der 24 Originaltests ergibt 15 bestanden, 8 rot, 1 hängt
(nicht 14/9/1), mit fakeredis und mit echtem Redis gleich.

## Ausführen

Wie in `docs/pruefung/README.md`: per tar in eine Kopie im Container, immer mit Zeitgrenze.
Aus dem Wurzelordner des Repos:

```bash
tar --no-xattrs -C docs/pruefung/phase1-nach/b02 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b02 && tar -x -C /tmp/app/tests/_b02 && cd /tmp/app && timeout 250 pytest -q tests/_b02 -p no:cacheprovider -rA"
```

Erwartete Schlusszeile: `14 failed, 99 passed, 1 skipped`.

Mit echtem Redis (nötig für N6, dort wird ein Kindprozess hart beendet); danach `docker compose down`:

```bash
tar --no-xattrs -C docs/pruefung/phase1-nach/b02 -cf - . | docker compose --profile test run --rm -T -e TEST_REDIS_URL=redis://redis:6379/15 test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b02 && tar -x -C /tmp/app/tests/_b02 && cd /tmp/app && timeout 250 pytest -q tests/_b02 -p no:cacheprovider -rA"
```

Erwartete Schlusszeile: `15 failed, 99 passed`.

Einzelne Datei: an den pytest-Aufruf `-k angepasst`, `-k stichprobe` oder `-k neue_befunde` anhängen.
Die Durchsatzzahl steht in der Ausgabe von `test_s7_...` (Zeile `DURCHSATZ:`).

## Zuordnung der angepassten Tests

| Originaltest | angepasst als |
|---|---|
| `test_mehrere_passende_playbooks` | `test_a1_*` |
| `test_timeout_null_mit_on_timeout` | `test_a2_*` |
| `test_timeout_feuert_waehrend_ergebnis_verarbeitet_wird` (hing) | `test_a3_*` |
| `test_wiederholen_nach_gespeichertem_fehlschlag` | `test_a4_*` |
| `test_token_bucket_begrenzt_gleichzeitige_aufrufe` | `test_a5_*` |
| `test_budget_wird_zwischen_runden_eines_aufrufs_nicht_geprueft` | `test_a6_*` |
| `test_datenblock_ausbruch` | `test_a7_*` |
| `test_strict_schema_verliert_keine_felder` | `test_a8_*` |
| `test_zwei_widerspruechliche_ergebnis_aufrufe` | `test_a9_*` |

## Neue Befunde (Kurzform, Einzelheiten in der Meldung an den Lead)

| Nr. | Test | Kern |
|---|---|---|
| N1 | `test_n1_*` | Freigabe-Queue: ein Eintrag je Fall für immer; spätere Freigabe oder Eskalation erzeugt keinen neuen |
| N2 | `test_n2a/b/c_*` | „freigegeben“ auf eine Engine-Eskalation schließt den Fall ohne Restschritte ab bzw. verdeckt eine Kritiker-Ablehnung |
| N3 | `test_n3_*` | vorübergehender Redis-Fehler: Ereignis bestätigt, Fall hängt für immer auf „laeuft“ |
| N4 | `test_n4_*` | negativer Budgetzähler nach Tageswechsel oder Zählerverlust → LLM-Stopp für den ganzen Tag |
| N5 | `test_n5_*` | Reservierung in Höhe von `max_tokens`: Stopp schon bei rund 94 %, kleine Budgets unbenutzbar |
| N6 | `test_n6_*` | Reservierung überlebt hart beendeten Prozess (0,32 USD je Absturz) |
| N7 | `test_n7_*` | Mock nimmt Ausgabemodelle an, die der Live-Pfad ablehnt |
| N8 | `test_n8_*` | unlesbarer Eintrag in `bus:delayed` legt Fristen und Lebenszeichen der Engine lahm |
| N9 | `test_n9_*` | halb offener Breaker: Probeaufruf mit ungültiger Ausgabe sperrt 30 s |
