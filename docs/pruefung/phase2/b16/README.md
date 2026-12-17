# Prüfung B16 – Dashboard (T33), 2026-12-17

Geprüft: T31 (API, B14), T32 (Oberfläche, B15), Compose-Dienst `dashboard`. Stand: `main` bei `c430c6f`.
Der Prüfer hat nichts am Produktivcode geändert. Alle Zahlen stammen aus den genannten Befehlen dieses Laufs
(Mock-Modus, synthetische Daten). Die Datenbank im Compose-Volume war beim Start nicht leer (31 ältere Fälle
aus einem früheren Lauf desselben Tages).

## Nachstellen

```sh
CASES_PER_HOUR=3600 make mock            # 11 Dienste; alle wurden gesund (make ps)
# Auf diesem Rechner belegt ein fremder Dienst 127.0.0.1:8080 (Befund B16-1). Ausweichen:
LLM_MODE=mock CASES_PER_HOUR=3600 DASHBOARD_PORT=8081 docker compose up -d dashboard

docker compose stop fallstrom            # Zahlen stehen lassen, dann vergleichen
docker compose exec -T engine python - < docs/pruefung/phase2/b16/quelle_sqlite.py   # Quelle SQLite (mode=ro)
curl -s localhost:8081/api/overview      # usw.

# Schreibt der Dienst? (alle Dienste außer redis und dashboard vorher stoppen)
sh docs/pruefung/phase2/b16/nur_lesen.sh http://localhost:8081 60

# Störfälle: Zeitreihe der API, eine Zeile je Sekunde
sh docs/pruefung/phase2/b16/zeitreihe.sh http://localhost:8081 intake-klassifizierer 45

# Oberfläche gegen die echte API mit befüllten Wegwerf-Daten (fakeredis, /tmp im Test-Container)
docker compose --profile test run --rm --no-deps -p 127.0.0.1:8082:8080 test python docs/pruefung/phase2/b16/befuellt.py

# Tests der Autoren
docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q tests/dashboard"
make down
```

Dateien: `quelle_sqlite.py`, `nur_lesen.sh`, `zeitreihe.sh`, `befuellt.py` (erfundene Testdaten, keine Messwerte),
`bilder/` (27 Bildschirmfotos; 01–11 Live-Lauf, 20–34 Störfälle, 40–46 befüllte Instanz, 50–52 hell/mobil).

## Urteil

- T31 API: Zustimmung mit Auflagen (B16-2, B16-3, B16-4).
- T32 Oberfläche: Zustimmung mit Auflagen (B16-5, B16-6).
- Compose-Dienst: Zustimmung mit Auflagen (B16-1, B16-7).

## Befunde

| Nr. | Schwere | Aufgabe | Kurzfassung |
|---|---|---|---|
| B16-1 | hoch (auf diesem Rechner) | Compose/Makefile | `make mock` meldet `http://localhost:8080`; dort antwortet ein fremder Dienst (Jetty, 403), weil 127.0.0.1:8080 schon belegt ist. Docker bindet `*:8080` ohne Fehler. Das Dashboard war nur über die LAN-Adresse erreichbar. |
| B16-2 | mittel | T31 + Vertrag + T25 | `/api/alerts` liest nur `stream:events`; der Audit-Logger kürzt den Strom. Eine Meldung von 10:42:45 war um 10:45:48 sichtbar und spätestens um 10:55 verschwunden (`[]`), steht aber in `audit` (`action='ops.alert'`). |
| B16-3 | mittel | T31 | Offene SSE-Verbindung blockiert das Beenden: `docker compose restart dashboard` 40 s bzw. 41 s mit offener Verbindung, 1 s ohne. |
| B16-4 | mittel | T31 + Vertrag / T32 | Die Engine kommt im Dashboard nicht vor. Engine 20 s gestoppt: `/api/overview` unverändert 40/40 aktiv, Befundzeile bliebe „Keine Auffälligkeiten“; 21 Fälle ohne Zustand. Auch `agent.restarted`/`agent.stale` aus `audit` erscheinen nirgends. |
| B16-5 | mittel | T32 (+T31) | Redis weg: Übersicht zeigt rund 15 s weiter grün „Keine Auffälligkeiten“ und zuerst „live (SSE)“, obwohl zwei Teilbereiche derselben Seite HTTP 503 melden. Danach korrekt „Störung“. |
| B16-6 | niedrig | T32 | Nach Ausfall und Neustart eines Agenten wieder „Keine Auffälligkeiten“; der Ausfall war nur 1 s in der API sichtbar, bleibt nur als Zähler „Neustarts“ in der Agentenliste. |
| B16-7 | niedrig | Compose | Port an allen Schnittstellen veröffentlicht (`0.0.0.0:8080`), Dashboard ohne Anmeldung im LAN lesbar; Dienst erbt `env_file` der Agenten. |
| B16-8 | niedrig | T31 | `HEAD` auf `/` und `/api/*` → 405, obwohl die 405-Antwort der Sperrschicht `Allow: GET, HEAD` nennt. |
| B16-9 | niedrig | T32/T31 | `/static/dev/mock_server.py` und `/static/dev/mock-daten.json` (140 116 Bytes) werden vom echten Dienst ausgeliefert. |
| B16-10 | niedrig | T31/T32 | Annahmen stehen nur in den eigenen Blöcken, nicht in der Tabelle „Annahmen“ von STAND.md. Zahlen „150 passed“, „115 bestanden“, „51 Dateien“ sind im zusammengeführten Stand nicht mehr nachstellbar. |
| B16-11 | niedrig | T32 | Kosmetik: frische Fälle zeigen „Erstellt: in 33 s (sim)“ (Zukunft). |

Einzelheiten, Reproduktion und Empfehlungen stehen in der Schlussmeldung an den Lead.

## Zahlenvergleiche (Fallstrom gestoppt, Stand 142 Fälle)

| Wert | Anzeige | API | Quelle |
|---|---|---|---|
| Fälle gesamt | 142 | `overview.cases.gesamt` 142 | `SELECT COUNT(*) FROM cases` → 142 |
| Fälle je Status | ohne Playbook 92, abgeschlossen 50 | 92 / 50 | `case_state GROUP BY status` → 92 / 50 |
| Fälle je Playbook | (ohne) 92, ueberweisung_standard 50 | `/api/cases/summary` 92 / 50 | `GROUP BY playbook, status` → 92 / 50 |
| Dead Letter | 0 | 0 | `COUNT(*) dead_letter` → 0 |
| Offene Freigaben | 0 | 0 | `human_review WHERE status='offen'` → 0 |
| Tagesbudget | 0,0498 $ | `spent_usd` 0.04980579999999983 | Redis `GET budget:spent:<Tag>` → 0.04980579999999983; `SUM(cost_usd)` → 0.0498058 |
| Kosten/Aufrufe krit-ueberweisung | 50 / 0,0299 $ | 50 / 0.029886 | `llm_calls GROUP BY agent` → 50 / 0.029886 |
| Aufrufe je Modell | mock-critic 50, mock-worker 361 | 50 / 361 | 50 / 361 |
| Agenten aktiv / Stub | 37/40, Stub 33 (später 40/40, 33) | 37 / 33 (40 / 33) | Redis `hb:<agent>:0`: 40 frisch, 33 mit `stub` (bei laufendem Netz) |
| Ereignisstrom | – | `events_length` 1087 | `XLEN stream:events` → 1087 |
| Zurückgestellt | 0 | `delayed` 0 | `ZCARD bus:delayed` → 0 |
| Rückstau intake-klassifizierer | 0 | 0 | `XINFO GROUPS …`: pending 0, lag 0 |
| Fallspur UEB-000037 | (Anzeige geprüft an UEB-000017: 8 Schritte, 7 Aufrufe, 18 Audit-Einträge) | `/api/trace/UEB-000037`: 8 / 7 / 18 | SQL je Tabelle für UEB-000037 → 8 / 7 / 18 |

Keine Abweichung gefunden.
