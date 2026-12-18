# Nachprüfung zu B16 (Dashboard: API T31, Oberfläche T32, Compose-Dienst)

- Nachprüfer: NP-Dashboard (unabhängig von B14, B15, B16 und vom Lead)
- Stand: Commit `abd4756` (enthält die Nacharbeit `60e6a89`, `c333ead` und die Änderungen des Leads an Port und Makefile)
- Datum: 2026-12-17
- Rechner: macOS, Docker-Laufzeit **Colima** (Portweiterleitung über einen `ssh`-Prozess auf 127.0.0.1), nicht Docker Desktop
- Belege: `docs/pruefung/phase2/b16/nach/` (Skripte, Rohausgaben, `bilder/`, `oberflaeche_dom.md`)

Urteil vorweg: **Zustimmung mit Auflagen.** Neun der elf Befunde sind gemessen behoben, B16-1 ist auf diesem Rechner
nicht behoben, B16-7 und B16-10 sind teilweise behoben. Schreibende Wege, XSS und Vertragsabweichungen habe ich nicht gefunden.

## Befehle

```
CASES_PER_HOUR=3600 DASHBOARD_PORT=8082 make mock          # Netz für die Messungen (8080 ist fremd belegt)
CASES_PER_HOUR=3600 make mock                              # B16-1: Start auf dem belegten Port 8080
sh docs/pruefung/phase2/b16/nach/b16-1_belegter_port.sh 8092   # B16-1: Gegenprobe mit eigenem Platzhalter
docker compose --profile test run --rm --no-deps -T test python docs/pruefung/phase2/b16/nach/vertrag.py http://dashboard:8080
sh docs/pruefung/phase2/b16/nach/methoden.sh               # HEAD, verbotene Methoden, static/dev
python3 docs/pruefung/phase2/b16/nach/zeitreihe.py http://127.0.0.1:8082 ueb-parser <sekunden>   # API je Sekunde
sh docs/pruefung/phase2/b16/nach/nur_lesen.sh http://127.0.0.1:8082 60     # Redis und SQLite vor/nach 60 s Last
python docs/pruefung/phase2/b16/nach/befuellt_gross.py     # Wegwerf-Instanz mit 100 000 / 1 000 000 Fällen und XSS-Proben (im Container)
sh docs/pruefung/phase2/b16/nach/zeiten.sh                 # Antwortzeiten der befüllten Instanz
python3 docs/pruefung/phase2/b16/nach/mutationen.py        # 20 Mutationen, je Lauf ruff + pytest tests/dashboard + tests/nachpruefung/test_b02_nach_befunde.py
make test                                                  # ganze Suite, zweimal
make down
```

Oberfläche: eingebauter Chromium-Browser gegen `http://127.0.0.1:8082/`, Texte per DOM ausgelesen
(`oberflaeche_dom.md`), elf Bildschirmfotos in `bilder/`. Andere Browser sind ungeprüft.

## Die elf Befunde

| Nr. | Urteil | Beleg (gemessen, sofern nicht anders vermerkt) |
|---|---|---|
| B16-1 Start auf belegtem Port | **nicht behoben** (auf diesem Rechner) | `make mock` bei belegtem 127.0.0.1:8080: Exit 0, Dienst „healthy“, `docker compose ps` nennt `127.0.0.1:8080->8080/tcp`; auf dem Port lauscht weiter nur der fremde Prozess, er antwortet `403`, `Server: Jetty` (`b16-1_make_mock_8080.txt`, `b16-1_wer_antwortet.txt`). Gegenprobe mit eigenem Platzhalter auf 8092: `docker compose up` Exit 0, „healthy“, `curl …:8092/api/health` liefert den Platzhalter; nach dessen Ende keine Antwort (`b16-1_belegter_port.txt`). Der Hinweis auf `DASHBOARD_PORT` wird ausgegeben (dieser Teil ist erledigt). Ursache Colima: Schluss aus dem Verhalten, nicht gemessen. Siehe NP16-1. |
| B16-2 Meldungen verschwinden | **behoben** | Meldungen `agent.stale` und `agent.restarted` standen 911 s nach dem Kill noch in `/api/alerts` (`X-Total-Count: 2`), während `stream:events` (2024 Einträge) keinen davon mehr enthielt (`b16-2_meldungen_{1,2,3}.txt`). |
| B16-3 Beenden dauert 40 s | **behoben** | `docker compose restart dashboard` 3,4 s und 3,5 s mit drei offenen SSE-Verbindungen, 3,5 s ohne eigene; `/api/health` 200 nach 0,6 s (`b16-3_beenden.txt`). Nebenwirkung siehe NP16-4. |
| B16-4 Engine-Ausfall unsichtbar | **behoben** | Engine gestoppt 16:26:31 → `overview.engine.aktiv=false` um 16:26:40 (Alter 8,5 s), `ohne_zustand` stieg bis 29; Seite: „Störung / Engine: kein Lebenszeichen seit 23 s / 23 Fall/Fälle ohne Zustand“ (`b16-4_engine_stop.txt`, Bild 04). Gruppe gestoppt: „Prozess ohne Lebenszeichen: Fallstrom“, 7/8 (Bild 05). Lücke bei Absturz mit Neustart siehe NP16-2. |
| B16-5 Redis-Ausfall spät sichtbar | **behoben** | Erster 503 → Seite zeigt „verbunden, Datenquelle gestört“ und „Störung: API kann ihre Datenquelle nicht lesen“ nach 0,7 s (Lauf 3) bzw. rund 1 bis 2 s (Lauf 1); vorher 15 bis 25 s. Erholung ohne Neuladen, höchstens 2 s hinter der API (`b16-5_redis_stop_api.txt`, `oberflaeche_dom.md` Abschnitte 5 und 9). |
| B16-6 Neustart eines Agenten unsichtbar | **behoben** (Agenten-Kill) | Kill `ueb-parser` 16:25:21 → API „kein Lebenszeichen“ nach 13 s, `restarts=1` nach 14 s, zwei Meldungen; Seite: „Auffällig – 2 Warn- oder Ausfallmeldung(en) in den letzten 10 min“, „Neustart supervisor … betrifft: ueb-parser“ (`b16-6_kill_ueb-parser.txt`, Bild 03). Nach 15 min „Keine Auffälligkeiten“, Meldungen bleiben in der Liste (Bild 06). |
| B16-7 Port an allen Schnittstellen, Umgebung | **teilweise** | Port: `docker compose port dashboard 8080` → `127.0.0.1:8082`, Lauscher `127.0.0.1:8082` (behoben). Umgebung: im Dashboard-Prozess kein Name eines API-Keys (17 Namen gelistet, keine Werte; `b16-7_port_umgebung.txt`). Mein Worktree hat aber keine Secret-Datei, und `docker-compose.yml` gibt dem Dienst weiter die `env_file` der Agenten (gelesen, nicht gemessen). Ob der Key-Name in einem Checkout mit Datei ankommt, ist ungeprüft. Siehe NP16-6. |
| B16-8 HEAD → 405 | **behoben** | HEAD auf 19 Pfaden: Status wie GET, 0 Byte Rumpf, `HEAD /api/stream` 200 sofort. POST, PUT, PATCH, DELETE, OPTIONS, TRACE, CONNECT, FOO überall 405; Method-Override ohne Wirkung (`methoden.txt`). |
| B16-9 `static/dev` wird ausgeliefert | **behoben** | `/static/dev/mock_server.py`, `mock-daten.json`, `DEV`, `%64ev`, `//dev`, `x/../dev` → 404 (`methoden.txt`). |
| B16-10 Annahmen nicht in STAND.md | **teilweise** (Dokumentprüfung) | Unter „Annahmen“ steht nur der Sammelverweis A10 (Status offen); die Annahmen von B14 und B15 stehen weiter nur in ihren Blöcken. Das ist so in T33 vermerkt, einzeln übernommen ist nichts. |
| B16-11 Zeit „in … s“ bei frischen Fällen | **behoben** | API: 0 von 90 (live) und 0 von 500 (befüllt) Fällen mit `created_sim` nach `overview.sim_time`. Seite: 80 Proben in 20 s bei eintreffenden Fällen, kein Text „in …“, erste Zeile „vor 9 s (sim)“ (Bild 02). |

## Suche nach neuen Mängeln

- **Vertrag gegen Antworten:** live 2622 Prüfungen, befüllte Instanz mit 100 000 Fällen 12 685 Prüfungen, je 0 Abweichungen
  (`vertrag_live_1.txt`, `vertrag_befuellt_100k.txt`). Fehlerhafte `limit` → 422.
- **Zahlen Anzeige ↔ API ↔ Quelle:** 29 Vergleiche API gegen SQLite/Redis, 0 Abweichungen (`vergleich_api_quelle.md`); in der
  Anzeige an mehr als 14 Stellen abgelesen und gleich (501 Fälle, 417 ohne Playbook, 84 abgeschlossen, Budget 0,1372 $ = 2,7 %,
  Kosten je Agent, 37/40 Agenten, 7/8 Prozesse, Ereignisstrom 2.000, Fallspur UEB-000167 mit 8/7/18; `oberflaeche_dom.md` Abschnitt 6).
  Ein erster Lauf zeigte „Prozesse 7 gegen 8“; das war ein Fehler meines Skripts (Schwelle 15 s statt 8 s), kein Befund.
- **Nur lesend:** 6776 Anfragen in 60 s, 30 SSE-Ereignisse; alle Redis-Schlüssel (Typ und md5 des DUMP), SQLite-Zeilenzahlen und
  md5 von `medic.db` und `-wal` unverändert. Nur die Änderungszeit von `medic.db-shm` wechselte (Größe und md5 gleich). Redis sah
  im Fenster nur lesende Befehle (`get`, `mget`, `xinfo`, `xlen`, `zcard`, `ping`, Verbindungsaufbau) (`nur_lesen.txt`).
- **Injektion/XSS:** Nutzlasten (`<script>`, `<img onerror>`, `<svg onload>`, `javascript:`-Kennung, `__proto__`) in allen
  Textfeldern: in allen zehn Ansichten `window.__xss` nicht gesetzt, 0 eingeschleuste Elemente, Verweise kodiert, keine
  CSP-Meldung. SQL-Injektion in Filtern → 200 mit 0 Treffern; Kennungen mit `'`, `%00`, 5000 Zeichen → 404
  (`injektion_filter.txt`, `oberflaeche_dom.md` Abschnitt 7, Bilder 08 und 09).
- **0 Fälle:** nur Redis und Dashboard, keine Datenbankdatei: alle Listen leer mit Gesamtzahl 0, 40 Agenten, Hinweistexte,
  keine Konsolenfehler, die API legt keine Datei an (`endpunkte_leer.txt`, Bild 01).
- **Viele Fälle:** 100 003 Fälle / 466 667 Audit-Zeilen: alle Endpunkte ≤ 0,1 s. 1 000 003 Fälle / 4 666 667 Audit-Zeilen:
  `overview` 0,21 s, `cases` 0,17 s, `costs` 0,66 bis 0,68 s, `alerts` 0,57 bis 0,70 s, `cases?status=ohne_playbook&limit=500`
  0,96 bis 1,01 s (`zeiten_100k.txt`, `zeiten_1M.txt`, Bilder 10 und 11). Siehe NP16-5.
- **`ohne_playbook`:** live 417 von 501 Fällen; Fallspur zeigt 0 Schritte, 1 Modellaufruf, 2 Audit-Einträge, „keine Freigabe“.

## Neue Befunde

### NP16-1 (hoch auf diesem Rechner): Start auf belegtem Port scheitert nicht, der fremde Dienst antwortet
- Fundstelle: `Makefile` (Ziel `mock`), `docker-compose.yml` (Dienst `dashboard`, `ports`).
- Nachstellung: `sh docs/pruefung/phase2/b16/nach/b16-1_belegter_port.sh 8092`. Exit 0, „healthy“, auf dem Port antwortet der Platzhalter.
- Vorschlag: nach `up` im Makefile `http://127.0.0.1:$PORT/api/health` abfragen und bei falscher Antwort mit Fehler enden;
  zusätzlich einen weniger üblichen Standardport erwägen. Auf Docker Desktop ungeprüft.

### NP16-2 (mittel): Absturz mit Neustart eines Gruppenprozesses hinterlässt keine Meldung
- Fundstelle: `src/dashboard/api/daten.py` (`ALERT_AKTIONEN`); der Kern schreibt für diesen Fall keinen Audit-Eintrag.
- Nachstellung: `{"cmd":"crash"}` auf `control:eingang` → Container `RestartCount=1`, `/api/alerts` bleibt bei 2, `prozesse` bleibt
  in der 1-s-Zeitreihe 8/8 (`b16-4_crash_eingang.txt`). Ebenso nach dem Redis-Ausfall: alle neun Container neu gestartet, keine Meldung.
- Vorschlag: Sache des Leads (Kern/Vertrag): beim Start eines Prozesses einen Audit-Eintrag schreiben, den die API als Meldung führt.

### NP16-3 (niedrig): Meldungstabelle bricht bei langer `data.art` aus dem Rahmen
- Fundstelle: `src/dashboard/static/` (Ansicht Meldungen, Kennzeichen der Spalte „Art“).
- Nachstellung: befüllte Instanz, Fenster 1440 px: Tabelle 1436 px im Rahmen von 1212 px, „Art“ 877 px, „Zeit“ 38 px (Bild 07).
- Vorschlag: Kennzeichen umbrechen oder kürzen (`max-width`, `overflow-wrap`).

### NP16-4 (niedrig): Beenden schreibt je offener SSE-Verbindung einen Fehler mit Traceback ins Log
- Fundstelle: `src/dashboard/api/__main__.py` (`timeout_graceful_shutdown`), `app.py` (SSE-Generator).
- Nachstellung: `docker compose restart dashboard` mit offenen Verbindungen; Log (`docker compose logs dashboard`): 7× „Exception in ASGI application“,
  3× „Cancel N running task(s), timeout graceful shutdown exceeded“, `CancelledError`. Während der Prüfung gezählt, die Rohausgabe liegt nicht im Belegordner.
- Vorschlag: `CancelledError` im Strom abfangen und still beenden.

### NP16-5 (niedrig): `/api/alerts` und `/api/costs` wachsen linear mit der Datenmenge
- Fundstelle: `src/dashboard/api/daten.py`; `src/core/store.py` hat keinen Index auf `audit.action`.
- Nachstellung: `zeiten.sh` gegen die Instanz mit 1 000 003 Fällen: `alerts` 0,57 bis 0,70 s, `costs` 0,66 bis 0,68 s; die Übersicht
  ruft `alerts` bei jedem SSE-Ereignis ab. Bei 100 003 Fällen 0,05 s.
- Vorschlag: Index auf `audit(action, id)` (Lead), sonst in „Grenzen“ nennen.

### NP16-6 (niedrig): Dashboard erbt weiter die `env_file` der Agenten
- Fundstelle: `docker-compose.yml`, Dienst `dashboard` (`<<: *agent`). Gelesen, nicht gemessen (kein Secret im Worktree).
- Vorschlag: `env_file` für `dashboard` leeren und nur die gebrauchten Variablen setzen.

### Beobachtungen ohne Befundrang
- Befundzeile „kein Lebenszeichen seit N s“ bleibt stehen, während die Kachel weiterzählt.
- Spalte „Agent“ der Meldungen zeigt den Akteur (supervisor, watchdog), der betroffene Agent steht nur im Inhalt.
- Fallkennungen mit „/“ lassen sich in der Fallspur nicht öffnen (nur mit künstlichen Daten).
- Ein sauber gestoppter Prozess gilt nach 8 s als „ohne Lebenszeichen“ und damit als Störung.
- Außerhalb des Strangs: `make test` war in 2 von 2 Läufen rot (`1 failed, 836 passed, 2 skipped`), jeweils
  `tests/betrieb/test_watchdog_e2e.py::test_b01_9_haenger_wird_neu_gestartet_nachricht_geht_nicht_verloren`; die Datei allein
  lief 2 von 2 Mal grün. Der Rechner war dabei von anderen Prüfern mitbelastet (`make_test_ausgang.txt`, `make_test_ausgang_2.txt`).

## Mutationen und Abdeckung durch die Suite

20 Mutationen (`mutationen.md`): **16 von 20 bemerkt.** Alle 16 Mutationen in `daten.py`, `lesen.py`, `app.py` und
`__main__.py` wurden bemerkt. M15 zählte im Skriptlauf nur wegen `ruff format`; von Hand wiederholt (Fassade erlaubt `set`) schlug
`test_waechter_und_fassade_lehnen_schreiben_ab` an. Alle vier Mutationen in `app.js` blieben unbemerkt (M17 Zeit in der Zukunft,
M18 503 keine Störung mehr, M19 Neustart nicht mehr „Auffällig“, M20 Texte als HTML): Es gibt keine Tests der Oberfläche.
Nach der Reihe war `git status --short src tests` leer.

Welche der elf Befunde die Tests der Autoren fangen würden:

| Befund | Fängt die Suite? | Grundlage |
|---|---|---|
| B16-2 | ja | M01, M02 → `test_alerts_aus_audit` |
| B16-3 | ja | M03 → `test_dienst_beendet_sich_mit_offener_sse_verbindung` |
| B16-4 | API ja, Anzeige nein | M04 bis M06, M16; kein Test der Oberfläche |
| B16-5 | API ja, Anzeige nein | M07 → `test_redis_ausfall`; M18 unbemerkt |
| B16-6 | API ja, Anzeige nein | M01; M19 unbemerkt |
| B16-8 | ja | M08 → `test_head_auf_allen_get_routen` |
| B16-9 | ja | M09 → `test_static_dev_wird_nicht_ausgeliefert` (ein zweiter Test dazu wird übersprungen: kein `dev/`-Ordner) |
| B16-11 | nein | M17 unbemerkt |
| B16-1, B16-7 | nein | Makefile und Compose haben keine Tests (aus den Testnamen geschlossen) |
| B16-10 | nein | Dokument |

## Ungeprüft

- B16-1 auf Docker Desktop oder Linux; `localhost` über IPv6 (`[::1]`).
- Umgebung des Dashboards in einem Checkout mit Secret-Datei; Erreichbarkeit aus dem LAN (nur die Bindung gelesen).
- Live-Modus mit echtem Modell; `ops.alert` aus dem echten Netz (nur in der befüllten Instanz); mehr als ein Replikat.
- Andere Browser, Bildschirmleser, Tastaturbedienung, schmale Fenster außer dem einen Fall in NP16-3.
- `make test-int`.
- Erholungszeiten der Seite aus den Redis-Läufen 2 und 4 (Zeitgeber der Aufzeichnung gedrosselt, nicht gewertet).

## Eigene Fehler bei der Prüfung

- In den ersten drei Shell-Befehlen stand der Pfad mit dem Namen des lokalen Benutzers im Klartext (Verstoß gegen die Regel
  aus CLAUDE.md; die Befehle stehen im Aktivitätslog). Danach nur noch relative Pfade und Variablen. Bitte beim Export schwärzen.
- Ein Befehl wurde vom Sperr-Hook abgelehnt, weil er den Namen der Secret-Datei enthielt; die Datei wurde nie gelesen.
- B16-1: Der fremde Dienst auf 8080 erhielt genau eine lesende Anfrage.

## Gesamturteil

**Zustimmung mit Auflagen.**

1. NP16-1 (B16-1): Start muss prüfen, wer auf dem Port antwortet, oder der Mangel steht als Grenze in der README.
2. NP16-6 (Rest B16-7): `env_file` vom Dashboard trennen oder in einem Checkout mit Secret-Datei nachmessen.
3. B16-10: Annahmen von B14/B15 einzeln unter „Annahmen“ führen oder den Sammelverweis ausdrücklich als Entscheidung festhalten.
4. Empfohlen: mindestens ein Test der Oberfläche für Störungsanzeige und Text-Ausgabe (M17 bis M20), NP16-2 an den Lead.
