| Nr. | Bezug | Datei | Mutation | Suite | Fehlgeschlagene Tests / Schlusszeile |
|---|---|---|---|---|---|
| M01 | B16-2/6 | src/dashboard/api/daten.py | Meldungen nur noch ops.alert (Neustart und ausbleibendes Lebenszeichen fehlen) | bemerkt | test_alerts_aus_audit | 1 failed, 54 passed, 2 skipped in 6.55s |
| M02 | B16-2 | src/dashboard/api/daten.py | Meldungen älteste zuerst statt neueste zuerst | bemerkt | test_alerts_aus_audit | 1 failed, 54 passed, 2 skipped in 6.57s |
| M03 | B16-3 | src/dashboard/api/__main__.py | Frist beim Beenden 60 s statt 3 s | bemerkt | test_dienst_beendet_sich_mit_offener_sse_verbindung | 1 failed, 54 passed, 2 skipped in 18.36s |
| M04 | B16-4 | src/dashboard/api/lesen.py | Engine gilt als aktiv, sobald es irgendein (auch altes) Lebenszeichen gibt | bemerkt | test_overview_engine_und_prozesse | 1 failed, 54 passed, 2 skipped in 6.47s |
| M05 | B16-4 | src/dashboard/api/lesen.py | Gruppenprozess mit veraltetem Lebenszeichen zählt als aktiv | bemerkt | test_overview_engine_und_prozesse | 1 failed, 54 passed, 2 skipped in 6.48s |
| M06 | B16-4 | src/dashboard/api/daten.py | ohne_zustand immer 0 | bemerkt | test_overview_engine_und_prozesse | 1 failed, 54 passed, 2 skipped in 6.47s |
| M07 | B16-5 | src/dashboard/api/app.py | SSE-Ereignis bei gestörter Quelle heißt nicht mehr `fehler` | bemerkt | test_redis_ausfall | 1 failed, 54 passed, 2 skipped in 11.50s |
| M08 | B16-8 | src/dashboard/api/app.py | HEAD wieder 405 | bemerkt | test_head_auf_allen_get_routen | 1 failed, 54 passed, 2 skipped in 6.40s |
| M09 | B16-9 | src/dashboard/api/app.py | dev/ wird wieder ausgeliefert | bemerkt | test_static_dev_wird_nicht_ausgeliefert | 1 failed, 54 passed, 2 skipped in 6.43s |
| M10 | neu | src/dashboard/api/app.py | X-Total-Count nennt die Länge des Ausschnitts statt der Gesamtzahl | bemerkt | test_alerts_aus_audit, test_gesamtzahl_im_kopf | 2 failed, 53 passed, 2 skipped in 6.43s |
| M11 | Vertrag | src/dashboard/api/daten.py | Fallliste älteste zuerst | bemerkt | test_cases | 1 failed, 54 passed, 2 skipped in 6.48s |
| M12 | Vertrag | src/dashboard/api/daten.py | limit bis 5000 erlaubt | bemerkt | test_limit_grenzen | 1 failed, 54 passed, 2 skipped in 6.40s |
| M13 | nur lesen | src/dashboard/api/daten.py | SQLite-Verbindung schreibbar (mode=rw, query_only aus) | bemerkt | test_sqlite_verbindung_ist_nur_lesend | 1 failed, 54 passed, 2 skipped in 6.44s |
| M14 | nur lesen | src/dashboard/api/app.py | Sperrschicht lässt POST zum Routing durch | bemerkt | test_nur_get_auf_allen_routen | 1 failed, 54 passed, 2 skipped in 6.30s |
| M15 | nur lesen | src/dashboard/api/lesen.py | Redis-Fassade erlaubt zusätzlich set | bemerkt | test_waechter_und_fassade_lehnen_schreiben_ab | 1 failed, 54 passed, 2 skipped in 6.39s (von Hand wiederholt: im Skriptlauf mit `set` und `delete` schlug nur `ruff format` an, weil die Zeile zu lang wurde) |
| M16 | B16-4 | src/dashboard/api/app.py | overview.agents.ausgefallen immer 0 | bemerkt | test_datenbank_ohne_tabellen_und_mit_teilschema, test_fehlende_datenbankdatei, test_leere_datenbank, test_overview | 4 failed, 51 passed, 2 skipped in 6.53s |
| M17 | B16-11 | src/dashboard/static/app.js | Oberfläche: Zeit in der Zukunft wird wieder als „in … s“ gezeigt | NICHT bemerkt | 55 passed, 2 skipped in 6.39s |
| M18 | B16-5 | src/dashboard/static/app.js | Oberfläche: HTTP 503 eines Teilbereichs macht die Übersicht nicht mehr zur Störung | NICHT bemerkt | 55 passed, 2 skipped in 6.36s |
| M19 | B16-6 | src/dashboard/static/app.js | Oberfläche: Neustart-Meldung macht die Befundzeile nicht mehr „Auffällig“ | NICHT bemerkt | 55 passed, 2 skipped in 6.40s |
| M20 | XSS | src/dashboard/static/app.js | Oberfläche: Texte werden als HTML eingesetzt | NICHT bemerkt | 55 passed, 2 skipped in 6.27s |

bemerkt: 16 von 20
