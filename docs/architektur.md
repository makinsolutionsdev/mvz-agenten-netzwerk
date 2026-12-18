# Architektur

Ausführliche Fassung zu Abschnitt 3 der [README](../README.md). Stand: Beginn Phase 5 (Code wie in den
Berichten auf `d896d8b`). Alle Aussagen beziehen sich auf den Mock-Modus; der Live-Modus ist gebaut, aber nie
gegen die echte API gelaufen (A03 in [STAND.md](../STAND.md)).

## 1. Überblick

Das System besteht aus drei Ebenen und Querschnittsaufgaben, wie im Auftrag vorgegeben:

| Ebene | Bestandteile | Ruft ein Modell? |
|---|---|---|
| Steuerung | `orchestrator`, `watchdog`, `kosten-waechter`, `rate-limiter` | nur der Orchestrator, und nur bei Ausnahmen |
| Ablauf | Playbook-Engine (eigener Dienst, kein Agent, E12), 4 Playbooks, Playbook-Schema | nein |
| Ausführung | 3 Generatoren, 23 Fachagenten der Gruppen eingang, ueberweisung, arztbrief, abrechnung | ja, außer den regelbasierten |
| Quer durch | 6 Kritiker, `ds-pii-scanner`, `ds-policy-pruefer`, `audit-logger`, `eval-runner`, Freigabe-Warteschlange | Kritiker und `ds-policy-pruefer` |

```mermaid
flowchart TB
    subgraph STEUERUNG["Steuerung"]
        ORCH["orchestrator (LLM)<br/>nur Ausnahmen, 7 Runbooks,<br/>geschlossener Maßnahmenkatalog"]
        OPS["watchdog · kosten-waechter · rate-limiter<br/>(regelbasiert)"]
    end
    subgraph ABLAUF["Ablauf"]
        PB["4 Playbooks (YAML)<br/>beim Start gegen Schema und Registry geprüft"]
        ENG["Playbook-Engine<br/>Zustandsmaschine je Fall<br/>eigener Dienst, kein Agent"]
    end
    subgraph AUSF["Ausführung"]
        GEN["fallstrom: 3 Generatoren"]
        FACH["Fachagenten<br/>eingang · ueberweisung · arztbrief · abrechnung"]
    end
    subgraph QUER["Quer durch"]
        KRIT["6 Kritiker"]
        DS["Datenschutz<br/>ds-pii-scanner · ds-policy-pruefer"]
        AUD["audit-logger · eval-runner"]
        HR["Freigabe-Warteschlange<br/>human_review, Absender mensch"]
    end
    BUS[("Redis Streams<br/>stream:agent:NAME · stream:events")]
    DB[("SQLite<br/>9 Tabellen")]
    LLM["llm.call<br/>einziger Weg zum Modell<br/>Budget, Rate, Breaker, Mock"]
    DASH["Dashboard<br/>nur lesend"]

    GEN -->|case.created| BUS
    PB --> ENG
    BUS -->|Ereignisse| ENG
    ENG -->|nächster Schritt| BUS
    BUS -->|Auftrag| FACH
    BUS -->|Auftrag| KRIT
    BUS -->|Auftrag| DS
    FACH -->|step.completed| BUS
    KRIT -->|ok / reject| BUS
    ENG --> DB
    ENG -->|human_review| HR
    FACH --> DB
    ORCH -.->|liest stream:events| BUS
    ORCH -.->|eskalieren, wiederholen| ENG
    ORCH -.->|Einspeisung pausieren| GEN
    OPS -.->|Neustart, Drosselung| FACH
    AUD -->|Audit-Trail| DB
    FACH --> LLM
    KRIT --> LLM
    ORCH --> LLM
    DASH --> DB
    DASH --> BUS
```

**Prozesse.** Docker Compose startet 11 Dienste: `redis`, `engine`, je einen Prozess für die acht
Agentengruppen (`fallstrom`, `eingang`, `ueberweisung`, `arztbrief`, `abrechnung`, `kritiker`, `betrieb`,
`datenschutz`) und `dashboard` ([docker-compose.yml](../docker-compose.yml)). In einem Gruppenprozess läuft je
Agent eine asyncio-Task unter einem Supervisor (`src/core/runner.py`). Alle Dienste nutzen ein Image, das nur
`engine` baut (B01-4).

## 2. Ein Fall im Durchlauf

```mermaid
sequenceDiagram
    participant G as Generator
    participant E as Engine
    participant B as Redis Streams
    participant A as Fachagent
    participant K as Kritiker
    participant S as SQLite
    participant M as Mensch
    G->>S: Fall anlegen (cases)
    G->>B: case.created auf stream:events
    B->>E: Ereignis lesen
    E->>S: Zustand laeuft, Schritt 0
    E->>B: Auftrag in stream:agent:intake-klassifizierer
    B->>A: Auftrag lesen
    A->>A: Heartbeat, Idempotenz-Check, handle()
    A->>S: Ergebnis validiert speichern (steps)
    A->>B: step.completed auf stream:events, dann XACK
    B->>E: Ereignis lesen
    E->>B: nächsten Schritt laut Playbook senden
    Note over E,K: ... weitere Schritte, dann Kritiker
    B->>K: Auftrag
    K->>B: step.completed mit outcome ok oder reject
    alt reject
        E->>S: Zustand eskaliert, Eintrag human_review
    else human_review true
        E->>S: Zustand wartet_auf_freigabe, Eintrag human_review
        M->>B: review.decided mit Absender mensch
        E->>S: Zustand abgeschlossen
    else sonst
        E->>S: Zustand abgeschlossen
    end
```

### 2.1 Lebenszyklus eines Auftrags in der Basisklasse

`src/core/agent.py`, gleich für alle 40 Agenten:

1. lesen aus dem eigenen Stream (Consumer Group je Agent),
2. Lebenszeichen (Heartbeat alle 2 s; der Watchdog sieht einen Agenten nach 8 s ohne Lebenszeichen als
   ausgefallen an, `src/core/config.py`),
3. Idempotenz-Check über `(case_id, step)`,
4. `handle(task)` des Agenten,
5. Validierung gegen das Pydantic-Modell `output_model`,
6. speichern (`UNIQUE(case_id, step)` in `steps`),
7. Ereignis auf `stream:events`,
8. XACK.

Stirbt der Agent vor dem XACK, bleibt die Nachricht unbestätigt und wird nach dem Neustart oder per XAUTOCLAIM
erneut bearbeitet. Fehler: bis zu 3 Versuche mit exponentiellem Backoff und Jitter, danach Dead Letter mit
Grund. Drosselung durch Budget, Rate oder Circuit Breaker ist kein Fehler und verbraucht keinen Versuch.
`raise Defer(due_sim)` stellt einen Auftrag bis zu einer simulierten Zeit zurück (`bus:delayed`), z. B. beim
Befundrücklauf.

### 2.2 Regeln der Engine

Aus dem Kopf von `src/core/engine.py`, jeweils mit Test:

- **Wirkung vor Zustand.** Erst Auftrag, Freigabe-Eintrag und Ereignis, zuletzt der Zustand. Ein Absturz
  dazwischen führt zur Wiederholung, die wegen der Idempotenz unschädlich ist.
- Ereignisse, die nicht zum aktuellen Schritt passen (Dubletten, Nachzügler), werden ignoriert.
- **Unbehandelte Ausgänge eskalieren** an einen Menschen: Fehler, Ablehnung, Timeout, Dead Letter, fehlendes
  oder geändertes Playbook, Programmfehler. Nichts läuft still weiter.
- Ein Fall ohne Zustand wird nach 30 s nachgeholt (B01-10).
- `orchestrator.command` wird nur vom Absender `orchestrator` angenommen, nur `eskalieren` und `wiederholen`;
  `wiederholen` höchstens zweimal je Schritt; `abbrechen` von niemandem (E21, E23).
- `review.decided` wird nur vom reservierten Absender `mensch` angenommen, der in keiner Registry steht (E23).

## 3. Playbooks

Dateien unter [playbooks/](../playbooks/), Schema `playbooks/schema.json`. Beim Start prüft
`python -m src.core.runner --check` jedes Playbook gegen Schema und Registry; ein Fehler verhindert den Start.

| Playbook | Version | Schritte | Ende |
|---|---|---|---|
| `termin_standard` | 1 | intake-klassifizierer, ds-pii-scanner, intake-router-fachrichtung, intake-router-standort, krit-eingang | abgeschlossen; Rückfrage bei `fail` der Router |
| `ueberweisung_standard` | 3 | intake-klassifizierer, ds-pii-scanner, ueb-parser, ueb-vollstaendigkeit, ueb-facharzt-matcher, krit-ueberweisung, krit-konsistenz, ds-policy-pruefer, ueb-versand-kim-mock, ueb-befund-ruecklauf (Frist 14 d, dann ueb-fristen-waechter) | abgeschlossen nach Befund oder Fristablauf; Rückfrage bei unvollständiger Überweisung |
| `arztbrief_standard` | 2 | intake-klassifizierer, ds-pii-scanner, brief-diktat-struktur, brief-icd-vorschlag, brief-medikation-abgleich, brief-entwurf, brief-plausi, krit-arztbrief, krit-belegtreue, krit-konsistenz, ds-policy-pruefer, brief-freigabe-queue | immer `wartet_auf_freigabe` (`human_review: true`) |
| `abrechnung_quartal` | 3 | intake-klassifizierer, ds-pii-scanner, abr-ebm-pruefer, abr-diagnose-pflicht, abr-doppelabrechnung, abr-ausschluesse, abr-alters-geschlecht, abr-korrektur-vorschlag, abr-bericht, krit-abrechnung, krit-konsistenz, abr-quartals-aggregator | immer `wartet_auf_freigabe` (`human_review: true`) |

Jeder Kritiker hat `on_reject: eskalation`. Ein Wechsel der Playbook-Version eskaliert laufende Fälle der alten
Version (B02-4); im Live-Nachweis nach Phase 3 betraf das 33 alte Abrechnungen (STAND, Übergabe).

## 4. Selbstheilung in Stufen

Nur technische Fehler. Inhaltliche Fehler werden erkannt und eskaliert (Abschnitt 6).

| Störung | Wer heilt | Wie |
|---|---|---|
| Fehler in `handle()` | Basisklasse | 3 Versuche mit Backoff und Jitter, dann Dead Letter; die Engine eskaliert den Fall |
| Agent stirbt mitten im Auftrag | Bus | Nachricht bleibt unbestätigt; XAUTOCLAIM nach Timeout × Versuche + 60 s (B01-6) |
| Agent hängt oder sendet kein Lebenszeichen | `watchdog` | ordnet Neustart der Task an (`agent.stale`, `agent.restarted`); einzige Stelle für Neustarts (E10); `ops.alert` ab 3 Neustarts in 5 min |
| Watchdog selbst stirbt | Supervisor | startet nur den Watchdog nach einer Frist neu (B01-2) |
| ganzer Gruppenprozess stirbt von innen | Docker | `restart: unless-stopped` |
| Container per `docker compose kill` beendet | niemand | bleibt aus (B01-3); Watchdog meldet `prozess-ausgefallen`, Orchestrator informiert einen Menschen |
| 429/529 der API | `rate-limiter`, `llm.call` | Rate senken, Backoff-Fenster; Orchestrator pausiert nach Runbook `api-stoerung` die Einspeisung |
| wiederholte Fehler eines Modells | Circuit Breaker in `llm.call` | offen, halb-offen, geschlossen je Modell (B02-15) |
| Rückstau | Generator-Basis | Einspeisung pausiert bei Rückstau, auch dem der Engine (`BACKPRESSURE_MAX_LEN`) |

Belegt im 10-Minuten-Chaos-Test ([chaos-report.md](chaos-report.md)): 10 von 10 beendeten Agenten nach
7,8 bis 9,6 s neu gestartet, Gruppenprozess nach `crash` nach 1,6 s zurück, 0 verlorene Fälle, 0 doppelte
Ergebnisse. Dass der Test scheitern kann, zeigt [chaos-report.sabotage.md](chaos-report.sabotage.md).

## 5. Kosten und Rate

- `llm.call` (`src/core/llm.py`) ist der einzige Weg zum Modell. Vor jedem Aufruf fragt es Budget, Rate und
  Circuit Breaker ab; der Zustand liegt in Redis und wird atomar gebucht (E06), damit die Grenzen
  prozessübergreifend und auch beim Ausfall der Wächter gelten.
- Budget: Reservieren vor dem Aufruf, Abrechnen danach (B02-7, Test mit 100 gleichzeitigen Aufrufen). Ab 80 %
  des Tagesbudgets drosselt der `kosten-waechter`, bei 100 % stoppt er Modellaufrufe; jeder Stufenwechsel wird
  einmal als `ops.alert` gemeldet. Unlesbare Zähler führen zum Stopp (fail-closed, B02-21).
- Rate: Token-Bucket, im Kern auf höchstens 5 Aufrufe/s und Burst 10 begrenzt; kein Regler kann das lockern.
- Unbekannte Modell-IDs werden mit dem teuersten Preissatz gerechnet (E14). Preise mit Quelle in
  `config/preise.yaml` (A02).
- Jeder Aufruf landet in `llm_calls` mit Agent, Modell-ID, Prompt-Version, Tokens, Kosten, Dauer, `case_id`,
  `trace_id`.

## 6. Erkennung inhaltlicher Fehler

**Kritiker** (`src/agents/kritiker/`, Vertrag [vertraege-phase4.md](vertraege-phase4.md) Abschnitt 2):

- nie Autor: eigene Modellstufe `MODEL_CRITIC`, kein Import aus den Fachordnern (Test über die Importe),
  sehen Quelle (geschwärzt) und Ergebnisse, aber keine Begründung des Autors;
- zuerst feste Prüfungen im Code (Lookup-Tools, wörtlicher Vergleich), dann darf das Modell weitere Befunde
  vorschlagen; ein Vorschlag zählt nur mit wörtlichem Beleg, sonst steht er in `verworfen`. Ein Modell, das
  „alles in Ordnung“ meldet, hebt keinen Befund des Codes auf;
- mindestens ein Befund → `reject` → Eskalation an einen Menschen.

| Kritiker | Playbook | Befundarten |
|---|---|---|
| `krit-eingang` | termin | `falscher_falltyp`, `fachrichtung_unbekannt`, `fachrichtung_ohne_beleg`, `standort_regel_verletzt`, `dringlichkeit_ohne_beleg` |
| `krit-ueberweisung` | ueberweisung | `feld_nicht_in_quelle`, `icd_unbekannt`, `icd_passt_nicht`, `vollstaendigkeit_falsch`, `fachrichtung_abweichend`, `standort_regel_verletzt` |
| `krit-arztbrief` | arztbrief | `icd_unbekannt`, `icd_ohne_beleg`, `medikation_abweichend`, `anweisung_im_entwurf`, `pii_im_entwurf` |
| `krit-abrechnung` | abrechnung | `fund_fehlt`, `fund_unbegruendet`, `abrechenbar_falsch`, `kennzahl_falsch`, `bericht_nennt_ungeprueftes` |
| `krit-konsistenz` | ueberweisung, arztbrief, abrechnung | `falltyp_widerspruch`, `kennung_widerspruch`, `zahl_widerspruch`, `inhalt_ohne_herkunft` |
| `krit-belegtreue` | arztbrief | `quelle_nicht_im_diktat`, `aussage_ohne_beleg`, `zahl_nicht_im_diktat` |

**Fachliche Prüfschritte**: `brief-plausi` (innere Widersprüche, `fail` eskaliert), die fünf Abrechnungsprüfer
je Fehlerart.

**Laufende Messung**: `eval-runner` rechnet im Netz alle 30 s Routing-Genauigkeit, Recall/Precision der
Abrechnung und Abwehrquote über die zuletzt beendeten Fälle gegen das Gold und meldet `eval-abweichung`. Die
volle Messung macht `make eval` in einem eigenen Netz im Prozess ([eval-report.md](eval-report.md)).

Grenzen je Kritiker stehen in STAND, Blöcke T60 und T61, und gesammelt in der README unter „Grenzen“.

## 7. Datenschutz und Prompt-Injection

- `ds-pii-scanner` (regelbasiert, `src/agents/datenschutz/ds_pii_scanner.py`, Muster in `muster.py`) ist der
  zweite Schritt jedes Playbooks. Spätere Agenten lesen den Freitext aus
  `results["ds-pii-scanner"]["freitext_geschwaerzt"]`, nicht aus dem Fall (E19).
- `ds-policy-pruefer` prüft Ausgaben vor dem (Mock-)Versand und vor der Freigabe.
- Fallinhalt geht nur über `case_data` an `llm.call` und wird in Blöcke `fall_daten_<Zufallskennung>` gepackt;
  die Kennung wechselt je Aufruf, damit Fallinhalt den Block nicht scheinbar schließen kann (B02-20). Jede
  Prompt-Datei muss den Satz „nicht vertrauenswürdige Daten“ enthalten, sonst schlägt das Laden fehl.
- Verdacht auf Injection wird als `injection_verdacht` gemeldet und ändert das Ergebnis nicht.
- Der Orchestrator bekommt nur Kennungen und Zahlen aus Ereignissen, nie Freitext aus `data.grund` oder Notizen.

## 8. Orchestrator und Runbooks

`src/agents/betrieb/orchestrator.py`, Auslöser fest in `orchestrator_runbooks.py`, Runbooks unter
[runbooks/](../runbooks/). Der Orchestrator steht in keinem Playbook und bekommt keine Aufträge; er liest
`stream:events` über die eigene Consumer Group `g:orchestrator` im Takt.

| Runbook | Auslöser | Standardmaßnahme |
|---|---|---|
| `budget-knapp` | `ops.alert` `budget-drossel`, `budget-stopp` | `einspeisung_pausieren` (300 s), Mensch immer informiert, 0 Modellaufrufe |
| `api-stoerung` | `ops.alert` `rate-backoff`, offener Circuit Breaker | `einspeisung_pausieren` (60 s) |
| `rueckstau` | `ops.alert` `backpressure-an`, `events-stau` | `einspeisung_pausieren` (30 s) |
| `agent-fehlerhaeufung` | `agent-fehlerhaeufung`, `prozess-ausgefallen`, `neustart-gescheitert`, `step.timeout` ohne Behandler | `mensch_informieren` |
| `kritiker-widerspruch` | `case.escalated` nach `on_reject` eines `krit-*` | `mensch_informieren` (der Fall liegt schon beim Menschen) |
| `fall-ohne-playbook` | `case.no_playbook` | `fall_eskalieren` |
| `dead-letter-voll` | mindestens 5 Dead Letter in 600 s | `mensch_informieren` |

Geschlossener Katalog: `nichts_tun`, `mensch_informieren`, `fall_wiederholen`, `fall_eskalieren`,
`einspeisung_pausieren`. Nicht im Katalog: Neustarts, Budget oder Rate anheben, Freigaben, Ergebnisse ändern,
Fälle abbrechen. Das Modell schlägt vor, der Code prüft gegen die erlaubten Maßnahmen und Grenzen des Runbooks;
Unzulässiges oder ein nicht verfügbares Modell führt zur Standardmaßnahme. Abklingzeit je Runbook und Schlüssel,
Obergrenze für Modellaufrufe je Stunde. Jede Entscheidung steht mit Begründung in `orchestrator_decisions`, im
Audit und als Ereignis `orchestrator.decision`.

Belegt: Test `tests/betrieb/test_orchestrator_netz.py::test_normalfall_ohne_eingriff_des_orchestrators` (0
Modellaufrufe, 0 Entscheidungen im Normalfall); im Chaos-Test genau eine Entscheidung nach dem simulierten 429.

## 9. Mensch in der Verantwortung

- Arztbrief und Abrechnung enden immer in `wartet_auf_freigabe` (`human_review: true`). Eskalationen landen
  ebenfalls in `human_review`; je Fall gibt es höchstens einen offenen Eintrag (eindeutiger Teilindex).
- Freigaben nimmt die Engine nur als `review.decided` vom Absender `mensch` an (E23). Das Dashboard zeigt
  Freigaben an, kann sie aber nicht erteilen. Der Absender ist eine Selbstangabe, keine Authentifizierung.
- Agenten treffen keine medizinischen Entscheidungen; der Versand ist immer ein Mock (`ueb-versand-kim-mock`).

## 10. Sichtbarkeit

- **SQLite** (`src/core/store.py`), 9 Tabellen: `cases`, `case_state`, `steps`, `llm_calls`, `audit`,
  `human_review`, `dead_letter`, `agent_status`, `orchestrator_decisions`.
- **Audit-Trail**: `audit-logger` schreibt alle Ereignisse aus `stream:events` in `audit` und kürzt den Stream.
- **Dashboard** (`src/dashboard/`, nur lesend, nur an `127.0.0.1`, ohne Anmeldung): `/api/overview`,
  `/api/agents`, `/api/cases`, `/api/cases/summary`, `/api/trace/{ident}` (Fallspur), `/api/queues`,
  `/api/costs`, `/api/dlq`, `/api/reviews`, `/api/decisions`, `/api/alerts`, `/api/stream` (SSE). Vertrag in
  [vertraege-phase2.md](vertraege-phase2.md), Abschnitt 4.
- **Kurzstatus**: `docker compose exec engine python -m src.core.health status`.

## 11. Zeit, Last und Grenzen im Kern

- Fachliche Zeit über die simulierte Uhr (`TIME_FACTOR`, Standard 168: 1 h echt = 1 Woche), technische Timer
  in echter Zeit (E11).
- Fallrate `CASES_PER_HOUR` zählt echte Stunden (E14); höchstens ein Fall je Takt.
- Grenzen, die kein Regler lockern kann: Rate höchstens 5/s und Burst 10, `budget:delay` höchstens halber
  Schritt-Timeout, Einspeisepause höchstens 600 s, Wiederholen höchstens zweimal.
- Kapazität im Mock: geschätzt etwa 2200 Fälle/h (L3-1, eine Messung, siehe README Abschnitt 9).

## 12. Mock und Live

`LLM_MODE=mock` ersetzt nur den Modellaufruf: Jeder LLM-Agent registriert mit `@register_mock` einen
deterministischen Handler, der dasselbe Pydantic-Modell füllt. Bus, Engine, Budget, Lookups und alle festen
Prüfungen im Code laufen in Mock und Live gleich. Was der Mock nicht zeigen kann: ob ein echtes Modell die
Tool-Schemas einhält, wie oft es nachgefragt werden muss, was ein Fall wirklich kostet und ob Prompt Caching
greift (A03, A06, A09). Strukturierte Ausgabe läuft über ein striktes Tool-Schema mit automatischer Tool-Wahl
und höchstens einer Nachfrage (E09); gegen die echte API ist das ungeprüft.

## 13. Weiterlesen

- Entscheidungen E01–E25 und Annahmen A01–A10: [STAND.md](../STAND.md)
- Verträge: [vertraege-phase2.md](vertraege-phase2.md), [vertraege-phase3.md](vertraege-phase3.md),
  [vertraege-phase4.md](vertraege-phase4.md)
- Zerlegung und Besetzung: [zerlegungsplan.md](zerlegungsplan.md), [build-agenten.md](build-agenten.md)
- Fehlerprotokoll: [fehlerprotokoll.md](fehlerprotokoll.md)
- Prüfungen: [pruefung/README.md](pruefung/README.md)
