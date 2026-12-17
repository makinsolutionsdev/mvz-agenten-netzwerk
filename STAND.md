# STAND

Zentrale Aufgabenliste. Jeder Build-Agent aktualisiert **nur seinen eigenen Block**, bevor er
fertig meldet. Struktur und Entscheidungslog pflegt der Lead.

Status: `offen` · `läuft` · `in Prüfung` · `Nacharbeit` · `fertig` · `gestrichen`
Fertig heißt: ruff sauber, pytest grün im Mock-Modus, Block hier aktualisiert, Prüfer hat zugestimmt.

Aktuelle Phase: **1 – Grundgerüst gebaut und getestet, Prüfung durch B01 und B02 läuft** (2026-12-17)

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
- Besitzer: B00 · Ordner: Wurzel · Abhängig von: T01 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: `pyproject.toml`, Makefile mit allen 7 Zielen, Dockerfile, Compose mit Redis,
  Healthchecks, `restart: unless-stopped`; `make test` läuft im Container.
- Nachweis: `make test` (ruff + pytest im Container, Python 3.12); `docker compose up -d --build`: 10 Dienste `healthy`. `make chaos` und `make eval` sind bewusst Platzhalter mit Fehlermeldung bis Phase 4.

### T11 Nachrichten, Bus, Speicher, Uhr
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T10 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: Pydantic-Nachrichten mit Pflichtfeldern; Streams mit Consumer Groups, XACK nach
  Validierung, XAUTOCLAIM; SQLite mit allen 9 Tabellen; Uhr mit `TIME_FACTOR`; Tests dazu.
- Nachweis: `tests/test_bus_store.py`; Suite zusätzlich gegen echtes Redis: `make test-int` (77 bestanden).

### T12 Agenten-Basisklasse
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T11 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: Ablauf lesen → Heartbeat → Idempotenz → bearbeiten → validieren → speichern →
  Ereignis → ack; Retry mit Backoff und Jitter (max. 3), danach Dead-Letter mit Grund;
  sauberes Herunterfahren; Tests für Dublette, Absturz vor ack, Dead-Letter.
- Nachweis: `tests/test_agent.py` (Dublette, Wiederholung, Dead Letter, Absturz vor ack, Absturz nach Speichern, Drosselung, Zurückstellen).

### T13 llm.call mit Mock
- Besitzer: B00 · Ordner: `src/core` · Abhängig von: T11 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: einziger SDK-Import im Projekt; Kosten- und Rate-Abfrage; Prompt Caching;
  Ausgabe per Tool-Schema, Pydantic-validiert; vollständiges Logging nach `llm_calls`;
  Circuit Breaker pro Modell; `LLM_MODE=mock` deterministisch; kein temperature/top_p/top_k (Test).
- Nachweis: `tests/test_llm.py`, `tests/test_regeln.py`. Live-Pfad nur gegen eine Attrappe getestet, NICHT gegen die echte API (kein Key vorhanden) – siehe A03.

### T14 Playbook-Engine und Registry
- Besitzer: B00 · Ordner: `src/core`, `playbooks/schema.json`, `src/agents/registry.yaml` · Abhängig von: T12 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: Schema; Startvalidierung gegen Schema und Registry (Fehler verhindert Start, Test);
  Zustandsmaschine in SQLite; on_fail/on_reject/on_timeout; Registry mit allen 40 Zeilen;
  40 lauffähige Stubs.
- Nachweis: `tests/test_playbook.py`, `tests/test_netzwerk.py`. 38 von 40 Agenten laufen als Stub (gekennzeichnet); echte Grundformen: watchdog, gen-ueberweisung-diktat.

### T15 Watchdog-Grundform und Abnahme Phase 1
- Besitzer: B00 · Ordner: `src/core`, `src/agents/betrieb` · Abhängig von: T13, T14 · Status: gebaut und getestet, wartet auf Prüfung
- Akzeptanz: EIN Überweisungsfall läuft im Mock Ende-zu-Ende über sein Playbook; ein beendeter
  Agent wird neu gestartet, seine Nachricht geht nicht verloren (automatisierter Test).
- Nachweis: `tests/test_netzwerk.py::test_ueberweisung_laeuft_ende_zu_ende` und `::test_getoeteter_agent_wird_neu_gestartet_nachricht_geht_nicht_verloren`. Zusätzlich von Hand im laufenden Compose-Netz: Agent per `kill` beendet → Watchdog-Neustart nach 8,1 s; Prozess per `crash` beendet → Docker-Neustart; danach 54 abgeschlossene Fälle mit je genau 8 Schritten, 0 Dead Letter (`python -m src.core.health status`).

### T16 Prüfung Kern
- Besitzer: B01 · Ordner: nur lesend · Abhängig von: T12 · Status: offen
- Akzeptanz: Befundliste zu Bus, Basisklasse, Idempotenz, DLQ; Versuch, Verlust oder Dublette zu erzeugen.
- Befunde: –

### T17 Prüfung Ablauf
- Besitzer: B02 · Ordner: nur lesend · Abhängig von: T13, T14 · Status: offen
- Akzeptanz: Befundliste zu Schema, Engine, `llm.call`.
- Befunde: –

## Phase 2 – Breite (parallel)

### T20 Wissensbasis: Datenmodell und Beispielauszüge
- Besitzer: B03 · Ordner: `src/knowledge/schema*`, `data/knowledge` · Abhängig von: T15 · Status: offen
- Akzeptanz: Tabellen für EBM, ICD, Fachrichtungen, Standorte, Überweisungsregeln; alle Inhalte selbst formuliert und als Beispiel gekennzeichnet.

### T21 Wissensbasis: Lookup-Tools
- Besitzer: B04 · Ordner: `src/knowledge/tools`, `tests/knowledge` · Abhängig von: T15 (Schnittstelle mit T20 im Auftrag festgelegt) · Status: offen
- Akzeptanz: exakte Lookups als Tool-Definitionen; unbekannter Code liefert „nicht gefunden“, nie eine Schätzung.

### T22 Wissensbasis: Regelwissen
- Besitzer: B05 · Ordner: `src/knowledge/regeln` · Abhängig von: T15 · Status: offen
- Akzeptanz: je Fachbereich ein kurzes Markdown, über `llm.call` cachebar.

### T23 Prüfung Wissen
- Besitzer: B06 · Abhängig von: T20–T22 · Status: offen
- Befunde: –

### T24 Kosten-Wächter und Rate-Limiter
- Besitzer: B07 · Ordner: `src/agents/betrieb` (kosten, rate) · Abhängig von: T15 · Status: offen
- Akzeptanz: 80 % → Drosselung, 100 % → LLM-Stopp, beides per Test an der Grenze; Token-Bucket; Backoff bei 429/529.

### T25 Watchdog-Ausbau, Audit-Logger, Backpressure
- Besitzer: B08 · Ordner: `src/agents/betrieb` (watchdog, audit) · Abhängig von: T15 · Status: offen
- Akzeptanz: Hänger erkannt, Neustarts gezählt, Status sichtbar; Audit-Trail lückenlos je Fall; Fallstrom drosselt bei Stream-Länge über Schwelle.

### T26 Prüfung Betrieb
- Besitzer: B09 · Abhängig von: T24, T25 · Status: offen
- Befunde: –

### T27 Generator Termin
- Besitzer: B10 · Ordner: `src/agents/fallstrom` (termin) · Abhängig von: T15 · Status: offen
- Akzeptanz: Fälle mit Soll in `data/gold.jsonl`; deterministisch im Mock.

### T28 Generator Überweisung/Diktat
- Besitzer: B11 · Ordner: `src/agents/fallstrom` (ueb) · Abhängig von: T15 · Status: offen
- Akzeptanz: eingebaute Lücken und einzelne Prompt-Injection-Versuche, im Gold markiert.

### T29 Generator Abrechnung, Fallrate
- Besitzer: B12 · Ordner: `src/agents/fallstrom` (abr, rate) · Abhängig von: T15 · Status: offen
- Akzeptanz: jede Fehlerart im Gold markiert; `CASES_PER_HOUR` wirkt; Drosselung bei Backpressure.

### T30 Prüfung Fallstrom
- Besitzer: B13 · Abhängig von: T27–T29 · Status: offen
- Befunde: –

### T31 Dashboard API
- Besitzer: B14 · Ordner: `src/dashboard/api` · Abhängig von: T15 · Status: offen
- Akzeptanz: alle Ansichten als lesende Endpunkte plus SSE; kein schreibender Endpunkt.

### T32 Dashboard Oberfläche
- Besitzer: B15 · Ordner: `src/dashboard/static` · Abhängig von: T15 (API-Vertrag im Auftrag festgelegt) · Status: offen
- Akzeptanz: 40 Agenten mit Status, Fälle, Fallspur, Queues, Kosten, DLQ, Freigaben, Orchestrator-Entscheidungen.

### T33 Prüfung Dashboard
- Besitzer: B16 · Abhängig von: T31, T32 · Status: offen
- Befunde: –

## Phase 3 – Fachbereiche (parallel)

### T40 Eingang + Playbook termin_standard
- Besitzer: B17 · Ordner: `src/agents/eingang`, `playbooks/termin_standard.yaml` · Abhängig von: T21, T27 · Status: offen
- Akzeptanz: Termin-Fall läuft im Mock durch; Routing stimmt mit Gold überein.

### T41 Überweisung A (Parser, Vollständigkeit, Matcher)
- Besitzer: B18 · Ordner: `src/agents/ueberweisung` · Abhängig von: T21, T28 · Status: offen
- Akzeptanz: unvollständige Überweisung löst Rückfrage aus; Matcher nutzt nur Lookup-Tools.

### T42 Überweisung B (Rücklauf, Fristen, KIM-Mock) + Playbook
- Besitzer: B19 · Ordner: `src/agents/ueberweisung`, `playbooks/ueberweisung_standard.yaml` · Abhängig von: T15 · Status: offen
- Akzeptanz: Timeout 14 d greift auf simulierter Uhr; Versand ist nachweislich ein Mock.

### T43 Arztbrief A (Struktur, Entwurf, ICD)
- Besitzer: B20 · Ordner: `src/agents/arztbrief` · Abhängig von: T21, T28 · Status: offen
- Akzeptanz: ICD-Vorschläge nur aus dem Lookup; Entwurf enthält keine Aussage ohne Quelle im Diktat.

### T44 Arztbrief B (Medikation, Plausi, Freigabe) + Playbook
- Besitzer: B21 · Ordner: `src/agents/arztbrief`, `playbooks/arztbrief_standard.yaml` · Abhängig von: T15 · Status: offen
- Akzeptanz: jeder Brief landet in `human_review`; ohne Freigabe kein Abschluss.

### T45 Abrechnung A (EBM, Diagnose, Doppel, Ausschlüsse)
- Besitzer: B22 · Ordner: `src/agents/abrechnung` · Abhängig von: T21, T29 · Status: offen
- Akzeptanz: je Fehlerart mindestens ein Gold-Fall erkannt; feste Regeln als Tool.

### T46 Abrechnung B (Alter/Geschlecht, Korrektur, Bericht, Aggregator) + Playbook
- Besitzer: B23 · Ordner: `src/agents/abrechnung`, `playbooks/abrechnung_quartal.yaml` · Abhängig von: T21, T29 · Status: offen
- Akzeptanz: Quartalsabschluss auf simulierter Uhr; Korrekturen sind Vorschläge mit Freigabe.

### T47 Datenschutz
- Besitzer: B24 · Ordner: `src/agents/datenschutz` · Abhängig von: T15 · Status: offen
- Akzeptanz: Scanner schwärzt Namen, Geburtsdaten, Nummern, Kontaktdaten (Tests mit Gegenbeispielen); Policy-Prüfer meldet überflüssige Daten.

### T48 Prüfung Eingang/Datenschutz
- Besitzer: B25 · Abhängig von: T40, T47 · Status: offen
- Befunde: –

### T49 Prüfung Überweisung/Arztbrief
- Besitzer: B26 · Abhängig von: T41–T44 · Status: offen
- Befunde: –

### T50 Prüfung Abrechnung
- Besitzer: B27 · Abhängig von: T45, T46 · Status: offen
- Befunde: –

### T51 Regel-Audit über alle Agenten und Prompts
- Besitzer: B28 · Abhängig von: T40–T47 · Status: offen
- Befunde: –

## Phase 4 – Qualität und Steuerung (parallel)

### T60 Kritiker A (Eingang, Überweisung, Arztbrief)
- Besitzer: B29 · Ordner: `src/agents/kritiker` · Abhängig von: Phase 3 · Status: offen
- Akzeptanz: eingebaute Fehler werden abgelehnt; Kritiker sieht nie die Begründung des Autors.

### T61 Kritiker B (Abrechnung, Konsistenz, Belegtreue)
- Besitzer: B30 · Ordner: `src/agents/kritiker` · Abhängig von: Phase 3 · Status: offen
- Akzeptanz: unbelegte Aussage wird mit Fundstelle gemeldet; Widerspruch zwischen Bereichen erkannt.

### T62 Orchestrator + Runbooks
- Besitzer: B31 · Ordner: `src/agents/betrieb` (orchestrator), `runbooks` · Abhängig von: T24, T25, Phase 3 · Status: offen
- Akzeptanz: 7 Runbooks; jede Ausnahmeart löst eine begründete Entscheidung aus; im Normalfall kein Orchestrator-Aufruf (Test).

### T63 Eval
- Besitzer: B32 · Ordner: `src/eval` · Abhängig von: T60, T61 · Status: offen
- Akzeptanz: `make eval` erzeugt `docs/eval-report.md` mit allen geforderten Kennzahlen, Mock- und Live-Werte getrennt.

### T64 Chaos-Test
- Besitzer: B33 · Ordner: `src/chaos`, `scripts` · Abhängig von: T25, Phase 3 · Status: offen
- Akzeptanz: `make chaos` nach Vorgabe; Bericht mit Nachweis zu Verlust, Dubletten, Fortschritt.

### T65 Prüfung Kritiker/Steuerung
- Besitzer: B34 · Abhängig von: T60–T62 · Status: offen
- Befunde: –

### T66 Prüfung Messung
- Besitzer: B35 · Abhängig von: T63, T64 · Status: offen
- Befunde: –

## Phase 5 – Abgabe

### T70 README und Architektur
- Besitzer: B36 · Ordner: `README.md`, `docs` · Abhängig von: Phase 4 · Status: offen
- Akzeptanz: alle geforderten Abschnitte; Kennzahlen stammen aus den Berichten.

### T71 1-h-Mock-Lauf, Session-Export, Schlussprüfung
- Besitzer: B00 (Lauf, Export), B37 (Prüfung) · Abhängig von: T70 · Status: offen
- Akzeptanz: Definition of Done 1–5 einzeln belegt; frischer Klon startet in 3 Befehlen.
- Befunde: –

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

## Annahmen

Alles, was nicht geprüft werden konnte, aber verwendet wird. Jede Zeile nennt, wie sie zu prüfen
wäre. Geprüfte Annahmen wandern mit Nachweis ins Entscheidungslog oder werden gestrichen.

| Nr. | Datum | Von | Annahme | Betrifft | Prüfweg | Status |
|---|---|---|---|---|---|---|
| A01 | 2026-12-17 | B00 | Hook-Ereignisse `SubagentStart`, `SubagentStop`, `TaskCompleted` und das Feld `cleanupPeriodDays` existieren in dieser Form | T01 | Claude-Code-Dokumentation lesen, Hook mit Testaufruf auslösen | **geprüft 2026-12-17**: Felder stehen im Einstellungsschema von Claude Code; PreToolUse- und PostToolUse-Hooks haben in der Session nachweislich ausgelöst. SubagentStart/SubagentStop/TaskCompleted lösen erst mit dem ersten Subagenten aus – Kontrolle in `docs/dev-activity.jsonl` nach T16/T17 |
| A02 | 2026-12-17 | B00 | Modell-IDs und Preise je Token für die Kostenrechnung | T13, T24 | offizielle Modell- und Preisseite; Preise als Konfiguration mit Quellenangabe und Abrufdatum, nicht im Code | **teilweise geprüft 2026-12-17**: IDs und Preise aus der Modelltabelle der Claude-API-Referenz (Stand 2026-11-03), abgelegt in `config/preise.yaml` mit Quelle. Offen: Cache-Lesepreis für das Worker-Modell nicht dokumentiert gefunden (vorsichtig angesetzt); Abgleich mit der Preisseite vor dem Live-Dauerlauf |
| A03 | 2026-12-17 | B00 | Verhalten der Messages API bei Prompt Caching, erzwungenem Tool-Aufruf sowie 429/529 | T13 | offizielle API-Dokumentation; Live-Test, sobald ein Key vorliegt | **teilweise geprüft 2026-12-17**: laut API-Referenz umgesetzt (siehe E09). Offen: kein einziger echter API-Aufruf bisher – Live-Stichprobe, sobald ein Key vorliegt |
| A04 | 2026-12-17 | B00 | `fakeredis` bildet Streams, Consumer Groups und XAUTOCLAIM ausreichend ab | T11 | Test gegen fakeredis und gegen echtes Redis vergleichen | **geprüft 2026-12-17**: dieselbe Suite besteht gegen fakeredis (`make test`) und gegen echtes Redis 7 (`make test-int`), je 77 Tests |
| A05 | 2026-12-17 | B00 | Fachregeln (EBM-Ausschlüsse, Alters-/Geschlechtsbezug, Diagnosepflicht, KIM-Ablauf, Überweisungsfristen) sind bewusst vereinfachte Beispiele ohne Anspruch auf fachliche Richtigkeit | T20–T22, T42, T45, T46 | nicht prüfbar im Projektrahmen; wird in der README unter „Grenzen“ offengelegt | Annahme bleibt |

## Wünsche an den Lead

(Build-Agenten tragen hier Vertragsbedarf ein: Datum, ID, Wunsch, Begründung.)
