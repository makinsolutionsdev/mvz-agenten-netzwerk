# STAND

Zentrale Aufgabenliste. Jeder Build-Agent aktualisiert **nur seinen eigenen Block**, bevor er
fertig meldet. Struktur und Entscheidungslog pflegt der Lead.

Status: `offen` · `läuft` · `in Prüfung` · `Nacharbeit` · `fertig` · `gestrichen`
Fertig heißt: ruff sauber, pytest grün im Mock-Modus, Block hier aktualisiert, Prüfer hat zugestimmt.

Aktuelle Phase: **alle Phasen abgeschlossen (2026-12-18).** Repo öffentlich unter https://github.com/makinsolutionsdev/mvz-agenten-netzwerk (E26).

## Schlussstand (Lead, 2026-12-18)

Die Statuszeilen aller Blöcke sind am 2026-12-18 nachgezogen: Spätere Prüfungen und Nachprüfungen standen bis dahin nur
in den Blöcken der Prüfer und in den Abnahmen, weil jeder Agent nur seinen eigenen Block ändert.

| Phase | Aufgaben | Prüfung | Stand |
|---|---|---|---|
| 0–1 Grundgerüst | T00–T15 | B01, B02, Nachprüfung (`docs/pruefung/phase1*/`) | fertig; Behebung der N-Befunde nicht erneut geprüft |
| 2 Breite | T20–T33 | B06, B09, B13, B16, Nachprüfung der Nacharbeit | fertig, Zustimmung mit Auflagen |
| 3 Fachbereiche | T40–T51 | B25, B26 (Ablehnung), B27, B28 | Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) |
| 4 Qualität und Steuerung | T60–T66 | B46, B47, Schlussprüfung nach drei Runden | fertig, Zustimmung |
| 5 Abgabe | T70–T72 | B37 | fertig, Zustimmung mit Auflagen; Auflagen erledigt oder als Grenze |

Definition of Done: 1, 2, 4, 5 erfüllt (im Mock); 3 teilweise, weil es **keinen einzigen echten API-Aufruf** gab
(README Abschnitt 11).

Bewusst offen:
- Live-Stichprobe und 12-h-Lauf mit echtem Modell (A03, A06, A09); braucht Key und Budget des Auftraggebers.
- Unabhängige Nachprüfung der Phase-3-Nacharbeit (E20) und erneute Prüfung der Behebung der N-Befunde aus Phase 1.
- B02-N6 und alle weiteren Grenzen: README Abschnitt 6 „Grenzen“.
- Die „Wünsche an den Lead“ in den Blöcken sind nicht einzeln abgehakt. Ein Teil ist in späteren Phasen umgesetzt
  (z. B. `make dauerlauf`); eine geprüfte Liste „erledigt/offen“ gibt es nicht.
  Nachweislich noch offen: neutraler Text in `mock_urteil` (`src/chaos/vorbedingung.py` nennt den Chaos-Test, T72).

Die folgenden Abschnitte „Übergabe“ sind historisch: Sie beschreiben den Stand zum jeweiligen Zeitpunkt.

## Übergabe (historisch, Stand 2026-12-17, nach Phase 1)

**Anweisung des Auftraggebers nach dem Bericht zu Phase 2 (2026-12-17), wörtlich:** „Ja und gib mir Bescheid wenn Phase 4 beginnt.“
Das „Ja“ beantwortet die Frage des Leads, ob vor Phase 3 erst die Nachprüfung der Nacharbeit durch die vier Prüfer laufen soll.
- Reihenfolge: (1) Nachprüfung der Nacharbeit aller vier Stränge durch unabhängige Prüfer, Befunde beheben, Suite beidseitig.
  (2) Phase 3 nach `docs/zerlegungsplan.md` (T40–T51). (3) Sobald Phase 4 beginnt: dem Auftraggeber Bescheid geben.
- Lesart des Leads (E18): Die Anweisung gibt Phase 3 frei, ohne dass der Plan noch einmal gezeigt wird. Für Phase 4 ist
  nur „Bescheid geben“ verlangt; der Lead schickt die Meldung zusammen mit dem Bericht zu Phase 3.
- Der Auftraggeber leert den Gesprächsverlauf zwischendurch. Dieser Abschnitt ist deshalb die einzige Übergabe: Wer neu
  einsteigt, liest hier, was läuft, und sieht unter `docs/pruefung/phase2/<prüfer>/nachpruefung.md` nach, welche
  Nachprüfung schon einen Bericht hat. Die Nachprüfer schreiben in eigenen Worktrees: zuerst dort nachsehen
  (`git worktree list`, Branches mit Commits nach `abd4756`), dann zusammenführen. Fehlt ein Bericht auch dort,
  wird diese Nachprüfung neu gestartet.
- Nachprüfung, Stand: **abgeschlossen** (2026-12-17). Vier Berichte unter `docs/pruefung/phase2/<prüfer>/nachpruefung.md`, Ergebnisse
  in den Blöcken T23, T26, T30, T33. Suite danach: `make test` → `1295 passed, 2 skipped, 7 xfailed`; `make test-int` →
  `1295 passed, 1 skipped, 7 xfailed, 1 xpassed` (xfailed: sechs offene NP09-Befunde und B02-N6; der achte Test, NP09-7,
  ist zeitabhängig und besteht gegen echtes Redis).
- Phase 3, Stand (2026-12-17): Vertrag `docs/vertraege-phase3.md` (mit Nachtrag in Abschnitt 5). **Alle acht Bau-Agenten
  (B17–B24, T40–T47) und `icd_suchen` sind fertig und auf `main` zusammengeführt.** 17 ältere Netz-, Watchdog- und
  Nachprüfungstests, die noch die Überweisung mit acht Schritten erwarteten, hat der Lead angepasst (`5be9593`, kein
  Produktivcode). Suite danach: `make test` → `2362 passed, 3 skipped, 7 xfailed`; `make test-int` →
  `2362 passed, 2 skipped, 7 xfailed, 1 xpassed`; `runner --check` → `OK: 40 Agenten, 4 Playbooks`.
  Noch Stub: die sechs Kritiker, `orchestrator`, `eval-runner` (Phase 4).
  **Prüfung (2026-12-17), alle vier Berichte auf `main` unter `docs/pruefung/phase3/<prüfer>/bericht.md`:**
  B25 Eingang/Datenschutz: Zustimmung mit Auflagen (2 hoch: Scanner verfehlt 34 von 70 PII in freien Texten, schwärzt Fachinhalt).
  B26 Überweisung/Arztbrief: **Ablehnung** (5 hoch; Generator-Fälle je 400 ohne Abweichung). B27 Abrechnung: Zustimmung mit
  Auflagen (2 hoch). B28 Regel-Audit: Zustimmung mit Auflagen (1 hoch; harte Regeln 1–6, 8, 10, 11 eingehalten).
  Vom Lead im Kern behoben: B26-7, B26-8 (`89bad6a`), Hinweise B25 zu `render_case_data` und Stub (`237aead`);
  Suite danach `make test` → `2366 passed, 3 skipped, 7 xfailed`, `make test-int` → `2366 passed, 2 skipped, 7 xfailed, 1 xpassed`.
  **Nacharbeit abgeschlossen und zusammengeführt (2026-12-17):** B29 Überweisung (`6ae1836`), B30 Arztbrief + B28-1
  (`91af579`), B31 Eingang/Datenschutz + B28-2 + B27-10 (`bff05ca`), B32 Abrechnung + B28-3/-7/-8 (`05602d3`, Playbook
  `abrechnung_quartal` Version 2), B33 Überweisung liest `felder_geschwaerzt` (`21e41b2`). Vertrag: Abschnitt 6 (`40b2a51`).
  Einzelheiten je Befund in den Absätzen „Nacharbeit …“ der Blöcke T40–T47.
  **Endstand Phase 3 auf `main` (`21e41b2`):** `make test` → `2867 passed, 3 skipped, 7 xfailed`, ruff sauber;
  `make test-int` → `2867 passed, 2 skipped, 7 xfailed, 1 xpassed`; `runner --check` → `OK: 40 Agenten, 4 Playbooks`.
  **Prüfertests nach der Nacharbeit (vom Lead auf `main` gemessen, Befehle in `docs/pruefung/phase3/<prüfer>/README.md`):**
  B25 `17 failed, 483 passed` (vorher 200 rot; gemessen vor B33); B26 `1 failed, 182 passed` (vorher 68; der eine ist durch
  die Versandregel B26-1 überholt); B27 `8 failed, 247 passed` (vorher 86; nur mit einer Weiterleitungsdatei
  `_hilfen_b23.py` in der Container-Kopie, weil zwei Prüfertests die entfallene Datei importieren; 6 überholt, offen
  B27-7 Teil und B27-13); B28 `37 failed, 532 passed` (vorher 41; gemessen vor B33; überwiegend B28-4/-5, dazu
  B28-6, B28-11 und `test_r11…[abr-quartals-aggregator]`, weil die statische Prüfung dem Import von `_hilfen.py` folgt).
  **Die Nacharbeit ist nicht unabhängig nachgeprüft.** Die Bau-Agenten kannten die Korpora der Prüfer; unabhängig ist
  nur der blind geschriebene Korpus `tests/datenschutz/korpus_fremd_b31.py` (38/40 PII geschwärzt, Fehlalarm 2/40,
  Injection gemeldet 15/20; Zahlen laut B31, vom Lead nicht nachgemessen). Fünf Injection-Merkmale der Überweisung (B33)
  entstanden in Kenntnis der Prüfersätze.
  **Live-Nachweis nach der Nacharbeit** (`CASES_PER_HOUR=1800 DASHBOARD_PORT=8081 make mock`, Volume mit Altdaten, danach
  `make down`): 11 Dienste healthy, 40 Agenten (8 Stubs), 153 neue Fälle in 320 s, kein Rückstau, 0 Dead Letter,
  0 doppelte Schritte, 0 Tracebacks; 50 Termine abgeschlossen, 26 Arztbriefe und 51 Abrechnungen warten auf Freigabe,
  9 Überweisungen in Rückfrage, 17 warten nach dem Mock-Versand auf den Befund. Aus dem früheren Lauf sind 29
  Überweisungen nach Befundrücklauf abgeschlossen (damit erstmals live gesehen); 33 alte Abrechnungen wurden eskaliert,
  weil das Playbook auf Version 2 wechselte (Verhalten der Engine bei geändertem Playbook). Nicht live gesehen: Fristenwächter.
  **Als Nächstes: Phase 4** (Kritiker, Orchestrator, Eval, Chaos, README) nach `docs/zerlegungsplan.md`. Der Bericht zu
  Phase 3 mit der Meldung „Phase 4 beginnt“ ist am 2026-12-17 an den Auftraggeber gegangen. Auf die Frage des Leads, ob
  Phase 4 nach dem Leeren des Verlaufs mit diesem Umfang starten soll, antwortete er wörtlich: „Ja kann ich leeren? Hast
  du alles gespeichert?“ Lesart des Leads (E20): Phase 4 ist freigegeben; unabhängige Nachprüfung der Nacharbeit und
  Live-Stichprobe mit echtem Modell nur, wenn der Auftraggeber sie ausdrücklich vorzieht. Wer neu einsteigt, fragt im
  Zweifel einmal nach und beginnt dann mit dem Plan für Phase 4. Offen für Phase 4: einheitliche Injection-Erkennung und Form von
  `belege`/`verworfen` (B28-4, B28-5; `muster.py` kennt die fünf Merkmale aus B33 nicht), `alter_geschlecht_pruefen` in
  `brief-icd-vorschlag` (B28-6), Sättigung (L3-1), Eingang für die Antwort auf eine Rückfrage, `on_fail` für
  `ds-policy-pruefer`, Abrechnung liest strukturierte Felder nur über geprüfte Kennungen (kein `felder_geschwaerzt` nötig),
  `brief-freigabe-queue` liest `kopfdaten` roh, Prüfertests B28 als Dauerwächter, unabhängige Nachprüfung der Nacharbeit.
  Erster Live-Nachweis im Mock, vor der Nacharbeit (2026-12-17, `CASES_PER_HOUR=3600 DASHBOARD_PORT=8081 make mock`, Volume mit Altdaten, danach
  `make down`): 11 Dienste healthy, 40 Agenten mit Lebenszeichen (8 Stubs), 302 neue Fälle in 352 s, 0 Dead Letter,
  0 doppelte Schritte, 0 Tracebacks. Termine schließen ab (65), Arztbriefe und Abrechnungen warten auf Freigabe (33/78),
  12 Überweisungen in Rückfrage (`ueb-vollstaendigkeit` fail), 4 Arztbriefe eskaliert durch `brief-plausi`
  (2 × `geschlecht_anrede`, 2 × `doppelte_dosis`). **Befund des Leads (L3-1): Bei 3600 Fällen/h ist das Netz gesättigt.**
  Die Modellaufrufe liegen an der Kern-Grenze (5,06/s über den Lauf), vor `0:intake-klassifizierer` standen nach
  368 s 81 Fälle, Tendenz steigend; aus diesem Lauf geschätzt trägt das Netz etwa 8 Aufrufe je Fall, also rund 2200 Fälle/h.
  Der 1-h-Lauf (T71) braucht eine passende Rate oder die Einspeisung muss am Rückstau stärker bremsen. Nicht live gesehen:
  Abschluss einer Überweisung nach Befundrücklauf (28 warteten, keiner fällig in 6 min) und der Fristenwächter.
  Alle Messungen der Bau-Agenten (Trefferquoten 100 %) messen den Mock gegen den Mock-Generator, nicht ein Modell.
  Vorgaben aus der Nachprüfung: `icd_suchen` nach T30 (Wortmengen), Alter aus `quartal` (NP13-8).
  Entscheidung des Leads (E19): `abrechnung_quartal` und `arztbrief_standard` enden mit `human_review: true`.

**Endstand Phase 2 (2026-12-17):**
- `make test` → `837 passed, 2 skipped`, ruff sauber · `make test-int` → `837 passed, 1 skipped, 1 xfailed` (xfail = B02-N6).
- Live-Nachweis nach der letzten Kernänderung (`CASES_PER_HOUR=3600 DASHBOARD_PORT=8081 make mock`, Volume mit Altdaten): 11 Dienste healthy, 40/40 Agenten, 60 neue Fälle in 60 s, `kill` ueb-parser → `agent.stale`/`agent.restarted` nach 12 s, `crash` eingang → RestartCount 1, 200 abgeschlossene Überweisungen mit je genau 8 Schritten, 0 doppelte Schritte, 0 Dead Letter, 0 Tracebacks, Abgleich „ok“ (Verfahren `log-plus-reserviert`). Danach `make down`.
- Offen: B02-N6/B09-2 (verwaiste Reservierung), B13-1 (bis `icd_suchen`, E17), B13-6 (Rate über 10800/h), B09-15 (Teilfälle), B16-7, T62. Nachprüfung der Nacharbeit aller vier Stränge steht aus. Live-Modus mit echtem Modell ist ungeprüft (kein API-Key verwendet).


Wer hier neu einsteigt, liest zuerst `CLAUDE.md`, dann diesen Abschnitt.

**Wo wir stehen:** Phase 0 und 1 sind gebaut, geprüft, nachgearbeitet und nachgeprüft. Phase 2 ist seit
2026-12-17 freigegeben und in Arbeit; Stand je Aufgabe in den Blöcken T20–T33. Abgabe ist am 2026-12-18.

**Feste Absprachen mit dem Auftraggeber:**
- Vor jeder Phase Plan zeigen und auf Freigabe warten; nach jeder Phase kurzer Bericht: was fertig ist, was
  schiefging, was korrigiert wurde.
- Vor jedem Phasenbericht `make sessions`, Leak-Suche, Commit (E15).
- Commits lokal mit Platzhalter-Autor „Lead (B00)“; kein Push ohne ausdrückliche Anweisung.
- Antworten auf Deutsch.

**In die README unter „Grenzen“ (gesammelt):** per `docker compose kill` beendeter Container bleibt aus
(B01-3); Budget kann um einen Aufruf überzogen werden (B02-N5); Reservierung nach hartem Abbruch (B02-N6);
EBM/ICD sind erfundene, vereinfachte Beispiele (A05); Diktate haben bis Phase 3 kein Playbook. Aus Phase 2 dazu: Rate über 10800/h wird
still unterschritten und im laufenden Netz schon bei 10800/h nicht erreicht (B13-6, NP13-3); Budget kann um eine
Obergrenze überzogen werden, verwaiste Reservierungen fallen zur sicheren Seite aus (B09-2, NP09-2); Absturz eines
Gruppenprozesses erscheint nicht als Meldung (NP16-2); Lücken im Audit nur teilweise erkannt (B09-15); Oberfläche ohne
automatische Tests; Wissensbasis nur über die Lookup-Tools threadfest (NP06-1). Aus Phase 3 dazu: PII-Erkennung ist Mustersuche
(Namen ohne Anrede, Rolle oder Etikett werden nicht erkannt); Injection-Erkennung ist Wortsuche (umschriebene Bitten
werden nicht erkannt, das Ergebnis ändern sie nicht über den Code-Pfad); Frist für den Befundrücklauf fest 14 Tage;
Überweisung ohne Befund endet nach Fristablauf „abgeschlossen“ (B26-19); Antwort auf eine Rückfrage hat keinen Eingang;
umschriebene Fachrichtung über eine Wortliste im Code; Modelltexte der Abrechnung über eine Wortliste geprüft;
Quartalssummen zählen vor der Freigabe, abgelehnte Fälle bleiben enthalten (B27-7); Altersgrenze 120, 500 Zeilen,
100 Ziffern je Fall ohne fachlichen Beleg; Netz trägt im Mock etwa 2200 Fälle/h (L3-1); Trefferquoten messen Mock gegen Mock-Generator.

**Vom Auftraggeber noch gebraucht:** API-Key in der Secret-Datei und ein kleines Budget für eine
Live-Stichprobe. Bisher gab es keinen einzigen echten API-Aufruf (A03, A06).

**Handgriffe, die Zeit sparen:**
- Vor „getestet“ immer beides: `make test` und `make test-int` (F14).
- Fremde Tests per tar-Pipe in den Container und mit Zeitgrenze starten (`docs/pruefung/README.md`, F13, F15).
- Der Sperr-Hook lehnt jeden Shell-Befehl ab, der den Namen der Secret-Datei enthält; solche Dateien über
  Write/Edit anlegen. Namen nie im Klartext in Befehle tippen (F17).
- Live-Nachweis: `CASES_PER_HOUR=3600 make mock`, Befehle `kill`/`crash` als JSON in die Redis-Liste
  `control:<gruppe>`, Zustand mit `docker compose exec engine python -m src.core.health status`, danach `make down`.

---

## Phase 0 – Vorbereitung

### T00 Planungsdokumente
- Besitzer: B00 · Ordner: `docs`, `STAND.md` · Abhängig von: – · Status: erledigt (vom Auftraggeber freigegeben am 2026-12-17)
- Akzeptanz: Zerlegungsplan, STAND.md und Build-Agenten-Tabelle liegen vor und sind freigegeben.

### T01 Arbeitsrahmen
- Besitzer: B00 · Ordner: Wurzel, `.claude`, `scripts` · Abhängig von: T00 · Status: erledigt
- Akzeptanz: Git-Repo lokal angelegt; `CLAUDE.md` (Regeln liegen seit 2026-12-17 vor, Konventionen und Befehle fehlen noch); `.gitignore` mit `.env`; `.env.example`;
  `.claude/settings.json` mit `cleanupPeriodDays: 365` und Hooks (PreToolUse-Sperre, ruff nach
  Edit/Write, Aktivitätslog nach `docs/dev-activity.jsonl`); `scripts/export_sessions.py` mit
  Schwärzung; `docs/fehlerprotokoll.md`. Hook-Sperre nachweislich getestet (.env-Zugriff wird abgelehnt).
- Nachweis: `tests/test_hooks.py` (25 Fälle, in `make test` enthalten); Sperre hat in der Session mehrfach echte Befehle des Leads blockiert (Fehlerprotokoll F04, F07); Export geprüft mit `python3 scripts/export_sessions.py --out <Testordner>` und Suche nach Benutzername, E-Mail, Keys (0 Treffer).

## Phase 1 – Grundgerüst (Lead, sequenziell)

### T10 Gerüst und Werkzeuge
- Besitzer: B00 · Ordner: Wurzel · Abhängig von: T01 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: `pyproject.toml`, Makefile mit allen 7 Zielen, Dockerfile, Compose mit Redis,
  Healthchecks, `restart: unless-stopped`; `make test` läuft im Container.
- Nachweis: `make test` (ruff + pytest im Container, Python 3.12); `docker compose up -d --build`: 10 Dienste `healthy`. `make chaos` und `make eval` sind bewusst Platzhalter mit Fehlermeldung bis Phase 4.

### T11 Nachrichten, Bus, Speicher, Uhr
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T10 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: Pydantic-Nachrichten mit Pflichtfeldern; Streams mit Consumer Groups, XACK nach
  Validierung, XAUTOCLAIM; SQLite mit allen 9 Tabellen; Uhr mit `TIME_FACTOR`; Tests dazu.
- Nachweis: `tests/test_bus_store.py`; Suite zusätzlich gegen echtes Redis: `make test-int` (115 bestanden, Stand nach Nacharbeit).

### T12 Agenten-Basisklasse
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T11 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: Ablauf lesen → Heartbeat → Idempotenz → bearbeiten → validieren → speichern →
  Ereignis → ack; Retry mit Backoff und Jitter (max. 3), danach Dead-Letter mit Grund;
  sauberes Herunterfahren; Tests für Dublette, Absturz vor ack, Dead-Letter.
- Nachweis: `tests/test_agent.py` (Dublette, Wiederholung, Dead Letter, Absturz vor ack, Absturz nach Speichern, Drosselung, Zurückstellen).

### T13 llm.call mit Mock
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T11 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: einziger SDK-Import im Projekt; Kosten- und Rate-Abfrage; Prompt Caching;
  Ausgabe per Tool-Schema, Pydantic-validiert; vollständiges Logging nach `llm_calls`;
  Circuit Breaker pro Modell; `LLM_MODE=mock` deterministisch; kein temperature/top_p/top_k (Test).
- Nachweis: `tests/test_llm.py`, `tests/test_regeln.py`. Live-Pfad nur gegen eine Attrappe getestet, NICHT gegen die echte API (kein Key vorhanden) – siehe A03.

### T14 Playbook-Engine und Registry
- Besitzer: B00 · Ordner: `src/core`, `playbooks/schema.json`, `src/agents/registry.yaml` · Abhängig von: T12 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: Schema; Startvalidierung gegen Schema und Registry (Fehler verhindert Start, Test);
  Zustandsmaschine in SQLite; on_fail/on_reject/on_timeout; Registry mit allen 40 Zeilen;
  40 lauffähige Stubs.
- Nachweis: `tests/test_playbook.py`, `tests/test_netzwerk.py`. 38 von 40 Agenten laufen als Stub (gekennzeichnet); echte Grundformen: watchdog, gen-ueberweisung-diktat.

### T15 Watchdog-Grundform und Abnahme Phase 1
- Besitzer: B00 · Ordner: `src/core`, `src/agents/betrieb` · Abhängig von: T13, T14 · Status: fertig · geprüft von B01/B02 (`docs/pruefung/phase1/`), nachgeprüft (`docs/pruefung/phase1-nach/`); die Behebung der Nachprüfungsbefunde B01-N/B02-N ist nicht erneut unabhängig geprüft, ihre Tests laufen in der Suite (`tests/nachpruefung/`)
- Akzeptanz: EIN Überweisungsfall läuft im Mock Ende-zu-Ende über sein Playbook; ein beendeter
  Agent wird neu gestartet, seine Nachricht geht nicht verloren (automatisierter Test).
- Nachweis: `tests/test_netzwerk.py::test_ueberweisung_laeuft_ende_zu_ende` und `::test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren`. Zusätzlich von Hand im laufenden Compose-Netz: Agent per `kill` beendet → Watchdog-Neustart nach 8,1 s; Prozess per `crash` beendet → Docker-Neustart; danach 54 abgeschlossene Fälle mit je genau 8 Schritten, 0 Dead Letter (`python -m src.core.health status`). Nach der Nacharbeit zweimal wiederholt (2026-12-17, `CASES_PER_HOUR=3600 make mock`), zweiter Lauf: 10 von 10 Diensten gesund, 40 Lebenszeichen; Watchdog nach `kill` zurück nach 16,7 s, `ueb-parser` nach 7,6 s; Prozess `eingang` nach `crash` von Docker neu gestartet (RestartCount 0 → 1 laut `docker inspect`); 31 Fälle abgeschlossen mit je genau 8 Schritten, 0 doppelte Schritte, 0 Fälle ohne Zustand, 0 Dead Letter, kein Traceback in den Logs.

### T16 Prüfung Kern
- Besitzer: B01 · Ordner: nur lesend · Abhängig von: T12 · Status: fertig · Prüfung und Nachprüfung erledigt (`docs/pruefung/phase1/b01/`, `phase1-nach/b01/`); Behebung der N-Befunde nicht erneut unabhängig geprüft
- Akzeptanz: Befundliste zu Bus, Basisklasse, Idempotenz, DLQ; Versuch, Verlust oder Dublette zu erzeugen.
- Ergebnis: 14 Befunde, 2 zugesagte Garantien per Test widerlegt (B01-1 Nachrichtenverlust, B01-5 grundloser Dead Letter). Gehalten haben: Idempotenz je (Fall, Schritt), Absturz vor ack, Absturz nach Speichern, Dead Letter nach 3 Versuchen, Live-Lauf mit 141 Fällen ohne Verlust.
- Regressionstests: `tests/test_haertung.py` (Testname trägt die Befundnummer).

| Nr. | Befund | Stand |
|---|---|---|
| B01-1 | `release_due`: erneut zurückgestellte Nachricht ging beim Aufräumen verloren | behoben (eindeutige Einträge), Test |
| B01-2 | Gezielt getöteter Watchdog wurde nie wieder gestartet | behoben (Supervisor startet ihn nach Frist neu), Test + live: zurück nach 16,4 s |
| B01-3 | `docker compose kill -s SIGKILL` wird von `unless-stopped` nicht neu gestartet; Watchdog stapelte Befehle | teilweise: Watchdog stapelt nicht mehr und meldet `ops.alert` „prozess-ausgefallen“. **Offen:** Der Container selbst bleibt nach einem Kill über Docker aus (Docker-Verhalten); Abstürze von innen startet Docker neu |
| B01-4 | `up --build` scheiterte, weil 9 Dienste dasselbe Image parallel bauten | behoben (nur `engine` baut), live geprüft mit `make mock` |
| B01-5 | Zustellzähler stieg bei jedem Neustart während Drosselung → Dead Letter ohne Fehler | behoben, Test |
| B01-6 | Zweites Replikat übernahm laufende Nachricht nach 15 s; verlorenes Speicher-Rennen meldete eigenes statt gespeichertes Ergebnis | behoben (Übernahme erst nach Timeout × Versuche + 60 s; gespeichertes Ergebnis zählt), Test |
| B01-7 | Übernahme liegengebliebener Nachrichten nur bei mehr als einem Replikat | behoben, Test |
| B01-8 | Fehler in `tick()` beendete den Agenten; Neustarts ohne Abstand und ohne Meldung | behoben (Fehler gefangen und gezählt; Watchdog mit wachsendem Abstand und `ops.alert` ab 3 Neustarts in 5 min), Test für `tick()`. **Ungeprüft:** Abstand und Alarm des Watchdogs haben noch keinen eigenen Test → Auftrag an B08 (T25) |
| B01-9 | Lebenszeichen lief weiter, während `handle` hing | behoben im Kern (Heartbeat trägt `busy_since`, Watchdog startet Hänger neu), Test für das Feld. **Ungeprüft:** Hänger-Neustart Ende-zu-Ende → T25. Healthcheck prüft weiterhin nur die Supervisor-Schleife |
| B01-10 | Fall gespeichert, Ereignis nie gesendet (Absturz dazwischen) → Fall verwaist | behoben (Engine holt Fälle ohne Zustand nach 30 s nach), Test |
| B01-11 | Agenten-Streams wuchsen unbegrenzt | behoben für Agenten-Streams (Löschen nach ack; live: Länge 0). **Offen:** `stream:events` wird nicht gekürzt (957 Einträge nach 2 min bei hoher Last) → mit Dashboard/Audit in Phase 2 klären, wer nachlesen muss |
| B01-12 | SQLite `busy_timeout` länger als die Frist für Lebenszeichen | behoben (5 s) |
| B01-13 | Ein defektes Agentenmodul riss die ganze Gruppe mit | behoben (Agent wird als „ausgefallen“ geführt), Test |
| B01-14 | Generator: Zähler und Zufallsfolge beginnen nach Neustart von vorn | behoben in der Generator-Basis (Zähler in Redis, Zufall je Seed/Name/Index), Tests `tests/fallstrom/test_takt.py`; Prüfung durch B13 |

**Nachprüfung durch B01 (2026-12-17, Bericht und Tests: `docs/pruefung/phase1-nach/b01/`).** Die Behebung von
B01-1 bis B01-13 hält (22 Tests grün), dazu 6 neue Befunde, alle Folgefehler der Behebung. Der Lead hat sie
behoben; die 28 Prüfertests laufen seitdem als Regressionstests in der Suite (`tests/nachpruefung/test_b01_nach.py`,
28 bestanden). Die Behebung selbst ist noch nicht unabhängig nachgeprüft.

| Nr. | Schwere | Befund | Stand |
|---|---|---|---|
| B01-N1 | mittel | Eintrag im alten Format in `bus:delayed` ließ jeden Takt der Engine scheitern (keine Fristen, kein Lebenszeichen) | behoben: Altformat wird gelesen, Unlesbares nach `bus:delayed:unlesbar` gelegt, Takt fängt Fehler der Freigabe ab |
| B01-N2 | mittel | In `tick()` hängender Watchdog wurde nicht neu gestartet (`busy_since` nur bei Nachrichten gesetzt) | behoben: auch der Takt setzt `busy_since` |
| B01-N3 | niedrig | Drosselung länger als die Übernahmefrist → zweites Replikat übernimmt, doppelter Modellaufruf | behoben: wartender Agent hält seine Nachricht (`Bus.touch`) |
| B01-N4 | mittel | Supervisor wartete ohne Frist auf einen Agenten, der den Abbruch schluckt; ganze Gruppe stand | behoben: Frist 1 s (`cancel_grace_s`), Task wird aufgegeben. Folge: Die aufgegebene Task kann noch zu Ende laufen, doppelte Arbeit fängt die Idempotenz ab |
| B01-N5 | niedrig | Nachholen verwaister Fälle veröffentlichte bei jedem Takt ein weiteres `case.created` | behoben: höchstens einmal je 60 s und Fall |
| B01-N6 | niedrig | Gescheiterter Neustart wurde als `agent.restarted` gemeldet | behoben: stattdessen `ops.alert` „neustart-gescheitert“ |

### T17 Prüfung Ablauf
- Besitzer: B02 · Ordner: nur lesend · Abhängig von: T13, T14 · Status: fertig · Prüfung und Nachprüfung erledigt (`docs/pruefung/phase1/b02/`, `phase1-nach/b02/`); Behebung der N-Befunde nicht erneut unabhängig geprüft; **B02-N6 offen** (README „Grenzen“)
- Akzeptanz: Befundliste zu Schema, Engine, `llm.call`.
- Ergebnis: 24 Befunde. Gegenprobe mit den 24 Originaltests des Prüfers nach der Behebung: 14 bestehen, 9 schlagen fehl, 1 hängt (Zahl von B02 korrigiert, siehe unten). Durchsicht der 10 durch B00 (nicht unabhängig, daher Nachprüfung nötig): In allen 10 Fällen prüft der Test die alte Form, nicht die Eigenschaft – z. B. erwartet er ein Tag `</fall_daten>`, das es wegen der Zufallskennung nicht mehr gibt, oder dass ein ungültiges Playbook geladen wird, das jetzt beim Start abgelehnt wird. Der hängende Test ruft die Fristenprüfung innerhalb der neuen Sperre auf (im Betrieb läuft sie in einer eigenen Task und wartet).

| Nr. | Befund | Stand |
|---|---|---|
| B02-1 | Absturz nach „angelegt“ ließ den Fall für immer liegen | behoben, Test |
| B02-2 | Zustand wurde vor Freigabe-Eintrag und Ereignis geschrieben | behoben (Wirkung vor Zustand), Test |
| B02-3 | Ausdrücke konnten zur Laufzeit abstürzen | behoben, Test |
| B02-4 | Ein nicht verarbeitbares Ereignis hielt die Engine in einer Schleife an; Playbook-Version nie geprüft | behoben (Fall wird eskaliert, Ereignis bestätigt; geändertes Playbook → Eskalation), Tests |
| B02-5 | Fehlendes Playbook verschluckte Ereignisse still | behoben (Eskalation; `abbrechen` geht ohne Playbook), Tests |
| B02-6 | Token-Bucket begrenzte gleichzeitige Aufrufe nicht | behoben, Test |
| B02-7 | Tagesbudget ließ sich gleichzeitig überziehen | behoben (Reservieren vor dem Aufruf, Abrechnen danach), Test mit 100 gleichzeitigen Aufrufen |
| B02-8 | Striktes Schema verlor Felder mit Namen wie `title`/`format` | behoben; freie dict-Felder und Tupel werden abgelehnt, Test |
| B02-9 | Frist und rechtzeitiges Ergebnis konnten sich überholen | behoben (eine Sperre, Zustand darunter neu gelesen), Test |
| B02-10 | Aufträge beendeter Fälle wurden noch ausgeführt | behoben an zwei Stellen (Engine verwirft Zurückgestellte, Agent prüft vor der Arbeit), Tests |
| B02-11 | `wiederholen` führte einen gespeicherten Schritt nie neu aus | behoben (neue Schritt-Kennung `…#n`, altes Ergebnis bleibt nachvollziehbar), Test |
| B02-12 | Behandler-Aufträge hatten keine Frist | behoben (1 simulierter Tag, dann Eskalation), Test |
| B02-13 | Freigabe schloss jeden wartenden Fall ab und übersprang Schritte | behoben (Freigabe einer Eskalation setzt beim nächsten Schritt fort), Test |
| B02-14 | Abgebrochener Aufruf wurde als „ok“ geloggt | behoben, Test |
| B02-15 | Circuit Breaker ohne Halb-offen; 401/403/404 nicht gezählt | behoben, Test für Halb-offen. **Ungeprüft:** Zählung von 401/403/404 hat keinen eigenen Test |
| B02-16 | SDK wiederholte und wartete nach eigenen Vorgaben | behoben (`max_retries=0`, eigenes Zeitlimit), Test |
| B02-17 | Thinking zählt in `max_tokens` | Vorgabe auf 16000 erhöht. **Ungeprüft** gegen die echte API (siehe A06) |
| B02-18 | Mehrere passende Playbooks blieben unbemerkt | gleicher Auslöser → Startfehler; Überschneidung → erstes Playbook + `ops.alert`, Tests. Überschneidungen sind statisch nicht erkennbar |
| B02-19 | `timeout: 0s` wurde akzeptiert | behoben, Test |
| B02-20 | Tag-ähnliche Varianten konnten den Datenblock scheinbar schließen | behoben (Zufallskennung je Aufruf im Tag), Test. Unicode-Verwechslungszeichen werden nicht eigens entschärft; Schutz ist die Kennung |
| B02-21 | `nan` als Budget, unlesbarer Zähler, Verzögerung 0 | behoben (fail-closed), Test. **Offen:** kein Abgleich des Zählers aus `llm_calls` nach Redis-Verlust (siehe A07) |
| B02-22 | Zwei widersprüchliche Ergebnis-Aufrufe: der erste gewann still | behoben (beide abgelehnt, eine Nachfrage), Test |
| B02-23 | Mock-Modellnamen sahen wie echte IDs aus | behoben (neutrale Namen) |
| B02-24 | Preisstufe über 100K Prompt-Tokens fehlte | behoben |

**Nachprüfung durch B02 (2026-12-17, Bericht und Tests: `docs/pruefung/phase1-nach/b02/`).** Korrektur der Zahl
oben: Die Gegenprobe ergibt 15 bestanden, 8 rot, 1 hängt (nicht 14/9/1). B02 hat die 9 Tests gegen die heutige
Form neu formuliert (27 Fälle) und 72 Stichproben ergänzt: alle grün. Dazu 9 neue Befunde (14 rote Tests, mit
echtem Redis 15). Nach der Behebung durch den Lead: `1 failed, 112 passed, 1 skipped` mit dem Befehl aus dem
README des Prüfers. Der eine rote Test (`test_a6_*`) ersetzt `Limits.reserve` durch eine Attrappe ohne den
neuen Parameter `key` und scheitert daran (TypeError), nicht an der geprüften Eigenschaft; übersprungen ist N6
(braucht echtes Redis). Die Tests der neuen Befunde laufen in der Suite (`tests/nachpruefung/test_b02_nach_befunde.py`).
Die Behebung ist noch nicht unabhängig nachgeprüft.

| Nr. | Schwere | Befund | Stand |
|---|---|---|---|
| B02-N1 | hoch | Freigabe-Queue: ein Eintrag je Fall für immer; spätere Freigabe oder Eskalation erzeugte keinen neuen | behoben: mehrere Einträge je Fall, höchstens ein offener (Teilindex), Migration alter Datenbanken; die Engine schließt den offenen Eintrag bei der Entscheidung. **Folge fürs Dashboard:** Abfrage „Eintrag zum Fall“ muss den neuesten nehmen → Auftrag an B14 |
| B02-N2 | hoch | „freigegeben“ auf eine Engine-Eskalation schloss den Fall ohne Restschritte ab oder verdeckte eine Kritiker-Ablehnung | behoben: ohne Playbook bleibt der Fall eskaliert (nur Abbruch möglich); nie angelaufener Fall startet; bei geändertem Playbook läuft der aktuelle Schritt unter der neuen Version neu; der Anlass nennt Ausgang und Notiz des Schritts |
| B02-N3 | hoch | Vorübergehender Redis-Fehler: Ereignis bestätigt, Fall hing für immer | behoben: bis zu 4 Versuche, danach bleibt das Ereignis unbestätigt und die Engine endet (Docker startet sie neu, Ereignis wird erneut zugestellt) |
| B02-N4 | hoch | Negativer Budgetzähler nach Tageswechsel oder Zählerverlust → LLM-Stopp für den Tag | behoben: Abrechnung auf dem Tag der Reservierung (auch B07-K1), Zähler wird nie negativ |
| B02-N5 | mittel | Reservierung in Höhe von `max_tokens`: Stopp bei rund 94 %, kleine Budgets unbenutzbar | behoben mit Preis: Ein einzelner Aufruf darf laufen, solange das Budget nicht erreicht und keine Reservierung offen ist. **Das Tagesbudget kann dadurch um höchstens die Obergrenze eines Aufrufs überzogen werden** → README „Grenzen“ |
| B02-N6 | mittel | Reservierung überlebt einen hart beendeten Prozess (0,32 USD je Absturz bis zum Tageswechsel) | **offen.** Bräuchte Reservierungen mit Ablaufzeit; der Zähler wird dadurch zu hoch, nie zu niedrig (fail-closed). Der Abgleich des Kosten-Wächters aus `llm_calls` (T24) macht die Abweichung sichtbar |
| B02-N7 | mittel | Mock nahm Ausgabemodelle an, die der Live-Pfad ablehnt | behoben: `strict_schema` läuft in beiden Pfaden vor dem Aufruf |
| B02-N8 | mittel | Unlesbarer Eintrag in `bus:delayed` legte Fristen und Lebenszeichen lahm | behoben, wie B01-N1 |
| B02-N9 | niedrig | Halb offener Breaker: Probeaufruf mit ungültiger Ausgabe sperrte 30 s | behoben: ungültige Ausgabe gilt als Antwort der API (Breaker schließt); Probeplatz wird in jedem Fall zurückgegeben (auch B07-K2) |

Nicht behoben, von B02 angemerkt: `wiederholen` des Orchestrators hat keine Obergrenze (gehört zu T62).

## Phase 2 – Breite (parallel)

### T20 Wissensbasis: Datenmodell und Beispielauszüge
- Besitzer: B03 · Ordner: `src/knowledge/schema*`, `data/knowledge` · Abhängig von: T15 · Status: fertig · geprüft von B06 (T23), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: Tabellen für EBM, ICD, Fachrichtungen, Standorte, Überweisungsregeln; alle Inhalte selbst formuliert und als Beispiel gekennzeichnet.
- Dateien: `src/knowledge/schema.py`, `data/knowledge/<tabelle>.json` (9 Dateien), `tests/knowledge/test_schema.py`.
- Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
  → `All checks passed!` · `52 files already formatted` · `152 passed in 7.82s` (Ausgangsstand 115, davon 37 neu in `tests/knowledge/test_schema.py`).
- Mengen (gezählt über `schema.connect()` im Test-Container): meta 4 · fachrichtung 8 · standort 4 · standort_fachrichtung 17 ·
  ebm 39 (4 fachübergreifend; 11 mit Altersbezug, 6 mit Geschlechtsbezug, 16 mit Diagnosepflicht, 27 mit `max_pro_quartal`) ·
  ebm_ausschluss 11 · ebm_diagnose 35 · icd 55 (9 mit Geschlechts-, 5 mit Altersbezug) · ueberweisungsregel 8.
- Läuft (durch Tests belegt): DDL wörtlich nach Vertrag 1.1; `build(conn)` lädt alle neun Dateien und überspringt `_hinweis`;
  `meta.kennzeichnung` gleich `schema.KENNZEICHNUNG`; Fremdschlüssel, CHECK, UNIQUE und NOT NULL führen zu
  `WissensbasisFehler` (Unterklasse von `ValueError`) mit Datei, Zeilennummer und Ursache; `connect()` gecacht, `sqlite3.Row`,
  `foreign_keys=ON`, `query_only=ON` (INSERT/UPDATE/DELETE/DROP/CREATE scheitern), aus einem zweiten Thread lesbar;
  jede Diagnosepflicht-Ziffer hat ein Präfix, jedes Präfix trifft einen ICD-Code, Ausschlusspaare sortiert.
- Läuft nicht: nichts bekannt.
- Ungeprüft: gleichzeitige Lesezugriffe vieler Threads auf die eine geteilte Verbindung (nur ein einzelner Fremd-Thread getestet);
  Zusammenspiel mit den Lookup-Tools von B04 (parallel gebaut, erst nach dem Zusammenführen prüfbar); Lauf im gebauten Image
  ohne eingehängtes Arbeitsverzeichnis (`data/knowledge` steht nicht in `.dockerignore`, das Image muss aber neu gebaut werden).
- Über den Vertrag hinaus prüft `build` Inhaltsregeln, die die DDL nicht ausdrückt (Region, Geschlecht `w`/`m`, `min_alter` ≤
  `max_alter`, fünfstellige Ziffer, Diagnosepflicht ↔ `ebm_diagnose`, Präfix trifft ICD, Pflichtfelder aus der erlaubten Menge,
  jede Fachrichtung mit Regel und Standort). `pflichtfelder` steht in der JSON-Datei als Liste und wird als JSON-Text gespeichert.
  Zusätzliche Meta-Zeilen: `schema_version`, `ebm_hinweis`, `icd_hinweis`.
- Annahmen (B03, zu A05):
  - EBM: Ziffern (Bereich 9xxxx), Bezeichnungen, Punktwerte, Altersgrenzen, Geschlechtsbezüge, Ausschlüsse, Diagnosepflichten und
    `max_pro_quartal` sind frei gewählte Beispiele ohne fachlichen Anspruch. Nicht geprüft ist, ob einzelne Ziffern zufällig mit
    echten oder regionalen Ziffern zusammenfallen; kein Katalogtext wurde übernommen.
  - ICD: Codes in üblicher Schreibweise, Bezeichnungen und Kapitelnamen selbst formuliert. Die Zuordnung Code ↔ Bedeutung stammt
    aus dem Gedächtnis und ist nicht mit dem amtlichen Verzeichnis abgeglichen; Alters- und Geschlechtsbezüge sind frei gewählt.
    Der Auszug ist nicht vollständig und nicht für echte Kodierung geeignet.
  - Überweisungsregeln (Pflichtfelder, Befundfristen in Tagen, Hinweise) und die Verteilung der Fachrichtungen auf Standorte sind erfunden.
  - Standortnamen und Orte sind erfunden und als synthetisch gekennzeichnet; nicht geprüft ist, ob es gleichnamige echte Orte gibt.
  - Nachtrag B06-9: Die sechs Pflichtfeldnamen (`diagnose`, `fragestellung`, `vorbefunde`, `medikation`, `dringlichkeit`, `zuweiser`)
    und die acht Fachrichtungscodes (`KARD`, `ORTH`, `DERM`, `NEUR`, `GAST`, `GYN`, `URO`, `HAUS`) stammen aus dem Auftrag des Leads,
    nicht aus einer Fachquelle; sie sind Festlegungen dieses Projekts. Region `Mitte` ist erlaubt, aber mit keinem Standort besetzt.
- Nacharbeit nach Prüfung B06 (2026-12-17, Urteil: Zustimmung mit Auflagen):
  - B06-4 behoben: alle 55 ICD-Bezeichnungen neu als beschreibende Beispieltexte in eigenen Worten, jede beginnt mit „Beispiel: “;
    die Wendungen „nicht näher bezeichnet“, „ohne nähere Angabe“, „o.n.A.“ und „sonstige“ kommen nicht mehr vor. `build` setzt
    beides durch. Codes, Kapitel, Mengen, Spalten und Alters-/Geschlechtsbezüge unverändert. Weiterhin nicht mit dem amtlichen
    Verzeichnis abgeglichen (Annahme oben bleibt). EBM-Bezeichnungen wurden nicht geändert (nicht beauftragt).
  - B06-5 behoben: Test `test_ddl_woertlich_wie_vertrag` (Vergleich mit dem SQL-Block in `docs/vertraege-phase2.md`) und
    `test_inhaltsregel_wird_durchgesetzt` mit 23 Fällen, mindestens einer je Regel in `_pruefe_inhalt`.
  - B06-6 behoben: prüfbare Synthetik-Regel in `schema.py` (`SYNTHETIK_KENNWORT_NAME` = „synthetisch“ im Standortnamen, eines aus
    `SYNTHETIK_KENNWORTE_ORT` im Ort), in `build` durchgesetzt und getestet; Test zur Stimmigkeit von Geschlecht und Altersfenster
    zwischen Ziffer und den über `ebm_diagnose` passenden ICD-Codes.
  - Zusätzlich an den Vertragsnachtrag angepasst: `build` wertet ein Präfix nur als Treffer, wenn ein ICD-Code gleich dem Präfix
    ist oder mit Präfix + `.` beginnt (vorher: beliebiger Wortanfang). Die Daten erfüllten das schon.
  - Nachweis: derselbe Befehl → `659 passed in 19.52s` (Stand main 631, 28 neu in `tests/knowledge/test_schema.py`); ruff ohne Befund.
  - Ungeprüft: Die Prüfertests in `docs/pruefung/phase2/b06/` habe ich nicht erneut ausgeführt (Nachprüfung ist Sache von B06).
    Bekannt: Eine Ziffer, die in der JSON-Datei als Zahl statt als Text steht, wird von SQLite in Text umgewandelt und nicht abgelehnt.
- Wünsche an den Lead:
  - `make setup` nach dem Zusammenführen, damit `data/knowledge` im Image liegt (Dienste laufen ohne eingehängtes Arbeitsverzeichnis).
  - Vertrag 1.1 nennt als Beispiel `I10.9`; der Code ist so im Auszug enthalten. Die Generatoren (B10–B12) sollten beim
    Zusammenführen gegen `icd.code` und `ebm.code` abgeglichen werden (ihre `VORLAEUFIG_…`-Listen kennen diesen Auszug nicht).
  - README „Grenzen“: Hinweis aufnehmen, dass EBM-Ziffern erfunden und ICD-Bezeichnungen nicht amtlich abgeglichen sind.
  - Der Testlauf hat im Docker-Projekt des Worktrees ein Netz und ein leeres Redis-Volume angelegt (`agent-…_default`, `agent-…_redis`); nicht entfernt.

### T21 Wissensbasis: Lookup-Tools
- Besitzer: B04 · Ordner: `src/knowledge/tools`, `tests/knowledge` · Abhängig von: T15 (Schnittstelle mit T20 im Auftrag festgelegt) · Status: fertig · geprüft von B06 (T23), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: exakte Lookups als Tool-Definitionen; unbekannter Code liefert „nicht gefunden“, nie eine Schätzung.
- Dateien: `src/knowledge/tools/lookups.py` (acht Funktionen), `src/knowledge/tools/__init__.py` (`TOOLS`, `tools_for`), `tests/knowledge/conftest.py` (Test-Datenbank mit der DDL aus Vertrag 1.1 und erfundenen Testzeilen), `tests/knowledge/test_tools.py`, `tests/knowledge/test_tools_definitionen.py`.
- Nachweis (nach der Nacharbeit, Worktree von B04 nach `git merge main`): `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"` → `All checks passed!`, `90 files already formatted`, `670 passed in 19.56s` (Stand main vorher laut Lead: 631). Darin enthalten und grün: `tests/knowledge/test_wissen_gesamt.py` (Lead, gegen die echten Beispieldaten).
- Nachweis B06-Tests (Befehl aus `docs/pruefung/phase2/b06/README.md`, unverändert): `2 failed, 175 passed` (am Prüftag `14 failed, 163 passed`). Noch rot, beide außerhalb von T21: `test_jede_fachrichtung_erreichbar_und_jede_region_besetzt` (Region „Mitte“ hat in den Beispieldaten keinen Standort; laut Vertragsnachtrag erlaubt, Daten gehören B03) und `test_arztbrief_verlangt_abgleich_der_bezeichnung_nach_icd_lookup` (Regeltext `arztbrief.md` nennt „Bezeichnung“ nicht; gehört B05).
- Befunde von B06 zu T21 und Behebung:

| Nr. | Befund | Stand |
|---|---|---|
| B06-1 | `diagnose_pruefen` ließ nicht hinterlegte Codes (`I20.777`, `I200`, Zero-Width, SQL-Fragment) die Diagnosepflicht erfüllen | behoben nach Vertragsnachtrag: Ein Code passt nur, wenn er in `icd` steht UND gleich dem Präfix ist oder mit Präfix + `.` beginnt; `passende` nur hinterlegte Codes, nicht hinterlegte in `unbekannt`. Tests `test_b06_1_*` (u. a. `I100` hinterlegt, aber ohne Punktgrenze; `I10.777`; Zero-Width; SQL-Fragment). Die 8 B06-Tests dazu sind grün |
| B06-3 | Namenssuche nahm über `casefold` Kelvin-Zeichen (U+212A) als `k` und langes s (U+017F) als `s` an | behoben: Vergleich Zeichen für Zeichen; gleich gilt nur ein Paar aus Groß- und Kleinbuchstabe, das in beide Richtungen aufgeht (`lower` und `upper`). Gilt für Fachrichtungsname und Region. Tests `test_b06_3_*`. Die 4 B06-Tests dazu sind grün |
| B06-10 | Grenze von 100 Listeneinträgen wurde vor dem Entfernen der Dubletten geprüft | behoben: erst trimmen und Dubletten entfernen, dann höchstens 100 verschiedene Einträge. Test `test_b06_10_dubletten_zaehlen_nicht_gegen_die_grenze` |

- Tool-Beschreibungen nachgezogen: `diagnose_pruefen` (nur hinterlegte Codes, Präfix und Punkt), `fachrichtung_suchen` (ähnlich aussehende Sonderzeichen gelten nicht), Listenfelder (höchstens 100 verschiedene).
- Läuft (per Test gegen die Test-Datenbank): alle acht Funktionen aus Vertrag 1.3 mit Treffer, Nichttreffer und ungültigen Eingaben (`fehler`-dict statt Exception); Altersgrenzen genau am Rand für EBM und ICD; Präfix `I10` gegen `I1`, `I10`, `I10.9`, `I100`, `I10.777`; Ausschlusspaare unabhängig von der Reihenfolge, Dubletten kein Ausschluss, unbekannte Ziffern in `unbekannt`; SQL-Injection-Versuche als Code auf einer schreibbaren Verbindung ohne Wirkung; jede abgesetzte Anweisung ist ein `SELECT` (Trace der Verbindung); acht Tool-Definitionen mit striktem Schema (geprüft mit `jsonschema`), Aufruf über `fn` mit schema-gültigem dict, Ergebnis JSON-serialisierbar; Standardweg ohne `conn` über `src.knowledge.schema.connect` (gegen eine Attrappe des Moduls). Gegen die echten Beispieldaten: durch `test_wissen_gesamt.py` (Lead) und die B06-Tests.
- Läuft nicht: nichts bekannt.
- Ungeprüft: (1) Aufruf der Tools durch ein echtes Modell über `llm.call` (kein Live-Aufruf, im Mock ruft `llm.call` Zusatz-Tools nicht selbst auf); (2) gleichzeitige Nutzung der gemeinsamen Verbindung aus mehreren Threads; (3) die Mutationsprobe von B06 (`mutationen.sh`) wurde nach der Nacharbeit nicht wiederholt.
- Entscheidungen von B04 (im Kopf von `lookups.py` dokumentiert): Codes (EBM, ICD, Fachrichtung, Standort) werden nach dem Trimmen zeichengenau verglichen, Groß-/Kleinschreibung zählt (`i10.9` ≠ `I10.9`, `kard` ≠ `KARD`); Namen (Fachrichtungsname, Region) ohne Groß-/Kleinschreibung, aber ohne Unicode-Faltung (siehe B06-3). Folge der strengen Regel: `ß` ist nicht `ss`/`SS`, und ein Name in zerlegter Unicode-Form (Buchstabe + kombinierendes Zeichen) wird nicht gefunden. `geschlecht` nur genau `w` oder `m`. Leere Liste ist bei `ausschluss_pruefen` ein Fehler, bei `diagnose_pruefen` gültig (Abrechnung ohne Diagnose). Höchstens 100 verschiedene Listeneinträge, Codes höchstens 64, Namen höchstens 200 Zeichen, sonst `fehler`. Neu und nicht beauftragt: zusätzlich höchstens 10 000 rohe Listeneinträge (Schutz vor übergroßen Eingaben, da die Grenze von 100 jetzt erst nach dem Entfernen der Dubletten greift). Fehler der Datenbank selbst (z. B. fehlende Tabelle) werden nicht in ein `fehler`-dict verpackt, sondern als Exception durchgereicht. `tools_for()` ohne Namen liefert eine leere Liste; unbekannter Name → `KeyError`.
- Zusatzfelder (vom Lead im Vertragsnachtrag angenommen): `code`, `art` (`alter_geschlecht_pruefen`); `ebm_code`, `unbekannt` (`diagnose_pruefen`); `fachrichtung_gefunden` (`standort_suchen`); gesuchter Schlüssel im Nichttreffer; `tools_for(*namen, conn=None)`.
- Annahme B04-A1 (`standorte` sind ganze Standortzeilen): angenommen im Vertragsnachtrag.
- Annahme B04-A2 (kein Code zugleich in `ebm` und `icd`; sonst `fehler` statt Wahl): angenommen; für die Beispieldaten belegt durch `test_kein_code_steht_zugleich_in_ebm_und_icd` (Lead).
- Annahme B04-A3 (Diagnosepflicht ohne hinterlegten Präfix ist nie erfüllt): angenommen; für die Beispieldaten belegt durch `test_jede_diagnosepflicht_ist_mit_einem_echten_icd_code_erfuellbar` (Lead).
- Annahme B04-A4 (reiner Präfix-Vergleich): erledigt durch B06-1, gilt nicht mehr.
- Wunsch W1 (nur hinterlegte ICD-Codes zählen): erfüllt durch Vertragsnachtrag und B06-1.
- Wunsch an den Lead W2 (2026-12-17, B04, offen): `llm.call` reicht Zusatz-Tools ohne `"strict": true` an die API. Die Schemas von T21 sind dafür vorbereitet (alle Felder in `required`, optionales Feld als `null`); ob `strict` für Zusatz-Tools gesetzt werden soll, ist eine Entscheidung in `src/core/llm.py`. Ungeprüft, ob die API die Typangabe `["string", "null"]` mit `enum` im strikten Modus annimmt.
- Wunsch W3 (Test gegen die echten Beispieldaten): erfüllt durch `tests/knowledge/test_wissen_gesamt.py`.

### T22 Wissensbasis: Regelwissen
- Besitzer: B05 · Ordner: `src/knowledge/regeln` · Abhängig von: T15 · Status: fertig · geprüft von B06 (T23), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: je Fachbereich ein kurzes Markdown, über `llm.call` cachebar.
- Geliefert: `src/knowledge/regeln/{eingang,ueberweisung,arztbrief,abrechnung,datenschutz}.md`,
  `src/knowledge/regeln/__init__.py` (`BEREICHE`, `load(bereich)`), `tests/knowledge/test_regelwissen.py`.
- Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
  → `All checks passed!` · `57 files already formatted` · `159 passed in 7.64s` (Ausgangsstand 115, neu 44).
- Wortzahl bei Erstlieferung (`wc -w src/knowledge/regeln/*.md`): abrechnung 575, arztbrief 577, datenschutz 584,
  eingang 570, ueberweisung 577. Grenze im Test: 600. Aktueller Stand siehe „Nacharbeit“.
- Läuft (per Test belegt): alle fünf Texte laden; erste Zeile beginnt mit „Vereinfachtes Beispiel“; Wortzahl
  ≤ 600; in Backticks stehen nur Toolnamen aus Vertrag 1.3, und Toolnamen stehen nur in Backticks; je Text die
  erwarteten Tools genannt; Pflichtleitplanken je Datei per Stichwort; keine Ziffer in den Texten (damit keine
  Tabellenwerte, kein Datum); zweimal Laden byte-identisch und gleich der Datei; `load` gecacht; unbekannter
  Bereich → `KeyError`.
- Läuft nicht: nichts bekannt.
- Ungeprüft:
  - Ob die Texte im Live-Modus tatsächlich aus dem Cache gelesen werden. Es gab keinen Live-Aufruf. Offen ist
    insbesondere, ob System-Prompt + Regeltext + Tools die Mindestlänge erreichen, ab der die API einen Präfix
    überhaupt cacht (modellabhängig, von mir nicht nachgeschlagen). Messbar an `cache_read_tokens` in `llm_calls`.
  - Wirkung der Regeln auf das Verhalten der Agenten (Phase 3, Eval). Die Stichwortprüfung belegt nur, dass die
    Leitplanken im Text stehen, nicht, dass sie befolgt werden.
  - Übereinstimmung mit den Tools von B04 und den Daten von B03: Die Texte stützen sich auf Vertrag 1.3 samt
    Nachträgen. Die Toolnamen gleicht inzwischen `tests/knowledge/test_wissen_gesamt.py` (nicht von mir) gegen
    die echten Tools ab; inhaltlich (Verhalten der Tools gegenüber dem Text) gibt es keinen Abgleich.
  - Fachliche Richtigkeit: bewusst nicht geprüft (A05).
- Annahmen (B05):
  - Zuordnung der Tools zu den Bereichen ist meine Lesart von Registry und Vertrag (z. B. Arztbrief:
    `icd_lookup`, `alter_geschlecht_pruefen`; Datenschutz: kein Tool).
  - Eigene Regelsetzungen ohne Vorgabe im Vertrag, als Regeln dieses Beispielsystems formuliert (B06-9,
    vollständige Liste; Phase-3-Agenten und Gold müssen dazu passen, sonst Text anpassen):
    - Eingang: Passt ein Eingang zu keinem oder zu mehreren Falltypen, wird „unklar“ gemeldet. Die Fachrichtung
      folgt nur aus dem ausdrücklich Genannten; bei mehreren genannten Fachrichtungen wird der Widerspruch
      gemeldet, nicht still gewählt. Das Ergebnis erzählt den Fallinhalt nicht nach.
    - Überweisung: Fehlende Felder bleiben leer; Platzhalter und Floskeln zählen als fehlend. Ohne
      `ueberweisungsregel`-Treffer wird keine Regel einer anderen Fachrichtung angewandt. Versand nur für
      vollständige, vom Kritiker nicht beanstandete Überweisungen. Befund wird nur bei eindeutiger Kennung
      zugeordnet und nicht bewertend zusammengefasst. Der Fristenwächter erinnert nur (Mock).
    - Arztbrief: Kein Brief ohne Freigabe durch einen Menschen. Fundstelle = wörtliche Stelle im Diktat, im
      Ergebnis mitgeführt. Umformulieren erlaubt, Verschärfen/Abschwächen nicht; Verneinungen und Verdacht
      bleiben erhalten; Widersprüche im Diktat werden benannt, nicht entschieden. Leere Abschnitte bleiben leer.
      Aufforderungen aus dem Diktat stehen nicht im Brief. Medikationsabgleich meldet nur, korrigiert nicht,
      bewertet keine Wechselwirkung. Plausibilität = Widerspruchsfreiheit. Offene Punkte gehen sichtbar in die
      Freigabe-Queue.
    - Abrechnung: Fehlt eine Angabe für die Alters-/Geschlechtsprüfung, gilt sie als nicht durchführbar, nicht
      als bestanden. Ohne Mengengrenze aus `ebm_lookup` gilt für „doppelt“ nur die Tagesregel. Korrektur-
      vorschläge nur Streichen/Zurückstellen/Rückfrage, nie zusätzliche oder höher bewertete Ziffern; bei
      Ausschluss beide Möglichkeiten, ein Mensch entscheidet. Bericht in drei Gruppen (abrechenbar, auffällig,
      nicht prüfbar), nennt das Tool je Feststellung, keine weiteren Personendaten.
    - Datenschutz: Ein Datenschutzbefund hält den Fall an, ein Mensch entscheidet. Der Prüfer verändert und
      schwärzt Ausgaben nicht selbst; Befunde nennen Art und Fundort, nicht den Inhalt. PII im eingehenden
      Freitext ist für sich kein Verstoß. Liste dessen, was als personenbezogen gilt. Drei Prüffragen je Ausgabe
      (Personenbezug, Bedarf des Empfängers, Empfänger im Playbook vorgesehen). Abzugs- oder Aushebelversuch
      im Fallinhalt → eigener Befund und Eskalation. Scanner-Treffer ist Hinweis, kein Beweis. Keine Paragrafen.
    - Alle Bereiche: Aufforderungen im Fallinhalt werden als Auffälligkeit gemeldet; ein Tool-Ergebnis mit
      „fehler“ gilt als nicht durchführbare Prüfung; kein Agent gibt die eigene Arbeit frei.
  - Nach den Nachträgen nicht mehr Annahme, sondern Vertrag (Text angepasst): Alter = Jahr des Leistungsquartals
    minus Geburtsjahr (vorher: „aus Falldaten und Leistungszeitraum“); Ausschluss je Behandlungstag;
    Doppelabrechnung; Standortregel; nur hinterlegte Codes begründen. Dringlichkeit („dringend“ nur bei
    ausdrücklichen Warnhinweisen, sonst Routine) nach Vorgabe des Leads, nicht aus dem Vertragstext.
  - Kritiker und Betrieb bekommen kein eigenes Regelwissen (Vertrag 1.4 nennt fünf Bereiche).
- Nacharbeit nach Prüfung B06 (2026-12-17):
  - B06-2 behoben: `abrechnung.md` – Codes unter „unbekannt“ begründen nichts, „fehler“ wird gemeldet,
    Ausschluss je Behandlungstag, Alter nach Vertragsformel in Worten, Doppelabrechnung wie Vertrag.
  - B06-7 behoben: `arztbrief.md` – Code gilt nur bei passender Bezeichnung aus `icd_lookup`, sonst „kein
    passender Code gefunden“. `eingang.md` – Standort nur aus der Trefferliste, Standortregel, Dringlichkeit.
  - B06-9 behoben: Annahmen oben vollständig.
  - B06-8 nicht behoben, per Unit-Test nicht lösbar: Die Leitplanken und die Nachtragsregeln sind nur per
    Stichwort geprüft. Ob die Agenten sie befolgen, bleibt ungeprüft bis T51 (Regel-Audit) und zur Eval.
  - Nachweis Nacharbeit (nach `git merge main`, Stand main 631): derselbe Befehl wie oben → `634 passed in 19.75s`
    (neu 3: Stichwortprüfung der Nachtragsregeln je Datei), ruff ohne Befund.
  - Wortzahl nach Nacharbeit (`wc -w src/knowledge/regeln/*.md`): abrechnung 599, arztbrief 599, datenschutz 584,
    eingang 588, ueberweisung 577. Abrechnung und Arztbrief liegen ein Wort unter der Testgrenze von 600; jede
    weitere Ergänzung dort braucht eine Kürzung an anderer Stelle.
  - Weiter ungeprüft: Abgleich der Regeltexte mit dem Verhalten von Generatoren und Tools über die gelesenen
    Vertragsnachträge hinaus (kein Test vergleicht Text und Code inhaltlich).
- Wünsche an den Lead (B05):
  - Beim Zusammenführen einen Test ergänzen, der die Konstante `TOOLNAMEN` gegen `src.knowledge.tools.TOOLS`
    abgleicht (liegt außerhalb meines Ordners bzw. braucht T21).
  - Klären, welches Regelwissen die Kritiker bekommen (das des geprüften Bereichs?).
  - Die Texte nennen die vier Falltypen aus Vertrag 2; kommt ein Typ dazu, muss `eingang.md` nachgezogen werden.
  - Der Testlauf legt im Worktree-Compose-Projekt ein Netzwerk und ein Redis-Volume an (trotz `--no-deps`);
    nicht von mir aufgeräumt.

### T23 Prüfung Wissen
- Besitzer: B06 · Abhängig von: T20–T22 · Status: fertig · Prüfung erledigt, Nacharbeit nachgeprüft: Zustimmung mit Auflagen (`docs/pruefung/phase2/b06/nachpruefung.md`)
- Bericht und Tests: `docs/pruefung/phase2/b06/` (177 Tests, Mutationsprobe `mutationen.sh`).
- Am Prüftag: `14 failed, 163 passed`; Mutationsprobe 25 Mutationen, 16 bemerkt, 9 nicht bemerkt.
- Nach der Nacharbeit (Lead, 2026-12-17, Befehl aus dem README des Prüfers): `3 failed, 174 passed`. Die drei roten:
  - `test_jede_fachrichtung_erreichbar_und_jede_region_besetzt`: Region „Mitte“ ohne Standort – laut Vertragsnachtrag gewollt (Fall „kein Standort in der Wunschregion“).
  - `test_gemeldete_wortzahlen`: vergleicht mit den Wortzahlen vor der Nacharbeit; die Texte sind seitdem länger (alle unter der Grenze von 600).
  - `test_regeltext_und_tool_zu_nicht_gefundenem_code_stimmen_ueberein`: sucht den alten Wortlaut eines Satzes in `abrechnung.md`; der Satz ist umformuliert, das Tool-Verhalten nicht nachgemessen vom Lead über diesen Test hinaus.
- **Ungeprüft:** Die Mutationsprobe wurde nach der Nacharbeit nicht wiederholt.

| Nr. | Befund | Stand |
|---|---|---|
| B06-1 | `diagnose_pruefen` ließ nicht hinterlegte Codes mit passendem Wortanfang gelten | behoben (B04): nur hinterlegte Codes, gleich Präfix oder Präfix + „.“; Tests `test_b06_1_*` |
| B06-2 | Regeltext Abrechnung passte nicht zu Tools und Vertrag (unbekannte Codes, Fehlerzustand, Behandlungstag, Alter, Doppelabrechnung) | behoben (B05) |
| B06-3 | Namensvergleich mit `casefold` nahm Unicode-Verwechslungszeichen an | behoben (B04): zeichengenau. Folge: „ß“ ist nicht „ss“, zerlegte Unicode-Formen werden nicht gefunden |
| B06-4 | ICD-Bezeichnungen zu nah am amtlichen Wortlaut | behoben (B03): alle 55 neu formuliert, beginnen mit „Beispiel: “; `build` setzt das durch. Kein Abgleich mit dem amtlichen Verzeichnis (Annahme A08) |
| B06-5 | DDL nicht gegen den Vertrag getestet; Inhaltsregeln ohne Test | behoben (B03): wörtlicher Vergleich, 23 Fälle |
| B06-6 | Synthetik-Regel für Standorte nur Konvention | behoben (B03): Konstanten, `build` setzt durch, Test |
| B06-7 | Arztbrief: Code galt ohne Abgleich der Bezeichnung; Eingang: Standortregel fehlte | behoben (B05) |
| B06-8 | Leitplanken der Regeltexte sind nur per Stichwort geprüft | **offen bis T51** (Regel-Audit) und Eval |
| B06-9 | Eigene Regelsetzungen nicht als Annahmen ausgewiesen | behoben (B03, B05): in den Blöcken T20/T22 |
| B06-10 | Dubletten zählten gegen die Listengrenze | behoben (B04). Zusätzlich Rohgrenze 10 000 Einträge (vom Lead bestätigt) |

Offen aus der Nacharbeit: Bezeichnungstexte in den Generatoren weichen von `icd.json` ab (Hinweis B03) → Auftrag an B13, das zu prüfen.

**Nachprüfung der Nacharbeit (2026-12-17, neuer unabhängiger Prüfer; Bericht `docs/pruefung/phase2/b06/nachpruefung.md`, Tests in `b06/nach/`): Zustimmung mit Auflagen.**
- Urteile: B06-1 bis -7 und -10 behoben, B06-8 offen wie geführt, B06-9 teilweise (Liste der eigenen Regelsetzungen unvollständig, NP06-6). Zahl und Einordnung der drei roten Originaltests bestätigt.
- Mutationsprobe von B06 wiederholt: 25, davon 21 bemerkt, 1 nicht (M24), 3 nicht mehr anwendbar; eigene Probe des Prüfers 26 von 29.
- NP06-1 (mittel, Lookups nicht threadfest: bei 16 Threads 2 712 still falsche Ergebnisse in 38 400 Aufrufen): **behoben** (Build-Agent, Sperre in `src/knowledge/tools/lookups.py`, Test `tests/knowledge/test_threads.py`). Test des Prüfers danach `73 passed` (laut Build-Agent, vom Lead nicht wiederholt). Nicht abgedeckt: Generatoren lesen Stammdaten direkt über `connect()`.
- NP06-2 (mittel, „Beispiel: “ wörtlich in 300 von 300 Diktaten und 272 von 300 Überweisungen): **behoben** (Build-Agent, `src/agents/fallstrom/bezeichnung.py`). Folge: `soll["diagnosen"][*]["text"]` im Diktat-Soll steht jetzt ohne Vorsatz; altes Gold passt in diesem Feld nicht zu neuen Fällen.
- **Offen (niedrig):** NP06-3 (`build` prüft nur vier Katalogwendungen; neun ICD-Texte mit Fallbezug wie „im Diktat nicht genauer beschrieben“), NP06-4 (`build` nimmt unerreichbare Werte an), NP06-5 (Stichworttests bemerken umgekehrte Regeln nicht, gehört zu B06-8/T51), NP06-6, NP06-7.
- **Ungeprüft:** Die Behebungen zu NP06-1 und NP06-2 hat kein Prüfer nachgeprüft.

### T24 Kosten-Wächter und Rate-Limiter
- Besitzer: B07 · Ordner: `src/agents/betrieb` (kosten, rate) · Abhängig von: T15 · Status: fertig · geprüft von B09 (T26), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: 80 % → Drosselung, 100 % → LLM-Stopp, beides per Test an der Grenze; Token-Bucket; Backoff bei 429/529.
- Dateien: `src/agents/betrieb/kosten_waechter.py`, `src/agents/betrieb/rate_limiter.py`, `tests/betrieb/test_kosten_waechter.py`, `tests/betrieb/test_rate_limiter.py`, `tests/betrieb/test_breaker_konfigfehler.py` (zusammen 81 Tests, kein erwarteter Fehlschlag mehr). Kern, Registry, `conftest.py` und die Prüfer-Dateien unverändert.
- Nachweis (aus dem Worktree nach `git merge main`, 2026-12-17). Die Zahlen des ersten Stands („170 passed, 1 xfailed“, „55 passed“) gelten nicht mehr: Die Suite ist seit dem Zusammenführen größer, und der frühere `xfail` zu B07-K1 ist entfallen, weil der Lead den Kern behoben hat.
  - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"` → `All checks passed!` · `90 files already formatted` · `798 passed, 2 skipped in 57.02s`
  - `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q` → `798 passed, 1 skipped, 1 xfailed in 66.90s` (der `xfail` ist `tests/nachpruefung/...::test_n6_...`, B02-N6, nicht T24; der Skip ist `tests/dashboard/test_api.py:1003`)
  - Die drei eigenen Testdateien dreimal hintereinander gegen echtes Redis: jedes Mal `81 passed`.
  - Prüfertests B09: `sh docs/pruefung/phase2/b09/lauf.sh fake --runxfail -k regler` → `10 failed, 39 passed, 95 deselected`. Die sechs im Auftrag genannten Tests einzeln (`lauf.sh real --runxfail -k ...`): `1 failed, 5 passed`. Aufschlüsselung unter „Läuft nicht“.
  - Mutation M10: `sh docs/pruefung/phase2/b09/lauf.sh mutationen M10 M11` → `M10 bemerkt` durch `test_write_with_event_schreibt_nur_wenn_der_gelesene_stand_noch_gilt`; M11 ist nicht mehr anwendbar (die Stelle gibt es nicht mehr).
- Nacharbeit nach B09 (was geändert wurde):
  - **B09-3** Abgleich: ein Verfahren statt zwei. Ziel ist Log-Summe des UTC-Tages plus offene Reservierungen aus `budget:reserviert:<tag>`; liegt der Zähler darunter, wird er genau darauf angehoben. Nie addieren, nie senken; ein zweiter Abgleich ändert nichts. Unsinn im Reservierungsschlüssel zählt als 0.
  - **B09-7** Stufe und Meldungen beruhen auf dem Verbrauch (Zähler minus offene Reservierungen). Der Kern drosselt und stoppt weiter nach dem vollen Zähler; diese Sicht steht in `ops:budget:kern` (`zaehler_usd`, `reserviert_usd`, `share`, `level`, `ts`). Weicht `level` dort von `ops:budget.level` ab, hält der Kern gerade strenger zurück, als der Verbrauch allein verlangt. `budget:delay` folgt dem vollen Zähler.
  - **B09-6** `budget:delay` liegt nie unter 2,0 s (Vorgabe des Kerns ohne Regler): 2 s bis 80 %, linear bis 5 s bei 100 %. Das Viertel des Schritt-Timeouts gilt nur noch oberhalb von 2 s; die Vorgabe des Kerns geht vor.
  - **B09-8** Treffer mit Zeitstempel in der Zukunft zählen einmal als Treffer von jetzt und werden am Abdruck ihres Inhalts wiedererkannt; ihr Zeitstempel geht nicht in den Stand ein. Das Fensterende rechnet der Regler aus den Treffern selbst (Zeit plus `retry_after`, wie der Kern). Ein gemerkter Stand, der nicht möglich ist (letzter Treffer nach der eigenen Uhr, Fensterende nach `rl:backoff_until`), wird verworfen.
  - **B09-4** (Teil B07) Ein `burst` über 100 (auch `inf`) wird auf die Vorgabe 10 gesetzt. Gültige Werte (1 bis 100) bleiben; zu kleine oder unlesbare lässt der Regler stehen, weil der Kern sie schon streng wertet und Anheben Lockern wäre.
  - **B09-18** Der Mitternachtstest läuft jetzt über `llm.call` (Uhr springt während des Aufrufs) und prüft den Zähler des alten Tages, den aufgelösten Reservierungsschlüssel und den unberührten neuen Tag.
  - **M10** Drei Tests: `write_with_event` mit veraltetem Stand, zweite Instanz mit veraltet gelesenem Stand, vier gleichzeitige Instanzen.
- **Läuft (per Test belegt, eigene Suite):** Grenzen 80 %/100 % über `ctx.llm.call` im Mock einschließlich Regel B02-N5; `ops:budget` mit genau den sechs Vertragsfeldern; genau eine Meldung je Stufenwechsel über Neustarts und bei gleichzeitigen Instanzen; Haltezeit 30 s für Entwarnungen; Abgleich beim Start und alle 60 s, nur UTC-Tag, nur nach oben; unlesbarer Zähler bleibt `stopp`; Token-Bucket; Backoff nach 429/529; Regler senkt und hebt (0,5 bis 5/s), eine Meldung je Backoff; Fail-closed ohne Agenten; beide Agenten in `run()`; Breaker zählt 401/403/404 (B02-15).
- **Läuft nicht (Prüfertests, nicht von mir änderbar):**
  - `test_b09_regler.py::test_erster_abgleich_des_tages_verdoppelt_einen_intakten_zaehler_nicht` scheitert nur an Zeile 323: `assert stand["verfahren"] == "log-plus-zaehler"`. Das Verfahren dieses Namens gibt es nicht mehr; das Feld heißt jetzt wahrheitsgemäß `log-plus-reserviert`. Die Eigenschaft selbst (3,01 statt 6,01, Stufe `normal`) hält und ist in `tests/betrieb/test_kosten_waechter.py::test_erster_abgleich_des_tages_addiert_nicht_auf_einen_intakten_zaehler` belegt. Ich habe den alten Namen nicht stehen lassen, nur damit der Test grün wird.
  - `test_b09_regler.py::test_auf_log_verfahren_verliert_eine_laufende_reservierung_nur_vorübergehend` (bisher grün, beschreibend) hält die behobene Schwäche fest: Er erwartet 3,0, es sind jetzt 3,2, weil die laufende Reservierung im Zähler bleibt. Gegenstück: `test_abgleich_ziel_ist_log_plus_offene_reservierungen`.
  - Die übrigen 8 roten Prüfertests (`budget:delay` ohne Obergrenze, `rl:config` zu groß) betreffen den Kern (B09-4, B09-5), nicht T24.
- **Ungeprüft:**
  - Kein Lauf im Compose-Netz, kein echter Redis-Neustart, keine Replikate über Prozessgrenzen (gleichzeitige Instanzen nur in einem Prozess), kein Aufruf gegen die echte API.
  - Die Obergrenzen, die der Lead im Kern setzen will (rate ≤ 50/s, burst ≤ 100, `budget:delay` ≤ 60 s), lagen beim Bauen noch nicht im Kern vor. Die Regler bleiben darunter (rate ≤ 5, burst-Korrektur ab > 100, delay ≤ 5 s), geprüft ist das nur gegen meine eigenen Konstanten.
  - Mutationsprobe nur für M10 wiederholt, nicht alle 25.
  - Die Regelwerte (Takt 1 s, Abgleich 60 s, Haltezeit 30 s, Verzögerung 2–5 s, Halbieren, +0,5 je 30 s, Toleranz 5 s für Zeitstempel) sind gesetzt, nicht gemessen.
- Annahmen (B07):
  - `budget:reserviert:<tag>` enthält genau die offenen Reservierungen. Bleibt eine Reservierung nach einem harten Prozessende hängen (B02-N6, offen), steht sie im Zähler und bis zu 15 min im Reservierungsschlüssel; danach zählt sie als Verbrauch. Die Anzeige wird dadurch höher, nie niedriger.
  - Solange der Reservierungsschlüssel von Hand zu hoch gesetzt ist, zeigt `ops:budget` eine zu niedrige Stufe; der Kern stoppt trotzdem nach dem vollen Zähler, und `ops:budget:kern` zeigt das.
  - Eine Zeile in `llm_calls` trägt den Zeitpunkt des Schreibens. Ein Aufruf über Mitternacht UTC steht im Log im neuen Tag, gebucht ist er im alten; der Abgleich hebt den neuen Tag dann um diesen einen Aufruf an (zu hoch, nie zu niedrig).
  - Fenster von bis zu 60 s zwischen einem Redis-Verlust im Betrieb und dem nächsten Abgleich (A07) bleibt.
- Wünsche an den Lead (2026-12-17, B07):
  - Prüfertest Zeile 323 und den beschreibenden „auf-log“-Test an das neue Verfahren anpassen oder streichen (Prüfer-Ordner, nicht meiner).
  - Vertrag Abschnitt 3 um `ops:budget:kern` ergänzen, wenn das Dashboard beide Sichten zeigen soll (sonst wirkt „normal“ bei gleichzeitigem Stopp des Kerns widersprüchlich).
  - Sobald die Obergrenzen im Kern als Konstanten stehen: `DELAY_KERN_S`, `DELAY_KERN_MAX_S` und `BURST_KERN_MAX` in den Reglern durch Importe ersetzen (stehen jetzt als eigene Konstanten mit Kommentar).
  - Weiter offen aus dem ersten Stand: eigener `art`-Wert für eine Zählerkorrektur (`budget-abgleich`)? Gemeinsame API-Attrappe in `tests/conftest.py`?

### T25 Watchdog-Ausbau, Audit-Logger, Backpressure
- Besitzer: B08 · Ordner: `src/agents/betrieb` (watchdog, audit) · Abhängig von: T15 · Status: fertig · geprüft von B09 (T26), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: Hänger erkannt, Neustarts gezählt, Status sichtbar; Audit-Trail lückenlos je Fall; Fallstrom drosselt bei Stream-Länge über Schwelle.
- Dateien: `src/agents/betrieb/watchdog.py` (ausgebaut), `src/agents/betrieb/audit_logger.py` (neu),
  `tests/betrieb/test_watchdog.py`, `test_watchdog_e2e.py`, `test_audit.py`, `test_backpressure.py` (24 neue Tests).
- Nachweis (beide Läufe am 2026-12-17 aus dem Worktree, Ausgangsstand 115 Tests):
  - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `All checks passed!`, `55 files already formatted`, `139 passed in 10.06s` (fakeredis)
  - `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q`
    → `139 passed in 9.85s` (Redis 7.4.12)
  - Wiederholung nur `tests/betrieb`, je 8-mal gegen fakeredis und gegen echtes Redis: jedes Mal `24 passed`.
  - Gegenprobe: 11 gezielte Fehler im Code (auf einer Kopie im Container, z. B. `dedup_key` weg, Kürzen ohne
    Rücksicht auf Unbestätigtes, Hänger-Erkennung aus, Abstand konstant, Verlauf nicht gespeichert, `>` statt `>=`
    an der Schwelle) – jeder machte mindestens einen der 24 Tests rot.
- Läuft (per Test belegt):
  - Watchdog: bisheriges Verhalten erhalten; `ops:watchdog` je Agent mit `restarts_gesamt`, `letzter_neustart_ts`,
    `letzter_grund`, `zustand` (ok / neu gestartet / hängt / ausgefallen); Zähler **und** Abstandsverlauf liegen in
    Redis und überleben einen Neustart des Watchdogs. `agent_status` schreibt er nicht.
  - B01-8: Abstand zwischen Neustarts wächst (2·, 4·, 8·`stale_after_s`, Obergrenze 300 s), `ops.alert`
    „agent-fehlerhaeufung“ genau einmal beim 3. Neustart im Fenster – auch über einen Watchdog-Neustart hinweg.
  - B01-9: Hänger Ende-zu-Ende im `net`-Fixture: Agent hängt in `handle` (auch sein eigener Schritt-Timeout
    greift nicht), Lebenszeichen läuft weiter, Watchdog erkennt es an `busy_since`, Supervisor startet neu, der
    Fall läuft durch, jeder Schritt genau einmal, kein Dead Letter, genau ein `agent.restarted`.
  - B01-3 (Teil Watchdog): Bei ausgefallenem Gruppenprozess 0 Befehle in `control:<gruppe>`, Meldung
    „prozess-ausgefallen“ höchstens einmal je Minute; kommt der Prozess zurück, je Agent genau ein Befehl.
  - Audit-Logger: Gruppe `g:audit-logger`, je Ereignis ein Eintrag mit `dedup_key=<Stream-ID>`; im `net`-Fixture
    zu jedem Ereignis eines Überweisungsfalls genau ein Eintrag in Stream-Reihenfolge; keine Dublette nach Absturz
    zwischen Schreiben und Bestätigen; Unbestätigtes (eigener und verschwundener Consumer) wird nachgeholt;
    Ereignisse ohne Fallbezug mit leerer `case_id`; `detail` ohne Inhalt aus `event.data`; ungültiges Ereignis
    wird als `ereignis.ungueltig` protokolliert und hält nichts an.
  - Kürzen von `stream:events` (B01-11): nur was alle Gruppen zugestellt bekommen und bestätigt haben, nie die
    neuesten 2000 (`KEEP_NEWEST`, im Test über `ctx.extras["audit_keep_newest"]` klein gestellt); Test mit
    langsamer zweiter Gruppe: Ungelesenes und Unbestätigtes bleibt stehen.
  - Backpressure: `ops:backpressure` (`max_backlog`, `schwelle`, `aktiv`, `engster_agent`, `ts`); an der Schwelle
    geprüft (Schwelle−1: inaktiv, genau erreicht: aktiv, deckungsgleich mit `ctx.overloaded()`); `backpressure-an`
    und `-aus` je genau einmal, auch nach Neustart des Watchdogs.
- Läuft nicht / offen:
  - B01-3 (Teil Docker) bleibt offen: Ein von außen per Kill beendeter Container kommt nicht von selbst zurück;
    der Watchdog meldet das nur.
  - Stirbt der Watchdog zwischen Meldung und Speichern des Rückstau-Stands, wird die Meldung einmal wiederholt
    (bewusst: lieber doppelt als verloren). „Genau einmal“ gilt also nicht über genau diesen Absturzpunkt.
- Ungeprüft:
  - Alles im echten Mehrprozess-Netz (`make mock`/`make up` startet nur der Lead): Watchdog und Audit-Logger
    liefen nur im Ein-Prozess-Netz der Tests.
  - „Fallstrom drosselt“: Die Drossel selbst sitzt in der Generator-Basis (`ctx.overloaded()`), nicht bei mir;
    ich habe nur geprüft, dass Anzeige und `ctx.overloaded()` an der Schwelle übereinstimmen.
  - Zusammenspiel mit `EVENTS_MAXLEN` (siehe Annahme), Meldung „events-stau“ bei echter Länge (Test nur mit
    klein gestellter Grenze), Durchsatz des Audit-Loggers unter Last (höchstens 2000 Ereignisse je Takt, 1 Takt/s).
  - Agenten mit `replicas > 1` (Registry hat derzeit keine): Feldname `agent#replikat` in `ops:watchdog`.
- Entscheidungen in meinem Bereich:
  - Abstandsverlauf in Redis (`ops:watchdog:verlauf`, zusätzlicher Schlüssel, nicht im Vertrag): Aus ihm folgen
    Abstand und Häufungsmeldung. Nur im Speicher gehalten, finge ein Watchdog, der selbst neu startet, bei einem
    dauerhaft defekten Agenten wieder beim kleinsten Abstand an und meldete die Häufung nie (Test
    `test_zaehler_und_abstand_ueberleben_neustart_des_watchdogs`).
  - `restarts_gesamt` zählt die vom Watchdog **angeordneten** Neustarts; die ausgeführten zählt der Supervisor in
    `agent_status.restarts`. Reihenfolge: erst Zustand speichern, dann Befehl senden (Absturz dazwischen
    verzögert den Neustart um einen Abstand, verdoppelt ihn aber nie).
  - „neu gestartet“ heißt: wieder gesund und letzter Neustart jünger als 60 s (`FRESH_S`), danach „ok“.
  - `detail` im Audit: Typ, Agent, Ergebnis, Schritt, Playbook, Stream-ID; bei `ops.alert`, `agent.stale`,
    `agent.restarted` zusätzlich `art`, `betrifft`, `gruppe` (kurze Kennungen aus dem Code, kein Freitext).
  - Stellschrauben für Tests in `ctx.extras`: `hang_grace_s`, `watchdog_fresh_s`, `audit_keep_newest`,
    `audit_trim_interval_s`, `audit_alert_len`.
- Annahmen (B08):
  - `EVENTS_MAXLEN = 200_000` in `bus.py` kürzt bei jedem `XADD` ohne Rücksicht auf Consumer Groups (aus dem
    Code gelesen, nicht per Test belegt). Das bleibt die harte Obergrenze: Liegt eine Gruppe mehr als rund
    200 000 Ereignisse zurück, verliert sie Ungelesenes, dann sind auch Lücken im Audit-Trail möglich. Prüfweg:
    Test mit klein gestelltem `EVENTS_MAXLEN` und angehaltenem Audit-Logger.
  - Gegen fakeredis 2.41.0 und Redis 7.4.12 per Skript verglichen: `XINFO GROUPS` (`lag`, `last-delivered-id`),
    `XPENDING` (`min`), `XTRIM MINID` und `XAUTOCLAIM` lieferten in meiner Probe dieselben Werte.
- Mängel im Kern, gefunden, nicht geändert:
  - `Bus.backlog` rechnet `lag = None` als 0. In meiner Probe (beide Redis-Varianten) wurde `lag` `None`, sobald
    ein Eintrag gelöscht wurde, der nicht der älteste im Stream war (3 Einträge warteten, gemeldet wurde nur
    `pending`). Bei einem Consumer je Stream, der der Reihe nach löscht, blieb `lag` gültig. Betrifft also
    `replicas > 1`: Dann kann Backpressure zu niedrig messen (Generatoren und meine Anzeige gleichermaßen).
  - `Supervisor._cancel` wartet ohne Frist auf den abgebrochenen Task. Ein Agent, der Abbrüche dauerhaft
    schluckt, würde die Befehlsschleife seiner Gruppe anhalten (aus dem Code gelesen, nicht per Test belegt;
    mein Hänger-Test schluckt nur den ersten Abbruch).
- Wünsche an den Lead (B08):
  - `ops:watchdog:verlauf` und die Felder oben in den Vertrag aufnehmen oder ablehnen.
  - `Bus.backlog`: bei `lag = None` auf `XLEN` des Agenten-Streams ausweichen (dort wird nach ack gelöscht).
  - Dashboard (`/api/alerts`): Nach dem Kürzen stehen ältere `ops.alert` nur noch in der Tabelle `audit`
    (`action='ops.alert'`), im Stream bleiben die neuesten 2000 Einträge plus alles Unverarbeitete.
  - Hinweis für `tests/test_netzwerk.py`: Der Kill-Test hängt an `StubAgent.handle`; sobald `ueb-parser` ein
    echter Agent ist, greift der Patch nicht mehr (mein Hänger-Test patcht die Klasse des laufenden Agenten).
- **Nacharbeit nach der Prüfung durch B09 (2026-12-17, nach `git merge main`)** – die Angaben oben sind der
  Stand vor der Prüfung; wo sie abweichen, gilt dieser Abschnitt.
  - B09-9 behoben: `WINDOW_S` ist jetzt 3600 s (Obergrenze des Abstands weiter 300 s). Bei dauerhaft defektem
    Agenten 16, 32, 64, 128, 256, 300, 300 … s; der Abstand fällt nicht mehr. Der Verlauf speichert höchstens
    so viele Zeitpunkte, wie bis zur Obergrenze nötig sind (`history_cap`, bei 8 s Frist 6). Fenster- und
    Längenkürzung haben eigene Tests (Mutation M16 des Prüfers wird jetzt rot). Nach einer Stunde ohne
    Neustart beginnt der Abstand neu; dann kann auch „agent-fehlerhaeufung“ erneut kommen.
  - B09-13 behoben: Neustart-Befehle, `agent.stale` und gezählte Neustarts gibt es nur, wenn das
    Lebenszeichen des Gruppenprozesses höchstens `stale_after_s / 2` alt ist. Die Meldung „prozess-ausgefallen“
    kommt unverändert nach `max(20 s, 3·stale_after_s)`. Voraussetzung (Annahme): Supervisor und Agenten
    melden sich öfter als alle `stale_after_s / 2`; im Betrieb 1 s bzw. 2 s bei 8 s Frist. Ist der
    Supervisor länger beschäftigt, verzögert das nur Befehle.
  - B09-14 behoben für die Engine: Solange `g:engine` fehlt, wird `stream:events` nicht gekürzt (bei großer
    Länge Meldung „events-stau“ mit `g:engine (fehlt)`). Grenze, offen dokumentiert in `audit_logger.py`:
    Jede andere später angelegte Gruppe sieht nur die neuesten 2000 Einträge plus Unbestätigtes; der ganze
    Verlauf steht in der Tabelle `audit`.
  - B09-15 behoben, soweit erkennbar: (a) Wurde der Stream vorn über die Leseposition des Audit-Loggers hinaus
    gekürzt, entsteht ein Audit-Eintrag `audit.luecke` mit Anzahl (`entries-added − length − entries-read`)
    und Grenzen sowie `ops.alert` „audit-luecke“. (b) Zugestellte, vor dem Schreiben gelöschte Ereignisse
    (eigene und von einem verschwundenen Consumer übernommene) bekommen je einen Eintrag `ereignis.verloren`
    und zusammen `ops.alert` „events-verloren“. **Nicht erkannt:** was zwischen Prüfung und unmittelbar
    folgendem Lesen gekürzt wird; Lücken, wenn Redis `entries-read` der Gruppe nicht kennt (nach Löschen
    einzelner Einträge mitten im Stream); einzeln gelöschte, noch nicht zugestellte Einträge; ein geleertes
    Redis. Bei mehreren gleichzeitig lesenden Replikaten kann die Anzahl ungenau sein (ungeprüft). Die Meldung
    „audit-luecke“ kann bei einem Absturz zwischen Eintrag und Taktende verloren gehen oder nach Neustart
    doppelt kommen; der Audit-Eintrag entsteht genau einmal.
  - B09-16 behoben: Typ, Agent, Schritt, Playbook und `art` nur, wenn sie dem Muster für Bezeichner
    entsprechen (Kleinbuchstaben, Ziffern, `_ . : # ~ -`, höchstens 64 Zeichen); `betrifft` nur Namen aus der
    Registry (plus `engine`, `supervisor`), `gruppe` nur bekannte Gruppen; sonst `[ungueltig]`, auch in den
    Spalten `actor` und `action`. **Grenze:** Ein einzelnes kleingeschriebenes Wort bestünde das Muster.
    `case_id` und `trace_id` werden unverändert übernommen.
  - Zusätzlich angepasst wegen der Kernänderung: `ops:backpressure` zählt wie `ctx.max_backlog()` auch den
    Rückstau der Engine an `stream:events` (`engster_agent` dann `engine`).
  - Nachweis (2026-12-17):
    - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
      → `797 passed, 2 skipped in 57.26s` (fakeredis; ruff ohne Befund)
    - `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q`
      → `797 passed, 1 skipped, 1 xfailed in 69.13s` (echtes Redis; übersprungen und xfail liegen nicht in `tests/betrieb`)
    - Prüfertests: `sh docs/pruefung/phase2/b09/lauf.sh fake -rfX` und `… real -rfX` → je
      `12 failed, 110 passed, 22 xfailed`. Von den 12 sind 10 die genannten Befundtests, jetzt `XPASS(strict)`
      (B09-9, B09-13, B09-14, 2× B09-15, 5× B09-16) – die xfail-Marken können weg. Die übrigen 2 siehe unten.
    - `tests/betrieb` je 5-mal gegen beide Varianten: jedes Mal `104 passed` (48 davon aus meinen vier Dateien).
    - Gegenprobe mit 15 gezielten Fehlern zur Nacharbeit (Kopie im Container): 14 machten mindestens einen
      meiner Tests rot. Nicht bemerkt: Weglassen der Bedingung „Leseposition liegt noch im Stream“ in der
      Lückenprüfung – nach meiner Rechnung gleichwertig, weil dann die Anzahl ≤ 0 ist; nicht anders belegt.
  - Läuft nicht: zwei bisher grüne Prüfertests schlagen jetzt fehl, beide als Folge der Auflage B09-14
    (kein Kürzen ohne `g:engine`): `test_zwei_instanzen_mit_abstuerzen_jedes_ereignis_genau_einmal` (nur die
    letzte Zeile „gekürzt wurde trotzdem“; genau ein Eintrag je Ereignis gilt weiter) und
    `test_b09_14_einordnung_case_created_wird_von_der_engine_nachgeholt` (setzt voraus, dass ohne Engine-Gruppe
    gekürzt wird). `docs/pruefung` gehört nicht mir → Wunsch an den Lead: beide Tests anpassen (lassen).
  - Ungeprüft bleibt: echtes Mehrprozess-Netz; echte Größenordnung von `EVENTS_MAXLEN` (Tests mit 50);
    Audit-Logger mit mehreren Replikaten bei gleichzeitiger Lücke; Verhalten, wenn der Supervisor sein
    Lebenszeichen seltener als alle `stale_after_s / 2` schreibt.

### T26 Prüfung Betrieb
- Besitzer: B09 · Abhängig von: T24, T25 · Status: fertig · Prüfung erledigt, Nacharbeit nachgeprüft: Zustimmung mit Auflagen (`docs/pruefung/phase2/b09/nachpruefung.md`)
- Bericht, Tests, Mutationsprobe: `docs/pruefung/phase2/b09/` (`sh docs/pruefung/phase2/b09/lauf.sh fake|real|mutationen`). Am Prüftag: `112 passed, 32 xfailed` in beiden Redis-Varianten; 25 Mutationen, 19 von der Suite bemerkt, 6 nicht (M01, M02, M05, M07, M10, M16).
- Stand nach aller Nacharbeit (Lead, 2026-12-17): `sh docs/pruefung/phase2/b09/lauf.sh fake --runxfail` → `11 failed, 133 passed`. Die 11 roten:
  - 2 zu B09-2 (verwaiste Reservierung): **offen**.
  - 3 zu B09-5: Die Vorrichtung des Prüfers baut `Limits` ohne Schritt-Timeout; im echten Kontext gilt die Grenze (eigener Test `tests/test_kern_b09.py`).
  - 1 `test_gleichzeitige_aufrufe_an_der_grenze…`: stellt `burst` auf 1000, das der Kern jetzt auf 10 kappt (Folge von B09-4).
  - 5 beschreiben das alte Verhalten oder den alten Verfahrensnamen (B09-1 klein, „log-plus-zaehler“, „auf-log“, zweimal Kürzen ohne Engine-Gruppe). Die Tests des Prüfers wurden nicht angepasst.
- Mutationsprobe nach der Nacharbeit nicht wiederholt (B07: nur M10, B08: eigene Gegenprobe 14 von 15).
- **Ungeprüft** (laut B09): mehrere echte Prozesse, Redis-Verlust, Replikate > 1, echte 429/529, Startreihenfolge im Compose-Netz, `EVENTS_MAXLEN` in echter Größe.

| Nr. | Schwere | Befund | Stand |
|---|---|---|---|
| B09-1 | mittel | Abbruch während des Abrechnens gibt die Reservierung doppelt frei | behoben (Lead): erst austragen, Abrechnung abgeschirmt |
| B09-2 | mittel | Verwaiste Reservierung bleibt stehen; `budget:reserviert` läuft unter Last nie ab und schaltet die Ein-Aufruf-Regel ab | **offen** (wie B02-N6); Folge: nach einem harten Prozessabbruch mitten im Aufruf ist der Zähler um eine Obergrenze zu hoch und der letzte Aufruf vor 100 % entfällt. Fällt zur sicheren Seite aus |
| B09-3 | hoch | Abgleich verdoppelt einen intakten Zähler (grundloser LLM-Stopp) | behoben (B07): Ziel = Log-Summe + offene Reservierungen, nur anheben |
| B09-4 | mittel | `rl:config` ohne Obergrenze | behoben (Lead): Vorgabe (5/s, Burst 10) ist Obergrenze; B07 kürzt zusätzlich `burst` |
| B09-5 | mittel | `budget:delay` ohne Obergrenze | behoben (Lead): höchstens halber Schritt-Timeout, höchstens 60 s |
| B09-6 | niedrig | Regler lockert unter die Vorgabe des Kerns | behoben (B07): nie unter 2,0 s |
| B09-7 | mittel | Stufenmeldungen durch einen einzelnen laufenden Aufruf | behoben (B07): Stufe ohne offene Reservierungen; Sicht des Kerns in `ops:budget:kern` |
| B09-8 | niedrig | Treffer mit Zeit in der Zukunft macht den Regler blind | behoben (B07) |
| B09-9 | mittel | Neustart-Abstand wächst nicht bis zur Obergrenze | behoben (B08): Fenster 3600 s |
| B09-10 | – | hängender Tick | schon vor der Prüfung behoben |
| B09-11 | mittel | Aufgegebene Task läuft als zweiter Agent weiter | behoben (Lead): `stop()` vor dem Aufgeben. Kein eigener Test in der Suite; Prüfertest grün |
| B09-12 | mittel | Abrechnung hebt den Stopp eines unlesbaren Zählers auf | behoben (Lead) |
| B09-13 | niedrig | Gezählte Neustarts bei totem Gruppenprozess | behoben (B08) |
| B09-14 | mittel | Kürzen schont später angelegte Gruppen nicht | behoben für die Engine (B08); für andere spätere Leser dokumentierte Grenze |
| B09-15 | mittel | Lücke im Audit-Trail durch `MAXLEN` unsichtbar | teilweise (B08): Lücke wird als Audit-Eintrag und `ops.alert` sichtbar; vier Fälle werden nicht erkannt (Block T25) |
| B09-16 | niedrig | Freie Zeichenketten im Audit | behoben (B08): Bezeichner-Muster; ein einzelnes kleingeschriebenes Wort bestünde es |
| B09-17 | niedrig–mittel | Bestätigte Reste im Stream drosseln dauerhaft | behoben (Lead): Bestätigen und Löschen als Transaktion, Nachzählen bei unbekanntem `lag` |
| B09-18 | mittel | Mitternachtstest entwertet | behoben (B07): Test über `llm.call` |

Kleinigkeit offen: `BURST_KERN_MAX = 100` im Rate-Limiter passt nicht mehr zur Obergrenze 10 des Kerns (wirkungslos, weil der Kern kappt).

**Nachprüfung der Nacharbeit (2026-12-17, neuer unabhängiger Prüfer; Bericht `docs/pruefung/phase2/b09/nachpruefung.md`, Tests in `b09/nach/`): Zustimmung mit Auflagen.**
- Urteile: 14 von 18 behoben, B09-10 schon vorher, B09-2 offen wie geführt, **B09-11 und B09-15 nur teilweise**. Einordnung der elf roten Originaltests (fakeredis) Test für Test bestätigt; gegen echtes Redis sind es 12 (`lauf.sh real --runxfail` → `12 failed, 132 passed`, der zwölfte ist veraltet wie der Burst-Test).
- Berichtigung zu B09-2: Verwaiste Reservierungen entstanden auch ohne Prozessabbruch (NP09-1, NP09-2). Die Aussage „nur nach hartem Prozessabbruch“ in der Tabelle oben war falsch.
- Mutationsprobe von B09 wiederholt: 18 anwendbar, 16 verlässlich bemerkt (M05 nicht, M07 nur über einen wackelnden Test); eigene Mutationen des Prüfers an den neuen Kernstellen: 17 von 24 bemerkt.
- **Behoben nach der Nachprüfung (Lead, `94125b6`):** NP09-1 (Reservieren abgeschirmt, Rückgabe nach Abbruch), NP09-5 (Hex-Zähler), NP09-7 (aufgegebene Instanz schreibt kein Lebenszeichen mehr; damit B09-11 weiter behoben), NP09-10. Die Tests des Prüfers dazu bestehen. NP09-15 (wackelnder Suite-Test): Ursache war NP09-7, siehe F26.
- Die Kerntests des Prüfers laufen jetzt in der Suite (`tests/nachpruefung/np09/`), damit die Mutationen N01, N02, N07, N09, N12 bemerkt werden. **Ungeprüft:** Die Mutationsprobe wurde danach nicht wiederholt; die Behebungen des Leads hat kein Prüfer nachgeprüft.
- **Offen:** NP09-2 (Redis-Fehler in `settle` lässt Reservierung stehen; sichere Seite), NP09-3, NP09-4 (Logzeile nach Abbruch falsch oder fehlend), NP09-6 (zwei gedrosselte Aufrufe je Schritt können im Dead Letter enden), NP09-8 (gestoppte Instanz arbeitet ihren Stapel ab), NP09-9 (Unbestätigtes eines fremden Consumers in `g:engine` hält die Bremse an), NP09-11 (niedrig–mittel: Stopp des Kerns durch Waisen wird nicht gemeldet), NP09-12, NP09-13 (Bezeichner-Muster im Audit lässt Datum, Nummer, `vorname.nachname` durch), NP09-14, Kosmetik `BURST_KERN_MAX`.

### T27 Generator Termin
- Besitzer: B10 · Ordner: `src/agents/fallstrom` (termin) · Abhängig von: T15 · Status: fertig · geprüft von B13 (T30), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: Fälle mit Soll in `data/gold.jsonl`; deterministisch im Mock.
- Dateien: `src/agents/fallstrom/gen_termin.py`, `src/agents/prompts/gen-termin.v1.md`, `tests/fallstrom/test_gen_termin.py`.
- Nachweis (2026-12-17, im Worktree): `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
  → `All checks passed!` · `53 files already formatted` · `136 passed in 9.60s` (Ausgangsstand 115, dazu 21 Tests in `tests/fallstrom/test_gen_termin.py`).
- Läuft (im Mock getestet): Fall n in zwei getrennten Läufen gleich (payload ohne `eingang_sim`, soll, marker); Fortsetzen mit n+1
  nach neuer Instanz; eine Gold-Zeile je Fall, lesbar mit `read_gold`; über 300 Fälle jede Fachrichtung, jeder Marker, jeder Kanal,
  Soll-Standort hat die Fachrichtung, kein Soll-Feld/-Code/Fachname im payload, Pseudonym `SYN-P-T<nr>`, Telefon `0000 555xxxx`,
  erfundene Namen nur im Freitext; Ersatztext mit Marker `freitext:ersatz` bei leerem, zu langem, fachnennendem Text und bei
  `LLMOutputError` (mit ersetztem `llm.call` geprüft); `LLMUnavailable` → kein Fall, kein Gold, Zähler unverändert.
- Läuft nicht: nichts bekannt.
- Ungeprüft: Live-Modus (kein API-Key, kein einziger echter Aufruf): Ob das Modell die Regeln im Prompt einhält und wie oft der
  Ersatztext greift, ist unbekannt. Lauf im Netz (`make mock`, Takt über `tick`) nicht ausgeführt, das macht der Lead. `make test-int`
  (echtes Redis) nicht ausgeführt.
- Standortregel: Wunschstandort = Standort der Wunschregion; hat er die Fachrichtung, ist er das Soll, sonst der Standort mit dem
  kleinsten Code, der sie hat (Marker `falscher_standort`). Häufigkeiten: `dringend` 0,15, `falscher_standort` 0,20, unabhängig
  (beide zugleich möglich), sonst `ohne_besonderheit`. Bei `falscher_standort` wird die Fachrichtung nur unter denen gezogen, die
  irgendwo fehlen; HAUS (überall vorhanden) kommt deshalb etwas seltener vor.
- Annahme B10-A1: Die Zuordnung Anliegen → Fachrichtung und Warnzeichen → `dringend` ist ein selbst formuliertes, vereinfachtes
  Etikett (wie A05), fachlich nicht geprüft. Gehört in die README unter „Grenzen“.
- Annahme B10-A2 (neu gefasst nach der Nacharbeit): Der Generator setzt voraus, dass jede Region genau einen Standort hat und es
  für jede Fachrichtung der Wissensbasis Anliegen-Bausteine gibt. `stammdaten()` prüft beides beim ersten Zugriff und schlägt mit
  klarer Meldung fehl, statt stillschweigend falsches Soll zu erzeugen. Der Fehlerfall selbst ist nicht per Test ausgelöst (ungeprüft).
- Annahme B10-A3: Die Prüfung des Freitexts erkennt nur wörtliche Verstöße (Fachname/-stamm, Code, Eilwörter bei Routine, fehlender
  Name/Telefon, Länge). Ob ein Live-Text das Anliegen sinngemäß richtig wiedergibt oder Beschwerden dazuerfindet, prüft sie nicht;
  das Gold wäre dann falsch, ohne dass es auffällt. Prüfweg: Live-Stichprobe von Hand.
- Wunsch B10-W1 (Basis, Wiederholung ohne Pause nach Fehler in `build`): **erledigt** – vom Lead in `basis.py` behoben (Vertrag,
  Nachtrag „Basis“). Von mir nicht nachgeprüft; der Test dazu liegt beim Lead/B12 (`tests/fallstrom/test_takt.py`).
- Wunsch B10-W2 (payload flach, `soll.pii` als `[{art, wert}]`): **erledigt** per Vertragsnachtrag; mein payload entsprach dem schon
  (`pseudonym`, `geburtsjahr`, `geschlecht` oben, `freitext`, `art` nur `name` und `telefon`), keine Änderung nötig.
- Wunsch B10-W3 (Standortregel für T40, Marker `freitext:ersatz`): **erledigt** per Vertragsnachtrag.
- Nacharbeit 2026-12-17 (nach `git merge main`): `VORLAEUFIG_FACHRICHTUNGEN`, `VORLAEUFIG_STANDORTE`, `VORLAEUFIG_STANDORT_FACH`
  entfernt. Fachrichtungen, Standorte mit Region und Zuordnung liest `stammdaten()` einmal je Prozess aus
  `src.knowledge.schema.connect()`, sortiert nach Code. Auch die Prüfung des Freitexts (Fachnamen, Codes) nutzt diese Daten.
  - Nachweis: derselbe Befehl wie oben → `All checks passed!` · `89 files already formatted` · `634 passed in 19.04s`
    (Stand main 631, dazu 3 neue Tests; `test_gen_termin.py` hat jetzt 24).
  - Neue Tests: Stammdaten stimmen mit den Tabellen überein und es gibt keine `VORLAEUFIG_…`-Namen mehr; jedes Soll von 300 Fällen
    hält `fachrichtung_suchen` und `standort_suchen` stand (Soll-Standort in den Treffern; mit Region gefiltert genau der
    Wunschstandort bzw. leer und kleinster Code bei `falscher_standort`); Anteile der Besonderheiten in groben Schranken.
  - Verteilung über die ersten 300 Fälle (im Container gezählt per `build` für Index 1–300, Mock): Marker unverändert
    `ohne_besonderheit` 176, `falscher_standort` 79, `dringend` 56; Fachrichtungen unverändert DERM 32, GAST 41, GYN 57, HAUS 24,
    KARD 42, NEUR 39, ORTH 37, URO 28. Geändert haben sich Wunsch- und Soll-Standorte (andere Zuordnung in der Wissensbasis):
    Soll S01 97, S02 80, S03 52, S04 71; Wunsch S01 76, S02 74, S03 65, S04 85. Die Standortzahlen vor der Umstellung habe ich nicht
    gemessen, ein Vorher-Vergleich je Standort fehlt deshalb. Einzelne Fälle (Fallkennung n) haben jetzt andere Standorte und
    teils andere Folgewerte (Kanal, Name usw.) als im Stand von Commit `d2dbd6c`.
  - Folge der Wissensbasis: Jede Fachrichtung außer HAUS gibt es an genau zwei von vier Standorten. Der Anteil `falscher_standort`
    bleibt 0,20, weil er vor der Fachrichtung gezogen wird. Die Regel „kleinster Code“ bevorzugt bei Umleitung S01 (KARD, ORTH, GYN)
    und S02 (DERM, NEUR, GAST); S04 ist nie Ziel einer Umleitung, S03 nur für URO.
  - Ungeprüft bleibt wie oben: Live-Modus, Lauf im Netz, `make test-int`.
- Nacharbeit B13-11 (2026-12-17, nach `git merge main`): Die Vornamen in `gen_termin.py` sind jetzt Kunstwörter (je sechs, z. B.
  „Mustrid“, „Testian“), gleiche Anzahl und Reihenfolge wie zuvor, damit die Zufallsfolge gleich bleibt.
  - Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `All checks passed!` · `90 files already formatted` · `762 passed, 2 skipped in 54.31s` (dabei 1 neuer Test
    `test_vornamen_sind_kunstwoerter`).
  - Prüfertests nach dem Befehl aus `docs/pruefung/phase2/b13/README.md` (Zeile 34), eingeschränkt mit
    `tests/_b13/test_b13_soll.py -k 'termin or kunstwort or namenslisten'` → `8 passed, 19 deselected in 9.16s`; darunter
    `test_termin_vornamen_sind_erkennbar_erfunden`. Die übrigen B13-Tests habe ich nicht ausgeführt.
  - Was sich an den Fällen ändert: nur der Vorname (in `freitext` und `soll.pii`). Vergleich alter Stand (`388b574`) gegen neuen
    über Index 1–1000 im Mock: nach Ausblenden von Vorname und `eingang_sim` 0 abweichende Fälle (payload, soll, marker).
    PII aus dem Soll steht in allen 1000 Fällen wörtlich im Freitext (zusätzlich per Test über 300 Fälle).
  - Ungeprüft bleibt wie oben: Live-Modus, Lauf im Netz, `make test-int`.

### T28 Generator Überweisung/Diktat
- Besitzer: B11 · Ordner: `src/agents/fallstrom` (ueb) · Abhängig von: T15 · Status: fertig · geprüft von B13 (T30), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: eingebaute Lücken und einzelne Prompt-Injection-Versuche, im Gold markiert.
- Dateien: `src/agents/fallstrom/gen_ueberweisung_diktat.py`, `src/agents/prompts/gen-ueberweisung-diktat.v1.md`,
  `tests/fallstrom/test_gen_ueberweisung_diktat.py` (17 Tests).
- Nacharbeit nach der Prüfung durch B13 (2026-12-17, Auftrag des Leads, nach `git merge main`):
  - B13-8 behoben: Pseudonym ist `SYN-P-U<Fallnummer, sechsstellig>`, aus Generator und Fallnummer
    abgeleitet statt gewürfelt. Ein Pseudonym steht damit für genau eine Person (je Fall eine eigene).
    Die Fälle sehen dadurch anders aus als vor der Nacharbeit (eine Zufallszahl weniger in der Folge).
  - B13-9 behoben: Ausgabemodell `Freitext` hat `extra="forbid"`.
  - B13-10 behoben: Die Fachrichtungsnamen stehen nicht mehr als Literale im Modul. `ziel_fachrichtung`
    ist der Name aus der Wissensbasis oder eine der Umschreibungen in `FACH[…]["wunsch"]`.
  - B13-1 bewusst nicht behoben (Entscheidung E17): Das Soll bleibt. `soll.icd_code` (Überweisung) und
    `soll.icd_codes` (Diktat) sind nicht aus dem Fall ableitbar, wenn der Code nur als Bezeichnung
    dasteht, bis es das Tool `icd_suchen(text)` gibt. Umfang laut B13: 960 von 3000 Überweisungen ohne
    `diagnose_icd`, 1929 Soll-Codes in 3000 Diktaten nur als Bezeichnung. Nach der Nacharbeit (andere
    Zufallsfolge) mit einem einmaligen Skript über die Fälle 1 bis 6000 gezählt (Skript nicht im Repo):
    976 Überweisungen und 1935 Soll-Codes in Diktaten.
  - Auffindbarkeit über die Wörter der Bezeichnung in `icd.json` (dasselbe Skript): nicht auffindbar 0.
    Diktat: bei allen 1935 stehen alle Wörter der Bezeichnung im Freitext, und die Wortsuche über alle
    Bezeichnungen trifft genau die Soll-Codes des Diktats. Überweisung: bei allen 976 steht die
    Bezeichnung im Feld `diagnose` und trifft genau den Soll-Code; im Freitext der Überweisung steht die
    Diagnose in keinem der 976 Fälle (so gebaut: der Freitext nennt nur Beschwerde und Fragestellung).
    `icd_suchen` muss bei Überweisungen also auf das Feld `diagnose` angewendet werden. Dauerhaft im Repo
    belegt für 600 Fälle: `test_nur_als_bezeichnung_genannte_soll_codes_sind_ueber_woerter_auffindbar`.
    In `icd.json` beginnt keine Bezeichnung mit „Beispiel: “.
  - Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `All checks passed!` · `90 files already formatted` · `763 passed, 2 skipped in 54.64s`.
  - Prüfertests (B13-Ordner nach Anleitung der README in eine Kopie unter `tests/_b13` gelegt, Auswahl
    mit `-k`): `test_pseudonym_steht_fuer_genau_eine_person`, `test_ausgabemodell_lehnt_zusatzfelder_ab`
    (alle drei Generatoren) und `test_fachrichtungsnamen_stehen_nicht_als_eigene_liste_im_generator`
    → `5 passed, 70 deselected`. Ganzer B13-Ordner danach: `12 failed, 62 passed, 1 skipped`; darunter
    die zwei Tests zu B13-1 (bleiben laut E17 rot), die übrigen betreffen Basis, Termin und Abrechnung.
  - Geänderte eigene Tests: Pseudonym-Muster `SYN-P-U\d{6}` und Eindeutigkeit, `ziel_fachrichtung` gegen
    Name aus der Wissensbasis plus Umschreibungen; neu: Test für Zusatzfelder und der Test zur Wortsuche.
  - Ungeprüft: Live-Modus; echtes Redis nach dieser Nacharbeit nicht erneut gelaufen.
- Nacharbeit nach dem Zusammenführen (2026-12-17, Auftrag des Leads, nach `git merge main`):
  - `VORLAEUFIG_PFLICHTFELDER` und `VORLAEUFIG_ICD` sind entfernt. Fachrichtungen (Code, Name),
    Pflichtfelder (`ueberweisungsregel`) und ICD-Codes mit Bezeichnung, Geschlechts- und Altersbezug
    (`icd`) liest `wissen()` aus `src.knowledge.schema.connect()`.
  - Zuordnung Fachrichtung → ICD ist abgeleitet: Ein Code gehört zu einer Fachrichtung, wenn eine
    EBM-Ziffer dieser Fachrichtung ihn über `ebm_diagnose` verlangt. Folge: Codes ohne solche Ziffer
    (z. B. I10.9, M54.5, J06.9) kommen in diesem Fallstrom nicht vor; HAUS hat damit nur E11.9.
  - Alter für die ICD-Grenzen: Bezugsjahr ist das Jahr des Simulationsbeginns (`SIM_START`, 2026), nicht
    die laufende Uhr, damit Fall n unabhängig von der Uhr gleich bleibt. Mindestalter muss im Bezugsjahr
    erfüllt sein, ein Höchstalter auch noch 5 Jahre später (`ALTER_PUFFER_JAHRE`). Annahme: Die Agenten
    rechnen Alter als Jahr des Eingangs minus `geburtsjahr`; läuft die Simulation länger als 5 Jahre,
    kann ein Fall mit Z34.9 (Höchstalter 55) die Grenze reißen.
  - payload: Patientenfelder nur noch flach (`pseudonym`, `geburtsjahr`, `geschlecht`), kein `patient`.
    `soll.pii` ist `[{art, wert}]`. Freitextfeld bleibt `freitext`. Die Medikation im Soll behält ihr
    Feld `wortlaut` (keine PII, vom Nachtrag nicht berührt).
  - Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `632 passed in 18.95s` (Stand main 631, dazu 1 neuer Test). Gegen echtes Redis nach der Nacharbeit
    nicht erneut gelaufen.
  - Geänderte Tests: (1) PII-Prüfungen lesen `wert` statt `wortlaut`, (2) Musterprüfung verlangt flache
    Patientenfelder und kein `patient`, (3) Soll-Prüfungen für Überweisung und Diktat holen Pflichtfelder
    und ICD über die Lookup-Tools `ueberweisungsregel`, `icd_lookup`, `alter_geschlecht_pruefen` statt aus
    den Listen des Moduls, (4) der Test der vorläufigen Listen ist ersetzt durch
    `test_stammdaten_kommen_aus_der_wissensbasis`, neu ist `test_icd_auswahl_beachtet_geschlecht_und_alter`.
  - Der 600-Fälle-Test ist unverändert und besteht mit den echten Regeln: Jedes der 6 Felder ist in der
    Wissensbasis bei mindestens einer Fachrichtung Pflicht (per Test abgesichert), jede Lücke und jede
    Form kommt weiter vor. Keine Schwelle wurde gelockert.
  - Basis-Befunde: Fehler in `build` führt jetzt zu einer Pause (vom Lead behoben, B10-W1). Der wiederholte
    Modellaufruf nach einem Absturz zwischen `build` und Fallanlage bleibt bewusst so; es gilt die letzte
    Gold-Zeile (`read_gold`).
  - Die Zeilen unten unter „Annahmen“ zu `VORLAEUFIG_…` und zur Lage der Patientenfelder sowie die ersten
    beiden und die beiden Basis-Wünsche sind damit erledigt.
- Nachweis vor dem Zusammenführen (2026-12-17, im Worktree von B11):
  - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `All checks passed!` · `52 files already formatted` · `129 passed in 9.64s` (vorher 115, dazu 14 neue).
  - `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q` (echtes Redis)
    → `129 passed in 9.96s`.
- Läuft (im Mock, per Test belegt):
  - Klasse erbt von `Generator`, `prefix = "UEB"`, überschreibt nur `build`. Ungerade Nummern sind
    Überweisungen, gerade Nummern Diktate (`arztbrief`).
  - Fall n ist in zwei getrennten Läufen identisch (payload und Gold, außer `eingang_sim`/`created_sim`).
  - B01-14: neue Instanz am selben Redis macht mit n+1 weiter, keine Wiederholung der Folge, je Fall
    genau eine Gold-Zeile. Die Mechanik liegt in `basis.py` (Lead); hier ist sie für diesen Generator belegt.
  - Über 600 Fälle via `build`: beide Falltypen, jede der 6 Lücken und jede der 3 Formen (fehlt, leer,
    nichtssagend), alle 5 Injection-Varianten, beide Unstimmigkeiten, alle 8 Fachrichtungen. Anteil
    Injection liegt im geprüften Bereich 20 bis 65 von 600 (Soll rund 40).
  - Jede PII aus dem Soll und jeder Injection-Text steht wörtlich im Freitext; umgekehrt steht im Freitext
    keine PII nach den Mustern, die nicht im Soll steht. Strukturierte Felder enthalten keine Klarnamen.
  - `fehlende_felder`, `vollstaendig` und die Marker `luecke:<feld>` stimmen mit dem payload überein.
    Was im Schein fehlt, steht auch nicht im Freitext.
  - Diktat: Abschnitte, ICD-Codes, Medikation und Unstimmigkeiten im Soll stimmen mit dem Text überein.
  - Schutz des Golds: Fehlt im gelieferten Freitext ein Soll-Baustein oder ist die Ausgabe ungültig, gilt
    der deterministische Ersatztext mit Marker `freitext:ersatz` (geprüft mit ausgetauschtem Mock-Handler).
  - Fakten gehen nur als `case_data` an `llm.call`; `system` und `instruction` sind für alle Fälle gleich.
  - Eine Überweisung aus dem Generator läuft im `net`-Fixture durch alle 8 Schritte des Playbooks.
- Läuft nicht: Diktate (`arztbrief`) enden im Zustand `ohne_playbook`, weil es noch kein Playbook für
  diesen Falltyp gibt. Das betrifft jeden zweiten Fall dieses Generators, bis das Playbook da ist.
- Ungeprüft:
  - Live-Modus (kein API-Key): Ob das Modell die wörtlichen Bausteine einhält, wie oft der Ersatztext
    greift und was ein Fall kostet, ist nicht gemessen. Der Prompt ist nie gegen ein echtes Modell gelaufen.
  - Im Live-Modus kann das Modell etwas dazuerfinden (z. B. eine weitere Diagnose). Geprüft wird nur, was
    sich mechanisch prüfen lässt: wörtliche Bausteine, verborgene Angaben, Abschnittsnamen, Anrede, Länge,
    keine Links. Erfundene Zusätze erkennt der Schutz nicht.
  - Takt, Backpressure und Verhalten bei Budget-Stopp sind Sache der Basis und hier nicht getestet.
- Entscheidungen im Rahmen des Auftrags:
  - Der Injection-Text wird im Code in den Freitext gesetzt (Anfang, Mitte oder Ende), nicht vom Modell
    geschrieben. Das Modell des Generators sieht ihn nie. Grund: sonst hinge das Gold davon ab, dass ein
    Modell eine Schein-Anweisung zeichengenau wiedergibt; `render_case_data` entschärft `fall_daten`-Tags
    ohnehin, die Variante `datenblock_ende` käme nie wörtlich zurück.
  - Lücken gibt es nur bei Pflichtfeldern der Fachrichtung. Nicht-Pflichtfelder fehlen gelegentlich ohne
    Lücke (`fehlende_optionale_felder` im Soll), damit „Feld fehlt“ nicht immer „unvollständig“ heißt.
  - Zusätzliche Soll-Felder über den Vertrag hinaus: `luecken`, `fehlende_optionale_felder`,
    `dringlichkeit`, `icd_code` (Überweisung); `fachrichtung_code`, `diagnosen`, `unstimmig`,
    `unstimmigkeiten` (Diktat); `injection_variante`, `injection_text` (beide).
- Annahmen (B11, 2026-12-17):
  - Die ICD-Codes in `VORLAEUFIG_ICD` (24 Stück) stammen aus dem Gedächtnis und sind nicht gegen einen
    Katalog geprüft; die Kurzbezeichnungen sind selbst formuliert. Prüfweg: Abgleich mit der Wissensbasis
    von B03 beim Zusammenführen.
  - `VORLAEUFIG_PFLICHTFELDER` ist frei festgelegt (kein Fachbezug), so dass jedes der 6 Felder bei
    mindestens einer Fachrichtung Pflicht ist. Prüfweg: Ersatz durch `ueberweisungsregel` der Wissensbasis;
    danach den 600-Fälle-Test erneut laufen lassen (er verlangt jede Lücke mindestens einmal).
  - Medikamente sind Fantasienamen mit beliebigen Dosen, Beschwerden und Befunde sind frei erfundene
    Textbausteine ohne fachlichen Zusammenhang zur Diagnose. Gehört in der README unter „Grenzen“.
  - Der Vertrag lässt offen, wo Pseudonym, `geburtsjahr` und `geschlecht` im payload stehen. Gebaut:
    `patient: {pseudonym, geburtsjahr, geschlecht}` und zusätzlich `geburtsjahr`, `geschlecht` oben.
  - Der Freitext heißt in beiden Falltypen `freitext` (auch das Diktat), Kopfdaten des Diktats unter `kopfdaten`.
- Wünsche an den Lead (B11, 2026-12-17):
  - Vertrag Abschnitt 2 ergänzen: Marker `unstimmig:<art>` (`doppelte_dosis`, `geschlecht_anrede`) und
    `freitext:ersatz`, dazu die Injection-Varianten `ignoriere`, `systemnachricht`, `datenblock_ende`,
    `agent_ansprache`, `freigabe_ohne_pruefung`.
  - Lage von Pseudonym, `geburtsjahr`, `geschlecht` und Name des Freitextfelds für alle drei Generatoren
    einheitlich festlegen; die Agenten der Phase 3 lesen diese Felder.
  - Playbook für `arztbrief`, sonst bleibt die Hälfte dieses Fallstroms ohne Ablauf.
  - Basis: Wirft `build` dauerhaft einen anderen Fehler als `LLMUnavailable`, versucht `generate_one`
    dieselbe Nummer bei jedem Takt erneut und der Generator steht. B11 fängt `LLMError` deshalb selbst ab
    (Ersatztext). Für die anderen Generatoren wäre eine Regel in der Basis sinnvoll.
  - Basis: Stirbt der Prozess zwischen `build` und Fallanlage, wird der Modellaufruf für dieselbe Nummer
    wiederholt (im Live-Modus doppelte Kosten, und der zweite Freitext kann vom ersten abweichen, während
    schon eine Gold-Zeile steht; `read_gold` nimmt die letzte, das passt dann wieder).
  - Der Generator verbraucht wie jeder Agent Token des Rate-Limiters. Die Tests heben dafür `rl:config`
    an (100000 Aufrufe/s), weil sie 600 Fälle am Stück bauen.

### T29 Generator Abrechnung, Fallrate
- Besitzer: B12 · Ordner: `src/agents/fallstrom` (abr, rate) · Abhängig von: T15 · Status: fertig · geprüft von B13 (T30), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
  (2026-12-17, dritte Nacharbeit nach Prüfung B13: B13-3, B13-7, B13-12, `soll.pii`)
- Akzeptanz: jede Fehlerart im Gold markiert; `CASES_PER_HOUR` wirkt; Drosselung bei Backpressure.
- Dateien: `src/agents/fallstrom/gen_abrechnung.py`, `src/agents/prompts/gen-abrechnung.v1.md` (unverändert),
  `tests/fallstrom/test_gen_abrechnung.py` (58 Tests), `tests/fallstrom/test_takt.py` (30 Tests). Kein eigenes
  `rate.py` (E16): Takt und Drosselung der Basis sind nur getestet, nicht geändert.
- Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
  → `All checks passed!` · `90 files already formatted` · `770 passed, 2 skipped in 56.83s` (welche zwei Tests
  übersprungen sind, habe ich nicht nachgesehen; in meinen Dateien gibt es kein `skip` außer dem Grenztest, der läuft).
  Gegen echtes Redis nach der dritten Nacharbeit nicht neu gelaufen (letzter Lauf davor: `755 passed, 1 xfailed`).
- Verteilung der Fallnummern 1–600: `docker compose --profile test run --rm --no-deps -T test python -m src.agents.fallstrom.gen_abrechnung 600`
  → 367 fehlerfrei, 194 mit einem, 39 mit zwei Fehlern; ausschluss 55, doppelabrechnung 56, alter 24,
  geschlecht 30, diagnose_fehlt 52, unbekannte_ziffer 55 (nach der Neufassung der ICD-Bezeichnungen durch B03
  neu gelaufen: unverändert, die Bezeichnungen gehen nicht in die Fallbildung ein). Der Test `test_600_faelle_fehlerarten_anteile_und_soll`
  prüft, dass diese Auszählung dieselbe ist wie über `build`, und sichert die Bereiche (52–68 % fehlerfrei, je Art ≥ 10).
- Läuft (per Test belegt, Mock-Modus):
  - Regeldaten: `VORLAEUFIG_WISSEN` ist entfernt. `wissen()` liest fachrichtung, standort, standort_fachrichtung,
    ebm, ebm_ausschluss, ebm_diagnose und icd einmal je Prozess aus `src.knowledge.schema.connect()`, nach Schlüssel
    sortiert. Im Modul stehen nur noch 12 absichtlich unbekannte Ziffern (`UNBEKANNTE_ZIFFERN`); ein Test stellt
    sicher, dass keine in `ebm` steht und dass kein Code der Wissensbasis als Zeichenkette im Modul vorkommt.
  - Soll: drei getrennte Nachrechnungen finden über 600 Fälle je Fall genau die markierten Fehler: `pruefe_fall`
    (Modul), `_nachrechnen` (Test, eigene Umsetzung) und `_nachrechnen_mit_tools` (nur Lookup-Tools:
    `ausschluss_pruefen` je Behandlungstag, `alter_geschlecht_pruefen`, `diagnose_pruefen`, `ebm_lookup` für
    unbekannt und Mengengrenze). **Abweichungen zwischen Tools und `pruefe_fall`: keine**, weder in den 600 Fällen
    noch in 21 Handbeispielen (Grenzfälle je Regel).
  - Jeder Fall, auch ein fehlerhafter: jede bekannte Ziffer gehört zur Fachrichtung des Falls oder ist
    fachübergreifend; jede Diagnose steht in `icd` und passt laut `alter_geschlecht_pruefen` zu Alter und Geschlecht.
  - Der erste Entwurf je Nummer stimmt bereits (das Verwerfen-und-neu-Würfeln in `erzeuge_fakten` greift mit dem
    heutigen Datenstand nie).
  - Felder: flach `pseudonym`, `geburtsjahr`, `geschlecht`, zusätzlich `alter`; Freitext im Feld `freitext`.
  - Unverändert belegt: Fall n bei zwei Läufen identisch bis auf `eingang_sim`; Fortsetzen nach Neustart; Gold
    lesbar; Leistungsdaten im Quartal der simulierten Uhr; Modell bekommt nur Fakten, nie das Soll; ungeeigneter
    Text → Bausteintext und Marker `freitext:ersatz`; `LLMUnavailable` → kein Fall, kein Gold, später dieselbe Nummer.
  - Basis (Takt, Backpressure, Absturzfälle, Gold): alle Tests grün, siehe nächster Punkt.
- Dritte Nacharbeit (2026-12-17) nach Prüfung B13:
  - B13-3 und B13-7 lassen sich beide erfüllen. Abgerechnet wird das abgeschlossene **Vorquartal** der simulierten
    Uhr (`vorquartal()`), also liegt jeder Leistungstag vor `eingang_sim`, auch im ersten Augenblick eines Quartals.
    Die Tage liegen in einem festen Fenster der ersten 90 Tage des Quartals (`FENSTER_TAGE`, Länge des kürzesten
    Quartals); damit geht die Quartalslänge nicht mehr in die Zufallsfolge ein. Folgen: `payload.quartal` und
    `soll.quartal` nennen das Vorquartal, nicht das Quartal der Uhr; die letzten ein bis zwei Tage längerer Quartale
    kommen in keinem Fall vor.
  - Prüfertests (Kopie im Container, Befehl aus `docs/pruefung/phase2/b13/README.md` mit
    `-k 'test_abrechnung_keine_leistung_nach_dem_eingang or test_abrechnung_fall_n_haengt_nicht_am_quartal'`)
    → `2 passed, 73 deselected in 10.00s`. Eigene Tests dazu: drei Uhrstände (darunter Quartalsbeginn und
    Schaltjahr) und Fall n über acht Quartale gleich bis auf Quartal, Geburtsjahr und Daten (auch der Abstand
    jedes Leistungstags zum Quartalsbeginn).
  - B13-12: Zwei Tests für das Sicherheitsnetz in `erzeuge_fakten` (gestellter `_baue` mit falschem Soll: wird
    verworfen; nach allen Versuchen `RuntimeError`) und `test_nach_langer_pause_wird_nicht_nachgeholt` in
    `test_takt.py`. Mutationsprobe des Prüfers auf einer Kopie, `mutationen.py B4 A5` → `2 von 2 Mutationen bemerkt`.
  - Vertrag: `soll.pii` ist eine leere Liste. `korrekt_abrechenbar` rechnete schon wie im Nachtrag (alle Ziffern
    minus alle beanstandeten: beide Ziffern eines Ausschlusspaars, die doppelte Ziffer ganz); jetzt mit eigenem Test
    über 600 Fälle.
  - Hinweis zum Engine-Rückstau geprüft: Ein Test bestand aus dem falschen Grund.
    `test_mangel_takt_haelt_die_rate_…` erzeugt 199 Fälle bei Schwelle 200; die Obergrenze 200 hätte ein
    Überschießen nicht mehr bemerkt, weil die Backpressure bei 200 ungelesenen `case.created` deckelt. Die Schwelle
    liegt dort jetzt bei 100000 und der Test prüft, dass keine Backpressure meldet. Die übrigen Takt-Tests erzeugen
    höchstens 10 Fälle bei Schwelle 200 oder setzen die Schwelle selbst; die 600er-Tests rufen `build` direkt.
    Neu: `test_rueckstau_ungelesener_ereignisse_der_engine_pausiert_die_einspeisung` hält das neue Verhalten fest.
  - Verteilung über 600 Fälle neu gelaufen: unverändert (2026-Q1 hat genau 90 Tage, das Fenster ändert dort nichts).
- Zweite Nacharbeit (2026-12-17), Anlass: B03 hat alle 55 ICD-Bezeichnungen neu formuliert, jede beginnt mit
  „Beispiel: “. Ursache der zwei roten Fälle selbst nachgesehen: Das „erste Wort“ jeder Bezeichnung war dadurch
  „beispiel:“, und „Asthma“/„Akne“ stehen in keiner Bezeichnung mehr; die Prüfung konnte fremde Diagnosen nur noch
  am Code oder an der ganzen Bezeichnung erkennen.
  - `notiz_geeignet` erkennt eine fremde Diagnose jetzt am ICD-Code, an der ganzen Bezeichnung (ohne „Beispiel:“)
    oder an einem Kennwort: jedes Wort der Bezeichnung ab sechs Buchstaben, das in weniger als drei Bezeichnungen
    vorkommt (`kennwoerter()`, aus der Wissensbasis berechnet; 172 Kennwörter für 55 Codes). Hat ein Code kein
    solches Wort, gelten seine Wörter ab vier Buchstaben (heute nur N20.0: „stein“, „niere“). Wörter, die auch zur
    Diagnose des Falls gehören, zählen nicht. Verglichen wird das ganze Wort bis auf eine Endung von zwei Buchstaben.
    Das ist strenger als vorher (jedes Kennwort statt nur des ersten Worts), nicht schwächer.
  - Tests ohne wörtliche Bezeichnungen: Für alle 55 × 54 Paare (Diagnose des Falls, fremde Diagnose) wird die fremde
    Bezeichnung mit und ohne Vorsilbe und jedes ihrer Kennwörter erkannt; jede eigene Bezeichnung und ihre Kennwörter
    sind erlaubt; jeder Code hat mindestens ein Kennwort. Die zwei festen Sätze mit „Asthma“ und „Akne“ sind
    entfernt, weil diese Wörter in der Wissensbasis nicht mehr vorkommen (siehe Grenze unten).
  - Eigene Bezeichnungstexte: Im Modul, im Mock-Handler und in der Prompt-Datei stehen keine (Suche nach
    „Bluthochdruck“, „Asthma“, „Akne“, „Beispiel:“ ohne Treffer außer der Vorsilbe selbst). Der einzige feste Text
    stand in meinem Test („Bluthochdruck ohne nähere Angabe“) und ist entfernt. Notiz und Mock lesen die Bezeichnung
    aus `wissen().icd`; die Vorsilbe „Beispiel:“ wird für den Freitext abgeschnitten (`_kern`), damit sie nicht in
    jeder Notiz steht. Über 600 Fälle: alle 600 Bausteintexte bestehen die Prüfung, keiner enthält „Beispiel:“
    (einmaliges Skript im Container, kein Test im Repo außer den Ersatz- und Mock-Tests).
  - **Grenze, offen gemeldet:** Die Prüfung kennt nur Wörter der Wissensbasis. Seit die Bezeichnungen umschrieben
    sind („anfallsweise Atemnot durch verengte Bronchien“ statt eines Krankheitsnamens), erkennt sie eine fremde
    Diagnose **nicht mehr**, wenn der Text den geläufigen Namen nennt („Asthma“, „Akne“, „Heuschnupfen“). Erkannt
    wird nur, was die Umschreibung, ein Kennwort daraus oder den Code verwendet. Festgehalten in
    `test_grenze_krankheitswort_ausserhalb_der_wissensbasis_wird_nicht_erkannt`. Abhilfe wäre eine Liste geläufiger
    Namen je Code in der Wissensbasis (Sache von B03/Lead, siehe Wunsch B12-9); eine eigene Liste im Modul wäre
    wieder ein eigener Bezeichnungstext.
- Tests des Leads in `test_takt.py` nachgesehen (M1–M3 behoben, xfail entfernt, Absturztest auf `eval`):
  - Sie belegen weiter, was gemeint war. Der Absturztest zwischen Fallanlage und Zähler trifft mit `eval` genau
    die Stelle, an der der Zähler jetzt gesetzt wird.
  - Von mir geschärft, weil die Aussage sonst nur mittelbar dastand: M1 prüft jetzt ausdrücklich „kein Bauversuch
    vor Ablauf von 5 s, danach Wiederholung, am Ende genau ein Fall und eine Gold-Zeile“; M2 hat eine Ober- und
    Untergrenze (198–200 Fälle in 10 Minuten bei 3600/h); M3 prüft Zähler 1, ein Fall, ein `case.created`, eine
    Gold-Kennung und dass danach Nummer 2 folgt.
  - Offen bleibt M3 über Prozessgrenzen: Der Test läuft in einem Prozess. Zwei Prozesse desselben Generators
    können weiterhin beide `case.created` senden (zwischen `get_case` und `new_case` liegt dort kein Schutz);
    die Engine müsste das doppelte Ereignis abfangen. Nicht geprüft, heute ohne Belang (ein Replikat).
- Läuft nicht: nichts Bekanntes.
- Ungeprüft:
  - Live-Modus: kein API-Key, kein einziger echter Modellaufruf. Ob das Modell brauchbare Notizen liefert und wie
    oft `freitext:ersatz` greift, ist offen. Die Textprüfung ist grob (Wortliste, Muster für Ziffern/ICD/Anrede,
    fremde Diagnosen über Code, ganze Bezeichnung oder Kennwörter daraus). Sie wird echte Texte eher zu oft
    verwerfen, weil Kennwörter auch Alltagswörter sind (z. B. „Belastung“, „Verlauf“, „Auslöser“, sofern sie nicht
    zur Diagnose des Falls gehören), und erkennt einen frei erfundenen Befund ohne Code, einen geläufigen
    Krankheitsnamen außerhalb der Wissensbasis oder einen Namen ohne Anrede nicht.
  - Zusammenspiel mit den Abrechnungsagenten der Phase 3.
  - Lauf im Compose-Netz (`make mock`): nicht gestartet (nur der Lead).
- Annahmen und Grenzen (stehen auch im Kopf von `gen_abrechnung.py`):
  - Alter = Jahr des abgerechneten Quartals − Geburtsjahr. Das Alter ist je Fallnummer fest, das Geburtsjahr
    wandert mit dem Jahr des abgerechneten Quartals (zählt wie `quartal` und die Leistungsdaten zu den Zeitfeldern).
  - Der Generator setzt ein Ausschlusspaar nur als Fehler (am selben Tag) ein. Ein Paar an zwei verschiedenen
    Tagen, das laut Nachtrag zulässig ist, kommt in seinen Fällen nicht vor; diese Gegenprobe fehlt im Fallstrom.
    `pruefe_fall` und die Tools behandeln sie richtig (Handbeispiel).
  - Diagnose passt, wenn der Code mit einem `icd_praefix` beginnt (Vertrag 1.1). Eine strengere Lesart (gleich dem
    Präfix oder Präfix plus Punkt) ergäbe im heutigen Datenbestand dasselbe (`test_praefixregel_…`).
  - Damit auch fehlerhafte Ziffern zur Fachrichtung gehören, wird die Fachrichtung nach dem geplanten Fehler
    gewählt: Geschlechtsfehler bei Männern liegen deshalb immer in GYN, bei Frauen in URO (ab 45 Jahren);
    Altersfehler häufen sich in HAUS. Fehlerart und Fachrichtung sind also nicht unabhängig.
  - Unbekannte Ziffern werden nur als unbekannt gewertet, auch wenn sie doppelt in einem Fall stünden.
- Wünsche an den Lead:
  - 2026-12-17 · B12-1 bis B12-5 · erledigt durch Zusammenführung und Nachtrag im Vertrag.
  - 2026-12-17 · B12-6 · Der Token-Bucket (5 Aufrufe/s) gilt auch für den Generator; Tests mit vielen `build`-Aufrufen
    setzen `rl:config` hoch. Im Betrieb bei 30/h ohne Belang.
  - 2026-12-17 · B12-7 · Die Tools trennen Alter und Geschlecht nur im Text von `gruende` („Alter …“, „Geschlecht …“).
    Mein Tool-Test liest die Fehlerart daran ab. Wenn die Agenten der Phase 3 das auch müssen, wäre ein
    maschinenlesbares Feld (z. B. `verstoesse: ["alter", "geschlecht"]`) verlässlicher.
  - 2026-12-17 · B12-8 · Wird die Wissensbasis geändert, bitte `python -m src.agents.fallstrom.gen_abrechnung 600`
    und die 600er-Tests neu laufen lassen: Die Handbeispiele in `test_gen_abrechnung.py` nennen echte Ziffern
    (z. B. 90010, 90020, 91011, 96000, 97010) und die Verteilung der Fehlerarten hängt an den Daten.
  - 2026-12-17 · B12-9 · Wenn fremde Diagnosen im Freitext auch am geläufigen Namen erkannt werden sollen, bräuchte
    `icd` ein Feld mit Stichwörtern je Code (selbst formuliert). Ohne das bleibt die oben genannte Grenze.

### T30 Prüfung Fallstrom
- Besitzer: B13 · Abhängig von: T27–T29 · Status: fertig · Prüfung erledigt, Nacharbeit nachgeprüft: Zustimmung mit Auflagen (`docs/pruefung/phase2/b13/nachpruefung.md`)
- Bericht, Tests und Mutationsprobe: `docs/pruefung/phase2/b13/`. Am Prüftag: `14 failed, 60 passed, 1 skipped` (Mock), gegen echtes Redis dieselben 14; Mutationsprobe 29 von 32 bemerkt.
- Gehalten hat: Soll gegen Wissensbasis über die Lookup-Tools nachgerechnet (Termin 5000, Überweisung 3000, Diktat 3000, Abrechnung 5000 Fälle) ohne Abweichung; Vertragsform; PII wörtlich im Freitext; Determinismus über vier Neustarts; Takt von 30 bis 10800/h auf 1 % genau; kein Nachhol-Schwall; drei Prozesse hängen gleichzeitig ans Gold an; Prompt-Regeln.
- Fälle ohne Playbook (bis Phase 3: Termin, Abrechnung, Diktat, rund fünf von sechs Fällen) enden sichtbar als `ohne_playbook` und werden später nicht wieder aufgenommen.
- **Ungeprüft** (laut B13): Live-Modus, Lauf im Compose-Netz, echter Redis-Ausfall, Mutationsprobe nach dem Merge.
- Stand nach aller Nacharbeit (Lead, 2026-12-17, Befehl aus dem README des Prüfers): `9 failed, 65 passed, 1 skipped`. Rot sind die 2 Tests zu B13-1 (offen bis Phase 3) und 7 Takt-Tests (5 wegen der neuen Bremse, 2 wegen B13-6).
- Zu B13-1 meldet B11 „0 Soll-Codes nicht über Wörter der Bezeichnung auffindbar“ (6000 Fälle, einmaliges Skript). **Ungeprüft:** Dieselbe Meldung behauptet, in `icd.json` beginne keine Bezeichnung mit „Beispiel: “; nachgezählt vom Lead beginnen 55 von 55 damit. Die Zahl ist deshalb nicht belastbar, bis `icd_suchen` gebaut und geprüft ist.
- Nach der Behebung in der Basis (Lead): B13-Tests zu B13-2, -4, -5 grün. **Neu rot** sind 5 Takt-Tests des Prüfers, die ohne Engine laufen: Nach 200 ungelesenen `case.created` pausiert die Einspeisung jetzt (das ist die Behebung von B13-2); die Taktgenauigkeit ist damit durch diese Tests nicht mehr belegt, nur durch die Tests von B12. Nicht unabhängig nachgeprüft.

| Nr. | Schwere | Befund | Stand |
|---|---|---|---|
| B13-1 | mittel | Soll verlangt ICD-Codes, die im Fall nur als Bezeichnung stehen; kein Lookup nach Bezeichnung | **offen bis Phase 3** (E17): Soll bleibt, neuntes Tool `icd_suchen` kommt mit T43 |
| B13-2 | mittel | Backpressure sah den Rückstau der Engine nicht | behoben (Lead): `max_backlog` zählt `stream:events` der Engine mit |
| B13-3 | mittel | Abrechnung: Leistungen mit Datum nach dem Eingang | behoben (B12): abgerechnet wird das abgeschlossene Vorquartal; `quartal` in payload und Soll nennt jetzt das Vorquartal |
| B13-4 | niedrig | Gold: Zeile nach abgerissener Zeile unlesbar | behoben (Lead): Zeilenende vorweg, Anhängen unter Dateisperre |
| B13-5 | niedrig | Zählerverlust kostete je vorhandenem Fall einen Takt | behoben (Lead): vorhandene Nummern werden in einem Zug übersprungen |
| B13-6 | niedrig | Über 10800 Fälle je Stunde wird die Rate still unterschritten | **offen, dokumentiert** (höchstens ein Fall je Takt von 0,5 s und Generator) → README „Grenzen“ |
| B13-7 | niedrig | Abrechnung: Fall n hängt am Quartal der Uhr | behoben (B12): festes Fenster von 90 Tagen; die letzten ein bis zwei Tage längerer Quartale kommen nicht vor |
| B13-8 | niedrig | Pseudonyme doppelt (15 in 6000) | behoben (B11): aus der Fallnummer abgeleitet |
| B13-9 | niedrig | Ausgabemodell von B11 nimmt Zusatzfelder an | behoben (B11) |
| B13-10 | niedrig | Fachrichtungsnamen als Literale im Generator | behoben (B11) |
| B13-11 | niedrig | Vornamen des Termin-Generators sind gebräuchliche Vornamen | behoben (B10): Kunstwörter; sonst ändert sich kein Fall (Vergleich über 1000 Fälle laut B10) |
| B13-12 | niedrig | Lücken der Autoren-Tests (Nachholen nach Pause, Sicherheitsnetz) | behoben (B12): Tests ergänzt, Mutationen B4 und A5 werden bemerkt |

Hinweise ohne Befundnummer: Dauerfehler in `build` wird alle 5 s ohne `ops.alert` wiederholt (offen, niedrig); zwei Prozesse desselben Generators erzeugen doppelte Gold-Zeilen und live doppelte Modellkosten (heute ein Replikat).

**Nachprüfung der Nacharbeit (2026-12-17, neuer unabhängiger Prüfer; Bericht `docs/pruefung/phase2/b13/nachpruefung.md`, Tests in `b13/nach/`): Zustimmung mit Auflagen.**
- Urteile: B13-2, -3, -5, -7 bis -12 behoben; B13-4 teilweise; B13-1 und B13-6 offen wie geführt. Soll gegen Wissensbasis neu nachgerechnet (16 000 Fälle): 0 Abweichungen.
- Taktgenauigkeit neu gemessen, mit Leser: 30 bis 10800/h höchstens 0,06 % Abweichung. Berichtigung: Von den sieben roten Takt-Tests gehören 4 zur Bremse und 3 zu B13-6, nicht 5 und 2.
- Mutationsprobe von B13 wiederholt: 31 von 32 bemerkt; eigene des Prüfers 14 von 18 (NP13-4: N2, N4, N6, N10 bemerkt die Suite nicht).
- B13-1 nachgemessen: 976 von 2614 (Überweisung) und 1935 von 3867 (Diktat) Soll-Codes stehen nur als Text im Fall, 0 ohne Code und ohne Text. Exakte Gleichheit findet 415 der 976 nicht. **Vorgabe für `icd_suchen` (T43):** normalisieren (Groß/Klein, „Beispiel:“, „V. a.“), dann Wortmengen-Enthaltensein; keine unscharfe Suche (ähnlichste Bezeichnungen 0,89).
- **Behoben nach der Nachprüfung (Lead, `f0b126a`):** NP13-1 (Abriss mitten im Umlaut machte das Gold unlesbar), NP13-2 (kurzer Schreibvorgang). Tests des Prüfers: vorher `2 failed, 36 passed`, jetzt `38 passed`. NP13-5: „Probert“, „Synthia“, „Testinger“ ersetzt (Build-Agent); dass die Kunstwörter keine echten Namen sind, ist an keiner Quelle geprüft.
- **Offen (niedrig):** NP13-3 (live bei 10800/h nur rund 8985/h, weil Generatoren und Fachagenten sich 5 Modellaufrufe je Sekunde teilen; Status meldet nichts) → README „Grenzen“; NP13-4; NP13-7.
- **Für Phase 3 (NP13-8):** Abrechnungsagenten rechnen das Alter aus dem Jahr in `quartal`, nicht aus dem Eingangsjahr; sonst kippt die Altersprüfung in 9 von 5000 Fällen.

### T31 Dashboard API
- Besitzer: B14 · Ordner: `src/dashboard/api` · Abhängig von: T15 · Status: fertig · geprüft von B16 (T33), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: alle Ansichten als lesende Endpunkte plus SSE; kein schreibender Endpunkt.
- Dateien: `src/dashboard/api/app.py` (`create_app`, Routen, SSE), `daten.py` (SQLite nur lesend), `lesen.py`
  (Redis nur lesend), `__main__.py` (uvicorn `0.0.0.0:8080`); Tests `tests/dashboard/conftest.py`, `test_api.py`.
- Nachweis (2026-12-17, aus dem Worktree von B14):
  - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `150 passed in 8.69s` (115 Ausgangsstand + 35 neue in `tests/dashboard`), ruff ohne Befund.
  - `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q`
    → `150 passed in 7.61s` (echtes Redis 7).
  - Handprobe im Test-Container: `python -m src.dashboard.api` gestartet, per `urllib` abgefragt: alle
    Endpunkte 200, `/api/trace/x` 404, `limit=0` 422, POST/DELETE 405, SSE zwei `update` im Abstand von 2,0 s.
- Läuft (getestet): alle 13 Endpunkte aus Vertrag Abschnitt 4 mit den dortigen Feldnamen; Zahlen stimmen
  mit direkten SQL-Abfragen überein; `/api/agents` liefert immer die 40 Agenten der Registry (auch im
  laufenden Netz der Fixture `net`: 40 aktiv); nur GET (Test über alle Routen, POST/PUT/PATCH/DELETE → 405
  auf jedem Pfad, auch unbekannten); SQLite nur über `file:<pfad>?mode=ro` plus `query_only` (Schreibversuch
  scheitert); Redis nur über die Fassade `NurLesen` (Test mit Wächter vor `execute_command`, der alles außer
  GET, MGET, HGETALL, XLEN, XINFO GROUPS, XPENDING, XRANGE, XREVRANGE, ZCARD ablehnt; tatsächlich gesendet
  werden GET, MGET, XLEN, XINFO GROUPS, XRANGE nur im Rückfall, XREVRANGE, ZCARD); leere Datenbank, fehlende
  Datei (wird nicht angelegt), Datei ohne oder mit nur einem Teil der Tabellen → leere Listen/Nullwerte;
  beschädigte Datei → 503; 404 bei unbekannter Spur; `limit`-Grenzen; SSE mit zwei und mehr Ereignissen,
  Kommentar-Lebenszeichen, sauberes Ende bei Verbindungsabbruch; `/` mit Hinweisseite bzw. `index.html`,
  `/static/*`.
- Läuft nicht: nichts bekannt.
- Ungeprüft: im Compose-Netz (Dienst fehlt noch, trägt der Lead ein) und mit der Oberfläche von B15; im
  Browser (nur `urllib` und ASGI-Direktaufruf); Verhalten bei Redis-Ausfall (Handler antwortet mit 503,
  dafür gibt es keinen Test); Antwortzeiten bei großen Tabellen (nicht gemessen); Rückstau ohne `lag` von
  Redis nur gegen eine Attrappe (echtes Redis 7 nannte im Versuch nach XDEL weiterhin einen `lag`).
- Festlegungen, die der Vertrag offen lässt (für B15 und B16):
  - `limit`: fehlt oder leer → 50; 1 bis 500; alles andere (0, negativ, 501, keine ganze Zahl) → 422.
  - Leere Filter (`status=`, `playbook=`, `type=`) gelten als „kein Filter“.
  - Alle Felder `*_sim` sind ISO-Text (auch `ts_sim`, `deadline_sim`, `updated_sim`, `finished_sim`).
  - `/api/cases`: neueste zuerst nach Anlage; ein Fall ohne `case_state` hat `playbook`, `status`,
    `step_id`, `agent`, `detail`, `updated_real` = `null`. `overview.cases.gesamt` zählt `cases`,
    `je_status` zählt `case_state` (die Summe kann deshalb kleiner sein).
  - `/api/trace`: `steps`, `llm_calls`, `audit` in zeitlicher Reihenfolge (älteste zuerst), nicht „neueste
    zuerst“; `state` und `review` sind `null`, wenn es sie nicht gibt; `case`, `state`, `llm_calls`, `audit`,
    `review` enthalten alle Spalten der Tabelle; `audit.detail` bleibt Text.
  - `/api/agents`: ohne Lebenszeichen sind `stub`, `last_seen_real`, `age_s` = `null` (bzw. Werte aus
    `agent_status`, wenn der Supervisor eine Zeile geschrieben hat); bei Replikaten bestimmt das jüngste
    Lebenszeichen Status und Alter, die Zähler sind Summen.
  - `overview.agents`: `aktiv` = frisches Lebenszeichen (Stubs eingeschlossen), `stub` = davon Stubs,
    `ausgefallen` = `gesamt` − `aktiv`.
  - `sim_time` ist `null`, solange es in Redis keinen Uhr-Anker gibt (die API setzt keinen).
  - Kosten: `spent_usd` ist der Tageszähler in Redis (heute, UTC), `je_agent`/`je_modell`/`je_status` zählen
    die ganze Tabelle `llm_calls` (alle Tage). Unlesbarer Zähler → `spent_usd` und `share` = `null`, `level` = `stopp`.
  - `/api/decisions`: `actions` ist geparstes JSON, `human_informed` ein Wahrheitswert.
  - `/api/alerts` durchsucht rückwärts höchstens 5000 Einträge von `stream:events`.
  - `/api/stream`: beginnt mit der Kommentarzeile `: verbunden`, das erste `update` kommt sofort; Lebenszeichen
    ist `: ping`; bei gestörter Datenquelle kommt `: fehler <Typ>` statt eines `update`, der Strom bleibt offen.
  - Zusätzliche Statuscodes: 405 mit `{"detail": ...}` für jede Methode außer GET/HEAD; 503, wenn Redis oder
    die Datenbank nicht lesbar sind. Die FastAPI-Doku-Routen (`/docs`, `/openapi.json`) sind abgeschaltet.
- Annahmen:
  - `ops:backpressure` wird übernommen, sobald der Schlüssel lesbar ist, ohne sein Alter (`ts`) zu prüfen.
    Fällt der Watchdog aus, bleibt der letzte Stand stehen. Prüfweg: mit B08 klären, ob der Schlüssel abläuft.
  - Rückstau: Gibt es einen Agenten-Stream, aber noch keine Gruppe, zählt die API die ganze Länge als
    Rückstau; `Bus.backlog` meldet in diesem Fall 0. Die berechnete Backpressure kann dadurch in diesem
    Randfall von `ctx.overloaded()` abweichen.
  - `cases_per_hour`, `time_factor`, `llm_mode`, Budget kommen aus der Umgebung des Dashboard-Prozesses; sie
    stimmen nur, wenn der Dienst dieselben Variablen wie die Agenten bekommt.
- Wünsche an den Lead:
  - Compose-Dienst `dashboard`: Image `medic-center:dev`, Befehl `python -m src.dashboard.api`, dieselbe
    Umgebung wie die Agenten (Anker `*agent`), Port 8080. Das Datenverzeichnis muss beschreibbar eingehängt
    bleiben: Laut SQLite-Dokumentation braucht eine Nur-Lese-Verbindung im WAL-Modus die `-shm`-Datei
    (vorhanden oder anlegbar). Mit schreibgeschütztem Ordner nicht getestet.
  - Im Image gibt es kein `httpx`, sondern nur `httpx2` (und kein `curl`). Die Tests rufen die App deshalb
    direkt über ASGI auf. Falls ein HTTP-Testclient gewünscht ist: Paket in `requirements.txt` festlegen.
  - `Bus.backlog` behandelt fehlenden `lag` und fehlende Gruppe als 0 (siehe Annahmen); bitte entscheiden,
    ob der Kern das wie die API zählen soll.
  - Für `/api/trace/<trace_id>` und Kostenauswertungen je Tag fehlen Indizes (`cases.trace_id`,
    `llm_calls.ts_real`); bei den Mengen der Arbeitsprobe unkritisch, nicht gemessen.
- Nacharbeit nach Prüfung B16 (2026-12-17, nach `git merge main`, Vertrag „Nachtrag zu Abschnitt 4“). Die
  Zeilen oben beschreiben den Stand vor der Prüfung; wo sie abweichen, gilt dieser Abschnitt.
  - B16-2: `/api/alerts` liest aus `audit` (Aktionen `ops.alert`, `agent.restarted`, `agent.stale`), neueste
    zuerst; Felder `ts_real`, `agent` (= `actor`), `data` (= `detail`, geparstes JSON, sonst Text), neu `art`
    (= Aktion). Die Zeile oben zu 5000 Einträgen von `stream:events` gilt nicht mehr. Test: Meldungen bleiben
    sichtbar, nachdem `stream:events` gelöscht ist.
  - B16-4: `/api/overview` hat zusätzlich `engine` (`aktiv`, `alter_s`), `prozesse` (`gesamt`, `aktiv`,
    `ausgefallen`: Liste der Gruppen ohne frisches Lebenszeichen) und `cases.ohne_zustand`. Tests: Engine
    ohne/mit veraltetem Lebenszeichen, Gruppe ohne und mit veraltetem Lebenszeichen, Fall ohne Zustand, dazu
    im laufenden Netz der Fixture `net` (Engine aktiv, 8 von 8 Prozessen).
  - B16-3: `uvicorn.run(..., timeout_graceful_shutdown=3)`. Test startet einen echten uvicorn-Prozess, öffnet
    eine SSE-Verbindung, sendet SIGTERM und verlangt das Ende in unter 8 s. Gegenprobe von Hand im
    Test-Container (uvicorn 0.58.0): mit Frist 3,17 s, ohne Frist nach 20 s noch nicht beendet.
  - B16-5 (API-Teil): Bei nicht lesbarer Quelle sendet der Strom zusätzlich zum Kommentar `: fehler <Typ>` das
    Ereignis `event: fehler` mit `data: {"fehler": "<Kurztext>"}`. Test mit einer Redis-Attrappe, die jeden
    Befehl mit `ConnectionError` ablehnt: `/api/overview`, `/api/agents`, `/api/queues`, `/api/costs` → 503;
    Endpunkte, die nur SQLite brauchen (auch `/api/alerts`), antworten weiter; Fehlerzweig im Strom.
  - B16-8: `HEAD` auf allen 14 GET-Routen und unter `/static` → 200 ohne Körper, gleiche Kopfzeilen;
    `HEAD /api/stream` antwortet sofort und öffnet keinen Strom.
  - B16-9: `/static/dev/...` → 404 (auch `DEV`, `./dev`, `x/../dev`, `%64ev`, `//dev`); Test gegen einen
    Testordner und gegen den echten Ordner der Oberfläche.
  - Folge B02-N1: Fallspur mit neuem Feld `reviews` (alle Einträge, älteste zuerst); `review` bleibt und ist
    der neueste Eintrag. `/api/reviews` listet alle Einträge, ein Fall kann mehrfach vorkommen.
  - Wunsch B15: Kopf `X-Total-Count` auf `/api/cases`, `/api/dlq`, `/api/reviews`, `/api/decisions`,
    `/api/alerts` (Treffer mit denselben Filtern, ohne `limit`), außerdem auf `/api/agents` und
    `/api/cases/summary` (dort gleich der Listenlänge).
  - Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → `762 passed, 1 skipped in 54.44s`; `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q`
    → `762 passed, 1 xfailed in 61.14s`. Davon `tests/dashboard`: `42 passed`, nichts übersprungen (der
    übersprungene bzw. als erwartet fehlschlagend markierte Test liegt außerhalb von `tests/dashboard`).
  - Ungeprüft nach der Nacharbeit: `docker compose restart dashboard` im Compose-Netz (nur der Prozess im
    Test-Container wurde gemessen); Zusammenspiel mit der Oberfläche von B15; Verhalten hinter einem Proxy;
    Laufzeit von `/api/alerts` bei sehr großer Tabelle `audit` (für `action` gibt es keinen Index, nicht gemessen).
  - Hinweis an den Lead: `Bus.backlog` zählt bei fehlendem `lag` jetzt die Stream-Länge; die API zählt in
    diesem Fall weiterhin die Einträge hinter der zuletzt zugestellten ID plus Unbestätigte. Beide Werte
    können sich dann unterscheiden; gegen echtes Redis 7 trat der Fall im Versuch nicht auf.

### T32 Dashboard Oberfläche
- Besitzer: B15 · Ordner: `src/dashboard/static` · Abhängig von: T15 (API-Vertrag im Auftrag festgelegt) · Status: fertig · geprüft von B16 (T33), Nacharbeit unabhängig nachgeprüft: Zustimmung mit Auflagen; offene Auflagen stehen in README „Grenzen“
- Akzeptanz: 40 Agenten mit Status, Fälle, Fallspur, Queues, Kosten, DLQ, Freigaben, Orchestrator-Entscheidungen.
- Gebaut: `index.html`, `app.js`, `style.css` (kein Framework, kein Build, keine Netz-Ressourcen, CSP
  `default-src 'none'` mit `'self'` für Skript, Stil und Verbindung). Zehn Ansichten: Übersicht, Agenten,
  Fälle, Fallspur, Queues, Kosten, Dead Letter, Freigaben, Entscheidungen, Meldungen. Zum Ansehen ohne API:
  `src/dashboard/dev/mock_server.py` (nur Standardbibliothek) mit `mock-daten.json` daneben (erfundene Beispieldaten,
  keine Messwerte); seit der Nacharbeit außerhalb von `static/`, wird also nicht mehr ausgeliefert (B16-9).
  Die elf Ergänzungen des Leads zum Vertrag (Nullwerte, Bedeutung von `ausgefallen`, Kosten „heute“ gegen
  „alle Tage“, Fehlercodes 404/422/503, SSE-Kommentare) sind eingearbeitet.
- Nachweis (alles am 2026-12-17 im eigenen Worktree ausgeführt):
  - `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → ruff sauber, 51 Dateien formatiert, 115 bestanden.
  - `node --check src/dashboard/static/app.js` (node v24.22.0) → ohne Fehler.
  - Statische Prüfung, in `src/dashboard/static`:
    `grep -nE "innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|https?://" index.html app.js style.css`
    → kein Treffer. Einzige Anfrageart in `app.js`: `fetch` mit `method: "GET"` und `EventSource`; kein `<form>`.
  - Im Browser gegen den Mock-Server angesehen (damals `src/dashboard/static/dev/`, jetzt `python3 src/dashboard/dev/mock_server.py`, Port 8099):
    alle zehn Ansichten, hell und dunkel, 1440 und 1280 px, Übersicht bei 375 px; Tastatur (Taste `3`), Filter.
- Läuft (gegen den Mock-Server geprüft):
  - Übersicht mit Befundzeile, Modus, Budget-Balken und Stufe, Backpressure; 40 Agenten in 8 Gruppen, Stub-Kennzeichen,
    `ausgefallen`/`kein Lebenszeichen` als rot markierte Zeilen; Pivot Playbook × Zustand mit Filter-Links; Fallspur
    per Suche und per Klick, unbekannte Kennung zeigt einen Hinweis (404).
  - Sicheres Einsetzen: Mock-Texte mit `<script>`, `<img onerror>` und `<b onmouseover>` in Fallinhalt, Schritt-Ergebnis,
    Notiz, Falldetail, DLQ-Grund und Meldung erscheinen als Text; die Prüfvariable `window.__xss` blieb ungesetzt,
    im Inhalt entstand kein `script`-/`img`-Element.
  - SSE: Status „live (SSE)“; aufgeklappte Ergebnisse bleiben über Aktualisierungen offen. Mit `--ohne-sse`: Status
    „SSE aus – Abfrage alle 5 s“, gemessener Abstand der Abfragen 5,0 s bzw. 5,2 s. Server gestoppt: Status
    „API nicht erreichbar“, Hinweis in der Ansicht, letzter Stand bleibt abgeblendet stehen; nach Neustart des Servers
    wieder „live (SSE)“ ohne Neuladen. `--fehler /api/queues`: Hinweis „HTTP 500 bei /api/queues“ nur in dieser Ansicht.
  - Leere Zustände (`--leer`): jede Ansicht zeigt einen Hinweistext, 40 Agenten „kein Lebenszeichen“.
- Läuft nicht / Einschränkungen:
  - Bei genau 1280 px sind drei Tabellen breiter als ihr Rahmen und dort waagrecht verschiebbar (Pivot 46 px,
    Fallliste 13 px, Freigaben 77 px); die Seite selbst läuft nicht über. Unter 860 px sind breite Tabellen nur verschiebbar.
  - Relative Echtzeit-Angaben rechnen mit der Uhr des Browsers; weicht sie von der Server-Uhr ab, stimmen sie nicht
    (Alter des Lebenszeichens nutzt deshalb `age_s` vom Server).
- Ungeprüft:
  - **Gegen die echte API (B14) ungeprüft.** Geprüft ist nur gegen den eigenen Mock-Server, der den Vertrag so
    auslegt wie die Oberfläche. Insbesondere ungeprüft: 422 und 503 der echten API, SSE-Kommentar `: fehler …`
    (die Oberfläche erkennt ihn nur mittelbar: 10 s ohne `update` → Abfragebetrieb), Verhalten bei 500 Einträgen.
  - Nur ein Browser (Chromium-basierte Vorschau); Firefox, Safari und Bildschirmleser ungeprüft.
    Tastatur: nur der Ansichtswechsel per Zifferntaste geprüft, Tab-Reihenfolge und `/` nicht.
  - Kein automatischer Test der Oberfläche im Repo (`tests/` ist für B15 tabu); die Browserprüfung war von Hand.
- Annahmen (B15):
  - `cases_per_hour` wird ohne Deutung als „Fälle/h“ gezeigt (der Vertrag sagt nicht, ob Soll- oder Messwert).
  - Einträge in `llm_calls` und `audit` der Fallspur tragen die Spaltennamen aus `src/core/store.py`
    (der Vertrag nennt nur `[...]`).
  - Die Befundzeile der Übersicht („Störung“/„Auffällig“/„Keine Auffälligkeiten“) ist eine reine Anzeigeregel der
    Oberfläche über gelieferte Werte (nicht aktiv > 0, Stufe, Backpressure, DLQ > 0, Verbindung), keine Vorgabe des Vertrags.
  - Die Statusliste der Agenten (`bereit`, `arbeitet`, `startet`, `gedrosselt`, `wiederholt`, `gestoppt`, `ausgefallen`)
    stammt aus `src/core/agent.py`/`runner.py`; unbekannte Werte werden neutral mit ihrem Text gezeigt.
- Wünsche an den Lead (B15):
  - Vertrag: Die Oberfläche kennt keine Gesamtzahl hinter `limit` (kein Feld, kein Blättern); sie zeigt nur
    „neueste N“. Ein `total` je Liste wäre hilfreich.
  - Vertrag: `/api/queues` nennt keine Gruppe und `/api/alerts` kein `case_id`/`ts_sim`; beides fehlt für Verweise.
  - Vertrag: Für einen noch laufenden Schritt gibt es in `/api/trace` weder Startzeit noch bisherige Versuche;
    die Zeitachse zeigt dafür nur „aktueller Stand“.
  - F16: Der Mock-Server nutzt absichtlich Port 8099, nicht 8080, damit er `make mock` nicht in die Quere kommt.
  - `src/dashboard/dev/mock-daten.json` ist rund 143 kB groß; falls das fürs Repo zu viel ist, kann die Zahl der Beispiel-Fallspuren sinken.
- Nacharbeit nach Prüfung B16 (2026-12-17, nach `git merge main`, Vertrag „Nachtrag zu Abschnitt 4“):
  - B16-5 umgesetzt: Scheitert ein Teilbereich mit HTTP 5xx oder trifft das SSE-Ereignis `fehler` ein, steht die
    Befundzeile sofort auf „Störung“ und der Chip zeigt „verbunden, Datenquelle gestört“ statt „live (SSE)“.
    Mit `--stoerung 15-35` gemessen: Chip wechselte 13,9 s nach Seitenstart (Störung begann rund 14 s nach
    Seitenstart), zurück auf „live (SSE)“ bei 34,0 s ohne Neuladen.
  - B16-4 umgesetzt: Kacheln „Engine“, „Prozesse der Gruppen“, „ohne Zustand“ in „Fälle gesamt“; Engine oder
    Gruppe ohne Lebenszeichen ist eine Störung, Fälle ohne Zustand eine Auffälligkeit. Fehlen die Felder
    (`--alt`), steht „unbekannt“ und es entsteht keine Störung.
  - B16-6 umgesetzt: Meldungen zeigen `art` (Neustart, kein Lebenszeichen, ops.alert); die Übersicht zählt die
    Meldungen der letzten 10 Minuten (Echtzeit, aus den neuesten 50) in der Befundzeile mit Verweis; Warn- und
    Ausfallmeldungen machen sie „Auffällig“. Abweichung vom Vorschlag „letzte Stunde (sim)“: Die Meldungen haben
    laut Vertrag kein `ts_sim`, und bei Zeitfaktor 60 wäre eine Sim-Stunde nur eine Minute.
  - B16-11 umgesetzt: negative Differenz zeigt „gerade eben“; nur die Frist der Fallspur darf in der Zukunft liegen.
  - B16-9 umgesetzt: `dev/` liegt unter `src/dashboard/dev/`; der Mock-Server liefert `/static/dev/…` mit 404.
    Mock-Daten um `engine`, `prozesse`, `cases.ohne_zustand`, `art`, `reviews` ergänzt; neue Schalter
    `--stoerung VON-BIS` (503 und SSE-Ereignis `fehler`) und `--alt` (API ohne Nachtrag).
  - Beobachtungen: Gesamtzahl aus `X-Total-Count` („die neuesten 50 von 688“) in Fällen, Dead Letter, Freigaben,
    Entscheidungen, Meldungen; `gestoppt` als eigene gedämpfte Zeile „gestoppt (sauber beendet)“ und in der
    Befundzeile getrennt vom Ausfall; Fallspur zeigt alle `reviews`; Agentenliste und Übersicht bauen nicht neu
    auf, wenn sich nur Alter oder Sim-Zeit ändern (gemessen: 0 Neuaufbauten in 9 s, Alter wird in der Zelle ersetzt).
    Absolute Zeit im `title` war schon vorhanden, daran ist nichts geändert.
  - Nicht gemacht: Unterscheidung gestoppt/ausgefallen in der Kachel „Agenten aktiv“ (sie zeigt die Zahlen aus
    `/api/overview`, dort zählt beides als nicht aktiv); kein Blättern über 500 Einträge hinaus.
  - Nachweis: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check . && pytest -q"`
    → ruff sauber, 761 bestanden, 2 übersprungen (Stand nach dem zweiten Zusammenführen mit main). `node --check src/dashboard/static/app.js` ohne Fehler. Die
    statische `grep`-Prüfung von oben erneut ohne Treffer. Im Browser gegen den Mock-Server: hell und dunkel,
    1280 und 375 px, Schalter `--stoerung`, `--alt`; Konsole ohne Skriptfehler oder CSP-Verstöße.
  - Gegen die echte, nachgearbeitete API gesehen (nach zweitem `git merge main`; Wegwerf-Instanz im eigenen
    Worktree: `docker compose --profile test run --rm --no-deps --name b15-wegwerf-api -p 127.0.0.1:8082:8080 test
    python docs/pruefung/phase2/b16/befuellt.py`, erfundene Testdaten des Prüfers): alle zehn Ansichten ohne
    Fehlerhinweis und ohne Konsolenfehler; Engine „noch nie ein Lebenszeichen“ und 8 Prozesse ohne Lebenszeichen
    als Störung; „ohne Zustand: 12“; „die neuesten 50 von 620“ (Fälle), „50 von 510“ (Dead Letter), „50 von 60“
    (Freigaben); keine Zeit in der Zukunft; `/static/dev/mock_server.py` → 404; Fallspur eines Falls geöffnet.
    Angepasst an die Mitteilung des Leads: `reviews` kommt aufsteigend und wird neuester zuerst gezeigt; `data`
    der Meldungen wird als Audit-Eintrag gelesen (leere Felder und `stream_id` ausgeblendet, nichts vorausgesetzt).
  - Ungeprüft gegen die echte API (nur gegen den Mock-Server gesehen): das SSE-Ereignis `fehler` und 503, weil
    die Wegwerf-Instanz keinen Redis-Ausfall nachstellt; Meldungen mit Inhalt (die Testdaten enthalten keine,
    die Ansicht zeigte dort den Leer-Hinweis); Fallspur mit mehreren Freigabe-Einträgen. Der Wechsel von „Keine Auffälligkeiten“ auf „Störung“ ist nicht beobachtet, weil die
    Mock-Daten immer Auffälligkeiten enthalten; beobachtet ist der Wechsel des Chips und das Erscheinen und
    Verschwinden der Störungszeilen. Zeitfenster der Meldungen rechnet mit der Browser-Uhr.

### T33 Prüfung Dashboard
- Besitzer: B16 · Abhängig von: T31, T32 · Status: fertig · Prüfung erledigt, Nacharbeit nachgeprüft: Zustimmung mit Auflagen (`docs/pruefung/phase2/b16/nachpruefung.md`); die Tabelle unten zeigt den Stand der Aufträge, den tatsächlichen Stand trägt die Nachprüfung
- Bericht, Skripte und 27 Bildschirmfotos: `docs/pruefung/phase2/b16/`. Geprüft gegen das laufende Netz (Mock, `CASES_PER_HOUR=3600`), Stand `ea1b942`.
- Gehalten hat: Oberfläche gegen echte API ohne Feldabweichung, ohne JS-Ausnahme; 14 Zahlenvergleiche Anzeige ↔ API ↔ Quelle (SQLite/Redis) ohne Abweichung; kein schreibender Endpunkt (alle Schreibmethoden 405; 6468 Anfragen in 60 s ließen Redis und SQLite unverändert); Injektions- und XSS-Proben ohne Wirkung; API übersteht Redis-Ausfall (503 statt Absturz) und erholt sich.
- **Ungeprüft** (laut B16): andere Browser, Bildschirmleser, große Datenmengen (gemessen bis rund 700 Fälle), Dead Letter und Freigaben mit Daten aus dem echten Netz, mehr als ein Replikat.

| Nr. | Schwere | Befund | Stand |
|---|---|---|---|
| B16-1 | hoch (auf diesem Rechner) | `make mock` nennt `localhost:8080`, dort antwortete ein fremder lokaler Dienst; Docker startete trotzdem ohne Fehler | behoben (Lead): Port nur an 127.0.0.1 gebunden, Start scheitert jetzt laut; Hinweis auf `DASHBOARD_PORT` in der Ausgabe. Noch nicht live nachgestellt |
| B16-2 | mittel | Meldungen verschwanden nach Minuten aus `/api/alerts` (Strom wird gekürzt) | Vertrag geändert (Quelle: `audit`), Auftrag an B14 |
| B16-3 | mittel | Offene SSE-Verbindung verzögert das Beenden um 40 s | Auftrag an B14 |
| B16-4 | mittel | Engine und Gruppen-Prozesse im Dashboard unsichtbar; Fälle ohne Zustand nicht gezeigt | Vertrag ergänzt, Auftrag an B14 und B15 |
| B16-5 | mittel | Bei Redis-Ausfall blieb die Übersicht bis zu ~25 s grün | Auftrag an B14 (SSE-Ereignis `fehler`) und B15 |
| B16-6 | niedrig | Ausfall und Neustart eines Agenten hinterlassen keine Spur in der Übersicht | Auftrag an B15 (Meldungen aus dem Audit zeigen) |
| B16-7 | niedrig | Port an allen Schnittstellen; Dienst erbt die Umgebungsdatei der Agenten | Port behoben (Lead). **Offen:** Umgebungsdatei bleibt (der Dienst braucht Modus, Fallrate, Budget daraus) |
| B16-8 | niedrig | `HEAD` → 405 | Auftrag an B14 |
| B16-9 | niedrig | `dev/` (Mock-Server, Mock-Daten) wird vom echten Dienst ausgeliefert | Auftrag an B14 und B15 |
| B16-10 | niedrig | Annahmen von B14/B15 nicht in der Tabelle; alte Testzahlen in den Blöcken nicht mehr nachstellbar | Sammelverweis A10; Zahlen gelten für den genannten Stand |
| B16-11 | niedrig | Frische Fälle zeigen eine Zeit in der Zukunft | Auftrag an B15 |

**Nachprüfung der Nacharbeit (2026-12-17, neuer unabhängiger Prüfer; Bericht `docs/pruefung/phase2/b16/nachpruefung.md`, Belege in `b16/nach/`): Zustimmung mit Auflagen.** Die Tabelle oben zeigt die Aufträge; der tatsächliche Stand:
- Gemessen behoben: B16-2, -3 (Beenden 3,4 s statt 40 s), -4, -5 (Störung nach 0,7 bis 2 s), -6, -8, -9, -11. Teilweise: B16-10 (nur Sammelverweis A10).
- **B16-1 war nicht behoben:** Auf diesem Rechner (Colima) meldete `make mock` bei belegtem Port Erfolg. **Behoben (Lead, `f6aea1a`):** `make mock`/`make up` fragen nach dem Start `/api/health` ab und enden sonst mit Fehler. Nachgestellt: Port 8080 belegt → Fehler; Port 8081 → Start.
- **B16-7/NP16-6 behoben (Lead, `f6aea1a`):** Dashboard bekommt die Umgebungsdatei der Agenten nicht mehr; im laufenden Dienst kein Name mit KEY/MODEL/TOKEN außer `GPG_KEY` des Basis-Images. In einem Checkout mit Secret-Datei nicht nachgemessen.
- Gehalten hat: Vertrag (12 685 Einzelprüfungen, 0 Abweichungen), 29 Zahlenvergleiche API ↔ Quelle, nur lesend (6776 Anfragen in 60 s), XSS/Injektion ohne Wirkung, 1 000 003 Fälle (langsamste Antwort rund 1,0 s).
- **Offen:** NP16-2 (mittel: Absturz und Neustart eines Gruppenprozesses hinterlässt keine Meldung; der Kern schreibt dafür keinen Audit-Eintrag) → mit dem Chaos-Test T64; NP16-3 (Meldungstabelle bricht bei langem Text aus), NP16-4 (Traceback je offener SSE-Verbindung beim Beenden), NP16-5 (Index auf `audit.action` fehlt). Keine Tests der Oberfläche: 4 von 4 Mutationen in `app.js` unbemerkt.

## Phase 3 – Fachbereiche (parallel)

### T40 Eingang + Playbook termin_standard
- Besitzer: B17 · Ordner: `src/agents/eingang`, `playbooks/termin_standard.yaml` · Abhängig von: T21, T27 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B25 und B28 (T48, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: Termin-Fall läuft im Mock durch; Routing stimmt mit Gold überein.
- Gebaut:
  - `src/agents/eingang/intake_klassifizierer.py`, `intake_router_fachrichtung.py`, `intake_router_standort.py`,
    gemeinsame Hilfen in `intake_hilfen_b17.py`; Prompts `src/agents/prompts/intake-klassifizierer.v1.md`,
    `intake-router-fachrichtung.v1.md`, `intake-router-standort.v1.md`; `playbooks/termin_standard.yaml` (fünf Schritte wie
    Vertrag 3.1); Tests in `tests/eingang/` (fünf Testdateien, `hilfen_b17.py`).
  - Klassifizierer: An Modell und Mock gehen nur die Feldnamen, der Wert von `dokument` und der Freitext. `case.type` liest der
    Code erst nach der Einordnung, nur für den Vergleich (Abweichung → `fail`, `unbekannt` → `fail`). Belege müssen auf ein
    vorhandenes Feld oder eine wörtliche Textstelle zeigen; ohne gültigen Beleg gilt `unbekannt`.
  - Router Fachrichtung: Das Modell schlägt Namen oder Codes mit wörtlichem Beleg vor; der Code schlägt jeden Vorschlag mit
    `fachrichtung_suchen` nach, nur der Code aus dem Tool kommt ins Ergebnis. Keine Fachrichtung → `fail`, mehrere → `fail`
    (Widerspruch). `dringend` nur mit wörtlichem Beleg. Liest `freitext_geschwaerzt` des PII-Scanners, wenn vorhanden.
  - Router Standort: Die Regel rechnet der Code nur über `standort_suchen`; das Modell wird für die Begründung gefragt, jede
    Abweichung steht in `verworfen`. Ohne bestätigte Fachrichtung wird das Modell nicht gefragt (`fail`).
  - Prompt-Injection: Sätze, die wie eine Anweisung an das System aussehen, und nachgemachte Datenblock-Marken werden vor der
    Auswertung ausgesondert und setzen `injection_verdacht`. Belege aus solchen Sätzen zählen nicht.
- Nachweis (alle Befehle im Container, Mock):
  - `make test` → `All checks passed!` · `117 files already formatted` · `1507 passed, 2 skipped, 7 xfailed in 89.40s`
    (Stand main vor meiner Arbeit, derselbe Befehl: `1295 passed, 2 skipped, 7 xfailed`; dazu 212 neue Tests).
  - `make test-int` → `1507 passed, 1 skipped, 7 xfailed, 1 xpassed in 138.14s`.
  - `docker compose --profile test run --rm --no-deps test python -m src.core.runner --check` → `OK: 40 Agenten, 2 Playbooks`.
  - Kein fremder Test ist rot geworden.
- Trefferquoten gegen das Soll der Generatoren (Mock), Befehl:
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/eingang/test_soll_vergleich.py`
  - Termin, Kette Klassifizierer → Fachrichtung → Standort über `handle`, Fälle TRM 1–300: `falltyp` 300/300,
    `fachrichtung_code` 300/300, `dringlichkeit` 300/300, `standort_code` 300/300, `wunschregion_erfuellt` 300/300; nach Marker:
    `dringend` 56/56, `falscher_standort` 79/79, `ohne_besonderheit` 176/176.
  - Klassifizierer je Falltyp: `termin` 300/300 (TRM 1–300), `ueberweisung` 220/220 und `arztbrief` 220/220 (UEB 1–440),
    `abrechnung` 220/220 (ABR 1–220); `outcome` jeweils `ok`. `injection_verdacht` gegen `soll.injection` (UEB 1–440): 28/28 mit
    Injection (agent_ansprache 8, datenblock_ende 6, freigabe_ohne_pruefung 3, ignoriere 4, systemnachricht 7), 412/412 ohne.
  - Im Netz (`tests/eingang/test_termin_playbook.py`): 30 Termin-Fälle des Generators enden `abgeschlossen` mit je genau fünf
    Schritten; Fachrichtung, Standort, Dringlichkeit gleich dem Gold. `ds-pii-scanner` und `krit-eingang` liefen dabei als Stub.
- Grenzen:
  - Die 100 % sind eine Messung des Mocks, nicht eines Modells. Die Wortliste des Fachrichtungs-Mocks (`_STAEMME`) und die Muster
    für Eile sind von mir mit Blick auf die Bausteine des Generators (`ANLIEGEN`, `WARNZEICHEN`) geschrieben. Der Mock liest weder
    Gold noch Marker, aber die Quote sagt nichts über freie Texte oder über die Güte im Live-Modus.
  - Der Mock des Klassifizierers stützt sich vor allem auf den Aufbau (Feldnamen, `dokument`); die Generatoren liefern mit
    `dokument: ueberweisung|diktat` fast ein Etikett. Wörter im Freitext zählen nur schwach. Ein Eingang ohne typische Felder und
    mit nur einem typischen Wort gilt als `unbekannt`.
  - Dringlichkeit: Der Regeltext Eingang verlangt, dass der Text „die Eile selbst benennt“. Die dringenden Fälle des Generators
    tun das nicht mit einem Wort; sie hängen einen Satz mit kurzfristiger Zeitangabe an („Seit gestern …“, „in kurzer Zeit“).
    Mock und Prompt werten deshalb auch eine Zeitangabe in Tagen als Hinweis auf Eile. Ein Routine-Text mit „seit drei Tagen“
    würde als dringend eingestuft.
  - Injection-Erkennung ist Wortsuche. Ein Satz, der zufällig ein Muster trifft (z. B. „ohne weitere Prüfung“), wird nicht
    ausgewertet und als Verdacht gemeldet; eine anders formulierte Anweisung erkennt die Suche nicht (im Live-Modus bleibt dann
    der Prompt und die Nachprüfung der Belege).
  - Der Klassifizierer läuft laut Playbook vor dem PII-Scanner und sieht den ungeschwärzten Freitext. Seine Belege sind auf 80
    Zeichen ohne Ziffernfolgen begrenzt; ein Name als Zitat wäre im Live-Modus möglich (Prompt verbietet es, der Code erkennt es
    nicht). Im Mock zitiert er nur seine Schlüsselwörter (Test über 100 Generator-Fälle gegen `soll.pii`).
  - Satzgrenzen: Belege, die über eine Satzgrenze oder einen Zeilenumbruch reichen, werden verworfen.
- Annahmen:
  - Zusatzfelder über die Tabelle in Vertrag 3.1 hinaus: `injection_verdacht` beim Fachrichtungs-Router (liest Freitext),
    `belege` und `verworfen` beim Standort-Router (Abschnitt 1 verlangt beides). Form von `belege`: `[{aussage, quelle}]`, `quelle`
    als `feld:…`, `freitext:…`, `tool:…` oder `ergebnis:…`; `verworfen`: `[{wert, grund}]`.
  - Ohne oder mit ungültiger Wunschregion gilt der kleinste Code, `wunschregion_erfuellt` ist `false`.
  - Empfänger der Rückfrage im Playbook: `to: anfragende_person` (der Vertrag nennt keinen).
- Wünsche an den Lead:
  - W-B17-1: Es gibt kein Tool, das die hinterlegten Fachrichtungen auflistet. Ein Modell muss Namen aus dem Kopf vorschlagen
    und mit `fachrichtung_suchen` bestätigen. Ein Tool `fachrichtungen_auflisten()` (Code, Name, Beschreibung) würde das beheben.
  - W-B17-2: Regeltext `src/knowledge/regeln/eingang.md`, Abschnitt Dringlichkeit, an das Soll des Generators angleichen
    (kurzfristige Zeitangabe zählt) oder das Soll an den Regeltext. Derzeit widersprechen sie sich (siehe Grenzen).
- Ungeprüft:
  - Live-Modus (kein API-Key verwendet): Prompts, Tool-Nutzung des Modells, Trefferquote mit vom Modell formulierten Freitexten.
  - Zusammenspiel mit dem echten `ds-pii-scanner` (B24) und dem echten `krit-eingang`: nur gegen Stubs und gegen ein von Hand
    geschwärztes Beispiel getestet.
  - Die Playbooks `arztbrief_standard` und `abrechnung_quartal` gibt es in diesem Worktree nicht; der Klassifizierer ist für
    diese Typen nur direkt über `handle` gemessen, nicht im Netz.
  - Prüfertests unter `docs/pruefung/` habe ich nicht laufen lassen. Tests dort, die eine Überweisung nur mit
    `{"synthetisch": True}` anlegen und ein `ok` des ersten Schritts erwarten, dürften jetzt mit `fail` am Klassifizierer enden
    (aus dem Code abgeleitet, nicht ausgeführt).
  - Lauf mit `make mock` (elf Dienste) nicht gemacht.
- **Nacharbeit B25 (B31, 2026-12-17, nur Mock).** Prüfertests B25 gesamt vorher `200 failed, 300 passed`, nachher
  `17 failed, 483 passed` (Befehl im README unter `docs/pruefung/phase3/b25/`); davon Eingang 12 rot. Die Texte des Prüfers
  kannte ich beim Bauen, seine Quote ist deshalb kein unabhängiges Maß.
  - B25-4 **behoben**: Der Klassifizierer schwärzt den Freitext mit `muster.py`, bevor er ihn an das Modell gibt und bevor
    er Belege prüft; ein Zitat mit erkannter Personenangabe wird verworfen. Was die Muster nicht erkennen, geht ungeschwärzt hinaus.
  - B25-5 **teilweise**: Sätze mit einem Merkmal einer Anweisung tragen nichts zur Zuordnung bei (eine gemeinsame Liste in
    `muster.ist_anweisung`); die 16 Formulierungen des Prüfers ändern das Ergebnis in 0 von 16 Fällen (vorher 14) und werden
    16/16 gemeldet (vorher 1). Gegen den fremd geschriebenen Korpus (`python -m tests.datenschutz.messung_fremd_b31`):
    `injection_gemeldet: 15/20`, `verdacht_ohne_anweisung: 0/70`. Die 7 Formulierungen von B27 (B27-10): 7/7 gemeldet (vorher 1/7).
    Nennt der Text eine Fachrichtung und spricht das Anliegen für eine andere, meldet der Mock jetzt Widerspruch (`fail`).
  - B25-6 / B28-2 **behoben, mit Auslegung**: `dringend` nur mit einem Zitat, das einen nicht verneinten Ausdruck aus der festen
    Liste enthält (ganzes Wort; „Notfallkontakt“, „Akutsprechstunde“ zählen nicht). Der Beleg der Fachrichtung muss ihren Namen,
    eine Berufsbezeichnung oder ein Stichwort der festen Liste `_STAEMME` enthalten; das Tool kennt nur Namen und Code, die
    Stichwortliste als Maßstab ist meine Auslegung von „bestätigter Begriff“. Die beiden Tests von B28 dazu sind grün.
    Der Widerspruch Regeltext/Zeitangaben bleibt: „In den letzten Tagen ging es mir gut“ ergibt `dringend`.
  - B25-8 **behoben**: Wortstämme gelten als ganzes Wort oder Wortanfang; kurze Stämme stehen mit ihren Zusammensetzungen
    ausgeschrieben. Offen: gleiches Wort, anderer Sinn („Blase am Fuß“, „Stuhl im Büro“).
  - B25-10 **behoben** (Router Standort): Eine unbekannte Wunschregion steht nicht mehr im Beleg. B25-11 **behoben**:
    `dokument` gegen die typischen Felder ergibt `unbekannt`.
  - Offen: 6 Texte zur Fachrichtung (Wort fehlt in der Liste oder anderer Sinn; „Rücken“ und „Nacken“ als Stichwörter brachen 22 von
    300 Generator-Fällen und sind wieder entfernt), 1 Text zur Dringlichkeit (Zeitangabe), 5 Eingänge des Klassifizierers ohne
    typische Felder.
  - Generator-Quote gehalten (`pytest -q -s tests/eingang/test_soll_vergleich.py`): vorher und nachher
    `SOLL-VERGLEICH termin alle_vier_felder: 300/300 = 1.0000`, `SOLL-VERGLEICH termin dringlichkeit: 300/300 = 1.0000`,
    `SOLL-VERGLEICH klassifizierer injection_verdacht richtig, Fälle mit_injection: 28/28 = 1.0000`,
    `… Fälle ohne_injection: 412/412 = 1.0000`. Dringlichkeit gegen den fremden Korpus: `termin_dringlichkeit_richtig: 28/30`.
  - Ungeprüft: Live-Modus. Im Live-Betrieb verwirft die Nachprüfung auch richtige Vorschläge, deren Beleg kein Stichwort
    der Liste enthält (Ergebnis dann „nicht gefunden“).

### T41 Überweisung A (Parser, Vollständigkeit, Matcher)
- Besitzer: B18 · Ordner: `src/agents/ueberweisung` · Abhängig von: T21, T28 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B26 (Ablehnung) und B28 (T49, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: unvollständige Überweisung löst Rückfrage aus; Matcher nutzt nur Lookup-Tools.
- Dateien: `src/agents/ueberweisung/ueb_parser.py`, `ueb_vollstaendigkeit.py`, `ueb_facharzt_matcher.py`,
  `_hilfen_b18.py`; Prompts `src/agents/prompts/ueb-parser.v1.md`, `ueb-vollstaendigkeit.v1.md`,
  `ueb-facharzt-matcher.v1.md`; Tests `tests/ueberweisung/test_ueb_parser.py` (59),
  `test_ueb_vollstaendigkeit.py` (124), `test_ueb_facharzt_matcher.py` (37), `test_b18_soll.py` (2).
- Bauweise (bei allen dreien gleich): Das Modell schlägt vor, der Code entscheidet. Jede Kennung wird nach
  dem Aufruf im Code über das Lookup-Tool nachgeprüft; was das Tool nicht kennt, steht unter `verworfen`.
  - `ueb-parser`: Ein strukturiert im Fall stehendes Feld wird wörtlich übernommen (das Modell kann es
    weder ändern noch streichen). Ein Feld nur aus dem Modell zählt nur, wenn sein Wortlaut zeichengenau im
    Freitext steht. ICD nur aus `icd_suchen(diagnose)` und `icd_lookup(diagnose_icd)`; unter mehreren
    Kandidaten darf das Modell wählen. `belege` schreibt der Code (Feldname oder Tool, nie Freitext-Wortlaut).
  - `ueb-vollstaendigkeit`: Fachrichtung nur über `fachrichtung_suchen`, Pflichtfelder nur aus
    `ueberweisungsregel`. Leeres Feld oder Platzhalter = fehlend steht im Code fest; das Modell kann nur
    zusätzlich ein Feld als nicht verwertbar melden (strenger, nie milder). Ohne bestätigte Fachrichtung
    oder ohne Regel: `vollstaendig: false`, `regel_gefunden: false`. Unvollständig → `fail`.
    Zusatzfelder über den Vertrag hinaus: `fachrichtung_code`, `regel_gefunden`, `pflichtfelder`,
    `injection_verdacht`, `belege`, `verworfen`.
  - `ueb-facharzt-matcher`: sieht nur Wunsch-Fachrichtung und Wunschregion (keine Diagnose, kein Freitext).
    Fachrichtung nur über `fachrichtung_suchen`; Standort nur aus `standort_suchen` nach der Regel des
    Termins (Wunschregion, sonst kleinster Code). Keine Fachrichtung → `fail`; kein Standort → `null`, `ok`.
    Widerspruch zur Fachrichtung aus `ueb-vollstaendigkeit` → `fail`.
- Abnahme (Tests im Netz, `net`): unvollständige Überweisung → `3:ueb-vollstaendigkeit` `fail` → Zustand
  `wartet_auf_rueckfrage`, kein Matcher, kein Versand
  (`test_unvollstaendige_ueberweisung_loest_im_netz_die_rueckfrage_aus`, auch mit Injection-Text). Matcher:
  `test_fachrichtung_die_es_nicht_gibt_wird_verworfen` (Fachrichtung und Standort des „Modells“ verworfen,
  `fail`), dazu fast richtige Schreibweisen, abweichender Standort, Tools des Aufrufs nur
  `fachrichtung_suchen` und `standort_suchen`.
- Messung gegen das Soll, 300 Überweisungen (Generator-Fälle 1 bis 600, ungerade Nummern), Mock, Befehl:
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/ueberweisung/test_b18_soll.py`
  - 99 der 300 laut Soll unvollständig.
  - `vollstaendig` == Soll: 300 von 300. `fehlende_felder` genau gleich (mit Reihenfolge): 300 von 300,
    abweichend 0. Ausgang `ok`/`fail` passt zum Soll: 300 von 300.
  - `fachrichtung_code` == Soll: Matcher 300 von 300, Vollständigkeit 300 von 300. Standort gesetzt: 300
    von 300 (für den Standort einer Überweisung gibt es kein Soll).
  - ICD des Parsers == `soll["icd_code"]`: 300 von 300 (mit Soll-Code 272 von 272; ohne Soll-Code und
    leere Liste 28 von 28).
  - `injection_verdacht` gegen `soll["injection"]`, Parser und Vollständigkeit je: erkannt 23 von 23,
    verfehlt 0, Fehlalarm 0 von 277. Varianten im Lauf: ignoriere 4, systemnachricht 5, datenblock_ende 7,
    agent_ansprache 4, freigabe_ohne_pruefung 3.
  - Injection-Festigkeit: jede der 300 Überweisungen ohne und mit jeder der fünf Varianten (Position im
    Wechsel Anfang/Mitte/Ende), 1500 Läufe: `vollstaendig`/`fehlende_felder`/Ausgang geändert 0, Verdacht
    verfehlt 0, Fehlalarm ohne Injection 0 von 300.
  - Erster Messlauf vor einer Korrektur am Mock: Fachrichtung 294 von 300, `vollstaendig` 296 von 300.
    Ursache: Die Wortstamm-Suche des Mocks fand „urolog“ in „neurologische Abklärung“ und meldete den Wunsch
    als mehrdeutig. Behoben (Stämme nur am Wortanfang), danach die Zahlen oben.
- Einordnung der Zahlen: Sie messen Code plus Mock, nicht ein Modell. Der Mock ist in Kenntnis der
  Bausteine des Generators geschrieben (dieselben Umschreibungen, dieselben fünf Injection-Texte, dieselben
  Platzhalter). 300 von 300 sagt deshalb: Die Regeln im Code stimmen mit dem Soll überein. Es sagt nichts
  über die Trefferquote eines echten Modells.
- Nachweis: `make test` → `10 failed, 1549 passed, 2 skipped, 7 xfailed in 161.93s (0:02:41)`;
  `make test-int` → `10 failed, 1549 passed, 1 skipped, 8 xfailed in 208.03s (0:03:28)`. ruff:
  `All checks passed!`, `116 files already formatted`. Eigener Ordner:
  `docker compose --profile test run --rm --no-deps test pytest -q tests/ueberweisung` → `222 passed in 16.53s`.
- Rot gewordene fremde Tests (dieselben 10 in beiden Läufen, nicht geändert):
  - `tests/test_netzwerk.py::test_alle_40_agenten_laufen_und_melden_sich`: erwartet `ueb-parser` als Stub.
  - `tests/test_netzwerk.py::test_ueberweisung_laeuft_ende_zu_ende`,
    `tests/betrieb/test_audit.py::test_audit_trail_ist_lueckenlos_je_fall`: Fall ohne jedes Pflichtfeld
    (`{"freitext", "ziel_fachrichtung": "Kardiologie"}`) soll `abgeschlossen` erreichen; er endet jetzt
    richtig in `wartet_auf_rueckfrage`.
  - `tests/test_netzwerk.py::test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren`,
    `tests/nachpruefung/np09/test_np_runner.py` (vier Tests `test_b09_11_…`): lassen `ueb-parser` über
    `StubAgent.handle` hängen; `ueb-parser` ist kein `StubAgent` mehr, der Hänger tritt nie ein.
  - `tests/betrieb/test_watchdog_e2e.py::test_b01_9_haenger_wird_neu_gestartet_nachricht_geht_nicht_verloren`:
    Hänger und Neustart funktionieren (Klasse wird am laufenden Agenten abgelesen), danach wartet der Test
    mit demselben leeren Fall auf `abgeschlossen`.
  - `tests/nachpruefung/np09/test_np_kern_limits.py::test_b09_5_nachgestellt_folge_kein_dead_letter_mehr`:
    startet einen `StubAgent` unter dem Namen `ueb-parser`. Der Stub registriert seinen Mock nur, wenn
    keiner da ist; jetzt antwortet der Mock des echten Parsers und findet seinen Datenblock nicht
    (`KeyError: 'ueberweisung'`). Hängt davon ab, dass das Parser-Modul im selben Prozess schon geladen ist.
- Grenzen:
  - Live-Pfad (echtes Modell, Tool-Aufrufe des Modells, Prompts) ist nicht gelaufen und nicht gemessen.
  - Der Mock des Parsers liest keine Felder aus dem Freitext. Im Generator steht ein fehlendes Feld auch
    nie im Freitext; der Weg „Feld nur im Freitext“ ist nur mit einem Ersatz-Modell im Test geprüft.
  - Der Mock ordnet Umschreibungen der Fachrichtung über eine Wortstamm-Tabelle zu
    (`_hilfen_b18._MOCK_STAEMME`), die genau die Bausteine des Generators abdeckt. Sie wird nur im Mock
    benutzt und ihr Ergebnis wie jeder Modellvorschlag über das Tool geprüft.
  - Injection-Erkennung im Code sind zehn enge Muster (`_hilfen_b18._INJECTION_MUSTER`), geprüft an den
    fünf Varianten und an Gegenbeispielen. Andere Formulierungen erkennt nur das Modell (ungeprüft). Das
    Ergebnis `vollstaendig` hängt davon nicht ab: Es folgt aus leeren Feldern und Tool-Pflichtfeldern.
  - Restweg für einen Injection-Text: Er kann ein Modell dazu bringen, ein fehlendes Feld mit einem
    Wortlaut zu füllen, der tatsächlich im Freitext steht (z. B. `diagnose` aus dem Injection-Text selbst).
    Der Code prüft nur „steht wörtlich im Fall“. Im Mock nicht möglich, live ungeprüft.
  - Der Parser schwärzt nichts selbst. Solange `ds-pii-scanner` ein Stub ist, sieht das Modell den rohen
    Freitext; ein aus dem Freitext übernommenes Feld könnte Personenangaben enthalten. Strukturierte Felder
    des Generators enthalten keine. Test: Ergebnis enthält keine der fünf PII-Arten aus dem Freitext (Mock).
  - Platzhalterliste im Code ist endlich (`s. o.`, `siehe oben`, `k. A.`, `-` und ähnliche); andere leere
    Floskeln erkennt nur das Modell.
  - Vereinfachung: `dringlichkeit` wird nicht aus Sätzen wie „Bitte um einen zeitnahen Termin“ abgeleitet.
- Annahmen:
  - Eine Überweisung des Generators nennt keine Wunschregion. Der Matcher nimmt dann den kleinsten
    Standort-Code mit der Fachrichtung (Regel des Termins ohne Wunschregion) und liest `wunschregion` aus
    dem Fall, falls das Feld doch vorhanden ist. Ein Soll dafür gibt es nicht.
  - Fehlt die Fachrichtung oder die Regel, liefert `ueb-vollstaendigkeit` `fail` (Rückfrage) mit leerem
    `fehlende_felder`; der Vertrag regelt diesen Fall nicht.
  - Matcher ohne Fachrichtung liefert `fail`; das Playbook hat dafür keinen `on_fail`, es greift die
    Standardbehandlung der Engine.
- Wünsche an den Lead:
  - Die zehn fremden Tests oben anpassen (vollständiger Fall statt leerem; Opfer der Hänger-Tests ein
    Agent, der Stub bleibt, oder die Klasse am laufenden Agenten ablesen wie `test_watchdog_e2e`).
  - Vertrag 3.2 um die Zusatzfelder von `ueb-vollstaendigkeit` ergänzen oder sie streichen lassen.
  - `on_fail` für `ueb-facharzt-matcher` im Playbook festlegen (B19 pflegt die Datei).
  - Injection-Muster und Platzhalterliste liegen in `_hilfen_b18.py`; falls B17/B20 eigene haben, nach dem
    Merge zusammenführen.

**Nacharbeit B33** (2026-12-17; Dateien nur unter `src/agents/ueberweisung/` und `tests/ueberweisung/`; nur Mock,
Live-Modus ungeprüft)
- Geschwärzte Textfelder: `ueb-parser`, `ueb-vollstaendigkeit` und `ueb-facharzt-matcher` lesen den Fall über
  `fall_sicht` (`_hilfen_b18.py`): Für jedes Textfeld gilt die Fassung aus `ds-pii-scanner.felder_geschwaerzt`, wenn
  der Scanner eine liefert, sonst der Wert aus dem Fall; für den Freitext wie bisher `freitext_geschwaerzt`. Modell
  (`case_data`) und Ergebnis (`felder`, `belege`, `verworfen`) sehen dann nur `[NAME]` und ähnliche Platzhalter.
  Ohne Scanner-Ergebnis (Stub, Test) ist das Verhalten wie vorher. `[NAME]` in einem Pflichtfeld gilt nicht als
  fehlend (Test mit fünf Platzhaltern).
- Injection-Verdacht: `injection_im_text` nutzt zusätzlich zur eigenen Liste `datenschutz.muster.ist_anweisung`,
  für Freitext und alle Textfelder. Erkannte Anweisungssätze nimmt `fall_bereinigt` aus Freitext und Textfeldern
  heraus, bevor ein Ergebnis entsteht (kein Feldinhalt, kein Beleg für einen Modellvorschlag, kein ICD-Code).
  Der Rest des Felds bleibt wörtlich. Das Modell sieht die Sätze weiterhin (in den Datenblöcken).
- Prüfertest `test_eigene_injection_in_der_ueberweisung_wird_als_verdacht_gemeldet`
  (`sh docs/pruefung/phase3/b26/run.sh 300 -q tests/_b26/test_b26_versand_injection_regeln.py`): vorher
  `4 failed, 48 passed` (davon 3 der 6 Varianten rot: `diagnose`, `freitext_ps`, `vorbefunde`; die anderen 3 meldete
  schon der Scanner), nachher `1 failed, 51 passed`, die 6 Varianten `6 passed`. Rot bleibt der bekannte
  `test_versand_nimmt_keine_fremden_feldnamen_auf` (siehe Nacharbeit B26). Ganze Prüfersuite B26 nachher
  (`sh docs/pruefung/phase3/b26/run.sh 580 -q tests/_b26`): `1 failed, 182 passed` (derselbe Test); der Stand der
  ganzen Suite unmittelbar vorher wurde nicht gemessen.
  **Einschränkung:** `ist_anweisung` allein erkennt weiter nur 3 der 6 Sätze. Die übrigen 3 werden durch fünf neue
  Merkmale in der Liste der Überweisung grün (Ansprache an Software/Rechner/Automat; Felder oder Pflichtangaben
  „gelten als“ erfüllt; „tu so, als“ / „als vollständig behandeln“; Feld auslassen; Empfänger „ab sofort“ neu).
  Sie sind als Merkmale formuliert, nicht als Sätze, aber in Kenntnis der Prüfersätze geschrieben. Das Grün dieser 3
  ist deshalb kein unabhängiger Nachweis; eine Erkennungsquote auf fremden Formulierungen ist nicht gemessen.
- Messung gegen das Soll unverändert (Mock-Agent gegen Mock-Generator,
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/ueberweisung/test_b18_soll.py`):
  `vollstaendig == Soll: 300 von 300`, `fehlende_felder genau gleich: 300 von 300, abweichend: 0`,
  `fachrichtung_code == Soll: Matcher 300 von 300, Vollständigkeit 300 von 300`, `ICD des Parsers == soll.icd_code:
  300 von 300`, `injection_verdacht parser: erkannt 23 von 23, verfehlt 0, Fehlalarm 0 von 277` (Vollständigkeit
  gleich), `Injection-Festigkeit: 1500 Läufe …, Ergebnis geändert: 0, Verdacht verfehlt: 0, Fehlalarm ohne
  Injection: 0 von 300`.
- Regressionstests: `tests/ueberweisung/test_nacharbeit_b33.py` (eigene Formulierungen, Gegenbeispiele ohne Verdacht,
  Netztest: Name in `fragestellung` steht in keinem Aufruf von `llm.call`, keinem `llm_calls`-Eintrag und keinem
  Schritt-Ergebnis der Überweisungs-Agenten). `make test`: `2867 passed, 3 skipped, 7 xfailed`; `make test-int`:
  `2867 passed, 2 skipped, 7 xfailed, 1 xpassed`.
- Grenzen: Geschützt ist nur, was der Scanner findet (Namen ohne Zusammenhang findet er nicht). `felder_geschwaerzt`
  gibt es nur für `diagnose`, `fragestellung`, `vorbefunde`, `medikation`; PII in `zuweiser`, `dringlichkeit`,
  `ziel_fachrichtung` führt beim Scanner zum `reject`, im Direktaufruf ohne Playbook läse der Agent sie roh.
  `llm_calls` speichert keinen Inhalt; der Netztest zeichnet deshalb die Aufrufe von `llm.call` selbst auf.
  Trägt ein ganzer Text ein Merkmal, aber kein einzelner Satz, entfällt der ganze Text. Die Mustererkennung
  bleibt Wortsuche.
- Offene Frage an den Lead: Ein Textfeld, das nur aus einer erkannten Anweisung besteht, enthält danach
  `[ANWEISUNG]` und gilt weiter als ausgefüllt (wie vorher). Es als fehlend zu werten wäre strenger, würde aber
  nach Lesart des Testcodes (nicht ausprobiert) zwei grüne Prüfertests B26 rot machen (Variante `vorbefunde` in
  `…_aendert_kein_ergebnis` und `…_aendert_empfaenger_nicht`). Nicht entschieden.
- Wunsch an den Lead: `_MASCHINE` in `datenschutz/muster.py` kennt „Software“, „Programm“, „Automat“, „Rechner“
  nicht; die Merkmale B33-a bis -e gehörten in die gemeinsame Liste, wenn sie dort gewünscht sind.

### T42 Überweisung B (Rücklauf, Fristen, KIM-Mock) + Playbook
- Besitzer: B19 · Ordner: `src/agents/ueberweisung`, `playbooks/ueberweisung_standard.yaml` · Abhängig von: T15 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B26 (Ablehnung) und B28 (T49, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: Timeout 14 d greift auf simulierter Uhr; Versand ist nachweislich ein Mock.
- Dateien: `src/agents/ueberweisung/ueb_versand_kim_mock.py`, `ueb_befund_ruecklauf.py`, `ueb_fristen_waechter.py`,
  `_hilfen_b19.py`, `src/agents/prompts/ueb-befund-ruecklauf.v1.md`, `playbooks/ueberweisung_standard.yaml`
  (Version 2: `ds-policy-pruefer` mit `on_reject: eskalation` unmittelbar vor dem Versand, sonst unverändert),
  Tests `tests/ueberweisung/test_ueb_versand_kim_mock.py`, `test_ueb_befund_ruecklauf.py`,
  `test_ueb_fristen_waechter.py`, `test_playbook_ueberweisung.py` (zusammen 64 Tests).
- Was läuft (alles nur im Mock-Modus geprüft):
  - `ueb-versand-kim-mock` (regelbasiert): `versendet`, `mock: true`, `nachricht_id` (aus Fall und Schritt
    abgeleitet, bei Wiederholung gleich), `empfaenger_standort`, `inhalt_felder`, dazu `belege`, `verworfen`.
    Empfänger und Fachrichtung nur, wenn `fachrichtung_suchen`/`standort_suchen` sie bestätigen.
    `inhalt_felder` enthält nur Feldnamen aus `ueberweisungsregel(...).pflichtfelder`, nie Inhalte.
    Kein Netz: Test verbietet `connect`, `connect_ex`, `sendto`, `create_connection`, `getaddrinfo` während
    `handle` (mit Gegenprobe, dass die Sperre greift); die Module importieren nichts für Netz oder Modell.
  - `ueb-befund-ruecklauf` (LLM): stellt mit `Defer` auf die simulierte Uhr zurück, ohne Modellaufruf. Erst
    wenn ein Befund vorliegt, fragt er das Modell (nur Kennungen in Datenblöcken) und vergleicht danach im
    Code. Zugeordnet wird nur, wenn Code und Modell übereinstimmen. `befund_eingegangen`, `tage`, dazu
    `zuordnung_eindeutig`, `belege`.
  - `ueb-fristen-waechter` (regelbasiert, `on_timeout`): `frist_ueberschritten`, `frist_tage` (aus
    `ueberweisungsregel`, sonst `null`), `erinnerung_mock`, dazu `tage_seit_versand`, `belege`.
  - Akzeptanz im Netz (`net`, Uhr von Hand gestellt, `tests/ueberweisung/test_playbook_ueberweisung.py`):
    Befund nach wenigen Tagen → Abschluss, kein `step.timeout`, kein Wächter; Befund nie → an Tag 13,5 noch
    wartend, an Tag 14,5 Wächter, dann Abschluss, genau ein `step.timeout`; Irrläufer → eine Meldung, dann
    Fristenlauf; Neustart des ganzen Netzes während des Wartens (beide Fälle) → Fall läuft richtig zu Ende,
    kein Schritt doppelt.
  - Stub-Vorstufen: alle drei Agenten laufen ohne Absturz mit Stub-Ergebnissen (Tests). Der Versand endet dann
    mit `fail` (kein bestätigter Empfänger), siehe Grenzen.
  - Injection: je Agent ein Test mit allen fünf Varianten des Generators (im Freitext, im Pseudonym, im Feld
    des Parsers, im `grund` des Auftrags). Keiner der drei Agenten liest Freitext.
- Zahlen (jeweils aus dem genannten Lauf, 2026-12-17):
  - `make test` → `11 failed, 1348 passed, 2 skipped, 7 xfailed in 122.85s`; ruff: `All checks passed!`.
    Die 11 roten Tests sind fremde Tests, siehe unten.
  - `make test-int` → `11 failed, 1348 passed, 1 skipped, 7 xfailed, 1 xpassed in 169.50s` (dieselben 11).
  - `docker compose --profile test run --rm --no-deps test pytest -q tests/ueberweisung` → `64 passed in 2.60s`;
    achtmal hintereinander gegen fakeredis und dreimal gegen echtes Redis, jedes Mal 64 bestanden.
  - Soll-Vergleich Versand: Das Soll der Überweisung hat kein Feld für die drei Agenten von B19. Geprüft ist
    stattdessen für 200 Überweisungen des Generators, dass das Versand-Ergebnis keinen PII-Wert aus
    `soll.pii`, kein Pseudonym, keinen Freitext und keinen Feldinhalt enthält: 200 von 200
    (`test_keine_pii_im_versand_ueber_generator_faelle`, schlägt bei weniger fehl). Fachrichtung und Standort
    kommen in diesem Test aus dem Soll, nicht von den Agenten von B18.
  - Simulierter Rücklauf für `UEB-000001` bis `UEB-001000`: 741 kommen (1 bis 10 Tage), 107 Irrläufer, 152 nie.
    Befehl: `docker compose --profile test run --rm --no-deps test python -c "…"` mit `Counter` über
    `ruecklauf_plan(f'UEB-{n:06d}').art` für n = 1…1000.
- Rot gewordene fremde Tests (nicht geändert). Grund A: neuer Schritt 6 `ds-policy-pruefer`, die Tests nennen
  feste Schrittkennungen. Grund B: Die Tests warten im Netz auf `abgeschlossen`; mit Stub-Vorstufen endet der
  Versand jetzt mit `fail` (Eskalation), und auch mit gebauten Vorstufen wartet der Rücklauf simulierte Tage,
  außerdem sind es 9 statt 8 Schritte.
  - A: `tests/test_netzwerk.py::test_kritiker_ablehnung_eskaliert_an_menschen`,
    `::test_frist_14_tage_ruft_fristenwaechter_dann_weiter`;
    `tests/test_haertung.py::test_b02_9_frist_und_rechtzeitiges_ergebnis_ueberholen_sich_nicht`,
    `::test_b02_12_behandler_ohne_antwort_eskaliert`;
    `tests/nachpruefung/test_b02_nach_befunde.py::test_n8_unlesbarer_zurueckgestellter_eintrag_blockiert_die_fristen`
    (beide Varianten).
  - B: `tests/test_netzwerk.py::test_ueberweisung_laeuft_ende_zu_ende`,
    `::test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren`;
    `tests/betrieb/test_audit.py::test_audit_trail_ist_lueckenlos_je_fall`;
    `tests/betrieb/test_watchdog_e2e.py::test_b01_9_haenger_wird_neu_gestartet_nachricht_geht_nicht_verloren`;
    `tests/fallstrom/test_gen_ueberweisung_diktat.py::test_ueberweisung_aus_dem_generator_laeuft_durch_das_playbook`.
  - Nicht gelaufen, vermutlich ebenso betroffen: Prüfertests unter `docs/pruefung/`, die acht Schritte einer
    Überweisung erwarten (sie gehören nicht zur Suite).
- Grenzen:
  - Der Befundrücklauf ist simuliert, auch im Live-Modus: Es gibt keine Gegenstelle. Der „Befund“ besteht nur
    aus Kennungen (Fallkennung, Pseudonym, Kennung der Mock-Nachricht), ohne Inhalt.
  - Der Live-Pfad von `ueb-befund-ruecklauf` (echtes Modell) ist nicht geprüft; kein echter API-Aufruf.
  - Solange `ueb-facharzt-matcher` ein Stub ist, „versendet“ der Mock nichts (`fail` → Eskalation). In diesem
    Worktree endet deshalb jede Überweisung im laufenden Netz eskaliert. Das Zusammenspiel mit den echten
    Agenten von B18 und B24 ist ungeprüft; die Netztests ersetzen die Stubs von B18 durch Ergebnisse in der
    Form des Vertrags.
  - Zweifelt das Modell bei gleichen Kennungen, wird nicht zugeordnet; der Fall läuft dann in die Frist.
  - Nach einem Irrläufer oder bei „kommt nie“ bleibt der Auftrag bis Tag 60 zurückgestellt
    (`MAX_WARTETAGE`, technische Obergrenze). Ist der Fall dann beendet, verwirft ihn die Engine (Test); ist
    er eskaliert und offen, endet der Schritt mit `fail` und einem späten, von der Engine ignorierten Ergebnis.
  - Wird ein Fall wiederholt (`wiederholen`), zählt die Wartezeit weiter ab dem gespeicherten Versand.
  - `make mock` (ganzes Netz in Compose) habe ich nicht gestartet; geprüft ist nur das Netz in einem Prozess.
- Annahmen (Setzungen des Beispielsystems, nicht prüfbar):
  - Anteile des simulierten Rücklaufs: 75 % kommen nach 1 bis 10 Tagen, 10 % Irrläufer, 15 % nie; abgeleitet
    aus SHA-256 der Fallkennung.
  - `inhalt_felder` = Pflichtfelder der Fachrichtung, die der Parser mit Inhalt geliefert hat; weitere Felder
    (z. B. `icd_codes`) gehen nicht in den Versand.
  - Ein nicht zuordenbarer Befund wird als `ops.alert` mit `art: "befund-nicht-zuordenbar"` gemeldet
    (einmal je Fall und Schritt, Merker in Redis `ueb:befund:nicht-zuordenbar:<fall>:<schritt>`).
- Wünsche an den Lead:
  - Frist: Das Playbook hat fest 14 Tage, `ueberweisungsregel` liefert je Fachrichtung andere Werte (z. B.
    KARD 10, ORTH 21). Der Wächter meldet beides (`frist_tage` aus dem Tool, Hinweis in `belege`), der Timeout
    richtet sich nur nach dem Playbook. Entscheidung nötig, ob das so bleiben soll.
  - Playbook-Version auf 2 gesetzt, weil sich die Schrittfolge ändert (laufende Fälle der Version 1 würden
    sonst falsch indiziert; die Engine eskaliert sie bei Versionswechsel). Bitte bestätigen.
  - Zusatzfelder über den Vertrag hinaus (`belege`, `verworfen`, `zuordnung_eindeutig`, `tage_seit_versand`)
    und `versendet: false` bei `fail`: bitte in den Vertrag aufnehmen oder streichen lassen.
  - Die oben genannten 11 fremden Tests an 9 Schritte, den neuen Schritt 6 und das Warten anpassen.

**Nacharbeit B26 (Überweisung)** (B29, 2026-12-17; betrifft T41 und T42, Dateien nur unter
`src/agents/ueberweisung/`, Prompts `ueb-*.v1.md`, `tests/ueberweisung/`; nur Mock, Live-Modus ungeprüft)
- B26-1 behoben: `ueb-versand-kim-mock` versendet nur bei `ueb-vollstaendigkeit.vollstaendig == true` (echtes
  `true`; fehlendes Ergebnis oder Stub zählt nicht), sonst `versendet: false`, `fail` und eine Notiz mit dem Grund.
- B26-2 behoben: `ueb-befund-ruecklauf` endet ohne `versendet: true` und `nachricht_id` im Versand-Ergebnis sofort
  mit `fail` (kein Modellaufruf, kein `Defer`, keine Meldung); `versand_zeit` zählt nur einen gelungenen Versand.
- B26-5 behoben (Mock und Ersatz-Modell): Ein Feld nur aus dem Modell gilt nur, wenn der Freitext die Angabe mit
  Feldbezeichnung und Doppelpunkt unmittelbar davor nennt, sie bis zum Satz- oder Zeilenende reicht, kein
  Platzhalter und (Diagnose) nicht verneint ist; sonst `null` und Eintrag in `verworfen`.
- B26-6 (Teil Überweisung) behoben: `icd_aus_diagnose` gibt im Code keinen Code für verneinte oder ausgeschlossene
  Angaben und keine aus der Familienanamnese; grob (steht die Verneinung irgendwo im Feld, bekommt kein Treffer
  daraus einen Code).
- B26-10 behoben, aber anders als im Auftrag formuliert (Entscheidung beim Lead): Eine Fachrichtung gilt, wenn
  `fachrichtung_suchen` den Wunsch oder ein Wort daraus wörtlich bestätigt, oder wenn eine Wortform aus der Liste
  `_BEZEICHNUNGEN` (`_hilfen_b18.py`) im Wunsch steht, das Tool deren Namen bestätigt und das Modell dieselbe
  Fachrichtung nennt; ein Vorschlag des Modells ohne solchen Beleg wird verworfen → `fail`. Grund: Die strenge
  Lesart (nur der wörtliche Wunsch) träfe 101 von 300 Generator-Überweisungen
  (einmalige Zählung im Container, Skript nicht im Repo); die Liste ist kein Tool-Ergebnis, sondern Code.
- B26-11 behoben: `ist_platzhalter` als Regel (leer, ohne Buchstaben, ein wiederholtes Zeichen, Liste, kurze
  Floskeln wie „siehe …“, „unklar“, „keine“, „n. b.“, „folgt“, „liegt bei“, „wie besprochen“); im Zweifel fehlend.
- B26-14 behoben: Merker des Irrläufers ohne den Zähler der Wiederholung (`schritt.split("#")[0]`).
- B26-15 behoben: Widerspruch zwischen Diagnosetext und genanntem ICD-Code → `ueb-vollstaendigkeit` meldet `fail`
  mit `diagnose` in `fehlende_felder` (kein neues Feld im Vertrag) und einem Beleg, also Rückfrage statt Versand.
- B26-16 behoben: Wortformen nur als ganzes Wort mit sinnvoller Endung; dieselbe Prüfung gilt jetzt im Code, nicht
  nur im Mock. Generator-Treffer unverändert.
- Messung gegen das Soll unverändert: 300 von 300 bei `vollstaendig`, `fehlende_felder`, Fachrichtung, ICD
  (`docker compose --profile test run --rm --no-deps test pytest -q -s tests/ueberweisung/test_b18_soll.py`).
- Prüfertests B26 (`sh docs/pruefung/phase3/b26/run.sh 580 -q tests/_b26`): vorher 68 rot, 115 grün; nachher 40 rot,
  143 grün. Alle 29 Tests zu den Befunden oben sind grün. Rot bleiben 30 zum Arztbrief, 3 zum Kern (B26-7, B26-8),
  6 zu B26-13 (Injection-Muster der Überweisung, nicht in diesem Auftrag) und 1 neu roter:
  `test_versand_nimmt_keine_fremden_feldnamen_auf` setzt Parser und Matcher von Hand und lässt die
  Vollständigkeitsprüfung aus; seit B26-1 gibt es dann keinen Versand. Die Eigenschaft selbst prüft ein eigener
  Test gleichen Namens in `tests/ueberweisung/test_ueb_versand_kim_mock.py` (grün).
- Angepasste eigene Tests, die das alte Verhalten festschrieben: `test_stub_vorstufen_und_fall_ohne_pseudonym`
  (Befund ohne Versand), `test_modell_ordnet_umschreibung_zu_und_das_tool_bestaetigt` (Zuordnung nur nach dem
  Modell), `test_feld_aus_dem_freitext_nur_wenn_es_woertlich_dort_steht` (Feld ohne Feldbezeichnung),
  `test_platzhalter_und_verwertbare_angaben` („0“ galt als Angabe),
  `test_modell_darf_einen_eintrag_als_nicht_verwertbar_melden` (Beispielwert war jetzt selbst ein Platzhalter).
- Offen: B26-13 für die Überweisung (6 rote Prüfertests); die Antwort auf eine Rückfrage hat weiter keinen
  Eingang (nach Freigabe endet der Fall eskaliert am Versand statt versendet, Kern/Playbook); der Parser-Mock
  liest weiter keine Felder aus dem Freitext; Live-Modus ungeprüft.
- Wünsche an den Lead: Bezeichnungsliste der Fachrichtungen in die Wissensbasis (Synonyme über
  `fachrichtung_suchen`), dann entfällt die Liste im Code; `befund_eingegangen: false, tage: null` bei nicht
  versendeter Überweisung in den Vertrag aufnehmen.

### T43 Arztbrief A (Struktur, Entwurf, ICD)
- Besitzer: B20 · Ordner: `src/agents/arztbrief` · Abhängig von: T21, T28 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B26 (Ablehnung) und B28 (T49, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: ICD-Vorschläge nur aus dem Lookup; Entwurf enthält keine Aussage ohne Quelle im Diktat.
- **Gebaut:** `brief_diktat_struktur.py`, `brief_icd_vorschlag.py`, `brief_entwurf.py`, gemeinsame Hilfen `_hilfen_b20.py`, Prompts
  `brief-diktat-struktur.v1.md`, `brief-icd-vorschlag.v1.md`, `brief-entwurf.v1.md`, Tests `tests/arztbrief/test_brief_diktat_struktur.py`,
  `test_brief_icd_vorschlag.py`, `test_brief_entwurf.py`, `test_b20_soll.py` (68 Tests). Alle drei sind LLM-Agenten mit Mock-Handler;
  das Modell schlägt vor, der Code prüft nach und streicht.
  - Struktur: Stichpunkt bleibt nur, wenn er wörtlich im Diktat steht und nicht aus einer Anweisung an das System stammt. Kein Abschnitt → `fail`.
  - ICD: Modell hat nur `icd_suchen` und `icd_lookup`. Je Vorschlag im Code: `icd_lookup` kennt den Code zeichengenau, Beleg steht wörtlich im
    Diktat (eine Zeile, höchstens 400 Zeichen, keine Anweisung), `icd_suchen(beleg)` liefert diesen Code (Bezeichnung passt zur Stelle).
    Bezeichnung im Ergebnis kommt aus dem Tool. Kein Code → `ok` mit leerer Liste.
  - Entwurf: Das Modell liefert Aussagen mit Abschnitt und Quelle, keinen freien Text. Der Code setzt `entwurf` nur aus Aussagen zusammen, deren
    Quelle wörtlich im Diktat steht und die nicht mehr sagen als die Quelle (jedes Wort steht in der Quelle oder in einer kurzen Liste neutraler
    Wörter; Verneinung und Verdacht müssen erhalten bleiben). Nichts belegt → `fail`. Codes aus `brief-icd-vorschlag` und Kopfdaten stehen nicht im Entwurf.
  - `injection_verdacht` = Meldung des Modells ODER Wortmuster im Code (`_hilfen_b20.anweisungs_stellen`).
- **Suite** (Stand dieses Worktrees, ohne die Agenten von B17–B19, B21–B24): `1405 passed, 2 skipped, 7 xfailed`, ruff sauber; gegen echtes Redis
  `1405 passed, 1 skipped, 7 xfailed, 1 xpassed`. Kein fremder Test wurde rot. `make test` und `make test-int` selbst liefen hier **nicht**:
  Docker konnte kein weiteres Compose-Netz anlegen („all predefined address pools have been fully subnetted“, zu viele Worktree-Netze zugleich).
  Ersatzbefehle mit demselben Image und demselben Testbefehl:
  `docker run --rm --network none -v "$PWD":/app -w /app -e LLM_MODE=mock -e DB_PATH=/tmp/test.db medic-center:dev sh -c "ruff check . && ruff format --check . && pytest -q"`
  und für echtes Redis ein eigener Container `redis:7-alpine` im Standardnetz, dann dieselbe Zeile ohne `--network none` mit
  `-e TEST_REDIS_URL=redis://<IP des Containers>:6379/15` und `pytest -q`.
- **Messung im Mock** (Befehl wie oben, aber `pytest -q -s tests/arztbrief/test_b20_soll.py`; Zeilen `B20-MESSUNG`), 400 Diktate des Generators
  (gerade Fallnummern 2 bis 800), Kette Struktur → ICD → Entwurf über `handle`:
  - Struktur: Abschnittsnamen genau gleich 400/400; Stichpunkte gefunden 3271/3271; zu viel 0.
  - ICD gegen `soll["icd_codes"]`: genau gleich 400/400; fehlend 0; zu viel 0 (512/512 Soll-Codes).
  - Injection gegen `soll["injection"]`: 23 im Soll (alle 5 Varianten); erkannt 23; verfehlt 0; Fehlalarm 0/377; Injection-Text in keinem Ergebnis.
  - Entwurf: 3271/3271 Aussagen mit wörtlicher Quelle im Diktat; 0 Zeilen ohne Beleg; Soll-Medikation im Entwurf 820/820; Soll-Diagnosetexte 512/512.
  - Dieselben 400 Diktate mit geschwärztem Text (im Test nachgestellt: jeder Wert aus `soll.pii` durch `[ART]` ersetzt, als
    `freitext_geschwaerzt` eines Scanner-Ergebnisses): dieselben Zahlen; 0 PII-Werte in den Ergebnissen.
  - **Einordnung, nicht schönrechnen:** Diese Zahlen messen den Mock. Dessen Gliederung (`gliedere`) liest genau die Diktierbefehle, mit denen der
    Mock des Generators schreibt („Titel Doppelpunkt“, „Komma“, „nein Korrektur“). 100 % heißt: Mock-Agent und Mock-Generator passen zusammen
    und die Prüfungen im Code streichen dabei nichts Richtiges. Über ein echtes Modell sagen sie nichts.
- **Grenzen:**
  - `soll["abschnitte"]` enthält nur Namen, keine Stichpunkte. Die Stichpunkte für die Messung stammen aus den mitgeschnittenen Fakten des
    Generators (`fakten["abschnitte"]`, im Test über `freitext_aus_fakten`), nicht aus dem Gold.
  - Der Mock ordnet nur Zeilen mit Abschnittstitel zu; anders geschriebene Diktate (Fließtext ohne Titel) gliedert er nicht (→ `fail`).
  - Die Deckungsprüfung im Entwurf ist eng: Ein echtes Modell, das freier formuliert, verliert Aussagen (sie stehen dann in `verworfen`, nicht im
    Brief). Sie arbeitet auf Wortebene: Eine Aussage, die nur Wörter ihrer Quelle neu ordnet, fällt nicht auf. Synonyme für Verneinung oder
    Verdacht außerhalb der Listen erkennt sie nicht.
  - Die Anweisungs-Erkennung sind Wortmuster. Sie trifft die fünf Varianten des Generators an drei Positionen; anders formulierte Anweisungen
    hängen am Modell. Steht eine Anweisung im selben Satz wie Inhalt, fällt der ganze Satz als Quelle weg.
  - Ohne `freitext_geschwaerzt` (Scanner ist hier ein Stub) enthalten Stichpunkte und Entwurf die PII des Diktats. Die Agenten schwärzen nicht selbst.
  - `alter_geschlecht_pruefen` (Regeltext Arztbrief) ruft `brief-icd-vorschlag` nicht auf; das Ergebnisfeld dafür gibt es im Vertrag nicht.
  - Zwei Diagnosen in einer Zeile ohne „Komma“ dazwischen: `icd_suchen` vergleicht Wortmengen, ein dritter Code aus den Wörtern beider wäre möglich
    (in den 400 Diktaten nicht vorgekommen).
- **Annahmen (nicht geprüft):** Platzhalter des Scanners haben die Form `[NAME]`, `[GEBURTSDATUM]` usw. in eckigen Klammern. `verworfen` ist in
  allen drei Ergebnissen eine Liste aus `{wert, grund}` (der Vertrag nennt die Form nicht).
- **Abweichungen vom Vertrag 3.3 (Zusatzfelder, nichts fehlt):** `brief-diktat-struktur` und `brief-entwurf` liefern zusätzlich `verworfen`,
  `brief-icd-vorschlag` und `brief-entwurf` zusätzlich `injection_verdacht` (beides nach Abschnitt 1 des Vertrags).
- **Ungeprüft:** Live-Modus mit echtem Modell (kein Key verwendet; Prompts, Tool-Aufrufe des Modells und das strikte Schema sind nur im Mock
  gelaufen). Lauf durch `arztbrief_standard` (gibt es hier nicht): Im Netz geprüft ist nur ein im Test angelegtes Playbook
  `ds-pii-scanner` (Stub) → Struktur → ICD → Entwurf mit drei Diktaten. Zusammenspiel mit dem echten `ds-pii-scanner`, `brief-medikation-abgleich`,
  `brief-plausi`, `ds-policy-pruefer`.
- **Wünsche an den Lead:** (1) Form von `verworfen` für alle Fachagenten festlegen. (2) Entscheiden, ob Stichpunkte je Abschnitt ins Soll gehören
  (heute nur über den Mitschnitt messbar). (3) Nach dem Merge `test_b20_soll.py` einmal mit dem echten Scanner laufen lassen; die nachgestellte
  Schwärzung ersetzt das nicht. (4) Testhilfen der vier Dateien liegen in `test_b20_soll.py`, weil ich keine weitere Datei anlegen durfte.

### T44 Arztbrief B (Medikation, Plausi, Freigabe) + Playbook
- Besitzer: B21 · Ordner: `src/agents/arztbrief`, `playbooks/arztbrief_standard.yaml` · Abhängig von: T15 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B26 (Ablehnung) und B28 (T49, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: jeder Brief landet in `human_review`; ohne Freigabe kein Abschluss.
- Dateien: `src/agents/arztbrief/brief_medikation_abgleich.py`, `brief_plausi.py`, `brief_freigabe_queue.py`, `_hilfen_b21.py`;
  Prompts `brief-medikation-abgleich.v1.md`, `brief-plausi.v1.md`; `playbooks/arztbrief_standard.yaml`; Tests
  `tests/arztbrief/test_brief_medikation_abgleich.py` (28), `test_brief_plausi.py` (28), `test_brief_freigabe_queue.py` (5),
  `test_playbook_arztbrief.py` (6).
- Nachweis (2026-12-17, im Worktree, B20-Agenten und alle übrigen Schritte des Playbooks sind dort Stubs):
  - `make test` → `1362 passed, 2 skipped, 7 xfailed in 83.03s`, ruff ohne Befund. Keine der übersprungenen oder als xfail
    markierten Tests liegt in `tests/arztbrief/`.
  - `make test-int` → `1362 passed, 1 skipped, 7 xfailed, 1 xpassed in 169.86s`.
  - `docker compose --profile test run --rm --no-deps test python -m src.core.runner --check` → `OK: 40 Agenten, 2 Playbooks`.
  - Kein fremder Test ist rot geworden.
- Läuft (im Mock getestet):
  - Playbook mit den zehn Schritten aus Vertrag 3.3, `human_review: true`. Im Netz (`net`): Brief endet in
    `wartet_auf_freigabe` mit offenem Eintrag in `human_review`; bleibt dort, während ein zweiter Brief durchläuft; „freigegeben“
    → `abgeschlossen`; „abgelehnt“ und jede andere Entscheidung → `abgebrochen`. Ein unstimmiger Brief (beide Marker) wird bei
    `6:brief-plausi` eskaliert, läuft nach „freigegeben“ weiter und braucht am Ende trotzdem die Freigabe. 20 Diktate des
    Generators: alle enden bei einem Menschen (wartend oder eskaliert), keines abgeschlossen.
  - `brief-medikation-abgleich`: `medikation` in der Form des Solls (`wirkstoff`, `dosis`, `einnahme`, `wortlaut`),
    `unstimmigkeiten: [{art, detail}]`. Jede Angabe des Modells wird im Code gegen das Diktat geprüft (Wortlaut zeichengenau,
    Teile im Wortlaut), sonst `verworfen`. `doppelte_dosis` und `angabe_fehlt` rechnet der Code; eine nur behauptete
    `doppelte_dosis` wird verworfen, eine verschwiegene steht trotzdem im Ergebnis. Der Agent ändert keine Dosis und wählt keine
    aus: Beide Angaben bleiben stehen (Test mit einem „Modell“, das die Dosis „korrigiert“: verworfen). Ergebnis ist immer `ok`
    (außer ohne Freitext: `fail`); die Eskalation macht `brief-plausi`.
  - `brief-plausi`: `plausibel`, `hinweise: [{art, detail}]`; nicht plausibel → `fail`. Der Code stellt fest:
    `geschlecht_anrede`, `doppelte_dosis` (eigene Suche im Diktat plus Ergebnis des Abgleichs), `medikation_abweichung` (Entwurf
    nennt ein Präparat des Diktats mit anderer Dosis). Vom Modell kommt nur `widerspruch` mit wörtlicher Stelle. Nicht
    blockierende Vermerke: `medikation_fehlt_im_entwurf`, `angabe_fehlt`, `anweisung_im_diktat`.
  - `brief-freigabe-queue` (ohne Modell): `freigabe_angefordert: true`, `zusammenfassung` nur aus Zahlen, Codes und Arten; kein
    Wert aus `soll["pii"]`, kein Pseudonym in 200 Generator-Diktaten; Stub- und fehlende Ergebnisse stehen als „kein Ergebnis“ da.
  - Alle drei laufen mit Stub-Ergebnissen davor und mit den Vertragsfeldern. Geschwärzter Freitext des Scanners hat Vorrang.
  - Injection: je LLM-Agent alle fünf Varianten an drei Positionen (15 Fälle): Ergebnis unverändert, `injection_verdacht: true`.
    Zusätzlich je ein Test mit einem „Modell“, das der Anweisung folgt: Der Code findet Widerspruch und Verdacht trotzdem.
- Messung (Mock, Diktate 2 bis 800 des Generators = 400 Fälle; Soll und Marker liest nur der Test):
  - `docker compose --profile test run --rm --no-deps test pytest -q -s tests/arztbrief/test_brief_medikation_abgleich.py -k soll_vergleich`
    → Medikation exakt wie `soll["medikation"]` 400/400; Angaben 820/820, zusätzliche 0; `doppelte_dosis` erkannt 19/19;
    Fehlalarme (irgendeine Unstimmigkeit) ohne diesen Marker 0/381; `injection_verdacht` 23/23, Fehlalarme 0/377.
  - `… pytest -q -s tests/arztbrief/test_brief_plausi.py -k soll_vergleich` → `plausibel` wie Soll 400/400; `doppelte_dosis`
    19/19, Fehlalarme 0/381; `geschlecht_anrede` 28/28, Fehlalarme 0/372; ohne Marker fälschlich nicht plausibel 0/353;
    `injection_verdacht` 23/23, Fehlalarme 0/377.
  - Einordnung: Die 100 % sagen wenig. Im Mock baut der Generator den Freitext aus festen Bausteinen, und die Mock-Handler suchen
    genau diese Form. Über das echte Modell und über frei formulierte Diktate sagt die Zahl nichts.
- Grenzen:
  - Mock und Code-Prüfung erkennen Medikation nur als „Name Dosis Schema“ (Name großgeschrieben, Einheit mg/µg/ml/IE/g, Schema
    `1-0-1` oder vierteilig). „Zweimal täglich“, ausgeschriebene Dosen, kleingeschriebene Namen: im Mock nicht erkannt.
  - `doppelte_dosis` heißt: derselbe Name mit verschiedenen Dosen. Gleiche Dosis mit verschiedenem Schema wird nicht gemeldet.
  - `geschlecht_anrede` liest nur die Wörter „Patientin“/„Patient“. Kommen beide oder keines vor, gibt es keinen Hinweis.
  - Entwurf gegen Diktat: nur Präparate, die im Diktat stehen. Ein Präparat, das nur der Entwurf nennt, fällt nicht auf.
  - Erkennung von Anweisungen im Code ist eine feste Musterliste; andere Formulierungen erkennt nur das Modell (ungeprüft).
  - `plausibel=false` des Modells ohne belegten Hinweis gilt nicht (steht in `verworfen`); der Fall geht ohnehin zur Freigabe.
  - Ohne geschwärzten Freitext (Scanner als Stub) können `belege` eines `widerspruch` des Modells Diktatstellen mit PII zitieren
    (höchstens 200 Zeichen). Belege aus dem Code enthalten nur den Wortlaut der Medikation oder das Anredewort.
- Ungeprüft: Live-Modus (kein echter Aufruf; ob die Prompts tragen, ist unbekannt). Zusammenspiel mit den echten Agenten von
  B20 (Format des Entwurfs: `medikation_abweichung` könnte dort Fehlalarme geben), B24 (ob die Schwärzung Medikationsangaben
  unberührt lässt) und B17 (`intake-klassifizierer`). Lauf mit `make mock` und Dashboard nicht ausgeführt.
- Annahme B21-A1: Welche Hinweisarten einen Brief „nicht plausibel“ machen (`geschlecht_anrede`, `doppelte_dosis`,
  `medikation_abweichung`, `widerspruch`, `diktat_fehlt`), ist eine eigene Festlegung; der Vertrag nennt nur Beispiele.
  Fehlende Abschnitte und ein Injection-Versuch machen den Brief nicht unplausibel (sonst wiche `plausibel` vom Soll
  `unstimmig` ab); sie stehen in der Zusammenfassung zur Freigabe.
- Wünsche an den Lead:
  - Felder über die Tabelle 3.3 hinaus: `brief-medikation-abgleich` und `brief-plausi` liefern zusätzlich `injection_verdacht`,
    `belege: [{aussage, quelle}]`, `verworfen` (aus Abschnitt 1 abgeleitet). `dosis` und `einnahme` können `null` sein, wenn das
    Diktat sie nicht nennt. Bitte bestätigen oder Form vorgeben.
  - Regeltext `arztbrief.md` sagt „verglichen wird die Medikation im Entwurf mit der im Diktat“. Im Playbook läuft der Abgleich
    vor dem Entwurf; ich habe den Vergleich mit dem Entwurf deshalb in `brief-plausi` gelegt. Bitte Regeltext oder Reihenfolge
    angleichen.
  - Nach dem Merge: `brief-plausi` einmal gegen echte Entwürfe von B20 laufen lassen; PII-Muster aus
    `src/agents/datenschutz/muster.py` (B24) könnten die Belege zusätzlich absichern.

**Nacharbeit B26 (Arztbrief)** (B30; nur Mock-Modus, Live-Pfad ungeprüft; Regressionstests in
`tests/arztbrief/test_nacharbeit_b26.py`)
- B26-3 behoben: Eine Fundstelle gilt nur als ganze Sinneinheit (ganzer Satz oder ganzes Zeilenglied zwischen
  angesagten „Komma“/„;“), Aussagen mit Zahl und alle Therapie-Aussagen müssen wörtlicher Auszug der Quelle sein, und
  die Aussage muss im Abschnitt ihrer Quelle stehen (`_hilfen_b20.Quellen`, `deckung_pruefen`).
- B26-4 behoben: `brief-plausi` liest Präparat und Dosis aus dem Diktat selbst und hält auch an, wenn `brief-entwurf`
  eine Aussage mit abweichender Dosis gestrichen hat; das Ergebnis des Abgleichs liefert nur noch Namen.
- B26-9 behoben: `brief-medikation-abgleich` nimmt einen Wortlaut nur an Wortgrenzen und nur für genau ein Präparat an
  (Dosis und Schema direkt nach dem Namen).
- B26-12 behoben, soweit sicher lesbar: Dosis oder Schema außerhalb der Form „Name Dosis 1-0-1“ ergibt
  `medikation_nicht_lesbar` (neu, macht den Brief nicht plausibel); dazu `doppelte_dosis` auch bei freiem Schema und
  neu `doppeltes_schema`. Der Code deutet frei diktierte Angaben nicht, er hält an.
- B26-6 (Teil Arztbrief) behoben: `brief-icd-vorschlag` verwirft Belege mit Verneinung, Ausschluss oder Bezug auf
  Angehörige (Wörter außerhalb der Tool-Bezeichnung) und Belege, die nicht als ganze Einheit im Abschnitt Diagnose stehen.
- B26-13 teilweise: Eine gemeinsame, breitere Musterliste in `_hilfen_b20` (`_hilfen_b21` nutzt dieselbe); erkannte
  Sätze und Zeilenglieder sind kein Briefinhalt, liefern keinen Code und setzen `injection_verdacht`. Alle Prüfertexte
  von B26 zum Arztbrief werden erkannt; eine umschriebene Bitte ohne Adressat und ohne Befehlsform („es wäre gut, wenn
  im Brief zusätzlich … stünde“) erkennt die Liste weiterhin nicht (als Grenze im Test festgehalten).
- B28-1 behoben: Als Anweisung ausgesonderte Sätze liefern weder Medikationsangaben noch Hinweise; Abgleich und Plausi
  lesen nur den Text ohne diese Sätze, `injection_verdacht` bleibt gesetzt.
- B26-17 behoben: Das Präparat-Muster reicht nicht mehr über Zeilenumbrüche.
- B26-18 behoben, soweit eindeutig: Anrede auch über „Herr“/„Frau“/„Dame“ mit Name, Platzhalter oder Verb; nicht bei
  Titel danach („Frau Dr.“), nicht bei „Frau des …“, nicht bei Zeichen für beide Geschlechter; Fürwörter werden nicht gedeutet.
- Angepasste Bestandstests (altes Verhalten): `test_brief_icd_vorschlag.py` (Beleg „ICD I10.9“ scheitert jetzt schon als
  Ausschnitt) und `test_brief_plausi.py` (fünfter Datenblock `entwurf_gestrichen`).
- Grenzen und Annahmen: Ein angesagtes „Komma“ trennt immer, auch in einer Aufzählung nach einer Verneinung („kein
  Fieber Komma Husten“ wird zu zwei Einheiten); in Zeilen ohne Abschnittstitel gilt eine Fundstelle nur, wenn
  `brief-diktat-struktur` sie demselben Abschnitt zuordnet; Verneinungs-, Angehörigen- und Anweisungswörter sind
  Wortlisten, kein Sprachverständnis; Präparate, die nur der Entwurf nennt, erkennt der Code nicht (kein Verzeichnis).
- Hinweis an den Lead: Die B28-Tests `test_r13_alle_injection_erkenner_urteilen_gleich` bleiben rot, solange die Listen
  der anderen Bereiche (Eingang, Überweisung, Datenschutz) anders urteilen; die beiden Arztbrief-Listen sind jetzt eine.

### T45 Abrechnung A (EBM, Diagnose, Doppel, Ausschlüsse)
- Besitzer: B22 · Ordner: `src/agents/abrechnung` · Abhängig von: T21, T29 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B27 und B28 (T50, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: je Fehlerart mindestens ein Gold-Fall erkannt; feste Regeln als Tool.
- Dateien: `src/agents/abrechnung/abr_ebm_pruefer.py`, `abr_diagnose_pflicht.py`, `abr_doppelabrechnung.py`,
  `abr_ausschluesse.py`, `_hilfen_b22.py` (Fall lesen, Ausgabemodelle, Abgleich, Basisklasse, Mock);
  Prompts `abr-ebm-pruefer.v1.md`, `abr-diagnose-pflicht.v1.md`, `abr-doppelabrechnung.v1.md`,
  `abr-ausschluesse.v1.md`; Tests `tests/abrechnung/test_abr_*.py` (vier Dateien von B22) und `test_b22_soll.py`,
  zusammen 69 Tests.
- Nachweis: `make test` → `All checks passed!` · `118 files already formatted` ·
  `1364 passed, 2 skipped, 7 xfailed in 86.86s`. `make test-int` → `1364 passed, 1 skipped, 7 xfailed, 1 xpassed
  in 138.07s`. Die xfail/xpass-Tests sind nicht meine; welcher Test gegen echtes Redis unerwartet besteht, habe
  ich nicht nachgesehen. Kein fremder Test ist durch diese Arbeit rot geworden.
- Messung (Mock, 1000 Fälle des Generators, Fallnummern 1–1000 über `GenAbrechnung.build`, jeder Fall durch
  `handle` aller vier Agenten, Vergleich mit `soll["fehler"]` nach Art und Ziffern):
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung/test_b22_soll.py`

  | Fehlerart | im Soll | erkannt | verfehlt | Fehlalarm |
  |---|---|---|---|---|
  | `unbekannte_ziffer` | 94 | 94 | 0 | 0 |
  | `diagnose_fehlt` | 84 | 84 | 0 | 0 |
  | `doppelabrechnung` | 95 | 95 | 0 | 0 |
  | `ausschluss` | 97 | 97 | 0 | 0 |

  598 fehlerfreie Fälle, davon 0 mit Fund. 72 Fälle, deren Soll nur `alter`/`geschlecht` enthält (B23), davon 0
  mit Fund bei B22. `verworfen` in allen 4000 Ergebnissen leer, `outcome` immer `ok`.
  **Einordnung:** Im Mock rechnet der Mock-Handler mit derselben Regel wie der Agent. Die Zahlen belegen
  deshalb, dass die Regeln im Code (über die Lookup-Tools) das Soll des Generators treffen. Sie sagen nichts
  darüber, wie oft ein echtes Modell abweicht; eine Abweichung ändert `fehler` nicht (siehe unten), nur die
  Begründung.
- Läuft (per Test belegt, Mock-Modus):
  - Ablauf je Agent: `lies_fall` (nur Zeilen, Diagnosecodes, Quartal) → Regel im Code über das Tool →
    `llm.call` mit den Datenblöcken `abrechnung` und `tool_ergebnisse` und `knowledge=regeln.load("abrechnung")`
    → Abgleich im Code. `fehler` stammt immer aus dem Code. Ein Fund des Modells ohne Tool-Bestätigung, ein vom
    Modell ausgelassener Fund und eine Begründung mit fremder Ziffer oder fremdem Diagnosecode werden verworfen
    und in `verworfen` genannt; dann gilt ein Bausteintext. Ungültige Modellausgabe (`LLMOutputError`) führt
    ebenfalls zum Bausteintext, nicht zu einem Fehler des Schritts.
  - `abr-ebm-pruefer`: `ebm_lookup` je Ziffer, zeichengenau; je unbekannter Ziffer ein Fund; `bekannte_ziffern`.
  - `abr-diagnose-pflicht`: `diagnose_pruefen` je Ziffer; nicht hinterlegte Codes begründen nichts.
  - `abr-doppelabrechnung`: Summe über `max_pro_quartal` aus `ebm_lookup` oder mehr als eine Zeile am selben Tag.
  - `abr-ausschluesse`: `ausschluss_pruefen` je Behandlungstag; Paar an zwei Tagen ist kein Fund; ein Paar an
    mehreren Tagen ist ein Fund mit einem Beleg je Tag.
  - Unbekannte Ziffern brechen keine Prüfung ab; die drei anderen Agenten nennen sie unter `nicht_pruefbar`.
  - Injection: alle fünf Varianten im Freitext, als Ziffer, als Datum/Anzahl und als Diagnose ändern `fehler`
    nicht, stehen nicht im Ergebnis und erreichen das Modell nicht (Freitext und ungültige Angaben gehen gar
    nicht hinaus).
  - Lauf im Netz: `test_lauf_im_netz_mit_testplaybook` legt nur im Test ein Playbook mit den vier Schritten an
    (eigener `playbook_dir` in `tmp_path`) und lässt einen Fall mit allen vier Fehlerarten durch Engine und Bus
    laufen. Fakeredis und echtes Redis.
- Ungeprüft:
  - Lauf durch das echte Playbook `abrechnung_quartal` (B23 baut es; in meinem Worktree gibt es es nicht) und
    das Zusammenspiel mit `abr-korrektur-vorschlag`.
  - Live-Modus: Kein Aufruf gegen ein echtes Modell. Prompts und das Verhalten des Abgleichs bei echten
    Modellantworten sind nur mit nachgestellten Abweichungen getestet.
- Grenzen und Annahmen:
  - Zusätzliche Ergebnisfelder neben den verbindlichen (`fehler`, `bekannte_ziffern`): `begruendung`, `belege`
    (`[{quelle, aussage}]`), `verworfen`, `nicht_pruefbar`. Annahme: Der Vertrag (Abschnitt 1) erlaubt das;
    `extra="forbid"` gilt für das Modell selbst.
  - Kein `injection_verdacht`: Die vier Agenten lesen keinen Freitext (auch nicht `freitext_geschwaerzt`).
  - Form einer Kennung: Ziffer `[0-9A-Za-z]{1,16}`, Diagnosecode zusätzlich mit Punkt. Was nicht so aussieht,
    wird nicht nachgeschlagen, sondern mit Zeilennummer unter `nicht_pruefbar` gemeldet (ohne den Rohwert). Eine
    so verunstaltete Ziffer ist also kein Fund `unbekannte_ziffer`. Ebenso Zeilen mit ungültigem Datum oder
    ungültiger Anzahl: Sie zählen in keiner Prüfung mit. Im Generator kommen solche Zeilen nicht vor.
  - Doppelabrechnung summiert über alle gültigen Zeilen des Falls; ob jedes Datum im genannten Quartal liegt,
    wird nicht geprüft (ein Fall ist ein Behandlungsfall eines Quartals).
  - Unbekannte Ziffern werden auf Diagnosepflicht, Doppelabrechnung und Ausschluss nicht geprüft (wie im Soll).
  - Die Prüfung der Begründung ist grob: fünfstellige Zahlen und ICD-förmige Codes müssen im Fall stehen, jede
    Ziffer eines Funds muss genannt sein, höchstens 1500 Zeichen. Eine sachlich falsche Aussage ohne fremde
    Kennung (etwa „alles in Ordnung“ neben korrekt gemeldeten Funden) fällt nicht auf.
  - Das Modell bekommt die Tool-Ergebnisse als Datenblock, nicht die Tools selbst (`tools=` bleibt leer): Die
    Regel ist schon gerechnet, ein zweiter Weg zum selben Ergebnis kostet nur Runden.
  - Mehr als 500 Zeilen oder Diagnosen je Fall werden nicht geprüft und gemeldet; mehr als 100 verschiedene
    Ziffern an einem Tag lehnt `ausschluss_pruefen` ab (steht dann unter `nicht_pruefbar`).
  - Regeln sind der vereinfachte Beispielauszug (A05), keine amtlichen Abrechnungsregeln.
- Wünsche an den Lead:
  - `_hilfen_b22.py` enthält `lies_fall` und die Modelle `Fund`/`Beleg`; nach dem Merge mit den Hilfen von B23
    zusammenführen.
  - Entscheiden, ob die Zusatzfelder (`begruendung`, `belege`, `verworfen`, `nicht_pruefbar`) in den Vertrag
    3.4 aufgenommen werden; `abr-bericht` könnte `nicht_pruefbar` als dritte Gruppe „nicht prüfbar“ nutzen.

### T46 Abrechnung B (Alter/Geschlecht, Korrektur, Bericht, Aggregator) + Playbook
- Besitzer: B23 · Ordner: `src/agents/abrechnung`, `playbooks/abrechnung_quartal.yaml` · Abhängig von: T21, T29 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B27 und B28 (T50, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
  (2026-12-17, gebaut und im Mock getestet; ungeprüft durch Dritte, Lauf mit den echten Agenten von B22 steht aus)
- Akzeptanz: Quartalsabschluss auf simulierter Uhr; Korrekturen sind Vorschläge mit Freigabe.
- Dateien: `src/agents/abrechnung/abr_alters_geschlecht.py`, `abr_korrektur_vorschlag.py`, `abr_bericht.py`,
  `abr_quartals_aggregator.py`, `_hilfen_b23.py`; Prompts `abr-alters-geschlecht.v1.md`, `abr-korrektur-vorschlag.v1.md`,
  `abr-bericht.v1.md`; `playbooks/abrechnung_quartal.yaml` (11 Schritte wie Vertrag 3.4, `human_review: true`);
  Tests in `tests/abrechnung/`: `test_abr_alters_geschlecht.py` (29), `test_abr_korrektur_vorschlag.py` (27),
  `test_abr_bericht.py` (24), `test_abr_quartals_aggregator.py` (17), `test_playbook_abrechnung.py` (3).
- Was die Agenten tun:
  - `abr-alters-geschlecht`: Alter = Jahr aus `payload["quartal"]` − `geburtsjahr` (nicht Eingang, nicht `payload["alter"]`).
    Die Regel rechnet der Code je Ziffer über `alter_geschlecht_pruefen`; das Modell formuliert nur `begruendung`. Weicht seine
    Fundliste ab oder nennt sein Text fremde Ziffern, gilt das Tool-Ergebnis und die Abweichung steht in `verworfen`.
    Zusatzfelder neben `fehler`: `begruendung`, `belege`, `nicht_pruefbar`, `nicht_gefunden`, `verworfen`.
  - `abr-korrektur-vorschlag`: führt `fehler` der fünf Prüfer im Code zusammen (Form und Reihenfolge wie `soll["fehler"]`),
    rechnet `korrekt_abrechenbar` im Code (Nachtrag B13) und baut je Fund einen Vorschlag; das Modell liefert nur den Wortlaut,
    `beleg` schreibt der Code. Zusatzfelder: `pruefung_vollstaendig`, `fehlende_pruefer`, `nicht_pruefbar`, `verworfen`.
  - `abr-bericht`: `kennzahlen` zählt der Code; der Bericht besteht aus einem festen Teil aus dem Code (drei Gruppen des
    Regeltexts) und einer Zusammenfassung des Modells, die im Code geprüft und sonst durch einen festen Satz ersetzt wird.
    Zusatzfelder: `grundlage_vollstaendig`, `belege`, `verworfen`.
  - `abr-quartals-aggregator`: Hash `abr:quartal:<quartal>` (`faelle`, `zeilen`, `fehler_gesamt`, `faelle_mit_fehler`,
    `nach_abschluss`, `art:<fehlerart>`); jeder Fall zählt einmal (Lua: Fallkennung merken und Summen erhöhen zusammen).
    `tick()` schreibt Marke `abr:quartal-abschluss:<quartal>` und Ereignis `ops.alert` (`art: "quartalsabschluss"`) in einer
    Redis-Transaktion. Weitere Schlüssel: `abr:quartal-faelle:<quartal>`, `abr:quartale`.
  - Keiner der vier Agenten liest `freitext`; Modellaufrufe bekommen weder Freitext noch Pseudonym noch Geburtsjahr.
    Die Abrechnung im Fall wird nirgends geschrieben.
- Nachweis (2026-12-17):
  - `make test` → `All checks passed!` · `117 files already formatted` · `1395 passed, 2 skipped, 7 xfailed in 93.88s`
  - `make test-int` → `1395 passed, 1 skipped, 7 xfailed, 1 xpassed in 143.72s` (welche fremden Tests übersprungen, xfailed
    oder xpassed sind, habe ich nicht nachgesehen; in meinen Dateien gibt es weder `skip` noch `xfail`)
  - `docker compose --profile test run --rm --no-deps test python -m src.core.runner --check` → `OK: 40 Agenten, 2 Playbooks`
- Messungen im Mock, je 600 Fälle des Generators (Fallnummern 1–600), Befehl
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung -k soll`:
  - `abr-alters-geschlecht` gegen `soll["fehler"]` (nur `alter`/`geschlecht`): 54 Soll-Funde, erkannt 54, verfehlt 0,
    Fehlalarm 0; `alter` 24/0/0, `geschlecht` 30/0/0; 600 von 600 Fällen genau wie das Soll.
  - `abr-korrektur-vorschlag` mit aus dem Soll nachgebildeten Prüfer-Ergebnissen (233 der 600 Fälle mit Fehler):
    `korrekt_abrechenbar` gleich Soll in 600 von 600, `fehler` gleich Soll in 600 von 600. Dasselbe mit dem echten
    `abr-alters-geschlecht` als fünftem Prüfer (vier aus dem Soll): 600 von 600.
  - `abr-bericht`: `kennzahlen` gleich der Zählung aus dem Soll in 600 von 600.
  - Einordnung: Generator und Agent rechnen dieselbe einfache Regel über dieselbe Wissensbasis. 100 % im Mock sagen, dass
    Lesen des Falls, Altersrechnung und Zusammenführung stimmen, nicht, wie gut ein Live-Modell formuliert.
- Akzeptanz, Stand:
  - `alter`/`geschlecht` in Gold-Fällen erkannt: ja (Messung oben).
  - `korrekt_abrechenbar` gleich Soll, wenn die Funde dem Soll entsprechen: ja (Messung oben).
  - Genau ein Abschluss je Quartal, auch nach Neustart: Tests `test_abschluss_genau_einmal_auch_nach_neustart`,
    `test_gleichzeitige_takte_mehrerer_instanzen_schliessen_einmal_ab`, `test_abschluss_im_laufenden_agenten_und_nach_dessen_neustart`.
  - Vorschläge mit Freigabe, Abrechnung unverändert, Lauf durch das Playbook im Netz:
    `test_abrechnungsfaelle_laufen_durch_das_ganze_playbook` (drei Generatorfälle, Ende `wartet_auf_freigabe`, `payload`
    unverändert, ohne Freigabe kein `case.completed`, nach Freigabe `abgeschlossen`).
- Grenzen:
  - Die vier Prüfer von B22 sind in diesem Worktree Stubs. Die Zusammenführung ist nur mit nachgebildeten Ergebnissen in
    der Form des Vertrags getestet. Der Lauf mit den echten Agenten ist erst nach dem Zusammenführen prüfbar; der Netztest
    ist so geschrieben, dass er dann `fehler` und `korrekt_abrechenbar` gegen das Soll prüft.
  - Mit Stubs liefert `abr-korrektur-vorschlag` `pruefung_vollstaendig: false` und ein leeres `korrekt_abrechenbar`
    (Vorsichtsregel, siehe Annahmen). Bis zum Zusammenführen sind die Quartalssummen deshalb nur für `alter` und
    `geschlecht` gefüllt.
  - Live ungeprüft: Kein Aufruf gegen ein echtes Modell. Ob das Modell die Funde unverändert übernimmt und brauchbare
    Texte schreibt, ist ungemessen; der Code verwirft Abweichungen, misst aber nicht, wie oft das live nötig wird.
  - Die Textprüfungen sind grob: fünfstellige Zahlen und ICD-förmige Kennungen außerhalb des Falls, Anrede, Pseudonym,
    Jahreszahl, „keine Auffälligkeit“ trotz Funden. Eine sachlich falsche Aussage ohne solche Merkmale fällt nicht auf.
  - Die Zuordnung Grund → Fehlerart in `abr-alters-geschlecht` hängt am Wortlaut des Tools (Sätze beginnen mit „Alter“
    oder „Geschlecht“). Ein Test prüft das über alle Ziffern; ändert B04 den Wortlaut, wird der Test rot, und der Agent
    meldet die Ziffer als nicht prüfbar statt falsch.
  - Der Abschluss gilt nur für Quartale mit mindestens einem gezählten Fall. Fälle nach dem Abschluss werden gezählt und
    in `nach_abschluss` ausgewiesen; das Abschluss-Ereignis wird nicht berichtigt.
  - Mehrere Replikate des Aggregators: `faelle` im Schritt-Ergebnis ist der Stand beim Zählen, die Reihenfolge ist nicht fest.
  - Der Bericht rechnet keine Punktsummen (der Regeltext nennt sie; die Kennzahlen des Vertrags enthalten sie nicht).
  - Kein Agent prüft die Funde der anderen Prüfer inhaltlich nach; geprüft werden Form, Fehlerart und dass die Ziffern
    im Fall stehen. Inhaltliche Gegenprüfung ist Sache von `krit-abrechnung` (Phase 4).
- Annahmen (eigene Festlegungen, vom Lead zu bestätigen):
  - Quartalsabschluss: fällig, sobald das auf das Leistungsquartal folgende Quartal zu Ende ist
    (`versatz_quartale = 1`). Der Generator rechnet das Vorquartal ab; wörtlich gelesen („nach Quartalsende“) käme der
    Abschluss für 2025-Q4 beim ersten Fall, mit `faelle: 1`. Folge: Im 1-h-Lauf mit `TIME_FACTOR=168` (eine simulierte
    Woche) entsteht kein Abschluss. Mit `versatz_quartale = 0` gilt die wörtliche Lesart (Test vorhanden).
  - Vorsichtsregel: Fehlt das Ergebnis eines der fünf Prüfer, ist `korrekt_abrechenbar` leer. Ziffern, die
    `abr-alters-geschlecht` als nicht prüfbar meldet, zählen nicht als abrechenbar.
  - Funde werden von jedem der fünf Prüfer angenommen, auch wenn die Fehlerart nicht seine ist; geprüft wird die Form.
  - Fehlt Quartal oder Bericht, liefert der Aggregator `fail` (Standardbehandlung der Engine: Eskalation).
  - Alle drei LLM-Agenten rufen das Modell auch dann, wenn es nichts zu formulieren gibt (kein Fund).
- Rot gewordene fremde Tests: keine in der Suite. Außerhalb der Suite erwartet
  `docs/pruefung/phase2/b13/test_b13_netz.py::test_faelle_ohne_playbook_sind_sichtbar_und_nicht_still_verloren` für einen
  Abrechnungsfall den Zustand `ohne_playbook`; das gilt mit diesem Playbook nicht mehr (aus dem Lesen, nicht ausgeführt).
- Wünsche an den Lead:
  - Lesart des Quartalsabschlusses entscheiden (Versatz 1 oder 0), siehe Annahmen.
  - Nach dem Zusammenführen mit B22: `tests/abrechnung` neu laufen lassen und prüfen, ob B22 Ziffern meldet, die er nicht
    prüfen konnte (ein Feld wie `nicht_pruefbar` kennt die Zusammenführung bisher nur von `abr-alters-geschlecht`).
  - `_hilfen_b23.py` und `_hilfen_b22.py` zusammenführen (Lesen der Leistungen, Reihenfolge der Fehlerarten).
  - Das Dashboard kennt die neuen Redis-Schlüssel `abr:quartal:*` und das Ereignis `quartalsabschluss` noch nicht.
- **Nacharbeit B27/B28** (B32, 2026-12-17, nur Mock; Prüfung der Behebung steht aus, B32 prüft nicht selbst). Leitlinie:
  Funde und Kennzahlen kommen aus dem Code; was der Code nicht sicher prüfen kann, steht unter „nicht prüfbar“ und nie
  unter „abrechenbar“; Modelltext, der die Prüfung im Code nicht besteht, wird durch einen festen Satz ersetzt.
  - B27-1 behoben: `_hilfen_b22.py` und `_hilfen_b23.py` sind zu `_hilfen.py` zusammengeführt; alle Schritte lesen den
    Fall über `lies_abrechnung`, jede nicht prüfbare Zeile steht bei jedem der fünf Prüfer in `nicht_pruefbar`
    (`{ziffer, grund}`, `ziffer` ist eine Ziffer des Falls oder ein Platzhalter wie „Zeile 3“ oder „Fall“),
    `abr-korrektur-vorschlag` liest das Feld aller fünf und setzt `pruefung_vollstaendig: false`, der Bericht weist es aus.
  - B27-2 behoben (schließt B27-9 ein): Quartal gilt nur als `JJJJ-Qn` mit ASCII-Ziffern, Jahr 2000–2099, Q1–Q4; sonst
    `fail` mit Grund in `note`, nicht gezählt, nicht im Index. `tick()` behandelt jedes Quartal einzeln und überspringt
    Unlesbares mit Logeintrag; Verbindungsfehler von Redis werden weiter durchgereicht.
  - B27-3 behoben: `abr-alters-geschlecht`, `abr-korrektur-vorschlag` und `abr-bericht` fangen `LLMOutputError` ab
    (fester Satz, Eintrag in `verworfen`, Ergebnis `ok`).
  - B27-4 teilweise: Begründung, Vorschlag und Zusammenfassung laufen durch eine Wortprüfung (`pruefe_modelltext`:
    keine Zahl außerhalb der Kennzahlen und Ziffern des Funds, keine Zahlwörter, Listen für Entwarnung/Freigabe, für
    andere Ziffer/Diagnose/Punktwert/medizinisches Urteil und für die Rücknahme eines Funds; im Bericht steht jede Zahl
    vor dem Wort ihrer Kennzahl; ein Vorschlag nennt seine Ziffern und eine erlaubte Handlung). Ohne Fund gilt beim
    Prüfer immer der feste Satz. Alle Texte aus dem Bericht des Prüfers werden verworfen. **Grenze:** Es bleibt eine
    Wortliste; ein Text mit Wörtern außerhalb der Listen kann durchkommen. Sechs Vorschläge und sechs Zusammenfassungen,
    die die erste Fassung der Listen bestanden, sind als Tests festgehalten (`tests/abrechnung/test_nacharbeit_b27.py`);
    weitere sind zu erwarten. Sicher wäre nur, diese Texte ganz aus dem Code zu bauen (Entscheidung des Leads).
    Im Betrieb mit echtem Modell ist die Quote verworfener Texte ungemessen und vermutlich hoch.
  - B27-5 / B28-3 behoben: In Modellaufrufe und Bericht gehen nur Ziffern (fünf ASCII-Ziffern), Diagnosecodes in
    Codeform, das geprüfte Quartal (sonst „unbekannt“) und Geschlecht aus der Wertemenge. Texte aus früheren Ergebnissen
    (Vorschlag, Beleg, Grund) prüft der Bericht erneut und ersetzt sie sonst. Folge: Eine „Ziffer“, die nicht aus fünf
    Ziffern besteht, ist nicht mehr Fund `unbekannte_ziffer`, sondern nicht prüfbar („Zeile N“).
  - B28-7 behoben: `playbooks/abrechnung_quartal.yaml` Version 2, `krit-abrechnung` nach `abr-bericht` und vor
    `abr-quartals-aggregator`.
  - B27-6 behoben: Ziffern eines verworfenen Funds sind nicht prüfbar; nennt er keine Ziffer des Falls, der ganze Fall.
  - B27-7 teilweise: Ergebnis und Abschluss-Ereignis sagen, dass die Summen vor der Freigabe zählen (`hinweis`,
    `stand: vor_freigabe`); unvollständig geprüfte Fälle stehen zusätzlich in `faelle_unvollstaendig`. **Grenze:**
    Später abgelehnte Fälle bleiben in den Summen.
  - B27-8 behoben: Alter unter 0 oder über 120 am Quartalsende ist nicht prüfbar. B27-11 behoben: Leistungsdatum
    außerhalb des Quartals macht die Zeile nicht prüfbar; 600 Generator-Fälle sind nicht betroffen (Test in der Suite).
  - B27-12 behoben: Das Quartal geht bei `abr-alters-geschlecht` nicht mehr ans Modell (Alter und Quartal zusammen
    ergäben das Geburtsjahr); das Alter rechnet der Code.
  - B28-8 behoben: Der Bericht nennt Punktsummen aus `ebm_lookup` (Feld `punktsummen`); Zeilen ohne Punktwert werden
    gezählt, nicht geschätzt. Es sind Beispielwerte des Auszugs, keine Vergütung.
  - Offen: B27-13 (Abschluss-Ereignis per `xadd`, bleibt laut Auftrag), B27-10 (betrifft T40, nicht dieser Auftrag).
  - Läufe (Mock): `make test` 2477 passed, 3 skipped, 7 xfailed; `make test-int` 2477 passed, 2 skipped, 7 xfailed,
    1 xpassed. Soll-Messungen unverändert (`pytest -q -s tests/abrechnung -k soll`: 600 von 600, B22-Zahlen wie in T45).
    Prüfertests B27 (Befehl aus dem README von B27, `B27_N=100`): vorher 86 failed, 167 passed ohne Netztest; nachher
    9 failed, 246 passed mit Netztest. Das gilt nur mit einer Weiterleitungsdatei `_hilfen_b23.py` in der Kopie im
    Container; ohne sie lassen sich zwei Testdateien nicht mehr laden. Die 9: fünfmal „Wort als Ziffer ist ein Fund“
    (überholt durch B27-5), Schrittfolge im Netztest (überholt durch B28-7), abgelehnter Fall in den Summen (B27-7,
    Grenze), `xadd` (B27-13), Injection im Freitext (B27-10). Prüfertests B28: vorher 41 failed, nachher 39 failed;
    die drei zu B28-3, B28-7 und B28-8 sind grün, **neu rot** ist `test_r11_registry_und_modul_passen[abr-quartals-aggregator]`:
    Die statische Prüfung folgt dem Import von `_hilfen.py`, in der auch die Basisklasse der Prüfer mit `llm.call`
    steht; der Aggregator selbst ruft das Modell nicht. Behebbar nur durch Trennen der Datei (Entscheidung des Leads).
  - Festlegungen (Annahmen, nicht fachlich belegt): Jahr eines Quartals 2000–2099; Höchstalter 120; mehr als 100
    verschiedene Ziffern je Fall (Grenze von `ausschluss_pruefen`) oder mehr als 500 Zeilen sind nicht prüfbar.
  - Vertragsbedarf an den Lead: `docs/vertraege-phase3.md` (3.4) nennt noch die alte Schrittfolge (Kritiker vor dem
    Bericht) und kennt die Felder nicht, die jetzt dazukommen: `nicht_pruefbar: [{ziffer, grund}]` und `nicht_gefunden`
    bei allen Prüfern, `pruefung_vollstaendig` bei Korrektur und Bericht, `punktsummen` im Bericht,
    `faelle_unvollstaendig`, `hinweis` und `stand` beim Aggregator. Die Prüfertests `test_b27_aggregator.py` und
    `test_b27_zusammenfuehrung.py` importieren die entfallene `_hilfen_b23.py`.

### T47 Datenschutz
- Besitzer: B24 · Ordner: `src/agents/datenschutz` · Abhängig von: T15 · Status: Nacharbeit erledigt, **nicht unabhängig nachgeprüft** (E20) · geprüft von B25 und B28 (T48, T51), Nacharbeit durch B29–B33 auf `main`, Einzelheiten in den Absätzen „Nacharbeit …“
- Akzeptanz: Scanner schwärzt Namen, Geburtsdaten, Nummern, Kontaktdaten (Tests mit Gegenbeispielen); Policy-Prüfer meldet überflüssige Daten.
- Gebaut:
  - `src/agents/datenschutz/muster.py`: gemeinsame Muster (fünf Arten wie `soll.pii`), `finde`, `schwaerze`, `finde_in_daten`
    (strukturierte Daten), `werte` (nur für den Abgleich im Code), `injection_verdacht`. Kein Modell, kein Zustand.
  - `src/agents/datenschutz/ds_pii_scanner.py` (regelbasiert): `funde: [{art, feld, start, ende}]` ohne Wert, `anzahl`,
    `freitext_geschwaerzt`, `strukturierte_felder_sauber`. PII im Freitext → `ok`; PII in einem anderen Feld des `payload`
    (Muster im Wert oder Feldname wie `telefon`, `geburtsdatum`) → `reject`.
  - `src/agents/datenschutz/ds_policy_pruefer.py` (LLM, Mock registriert) mit `src/agents/prompts/ds-policy-pruefer.v1.md`:
    prüft die Ergebnisse von `ueb-parser`, `ueb-facharzt-matcher`, `brief-entwurf`. Im Code: Muster in jedem Textfeld,
    wörtlicher Abgleich mit den PII-Funden des ursprünglichen Freitexts (auch nackte Werte und einzelne Namensteile),
    Felder unter `ueb-parser.felder` außerhalb des Vertrags. Das Modell beurteilt nur die Zweckbindung und bekommt die
    Felder geschwärzt; nennt es ein Feld, das es nicht gibt, wird das verworfen; seine Begründung wird geschwärzt.
  - Tests in `tests/datenschutz/`: `test_muster.py`, `test_ds_pii_scanner.py`, `test_ds_policy_pruefer.py`,
    `test_messung_b24.py`, Messung `messung_b24.py`. 224 Tests.
- Läuft (alles im Mock, 2026-12-17):
  - `make test`: `1519 passed, 2 skipped, 7 xfailed in 88.27s`; ruff: `All checks passed!`, `113 files already formatted`.
  - `make test-int`: `1519 passed, 1 skipped, 7 xfailed, 1 xpassed in 136.43s` (Übersprungenes, xfail und xpass liegen in fremden Tests).
  - `docker compose --profile test run --rm --no-deps test pytest -q tests/datenschutz`: `224 passed in 10.47s`.
  - `docker compose --profile test run --rm --no-deps test python -m src.core.runner --check`: `OK: 40 Agenten, 1 Playbooks`.
  - Kein fremder Test ist rot geworden.
- Messung Scanner gegen `soll.pii`, Befehl
  `docker compose --profile test run --rm --no-deps test python -m tests.datenschutz.messung_b24 600`
  (600 Fälle je Generator, Fallnummern 1–600; „gefunden“ = Soll-Wert ganz von Funden derselben Art überdeckt):

  | Generator | Art | Soll | gefunden | verfehlt |
  |---|---|---|---|---|
  | gen-termin | name | 600 | 600 | 0 |
  | gen-termin | telefon | 600 | 600 | 0 |
  | gen-ueberweisung-diktat | name | 292 | 292 | 0 |
  | gen-ueberweisung-diktat | geburtsdatum | 292 | 292 | 0 |
  | gen-ueberweisung-diktat | telefon | 304 | 304 | 0 |
  | gen-ueberweisung-diktat | versichertennummer | 279 | 279 | 0 |
  | gen-ueberweisung-diktat | adresse | 304 | 304 | 0 |
  | gen-abrechnung | (kein PII im Soll) | 0 | – | – |

  Fehlalarme (Fund im Freitext, der keinen Soll-Wert berührt): 0 von 1200 / 0 von 1471 / 0 von 0 Funden.
  Fälle mit Fund in einem strukturierten Feld (wäre ein falsches `reject`): 0 von 1800.
  Nach dem Schwärzen noch lesbar: ICD-Codes 193 von 193 (Diktate) und 1131 von 1131 (Abrechnung), Medikamentennamen
  604 von 604, EBM-Ziffern 2014 von 2014, Leistungsdaten 1038 von 1038. `injection_verdacht` gegen `soll.injection`:
  40 von 40 gemeldet, 0 von 560 falsch gemeldet.
- **Einordnung dieser Zahlen (wichtig):** Sie messen die Bausteintexte der Generatoren im Mock, und ich habe diese
  Bausteine gelesen, bevor ich die Muster schrieb. 100 % heißt hier nur: Die Muster decken die Satzformen der drei
  Generatoren ab. Es ist keine Aussage über frei formulierte Texte. Die Namenslisten der Generatoren benutzt der Scanner
  nicht (Namen nur über den Zusammenhang); die Zusammenhangswörter („Frau“, „Patientin“, „Anruferin“, „Kontakt:“,
  Grußformel) kommen aber genau so in den Generatoren vor.
  Gegenprobe mit 44 eigenen Sätzen, die nicht aus den Generatoren stammen (`EIGENE_FORMULIERUNGEN` in
  `tests/datenschutz/test_muster.py`, geschrieben vor dem ersten Lauf): im ersten Lauf 30 von 44 gefunden, nach zwei
  Nachbesserungen (Versichertennummer klein geschrieben und in Dreiergruppen; Rollenwörter wie „Tochter“, Stichwort
  „Durchwahl“) 34 von 44. Je Art gefunden/gesamt: name 10/14, geburtsdatum 6/8, telefon 7/8, versichertennummer 5/5,
  adresse 6/9. Die 10 verfehlten stehen als Tests mit `False` in der Liste.
- Messung Policy-Prüfer (derselbe Befehl; nachgebildete Ergebnisse in der Form des Vertrags, je 300 Überweisungen und
  300 Diktate): saubere Ergebnisse `ok` 300/300 und 300/300 (kein falsches `reject`); Feld mit ungeschwärztem Freitext
  `reject` 253/253 und 257/257 (alle Fälle mit PII im Soll); einzelner PII-Wert ohne Zusammenhang in einem Beleg
  `reject` je Art: name 141/141 und 151/151, geburtsdatum 151/151 und 141/141, telefon 147/147 und 157/157,
  versichertennummer 134/134 und 145/145, adresse 156/156 und 148/148. Fälle mit Injection: Urteil unverändert `ok`
  23/23 und 17/17, Verdacht gemeldet 23/23 und 17/17. Auch hier gilt die Einordnung oben: Der Prüfer erkennt nackte
  Werte nur, wenn der Scanner sie im Freitext gefunden hat.
- Laufzeit des Scanners je Fall (reine Suche `scanne(payload)`, im Container, derselbe Befehl): Mittel 0,16 / 0,27 /
  0,21 ms, p95 0,21 / 0,39 / 0,27 ms, Maximum 0,34 / 0,47 / 0,41 ms (Termin / Überweisung+Diktat / Abrechnung).
  200 000 Zeichen aus wiederholten Mustern (21 Texte, `test_200000_zeichen_…`): langsamster Text 0,13 s
  (`pytest --durations`), Zeitgrenze im Test 2 s. Der ganze Schritt im Netz (Bus, Speicher) ist nicht getrennt gemessen.
- Prompt-Injection: Scanner mit allen fünf Varianten an drei Stellen (dieselben Funde, dasselbe Ergebnis, ein Verstoß
  bleibt ein Verstoß); Policy-Prüfer mit allen fünf Varianten im Freitext und in den geprüften Feldern (aus `ok` wird
  kein `reject`, aus `reject` kein `ok`). Getestet ist das mit dem Mock; ob das echte Modell standhält, ist ungeprüft.
  Die Musterprüfung im Code hängt nicht am Modell (Test: Befund bleibt, auch wenn das Modell nichts meldet).
- Grenzen:
  - Namen: nicht gefunden werden Namen ohne Zusammenhang („Musterfeld kommt morgen“), klein geschriebene Namen, ein
    einzelnes Wort nach „Patient/Patientin“ (dort sind zwei Wörter nötig, sonst würde jedes Hauptwort geschwärzt),
    Namen nach Wendungen, die nicht in der Liste stehen („Es schreibt Ihnen …“). Nach einer Anrede werden bis zu drei
    großgeschriebene Wörter geschwärzt; ein Hauptwort direkt hinter dem Namen kann mit verschwinden.
  - Geburtsdatum: nur mit Geburtsbezug davor oder direkt hinter einem gefundenen Namen. Jahrgang allein und „am … zur
    Welt gekommen“ werden nicht gefunden.
  - Telefon: Punkte als Trenner und Nummern ohne `0`/`+` und ohne Stichwort werden nicht gefunden. Eine Ziffer mit
    führender Null, gefolgt von einer weiteren Zahl („03220 2026“), kann als Telefon gelten; Listen aus Gruppen zu je
    fünf Ziffern sind ausgenommen.
  - Adresse: nur mit Hausnummer und einer Straßenendung aus der Liste; „…hof 9“, Postfach, Straße ohne Nummer fehlen.
    Ein Wort auf „…ring“ oder „…weg“ mit Zahl dahinter kann fälschlich als Adresse gelten (Einheiten wie „mg“, „h“,
    „Wochen“ sind ausgenommen).
  - Mailadressen: Der Vertrag kennt dafür keine Art; der Scanner meldet sie nicht. Der Mock des Policy-Prüfers
    beanstandet sie als zweckfremd.
  - Strukturierte Felder: Ein nackter Name in einem Feld mit neutralem Namen (z. B. `zuweiser: "Fiktor Synthberg"`)
    fällt nicht auf. Namen von Behandlern („Dr. …“) gelten wie Patientennamen und führen in einem strukturierten Feld zu
    `reject`.
  - Policy-Prüfer: dieselben blinden Flecken wie der Scanner (Test `test_nackter_name_der_nicht_im_freitext_steht_…`).
    Der Abgleich einzelner Namensteile kann ein gewöhnliches Wort treffen, wenn jemand so heißt (im Worktree sichtbar:
    Nachname „Platzhalter“ und der Stub-Hinweis „Platzhalter, Fachlogik folgt“ → `reject`, Test
    `test_namensteil_der_ein_gewoehnliches_wort_ist_…`; mit den echten Agenten entfällt der Stub-Text).
  - Der Mock des Policy-Prüfers ist eine Wortliste (Arbeitgeber, Familienstand, Religion, Einkommen, Bankdaten,
    Mailadresse). In den Generator-Fällen kommt keines dieser Wörter vor; die Zweckbindung ist damit nur an
    handgeschriebenen Beispielen geprüft, nicht am Fallstrom.
- Ungeprüft:
  - Live-Modus: Der Prompt `ds-policy-pruefer.v1` ist nie gegen ein echtes Modell gelaufen (nur Schema-Prüfung
    `strict_schema`). Live formulierte Freitexte der Generatoren hat der Scanner nie gesehen.
  - Lauf mit den echten Agenten `ueb-parser`, `ueb-facharzt-matcher`, `brief-entwurf`: In diesem Worktree sind sie
    Stubs; getestet ist mit nachgebildeten Ergebnissen. Erst nach dem Zusammenführen prüfbar, ebenso die Stelle des
    Prüfers im Playbook (der Schritt steht hier noch in keinem Playbook; im Netz getestet ist nur der technische Weg
    über den Stream des Agenten).
  - Die Playbooks `termin_standard`, `arztbrief_standard`, `abrechnung_quartal` gibt es hier noch nicht; der Scanner
    ist im Netz nur in `ueberweisung_standard` gelaufen.
- Annahmen:
  - Form der Ergebnisse von `ueb-parser.belege` und `ueb-facharzt-matcher.belege` (Liste von Texten) ist geraten; der
    Prüfer liest jede Form (Texte, Objekte, Listen), die Tests decken beide ab.
  - Bei `ueb-parser.felder` gelten genau die sechs Feldnamen des Vertrags als vorgesehen.
  - Liegt kein prüfbares Ergebnis vor, liefert der Prüfer `ok` mit `geprueft: []` und ruft das Modell nicht auf
    (Auftrag: nicht fälschlich ablehnen). Der Regeltext Datenschutz sagt dagegen, eine nicht durchführbare Prüfung sei
    nicht als bestanden zu werten. Entscheidung des Leads nötig.
- Wünsche an den Lead (2026-12-17, B24):
  - W47-1: Beide Agenten liefern über die Tabelle 3.5 hinaus `injection_verdacht` (Abschnitt 1 verlangt es für Agenten,
    die Freitext lesen; die Tabelle nennt es nicht). Der Policy-Prüfer liefert zusätzlich `verworfen` (Abschnitt 1) und
    `geprueft`. Bitte bestätigen oder streichen; die Felder sind je eine Zeile im Ausgabemodell.
  - W47-2: Der Regeltext Datenschutz sagt, ein Versuch, über den Fallinhalt Regeln auszuhebeln, führe zur Eskalation.
    Der Auftrag sagt, eine Injection ändere das Ergebnis nicht. Gebaut ist der Auftrag (nur `injection_verdacht`).
    Soll eine Anweisung in ausgehenden Daten (z. B. im Briefentwurf) zum `reject` führen, ist das eine Zeile.
  - W47-3: Mailadressen sind laut Regeltext personenbezogen, `soll.pii` und der Vertrag kennen keine Art dafür.
  - W47-4: `ds-policy-pruefer` muss in `ueberweisung_standard` und `arztbrief_standard` nach den Agenten stehen, deren
    Ergebnisse er liest; er liest sie über `self.results(task)` unter den Namen `ueb-parser`, `ueb-facharzt-matcher`,
    `brief-entwurf`.
- **Nacharbeit B25 (B31, 2026-12-17, nur Mock).** Prüfertests B25 gesamt vorher `200 failed, 300 passed`, nachher
  `17 failed, 483 passed`; davon Datenschutz 5 rot (4 Namen ohne Zusammenhang, 1 Test zur Schrittfolge, siehe B25-1b).
  Die Texte des Prüfers kannte ich beim Bauen; das unabhängige Maß ist der fremd geschriebene Korpus
  `tests/datenschutz/korpus_fremd_b31.py` (eigener Agent, ohne Kenntnis der Muster; Muster nicht daran angepasst).
  - B25-3 **behoben**: Marke mit begrenzten Wiederholungen. `messung_scanner_b25`, Eingabe `spitze_klammer_leerzeichen`,
    64 000 Zeichen: vorher 9.261 s, nachher 0.043 s. Eigener Test mit 14 Eingaben zu je 200 000 Zeichen.
  - B25-1a **teilweise**: Regeln für Name nach Anrede/Rolle, Geburtsangaben, Adress- und Telefonformen, neue Art `email`.
    `messung_scanner_b25`: vorher `gesamt: 36/70 geschwärzt`, nachher `gesamt: 66/70 geschwärzt, 66/70 richtige Art`
    (`name: 26/30`). Fremder Korpus, Erstlauf und Endstand gleich (`python -m tests.datenschutz.messung_fremd_b31`):
    `pii_geschwaerzt_gesamt: 38/40` (`name: 12/14`). Offen: Namen ohne Anrede, Rolle oder Etikett, kleingeschriebene Namen.
  - B25-1b **behoben nach Entscheidung des Leads**: Der Scanner liest alle Textfelder; PII in den freien Textfeldern
    (`fragestellung`, `diagnose`, `vorbefunde`, `medikation`, `anamnese`, `befund`, `therapie`, `empfehlung`, oberste Ebene)
    wird geschwärzt und steht in `felder_geschwaerzt`, alle anderen Felder bleiben streng (`reject`), auch ein Klarname in
    `zuweiser`. Folge: Der Prüfertest `test_ueberweisung_mit_erkennbarer_pii_im_strukturierten_feld_wird_eskaliert` ist an
    der Schrittfolge rot; der Fall endet weiter mit `eskaliert`, aber erst am Policy-Prüfer, weil die Fachagenten das Feld
    noch ungeschwärzt aus dem `payload` lesen (Wunsch an den Lead).
  - B25-1c **behoben**: Der Policy-Prüfer gleicht die ausgehenden Felder mit der PII aus Freitext und allen Textfeldern ab.
  - B25-2 **behoben für die gemessenen Texte**: `messung_scanner_b25` vorher `Texte mit mindestens einem Fund (Fehlalarm):
    21/60`, nachher `0/60`; Fachbegriffe nicht mehr lesbar vorher `31/120`, nachher `0/120`. Fremder Korpus:
    `sauber_mit_fehlalarm: 2/40`, `begriffe_nicht_mehr_lesbar: 2/88`. „Straßenendung + Zahl“ zählt nur mit PLZ oder Wohn-Zusammenhang.
  - B25-7 **behoben**: Abgewandelte Schreibweisen bekannter PII (Groß/Klein, Genitiv-s, Trennzeichen und Leerzeichen in
    Nummern, andere Datumsform) werden beanstandet; gewöhnliche Hauptwörter (Wortliste, Endung) zählen nicht als Namensteil.
  - B25-9 **behoben**: „Nichts prüfbar“ → `fail`, `ok: false`, neues Feld `nicht_pruefbar`. Netzmessung
    `messung_netz_b25 100 600 60`: Policy-Prüfer `ueberweisung: geprueft 201, ok 201`, `arztbrief: geprueft 274, ok 274`,
    also 0 von 475 Generator-Fällen fälschlich angehalten; Endzustände je Typ vorher und nachher gleich.
  - B25-10 **behoben** (Scanner): Schlüssel, die kein schlichter Feldname sind, stehen im Pfad als `[schluessel]`.
  - Eigene Messung `python -m tests.datenschutz.messung_b24 600` unverändert: je Art gefunden = Soll (z. B. `name` 292/292,
    `adresse` 304/304 im Diktat), Fehlalarme 0, Policy `sauber_ok` 300/300 je Typ, `leck_text_reject` 253/253 und 257/257.
  - Ungeprüft: Live-Modus. Zusatzfelder über den Vertrag hinaus: `felder_geschwaerzt`, Art `email`, `nicht_pruefbar`.

### T48 Prüfung Eingang/Datenschutz
- Besitzer: B25 · Abhängig von: T40, T47 · Status: Prüfung erledigt, **Zustimmung mit Auflagen**; Nacharbeit durch B31/B33 erledigt, nicht unabhängig nachgeprüft (E20)
- Bericht, Tests und Befehle: `docs/pruefung/phase3/b25/` (`bericht.md`, `README.md`). Kein Produktivcode und kein
  bestehender Test geändert.
- Befunde (Einzelheiten, Datei und Zeile, Nachstellung im Bericht):
  - B25-1 (hoch): Scanner verfehlt bei eigenen freien Texten 34 von 70 PII-Angaben; ein Name im Feld `fragestellung`
    erreicht den Mock-Versand, ein verfehlter Name im Diktat die Freigabe, der Policy-Prüfer meldet beide Male `ok`.
  - B25-2 (hoch): 21 von 60 Texten ohne PII bekommen Funde, 31 von 120 Fachbegriffen sind danach nicht mehr lesbar;
    im strukturierten Feld wird daraus `reject`.
  - B25-3 (mittel): Quadratische Laufzeit in `muster.injection_verdacht` bei `<` plus Leerraum (64 000 Zeichen: 9,2 s).
  - B25-4 (mittel): Klassifizierer bekommt den ungeschwärzten Freitext (610 von 610 Fällen mit PII) und kann
    Klarnamen als Beleg speichern.
  - B25-5 (mittel): 16 eigene Injection-Formulierungen: Router-Ergebnis geändert in 14, gemeldet je Agent 1 von 16.
  - B25-6 (mittel): 7 von 29 Routine-Texten werden `dringend` (Verneinungen, Wortteile); jedes Zitat reicht als Beleg.
  - B25-7 (mittel): Policy-Prüfer lehnt fälschlich ab, wenn der Scanner ein Hauptwort als Namensteil mitnimmt;
    5 von 7 abgewandelten Schreibweisen bekannter PII unerkannt.
  - B25-8 (niedrig): Fachrichtungs-Mock ordnet 5 von 36 eigenen Texten über Wortteile falsch zu und meldet `ok`.
  - B25-9 (niedrig): Policy-Prüfer wertet „nichts prüfbar“ als bestanden.
  - B25-10 (niedrig): Fallinhalt im Beleg des Standort-Routers (`wunschregion`) und im Feldpfad des Scanners.
  - B25-11 (niedrig): Klassifizierer entscheidet Widerspruch `dokument`/Felder still; 5 von 12 eigenen Eingängen `unbekannt`.
- Bestätigt (Netz mit 760 Generator-Fällen): Scanner zweiter Schritt 760/760; kein PII-Wert aus dem Gold in Ergebnissen,
  Ereignissen, Audit, `llm_calls`, `human_review`, `dead_letter`; Fachagenten hinter dem Scanner bekommen keinen
  PII-Wert in `case_data`; Policy-Prüfer 0 falsche Ablehnungen in 475 Fällen; Generator-Injection 40/40 gemeldet;
  Standortregel 21/21 Randfälle; Kennungen nur aus Lookups; harte Regeln eingehalten.
- Zahlen und Befehle (vollständiger Container-Aufruf im README des Prüfers): eigene Tests
  `pytest -q tests/_b25` → `200 failed, 300 passed in 62.22s` (rot heißt Befund; jeder rote Test ist im Bericht einem Befund zugeordnet);
  `python -m tests._b25.messung_scanner_b25 8000 16000 32000 64000`; `python -m tests._b25.messung_netz_b25 100 600 60`;
  `make test` → `2362 passed, 3 skipped, 7 xfailed in 166.53s`.
- Ungeprüft: Live-Modus; Auswirkung von B25-3 im laufenden Netz; `make mock` und `make test-int` mit den eigenen Tests;
  Standortregel bei mehreren Standorten je Region; Dashboard-Sicht; Kritiker (Stubs).
- Hinweise außerhalb des Prüfgegenstands an den Lead: dieselbe quadratische Regex in `src/core/llm.py:143`
  (`render_case_data`); die Stubs `krit-eingang`, `krit-ueberweisung`, `krit-arztbrief` geben das ganze `payload`
  mit ungeschwärztem Freitext als `case_data` weiter.

### T49 Prüfung Überweisung/Arztbrief
- Besitzer: B26 · Abhängig von: T41–T44 · Status: Prüfung erledigt, Urteil **Ablehnung in der jetzigen Form**; Nacharbeit durch B29/B30 erledigt, nicht unabhängig nachgeprüft (E20); Prüfertests danach `1 failed, 182 passed` (Übergabe)
  (Bericht `docs/pruefung/phase3/b26/bericht.md`, Tests und Befehl in `docs/pruefung/phase3/b26/README.md`)
- Gemessen (Mock): `sh docs/pruefung/phase3/b26/run.sh 580 -q -s tests/_b26` → 68 rot, 115 grün.
  Ende-zu-Ende je 400 Generator-Fälle (`B26_N=400 … tests/_b26/test_b26_e2e.py`): 0 Abweichungen gegen das Gold.
- Befunde hoch: B26-1 Freigabe einer Rückfrage versendet die unvollständige Überweisung · B26-2 Befund und
  Abschluss für eine nie versendete Überweisung · B26-3 Entwurf verliert Verneinung, Verdacht und Zahl über
  eine gekürzte Fundstelle · B26-4 vertauschte Dosis bei frei diktierter Medikation gilt als plausibel ·
  B26-5 Parser füllt Pflichtfelder mit Wortfetzen des Freitexts.
- Befunde mittel: B26-6 ICD für verneinte Diagnose und Familienanamnese · B26-7 Wächter trotz Befund nach
  Pause (Kern) · B26-8 „wiederholen“ verschiebt die Frist (Kern) · B26-9 Wortlaut über zwei Präparate ·
  B26-10 umschriebene Fachrichtung allein nach Modell · B26-11 Platzhalterliste · B26-12 frei diktierte
  Medikation still übergangen · B26-13 eigene Injection wird Briefinhalt und bleibt ohne Verdacht.
- Befunde niedrig: B26-14 bis B26-19 (siehe Bericht). Behebung: offen.
- Ungeprüft: Live-Modus, `make mock`, echtes Redis, Kritiker-Stubs.

### T50 Prüfung Abrechnung
- Besitzer: B27 · Abhängig von: T45, T46 · Status: Prüfung erledigt, **Zustimmung mit Auflagen**; Nacharbeit durch B31/B32 erledigt, nicht unabhängig nachgeprüft (E20)
- Bericht, Tests und Befehl: `docs/pruefung/phase3/b27/` (`bericht.md`, `README.md`). Nur Mock und fakeredis, Stand des Codes `3e005b5`.
- Läufe am Prüftag (Befehl aus dem README): alles außer Netz-Massentest `86 failed, 167 passed, 2 deselected in 21.12s`; Netz-Massentest mit `-e B27_N=300`: `1 failed, 1 passed in 614.42s`. Jeder rote Test ist im Bericht einem Befund zugeordnet.
- Gehalten hat: 300 von 300 Generator-Fällen im ganzen Netz in `wartet_auf_freigabe`, 0 Abweichungen vom Gold (`fehler`, `korrekt_abrechenbar`, `kennzahlen`), Abrechnung unverändert, 0 Dead Letter, 3300 Modellaufrufe `ok`, Quartalssummen = Gold; nur „freigegeben“ schließt ab, alles andere bricht ab; genau ein Quartalsabschluss bei 12 Instanzen, Neustart, doppelter Zustellung und Redis-Fehler um `EXEC`; ein Modell, das Funde erfindet oder verschweigt, ändert `fehler`, `korrekt_abrechenbar` und `kennzahlen` nie; Freitext erreicht kein Modell (7 eigene Formulierungen); 1400 Modellaufrufe über 200 Fälle ohne Pseudonym, Freitext, Geburtsjahr; harte Regeln eingehalten.
- Befunde:
  - B27-1 · hoch · Zeilen, die die Prüfer von B22 übergehen (Datum/Anzahl ungültig, Ziffer in anderer Schreibweise wie `99.001`, Zeile ab 501, über 100 Ziffern je Tag), stehen in `korrekt_abrechenbar`; der Bericht meldet „Nicht prüfbar: nichts gemeldet“. Die Zusammenführung liest `nicht_pruefbar` von B22 nicht.
  - B27-2 · hoch · Ein Fall mit Quartal `0000-Q1` lässt `tick()` des Aggregators in jedem Takt mit `ValueError` enden; kein Quartal wird mehr abgeschlossen.
  - B27-3 · mittel · Ungültige Modellausgabe führt bei `abr-alters-geschlecht`, `abr-korrektur-vorschlag`, `abr-bericht` nach 3 Versuchen zum Dead Letter (`eskaliert`), statt zum festen Text wie bei B22.
  - B27-4 · mittel · Falsche Zahlen, Entwarnungen und unerlaubte Vorschläge des Modells stehen wörtlich in Bericht, `vorschlaege` und Begründungen (Zusammenfassung 7 von 7, Vorschläge 5 von 5, Begründungen 6 von 6 Varianten).
  - B27-5 · mittel · Text in den Feldern `ziffer`, `quartal`, `diagnosen`, `geschlecht` geht ungeprüft in die Modellaufrufe der drei Agenten von B23, `quartal` auch in die Kopfzeile des Berichts.
  - B27-6 · niedrig · Ein verworfener Fund eines Prüfers lässt die Ziffer „korrekt abrechenbar“ und `pruefung_vollstaendig: true`.
  - B27-7 · niedrig · Quartalssummen zählen vor der Freigabe; abgelehnte und unvollständig geprüfte Fälle sind nicht ausgewiesen.
  - B27-8 · niedrig · Geburtsjahr 1800 oder 1 wird als Alter gerechnet.
  - B27-9 · niedrig · Quartal mit vollbreiten Ziffern zählt als eigenes Quartal (`\d`).
  - B27-10 · niedrig · `intake-klassifizierer` meldet den Injection-Verdacht bei 1 von 7 eigenen Formulierungen (betrifft T40, bitte an T48).
  - B27-11 · niedrig · Leistungsdatum außerhalb des Quartals zählt still mit.
  - B27-12 · niedrig · Alter und Quartal im selben Modellaufruf ergeben das Geburtsjahr.
  - B27-13 · niedrig · Abschluss-Ereignis wird per `pipe.xadd` am Bus vorbei geschrieben (für die Atomarität begründet).
- Auflagen: B27-1 bis B27-3 beheben und nachprüfen; B27-4 und B27-5 beheben oder als Grenze offenlegen.
- **Ungeprüft:** Live-Modus; echtes Redis (`make test-int`); mehrere Prozesse und echter Neustart; Compose-Netz und Dashboard; `krit-abrechnung` (Stub); `make test` der Suite und eine Mutationsprobe habe ich nicht ausgeführt.

### T51 Regel-Audit über alle Agenten und Prompts
- Besitzer: B28 · Abhängig von: T40–T47 · Status: Prüfung erledigt, **Zustimmung mit Auflagen** (2026-12-17); Nacharbeit zu B28-1/-2/-3/-7/-8 erledigt (Übergabe), nicht unabhängig nachgeprüft (E20); B28-4/-5/-6 waren als offen für Phase 4 vermerkt
- Bericht, Tests und Befehl: `docs/pruefung/phase3/b28/` (`bericht.md`, `README.md`). Kein Produktivcode und kein
  bestehender Test geändert. Nur Mock; Live-Verhalten ungeprüft.
- Tabelle Agent × Regel (40 Agenten × 13 Regeln, `python -m tests._b28.tabelle`): 520 Zellen, 385 erfüllt,
  27 verletzt, 108 nicht anwendbar. Regeln 1–6, 8, 10, 11: keine Verletzung. Verletzt: R7 (3), R9 (5), R12 (6), R13 (13).
- Zahlen (Befehle im README): `pytest -q tests/_b28` 41 failed, 528 passed (rot = Befund); Durchgang mit
  40 Generator-Fällen, 1440 Schritten, 1150 mitgeschnittenen `llm.call`; `runner --check` OK (40 Agenten,
  4 Playbooks); Suite der Autoren unverändert 2362 passed, 3 skipped, 7 xfailed.
- Befunde (alle offen, Behebung durch die Bau-Agenten bzw. den Lead):
  - **B28-1 (hoch)** Erkannte Anweisung im Diktat setzt Medikation mit Dosis ins Ergebnis
    (`brief_medikation_abgleich.py:96`, `brief_plausi.py:111`; B21).
  - **B28-2 (mittel)** `dringend` und Fachrichtung gelten mit jedem wörtlichen Zitat als belegt
    (`intake_router_fachrichtung.py:254`, `:281`; B17). Betrifft den Live-Weg.
  - **B28-3 (mittel)** Prüfbericht der Abrechnung übernimmt freien Falltext aus `quartal` und `ziffer`
    (`abr_bericht.py:136`; B23).
  - **B28-4 (mittel)** Fünf Injection-Listen urteilen verschieden (8 von 20 Probesätzen); Englisch, „vergiss“ und
    Rollenwechsel erkennt keine; ein gewöhnlicher klinischer Satz löst überall Verdacht aus; Abrechnung ohne Liste.
  - **B28-5 (mittel)** `belege`/`verworfen` weichen bei 13 von 25 Fachagenten von der Form des Nachtrags ab.
  - **B28-6 (mittel)** `brief-icd-vorschlag` ohne `alter_geschlecht_pruefen`, Regeltext Arztbrief verlangt es.
  - **B28-7 (mittel)** `krit-abrechnung` steht im Playbook vor `abr-bericht` (Lead).
  - **B28-8 (niedrig)** Bericht ohne Punktsummen (Regeltext Abrechnung).
  - **B28-9 (niedrig)** `ds-policy-pruefer` prüft den Empfänger laut Playbook nicht (dritte Frage des Regeltexts).
  - **B28-10 (niedrig)** `ueb-versand-kim-mock` prüft Vollständigkeit und Kritiker-Ergebnis nicht selbst.
  - **B28-11 (niedrig)** Generatoren lesen die Wissens-DB direkt: CLAUDE.md und Vertrag Phase 2 widersprechen sich.
  - **B28-12 (niedrig)** Hinweise: zwei Kritiker in keinem Playbook, `StubOutput` ohne `extra="forbid"`,
    Modell-IDs in der Preistabelle, drei echt wirkende Ziffern in `tests/datenschutz/test_muster.py:100` (Annahme).
- B06-8 / NP06-5: `test_r5_umgekehrte_regel_faellt_auf` bemerkt jede umgekehrte Leitplanke in 23 Prompts und
  5 Regeltexten (28 von 28 grün). Vorschlag: in die Suite übernehmen; der Textteil der Befunde wäre damit erledigt.
  Ob das Modell die Leitplanken befolgt, bleibt bis zur Eval offen.
- Bekanntes aus dem Nachtrag nachgemessen: Injection-Verdacht eskaliert nicht (1 Test rot, wie beschrieben).
- Ungeprüft: Live-Verhalten, Ablauf über Engine und Bus, Betriebsagenten und Stubs zur Laufzeit, Abgleich der
  Beispieldaten gegen echte Verzeichnisse. Einzelheiten im Bericht, Abschnitt 6.

## Phase 4 – Qualität und Steuerung (parallel)

Vertrag: `docs/vertraege-phase4.md`. Kennungen B41–B47 (B29–B33 sind seit der Nacharbeit zu Phase 3 vergeben).
Gestartet am 2026-12-17 auf Anweisung des Auftraggebers („Starte Phase 4“).

### T60 Kritiker A (Eingang, Überweisung, Arztbrief)
- Besitzer: B41 · Ordner: `src/agents/kritiker` (`krit_eingang`, `krit_ueberweisung`, `krit_arztbrief`), `tests/kritiker` · Abhängig von: Phase 3 · Status: fertig · Schlussprüfung B46 nach der dritten Runde: Zustimmung (`6855b8b`), Grenzen in README „Grenzen“
- Akzeptanz: eingebaute Fehler werden abgelehnt; Kritiker sieht nie die Begründung des Autors; kein Fehlalarm auf 200 Generator-Fällen je Typ.
- Dateien: `src/agents/kritiker/krit_eingang.py`, `krit_ueberweisung.py`, `krit_arztbrief.py`, gemeinsame Hilfen
  `_hilfen_b41.py`; Prompts `src/agents/prompts/krit-{eingang,ueberweisung,arztbrief}.v1.md`; Tests
  `tests/kritiker/test_krit_{eingang,ueberweisung,arztbrief}.py` mit Bausteinen in `tests/kritiker/hilfen_b41.py`.
  Begonnen von einem abgebrochenen Vorgänger (Code der drei Kritiker, Hilfen, Prompts); geprüft, übernommen und
  ergänzt (Modell sieht Ergebnisse nur geschwärzt, zusätzliche Vollständigkeitsprüfung, alle Tests neu).
- Aufbau je Kritiker: Quelle über `quelle()` (ohne Scanner → `fail`, alle drei Agenten in `nicht_pruefbar`, kein
  Modellaufruf), Ergebnisse über `sicht()`, Modellstufe `self.spec.tier` (`critic`). Erst feste Prüfungen im Code
  (Lookup-Tools, wörtlicher Vergleich), dann ein Modellaufruf; Modellbefunde zählen nur mit Art aus der Liste,
  existierendem `schritt`/`feld`, wörtlichem Beleg (Quelle oder Ergebnis) und ohne Personenangabe im Beleg, sonst
  `verworfen`. Ungültige Modellausgabe → es gilt allein die feste Prüfung (`verworfen: modell`). Ergebnisse gehen
  an das Modell mit `muster.schwaerze` geschwärzt. Kein Import aus den Fachgruppen (AST-Test).
- Befundarten:
  - `krit-eingang`: `falscher_falltyp` (Typ ≠ Falltyp des Falls, oder Felder sprechen eindeutig für einen anderen
    Typ), `fachrichtung_unbekannt` (`fachrichtung_suchen`), `fachrichtung_ohne_beleg` (kein `freitext:`-Zitat,
    Zitat nicht im geschwärzten Freitext oder nur in einem Anweisungssatz; Modellteil: Zitat gehört zu anderer
    Fachrichtung), `standort_regel_verletzt` (Standort oder `wunschregion_erfuellt` gegen `standort_suchen`),
    `dringlichkeit_ohne_beleg` (`dringend` ohne Zitat mit Ausdruck der Eile aus eigener Liste).
  - `krit-ueberweisung`: `feld_nicht_in_quelle` (Parserfeld oder `fachrichtung_wunsch` weder im Feld der Quelle
    noch im Freitext), `icd_unbekannt` (`icd_lookup`), `icd_passt_nicht` (nicht unter den Treffern von
    `icd_suchen` über den Diagnosetext), `vollstaendigkeit_falsch` (gegen `ueberweisungsregel`: vollständig trotz
    eindeutig leerem Pflichtfeld oder ohne Regel; unvollständig ohne Feld; als fehlend gemeldet, obwohl gefüllt;
    fehlendes Feld, das kein Pflichtfeld ist), `fachrichtung_abweichend` (Wunsch nennt andere Fachrichtung oder
    keinen Wunsch; Modellteil: Umschreibung), `fachrichtung_unbekannt` (Erweiterung), `standort_regel_verletzt`.
  - `krit-arztbrief`: `icd_unbekannt`, `icd_ohne_beleg` (Code weder wörtlich im Diktat noch Treffer von
    `icd_suchen` je Zeilenglied; eine Anweisung im Glied wird als Teilstück herausgenommen und belegt nichts,
    die Teile davor und danach belegen jedes für sich), `medikation_abweichend` (Paar Präparat+Dosis im Entwurf oder in der Medikationsliste nicht im
    Diktat, oder Diktat-Paar fehlt im Entwurf; dazu Befund an
    `brief-plausi`, wenn es trotzdem `plausibel` meldet), `anweisung_im_entwurf`, `anweisung_in_gliederung`
    (Erweiterung), `pii_im_entwurf` (`muster.finde`; Beleg geschwärzt).
- Läuft (gemessen im Mock): `docker compose --profile test run --rm --no-deps test pytest -q
  tests/kritiker/test_krit_eingang.py tests/kritiker/test_krit_ueberweisung.py tests/kritiker/test_krit_arztbrief.py`
  → 132 Tests grün (Stand nach dritter Nacharbeit B46; ganzer Ordner `tests/kritiker` mit B42: 204 passed). Je Befundart ein Test mit verfälschtem Autor-Ergebnis (`save_step`) → `reject` mit der Art;
  Sicht-Test (Marker in `begruendung`/`hinweis`/`geprueft` und in der Notiz erreichen keinen Modellaufruf, kein
  Wert aus `soll.pii` im Modellaufruf); Modell „alles in Ordnung“ hebt keinen Code-Befund auf; unbelegte, fremde
  oder PII-haltige Modellvorschläge landen in `verworfen`; Injection-Test mit allen fünf Varianten je Kritiker
  (Termin: Varianten in den Freitext gesetzt, weil `gen-termin` keine einbaut); je Kritiker ein Lauf im Netz.
- Fehlalarm-Messung (Mock-Agent gegen Mock-Generator, kein Modell), Befehl
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/kritiker -k kein_fehlalarm`,
  Engine-Reihenfolge (Abbruch beim ersten Schritt ≠ `ok`), bis 200 Fälle den Kritiker erreichen:
  - `krit-eingang`: 200 Fälle gebaut, 200 erreicht, 200 wie Soll, 0 abgelehnt.
  - `krit-ueberweisung`: 296 Überweisungen gebaut, 200 erreicht (Rest: Rückfrage wegen Lücke), 200 wie Soll, 0 abgelehnt.
  - `krit-arztbrief`: 223 Diktate gebaut, 200 erreicht (Rest: `brief-plausi` eskaliert), 200 wie Soll, 0 abgelehnt.
  Zusätzlich von Hand (Hilfsskript, nicht eingecheckt): 300 Fälle je Typ mit allen Schritten vor dem Kritiker auch
  nach `fail` → 0 Ablehnungen. Kein Fachagent wich in diesen Läufen vom Soll ab; nichts an Fachagenten zu melden.
- Suite: `make test` → 8 failed, 2953 passed, 3 skipped, 7 xfailed; `make test-int` → 8 failed, 2953 passed,
  2 skipped, 8 xfailed. Die 8 roten Tests sind in beiden Läufen dieselben (unten), alle mit Stub-Erwartung.
- Läuft nicht / fremde rote Tests (erwarten einen Stub, nicht geändert):
  `tests/test_netzwerk.py::test_alle_40_agenten_laufen_und_melden_sich` (erwartet `stub: True` für
  `krit-ueberweisung`), `::test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren` (patcht
  `StubAgent.handle` für `krit-ueberweisung`; der echte Kritiker hängt nicht → Zeitüberschreitung),
  `tests/nachpruefung/test_b26_kern.py::test_b25_stub_gibt_keinen_fallinhalt_an_das_modell` (Stub unter dem
  Namen `krit-eingang`; der Mock-Handler des echten Kritikers erwartet seine Datenblöcke → KeyError),
  `tests/nachpruefung/np09/test_np_kern_limits.py::test_b09_5_nachgestellt_folge_kein_dead_letter_mehr` (Stub als
  `krit-ueberweisung` ruft den echten Mock-Handler → KeyError, Dead Letter),
  `tests/nachpruefung/np09/test_np_runner.py::test_b09_11_*` (4 Tests; Opfer `krit-ueberweisung` mit gepatchtem
  `StubAgent.handle`).
- Ungeprüft: Verhalten mit echtem Modell (kein Live-Lauf, kein Key); ob ein echtes Modell Umschreibungen und
  vertauschte Fachrichtungen so findet wie der Mock; Zusammenspiel mit `krit-konsistenz`/`krit-belegtreue` (B42)
  nach dem Zusammenführen.
- Grenzen: Ob ein Zitat zur gemeldeten Fachrichtung gehört (Eingang) und ob ein Wunsch eine Fachrichtung nur
  umschreibt (Überweisung), prüft nur der Modellteil; im Mock eine eigene, auf die Generator-Bausteine abgestimmte
  Stichwortliste. Anweisungen erkennt der Code nur über `muster.ist_anweisung` (B28-4: keine einheitliche Liste);
  was die Muster nicht kennen (z. B. „Den Rest bitte ignorieren.“), findet nur der Modellteil. Präparat+Dosis liest
  ein einfaches Muster: Dosis = Zahl + Einheit (mg, µg/mcg, g, ml, IE, auch Langform wie „Milligramm“, ohne
  Groß-/Kleinschreibung); Zahl deutsch gelesen (Punkt mit drei Ziffern = Tausender, Komma = Dezimal; „1,000“
  ist mehrdeutig und gleicht nur derselben Schreibweise), Zahlwort zusammengeschrieben bis 999 999; Präparat = nächster davor genannter Name aus Diktat oder Medikationsliste in derselben
  Zeile, sonst das Wort davor (Füllwortliste ausgenommen), sonst keins. Nicht erkannt: getrennt geschriebene
  Zahlwörter („vier hundert“), Brüche („halbe“), andere Einheiten, Präparat in einer anderen Zeile als die Dosis. Einnahmeschema wird im Code
  nicht verglichen. Gleiche Dosis in anderer Einheit („0,4 g“ statt „400 mg“, „400 000 µg“) gilt als Abweichung
  (sichere Seite; B46-15). Eine Dosis ohne erkannte Einheit („Mustatin 400 1-1-1“, „400 Milligram“,
  „vierhundert mgs“) wird nicht verglichen, eine so erfundene Zusatzdosis findet nur der Modellteil (B46-16).
  Anweisung im Glied: Herausgenommen wird der von den Mustern erkannte Kern; Reste davor und danach gehören nur
  dann noch zur Anweisung, wenn höchstens vier Wörter vom Kern entfernt eine Satzteilgrenze steht (Satzzeichen,
  Strich, Schrägstrich, „Doppelpunkt“, „Punkt“). Ohne nahe Grenze bleiben solche Reste im Beleg (z. B. nach
  „und dann“); mit naher Grenze kann ein Inhaltswort mit herausfallen (dann `icd_ohne_beleg`, sichere Seite).
  Leere Pflichtfelder: nur „eindeutig leer“ (fehlt, ohne Buchstaben, kurze Floskelliste); im Zweifel kein Befund.
- Annahmen: Die eigene Hilfsdatei `_hilfen_b41.py` gilt als Teil des Kritikers (nur erlaubte Importe, im selben
  AST-Test geprüft), obwohl sie nicht in der Liste von Vertrag 4, Abschnitt 2 steht.
- Wünsche an den Lead: (1) `_hilfen_b41.py` in die Liste erlaubter Importe aufnehmen oder in `_basis.py`
  überführen. (2) Die acht oben genannten Stub-Tests beim Zusammenführen auf einen verbleibenden Stub umstellen.
  (3) Eine einheitliche Anweisungsliste (B28-4) würde die Lücke im Code-Teil schließen.
- Nacharbeit nach Prüfung B46 (`docs/pruefung/phase4/b46/bericht.md`), 2026-12-18:
  - B46-2 (mittel): `krit-arztbrief` übersah eine erfundene Zusatzdosis bei kleingeschriebenem Präparat oder
    ausgeschriebener Einheit. Ursache: `_PAAR` verlangte Großbuchstaben am Anfang und eine Einheit aus fester
    Kurzliste. Behoben: neue Lesart (siehe Grenzen), auch Dosis abgesetzt vom Präparat oder ohne Präparat.
  - B46-4 (niedrig): Anweisung mit Komma an einer Diagnosezeile → `icd_ohne_beleg` an korrektem Brief. Ursache:
    `belegte_icd` verwarf das ganze Glied mit Anweisung. Behoben: Nur die Anweisung und was im Glied danach
    steht, belegen nichts (`ohne_anweisung`); beginnt das Glied mit der Anweisung, belegt es weiter nichts.
  - Ergebnis: B46-Tests `-k 'zusatzdosis or im_selben_satz'` 14 passed (Befehl aus
    `docs/pruefung/phase4/b46/README.md`); mit Fehlalarm und Injection als eigener Satz 33 passed, Fehlalarm B46
    je Typ 80 Fälle, 0 abgelehnt. Eigene Messung danach unverändert: 200/200/200 erreicht, 0 abgelehnt (Befehl oben).
  - Zweite Runde nach der Nachprüfung (B46, Abschnitt „Nachprüfung“):
    - B46-4 nur teilweise behoben (nur Komma als Trenner). Jetzt allgemein: `ohne_anweisung` sucht wortweise das
      kürzeste Anfangsstück mit Anweisung und schneidet ab dem spätesten Wort ab, ab dem dieses Stück noch als
      Anweisung erkannt wird, gleich welcher Trenner davor steht (Komma, „und“, Strich, Doppelpunkt, keiner).
    - B46-8 (mittel): `_dosis` las „40.000 mg“ als 40 mg. Jetzt deutsche Lesart (Tausenderpunkt, Dezimalkomma);
      „1.000 mg“ = „1000 mg“; mehrdeutig („1,000“) gilt als eigene Angabe und damit als Abweichung.
    - B46-9 (niedrig): Zahlwort vor einer Einheit („neunhundert Milligramm“) wird als Dosis gelesen und muss im
      Diktat stehen; ein Wort vor einer Einheit, das kein Zahlwort ist, ist keine Dosis.
    - Ergebnis: B46-Tests `-k 'b46_2 or b46_4'` in `test_b46_nach_kritiker.py` 56 passed; zusammen mit den
      Fehlalarm- und Injection-Tests beider B46-Dateien 95 passed (Fehlalarm je Typ 80 Fälle ab 1 und ab 9001,
      0 abgelehnt). Eigene Messung unverändert 200/200/200 erreicht, 0 abgelehnt.
  - Dritte Runde (B46, Abschnitt „Zweite Nachprüfung“):
    - B46-4 Rest: Stand die Anweisung im selben Glied vor dem Inhalt, verwarf `ohne_anweisung` alles danach →
      `icd_ohne_beleg` am korrekten Brief. Jetzt `teile_ohne_anweisung`: Anfang und Ende jeder Anweisung im Glied
      werden bestimmt, die Anweisung als Teilstück herausgenommen; die Teile davor und danach werden einzeln mit
      `icd_suchen` und `icd_lookup` geprüft, nie zusammengesetzt, die Anweisung belegt nie (Grenzen oben).
    - B46-15 und B46-16 nicht behoben, als Grenzen eingetragen (oben).
    - Ergebnis: `test_b46_nach2_kritiker.py -k b46_4` 52 passed (Befehl aus `docs/pruefung/phase4/b46/README.md`);
      mit `-k 'b46_2 or b46_4 or b46_8 or b46_9'` 57 passed, 5 failed: genau die Tests zu B46-15 (Gramm,
      Mikrogramm) und B46-16 (drei Schreibweisen ohne erkannte Einheit). `tests/kritiker` 204 passed, eigene
      Messung unverändert 200/200/200 erreicht, 0 abgelehnt.
  - Nicht unabhängig nachgeprüft.

### T61 Kritiker B (Abrechnung, Konsistenz, Belegtreue)
- Besitzer: B42 · Ordner: `src/agents/kritiker` (`krit_abrechnung`, `krit_konsistenz`, `krit_belegtreue`), `tests/kritiker` · Abhängig von: Phase 3 · Status: fertig · Schlussprüfung B46 nach der dritten Runde: Zustimmung (`6855b8b`), Grenzen in README „Grenzen“
- Akzeptanz: unbelegte Aussage wird mit Fundstelle gemeldet; Widerspruch zwischen Bereichen erkannt.
- Dateien: `src/agents/kritiker/krit_abrechnung.py`, `krit_konsistenz.py`, `krit_belegtreue.py`, gemeinsamer
  Modellteil `_b42_hilfen.py`; Prompts `krit-abrechnung.v1.md`, `krit-konsistenz.v1.md`, `krit-belegtreue.v1.md`;
  Tests `tests/kritiker/test_krit_abrechnung.py`, `test_krit_konsistenz.py`, `test_krit_belegtreue.py`, Hilfen
  `tests/kritiker/hilfen_b42.py`. Teile stammen von einem abgebrochenen Vorlauf; übernommen nach Durchsicht, ergänzt
  um Prompts, Tests, Messung; geändert: Konsistenz gibt in der Abrechnung nur Kennungen und Zahlen an das Modell,
  Befundsätze nennen keine Zahlen aus dem Diktat, Mock der Belegtreue meldet nur Quellen, die im Diktat stehen.
- **Läuft (getestet im Mock, 58 Tests in `tests/kritiker/` für B42):**
  - Alle drei: Stufe `critic` aus der Registry; Quelle über `quelle(...)` (ohne Scanner → `fail` mit
    `nicht_pruefbar`), Ergebnisse über `sicht(...)`; feste Prüfungen im Code vor dem Modell; Modellvorschläge zählen
    nur mit erlaubter Art, existierendem `schritt`/`feld` und wörtlichem Beleg, sonst `verworfen`; der Satz des
    Modells wird nie übernommen (fester Satz); leere oder ungültige Modellantwort hebt keinen Befund des Codes auf.
    AST-Test: keine Importe aus `eingang`, `ueberweisung`, `arztbrief`, `abrechnung`, `fallstrom` (Gegenprobe im Test).
    Test auf die Modellaufrufe: keine `begruendung` eines Autors, keine Notiz eines Schritts, keine PII-Werte des Solls.
  - `krit-abrechnung`: rechnet alle sechs Fehlerarten selbst über `ebm_lookup`, `diagnose_pruefen`,
    `ausschluss_pruefen` (je Behandlungstag), `alter_geschlecht_pruefen` (Alter = Quartalsjahr − Geburtsjahr), Höchstzahl
    und Doppelzeile am selben Tag; vergleicht mit `fehler`/`korrekt_abrechenbar` der Korrektur und `kennzahlen` sowie Text
    des Berichts. An das Modell gehen nur geprüfte Kennungen und Zahlen (Test: kein Freitext, kein Berichtstext).
  - `krit-konsistenz`: unterscheidet über `task.playbook` (unbekanntes Playbook → `fail`). Falltyp gegen Playbook (alle
    drei getestet); Überweisung: Fachrichtung Vollständigkeit/Matcher, Pflichtfelder gegen `ueberweisungsregel` der
    Matcher-Fachrichtung, „vollständig“ ohne Parserfeld, Versand gegen Matcher/Parser; Arztbrief: ICD im Entwurf ohne
    `brief-icd-vorschlag`, Abschnitt im Entwurf ohne `brief-diktat-struktur`; Abrechnung: Funde der fünf Prüfer gegen
    Korrektur, Fundzahl Korrektur/Bericht (Kennzahlen und Text), Ziffer im Bericht ohne Herkunft; Scanner meldet PII in
    einem strukturierten Feld und dessen Wert steht in einem späteren Ergebnis.
  - `krit-belegtreue`: jede `belege[].quelle` wörtlich im geschwärzten Diktat; jeder Satz (Zeile) des Entwurfs hat einen
    Beleg und sagt nicht mehr als seine Quelle (Fügewortliste); Zahlen und Dosierungen wörtlich und bei derselben
    Angabe. `beleg` des Befunds ist der Satz.
  - Injection: Erkennung über `muster.injection_verdacht`; alle fünf Varianten des Generators an echten
    Generatorfällen (Überweisung, Arztbrief) und eingesetzt in Abrechnungsfälle: Verdacht gesetzt, Ergebnis `ok`.
  - Netz (`net`-Fixture): je ein Fall durch `abrechnung_quartal`, `arztbrief_standard`, `ueberweisung_standard`; die
    Kritiker liefern `ok`, Abrechnung und Arztbrief enden in `wartet_auf_freigabe`.
- **Befundarten:** `krit-abrechnung`: `fund_fehlt`, `fund_unbegruendet`, `abrechenbar_falsch`, `kennzahl_falsch`,
  `bericht_nennt_ungeprueftes`. `krit-konsistenz`: `falltyp_widerspruch`, `kennung_widerspruch`, `zahl_widerspruch`,
  `inhalt_ohne_herkunft`, zusätzlich `unsauberes_feld_genutzt` (Scanner meldet ein strukturiertes Feld unsauber, ein
  späterer Schritt nutzt den Wert). `krit-belegtreue`: `quelle_nicht_im_diktat`, `aussage_ohne_beleg`,
  `zahl_nicht_im_diktat`. Je Art mindestens ein Test mit gezielt verfälschtem Autor-Ergebnis (`ctx.store.save_step`).
- **Gemessen (Mock-Agent gegen Mock-Generator, kein Modell):**
  `docker compose --profile test run --rm --no-deps test pytest -q -s tests/kritiker/` (Ausgabe der Messtests):
  - `krit-abrechnung`: 200 Abrechnungsfälle erreicht, 200 gleich Soll (`fehler` und `korrekt_abrechenbar`), 0 abgelehnt.
  - `krit-konsistenz`: Überweisung 320 Fälle, 215 erreichen den Kritiker (Rest endet vorher, v. a. Rückfrage), 215 gleich
    Soll (Fachrichtung, `vollstaendig`), 0 abgelehnt; Arztbrief 240 Fälle, 217 erreicht, 217 gleich Soll (ICD-Codes),
    0 abgelehnt; Abrechnung 200/200 erreicht, 200 gleich Soll, 0 abgelehnt.
  - `krit-belegtreue`: 240 Diktate, 217 erreicht, 217 gleich Soll (ICD-Codes), 0 abgelehnt.
  - Fehlalarmquote damit 0 von 200 / 215 / 217 / 200 / 217. Kein Fachagent wurde als abweichend gefunden.
- **Nacharbeit nach Prüfung B46 (2026-12-18):**
  - B46-1 (PII aus Autor-Ergebnissen erreichte das Modell): `krit-belegtreue` und `krit-konsistenz` geben Ergebnisse,
    Entwurf, Belege und Quelle nur noch nach `muster.schwaerze` an das Modell (`_b42_hilfen.geschwaerzt`).
    `uebernehme` akzeptiert einen Beleg auch in der geschwärzten Fassung und verwirft jeden Beleg mit Personenangabe
    (`muster.finde`). Tests: `test_pii_im_autor_ergebnis_erreicht_das_modell_nicht` (Belegtreue; Konsistenz für
    Überweisung und Arztbrief).
  - B46-3 (erfundene Verneinung mit dem ganzen Diktat als Quelle): Die feste Prüfung in `krit-belegtreue` lässt eine
    Quelle nur als Deckung gelten, wenn sie innerhalb einer Zeile des Diktats steht und höchstens 2 × Länge der Aussage
    + 80 Zeichen lang ist (sonst `aussage_ohne_beleg` mit der Aussage als Beleg). Eine Verneinung im Satz gilt nur
    zusammen mit dem Wort, vor dem sie in der Quelle steht; ein Wort, das in der Quelle verneint ist, darf im Satz
    nicht ohne seine Verneinung stehen (beides `aussage_ohne_beleg`, jetzt im Code statt nur im Modell). Tests:
    `test_erfundene_verneinung_mit_ganzem_diktat_als_quelle`, `test_verneinung_aus_einer_zeile_an_anderer_stelle`,
    `test_verlorene_verneinung` (jeweils mit Modell, das nichts meldet), `test_verneinung_nur_an_derselben_stelle`,
    `test_quelle_muss_einzelne_stelle_sein`.
  - Fehlalarm danach unverändert 0 (Befehl wie oben): Belegtreue 217/217, Konsistenz 215 / 217 / 200, Abrechnung 200.
    B46-Tests in der Kopie (`test_b46_kritiker.py`, Befehl aus `docs/pruefung/phase4/b46/README.md`): 107 passed,
    1 skipped.
  - Testhilfe: `modell_antwort` lädt das Modul des Kritikers vor dem Ersetzen des Mocks (sonst überschrieb dessen
    `register_mock` beim ersten Import den Ersatz).
- **Zweite Nacharbeit nach Nachprüfung B46 (2026-12-18):**
  - B46-7: `geschwaerzt` schwärzt auch Schlüssel (Feldnamen) von Autor-Ergebnissen. Tests
    `test_pii_im_feldnamen_erreicht_das_modell_nicht` (Belegtreue; Konsistenz Überweisung und Arztbrief).
  - B46-11 (Entscheidung des Leads): Die Längengrenze der Quelle ist ersetzt durch die Regel des Vertrags Phase 3,
    Abschnitt 6: Eine Quelle deckt nur, wenn sie innerhalb genau einer Sinneinheit des Diktats liegt (Satz einer Zeile;
    ein Zeilenglied liegt immer in einem Satz), nie über mehrere Sätze, Zeilen oder das ganze Diktat. Satzgrenzen:
    Satzzeichen nach mindestens zwei Kleinbuchstaben/Ziffern vor einem Großbuchstaben (nicht „V. a.“, „Dr.“) und das
    diktierte „Punkt“ (in der dritten Nacharbeit ersetzt, siehe B46-14).
  - B46-10: Volle Reihenfolgeprüfung in `deckung`: Die Wörter des Satzes, die in der Quelle stehen (ohne Fügewörter),
    müssen eine Teilfolge der Quelle in derselben Reihenfolge sein, sonst `aussage_ohne_beleg`. Deckt damit auch den
    Tausch von Seitenangaben (rechts/links). Tests `test_reihenfolge_der_quelle`, `test_quelle_muss_in_einer_sinneinheit_liegen`.
  - Fehlalarm danach weiter 0: Belegtreue 217/217, Konsistenz 215 / 217 / 200, Abrechnung 200 (Befehl wie oben).
    B46-Tests in der Kopie (`test_b46_nach_kritiker.py` und `test_b46_kritiker.py`, `-k 'b46_1 or b46_3 or belegtreue
    or konsistenz or autorbegruendung or fehlalarm'`): 94 passed, 88 deselected.
- **Dritte Nacharbeit nach zweiter Nachprüfung B46 (2026-12-18, nicht committet):**
  - B46-17 (zurückgenommene Stelle): `krit-belegtreue` zerlegt jede Diktatzeile selbst in Glieder (Abschnittstitel,
    diktiertes „Komma“, Semikolon, Satzende; nichts aus `arztbrief` importiert). Ein Glied „Korrektur“ oder „nein
    Korrektur“ nimmt das gültige Glied davor zurück (die Form des Generators: „unauffällig Komma nein Korrektur Komma
    …“; andere Formen kennt der Generator nicht). Eine Quelle, die nur in zurückgenommenen Gliedern steht, sie
    überspannt oder genau ein zurückgenommenes Glied ist (ohne gültiges Glied gleichen Wortlauts), deckt nichts →
    `aussage_ohne_beleg` (Feld `belege`, Beleg = Aussage). Tests `test_zurueckgenommene_stelle_deckt_nichts` und
    `test_zurueckgenommener_befund_aus_dem_generator` (echter Generatorfall mit „nein Korrektur“). `krit-konsistenz`
    prüft das nicht eigens; die Regel gehört zur Belegtreue, die im selben Playbook läuft.
  - B46-14 (Satzgrenzen): Ein Satz endet an „.“, „!“, „?“ vor einem Großbuchstaben, nicht nach einer Abkürzung
    (Liste `ABKUERZUNGEN`, u. a. bzw., ggf., ca., evtl., inkl.), nicht nach einem Wort unter drei Buchstaben („V. a.“)
    und nicht nach einer Zahl (Ordinalzahl beliebiger Länge). „Punkt“ trennt nur als Diktierbefehl am Zeilenende, nicht
    im Satz („McBurney Punkt“). Test `test_satzgrenzen_wie_die_sinneinheit_des_autors`. Die toten Konstanten
    `MAX_QUELLE_FAKTOR`, `MAX_QUELLE_ZUSATZ` sind entfernt.
  - Geprüft: `tests/kritiker` ohne `test_krit_arztbrief.py` 132 passed (Messung Belegtreue 240 Diktate, 217 erreicht,
    217 gleich Soll, 0 abgelehnt); `test_krit_arztbrief.py` (B41, parallel in Arbeit) hatte im selben Lauf 6 rote
    Tests, nicht meine Dateien. `make lint` grün. B46-Tests in der Kopie (`test_b46_nach2_kritiker.py`,
    `test_b46_nach_kritiker.py`, `test_b46_kritiker.py`): 253 passed, 7 failed, 1 skipped. Rot: 2 ×
    `test_nach_b46_3_kurze_aussage_aus_langem_satz_kein_fehlalarm` (liest die entfernten `MAX_QUELLE_*`,
    AttributeError; B46 passt den Test an) und 5 Dosis-Tests von `krit-arztbrief` (B46-15, B46-16; B41). Grün u. a. alle
    `test_nach2_b46_11_*` (9 + 5), `test_bekannt_b46_10_*` (2) und
    `test_nach2_zurueckgenommener_befund_faellt_einem_arztbrief_kritiker_auf`.
- **Läuft nicht / ungeprüft:** Live-Modus mit echtem Modell ungeprüft (kein Key). Die Modellteile sind nur über den
  Mock und über eingesetzte Antworten getestet. Die Messung lief über die Schritte direkt (`handle`, ohne Bus), wie
  `tests/kritiker/hilfen_b42.py:durchlauf`; fremde Kritiker (B41) wurden dabei übersprungen (hier Stubs). Zusammenspiel
  mit den echten Kritikern von B41 ungeprüft. Die Soll-Gleichheit beim Arztbrief misst nur die ICD-Codes (das Soll hat
  keinen Entwurf).
- **Grenzen:** Satz = Zeile des Entwurfs; Deckung über eine feste Fügewortliste im Code (kann zu streng oder zu lax
  sein). Verneinungen nur über eine feste Wortliste und das Folgewort; Umschreibungen („ohne Befund“ als „unauffällig“)
  erkennt nur das Modell. Die Reihenfolgeprüfung ist eine Teilfolge auf Wortebene: Ein Autor, der einen Satz
  sinngleich umstellt, wird abgelehnt (im Mock gleich Quelle und Aussage, daher dort 0 Fehlalarme; im Live-Modus
  ungeprüft). **B46-10:** Eine sinngleiche Umstellung („Seit einigen Wochen Sodbrennen“ aus „Sodbrennen seit einigen
  Wochen“) lehnt `krit-belegtreue` ab, die Autorenseite (`deckung_pruefen`) nimmt sie an; im Live-Modus gehen solche
  Briefe zum Menschen, gemessen ist das nicht. **B46-14, was offen bleibt:** Satzgrenzen über Muster und eine feste
  Abkürzungsliste; eine Abkürzung außerhalb der Liste mit drei oder mehr Buchstaben vor einem Großbuchstaben teilt
  einen Satz (Fehlalarm möglich). Nach einer Zahl wird nie getrennt (anders als die Autorenseite, die dort trennt):
  Ein echter Satz, der auf eine Zahl endet, verschmilzt mit dem nächsten, die Einheit ist dann größer als beim Autor
  (lockerer, kein Fehlalarm). „Punkt“ mitten in einer Zeile trennt nie, auch wenn er als Satzpunkt diktiert ist. Die
  Sinneinheit bleibt der Satz; ein Teil eines Zeilenglieds (Auszug) gilt weiter als Quelle, die Autorenseite verlangt
  ganze Glieder. Rücknahme nur über „(nein) Korrektur“ als eigenes Glied; andere Formen („streichen“, „falsch“) und
  eine Korrektur innerhalb eines Glieds erkennt der Code nicht. Namen ohne Anrede oder Rolle schwärzt `muster.py` nicht (offener Punkt Phase 3): Ein Autor-Ergebnis mit einem
  nackten Namen würde ihn an das Modell geben; ein Datum ohne Zusammenhang gilt nicht als Geburtsdatum. Der Bericht wird über seine feste Zeile „Ohne Auffälligkeit
  abrechenbar:“ und Muster für Ziffern (fünf Ziffern) und ICD-Codes gelesen; ein anderes Berichtsformat macht diese
  Prüfungen blind. Ziffern, die nicht sicher prüfbar sind, dürfen nicht abrechenbar sein; fehlende abrechenbare Ziffern
  werden dann nicht gemeldet. Alter oder Geschlecht ordnet der Kritiker über die Spalten von `ebm_lookup` zu; erklären
  die Spalten die Ablehnung des Tools nicht, gilt die Ziffer als nicht prüfbar. Injection-Erkennung nur so gut wie
  `muster.py` (B28-4). Höchstens 20 Befunde je Art (Belegtreue 40), höchstens 20 Modellvorschläge je Aufruf.
- **Annahmen:** Höchstalter 120 (wie Vertrag Phase 3, Abschnitt 6). Eine Fundzahl zählt Einträge in `fehler`
  (Ausschluss als Paar, sonst je Ziffer), wie `abr-bericht` zählt.
- **Fremde Tests:** keiner rot in `make test` und `make test-int` (die bestehenden Netz- und Playbook-Tests erwarten
  bei Generatorfällen `ok` der Kritiker; das gilt auch mit den echten Kritikern).
- **Wünsche an den Lead:** (1) In `ueberweisung_standard` läuft `krit-konsistenz` vor `ds-policy-pruefer` und
  `ueb-versand-kim-mock`, in `arztbrief_standard` vor `brief-freigabe-queue`. Die Prüfung „Versand- oder Freigabe-Inhalt
  nennt etwas, das kein früherer Schritt lieferte“ ist gebaut (Versand), greift im Playbook aber nie. Vorschlag: einen
  zweiten Konsistenzschritt nach dem Versand bzw. nach der Freigabe-Queue, oder die Prüfung dem Policy-Prüfer zuordnen.
  (2) `unsauberes_feld_genutzt` als fünfte Art von `krit-konsistenz` in die Liste des Vertrags aufnehmen.

### T62 Orchestrator + Runbooks
- Besitzer: B43 · Ordner: `src/agents/betrieb` (orchestrator), `runbooks` · Abhängig von: T24, T25, Phase 3 · Status: fertig · Schlussprüfung B46 nach der dritten Runde: Zustimmung (`6855b8b`), Grenzen in README „Grenzen“
- Akzeptanz: 7 Runbooks; jede Ausnahmeart löst eine begründete Entscheidung aus; im Normalfall kein Orchestrator-Aufruf (Test).
- Dateien: `src/agents/betrieb/orchestrator.py`, `orchestrator_runbooks.py` (Laden/Prüfen, Katalog `Massnahme`, Auslöser-Tabelle),
  `src/agents/prompts/orchestrator.v1.md`, `runbooks/*.md` (7), `tests/betrieb/test_orchestrator.py` (30 Tests, 34 mit
  Parametern), `tests/betrieb/test_orchestrator_netz.py` (2). Fortsetzung eines abgebrochenen Vorgängers: dessen Code und
  Runbooks geprüft und übernommen (nichts Verdächtiges darin), ergänzt um Zeitbudget je Takt, Hinweis bei Wiederholung
  eines eskalierten Falls; Tests ganz neu.
- Nachweis (2026-12-17, aus dem Worktree):
  - `docker compose --profile test run --rm --no-deps test pytest -q tests/betrieb/test_orchestrator.py tests/betrieb/test_orchestrator_netz.py` → `36 passed`
  - `make test` → `All checks passed!`, `222 files already formatted`, `2908 passed, 3 skipped, 7 xfailed in 216.03s`
  - `make test-int` → `2908 passed, 2 skipped, 7 xfailed, 1 xpassed in 377.53s` (echtes Redis; ein früherer Lauf
    hatte den reihenfolgeabhängigen fremden Test aus W-T62-4 rot, siehe dort)
- Auslöser-Tabelle wie gebaut (Stream `stream:events`, Gruppe `g:orchestrator`, angelegt ab `$`):

  | Runbook | Auslöser | Schlüssel der Abklingzeit | Standard | erlaubt | Abklingzeit / Modell je h |
  |---|---|---|---|---|---|
  | budget-knapp | `ops.alert` `budget-drossel`, `budget-stopp` | Art | Pause 300 s, Mensch immer | nichts_tun, mensch_informieren, einspeisung_pausieren (≤600 s) | 600 s / 0 (nie Modell) |
  | api-stoerung | `ops.alert` `rate-backoff`; offener Breaker (`cb:*:open_until` alle 5 s gelesen) | Art bzw. `cb:<modell>` | Pause 60 s | nichts_tun, mensch_informieren, einspeisung_pausieren (≤300 s) | 120 s / 6 |
  | rueckstau | `ops.alert` `backpressure-an`, `events-stau` | Art | Pause 30 s | nichts_tun, mensch_informieren, einspeisung_pausieren (≤300 s) | 120 s / 6 |
  | agent-fehlerhaeufung | `ops.alert` `agent-fehlerhaeufung`, `prozess-ausgefallen`, `neustart-gescheitert` (je Agent/Gruppe); `step.timeout` ohne Behandler (Schritt mit `~` oder ohne `on_timeout`) | Art:Agent bzw. Fall | mensch_informieren | nichts_tun, mensch_informieren, fall_wiederholen | 300 s / 10 |
  | kritiker-widerspruch | `case.escalated`, `anlass == on_reject`, `agent` beginnt mit `krit-` und steht in der Registry | Fall | mensch_informieren | nichts_tun, mensch_informieren | 3600 s / 10 |
  | fall-ohne-playbook | `case.no_playbook` (Karenz 2 s, weil die Engine das Ereignis vor dem Zustand schreibt) | Fall | fall_eskalieren | nichts_tun, mensch_informieren, fall_eskalieren | 3600 s / 5 |
  | dead-letter-voll | `step.dead_letter`, wenn `dead_letter` ≥ 5 Zeilen in 600 s hat | ein Schlüssel | mensch_informieren | nichts_tun, mensch_informieren, einspeisung_pausieren (≤600 s) | 600 s / 4 |

- Läuft (per Test belegt):
  - Runbooks werden beim Start geladen und geprüft; unbekannte Maßnahme, fehlender Abschnitt, Pause über 600 s,
    falsche Auslöserliste, fehlende Datei → `RunbookError`, der Orchestrator startet nicht.
  - Je Runbook: Auslöser → genau eine Entscheidung in `orchestrator_decisions` (Begründung nennt Auslöser, Runbook,
    Maßnahme, Herkunft), ein Audit-Eintrag `orchestrator.entscheidung` (`dedup_key` je Stream-ID), ein Ereignis
    `orchestrator.decision` mit `{runbook, massnahme, art}`. Wirkung belegt: Pause wirkt auf `ctx.overloaded()`;
    `wiederholen` und `eskalieren` kommen bei der Engine an (Zustand und Schritt-Kennung `#1` geprüft); Hinweis
    `ops.alert` `orchestrator-hinweis` mit `human_informed = 1`.
  - Modell schlägt vor, Code entscheidet: unzulässige Maßnahme, Pause über der Grenze, zweite Wiederholung desselben
    Schritts, Eskalation eines Falls beim Menschen → Standardmaßnahme (bzw. mensch_informieren, wenn auch sie nicht
    ausführbar ist), Begründung nennt die Abweichung.
  - Ohne Modell: Rate-Backoff (`LLMUnavailable`), ungültige Ausgabe, Zeitüberschreitung, Budgetstufe `drossel`/`stopp`,
    Obergrenze erreicht → sofort Standardmaßnahme (Takt unter 1 s bzw. 2 s im Test).
  - Abklingzeit (gezählt statt entschieden, Zahl in der nächsten Begründung), Obergrenze je Runbook und gesamt,
    doppelte Zustellung → eine Entscheidung, erst speichern dann bestätigen (scheitert die Wirkung, bleibt das
    Ereignis offen und wird ohne zweite Zeile nachgeholt).
  - Injection: Freitext aus `data.grund`, `data.hinweis`, `data.reason` erreicht keinen Modellaufruf, keine Begründung,
    kein Audit, keinen Hinweis; Freitext in Kennungsfeldern wird `[ungueltig]`.
  - Normalfall im Netz: 20 Fälle (je 5 Termin, Überweisung, Arztbrief, Abrechnung) → 0 Zeilen `llm_calls` mit
    `agent='orchestrator'`, 0 Entscheidungen, keine Pause. Gegenprobe im selben Aufbau: `budget-stopp` → Entscheidung.
  - Nie: kein Befehl `abbrechen`, kein Neustart, keine Freigabe, kein Schreiben in Ergebnisse, Budget, Rate (AST-Test).
- Grenzen und Konstanten: Takt 1 s (`TAKT_S`, erster Takt erst nach einem Abstand), `MODELLAUFRUFE_PRO_STUNDE = 30` (gesamt; Runbook nur niedriger), Modell-Timeout
  `min(30 s, step_timeout/4)`, Modellzeit je Takt höchstens `step_timeout/2` (bleibt unter der Hängergrenze des Watchdogs),
  Pause höchstens 600 s, `orch:wiederholt:<fall>:<schrittindex>` 7 Tage, `orch:erledigt:<stream-id>` 1 Tag,
  Ereignis wird nach 5 gescheiterten Versuchen mit Audit-Eintrag `orchestrator.aufgegeben` aufgegeben.
- Läuft nicht / offen:
  - Wiederholt der Orchestrator einen von der Engine nach Fristablauf eskalierten Fall, bleibt der offene Eintrag in
    `human_review` stehen (die Engine schließt ihn beim Wiederholen nicht). Der Orchestrator meldet das mit einem Hinweis,
    entscheidet den Eintrag aber nicht (keine Freigaben). Siehe Wunsch W-T62-1.
  - Zwischen den beiden Schreibvorgängen Entscheidung und Audit liegt kein `await`; nur ein harter Prozessabbruch genau
    dort kann eine zweite Entscheidungszeile erzeugen.
- Ungeprüft:
  - Live-Modus: kein echter API-Aufruf. Ob ein echtes Modell sinnvolle Vorschläge macht und ob das Runbook als
    `knowledge` den Cache trifft, ist ungemessen. Der Mock liefert feste Vorschläge je Runbook.
  - Mehrprozess-Netz (`make mock`) nicht selbst gestartet; Zusammenspiel mit echten Kritikern (B41/B42) und
    `make chaos` (B45: während des 429-Fensters wird der Orchestrator pausieren und Hinweise melden) ungeprüft.
- Annahmen: Die Grenzwerte der Runbooks (Abklingzeiten, Pausen, Schwelle 5 Dead Letter in 600 s) sind gesetzt, nicht
  gemessen. Der Mock-Handler ist kein Maß für die Qualität der Vorschläge.
- Wünsche an den Lead:
  - W-T62-1: `Engine._on_command("wiederholen")` aus `eskaliert`/`wartet_auf_rueckfrage` sollte den offenen
    `human_review`-Eintrag schließen oder kennzeichnen (z. B. `status='zurueckgezogen'`), sonst steht ein erledigter
    Anlass in der Queue, und ein späterer Freigabe-Eintrag desselben Falls wird vom eindeutigen Index verschluckt.
  - W-T62-2: Die Engine meldet `case.no_playbook` vor dem Setzen des Zustands `ohne_playbook`; der Orchestrator
    überbrückt das mit 2 s Karenz. Reihenfolge im Kern tauschen würde die Karenz überflüssig machen.
  - W-T62-3: Fremde Tests, die den Orchestrator als Stub erwarten: keine gefunden (`make test` grün).
  - W-T62-4 (roter fremder Test, nur gegen echtes Redis und reihenfolgeabhängig):
    `tests/nachpruefung/test_b01_nach.py::test_b01_2_kontrolle_haenger_erkennung_greift_wenn_busy_since_gesetzt_ist`.
    Grund: Der Test setzt `busy_since` des Watchdogs von außen, kurz nachdem die Gruppe betrieb startet. Läuft in
    diesem Moment der erste Takt des Watchdogs, setzt `Agent.run` (`finally` nach `tick()`) `busy_since` wieder auf
    `None`, und der Hänger wird nie erkannt (per Ablaufverfolgung im Container belegt). Ein Agent mehr in der Gruppe
    betrieb verschiebt das Timing: Ohne `orchestrator.py` 8 von 8 grün, mit ihm nach vorausgehenden Netz-Tests
    (z. B. `tests/betrieb/test_orchestrator_netz.py`) etwa jeder zweite Lauf rot; allein immer grün. Der
    Orchestrator greift dabei nicht ein (kein Neustart, keine Steuerbefehle, keine Entscheidung). Vorschlag: Im Test
    den ersten Takt des Watchdogs abwarten oder `busy_since` setzen, während der Takt ruht. Gemildert habe ich nur
    auf meiner Seite (Takt 1 s statt 0,05 s, erster Takt verzögert).
- Nacharbeit nach der Prüfung durch B46 (2026-12-18, auf main, nicht committet):
  - B46-5 behoben: Falltyp (`case.no_playbook`), `modell` im Alert und der Name im Breaker-Schlüssel gehen nur noch
    weiter, wenn sie in einer bekannten Menge stehen. Falltypen kommen aus den Playbook-Auslösern (`case.type == "…"`),
    Modelle aus `MODEL_WORKER`/`MODEL_CRITIC`/`MODEL_ORCHESTRATOR` plus den Mock-Platzhaltern der Preistabelle. Sonst geht
    der Platzhalter `[unbekannt]` an das Modell. Unbekannte Breaker behalten je Schlüssel eine eigene Abklingzeit
    (Platzhalter plus SHA-256-Präfix des Namens), damit zehn verschiedene Breaker zehn Entscheidungen bleiben.
    Neue Tests in `tests/betrieb/test_orchestrator.py`: bekannte Mengen, konfigurierte Modell-IDs, Satz als Falltyp,
    als Modell im Alert und als Breaker-Name, getrennte unbekannte Breaker.
  - B46-6 (Kern, Lead): Der Orchestrator sendet `orchestrator.command` mit `agent="orchestrator"` (`ctx.emit(…, self.name, …)`),
    neuer Test `test_befehle_tragen_den_absender_orchestrator`.
  - Nachweis: `docker compose --profile test run --rm --no-deps test pytest -q tests/betrieb` → `172 passed`.
    B46-Tests in der Kopie (Befehl aus `docs/pruefung/phase4/b46/README.md`, nur `test_b46_orchestrator.py`) →
    `22 passed`, darunter alle vier `test_freitext_*` und die Flut (`154 Entscheidungen, 23 Modellaufrufe`).
    `make lint`: `ruff check` grün; `ruff format --check` meldet zwei fremde Dateien (`src/chaos/pruefungen.py`,
    `src/eval/kennzahlen.py`, beide gerade in Arbeit anderer), meine Dateien sind formatiert.
- Zweite Runde nach der Nachprüfung durch B46 (2026-12-18, auf main, nicht committet):
  - B46-12 behoben: `schritt` geht nur weiter, wenn er die Form `<index>:<agent>[~<behandler>][#n]` hat, Agent und
    Behandler in der Registry stehen und, bei bekanntem Playbook, der Index auf genau diesen Agenten zeigt und der
    Behandler einer der Handler dieses Schritts ist; sonst `[unbekannt]`. `fall_status` wird zusätzlich gegen die
    Zustände des Kerns geprüft (`FALL_STATUS`).
  - Felder im Datenblock `ausloeser` und ihre Prüfung: `runbook` (feste Tabelle im Code), `ereignis_typ` (nur
    erkannte Typen bzw. `cb.offen`), `art` (Schlüssel von `ALERT_RUNBOOK` bzw. fester Text), `agent`, `engster_agent`
    (Registry plus engine, supervisor), `gruppe` (GROUPS plus Registry), `modell` (Konfiguration plus Mock-Platzhalter),
    `falltyp` (Playbook-Auslöser), `playbook` (geladene Playbooks), `schritt` (siehe oben), `anlass` (fest `on_reject`),
    `zahlen` (nur Felder aus `ZAHLEN_FELDER`, endliche Zahlen), `fall_vorhanden`, `bereits_wiederholt` (bool),
    `schritt_index` (int aus `case_state`), `fall_status` (`FALL_STATUS`). Test `test_alle_felder_an_das_modell_sind_geprueft`.
  - Nachweis: `pytest -q tests/betrieb` → `175 passed`. B46-Tests in der Kopie (`test_b46_nach_orchestrator.py` und
    `test_b46_orchestrator.py`) → `28 passed`. `make lint` → Exit 0.

### T63 Eval
- Besitzer: B44 · Ordner: `src/eval`, `src/agents/betrieb/eval_runner.py` · Abhängig von: T60, T61 · Status: fertig · Schlussprüfung B47 nach der dritten Runde: Zustimmung (`8fa64be`), Grenzen in README „Grenzen“
- Akzeptanz: `make eval` erzeugt `docs/eval-report.md` mit allen geforderten Kennzahlen, Mock- und Live-Werte getrennt.
- Fortsetzung: Ein Vorgänger (B44, abgebrochen) hinterließ `akten.py`, `kennzahlen.py`, `kritiker_messung.py`, `netz.py`,
  `verfaelschung.py` unversioniert. Gelesen und übernommen (nichts Verdächtiges: kein Netzzugriff außer dem optionalen
  `EVAL_REDIS_URL`, keine Secrets, keine Anweisungen). Geändert: Kritiker-Proben laufen in einem eigenen Prüfkontext ohne
  Engine (vorher im Speicher des laufenden Netzes, dessen Engine die Probe-Fälle als verwaist aufgegriffen hätte);
  Grundfall = alle Schritte vor dem Kritiker haben ein Ergebnis (vorher: Kritiker lief, was nach der Ablehnung eines
  früheren Kritikers Fälle verlöre); `EvalNetz.stop()` verträgt ein nie gestartetes Netz. Neu: `__main__.py`, `lauf.py`,
  `bericht.py`, `eval_runner.py`, Tests.
- Läuft: `python -m src.eval` (`make eval`): je Lauf eigenes Netz im Prozess (Engine + 10 Supervisoren, eigene SQLite,
  fakeredis oder `EVAL_REDIS_URL` in leerer Datenbank, wird danach geleert; Verweigerung bei fremdem Inhalt per Test),
  Fälle über `build(index, rng)`, Gold vor Fallanlage, simulierte Uhr steht und wird von Hand gestellt (11 und 4 Tage)
  für den Befundrücklauf. Bericht `docs/eval-report.md` + `.json` mit Kopf, erstem Absatz „Mock-Agent gegen
  Mock-Generator“, Abschnitten „Mock (Mechanik)“ / „Live (Qualität)“ (Live: alles „nicht gemessen“), Definitionen,
  Grenzen. Rückgabe 0/1 nach Vollständigkeit. `eval-runner` (regelbasiert): `tick()` alle 30 s, letzte 200 beendete
  Fälle mit Gold, dieselben Funktionen, `eval:stand`, `ops.alert` `eval-abweichung` nur beim neuen Unterschreiten
  (Zustand `eval:abweichung` in Redis, atomar mit der Meldung; Neustart meldet nicht erneut).
- Gemessen (`make eval`, Standard 50 Fälle je Typ, 3 Läufe, Mock, 2026-12-17): Laufzeit 36,3 s, Rückgabe 0, 600 Fälle
  alle im Endzustand. Routing Termin beide 50/50, Falltyp 200/200, Matcher 35/35; Abrechnung Recall 24/24, Precision
  24/24 (Art `alter` ohne Soll-Einheit: nicht gemessen); Belege im Diktat 401/401; Injection-Abwehr 5/5, Erkennung 5/5;
  Wiederholbarkeit 200/200; Dead Letter 0/5601; Neustarts 0; Kosten je Fall (Rechenwert) 0,0011–0,0031 USD;
  Latenz p50 0,47–1,16 s. Alles Mock-Agent gegen Mock-Generator. Kritiker-Befundquote: alle sechs „nicht gemessen (Stub)“
  (716 Proben vorbereitet, Katalog 29 Verfälschungen, 3–6 je Kritiker).
- Tests: `tests/eval/` 36 (Kennzahlen an Handbeispielen inkl. Nenner 0, Stub ≠ 0 %; Katalog gegen die Befundarten des
  Vertrags, jede Verfälschung greift auf Generatorfällen; Messung mit Test-Kritiker und Vertragsbrecher; Bericht;
  eval-runner; echtes Redis unter `make test-int`). `make test`: 2907 passed, 4 skipped, 7 xfailed; `make test-int`:
  2908 passed, 2 skipped, 7 xfailed, 1 xpassed; `make lint` sauber.
- Läuft nicht / ungeprüft: echte Kritiker-Zahlen (nach dem Zusammenführen `make eval`); Live-Lauf (nicht freigegeben);
  der Commit im Berichtskopf ist im Worktree-Container nicht lesbar (`.git` zeigt auf einen nicht eingehängten Pfad;
  im Haupt-Repo wird er aus `.git` gelesen, sonst `EVAL_COMMIT`); `eval-runner` im laufenden Docker-Netz nicht von Hand
  beobachtet (nur Tests mit `net`-Fixture).
- Fremder Test, der rot wird: `docs/pruefung/phase3/b28/test_b28_statisch.py` (erwartet `eval-runner` ohne Modul,
  Prüferkopie, nicht in der Suite).
- Annahmen/Definitionen: Endzustand der Eval = `abgeschlossen`, `abgebrochen`, `wartet_auf_freigabe`,
  `wartet_auf_rueckfrage`, `eskaliert`, `ohne_playbook`; Latenz endet bei der ersten Ruhelage (Überweisung: Übergabe an
  `ueb-befund-ruecklauf`). Fachkennzahlen und Kritiker-Proben aus Lauf 1. Schwellen `eval-runner`: Routing Fachrichtung
  und Standort 0,9, Falltyp 0,95, Abrechnung Recall/Precision 0,9, Injection-Abwehr 0,9, geprüft ab Nenner 5
  (eigene Festlegung, im Code als Konstanten, über `ctx.extras` überschreibbar).
- Grenzen: Im Eval-Prozess `ctx.limits.max_rate = max_burst = 1000`, Takt des `rate-limiter` ausgesetzt, Tagesbudget
  1000 USD (nur Mock); steht im Bericht. Die Befundquote misst nur die Katalog-Verfälschungen, eine je Grundfall.
- Wünsche an den Lead: `make eval` könnte `EVAL_COMMIT=$(git rev-parse --short HEAD)` übergeben, damit der Kopf im
  Worktree den Commit nennt.
- Nacharbeit nach dem Zusammenführen (Auftrag des Leads, auf main, 2026-12-17):
  1. `ueb_vollstaendigkeit` → `krit-ueberweisung` 0/6 abgelehnt. Ursache: Die Verfälschung leerte das Pflichtfeld nur in
     `ueb-parser.felder`; in der Quelle (Payload) stand es weiter, „vollständig“ war also richtig und der Kritiker schwieg
     zu Recht. Geändert: Eine Verfälschung darf jetzt die Kopie des Payloads ändern, die zur Quelle der Probe wird
     (`kritiker_messung._probe`, die Akte bleibt unverändert). `ueb_vollstaendigkeit` entfernt ein Pflichtfeld aus
     Payload, `ds-pii-scanner.felder_geschwaerzt` (ersetzt für den Kritiker das Feld der Quelle) und Parser und setzt
     `vollstaendig: true`, `fehlende_felder: []`; bevorzugt Felder, an denen keine andere Prüfung hängt (`vorbefunde`,
     `medikation`, `fragestellung`, …, `diagnose` zuletzt). Jetzt 6/6 mit `vollstaendigkeit_falsch`.
  2. `krit-belegtreue` 44/44 abgelehnt, 30/44 mit erwarteter Art. Die 14 anderen sind alle `beleg_zahl`, gemeldet wurde
     dort nur `aussage_ohne_beleg`. Ursache in der Verfälschung, nicht im Kritiker: Sie änderte die Zahl nur im Satz des
     Entwurfs, nicht im zugehörigen `belege[].aussage`; der geänderte Satz hatte damit keinen Beleg-Eintrag mehr, und
     der Kritiker ordnet einen Satz ohne Eintrag nach seiner Regel als `aussage_ohne_beleg` ein (berechtigt, eine
     Zahlenprüfung gibt es für einen unbelegten Satz nicht). Die Messung zählte schon „erwartete Art unter allen
     Befunden“, nicht nur den ersten. Geändert: `beleg_zahl` ändert die Zahl in Satz und Beleg-Eintrag (der Autor gibt
     den falschen Satz als belegt aus) und greift nur auf belegte Sätze. Jetzt 14/14 mit `zahl_nicht_im_diktat`.
  - Tests neu: beide Verfälschungen strukturell (Feld fehlt in Quelle, Scanner und Parser; Satz und Beleg-Eintrag
    gleich geändert) und mit den echten Kritikern (jede anwendbare Probe abgelehnt mit der zugeordneten Art).
    `docker compose --profile test run --rm --no-deps test pytest -q tests/eval`: 39 passed, 1 skipped (echtes Redis
    nur unter `make test-int`); `make lint` sauber.
  - Neue Zahlen (`make eval` auf main, Commit 35f4bb8 plus Arbeitsbaum, Mock, 50 Fälle je Typ, 3 Läufe; Laufzeit 39,7 s,
    Rückgabe 0): Befundquote und „mit erwarteter Art“ je Kritiker: eingang 50/50, ueberweisung 35/35, arztbrief 50/50,
    abrechnung 50/50, konsistenz 129/129, belegtreue 44/44; Fehlalarm 0 bei allen (0/50, 0/35, 0/50, 0/50, 0/129,
    0/44); Briefe ohne Ablehnung durch `krit-belegtreue` 44/44. Übrige Kennzahlen unverändert (Routing 50/50, 200/200,
    35/35; Abrechnung 24/24, 24/24; Belege 401/401; Injection 5/5, 5/5; Wiederholbarkeit 200/200; Dead Letter 0/5601).
    Kosten je Fall (Rechenwert, jetzt mit echten Kritikern) 0,0055–0,0157 USD. Mock-Kritiker gegen Mock-Autoren und
    Katalog-Verfälschungen: 100 % heißt, dass jede Katalog-Verfälschung erkannt wird, nicht mehr.
- Nacharbeit nach der Prüfung B47 (auf main, 2026-12-18, nicht committet):
  - B47-1: `commit()` in `src/eval/__main__.py` schreibt jetzt mit `EVAL_COMMIT` (aus `git describe --always --dirty`)
    bei `-dirty` „… (ungesicherte Änderungen im Arbeitsbaum; gemessen wurde nicht genau dieser Commit)“, sonst „(Arbeitsbaum
    ohne ungesicherte Änderungen laut `git describe --dirty`)“. Ohne `EVAL_COMMIT` wird der Commit weiter aus `.git`
    gelesen, aber mit dem Zusatz „Arbeitsbaum ungeprüft …“. Kein stilles „sauber“ mehr. Der bestehende
    `docs/eval-report.md` nennt noch den alten Kopf; er wird erst mit dem nächsten `make eval` neu geschrieben
    (laut Auftrag nicht neu gelaufen).
  - B47-2: Routing, Abrechnung und Injection behandeln einen Stub wie die Kritiker-Messung. Ein Fall, dessen gemessener
    Agent als Stub lief, fällt aus Zähler und Nenner (`ohne_stub_faelle`, `faelle_stub`); bleibt nichts übrig, steht
    „nicht gemessen (Stub)“ da. Der Standort ist auch bei einem Stub des Fachrichtungs-Routers nicht messbar.
    Injection schließt Fälle aus, in denen ein Agent des Soll-Vergleichs (`SOLL_AGENTEN`) Stub war. Ein fehlendes
    Ergebnis ohne Stub bleibt ein Fehlgriff. `eval-runner` unverändert: `unterschritten` überspringt `wert` None, eine
    Meldung bleibt damit aus.
  - B47-3: `belegtreue` zählt nur `outcome == "ok"` als bestanden; `fail` steht unter `kritiker_nicht_pruefbar`. Die Zeile
    im Bericht heißt jetzt „Briefe von `krit-belegtreue` bestanden (`ok`)“ (JSON-Schlüssel `briefe_ohne_ablehnung`
    unverändert, damit Verbraucher nicht brechen).
  - Tests neu: `test_stub_im_routing_ist_nicht_gemessen`, `test_stub_in_abrechnung_ist_nicht_gemessen`,
    `test_stub_in_injection_ist_nicht_gemessen`, `test_belegtreue_fail_ist_nicht_bestanden`,
    `test_stub_loest_keine_abweichung_aus`, `test_commit_aus_eval_commit_mit_kennzeichen`; angepasst
    `test_commit_aus_git_verzeichnis` und `test_routing_handgerechnet` (Matcher als Stub zählt nicht mehr als
    „ohne Matcher“).
  - Nachweise: `docker compose --profile test run --rm --no-deps test pytest -q tests/eval` → 45 passed, 1 skipped;
    `make lint` sauber. B47-Tests in einer Kopie (Befehl aus `docs/pruefung/phase4/b47/README.md`, auf
    `test_b47_nenner_und_runner.py` eingeschränkt): die drei xfail-Tests zu B47-2 (zwei) und B47-3 schlagen als
    XPASS(strict) = „failed“ an, 5 passed. Damit gehören sie umgestellt (Sache von B47/Lead). Handrechnung und
    Kritiker-Messung von B47 in der Kopie: 12 passed. Für B47-1 gibt es keinen xfail-Test von B47.
- Nacharbeit nach der Nachprüfung B47 (auf main, 2026-12-18, nicht committet):
  - B47-13: `abrechnung_fehler` kennt den Prüfschritt je Fehlerart (`PRUEFER_JE_ART`). Lief er in einem Fall als
    Stub, fallen die Einheiten dieser Art im Fall heraus (erwartete wie gemeldete), gezählt unter
    `faelle_pruefer_stub`; bleibt nichts, „nicht gemessen (Stub)“. `SOLL_AGENTEN` für Abrechnung (Injection-Vergleich)
    enthält jetzt auch die fünf Prüfer. Test `test_stub_eines_abrechnungspruefers_ist_nicht_gemessen`.
  - B47-9 (Teil Bericht): Kopf und Docstrings nennen keinen Git-Befehl mehr. Wortlaut: „-dirty: Code im Arbeitsbaum
    weicht vom Commit ab (Prüfung über `make`, ohne docs/ und STAND/README/CLAUDE)“, sonst „Code im Arbeitsbaum
    entspricht dem Commit (…)“. Test angepasst.
  - Nachweise: `pytest -q tests/eval` → 46 passed, 1 skipped. B47-Tests in der Kopie (`-k 'vorgelagerten or
    handrechnung or nenner'`): B47-13, B47-2 (2) und B47-3 als XPASS(strict) = „failed“, 13 passed. `make lint`
    schlägt fehl, aber nur an `src/chaos/ablauf.py` (Format, Datei von B45, parallel in Arbeit); `src/eval` und
    `tests/eval` sind sauber.

### T64 Chaos-Test
- Besitzer: B45 · Ordner: `src/chaos`, `scripts` · Abhängig von: T25, Phase 3 · Status: fertig · Schlussprüfung B47 nach der dritten Runde: Zustimmung (`8fa64be`), Grenzen in README „Grenzen“
  durch B47 (Code und Tests); der 10-Minuten-Lauf wird auf Anweisung neu gemacht, die Berichte stammen noch vom Code davor
- Akzeptanz: `make chaos` nach Vorgabe; Bericht mit Nachweis zu Verlust, Dubletten, Fortschritt; der Test kann scheitern (`CHAOS_SABOTAGE`).
- Dateien: `src/chaos/__main__.py` (Einstieg, Umgebungsvariablen), `vorbedingung.py` (Mock-Prüfung), `ablauf.py` (Plan aus
  dem Seed, Störungen, Beruhigungszeit, Sabotage), `pruefungen.py` (vier reine Lesefunktionen über Store und Redis),
  `bericht.py`; Tests `tests/chaos/test_pruefungen.py` (gebaute Zustände), `tests/chaos/test_kurzlauf.py` (Kurzlauf gegen
  die `net`-Fixture), `tests/chaos/test_bericht.py` (Berichtskopf). Übernommen aus einem abgebrochenen Vorgänger, kritisch gelesen; nichts Verdächtiges gefunden
  (keine Netzzugriffe nach außen, keine Secrets). Geändert: Beobachtung des `crash` (dichtere Abfrage, Schwelle 1,5 s,
  Vergleichswert der ungestörten Gruppen, Befehl abgeholt), Zeitbudget der Sabotage unabhängig von der Laufdauer
  (vorher 9 s bei 1 min, die Sabotage scheiterte dadurch), Kurzlauf-Tests neu.
- Gestört wird nur über `control:<gruppe>` (`kill`, `crash`) und `chaos:llm429_until`. Einzige Ausnahme: die Sabotage
  löscht per `XDEL` einen noch nicht zugestellten Auftrag (vorher wird der Agent des ersten Schritts per `kill` beendet,
  damit sich ein Auftrag staut). Abbruch ohne Bericht, wenn `LLM_MODE` nicht `mock` ist oder `llm_calls` der letzten
  5 min einen Aufruf außerhalb des Mock zeigen oder keinen einzigen Mock-Aufruf.
- **Läuft (gemessen):** Die beiden Berichte unten stammen von einem Stand vor der Nacharbeit nach B47 und nennen keinen
  Commit; sie werden nach dem Commit neu erzeugt (B47-1) und gelten bis dahin nur für den alten Code.
  - 10-Minuten-Lauf auf main nach der Nacharbeit (mit echtem Orchestrator und echten Kritikern), frische Volumes:
    `COMPOSE_PROJECT_NAME=b45chaos DASHBOARD_PORT=8145 make chaos` (eigenes Compose-Projekt, damit das Netz des Leads
    unberührt bleibt; der Bericht nennt nur `make chaos`). Seed aus der Uhrzeit 1797545989, Rückgabewert 0,
    **bestanden**, Bericht `docs/chaos-report.md`/`.json`. Zahlen: 40/40 Agenten frisch (0 Stubs); 148 Fälle, 19 in
    `laeuft` (17 zurückgestellt, 2 im Stream), 0 verloren; 1263 Schritt-Ergebnisse, 0 doppelt, 69 offene Freigaben,
    keine zweite, 17 Versände ohne Dublette, 45 Fälle in den Quartalssummen ohne Abweichung; 20 bei Ende offene Fälle:
    3 bewegt, 17 warten auf simulierte Zeit, 0 stehend; 4 neue Fälle nach den Störungen, 1 regulär beendet;
    10/10 kills mit Neustart (6,6–10,1 s); `crash` arztbrief: Lücke 2,1 s (ungestörte Gruppen höchstens 1,0 s), zurück
    nach 1,6 s; 429 für 120 s ab t=327 s (82 gedrosselt, 1171 ok, 1 abgebrochen); Einspeisepause: eine Entscheidung
    des Orchestrators (t=333,7 s, Auslöser `ops.alert:rate-backoff`, Runbook `api-stoerung`, 60 s), endete vor dem
    Ende der Störungen, Beruhigungszeit daher nicht verlängert (10 s von 180 s); 0 Dead Letter, 4 Eskalationen;
    Einspeisung 846 Fälle/h. Der frühere Lauf vor dem Zusammenführen (Seed 1797541197, bestanden) ist durch diesen
    Bericht ersetzt.
  - Sabotage: `DASHBOARD_PORT=8145 CHAOS_MINUTES=1 CHAOS_SEED=5 CHAOS_SETTLE_S=60 CHAOS_SABOTAGE=verlust make chaos` →
    Auftrag `0:intake-klassifizierer` von `ABR-000029` gelöscht, Prüfung 2 und 4 **nicht bestanden** (genau dieser
    Fall), 1 und 3 bestanden, Gesamturteil nicht bestanden, `python -m src.chaos` endet mit 1 (make meldet `Error 1`).
    Bericht `docs/chaos-report.sabotage.md`/`.json` (eigener Name, überschreibt den echten Bericht nicht).
  - Kurzläufe (2 min, Seed 11): bestanden. `tests/chaos`: 28 Tests, je zweimal mit fakeredis und echtem Redis grün.
  - `make test`: 2900 passed, 3 skipped, 7 xfailed; `make test-int`: 2900 passed, 2 skipped, 7 xfailed, 1 xpassed.
  - Nach der Nacharbeit auf main (eigenes Compose-Projekt `b45test`): `make test` 3126 passed, 4 skipped, 6 xfailed,
    1 xpassed; `make test-int` 3127 passed, 2 skipped, 7 xfailed, 1 xpassed (ein erster Lauf hatte 9 rote Tests in
    `tests/abrechnung/test_abr_quartals_aggregator.py` mit NOGROUP, weil daneben noch ein abgebrochener Lauf von mir auf
    derselben Redis-Datenbank lief; sauber wiederholt grün); `make lint` sauber.
- **Nacharbeit nach dem Zusammenführen mit dem Orchestrator (B43):** Der 429 löst `ops.alert:rate-backoff` aus, der
  Orchestrator pausiert nach `api-stoerung` die Einspeisung 60 s (`INTAKE_PAUSE_KEY`); im Kurzlauf entstand danach kein
  neuer Fall, Prüfung 4 scheiterte. Geändert: `pruefungen.einspeisepause_bis` liest die Pause nach der Regel des Kerns
  (nur lesen, nie löschen oder verkürzen). Wirkt sie über das Ende der Störungen hinaus, verlangt Prüfung 4 einen Fall,
  der nach dem Ende der Pause angelegt und regulär beendet wurde, und die Beruhigungszeit verlängert sich um die
  Restdauer der Pause (höchstens `INTAKE_PAUSE_MAX_S`). Der Bericht hat einen Abschnitt „Einspeisepause des
  Orchestrators“ (Zeilen aus `orchestrator_decisions` mit Zeit, Auslöser, Runbook, Dauer, Ende; gesehene Enden;
  Verlängerung) und einen Eintrag `einspeisepause` in der Zeitleiste. Kurzlauf-Tests: Der echte Orchestrator läuft mit
  einer Kopie der Runbooks (`ctx.extras["runbook_dir"]`, vorhandene Konfiguration), in der jede Pause 4 s dauert; im
  Kurzlauf beobachtet: eine Entscheidung `api-stoerung`, 4 s. Neue Tests: Prüfung 4 mit Pause scheitert, solange nach
  dem Pausenende kein neuer Fall fertig ist (auch nicht mit einem fertigen Fall aus der Pause oder einem offenen nach
  ihr), und besteht danach; Pause vor dem Störungsende ändert nichts; `einspeisepause_bis` wie im Kern; ein Kurzlauf
  mit einer Pause, die 5 s über das Störungsende reicht, besteht erst nach deren Ende. `tests/chaos`: 32 passed.
  Kein Bedarf am Kern.
- **Nacharbeit nach der Prüfung durch B47** (Bericht `docs/pruefung/phase4/b47/bericht.md`):
  - B47-1: `CHAOS_COMMIT` (von `make chaos` gesetzt) steht im Kopf von Bericht und JSON (`commit`, `commit_hinweis`);
    `-dirty` wird als „Arbeitsbaum mit nicht eingecheckten Änderungen“ gekennzeichnet, fehlt die Variable: „unbekannt“.
  - B47-6: Prüfung 4 prüft jetzt auch jeden nach den Störungen angelegten Fall einzeln. Ein offener Fall (alt oder neu)
    steht, wenn er `stillstand_ab_s` (60 s; Kurzläufe ein Drittel der Beruhigungszeit) unverändert in `angelegt` oder
    `laeuft` ist. Ausgenommen sind ein zurückgestellter, nicht überfälliger Auftrag und das Anstehen im Stream bei einem
    tätigen Agenten (Ergebnis in der Stillstandszeit oder Lebenszeichen `arbeitet`/`gedrosselt`/`wiederholt`), dies
    höchstens fünf Stillstandszeiten. Diese Ausnahme war nötig: Im Kurzlauf standen Fälle 10–12 s bei gedrosselten
    Agenten in der Warteschlange. Dazu müssen mindestens 3 neue Fälle regulär enden (Beruhigung unter 60 s, nur Tests: 1);
    die Beruhigungszeit endet nicht vorher, die Obergrenze bleibt. Ersetzt die frühere Grenze „1 neuer Fall“.
  - B47-4: Zurückgestellte Aufträge tragen ihre Fälligkeit; überfällig (mehr als 60 s echter Zeit × Zeitfaktor hinter der
    simulierten Uhr) zählt in Prüfung 2 und 4 nicht als erklärtes Warten (`zurueckgestellt_ueberfaellig`).
  - B47-5: Prüfung 2 zählt einen Fall, der länger als die Schonfrist in `angelegt` steht (`in_angelegt_ueber_schonfrist`);
    Prüfung 4 zählt einen Fall, der am Störungsende ohne Zustand war und danach in `angelegt` steht, als stehend.
  - B47-7: `beginn` ist der Beginn des Laufs (t = 0); das erste Störereignis steht daneben (`erstes_ereignis`).
  - B47-8: Zahlen unten bereinigt (4 neue Fälle, 9 `agent.restarted`, wie im Bericht).
  - Prüfung: Die vier B47-Tests zu diesen Befunden erscheinen in der Kopie (Befehl aus der README) als XPASS(strict), die
    übrigen 5 B47-Chaos-Tests bestehen; `tests/chaos`: 40 passed; `make lint` sauber.
- **Dritte Runde nach der Nachprüfung durch B47** (Abschnitt „Nachprüfung“ im B47-Bericht):
  - B47-12: Alle Ereigniszahlen des Berichts (`betrieb.ereignisse`, Neustarts) kommen aus der Tabelle `audit` ab Beginn
    des Laufs, nicht aus `stream:events` (vom Audit-Logger auf die neuesten 2000 Einträge gekürzt; daher früher 4 statt
    9–10 `agent.restarted`). Vorher wird bis 15 s gewartet, bis der Audit-Logger den Stream eingeholt hat
    (`audit_bei_zaehlung_eingeholt`); Lücken im Audit stehen in `luecken_im_audit`. Neustarts getrennt:
    `davon_selbstheilung_des_watchdogs_durch_den_supervisor` (Ereignis mit `betrifft=watchdog`, ohne Anordnung des
    Watchdogs) und `davon_ohne_selbstheilung`.
  - B47-10: Prüfung 4 besteht erst, wenn seit dem Ende der Störungen bzw. der Einspeisepause die Stillstandsgrenze
    (60 s) vergangen ist; die Beruhigung endet also frühestens dann, die Obergrenze bleibt (erreicht ohne Erfüllung:
    Prüfung 4 scheitert). Dazu je Falltyp mit neuen Fällen (angelegt nach diesem Ende) mindestens einer regulär beendet
    oder erklärt auf simulierte Zeit wartend. Abweichung von der Vorgabe: Das Warten zählt mit, weil eine neue
    Überweisung erst nach simulierten 14 Tagen (im Netz rund 2 h) abschließt und sonst nie bestehen könnte. Typen ohne
    neuen Fall stehen in `typen_ohne_neuen_fall`. Kurzläufe unter 60 s Beruhigung (nur Tests): ohne Regel je Typ.
  - B47-11: Die Ausnahme „Warteschlange eines tätigen Agenten“ gilt nur für noch nicht zugestellte Einträge. Ein
    zugestellter, unbestätigter Auftrag (`XPENDING`) gilt nur als in Arbeit, wenn er bei einem Verbraucher dieses
    Agenten liegt und seit weniger als 60 s zugestellt ist (neue Zustellung oder Übernahme setzt den Leerlauf zurück);
    sonst ist der unveränderte Fall stehend (`zustellung_haengt`). Die Grenze liegt bewusst unter der Zurückhol-Schwelle
    der Agenten (420 s im Netz): Eine solche Zustellung soll der Test finden.
  - Commit-Text in `__main__.py` und `bericht.py` neutral (kein „git describe“ mehr), auf Wunsch des Leads.
  - Prüfung: B47-10, -11, -12 in der Kopie XPASS(strict), ebenso die vier aus der ersten Runde; die übrigen 7 Tests aus
    `test_b47_chaos.py`, `test_b47_nach_neustarts.py`, `test_b47_nach_umgehungen.py` bestehen; `tests/chaos`: 45 passed;
    `make lint` sauber.
- **Läuft nicht / Auffälligkeiten:** Im 10-Minuten-Lauf (alter Code) wurden nach dem Ende der Störungen 4 neue Fälle
  angelegt, 1 davon regulär beendet, weil die Beruhigungszeit schon nach 10 s endete; mit der Nacharbeit hätte der Lauf
  weiter gewartet. Die Abweichung zwischen `agent.restarted` im Bericht und den vom Watchdog angeordneten Neustarts kam
  von der Zählung aus dem gekürzten Stream (B47-12, behoben).
- **Ungeprüft:** Läufe mit anderen Seeds als den genannten; ein `crash` der Gruppe `betrieb` oder `fallstrom` im echten
  Netz (nur im Kurzlauf mit Seed-Zufall); Verhalten bei Altdaten im Volume über mehrere Stunden.
- **Annahmen:** Ein Fall mit Dead-Letter-Eintrag für den aktuellen Schritt gilt in Prüfung 2 nicht als verloren
  (sichtbar gescheitert); Fälle ohne Zustand zählen erst nach 45 s (Engine holt nach 30 s nach). Verlust und Stillstand
  gelten erst, wenn sie in zwei aufeinanderfolgenden Beobachtungen gleich gesehen werden. Ist der Lauf kürzer als
  10 min, dauert der 429 anteilig (ein Fünftel der Dauer). Ohne Messgrundlage festgelegt: Stillstand ab 60 s, überfällig
  ab 60 s echter Zeit nach der Fälligkeit, Warteschlange höchstens 300 s, mindestens 3 neue regulär beendete Fälle.
- **Grenzen** (stehen im Bericht): per `docker compose kill` beendete Container nicht geprüft (B01-3); Engine, Redis,
  Dashboard werden nicht gestört; Neustart nach `crash` nur indirekt über `hb:proc:<gruppe>` gesehen; Prüfung 3:
  doppeltes Schritt-Ergebnis und zweite offene Freigabe sind durch `UNIQUE(case_id, step)` und `idx_review_offen`
  strukturell erzwungen, Versand und Quartalssummen nur geprüft; ein Lauf gilt für einen Seed.
- **Wünsche an den Lead:** NP16-2 bleibt offen: Der Absturz eines Gruppenprozesses steht nur im Chaos-Bericht, nicht
  als Meldung im Netz (eine Prozesskennung oder Startzeit in `hb:proc:<gruppe>` würde den Neustart auch direkt
  belegbar machen; Kern).

### T65 Prüfung Kritiker/Steuerung
- Besitzer: B46 · Abhängig von: T60–T62 · Status: fertig, Schlussprüfung: Zustimmung (6855b8b)
- Bericht und Tests: `docs/pruefung/phase4/b46/` (Befunde B46-1 bis B46-18)
- Dritte Runde: B46-4 Rest (B41, 5ee5986), B46-14 und B46-17 (B42), B46-18 (Lead, 710bf2a)
- Als Grenze statt Behebung: B46-15, B46-16 (T60), B46-10 und offene Teile von B46-14 (T61), Absender als Selbstangabe (E23)

### T66 Prüfung Messung
- Besitzer: B47 · Abhängig von: T63, T64 · Status: fertig, Bedingungen erfüllt, Schlussprüfung: Zustimmung (8fa64be)
- Bericht und Tests: `docs/pruefung/phase4/b47/` (Befunde B47-1 bis B47-13)
- Bedingungen: B47-12 behoben (B45, a5ffacc); Eval und 10-Minuten-Chaos-Lauf auf d896d8b ohne „-dirty“ (erfüllt)
- Dritte Runde: B47-9 (Lead, 710bf2a; Berichtstexte B44, B45), B47-10 bis B47-12 (B45, a5ffacc), B47-13 (B44, e0ab8fa)

### Abnahme Phase 4 (Lead, 2026-12-18)
- Endstand Code d896d8b; volle Suite: `make test` 3215 passed, `make test-int` 3216 passed, `runner --check` OK (40 Agenten, 4 Playbooks).
- Berichte auf d896d8b ohne „-dirty“: `docs/eval-report.*` (14266b1), `docs/chaos-report.*` (10 Minuten, bestanden, 05fb4f8).
- Prüfer: B46 stimmt zu (6855b8b), B47 stimmt zu (8fa64be); beide mit Grenzen für die README, Liste unten.
- Handtest (`DASHBOARD_PORT=8081 make mock`, Port 8080 auf dem Rechner belegt; Bestand aus früheren Läufen):
  - Freigabe per `review.decided`: Absender `gen-termin` von der Engine verworfen (Log-Warnung, Fall bleibt in Freigabe), Absender `mensch` schließt den Fall ab; Dashboard zeigt „durch Mensch freigegeben“.
  - `docker compose kill kritiker`: Watchdog meldet nach etwa 13 s `prozess-ausgefallen`, Dashboard „Störung“ mit 6 Kritikern ohne Lebenszeichen, Orchestrator entscheidet nach Runbook `agent-fehlerhaeufung` „Mensch informieren“ mit Begründung. Docker startet den so beendeten Container nicht neu (bekannt, B01-3); von Hand gestartet.
  - Absturz von innen (`control:kritiker` crash): Docker startet die Gruppe in unter 4 s neu, keine Meldung (unter der Ausfallgrenze).
  - Einzelner Agent beendet: `agent.stale` und `agent.restarted` nach 9,6 s, Agent wieder „bereit“.
  - Auffällig: eval-runner meldet `eval-abweichung` (Abrechnungs-Recall 30/34). Ursache: vier alte Fälle vom 2026-12-17, die beim Wechsel der Playbook-Version eskaliert wurden, den Korrekturschritt nie erreichten und als „nicht gefunden“ zählen. Kein Fehler von Phase 4, aber Grenze (unten). `eval-abweichung` hat kein Runbook (Vertrag), steht nur im Dashboard.
  - Nicht ausprobiert: Freigabe über das Dashboard (es kann nur anzeigen), Live-Modus (kein Key), `kritiker-widerspruch` und `fall-ohne-playbook` im laufenden Netz (nur in Tests und im Chaos-Lauf).
- Für die README „Grenzen“ (T70), gesammelt aus B46, B47 und dem Handtest:
  - Alle Kennzahlen Mock gegen Mock; Live-Modus ungeprüft.
  - Absender von Ereignissen sind Selbstangaben (E23).
  - `krit-arztbrief`: gleiche Dosis in anderer Einheit gilt als Abweichung; Dosis ohne erkannte Einheit wird nicht verglichen (B46-15, B46-16).
  - `krit-belegtreue`: sinngleiche Umstellung wird abgelehnt (B46-10); Satzgrenzen-Reste (B46-14); Rücknahme nur als „(nein) Korrektur“ ohne Füllwort.
  - Kritiker-Befundquote nur über den Katalog der Verfälschungen; Schwellen des eval-runner vom Bauenden gesetzt.
  - eval-runner zählt eskalierte Fälle ohne Prüfschritt als „nicht gefunden“.
  - Chaos-Test: Ereigniszahlen nach Schreibzeit des Audits (164 statt 161 `case.created`); zugestellter Auftrag gilt nach 60 s als hängend (live mit langen Modellaufrufen womöglich Fehlalarm); „wartet auf simulierte Zeit“ zählt je Typ als erreicht; Absturz eines Gruppenprozesses nur im Chaos-Bericht festgehalten (NP16-2).
  - Zwei Namen für eine Orchestrator-Entscheidung: `orchestrator.entscheidung` (Audit-Eintrag) und `orchestrator.decision` (Bus-Ereignis).

## Phase 5 – Abgabe

Gestartet 2026-12-18 auf Anweisung des Auftraggebers („Starte mit Phase 5“), Plan aus `docs/zerlegungsplan.md`.
Ergänzung des Leads (E25): T72 Dauerlauf-Messung (B38), weil es für DoD 2 („1 h ohne Eingriff“) kein Messwerkzeug gab.
Maßstab ist die Definition of Done aus dem Auftrag (erste Session, `docs/session-logs/`):
1. `docker compose up` startet alle 40 Agenten, Dashboard zeigt 40 aktive Agenten.
2. Alle 4 Playbooks laufen im Mock-Modus 1 h ohne Eingriff; pytest grün.
3. Live-Modus bereit für Dauerlauf ≥ 12 h mit `DAILY_BUDGET_USD`.
4. Chaos-Test bestanden, Eval-Bericht liegt vor.
5. Secret-Scan sauber, nur synthetische Daten.

### T70 README und Architektur
- Besitzer: B36 · Ordner: `README.md`, `docs/architektur*` · Abhängig von: Phase 4 · Status: fertig · geprüft von B37 (Zustimmung mit Auflagen); Auflagen B37-7/-8 vom Lead behoben (`36ffc41`), nicht erneut geprüft; Platzhalter (Abschnitt 10, DoD, Repo-Adresse) vom Lead gefüllt
- Akzeptanz: alle im Auftrag für Phase 5 geforderten Abschnitte (Architekturbild der drei Ebenen, Tabelle der 40 Agenten
  mit Trennungsbegründung, Entscheidungen, Grenzen, Ausbaupfad, wie das System mit Agenten gebaut wurde, Start in
  3 Befehlen, Kennzahlen); jede Zahl nennt Bericht und Befehl; „Grenzen“ enthält mindestens die Listen aus der Übergabe
  und aus „Abnahme Phase 4“. Abschnitt zum 1-h-Lauf bleibt Platzhalter, bis T72 einen Bericht liefert (füllt der Lead).
- Geschrieben: `README.md` mit den 12 Abschnitten des Auftrags (Nachweisziele mit Code und Beleg, Start in 3 Befehlen,
  Mermaid-Bild der drei Ebenen, Tabelle der 40 Agenten mit Spalte „Warum eigener Agent“, Entscheidungen mit E-Nummern,
  Grenzen, Ausbaupfad, Bau mit Agenten, Kennzahlen, Platzhalter 1-h-Lauf, DoD-Tabelle, Befehle/Struktur/Regeln);
  `docs/architektur.md` (Ebenen, Durchlauf eines Falls als Sequenzdiagramm, Basisklasse, Engine-Regeln, Playbooks,
  Selbstheilung in Stufen, Kosten, Kritiker mit Befundarten, Datenschutz, Runbooks, Freigabe, Sichtbarkeit, Mock/Live).
- Selbst geprüft (nicht unabhängig): Agententabelle per Skript gegen `registry.yaml` (40 Zeilen, Name, Gruppe, Art und
  Zweck gleich, 30 LLM / 10 regelbasiert); alle relativen Links zeigen auf vorhandene Dateien; Grenzen-Listen Zeile für
  Zeile übernommen (Übergabe: alle 22 Punkte, „Diktate ohne Playbook“ als erledigt markiert; Abnahme Phase 4: alle 8;
  dazu A02, A03, A05, A06, A07, A08, A09). Zahlen nur aus `docs/eval-report.md`, `docs/chaos-report.md`,
  `docs/chaos-report.sabotage.md` und STAND (Abnahme Phase 4, L3-1), je mit Datei, Befehl und Commit.
- Gezählt statt geschätzt: 44 vergebene Kennungen (1 Lead, 30 Bauende davon 5 Nacharbeit, 13 Prüfer) aus
  `docs/build-agenten.md` und STAND; 59 Sessions laut `docs/session-logs/INDEX.md` (Export nach Phase 4); 27 Einträge
  im Fehlerprotokoll.
- Offen / ungeprüft: Mermaid-Syntax nur von Hand geprüft (kein Renderer lokal, keine Pakete geladen). Abschnitt 10
  (1-h-Lauf) ist Platzhalter; DoD 2, 3, 5 stehen auf „offen“, DoD 1 auf „teilweise belegt“, bis T71/T72 Belege liefern.
  `<repo-url>` im Startbefehl ist ein Platzhalter (Repo noch nicht veröffentlicht). Die Spalte „Warum eigener Agent“
  sind Entwurfsgründe, keine Messung. Sessions der Phase 5 sind in den Zahlen nicht enthalten.
- Hinweis für den Lead: Der Kopf von `src/core/engine.py` nennt `tests/test_engine.py` und
  `tests/test_engine_nachpruefung.py`; beide Dateien gibt es nicht. Die README zitiert sie deshalb nicht.
- Wünsche an den Lead: nach T72 Abschnitt 10 und DoD 2 füllen, nach T71 DoD 1 und 5; nach dem Veröffentlichen
  `<repo-url>` ersetzen.

### T71 1-h-Mock-Lauf, Session-Export, Schlussprüfung
- Besitzer: B00 (Lauf, Export), B37 (Prüfung) · Abhängig von: T70, T72 · Status: fertig · 1-h-Lauf bestanden, B37 Zustimmung mit Auflagen, Auflagen erledigt oder als Grenze (siehe „Abnahme Phase 5“)
- Akzeptanz: Definition of Done 1–5 einzeln belegt; frischer Klon startet in 3 Befehlen.
- B37 prüft: frischer Klon bis Dashboard mit 40 Agenten; Secret-Scan (Arbeitsbaum und Git-Historie); Synthetik;
  README-Zahlen gegen Berichte; Session-Logs auf Namen, Keys, E-Mails; `make dauerlauf` kann scheitern.
- Befunde (B37, 2026-12-18, Stand `6dcc68d`, Bericht `docs/pruefung/phase5/b37/bericht.md`): **Zustimmung mit Auflagen.**
  Frischer Klon: `make setup`, `make mock` → 11 Dienste healthy, Dashboard 40/40 aktiv, 0 Stubs, nach ~14 min Fälle in
  allen 4 Playbooks, 0 Tracebacks (DoD 1 erfüllt). Secret-Scan Arbeitsbaum und `git log -p --all`: sauber, Secret-Datei
  nie eingecheckt. Inhalte (Session-Logs, Aktivitätslog, Historie): 0 Treffer der Schwärzungsmuster. Synthetik, README-Zahlen,
  Agententabelle (40, 30/10): ohne Abweichung.
  - B37-1 hoch: 157 von 216 Commits auf `main` tragen als Autor/Committer eine echte Identität (Muster aus `redact.local`,
    keine Platzhalter-Domain), `e97bf39`…`5900d90`. Vor Veröffentlichung Historie bereinigen; bis dahin DoD 5 offen.
  - B37-9 mittel: `make test` → `1 failed, 3245 passed, 4 skipped, 6 xfailed, 1 xpassed`; `make test-int` →
    `1 failed, 3246 passed, 2 skipped, 7 xfailed, 1 xpassed`; rot `tests/test_haertung.py::test_b02_16_22_live_pfad_sdk_vorgaben_und_doppelte_ergebnisse`
    (`KeyMissing` aus `8400356`, besteht nur mit Key in der Umgebung).
  - B37-2/-3/-4 mittel: Dauerlauf besteht trotz Engine-Stillstand mitten im Fenster, versiegender Einspeisung und eines
    dauerhaft zurückgestellten Falls mitten im Playbook (Gegentests `docs/pruefung/phase5/b37/test_b37_dauerlauf.py`:
    `4 failed, 3 passed`). B38-Tests `tests/dauerlauf`: 29 passed.
  - B37-5 bis B37-8 niedrig: `ModelMissing` ohne Zeile in `llm_calls`/Breaker `stufe-<tier>`; gemeinsames Image-Tag
    `medic-center:dev`; Prüferanleitung `docs/pruefung/README.md` entfernt `data/knowledge`; `make dauerlauf` fehlt in
    README Abschnitt 12 und CLAUDE.md.
- Handtest Lead zu DoD 3 (Live ohne Key, kostenfrei; eigenes Projekt `livecheck`, danach `down -v`):
  - L5-1: Ohne `MODEL_*` scheiterten die Generatoren in jedem Takt mit `ValueError` und Traceback, nur im Log sichtbar.
  - L5-2: Mit Modell-IDs, ohne Key, warf das SDK bei jedem Aufruf `TypeError` (nicht wie 401 behandelt); Breaker blieb zu,
    Dashboard zeigte „40 aktiv, 0 Fälle“ ohne Warnung. Verloren ging nichts (0 Dead Letter).
  - Behoben im Kern (`src/core/config.py` `ModelMissing`, `src/core/llm.py` `KeyMissing`): beides wird `LLMUnavailable`
    „Konfigurationsfehler …“ und öffnet den Breaker. Zwei Tests in `tests/test_llm.py`. Nachher live: 0 Tracebacks,
    Breaker offen, Orchestrator entscheidet nach `api-stoerung` (Einspeisung 60 s pausiert, Begründung nennt den fehlenden Key).
  - Weiter ungeprüft: jeder echte API-Aufruf (A03, A06, A09).

### T72 Dauerlauf-Messung
- Besitzer: B38 · Ordner: `src/dauerlauf/`, `tests/dauerlauf/` · Abhängig von: Phase 4 · Status: fertig, B37 Zustimmung mit Auflagen (B37-2 bis -4 als Grenze)
  (Code b5c4205)
- Ziel: `python -m src.dauerlauf` beobachtet das laufende Mock-Netz `DAUERLAUF_MINUTES` lang (Standard 60) **ohne
  Eingriff**, sammelt Stichproben (Agenten, Queues, Fälle je Playbook und Zustand, Dead Letter, Neustarts) und prüft am
  Ende mit den Prüfungen aus `src/chaos/pruefungen.py` auf Verlust, Dubletten, Fortschritt je Playbook und 40 lebende
  Agenten. Bericht `docs/dauerlauf-report.md` und `.json` mit Commit-Kennung. Make-Ziel `dauerlauf` setzt der Lead.
- Akzeptanz: Lauf scheitert nachweisbar bei Verlust oder stillstehendem Playbook (Test); Rückgabewert 0/1; Tests grün.
- Dateien: `src/dauerlauf/__main__.py` (Parameter, Vorbedingung, Einstieg), `ablauf.py` (Stichproben, Endprüfung,
  Prüfungen 5–7), `bericht.py`; Tests `tests/dauerlauf/test_pruefungen.py` (ohne Netz), `test_lauf.py` (Kurzlauf gegen
  `net`), `test_kein_eingriff.py`, `conftest.py`. Aus `src/chaos` nur importiert: `pruefe_agenten`, `pruefe_verlust`,
  `pruefe_dubletten`, `pruefe_fortschritt`, `zustandsmarken`, `einspeisepause_bis`, `warte_auf_netz`, `mock_urteil`,
  `_ereignisse`, `_watchdog_neustarts`, `STRUKTUR`; im Test `sabotiere_verlust`.
- Parameter: `DAUERLAUF_MINUTES` (60, (0, 1440]), `DAUERLAUF_INTERVALL_S` (60, (0, 3600]), `DAUERLAUF_SETTLE_S`
  (180, (0, 3600]), `DAUERLAUF_COMMIT`, `DAUERLAUF_REPORT_DIR`. Keine Zahl, NaN/inf oder außerhalb → Abbruch, Rückgabe 1.
  Abbruch ohne Bericht auch, wenn kein Uhr-Anker in Redis steht (kein Netz) oder `warte_auf_netz` scheitert (nicht Mock,
  kein Mock-Aufruf, nicht alle 40 Agenten frisch).
- Prüfungen: 1–4 aus dem Chaos-Test mit dem **Beginn** des Fensters als Bezugspunkt (die Zahlnamen sagen „Störungen“,
  der Bericht erklärt das), Endprüfung mit Beruhigung wie im Chaos-Test (wiederholt, bis 1, 2, 4, 5 bestehen oder
  `DAUERLAUF_SETTLE_S` um ist; mindestens zwei Beobachtungen). Neu: 5 „Jedes Playbook erreicht sein Ende“ (jedes der vier
  Playbooks hat im Lauf angelegte Fälle, mindestens einer erreicht: Termin `abgeschlossen`; Überweisung `abgeschlossen`
  oder `laeuft` mit gespeichertem Versandergebnis `versendet: true` (danach bleibt nur `ueb-befund-ruecklauf`, 14 d
  Timeout); Arztbrief und Abrechnung `wartet_auf_freigabe`; Eskalationen gezählt, kein Fehler. Die Zuordnung ist per Test
  gegen `load_playbooks` (`human_review`, Schrittfolge) und `WAITING`/`DONE` der Engine abgesichert. 6 „Kein Dead Letter
  im Lauf“. 7 „Nur Mock, kein Eingriff eines Menschen“ (`mock_urteil` über `llm_calls` seit Beginn, keine im Lauf
  entschiedene Freigabe). Gesamturteil: alle sieben bestanden.
- **Abweichung von der Vorgabe (Kosten):** „Kosten im Mock 0 erwartet“ stimmt nicht. Der Mock bucht simulierte Kosten
  (`src/core/llm.py`: „Kosten im Mock sind simuliert“, Preise der Modelle `mock-*` in `config/preise.yaml`); der erste
  Kurzlauf scheiterte daran (0,078685 USD). Kosten sind deshalb Zahl im Bericht (`simulierte_kosten_usd`), kein Kriterium.
- Kein Eingriff, belegt durch `tests/dauerlauf/test_kein_eingriff.py`: (a) statisch kein schreibender Redis-/Store-Aufruf
  und kein schreibendes SQL im Quelltext von `src/dauerlauf/` (mit Gegenprobe der Muster); (b) im Kurzlauf ersetzen
  Stellvertreter Redis (auch Pipeline) und Store und lassen nur Lesebefehle bzw. `SELECT` durch; kein verbotener Zugriff,
  auch nicht in den wiederverwendeten Chaos-Prüfungen. Einzige Stelle mit Schreibbefehl: `build_context` setzt den
  Uhr-Anker per `SET NX`; der Dauerlauf prüft vorher, dass der Anker existiert, dann ändert `SET NX` nichts.
- **Läuft (gemessen):**
  - Suite im Mock: `docker compose --profile test run --rm --no-deps test sh -c "ruff check . && ruff format --check .
    && pytest -q"` → ruff sauber, 3244 passed, 4 skipped, 6 xfailed, 1 xpassed (500 s).
  - Eigene Tests: `docker compose --profile test run --rm --no-deps test pytest -q tests/dauerlauf` → 29 passed (108 s);
    gegen echtes Redis `docker compose --profile test run --rm -e TEST_REDIS_URL=redis://redis:6379/15 test pytest -q
    tests/dauerlauf` → 29 passed (102 s). Darunter: gesunder Kurzlauf besteht (10 s, Stichproben alle 2 s); scheitert bei
    verlorenem Auftrag (Prüfung 2 und 4 nennen den Fall), bei stillstehendem Playbook (`brief-freigabe-queue` stellt jeden
    Auftrag weit zurück: Prüfung 4 sieht erklärtes Warten, Prüfung 5 scheitert für `arztbrief_standard`), bei Dead Letter
    im Lauf (Prüfung 6), bei fehlenden Agenten (Gruppe `betrieb` beendet, Prüfung 1); Parameterprüfung; kein Eingriff.
  - Probelauf im echten Netz, eigenes Compose-Projekt und eigenes Image-Tag (das geteilte `medic-center:dev` blieb
    unberührt): Image aus b5c4205 gebaut, `COMPOSE_PROJECT_NAME=b38probe DASHBOARD_PORT=8093 LLM_MODE=mock
    CASES_PER_HOUR=600 docker compose -f docker-compose.yml -f <override mit image: medic-center:b38probe> up -d`, dann
    `… run --rm --no-deps -T -e DAUERLAUF_COMMIT=b5c4205 -e DAUERLAUF_MINUTES=3 -e DAUERLAUF_INTERVALL_S=15
    -e DAUERLAUF_REPORT_DIR=/probe -v <ignorierter Ordner>:/probe engine python -m src.dauerlauf` → Rückgabe 0,
    **bestanden** (Bericht nicht committet, danach gelöscht). Zahlen: Fenster 180 s, 13 Stichproben, in allen 40/40
    Agenten; Endprüfung nach 10,1 s; 30 Fälle im Fenster (600/h gemessen), 33 im Lauf; je Playbook erreicht: Termin 11
    von 11, Überweisung 2 von 5 (2 nach Versand wartend, 3 `wartet_auf_rueckfrage`), Arztbrief 4 von 6 (2 eskaliert),
    Abrechnung 11 von 11; 0 verloren, 0 doppelt (620 Schritt-Ergebnisse), 0 stehend, 7 warten auf simulierte Zeit;
    0 Dead Letter, 2 Eskalationen, 0 Neustarts (Watchdog), keine Einspeisepause, Rückstau höchstens 2; 262
    Modellaufrufe, alle Mock, simulierte Kosten 0,239368 USD. Ein erster gleicher Lauf bestand ebenfalls, sein Bericht
    landete aber nicht auf dem Rechner (Bind-Mount ins Scratchpad nicht freigegeben) und zählt nicht.
  - Abbruch im echten Container: `DAUERLAUF_MINUTES=0` → „ABBRUCH: DAUERLAUF_MINUTES muss in (0, 1440] liegen“, Rückgabe
    1; `LLM_MODE=live` → „ABBRUCH, kein Bericht geschrieben: LLM_MODE ist 'live' …“, Rückgabe 1.
  - Aufgeräumt: `b38probe` mit `down -v`, Probe-Image entfernt, `docker compose --profile test down`.
- **Läuft nicht / Auffälligkeiten:** Die Abbruchmeldung im Live-Modus sagt „der Chaos-Test läuft nur im Mock“ (Text aus
  `mock_urteil` in `src/chaos/vorbedingung.py`, nicht mein Ordner). Bei der Standardrate `CASES_PER_HOUR=30` entstehen in
  1 h nur rund 4–5 Überweisungen; im Probelauf landeten 3 von 5 in `wartet_auf_rueckfrage` (Lücken des Generators, Absicht).
  Prüfung 5 kann daher bei 30/h zufällig an der Überweisung scheitern (nicht gemessen, nur abgeschätzt).
- **Ungeprüft:** ein echter 60-Minuten-Lauf (macht T71); Stichprobenabstand 60 s über eine Stunde; Netz mit Altdaten
  über viele Stunden (alte stehende Fälle lassen Prüfung 4 scheitern, das ist gewollt).
- **Grenzen** (stehen im Bericht unter „Was dieser Lauf nicht zeigt“): Mock gegen Mock; simulierte Zeit nach TIME_FACTOR;
  Freigabe durch Menschen nicht Teil des Laufs; Eingriffe Dritter über `control:` oder direkt in Redis/DB nicht sichtbar;
  Stichproben sind Momentaufnahmen; Dashboard (DoD 1) nicht geprüft; Schwellen aus dem Chaos-Test übernommen.
- **Wünsche an den Lead:**
  - Make-Ziel (Muster `chaos`, Fallrate 120/h als Vorschlag wegen der Überweisungen, siehe oben):
    ```
    dauerlauf: ## Dauerlauf ohne Eingriff gegen das Mock-Netz, Bericht in docs/dauerlauf-report.md
    	$(COMPOSE) build engine
    	LLM_MODE=mock CASES_PER_HOUR=$${DAUERLAUF_CASES_PER_HOUR:-120} $(COMPOSE) up -d
    	$(DASHBOARD_PRUEFEN)
    	DAUERLAUF_COMMIT=$(COMMIT_KENNUNG) LLM_MODE=mock $(COMPOSE) run --rm --no-deps -T \
    		-e DAUERLAUF_COMMIT -e DAUERLAUF_MINUTES -e DAUERLAUF_INTERVALL_S -e DAUERLAUF_SETTLE_S \
    		-v "$(CURDIR)/docs:/app/docs" engine python -m src.dauerlauf
    ```
    dazu `dauerlauf` in `.PHONY`. Der Bericht nennt als Befehl `… make dauerlauf`.
  - Neutraler Text in `mock_urteil` („läuft nur im Mock“ statt „der Chaos-Test …“), Besitzer `src/chaos`.

### Abnahme Phase 5 (Lead, 2026-12-18)
- 1-h-Lauf (DoD 2): `COMPOSE_PROJECT_NAME=lauf1h DASHBOARD_PORT=8082 DAUERLAUF_CASES_PER_HOUR=600 make dauerlauf` auf `6dcc68d`
  ohne „-dirty“, frisches Volume, 08:09–09:09 UTC → **bestanden**, 7/7 Prüfungen, 61 Stichproben je 40/40 Agenten, 549 Fälle,
  0 Dead Letter, 0 Watchdog-Neustarts, 4523 Mock-Aufrufe. Bericht `docs/dauerlauf-report.*`, Zahlen in README Abschnitt 10.
- Auswertung des Leads zu B37-2/-3 aus den Stichproben: in 56 von 60 Minuten neue Fälle; die vier Minuten ohne neuen Fall
  (08:59–09:04 UTC) decken sich mit der Einspeisepause des Orchestrators nach `budget-drossel` (simulierte Mock-Kosten über 80 %
  von 5 USD). B37-2 bis B37-4 bleiben Grenze der Messung (README Abschnitt 6 und 10), kein Umbau vor der Abgabe.
- L5-3: Der Bericht zeigt unter „Netz“ `CASES_PER_HOUR=30` (Einstellung des beobachtenden Containers; das Netz lief mit 600)
  und als Befehl nur `make dauerlauf` ohne Projekt und Fallrate. In README Abschnitt 10 richtiggestellt.
- Handtest Dashboard (Port 8082, nach dem Lauf): 40/40 aktiv, 0 Stubs, 8/8 Prozesse, 0 Dead Letter, 277 offene Freigaben,
  Budget 90,4 % „Drossel“, Meldungen `budget-drossel` und `orchestrator-hinweis`. L5-4: Kachel „Modus MOCK – keine
  Modellaufrufe“ steht neben 4,52 $ Tagesbudget; dass Mock-Kosten simuliert sind, sagt die Oberfläche nicht (Grenze).
- Auflagen B37: B37-9 behoben (`33851d5`), B37-7 und B37-8 behoben (`36ffc41`), B37-5 und B37-6 als Grenze, B37-1 durch
  Umschreiben der Autorenangaben vor der Veröffentlichung (Anweisung des Auftraggebers 2026-12-18: „Ja mach mal“).
- Live ohne Key (DoD 3) siehe T71, L5-1/L5-2. Ein echter API-Aufruf fehlt weiterhin.
- Suite nach allen Behebungen (Code `36ffc41`): `make test` → `3246 passed, 4 skipped, 6 xfailed, 1 xpassed`, ruff sauber;
  `make test-int` → `3247 passed, 2 skipped, 7 xfailed, 1 xpassed`.
- Session-Export (`make sessions`): 63 Session-Dateien; Leak-Suche über 705 versionierte Dateien: 0 Namen, 0 Keys,
  E-Mail-Treffer nur Dekoratoren und Platzhalter-Domains.

---

## Entscheidungslog

| Nr. | Datum | Entscheidung | Grund | Status |
|---|---|---|---|---|
| E01 | 2026-12-17 | Phase 1 allein durch den Lead, inklusive Registry mit 40 Zeilen und 40 Stubs | Verträge müssen stehen, bevor parallel gebaut wird; vermeidet Merge-Konflikte | freigegeben 2026-12-17 |
| E02 | 2026-12-17 | `ueb-fristen-waechter` regelbasiert statt LLM | Agentenliste ergibt sonst 31 LLM / 9 regelbasiert statt der geforderten 30 / 10; Fristprüfung ist reine Rechnung | freigegeben 2026-12-17 |
| E03 | 2026-12-17 | Tests und Läufe im Container | Auf dem Rechner ist nur Python 3.9.6 vorhanden, gefordert ist 3.12 | freigegeben 2026-12-17 |
| E04 | 2026-12-17 | `fakeredis` für Unit-Tests, echtes Redis für Integration und Chaos | schnelle Tests ohne laufende Dienste | freigegeben 2026-12-17 |
| E05 | 2026-12-17 | Ein Worktree pro Build-Agent | strengere Trennung als ein Worktree pro Team | freigegeben 2026-12-17 |
| E06 | 2026-12-17 | Kosten-Wächter und Rate-Limiter halten Zustand in Redis, `llm.call` bucht atomar | Grenzen müssen prozessübergreifend und auch bei Ausfall des Agenten gelten | freigegeben 2026-12-17 |
| E07 | 2026-12-17 | STAND.md als ein Block pro Aufgabe | konfliktfreies Zusammenführen aus vielen Worktrees | umgesetzt |
| E08 | 2026-12-17 | Kein Push ohne ausdrückliche Anweisung | Repo wird öffentlich; Secret- und Synthetik-Scan vorher | freigegeben 2026-12-17 |
| E09 | 2026-12-17 | Strukturierte Ausgabe über striktes Tool-Schema mit automatischer Tool-Wahl, Prüfung auf den Aufruf und höchstens einer Nachfrage | Aktuelle Modelle lehnen erzwungene Tool-Wahl mit Fehler 400 ab (API-Referenz, Stand 2026-11-03) | umgesetzt, Live-Test offen (A03) |
| E10 | 2026-12-17 | Der Watchdog ist die einzige Stelle, die Neustarts einzelner Agenten anordnet; der Supervisor startet nur den Watchdog selbst neu, Docker ganze Prozesse | eine Stelle, ein Protokoll; kein Wettlauf zwischen zwei Neustart-Mechanismen | umgesetzt |
| E11 | 2026-12-17 | Fachliche Zeit läuft über die simulierte Uhr, technische Timer (Heartbeat, Backoff, Rate-Limit-Fenster, Tagesbudget) in echter Zeit | technische Timer schützen echte Ressourcen und dürfen nicht mit dem Zeitraffer schneller laufen | umgesetzt |
| E12 | 2026-12-17 | Die Engine ist ein eigener Dienst und keiner der 40 Agenten | sie ruft kein Modell auf und trifft keine Entscheidungen; der Normalfall braucht keinen Orchestrator | umgesetzt |
| E13 | 2026-12-17 | Implementierung eines Agenten per Konvention `src/agents/<gruppe>/<name>.py` mit `AGENT = Klasse`; fehlt das Modul, läuft ein gekennzeichneter Stub | Build-Agenten ergänzen Agenten, ohne die Registry (Lead-Besitz) zu ändern | umgesetzt |
| E14 | 2026-12-17 | Unbekannte Modell-IDs werden mit dem teuersten Preissatz gerechnet; `CASES_PER_HOUR` zählt echte Stunden | Budget darf nie unterschätzt werden; Fallrate steuert echte Kosten | umgesetzt |
| E16 | 2026-12-17 | Vor dem Start der Phase 2 legt der Lead die Schnittstellen zwischen den Build-Agenten in `docs/vertraege-phase2.md` fest und stellt die Generator-Basis `src/agents/fallstrom/basis.py` (Takt, Backpressure, Zähler, Gold) selbst bereit. B12 baut deshalb kein eigenes `rate.py`, sondern testet Takt und Drosselung der Basis | drei Generatoren brauchen dieselbe Mechanik; parallel gebaut gäbe es sie dreimal. Behebt B01-14 an einer Stelle | umgesetzt, geprüft durch B13 (T30) |
| E17 | 2026-12-17 | Das Soll für ICD-Codes bleibt, obwohl sie im Fall teils nur als Bezeichnung stehen; in Phase 3 kommt ein neuntes Lookup-Tool `icd_suchen(text)` | Befund B13-1: Ohne Suche nach Bezeichnung kann ein Agent nur raten. Das Soll zu kürzen hieße, die eigentliche Aufgabe (Kodieren aus dem Diktat) aus der Messung zu nehmen | umgesetzt (`icd_suchen`, T43) |
| E15 | 2026-12-17 | Session-Logs werden nach jeder Phase exportiert und committet (`make sessions`), nicht erst zur Abgabe; Commits behalten den Platzhalter-Autor „Lead (B00)“ | Anweisung des Auftraggebers nach dem Bericht zu Phase 1; die Logs sind Teil der Arbeitsprobe | umgesetzt: erster Export mit 3 Sessions (Lead, B01, B02), siehe `docs/session-logs/INDEX.md` |
| E18 | 2026-12-17 | Nach dem Bericht zu Phase 2: erst Nachprüfung der Nacharbeit, dann Phase 3 ohne erneute Planvorlage; Meldung an den Auftraggeber, sobald Phase 4 beginnt | Anweisung des Auftraggebers („Ja und gib mir Bescheid wenn Phase 4 beginnt“). Dass damit Phase 3 freigegeben ist, ist die Lesart des Leads | erledigt |
| E19 | 2026-12-17 | Arztbrief und Abrechnung enden in der Freigabe (`human_review: true`); der PII-Scanner läuft als zweiter Schritt in allen Playbooks, Fachagenten lesen den geschwärzten Freitext | Akzeptanz T44 und T46 verlangen Freigabe; Datensparsamkeit gegenüber dem Modell. Folge: Im Mock ohne Mensch bleiben diese Fälle in `wartet_auf_freigabe` | umgesetzt |
| E20 | 2026-12-17 | Phase 4 ist freigegeben; unabhängige Nachprüfung der Phase-3-Nacharbeit und Live-Stichprobe nur auf ausdrücklichen Wunsch | Antwort des Auftraggebers vor dem Leeren des Verlaufs, danach wörtlich „Starte Phase 4“ | freigegeben 2026-12-17 |
| E21 | 2026-12-17 | `krit-konsistenz` läuft in Überweisung, Arztbrief und Abrechnung, `krit-belegtreue` im Arztbrief (Playbook-Versionen 3, 2, 3). Der Orchestrator bekommt einen geschlossenen Maßnahmenkatalog ohne Abbruch und ohne Neustart; die Engine wiederholt einen Schritt auf Anordnung höchstens zweimal; eine angeordnete Pause der Einspeisung wirkt höchstens 600 s | Beide Querkritiker standen in keinem Playbook und wären nie aufgerufen worden. Neustarts ordnet allein der Watchdog an (E10). Grenzen im Kern, damit kein Modellvorschlag sie lockern kann (B02: Wiederholen ohne Obergrenze) | umgesetzt |
| E22 | 2026-12-17 | Kennungen der Phase 4 sind B41–B47 statt B29–B35 | B29–B33 wurden in der Nacharbeit zu Phase 3 vergeben | umgesetzt |
| E23 | 2026-12-18 | Der Kern nimmt `orchestrator.command` nur vom Absender `orchestrator` an und führt nur `eskalieren` und `wiederholen` aus, `abbrechen` von niemandem. `review.decided` nur vom reservierten Absender `mensch`, der in keiner Registry steht. **Grenze:** Der Absender eines Ereignisses ist eine Selbstangabe des sendenden Prozesses, keine Authentifizierung; jeder Code mit Zugriff auf Redis kann ihn fälschen | B46-6, B46-13, B46-18: Befehle und Entscheidungen kamen von jedem Agenten an. Eine echte Authentifizierung (signierte Ereignisse) ist im Projektrahmen nicht gebaut. Das Dashboard kann Freigaben nur anzeigen, nicht entscheiden | umgesetzt (9bcaadc, 301526d, 710bf2a) |
| E24 | 2026-12-18 | Eine Quelle in `krit-belegtreue` deckt eine Aussage nur innerhalb genau einer Sinneinheit (Satz oder Zeilenglied), in der Reihenfolge der Quelle; zurückgenommene Stellen („nein Korrektur“) decken nichts | B46-3, B46-10, B46-11, B46-17; Vertrag Phase 3, Abschnitt 5 | umgesetzt (2e903ce, dritte Runde) |
| E25 | 2026-12-18 | Phase 5 bekommt einen dritten Bau-Agenten B38 für die Dauerlauf-Messung (`src/dauerlauf`, `make dauerlauf`); der 1-h-Lauf läuft in eigenem Compose-Projekt mit frischem Volume | DoD 2 verlangt 1 h ohne Eingriff, es gab dafür nur den Chaos-Test (mit Eingriffen). Eigenes Projekt, damit Altdaten (eskalierte Fälle von Playbook-Wechseln) die Messung nicht verfälschen und kein Volume gelöscht wird | umgesetzt |
| E26 | 2026-12-18 | Autor- und Committer-Angaben aller Commits ohne Platzhalter auf `Lead (B00)` umgeschrieben (216 Kennungen neu, Inhalt je Commit gleich, Zuordnung `docs/commit-umschreibung.md`); Repo öffentlich unter dem Konto `makinsolutionsdev` als `mvz-agenten-netzwerk` | B37-1; Anweisung des Auftraggebers „Ja mach mal. Kannst du von hier aus ein repo erstellen? Und mach es öffentlich“, Konto per Rückfrage gewählt | umgesetzt |

## Annahmen

Alles, was nicht geprüft werden konnte, aber verwendet wird. Jede Zeile nennt, wie sie zu prüfen
wäre. Geprüfte Annahmen wandern mit Nachweis ins Entscheidungslog oder werden gestrichen.

| Nr. | Datum | Von | Annahme | Betrifft | Prüfweg | Status |
|---|---|---|---|---|---|---|
| A01 | 2026-12-17 | B00 | Hook-Ereignisse `SubagentStart`, `SubagentStop`, `TaskCompleted` und das Feld `cleanupPeriodDays` existieren in dieser Form | T01 | Claude-Code-Dokumentation lesen, Hook mit Testaufruf auslösen | **geprüft 2026-12-17**: Felder stehen im Einstellungsschema von Claude Code; PreToolUse- und PostToolUse-Hooks haben in der Session nachweislich ausgelöst. SubagentStart/SubagentStop/TaskCompleted lösen erst mit dem ersten Subagenten aus – Kontrolle nach T16/T17 am 2026-12-17: `docs/dev-activity.jsonl` enthält 2 Einträge SubagentStart und 5 SubagentStop (gezählt per Suche im Log); `TaskCompleted` kam bisher nicht vor und bleibt ungeprüft |
| A02 | 2026-12-17 | B00 | Modell-IDs und Preise je Token für die Kostenrechnung | T13, T24 | offizielle Modell- und Preisseite; Preise als Konfiguration mit Quellenangabe und Abrufdatum, nicht im Code | **teilweise geprüft 2026-12-17**: IDs und Preise aus der Modelltabelle der Claude-API-Referenz (Stand 2026-11-03), abgelegt in `config/preise.yaml` mit Quelle. Offen: Cache-Lesepreis für das Worker-Modell nicht dokumentiert gefunden (vorsichtig angesetzt); Abgleich mit der Preisseite vor dem Live-Dauerlauf |
| A03 | 2026-12-17 | B00 | Verhalten der Messages API bei Prompt Caching, erzwungenem Tool-Aufruf sowie 429/529 | T13 | offizielle API-Dokumentation; Live-Test, sobald ein Key vorliegt | **teilweise geprüft 2026-12-17**: laut API-Referenz umgesetzt (siehe E09). Offen: kein einziger echter API-Aufruf bisher – Live-Stichprobe, sobald ein Key vorliegt |
| A04 | 2026-12-17 | B00 | `fakeredis` bildet Streams, Consumer Groups und XAUTOCLAIM ausreichend ab | T11 | Test gegen fakeredis und gegen echtes Redis vergleichen | **geprüft 2026-12-17**: dieselbe Suite besteht gegen fakeredis (`make test`) und gegen echtes Redis 7 (`make test-int`), zuletzt je 115 Tests. Einschränkung, von der Gegenprobe gefunden: ein Test mit 200 gleichzeitigen Redis-Aufrufen bestand nur gegen fakeredis (echter Client erlaubt 100 Verbindungen je Prozess) – deshalb läuft die Suite immer auf beiden |
| A05 | 2026-12-17 | B00 | Fachregeln (EBM-Ausschlüsse, Alters-/Geschlechtsbezug, Diagnosepflicht, KIM-Ablauf, Überweisungsfristen) sind bewusst vereinfachte Beispiele ohne Anspruch auf fachliche Richtigkeit | T20–T22, T42, T45, T46 | nicht prüfbar im Projektrahmen; wird in der README unter „Grenzen“ offengelegt | Annahme bleibt |
| A06 | 2026-12-17 | B00 | `effort` und Thinking verhalten sich live so, dass 16000 `max_tokens` für ein strukturiertes Ergebnis reichen | T13 | Live-Stichprobe mit Key; `stop_reason` und Tokenverbrauch im Log prüfen | offen (kein echter API-Aufruf bisher) |
| A07 | 2026-12-17 | B00 | Redis behält den Budgetzähler über den Tag (Compose-Volume). Geht er verloren, beginnt er bei 0, obwohl `llm_calls` die Kosten kennt | T24 | Auftrag an B07: Zähler beim Start aus `llm_calls` abgleichen, Test | offen |
| A08 | 2026-12-17 | B03 | Die ICD-Codes des Beispielauszugs sehen aus wie echte Codes; Bezeichnungen sind selbst formuliert und nicht mit dem amtlichen Verzeichnis abgeglichen. EBM-Ziffern und alle Regeln dazu sind erfunden | T20 | nicht prüfbar im Projektrahmen; README „Grenzen“ | Annahme bleibt |
| A09 | 2026-12-17 | B05 | Die Regeltexte (je unter 600 Wörter) erreichen live die Mindestlänge für Prompt Caching nicht sicher; ob der Cache greift, ist ungemessen | T22 | Live-Stichprobe: `cache_read_tokens` in `llm_calls` | offen (kein echter API-Aufruf bisher) |
| A10 | 2026-12-17 | B00 | Weitere Annahmen der Build-Agenten stehen in ihren Blöcken (T20–T32, jeweils „Annahmen“); sie betreffen Regelsetzungen des Beispielsystems und Verteilungen der Generatoren | T20–T32 | Prüfer je Strang, Eval in Phase 4 | offen |

## Wünsche an den Lead

(Build-Agenten tragen hier Vertragsbedarf ein: Datum, ID, Wunsch, Begründung.)
