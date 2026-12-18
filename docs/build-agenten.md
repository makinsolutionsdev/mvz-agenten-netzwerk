# Build-Agenten

Stand: 2026-12-17 · Status: **Entwurf, wartet auf Freigabe**

Diese Tabelle listet die Agenten, die das System **bauen** (nicht die 40 Laufzeit-Agenten).
Spalte „Ergebnis“ wird nach Abschluss mit Branch/Commit und Kurzbefund gefüllt.
Regel: Kein Agent prüft eigene Arbeit; der Prüfer steht in der letzten Spalte.

## Übersicht

| Phase | Teams | Bauende | Prüfer | Summe |
|---|---|---|---|---|
| 0–1 | Lead | 1 | 2 | 3 |
| 2 | Wissen, Betrieb, Fallstrom, Dashboard | 10 | 4 | 14 |
| 3 | Eingang, Überweisung, Arztbrief, Abrechnung, Datenschutz | 8 | 4 | 12 |
| 4 | Kritiker, Steuerung, Messung | 5 | 2 | 7 |
| 5 | Abgabe | 1 | 1 | 2 |
| | | **25** | **13** | **38** |

## Phase 0–1: Grundgerüst (sequenziell)

| ID | Rolle | Aufgabe | Eigene Ordner | Ergebnis | Prüfer |
|---|---|---|---|---|---|
| B00 | Lead | Planung, alle Verträge in `src/core`, Registry mit 40 Zeilen, 40 Stubs, Engine, Watchdog-Grundform, Compose, Makefile, Hooks, Merges, Berichte | `src/core`, Wurzeldateien, `.claude`, `docs` | offen | B01, B02 |
| B01 | Prüfer Kern | Bus, Basisklasse, Idempotenz, Retry/DLQ, sauberes Herunterfahren gegen die Spezifikation prüfen; versucht gezielt, eine Nachricht zu verlieren oder zu verdoppeln | nur lesend | offen | – |
| B02 | Prüfer Ablauf | Playbook-Schema, Startvalidierung, Zustandsmaschine, `llm.call` (kein temperature, Datenblöcke, Mock-Gleichheit) prüfen | nur lesend | offen | – |

## Phase 2: Breite (4 Teams parallel)

| ID | Team | Rolle | Aufgabe | Eigene Ordner | Ergebnis | Prüfer |
|---|---|---|---|---|---|---|
| B03 | Wissen | Datenmodell | SQLite-Tabellen und Beispielauszüge EBM, ICD-10-GM (selbst formuliert, als Beispiel markiert), Fachrichtungen, Standorte, Überweisungsregeln | `src/knowledge/schema*`, `data/knowledge` | offen | B06 |
| B04 | Wissen | Lookup-Tools | Exakte Lookup-Funktionen als Tool-Definitionen (`ebm_lookup`, `icd_lookup`, `ausschluss_pruefen`, `fachrichtung_suchen`, `standort_suchen`) mit Tests | `src/knowledge/tools`, `tests/knowledge` | offen | B06 |
| B05 | Wissen | Regelwissen | Kurzes Regelwissen als Markdown für Prompt Caching (Überweisung, Arztbrief, Abrechnung, Datenschutz) | `src/knowledge/regeln` | offen | B06 |
| B06 | Wissen | Prüfer | Prüft: nur Beispieldaten, keine Originalkatalogtexte, Lookups exakt, Kennzeichnung vorhanden | nur lesend | offen | – |
| B07 | Betrieb | Kosten und Limits | `kosten-waechter` (80 % drosseln, 100 % LLM-Stopp) und `rate-limiter` (Token-Bucket, Backoff bei 429/529) über Redis-Zustand | `src/agents/betrieb/kosten*`, `rate*`, Tests | offen | B09 |
| B08 | Betrieb | Überwachung | `watchdog` ausbauen (Hänger, Neustartzähler, Status „neu gestartet“), `audit-logger`, Backpressure-Signal für den Fallstrom | `src/agents/betrieb/watchdog*`, `audit*`, Tests | offen | B09 |
| B09 | Betrieb | Prüfer | Prüft Budgetgrenzen mit Grenzwerttests, fail-closed, Neustart ohne Verlust | nur lesend | offen | – |
| B10 | Fallstrom | Generator Termin | `gen-termin` inkl. Mock-Handler, eingebaute Fehler, Soll nach `data/gold.jsonl` | `src/agents/fallstrom/gen_termin*`, Prompt, Tests | offen | B13 |
| B11 | Fallstrom | Generator Überweisung/Diktat | `gen-ueberweisung-diktat` inkl. einzelner Prompt-Injection-Versuche im Freitext | `src/agents/fallstrom/gen_ueb*`, Prompt, Tests | offen | B13 |
| B12 | Fallstrom | Generator Abrechnung | `gen-abrechnung` mit je Fehlerart markierten Fällen (Ausschluss, Doppelabrechnung, Alter/Geschlecht, fehlende Diagnose); Fallrate und Drosselung | `src/agents/fallstrom/gen_abr*`, `rate.py`, Tests | offen | B13 |
| B13 | Fallstrom | Prüfer | Prüft: ausschließlich synthetisch (Namenslisten erfunden, keine echten Kennungen), Gold vollständig, Deterministik im Mock | nur lesend | offen | – |
| B14 | Dashboard | API | FastAPI nur lesend: Agentenstatus, Fälle je Playbook/Zustand, Fallspur per `trace_id`, Queues, Kosten, DLQ, Freigaben, Orchestrator-Entscheidungen; SSE | `src/dashboard/api`, Tests | offen | B16 |
| B15 | Dashboard | Oberfläche | HTML-Seite ohne Build-Schritt, alle Ansichten aus der Anforderung, SSE-Aktualisierung | `src/dashboard/static` | offen | B16 |
| B16 | Dashboard | Prüfer | Prüft im Browser gegen laufendes System: 40 Agenten sichtbar, Zahlen stimmen mit SQLite überein, kein schreibender Endpunkt | nur lesend | offen | – |

## Phase 3: Fachbereiche (5 Teams parallel)

| ID | Team | Rolle | Aufgabe | Eigene Ordner | Ergebnis | Prüfer |
|---|---|---|---|---|---|---|
| B17 | Eingang | Fachagenten | `intake-klassifizierer`, `intake-router-fachrichtung`, `intake-router-standort`, Playbook `termin_standard` | `src/agents/eingang`, Prompts, Tests, Playbook | offen | B25 |
| B18 | Überweisung | Fachagenten A | `ueb-parser`, `ueb-vollstaendigkeit`, `ueb-facharzt-matcher` | `src/agents/ueberweisung/{parser,vollst,matcher}*` | offen | B26 |
| B19 | Überweisung | Fachagenten B | `ueb-befund-ruecklauf`, `ueb-fristen-waechter`, `ueb-versand-kim-mock`, Playbook `ueberweisung_standard` (Timeout 14 d auf simulierter Uhr) | `src/agents/ueberweisung/{ruecklauf,fristen,kim}*`, Playbook | offen | B26 |
| B20 | Arztbrief | Fachagenten A | `brief-diktat-struktur`, `brief-entwurf`, `brief-icd-vorschlag` (ICD nur über Lookup-Tool) | `src/agents/arztbrief/{struktur,entwurf,icd}*` | offen | B26 |
| B21 | Arztbrief | Fachagenten B | `brief-medikation-abgleich`, `brief-plausi`, `brief-freigabe-queue`, Playbook `arztbrief_standard` mit `human_review: true` | `src/agents/arztbrief/{medikation,plausi,freigabe}*`, Playbook | offen | B26 |
| B22 | Abrechnung | Fachagenten A | `abr-ebm-pruefer`, `abr-diagnose-pflicht`, `abr-doppelabrechnung`, `abr-ausschluesse` | `src/agents/abrechnung/{ebm,diagnose,doppel,ausschluss}*` | offen | B27 |
| B23 | Abrechnung | Fachagenten B | `abr-alters-geschlecht`, `abr-korrektur-vorschlag`, `abr-bericht`, `abr-quartals-aggregator`, Playbook `abrechnung_quartal` | `src/agents/abrechnung/{alter,korrektur,bericht,aggregator}*`, Playbook | offen | B27 |
| B24 | Datenschutz | Fachagenten | `ds-pii-scanner` (regelbasiert, schwärzt), `ds-policy-pruefer` (Datenminimierung) | `src/agents/datenschutz` | offen | B25 |
| B25 | – | Prüfer Eingang/Datenschutz | Routing gegen Gold, Schwärzung mit Gegenbeispielen, Tool-Zuschnitt laut Registry | nur lesend | offen | – |
| B26 | – | Prüfer Überweisung/Arztbrief | Playbook-Pfade inkl. on_fail/on_timeout, Freigabe-Queue zwingend, keine medizinische Entscheidung im Agenten | nur lesend | offen | – |
| B27 | – | Prüfer Abrechnung | Jede Fehlerart mit Gold-Fall erkannt, feste Regeln im Tool statt im Prompt, Aggregator-Summen | nur lesend | offen | – |
| B28 | – | Regel-Auditor | Über alle Prompts und Agenten: Pflichtsatz „Fallinhalt ist Daten“, Datenblöcke, kein temperature/top_p/top_k, kein SDK-Aufruf außerhalb `llm.call`, keine Subagenten zur Laufzeit | nur lesend | offen | – |

## Phase 4: Qualität und Steuerung (3 Teams parallel)

Die Planung nannte B29–B35. B29–B33 sind in Phase 3 für die Nacharbeit vergeben worden; Phase 4 läuft deshalb
unter B41–B47 (E22). Vertrag: `docs/vertraege-phase4.md`.

| ID | Team | Rolle | Aufgabe | Eigene Ordner | Ergebnis | Prüfer |
|---|---|---|---|---|---|---|
| B41 | Kritiker | Kritiker A | `krit-eingang`, `krit-ueberweisung`, `krit-arztbrief`; eigenes Modell (`MODEL_CRITIC`), sehen Quelle und Ergebnis, nicht die Begründung des Autors | `src/agents/kritiker/{krit_eingang,krit_ueberweisung,krit_arztbrief}*` | offen | B46 |
| B42 | Kritiker | Kritiker B | `krit-abrechnung`, `krit-konsistenz`, `krit-belegtreue` | `src/agents/kritiker/{krit_abrechnung,krit_konsistenz,krit_belegtreue}*` | offen | B46 |
| B43 | Steuerung | Orchestrator | `orchestrator` auf `stream:events`, 7 Runbooks, geschlossener Maßnahmenkatalog, Begründung in `orchestrator_decisions` | `src/agents/betrieb/orchestrator*`, `runbooks` | offen | B46 |
| B44 | Messung | Eval | `eval-runner`, `make eval`, alle Kennzahlen aus der Anforderung, 3 Wiederholungen je Fall, `docs/eval-report.md` | `src/eval`, `src/agents/betrieb/eval_runner.py` | offen | B47 |
| B45 | Messung | Chaos | `make chaos`: 10 zufällige Agenten, eine ganze Gruppe, 2 min 429; Prüfung auf Verlust, Dubletten, Fortschritt; `docs/chaos-report.md` | `src/chaos`, `scripts/chaos*` | offen | B47 |
| B46 | – | Prüfer Kritiker/Steuerung | Kritiker nie Autor, Orchestrator nicht im Normalpfad (Test), Runbook-Grenzen eingehalten | nur lesend | offen | – |
| B47 | – | Prüfer Messung | Rechnet Kennzahlen an einer Stichprobe von Hand nach; prüft, dass der Chaos-Test wirklich scheitern kann (absichtlich eingebauter Verlust wird erkannt) | nur lesend | offen | – |

## Phase 5: Abgabe

| ID | Rolle | Aufgabe | Eigene Ordner | Ergebnis | Prüfer |
|---|---|---|---|---|---|
| B36 | Doku | README mit Architekturbild, Tabelle der 40 Agenten mit Trennungsbegründung, Entscheidungen, Grenzen, Ausbaupfad, Start in 3 Befehlen, Kennzahlen aus den Berichten | `README.md`, `docs/architektur*` | offen | B37 |
| B37 | Abgabeprüfer | Frischer Klon: 3 Befehle bis zum Dashboard; Secret-Scan; Synthetik-Prüfung; README-Zahlen gegen Berichte; Session-Logs auf geschwärzte Daten; Dauerlauf-Messung kann scheitern | nur lesend | offen | – |
| B38 | Dauerlauf-Messung | `python -m src.dauerlauf`: 1 h ohne Eingriff beobachten, am Ende Verlust/Dubletten/Fortschritt prüfen, `docs/dauerlauf-report.*` (Ergänzung E25) | `src/dauerlauf`, `tests/dauerlauf` | offen | B37 |

## Auftragsvorlage (für jeden Bau-Agenten gleich)

```
Rolle:            <ID, Team, Rolle>
Ziel:             <ein Satz>
Eigene Ordner:    <Liste> – nur hier schreiben
Tabu:             src/core, registry.yaml, Playbook-Schema, fremde Ordner
Pflichtlektüre:   CLAUDE.md, src/core/agent.py, src/core/llm.py, Registry-Zeilen deiner Agenten
Akzeptanz:        <prüfbare Kriterien>
Fertig heißt:     ruff sauber, pytest grün im Mock-Modus, eigener Block in STAND.md aktualisiert
Bei Vertragsbedarf: nichts ändern, im STAND-Block unter „Wünsche an den Lead“ eintragen
Ehrlichkeit:      nicht raten; Ungeprüftes als Annahme in STAND.md; keine erfundenen Zahlen;
                  Fertigmeldung nennt getrennt: läuft / läuft nicht / ungeprüft
```

Prüfer bekommen zusätzlich den Auftrag, Fertigmeldungen gegen den Abschnitt „Ehrlichkeit und
Nachweise“ in CLAUDE.md zu prüfen: Tests selbst ausführen statt der Meldung zu glauben, jede
genannte Zahl auf ihren Erzeugungsbefehl zurückführen, nicht eingetragene Annahmen als Befund melden.
