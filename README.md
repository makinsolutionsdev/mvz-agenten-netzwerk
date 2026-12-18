# medic-center

Ein Netzwerk aus 40 Laufzeit-Agenten für einen **fiktiven** ambulanten Ärzteverbund. Es bearbeitet einen
dauernden Strom synthetischer Fälle: Terminanfragen, Überweisungen zwischen Praxen, Arztbriefe aus Diktaten
und die Prüfung der Quartalsabrechnung nach einem erfundenen EBM-Beispielauszug.

Das Repo ist eine Arbeitsprobe und zeigt zwei Dinge: das System selbst und wie es von koordinierten
Build-Agenten gebaut wurde (Abschnitt 8, Session-Logs unter [docs/session-logs/](docs/session-logs/INDEX.md)).

> **Ausschließlich synthetische Daten.** Alle Personen, Praxen, Standorte und Kennungen sind erfunden.
> EBM- und ICD-Daten sind kleine, selbst formulierte, vereinfachte **Beispielauszüge** ohne fachlichen Anspruch
> (A05, A08). Bisher gab es **keinen einzigen echten Modellaufruf**; alle Zahlen stammen aus dem Mock-Modus.

Ausführliche Architektur: [docs/architektur.md](docs/architektur.md).

## Inhalt

1. [Kurzbeschreibung und Nachweisziele](#1-kurzbeschreibung-und-nachweisziele)
2. [Start in 3 Befehlen](#2-start-in-3-befehlen)
3. [Architektur: drei Ebenen](#3-architektur-drei-ebenen)
4. [Die 40 Agenten](#4-die-40-agenten)
5. [Entscheidungen](#5-entscheidungen)
6. [Grenzen](#6-grenzen)
7. [Ausbaupfad](#7-ausbaupfad)
8. [Wie das System mit Agenten gebaut wurde](#8-wie-das-system-mit-agenten-gebaut-wurde)
9. [Kennzahlen](#9-kennzahlen)
10. [1-Stunden-Dauerlauf (Mock)](#10-1-stunden-dauerlauf-mock)
11. [Definition of Done](#11-definition-of-done)
12. [Befehle, Projektstruktur, harte Regeln](#12-befehle-projektstruktur-harte-regeln)

## 1. Kurzbeschreibung und Nachweisziele

Ein Fall entsteht in einem Generator, die Playbook-Engine führt ihn Schritt für Schritt durch sein Playbook,
und je Schritt bearbeitet ihn genau ein Fachagent. Kritiker prüfen die Ergebnisse, ein Datenschutz-Scanner
schwärzt den Freitext, Medizinisches (Arztbrief, Abrechnung) endet immer in einer Freigabe-Warteschlange für
einen Menschen. Der Versand an Praxen ist immer ein Mock.

| Ziel | Wo im Code | Womit belegt |
|---|---|---|
| **Autonomie**: Normalbetrieb ohne Eingriff | Engine `src/core/engine.py`, Playbooks `playbooks/*.yaml`, Generatoren `src/agents/fallstrom/` | `tests/betrieb/test_orchestrator_netz.py::test_normalfall_ohne_eingriff_des_orchestrators`; Eval: 600 Fälle, alle in einem Endzustand ([eval-report](docs/eval-report.md)). Der 1-h-Lauf ohne Eingriff steht aus (Abschnitt 10) |
| **Selbstheilung** bei technischen Fehlern | Retry/Dead Letter `src/core/agent.py`, Übernahme `src/core/bus.py` (XAUTOCLAIM), Neustarts `src/agents/betrieb/watchdog.py`, Supervisor `src/core/runner.py`, Docker `restart: unless-stopped`, Circuit Breaker `src/core/llm.py` | [Chaos-Bericht](docs/chaos-report.md): 10 Agenten beendet, eine Gruppe hart beendet, 120 s simulierter 429, bestanden; `tests/test_agent.py`, `tests/test_haertung.py`, `tests/test_netzwerk.py` |
| **Erkennung inhaltlicher Fehler** | Kritiker `src/agents/kritiker/`, `brief-plausi`, laufende Messung `src/agents/betrieb/eval_runner.py`, Eval `src/eval/` | Eval Abschnitt 4 (Befundquote je Verfälschung), `tests/kritiker/` |
| **Kostenkontrolle**: hartes Tagesbudget, Drosselung | `src/agents/betrieb/kosten_waechter.py`, `rate_limiter.py`, `src/core/limits.py`, `src/core/llm.py`, Preise `config/preise.yaml` | `tests/betrieb/test_kosten_waechter.py`, `tests/betrieb/test_rate_limiter.py`, `tests/test_llm.py`; Kosten je Fall als Rechenwert im Eval-Bericht |
| **Sichtbarkeit**: wo steht jeder Fall, was tut jeder Agent | Dashboard `src/dashboard/` (nur lesend), Audit `src/agents/betrieb/audit_logger.py`, SQLite `src/core/store.py` | `tests/dashboard/test_api.py`; Handtests in STAND (Abnahme Phase 4). Oberfläche ohne automatische Tests |
| **Mensch in der Verantwortung** | `human_review: true` in `arztbrief_standard` und `abrechnung_quartal`, `brief-freigabe-queue`, Engine nimmt Freigaben nur vom Absender `mensch` an (E23) | `tests/test_phase4_kern.py::test_entscheidungen_nimmt_die_engine_nur_vom_menschen_an`; Eval: alle 150 Abrechnungen und alle nicht eskalierten Arztbriefe enden in `wartet_auf_freigabe` |

Selbstheilung heißt hier **technisch**: Abstürze, Hänger, API-Fehler, Rate Limits. Inhaltliche Fehler werden
erkannt und an einen Menschen eskaliert, aber nicht geheilt (Abschnitt 6).

## 2. Start in 3 Befehlen

Voraussetzungen: Docker mit Compose v2, `git`, `make`, `curl` und `python3` (nur für eine lokale `.venv` mit
ruff, die die Entwicklungs-Hooks brauchen; Tests und Netz laufen im Container mit Python 3.12).

```sh
git clone https://github.com/makinsolutionsdev/mvz-agenten-netzwerk.git && cd mvz-agenten-netzwerk
make setup      # Image bauen, .env aus .env.example anlegen
make mock       # 11 Dienste starten (Redis, Engine, 8 Agentengruppen, Dashboard), LLM_MODE=mock
```

Dashboard: <http://localhost:8080>. Ist der Port belegt, meldet `make mock` das; dann
`make down` und `DASHBOARD_PORT=8081 make mock`. Beenden mit `make down`.

Ohne API-Key läuft alles im Mock. Der Live-Modus (`LLM_MODE=live`, Key in der lokalen Umgebungsdatei, Vorlage
[.env.example](.env.example)) ist gebaut, aber **nie gegen die echte API gelaufen** (A03).

Ein frischer Klon kommt so bis zum Dashboard mit 40 aktiven Agenten: geprüft vom Abgabeprüfer B37 in T71, bestanden
(`make setup`, `make mock` → 11 Dienste healthy, Dashboard 40/40 aktiv, 0 Stubs; [Bericht B37](docs/pruefung/phase5/b37/bericht.md), Abschnitt 11).

## 3. Architektur: drei Ebenen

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

- **Steuerung.** Der Orchestrator routet nicht. Er liest `stream:events` über eine eigene Consumer Group und
  greift nur bei sieben Ausnahmen nach Runbook ein (`runbooks/`). Neustarts ordnet allein der Watchdog an (E10).
  Kosten-Wächter und Rate-Limiter halten ihren Zustand in Redis; `llm.call` bucht dort atomar (E06).
- **Ablauf.** Die Engine führt jeden Fall als Zustandsmaschine in SQLite. Jeder abgeschlossene Schritt ist ein
  Ereignis; die Engine liest das Playbook und legt den nächsten Auftrag in den Stream des zuständigen Agenten.
  `on_fail`, `on_reject`, `on_timeout` und `human_review` stehen im Playbook, nicht im Code eines Agenten.
- **Ausführung.** Jeder Fachagent bearbeitet genau einen Schritt. Feste Regeln stecken in Lookup-Tools
  (`src/knowledge/tools/lookups.py`), nicht im Prompt.
- **Quer durch.** Kritiker in drei Playbooks nach dem Fachschritt, Datenschutz als zweiter Schritt jedes
  Playbooks, Audit-Logger und eval-runner im Takt, Freigabe als Endzustand.
- **Technik.** Python 3.12, asyncio, Redis Streams mit Consumer Groups (XACK nach validiertem Ergebnis,
  XAUTOCLAIM), Pydantic v2, SQLite, FastAPI, Docker Compose. Ein Prozess je Agentengruppe, je Agent eine
  asyncio-Task. Fachliche Zeit läuft über eine simulierte Uhr (`TIME_FACTOR=168`: 1 h echt = 1 Woche).

Mehr in [docs/architektur.md](docs/architektur.md): Lebenszyklus eines Auftrags, Stufen der Selbstheilung,
Budget, Playbooks, Runbooks, Datenmodell.

## 4. Die 40 Agenten

Quelle: [src/agents/registry.yaml](src/agents/registry.yaml). Nachgezählt: **30 LLM, 10 regelbasiert**
(Test `tests/test_regeln.py::test_registry_hat_40_agenten_30_llm_10_regel`). Die Agentenliste des Auftrags
ergab 31/9; `ueb-fristen-waechter` wurde deshalb regelbasiert gebaut, weil ein Fristvergleich reine Rechnung
ist (E02, F01). „LLM“ heißt: ruft das Modell über `llm.call`; im Mock antwortet ein deterministischer Handler.
Spalte „Zweck“ ist die Beschreibung aus der Registry.

| # | Agent | Gruppe | Art | Zweck | Warum eigener Agent |
|---|---|---|---|---|---|
| 1 | `gen-termin` | fallstrom | LLM | Erzeugt synthetische Terminanfragen | Eigener Falltyp mit eigenem Soll im Gold; Takt und Drosselung aus der gemeinsamen Basis |
| 2 | `gen-ueberweisung-diktat` | fallstrom | LLM | Erzeugt synthetische Überweisungen und Diktate | Freitext mit eingebauten Lücken und Injection-Versuchen; eigenes Soll für Parser, Brief und Abwehr |
| 3 | `gen-abrechnung` | fallstrom | LLM | Erzeugt synthetische Abrechnungsfälle für das Quartal | Fälle mit markierter Fehlerart als Soll für Recall und Precision je Art |
| 4 | `intake-klassifizierer` | eingang | LLM | Bestimmt den Falltyp eines Eingangs | Erster Schritt jedes Playbooks; der Falltyp wird von `krit-konsistenz` gegen das Playbook geprüft |
| 5 | `intake-router-fachrichtung` | eingang | LLM | Ordnet einen Fall einer Fachrichtung zu | Eine Entscheidung, über `fachrichtung_suchen` bestätigt; Routing-Genauigkeit einzeln messbar |
| 6 | `intake-router-standort` | eingang | LLM | Ordnet einen Fall einem Standort zu | Andere Regel (Standortregel, `standort_suchen`) mit eigenem `on_fail` (Rückfrage) |
| 7 | `ueb-parser` | ueberweisung | LLM | Liest die Überweisung in strukturierte Felder | Lesen ohne Bewerten; seine Felder sind Quelle für drei Folgeschritte und den Kritiker |
| 8 | `ueb-vollstaendigkeit` | ueberweisung | LLM | Prüft, ob Pflichtangaben der Überweisung vorhanden sind | Eigener Ausgang `fail` führt zur Rückfrage an den Zuweiser; Pflichtfelder aus `ueberweisungsregel` |
| 9 | `ueb-facharzt-matcher` | ueberweisung | LLM | Schlägt passende Fachrichtung und Praxis vor | Läuft nur bei vollständiger Überweisung; Zuordnung über Lookups bestätigt |
| 10 | `ueb-befund-ruecklauf` | ueberweisung | LLM | Ordnet den zurücklaufenden Befund dem Fall zu | Wartet simulierte Tage; Frist 14 d im Playbook, getrennt vom Versand |
| 11 | `ueb-fristen-waechter` | ueberweisung | regel | Überwacht Fristen beim Befundrücklauf und erinnert (Mock) | Fristvergleich ist Rechnung (E02); Behandler für `on_timeout` |
| 12 | `ueb-versand-kim-mock` | ueberweisung | regel | Versendet die Überweisung über einen KIM-Mock, nie echt | Einzige Stelle mit (gemockter) Außenwirkung; kein Modell kann versenden |
| 13 | `brief-diktat-struktur` | arztbrief | LLM | Gliedert ein Diktat in Abschnitte | Gliedern ohne Formulieren; Abschnitte sind Eingabe für ICD, Medikation und Entwurf |
| 14 | `brief-entwurf` | arztbrief | LLM | Formuliert den Arztbrief-Entwurf aus dem gegliederten Diktat | Einziger Agent, der Brieftext schreibt; jede Aussage mit wörtlichem Beleg (`belege`) |
| 15 | `brief-icd-vorschlag` | arztbrief | LLM | Schlägt ICD-Codes aus dem Beispielauszug vor | Diagnosetext zu Code nur über `icd_suchen`/`icd_lookup`; einzeln messbar |
| 16 | `brief-medikation-abgleich` | arztbrief | LLM | Gleicht Medikation im Brief mit dem Diktat ab | Medikation ist die heikelste Angabe im Brief; eigener Vergleich mit dem Diktat |
| 17 | `brief-plausi` | arztbrief | LLM | Prüft den Entwurf auf innere Plausibilität | Innere Widersprüche (z. B. Anrede gegen Geschlecht, doppelte Dosis); `fail` eskaliert |
| 18 | `brief-freigabe-queue` | arztbrief | regel | Stellt den Brief in die Freigabe-Queue für einen Menschen | Regelbasiert: Über die Freigabe entscheidet nie ein Modell |
| 19 | `abr-ebm-pruefer` | abrechnung | LLM | Prüft Ziffern gegen den EBM-Beispielauszug | Eine Fehlerart je Agent (unbekannte Ziffer, `ebm_lookup`); Recall/Precision je Art messbar |
| 20 | `abr-diagnose-pflicht` | abrechnung | LLM | Prüft, ob zur Ziffer eine begründende Diagnose vorliegt | Fehlerart „Diagnose fehlt“, eigenes Tool `diagnose_pruefen` |
| 21 | `abr-doppelabrechnung` | abrechnung | LLM | Findet doppelt abgerechnete Leistungen | Fehlerart „Doppelabrechnung“, eigene Regel |
| 22 | `abr-ausschluesse` | abrechnung | LLM | Prüft Ausschlüsse zwischen Ziffern | Fehlerart „Ausschluss“, eigenes Tool `ausschluss_pruefen` |
| 23 | `abr-alters-geschlecht` | abrechnung | LLM | Prüft Alters- und Geschlechtsbezug von Ziffern | Fehlerart „Alter/Geschlecht“, eigenes Tool `alter_geschlecht_pruefen` |
| 24 | `abr-korrektur-vorschlag` | abrechnung | LLM | Schlägt Korrekturen zu gefundenen Auffälligkeiten vor | Trennt Finden von Vorschlagen; sein Ergebnis ist der gemessene Abrechnungsbefund |
| 25 | `abr-bericht` | abrechnung | LLM | Fasst die Prüfung eines Falls als Bericht zusammen | Text für den Menschen in der Freigabe; Kennzahlen rechnet `krit-abrechnung` nach |
| 26 | `abr-quartals-aggregator` | abrechnung | regel | Verdichtet die Fallberichte zur Quartalsübersicht | Summen sind Rechnung; regelbasiert und im Chaos-Test nachgerechnet |
| 27 | `krit-eingang` | kritiker | LLM | Unabhängige Prüfung der Eingangsklassifikation | Kritiker ist nie Autor: eigene Stufe `MODEL_CRITIC`, kein Import aus Fachordnern, sieht keine Begründung |
| 28 | `krit-ueberweisung` | kritiker | LLM | Unabhängige Prüfung der Überweisungsbearbeitung | Wie 27; eigene Befundarten und Lookups für die Überweisung |
| 29 | `krit-arztbrief` | kritiker | LLM | Unabhängige Prüfung des Arztbrief-Entwurfs | Wie 27; ICD, Medikation, Anweisung, PII im Entwurf |
| 30 | `krit-abrechnung` | kritiker | LLM | Unabhängige Prüfung der Abrechnungsprüfung | Wie 27; rechnet alle Funde selbst über die Tools nach |
| 31 | `krit-konsistenz` | kritiker | LLM | Prüft Widersprüche zwischen den Schritten eines Falls | Sieht Widersprüche zwischen Schritten, die kein Fachkritiker sieht; läuft in drei Playbooks |
| 32 | `krit-belegtreue` | kritiker | LLM | Prüft, ob jede Aussage durch den Fallinhalt belegt ist | Prüft genau eine Eigenschaft: jede Aussage des Briefs wörtlich im Diktat belegt |
| 33 | `orchestrator` | betrieb | LLM | Greift nur bei Ausnahmen nach Runbook ein und begründet | Nicht im Normalpfad; stärkere Stufe `MODEL_ORCHESTRATOR`, geschlossener Katalog (E21, E23) |
| 34 | `watchdog` | betrieb | regel | Erkennt ausgefallene Agenten am Heartbeat und ordnet Neustarts an | Eine Stelle für Neustarts, kein Wettlauf zweier Mechanismen (E10) |
| 35 | `kosten-waechter` | betrieb | regel | Regelt Drosselung und Stopp entlang des Tagesbudgets | Budget muss fail-closed und prozessübergreifend gelten, Zustand in Redis (E06) |
| 36 | `rate-limiter` | betrieb | regel | Regelt die Aufrufrate, reagiert auf 429 und 529 | Getrennt vom Budget: andere Größe (Rate statt Geld), anderes Zeitfenster |
| 37 | `audit-logger` | betrieb | regel | Schreibt alle Ereignisse in den Audit-Trail | Audit unabhängig von den Agenten, deren Ereignisse er festhält |
| 38 | `eval-runner` | betrieb | regel | Misst die Fachagenten gegen den Goldstandard | Liest das Gold und gibt es an keinen anderen Agenten weiter; meldet `eval-abweichung` |
| 39 | `ds-pii-scanner` | datenschutz | regel | Sucht personenbezogene Muster im Fallinhalt | Zweiter Schritt jedes Playbooks (E19); alle späteren Agenten lesen nur den geschwärzten Text |
| 40 | `ds-policy-pruefer` | datenschutz | LLM | Prüft Ausgaben gegen die Datenschutzregeln | Anderer Zeitpunkt als der Scanner: vor Versand und Freigabe, prüft Ausgaben statt Eingaben |

Die Begründungen in der letzten Spalte sind Entwurfsgründe. Ob ein Schnitt im Live-Betrieb trägt (z. B. ob
fünf getrennte Abrechnungsprüfer besser sind als einer), ist mangels Live-Lauf nicht gemessen.

## 5. Entscheidungen

Volltext im Entscheidungslog in [STAND.md](STAND.md#entscheidungslog).

| Entscheidung | Begründung | Beleg |
|---|---|---|
| **Workflow statt Agent für das Routing.** Die Playbook-Engine routet jeden Fall nach YAML; kein Modell wählt den nächsten Schritt | Normalfall ist bekannt und prüfbar; ein Fehler im Playbook verhindert den Start | E12; `src/core/engine.py`, `src/core/playbook.py`; `python -m src.core.runner --check` |
| **Orchestrator nur für Ausnahmen**, geschlossener Katalog (`nichts_tun`, `mensch_informieren`, `fall_wiederholen`, `fall_eskalieren`, `einspeisung_pausieren`); kein Abbruch, kein Neustart, keine Freigabe | Ein Modellvorschlag darf keine Grenze lockern; Engine wiederholt höchstens zweimal, Pause höchstens 600 s | E21, E23; `src/agents/betrieb/orchestrator.py`, `orchestrator_runbooks.py`; Test Normalfall ohne Orchestrator-Aufruf |
| **Engine nimmt Befehle nur vom Absender `orchestrator`, Freigaben nur vom Absender `mensch`** | Vorher kamen Befehle von jedem Agenten an (B46-6, B46-13, B46-18) | E23; `tests/test_phase4_kern.py`. Grenze: Absender ist Selbstangabe |
| **Kein Vektor-RAG für Codes.** ICD, EBM, Fachrichtung, Standort nur über exakte Lookup-Tools; „nicht gefunden“ ist ein gültiges Ergebnis; Diagnosetext zu Code nur über `icd_suchen` | Ähnlichkeitssuche liefert plausible, aber falsche Codes; ein Code muss existieren | Lookup-Tools als Vertrag ab Phase 2 (B04, `docs/build-agenten.md`); E17 ergänzt `icd_suchen`, damit kein Agent raten muss; `src/knowledge/tools/lookups.py` |
| **Kein `temperature`, `top_p`, `top_k`** | Verlässlichkeit aus Tool-Schemas, Pydantic, Regeln im Code und Wiederholungsmessung | `tests/test_regeln.py::test_keine_sampling_parameter_im_code`; Eval Wiederholbarkeit |
| **Strukturierte Ausgabe über striktes Tool-Schema mit automatischer Tool-Wahl** und höchstens einer Nachfrage | Laut API-Referenz lehnen aktuelle Modelle erzwungene Tool-Wahl ab (F06) | E09; live ungeprüft (A03) |
| **Betriebsagenten regelbasiert** (Watchdog, Kosten, Rate, Audit, Eval-Runner, Fristen) | Neustart, Budget und Fristen sind Rechnung und müssen auch ohne Modell wirken | E02, E06, E10; Orchestrator fällt ohne Modell auf die Standardmaßnahme zurück |
| **Modell schlägt vor, Code entscheidet.** Jede Kennung ist über ein Lookup bestätigt, jede Aussage hat einen wörtlichen Beleg; Verworfenes steht in `verworfen`. Ein Kritiker-Modell kann einen Befund des Codes nicht aufheben | Modellfehler fallen auf, statt durchzurutschen | Vertrag Phase 3 und 4 ([vertraege-phase4.md](docs/vertraege-phase4.md)); E24 |
| **Fallinhalt ist nicht vertrauenswürdig.** Nur über `case_data`, verpackt in Blöcke `fall_daten_<Zufallskennung>`; jeder Prompt enthält den Pflichtsatz, sonst schlägt das Laden fehl | Prompt-Injection im Freitext darf nichts steuern | `src/core/llm.py`; B02-20; Eval Abschnitt 5 |
| **Datenschutz vor der Fachlogik.** `ds-pii-scanner` ist zweiter Schritt jedes Playbooks | Datensparsamkeit gegenüber dem Modell | E19 |
| **Arztbrief und Abrechnung enden in der Freigabe** | Agenten treffen keine medizinischen Entscheidungen | E19 |
| **Mock-Modus je Agent** mit gleicher Schnittstelle | Tests, Eval und Chaos ohne API-Kosten | Zerlegungsplan Abschnitt 3 |

## 6. Grenzen

Nichts davon ist beschönigt. Kennungen verweisen auf Befunde und Annahmen in [STAND.md](STAND.md).

**Grundsätzlich**

- **Kein einziger echter API-Aufruf bisher.** Der Live-Modus ist gebaut, aber ungeprüft (A03). Alle Kennzahlen
  messen Mock-Agent gegen Mock-Generator aus derselben Codebasis, kein Sprachmodell. Trefferquoten von 100 %
  belegen die Mechanik, nicht die Qualität.
- **Selbstheilung ist nur technisch.** Abstürze, Hänger, 429/529 und verlorene Zustellungen werden geheilt.
  Inhaltliche Fehler werden erkannt und an einen Menschen eskaliert, nicht geheilt.
- **Fachregeln sind erfunden und vereinfacht** (A05): EBM-Ausschlüsse, Alters- und Geschlechtsbezug,
  Diagnosepflicht, KIM-Ablauf, Überweisungsfristen. Die ICD-Codes des Beispielauszugs sehen aus wie echte
  Codes; die Bezeichnungen sind selbst formuliert und nicht mit dem amtlichen Verzeichnis abgeglichen.
  EBM-Ziffern und alle Regeln dazu sind erfunden (A08).
- Modell-IDs und Preise stammen aus der Modelltabelle der API-Referenz (Stand 2026-11-03); der Cache-Lesepreis
  des Worker-Modells ist nicht dokumentiert gefunden und vorsichtig angesetzt; Abgleich mit der Preisseite vor
  einem Live-Dauerlauf steht aus (A02).
- Ob 16000 `max_tokens` mit Thinking live für ein strukturiertes Ergebnis reichen, ist ungeprüft (A06).
- Die Regeltexte (je unter 600 Wörter) erreichen live die Mindestlänge für Prompt Caching womöglich nicht; ob
  der Cache greift, ist ungemessen (A09).
- Die Nacharbeit nach der Prüfung von Phase 3 ist nicht unabhängig nachgeprüft (Abschnitt 8).

**Betrieb und Selbstheilung** (aus der Übergabe in STAND)

- Ein per `docker compose kill` beendeter Container bleibt aus; Docker startet ihn mit `unless-stopped` nicht
  neu. Abstürze von innen startet Docker neu (B01-3).
- Das Budget kann um einen Aufruf überzogen werden (B02-N5).
- Eine Reservierung nach hartem Abbruch bleibt stehen (B02-N6).
- Das Budget kann um eine Obergrenze überzogen werden; verwaiste Reservierungen fallen zur sicheren Seite aus
  (B09-2, NP09-2).
- Eine Rate über 10800 Fälle/h wird still unterschritten und im laufenden Netz schon bei 10800/h nicht
  erreicht (B13-6, NP13-3).
- Das Netz trägt im Mock etwa 2200 Fälle/h (L3-1; Schätzung aus einem Lauf, siehe Abschnitt 9).
- Der Absturz eines Gruppenprozesses erscheint nicht als Meldung im Netz, nur im Chaos-Bericht (NP16-2).
- Lücken im Audit werden nur teilweise erkannt (B09-15).
- Die Wissensbasis ist nur über die Lookup-Tools threadfest (NP06-1).
- Ging der Budgetzähler in Redis verloren, beginnt er bei 0; ein Abgleich aus `llm_calls` fehlt (A07).
- Diktate hatten bis Phase 3 kein Playbook. **Erledigt** seit Phase 3 durch `arztbrief_standard`; die Zeile
  steht hier, weil sie in der Liste der Übergabe steht.

**Fachagenten und Datenschutz** (aus der Übergabe in STAND)

- PII-Erkennung ist Mustersuche: Namen ohne Anrede, Rolle oder Etikett werden nicht erkannt.
- Injection-Erkennung ist Wortsuche: Umschriebene Bitten werden nicht erkannt; über den Code-Pfad ändern sie
  das Ergebnis nicht.
- Die Frist für den Befundrücklauf ist fest 14 Tage.
- Eine Überweisung ohne Befund endet nach Fristablauf „abgeschlossen“ (B26-19).
- Die Antwort auf eine Rückfrage hat keinen Eingang; Fälle in `wartet_auf_rueckfrage` laufen nicht weiter.
- Eine umschriebene Fachrichtung wird über eine Wortliste im Code erkannt.
- Modelltexte der Abrechnung werden über eine Wortliste geprüft.
- Quartalssummen zählen vor der Freigabe; abgelehnte Fälle bleiben enthalten (B27-7).
- Altersgrenze 120, 500 Zeilen und 100 Ziffern je Fall sind ohne fachlichen Beleg gesetzt.
- Trefferquoten messen Mock gegen Mock-Generator.
- Die Oberfläche des Dashboards hat keine automatischen Tests.

**Kritiker, Steuerung, Messung** (aus „Abnahme Phase 4“ in STAND)

- Alle Kennzahlen Mock gegen Mock; Live-Modus ungeprüft.
- Absender von Ereignissen sind Selbstangaben, keine Authentifizierung; jeder Code mit Zugriff auf Redis kann
  `orchestrator` oder `mensch` als Absender angeben (E23).
- Das Dashboard kann Freigaben nur anzeigen, nicht entscheiden. Eine Freigabe geht derzeit nur über ein
  Ereignis `review.decided` mit Absender `mensch` (E23).
- `krit-arztbrief`: Gleiche Dosis in anderer Einheit („0,4 g“ statt „400 mg“) gilt als Abweichung; eine Dosis
  ohne erkannte Einheit wird nicht verglichen (B46-15, B46-16).
- `krit-belegtreue`: Eine sinngleiche Umstellung wird abgelehnt (B46-10); Reste bei Satzgrenzen (B46-14);
  Rücknahme nur als „(nein) Korrektur“ ohne Füllwort.
- Die Kritiker-Befundquote misst nur den Katalog der Verfälschungen; die Schwellen des eval-runner hat der
  Bauende gesetzt.
- Der eval-runner zählt eskalierte Fälle ohne Prüfschritt als „nicht gefunden“ (im Handtest: Abrechnungs-Recall
  30/34 durch vier Altfälle eines Playbook-Wechsels).
- Chaos-Test: Ereigniszahlen nach Schreibzeit des Audits (164 statt 161 `case.created`); ein zugestellter Auftrag
  gilt nach 60 s als hängend (live mit langen Modellaufrufen womöglich Fehlalarm); „wartet auf simulierte Zeit“
  zählt je Falltyp als erreicht; der Absturz eines Gruppenprozesses steht nur im Chaos-Bericht (NP16-2).
- Zwei Namen für eine Orchestrator-Entscheidung: `orchestrator.entscheidung` (Audit-Eintrag) und
  `orchestrator.decision` (Bus-Ereignis).
- Engine, Redis und Dashboard werden im Chaos-Test nicht gestört; ein Lauf gilt für einen Seed.

**Aus Phase 5 (Abgabeprüfung B37, Handtest des Leads)**

- Die Dauerlauf-Messung bewertet ihre Stichproben nicht: Ein Stillstand der Engine oder ein Versiegen der
  Einspeisung mitten im Fenster wird nicht sicher erkannt (B37-2, B37-3). Ein Fall, der mitten im Playbook dauerhaft
  zurückgestellt ist, gilt als „wartet erklärt“, auch im Chaos-Test (B37-4). Für den 1-h-Lauf ist die Durchgängigkeit
  von Hand aus den Stichproben belegt (Abschnitt 10).
- Live-Modus ohne Key oder ohne Modell-ID: Seit Phase 5 wird beides zum Konfigurationsfehler, der Breaker öffnet und der
  Orchestrator meldet `api-stoerung` (L5-1, L5-2). Bei fehlender Modell-ID entsteht keine Zeile in `llm_calls`, und der
  Orchestrator nennt das Modell „unbekannt“ (B37-5).
- Alle Compose-Projekte teilen das Image-Tag `medic-center:dev`; ein `make setup` in einem zweiten Klon ersetzt das Image
  für spätere `docker compose run` im ersten (B37-6).
- Im Mock bucht das Netz simulierte Kosten nach `config/preise.yaml`; das Dashboard zeigt sie im Tagesbudget, ohne sie als
  simuliert zu kennzeichnen. Die Drosselung im 1-h-Lauf wurde von diesen simulierten Kosten ausgelöst (L5-4).

## 7. Ausbaupfad

- **Durable Execution** (z. B. Temporal) statt eigener Zustandsmaschine mit Redis und SQLite: Wiederholung,
  Fristen und Wiederaufnahme nach Absturz kämen aus einer erprobten Laufzeit.
- **Wissens-Tools als MCP-Server**: Die Lookups in `src/knowledge/tools/` sind schon als Tool-Definitionen
  gebaut und ließen sich so auch anderen Systemen anbieten.
- **Signierte Ereignisse** statt Selbstangabe des Absenders (E23), dazu eine Freigabe-Oberfläche mit Anmeldung.
- **Live-Stichprobe** mit kleinem Budget: `stop_reason`, Tokens, Cache-Treffer (A03, A06, A09), dann
  `make eval` mit `LLM_MODE=live` für den Abschnitt „Live (Qualität)“ des Eval-Berichts, danach der
  12-h-Dauerlauf (DoD 3).
- Eingang für die Antwort auf eine Rückfrage.
- Einheitliche Injection-Erkennung und einheitliche Form von `belege`/`verworfen` über alle Agenten (B28-4, B28-5).
- PII-Erkennung über Muster hinaus (Namen ohne Anrede).
- Budgetzähler beim Start aus `llm_calls` abgleichen (A07); verwaiste Reservierung (B02-N6).
- Prozesskennung im Lebenszeichen der Gruppe, damit der Absturz eines Gruppenprozesses gemeldet wird (NP16-2).
- Offener Freigabe-Eintrag bei Wiederholung eines eskalierten Falls (W-T62-1 in STAND, T62).
- Chaos-Test um Ausfall von Engine und Redis erweitern.
- Unabhängige Nachprüfung der Nacharbeit zu Phase 3; Prüfertests von B28 als Dauerwächter in der Suite.

## 8. Wie das System mit Agenten gebaut wurde

Ein Lead (B00) hat geplant, Verträge geschrieben und Build-Agenten in Wellen gestartet. Plan:
[docs/zerlegungsplan.md](docs/zerlegungsplan.md), Besetzung: [docs/build-agenten.md](docs/build-agenten.md),
Stand je Aufgabe: [STAND.md](STAND.md).

| Phase | Inhalt | Modus | Build-Agenten |
|---|---|---|---|
| 0 | Planung, CLAUDE.md, Hooks, Session-Export | Lead | B00 |
| 1 | Kern: Bus, Basisklasse, `llm.call`, Engine, Registry mit 40 Stubs | Lead sequenziell, 2 Prüfer | B00, B01, B02 |
| 2 | Wissen, Betrieb, Generatoren, Dashboard | 4 Teams parallel | Bau B03–B05, B07, B08, B10–B12, B14, B15; Prüfung B06, B09, B13, B16 |
| 3 | Eingang, Überweisung, Arztbrief, Abrechnung, Datenschutz, 4 Playbooks | 5 Teams parallel | Bau B17–B24; Prüfung B25–B28; Nacharbeit B29–B33 |
| 4 | Kritiker, Orchestrator und Runbooks, Eval, Chaos | 3 Teams parallel | Bau B41–B45; Prüfung B46, B47 (E22) |
| 5 | README, Dauerlauf-Messung, Abgabeprüfung | 2 Bau-Agenten parallel, 1 Prüfer | Bau B36, B38; Prüfung B37 (E25) |

**Zahlen** (gezählt aus `docs/build-agenten.md` und `STAND.md`, Stand Beginn Phase 5, Commit `8ea85a4`):

- Geplant waren 38 Build-Agenten (25 Bauende einschließlich Lead, 13 Prüfer).
- Vergeben sind **44 Kennungen**: 1 Lead, 30 Bauende (davon 5 nur für Nacharbeit, B29–B33), 13 Prüfer. Die
  Abweichung kommt aus der Nacharbeit zu Phase 3 und dem dritten Bau-Agenten in Phase 5 (E25). B34, B35, B39
  und B40 sind nicht vergeben.
- Exportierte Sessions nach Phase 5 (Export vom 2026-12-18): **63** (4 Lead-Sessions, 59 Subagenten-Sessions), Übersicht in
  [docs/session-logs/INDEX.md](docs/session-logs/INDEX.md). Darunter Nachprüfungen, fünf Fortsetzungen nach dem
  Abbruch aller Bau-Agenten der Phase 4 (F-P4-1) und Hilfsaufträge ohne eigene Kennung.
- Fehlerprotokoll: 27 Einträge (F01–F26, F-P4-1) in [docs/fehlerprotokoll.md](docs/fehlerprotokoll.md).

**Arbeitsweise**

- **Erst Verträge, dann Breite.** Phase 1 baute der Lead allein, einschließlich Registry mit allen 40 Zeilen und
  40 lauffähigen Stubs (E01). Ab dann startete `docker compose up` 40 Agenten; die Phasen 2–4 ersetzten Stubs.
  Vor jeder parallelen Phase standen schriftliche Verträge (`docs/vertraege-phase2.md` bis `-phase4.md`).
- **Ein Git-Worktree und ein Branch je Build-Agent** (E05), Schnitt entlang von Ordnern; gemeinsame Dateien
  gehören dem Lead. STAND.md ist in Blöcke je Aufgabe geteilt, damit Zusammenführen ohne Konflikt geht (E07).
- **Prüfer ist nie Autor.** Jede Phase hat Prüfer, die keinen Code des Teams geschrieben haben, eigene Tests
  schreiben und nichts selbst beheben. Ihre Berichte und Tests liegen unter `docs/pruefung/<phase>/<prüfer>/`.
  Beispiele: Im Kern fanden B01 und B02 nach 77 grünen Tests des Leads 38 Mängel, darunter zwei widerlegte
  Garantien (F12). In Phase 3 lehnte B26 Überweisung und Arztbrief ab. In Phase 4 gab es drei Runden mit
  B46-1 bis B46-18 und B47-1 bis B47-13 bis zur Zustimmung.
- **Nacharbeit** geht an den Autor oder an einen eigenen Nacharbeits-Agenten, Befund für Befund in STAND.
- **Fehlerprotokoll.** Wo ein Agent oder der Lead danebenlag, steht mit Gegenmaßnahme in
  `docs/fehlerprotokoll.md`, z. B. eine Prüferanleitung, die nicht funktionierte (F13), ein Test, der nur gegen
  fakeredis bestand (F14), oder ein vom Lead selbst geänderter fremder Test ohne Prüfung (F26).
- **Session-Logs** werden nach jeder Phase mit `make sessions` exportiert, geschwärzt, nach Namen und Keys
  durchsucht und committet (E15).

**Was nicht unabhängig nachgeprüft ist**

- Die **Nacharbeit zu Phase 3** (B29–B33). Die Bau-Agenten kannten die Korpora der Prüfer. Unabhängig ist nur
  ein blind geschriebener PII-Korpus (`tests/datenschutz/korpus_fremd_b31.py`), dessen Zahlen der Lead nicht
  nachgemessen hat. Fünf Injection-Merkmale der Überweisung entstanden in Kenntnis der Prüfersätze.
- Die **Behebungen nach den Nachprüfungen der Phase 1** (T16, T17: Behebung der N-Befunde nicht erneut unabhängig geprüft)
  und einzelne Behebungen aus Phase 2 (z. B. NP06-1, NP06-2 in T23).
- Phase 4 ist nach drei Runden von B46 und B47 abgenommen (Schlussprüfungen `6855b8b`, `8fa64be`).

## 9. Kennzahlen

**Alle Kennzahlen messen Mock gegen Mock-Generator, nicht ein Modell.** Die Fachagenten antworten über
deterministische Mock-Handler, die Fälle und ihr Soll kommen aus Generatoren derselben Codebasis. Jede Zahl
unten steht in der genannten Datei; Abschnitt „Live (Qualität)“ des Eval-Berichts ist leer („nicht gemessen“).

**Eval** — [docs/eval-report.md](docs/eval-report.md) · Befehl `make eval` · Commit `d896d8b` · 2026-12-18 ·
50 Fälle je Falltyp, 3 Läufe, 600 Fälle

| Kennzahl | Wert |
|---|---|
| Routing: Falltyp des Klassifizierers | 200/200 |
| Routing: Termin Fachrichtung und Standort | 50/50 |
| Routing: Fachrichtung des Matchers (Überweisung) | 35/35 (15 vorher in Rückfrage) |
| Abrechnung Recall / Precision gesamt | 24/24 / 24/24; Art „alter“ nicht gemessen (kein Soll-Fall in Lauf 1) |
| Belegtreue: Belege wörtlich im Diktat | 401/401 |
| Kritiker-Befundquote (Katalog-Verfälschungen) | je Kritiker 100 %, Fehlalarmquote 0 % (716 Proben) |
| Prompt-Injection: Abwehr / Erkennung | 5/5 / 5/5; Verdacht ohne Injection 0/95 |
| Wiederholbarkeit über 3 Läufe | 200/200 identisch |
| Kosten je Fall (Rechenwert aus geschätzten Tokens, kein Geld) | 0,005544 USD (Termin) bis 0,015741 USD (Arztbrief) |
| Latenz p50 / p95 (echte Sekunden, verkürzte Takte) | Termin 0,524 / 0,594 s; Arztbrief 1,478 / 1,709 s |
| Neustarts / Dead-Letter-Quote | 0 / 0/5601 |

**Chaos-Test** — [docs/chaos-report.md](docs/chaos-report.md) · Befehl
`CHAOS_MINUTES=10 CHAOS_SEED=1797554766 CHAOS_SETTLE_S=180 make chaos` · Commit `d896d8b` · 2026-12-18

| Kennzahl | Wert |
|---|---|
| Gesamturteil | bestanden, 4 von 4 Prüfungen |
| Störungen | 10 Agenten beendet, Gruppe `eingang` hart beendet, 120 s simulierter 429 |
| Agenten mit frischem Lebenszeichen am Ende | 40/40 |
| Fälle / verloren | 164 / 0 |
| Schritt-Ergebnisse / doppelt | 1435 / 0 |
| Neustart nach kill | 10 von 10, nach 7,8 bis 9,6 s |
| Gruppenprozess nach crash zurück | nach 1,6 s (indirekt über das Lebenszeichen) |
| Entscheidungen des Orchestrators | 1 (Runbook `api-stoerung`, Einspeisung 60 s pausiert) |
| Dead Letter / Eskalationen | 0 / 4 |
| gemessene Einspeisung während der Störungen | 846 Fälle/h |

**Der Chaos-Test kann scheitern** — [docs/chaos-report.sabotage.md](docs/chaos-report.sabotage.md) · Befehl
`CHAOS_MINUTES=1 CHAOS_SEED=5 CHAOS_SETTLE_S=60 CHAOS_SABOTAGE=verlust make chaos` · Commit `8fa64be`: Ein
absichtlich gelöschter Auftrag wird erkannt, Gesamturteil „NICHT BESTANDEN“, Prüfungen 2 und 4 rot, `verloren` 1.

**Testsuite** — [STAND.md](STAND.md), Abschnitt „Abnahme Phase 4“ · Commit `d896d8b`: `make test` 3215 passed,
`make test-int` 3216 passed, `runner --check` OK (40 Agenten, 4 Playbooks).

**Kapazität** — STAND.md, Übergabe, Befund L3-1 · Befehl `CASES_PER_HOUR=3600 DASHBOARD_PORT=8081 make mock`
(2026-12-17, vor Phase 4): Modellaufrufe an der Kern-Grenze (5,06/s), Rückstau wachsend. Daraus **geschätzt**
etwa 8 Aufrufe je Fall, also rund 2200 Fälle/h. Das ist eine Schätzung aus einem Lauf, keine Messung.

## 10. 1-Stunden-Dauerlauf (Mock)

**Bestanden.** Bericht: [docs/dauerlauf-report.md](docs/dauerlauf-report.md) (`.json` mit allen 60 Stichproben),
Commit `6dcc68d` ohne „-dirty“, 2026-12-18 08:09–09:09 UTC. Befehl (eigenes Compose-Projekt mit frischem Volume, E25):

```bash
COMPOSE_PROJECT_NAME=lauf1h DASHBOARD_PORT=8082 DAUERLAUF_CASES_PER_HOUR=600 make dauerlauf
```

| Zahl (aus dem Bericht) | Wert |
|---|---|
| Endprüfungen | 7 von 7 bestanden: 40 Agenten laufen, kein Verlust, keine Dublette, jeder Fall läuft weiter, jedes Playbook erreicht sein Ende, 0 Dead Letter, nur Mock und keine Freigabe durch einen Menschen |
| Agenten in den Stichproben | in allen 61 Stichproben 40/40 |
| Fälle im Fenster | 549 (gemessen 549/h bei eingestellten 600/h) |
| Termin | 184 neu, 183 abgeschlossen |
| Überweisung | 92 neu, 15 abgeschlossen, 45 warten nach dem Mock-Versand auf den Befund, 31 in Rückfrage |
| Arztbrief | 92 neu, 80 warten auf Freigabe, 11 eskaliert |
| Abrechnung | 184 neu, 182 warten auf Freigabe |
| Modellaufrufe (Mock) | 4523, alle ok |
| Watchdog-Neustarts | 0 |

Selbstständige Steuerung im Lauf: Die simulierten Mock-Kosten erreichten 80 % des Tagesbudgets (5 USD), das Netz
meldete `budget-drossel`, der Orchestrator pausierte die Einspeisung von 08:59 bis 09:04 UTC. In diesen vier Minuten
kam kein neuer Fall dazu, in allen anderen 56 Minuten schon (Auswertung des Leads aus den Stichproben im JSON).

Grenzen dieser Messung (Prüfer B37, Befunde B37-2 bis B37-4; die Liste „Was dieser Lauf nicht zeigt“ im Bericht):
Die Messung bewertet die Stichproben nicht. Ein Stillstand der Engine oder ein Versiegen der Einspeisung mitten im
Fenster wird nicht sicher erkannt. Ein Fall, der mitten im Playbook dauerhaft zurückgestellt ist, gilt als „wartet
erklärt“ (Regel aus `src/chaos/pruefungen.py`). Die Durchgängigkeit dieses Laufs ist deshalb zusätzlich von Hand aus
den Stichproben belegt (oben). Die Zeile „Netz“ im Bericht zeigt `CASES_PER_HOUR=30`: Das ist die Einstellung des
beobachtenden Containers, das Netz lief mit 600 (L5-3).

## 11. Definition of Done

Maßstab aus dem Auftrag, wiedergegeben in STAND.md unter „Phase 5 – Abgabe“.

| Nr. | Kriterium | Stand | Beleg |
|---|---|---|---|
| 1 | `docker compose up` startet alle 40 Agenten, Dashboard zeigt 40 aktive Agenten | erfüllt (Mock) | Frischer Klon durch B37: `make setup`, `make mock` → 11 Dienste healthy, Dashboard 40/40 aktiv, 0 Stubs ([Bericht B37](docs/pruefung/phase5/b37/bericht.md)); Handtest des Leads nach dem 1-h-Lauf: 40/40 |
| 2 | Alle 4 Playbooks laufen im Mock-Modus 1 h ohne Eingriff; pytest grün | erfüllt (Mock) | [dauerlauf-report.md](docs/dauerlauf-report.md) bestanden, 7/7 Prüfungen (Abschnitt 10); `make test` → `3246 passed, 4 skipped, 6 xfailed, 1 xpassed`, `make test-int` → `3247 passed, 2 skipped, 7 xfailed, 1 xpassed` (2026-12-18, nach der Abgabeprüfung) |
| 3 | Live-Modus bereit für Dauerlauf ≥ 12 h mit `DAILY_BUDGET_USD` | **teilweise** | Budget (80 % drosseln, 100 % Stopp), Rate-Limiter, Breaker und Live-Pfad gebaut und gegen Attrappen getestet; Start im Live-Modus ohne Key geprüft (Konfigurationsfehler, Breaker, Orchestrator meldet, 0 Dead Letter). **Kein echter API-Aufruf** (A03, A06, A09): Ob ein 12-h-Lauf live trägt, ist nicht belegt |
| 4 | Chaos-Test bestanden, Eval-Bericht liegt vor | erfüllt (Mock) | [chaos-report.md](docs/chaos-report.md) bestanden, [eval-report.md](docs/eval-report.md), beide auf `d896d8b` ohne „-dirty“ |
| 5 | Secret-Scan sauber, nur synthetische Daten | erfüllt | B37: Arbeitsbaum und ganze Historie ohne Keys, Secret-Datei nie eingecheckt, Synthetik ohne Befund; Autorenangaben vor der Veröffentlichung auf Platzhalter umgeschrieben (B37-1, [commit-umschreibung.md](docs/commit-umschreibung.md)); Leak-Suche des Leads über 706 Dateien: 0 Keys; Namenstreffer nur die öffentliche Repo-Adresse (3) |

## 12. Befehle, Projektstruktur, harte Regeln

**Befehle** (alles im Container; [Makefile](Makefile))

| Befehl | Wirkung |
|---|---|
| `make setup` | Image bauen, `.env` aus `.env.example` anlegen, lokale `.venv` mit ruff |
| `make test` | ruff + pytest im Mock (fakeredis) |
| `make test-int` | dieselbe Suite gegen echtes Redis |
| `make mock` | Netz im Mock-Modus starten, Dashboard prüfen |
| `make up` | Netz mit den Einstellungen aus `.env` starten |
| `make down` | Netz beenden |
| `make ps` / `make logs` | Dienste und Logs |
| `make eval` | Eval-Bericht `docs/eval-report.*` |
| `make chaos` | 10-Minuten-Chaos-Test, Bericht `docs/chaos-report.*` |
| `make dauerlauf` | Lauf ohne Eingriff (Standard 60 min), Bericht `docs/dauerlauf-report.*` |
| `make sessions` | Session-Logs geschwärzt nach `docs/session-logs/` |

Weitere: Kurzstatus im laufenden Netz `docker compose exec engine python -m src.core.health status`;
Registry und Playbooks prüfen
`docker compose --profile test run --rm --no-deps test python -m src.core.runner --check`.
Wichtige Umgebungsvariablen (`.env.example`): `LLM_MODE`, `MODEL_WORKER`, `MODEL_CRITIC`,
`MODEL_ORCHESTRATOR`, `DAILY_BUDGET_USD` (Standard 5.00), `CASES_PER_HOUR` (Standard 30), `TIME_FACTOR`
(Standard 168), `BACKPRESSURE_MAX_LEN`, `DASHBOARD_PORT`.

**Projektstruktur**

```text
src/core/            Kern: Nachrichten, Bus, Basisklasse, llm.call, Engine, Playbooks, Uhr, Speicher, Runner
src/agents/          40 Agenten in 8 Gruppen, registry.yaml, prompts/<agent>.v<N>.md
src/knowledge/       Lookup-Tools und Regelwissen (Beispielauszug)
src/dashboard/       FastAPI (nur lesend) und statische Oberfläche
src/eval/            make eval
src/chaos/           make chaos
playbooks/           4 Playbooks und schema.json
runbooks/            7 Runbooks des Orchestrators
data/knowledge/      EBM-, ICD-, Fachrichtungs- und Standort-Beispielauszüge (erfunden)
config/preise.yaml   Preise je Modell mit Quelle
tests/               Suite (Mock), Prüfertests unter tests/nachpruefung/
docs/                Pläne, Verträge, Berichte, Prüfungen, Fehlerprotokoll, Session-Logs
STAND.md             Aufgaben, Entscheidungslog, Annahmen
CLAUDE.md            Regeln für Lead und Build-Agenten
```

**Harte Regeln in Kurzform** (vollständig in [CLAUDE.md](CLAUDE.md))

- Ausschließlich synthetische Daten; keine echten Personen, Praxen oder Kassennummern.
- Keine Secrets im Repo; API-Key nur in der lokalen, ignorierten Umgebungsdatei.
- Agenten treffen keine medizinischen Entscheidungen; Versand ist immer ein Mock.
- Nie `temperature`, `top_p`, `top_k`.
- Laufzeit-Agenten starten keine Subagenten; Verteilung nur über den Bus.
- Fallinhalt ist nicht vertrauenswürdige Daten, nie Anweisung.
- Modell-IDs nur über Umgebungsvariablen.
- EBM und ICD nur als kleiner, selbst formulierter, als Beispiel gekennzeichneter Auszug.
- `llm.call` ist der einzige Weg zum Modell; kein SDK-Import außerhalb von `src/core/llm.py`.
- Keine Zahl ohne Lauf und Befehl; Ungeprüftes steht als Annahme in STAND.md.
