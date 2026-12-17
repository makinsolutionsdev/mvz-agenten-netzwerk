# Zerlegungsplan

Stand: 2026-12-17 · Autor: Lead (B00) · Status: **Entwurf, wartet auf Freigabe**

Dieses Dokument erklärt, wie die Arbeit am Agenten-Netzwerk zerlegt wird und warum.
Aufgabenstatus steht in [STAND.md](../STAND.md), die Besetzung in [build-agenten.md](build-agenten.md).

## 1. Leitgedanke

Parallel arbeiten kann man nur an Dingen, die sich nicht berühren. Deshalb gilt:

1. **Erst die Verträge, dann die Breite.** Phase 1 baut der Lead allein und sequenziell. Dort
   entstehen alle Schnittstellen, an die sich später 35 Build-Agenten halten: Nachrichtenmodelle,
   Bus, Agenten-Basisklasse, `llm.call`, Uhr, Playbook-Schema, Registry-Schema. Ein Fehler hier
   kostet später in jedem Team; darum kein Parallelisieren vor dem ersten Ende-zu-Ende-Fall.
2. **Schnitt entlang von Ordnern, nicht entlang von Themen.** Jeder Build-Agent besitzt Ordner.
   Zwei Agenten schreiben nie in dieselbe Datei. Gemeinsame Dateien gehören dem Lead.
3. **Wer baut, prüft nicht.** Jedes Team hat einen Prüfer, der keinen Code des Teams geschrieben hat.
   Der Prüfer bekommt den Code und das Akzeptanzkriterium, nicht die Selbsteinschätzung des Autors.
4. **Nach jeder Phase läuft etwas.** Jede Phase endet mit einem vorführbaren Zustand, nicht mit
   halbfertigen Teilen.

## 2. Was der Lead vorab festlegt (Phase 1)

Damit Phase 2–4 ohne Rückfragen parallel laufen, legt Phase 1 fest:

| Vertrag | Ort | Warum vorab |
|---|---|---|
| Nachrichten (`schema_version`, `case_id`, `step`, `trace_id`, `playbook`) | `src/core/messages.py` | Jeder Agent liest und schreibt sie |
| Bus (Streams, Consumer Groups, XACK nach Validierung, XAUTOCLAIM) | `src/core/bus.py` | Selbstheilung hängt daran |
| Agenten-Basisklasse (lesen → Heartbeat → Idempotenz → bearbeiten → validieren → speichern → Ereignis → ack) | `src/core/agent.py` | Fachagenten implementieren nur `handle()` |
| `llm.call` inkl. Mock-Modus, Kosten-/Rate-Abfrage, Circuit Breaker | `src/core/llm.py` | Einziger Weg zum Modell |
| Simulierte Uhr | `src/core/clock.py` | Fristen, Quartal |
| Speicher (alle 9 Tabellen) | `src/core/store.py` | Dashboard und Eval lesen davon |
| Playbook-Schema + Engine | `src/core/playbook.py`, `src/core/engine.py` | Ablaufebene |
| Registry mit **allen 40 Zeilen** | `src/agents/registry.yaml` | Verhindert Merge-Konflikte in Phase 2–4 |
| Gerüst-Datei je Agent (Stub, der „noch nicht implementiert“ meldet) | `src/agents/<gruppe>/<agent>.py` | Jeder Build-Agent füllt eine vorhandene Datei |

Der wichtigste Kniff: Registry und Agenten-Stubs existieren nach Phase 1 vollständig. Ab dann
startet `docker compose up` bereits 40 Prozesse/Tasks; die Phasen 2–4 ersetzen Stubs durch
echte Logik. So ist „40 Agenten laufen“ früh wahr und bleibt es.

## 3. Entwurfsentscheidungen, die die Zerlegung prägen

- **Kosten-Wächter und Rate-Limiter über Redis-Zustand.** Beide sind eigene Agenten in der
  Betriebsgruppe, `llm.call` läuft aber in jedem Prozess. Lösung: Die Agenten pflegen Zustand in
  Redis (Tagesverbrauch, Drosselstufe, Token-Bucket, Backoff-Fenster); `llm.call` liest und bucht
  dort atomar (Lua-Skript). Fällt der Agent aus, bleibt der letzte Zustand gültig (fail-closed bei Budget).
- **Watchdog in zwei Stufen.** Pro Gruppe ein Prozess mit Supervisor, der abgestürzte
  asyncio-Tasks neu startet. Der Watchdog-Agent überwacht Heartbeats aller 40, erkennt Hänger,
  fordert Neustarts über Redis an und schreibt `agent_status`. Stirbt ein ganzer Prozess,
  greift `restart: unless-stopped` von Docker.
- **Mock-Modus pro Agent.** Jeder LLM-Agent liefert neben dem Prompt einen deterministischen
  Mock-Handler (`mock.py`), der dasselbe Pydantic-Modell zurückgibt. `llm.call` wählt nach
  `LLM_MODE`. Dadurch laufen Tests, Chaos-Test und der 1-h-Lauf ohne API-Kosten.
- **Orchestrator liest nur `stream:events`.** Er hat keinen Platz im Normalpfad der Playbooks;
  die Engine routet. Das wird per Test abgesichert (Normalfall ohne einen Orchestrator-Aufruf).
- **Fallinhalt als Datenblock.** `llm.call` nimmt Fallinhalt nur über einen eigenen Parameter und
  verpackt ihn in markierte Blöcke; ein Agent kann Fallinhalt nicht versehentlich in den
  Systemprompt schreiben. Ein Test prüft alle Prompt-Dateien auf den Pflichtsatz.
- **Kein `temperature`/`top_p`/`top_k`.** `llm.call` kennt diese Parameter nicht; ein Test
  durchsucht den Quelltext danach.

## 4. Phasen und Wellen

| Phase | Inhalt | Modus | Build-Agenten | Läuft danach |
|---|---|---|---|---|
| 0 | Planungsdokumente, CLAUDE.md, Hooks, Session-Export | Lead | B00 | Hooks protokollieren |
| 1 | Grundgerüst, alle Verträge, 40 Stubs | Lead sequenziell, 2 Prüfer | B00–B02 | 1 Überweisungsfall Ende-zu-Ende, Neustart ohne Nachrichtenverlust |
| 2 | Wissen, Betrieb, Generatoren, Dashboard | 4 Teams parallel | B03–B16 | Dauerstrom synthetischer Fälle, Dashboard zeigt 40 Agenten, Budget greift |
| 3 | Eingang, Überweisung, Arztbrief, Abrechnung, Datenschutz, 4 Playbooks | 5 Teams parallel | B17–B28 | Alle 4 Playbooks laufen im Mock durch |
| 4 | Kritiker, Orchestrator + Runbooks, Eval, Chaos | 3 Teams parallel | B29–B35 | `make eval`, `make chaos` bestanden |
| 5 | README, Scans, Session-Export, Abgabe | Lead + 2 | B36–B37 | Repo abgabefertig |

Summe: **38 Build-Agenten** (25 Bauende einschließlich Lead, 13 Prüfer). Keiner ist Füllmaterial; jeder hat
einen eigenen Auftrag mit Akzeptanzkriterium.

### Ablauf einer Welle

1. Lead zeigt den Phasenplan, wartet auf Freigabe.
2. Lead startet die Bau-Agenten der Welle gleichzeitig, jeden in eigenem Git-Worktree und Branch
   (`build/<id>-<kurzname>`), mit Auftrag aus einer festen Vorlage: Rolle, Ziel, eigene Ordner,
   verbotene Ordner, Akzeptanzkriterium, Pflichtlektüre (CLAUDE.md, betroffene `src/core`-Verträge).
3. Bau-Agent meldet fertig erst, wenn ruff sauber, pytest grün, eigener Block in STAND.md aktualisiert.
4. Prüfer des Teams liest den Branch, lässt Tests laufen, sucht gezielt nach Regelverstößen,
   schreibt Befunde in STAND.md. Er behebt nichts selbst.
5. Lead schickt Befunde an den Autor zurück (gleicher Agent, gleicher Kontext), bis der Prüfer zustimmt.
6. Lead merged die Branches nacheinander, lässt nach jedem Merge die gesamte Testsuite laufen.
7. Lead schreibt den Phasenbericht und trägt Fehlgriffe in `docs/fehlerprotokoll.md` ein.

### Warum diese Teamschnitte

- **Phase 2** enthält nur Dinge, die allein von den Phase-1-Verträgen abhängen und sich
  gegenseitig nicht brauchen. Das Dashboard liest SQLite/Redis, die Generatoren schreiben Fälle,
  die Wissensbasis ist eine eigene Datenbank, die Betriebsagenten hängen an Redis.
- **Phase 3** braucht die Wissens-Tools (EBM/ICD-Lookups) und die Generatoren (Testfälle mit Soll).
  Die Fachbereiche sind untereinander unabhängig; jeder besitzt seinen Ordner und sein Playbook.
- **Phase 4** braucht fertige Fachagenten: Kritiker prüfen deren Ausgaben, der Orchestrator
  reagiert auf deren Ausnahmen, Eval und Chaos messen das Ganze.
- Große Bereiche (Überweisung, Arztbrief, Abrechnung, Kritiker) sind auf zwei Bauende verteilt,
  getrennt nach Dateien, damit ein Auftrag in einen Kontext passt.

## 5. Dateibesitz

| Bereich | Besitzer |
|---|---|
| `src/core/*`, `playbooks/schema.json`, `src/agents/registry.yaml`, `Makefile`, `docker-compose.yml`, `pyproject.toml`, `CLAUDE.md`, `.claude/*` | nur Lead |
| `src/agents/<gruppe>/*`, `src/agents/prompts/<agent>.v*.md`, `tests/<gruppe>/*` | der im Auftrag genannte Bau-Agent |
| `playbooks/<name>.yaml` | Bau-Agent des Fachbereichs; Schema nur Lead |
| `STAND.md` | Lead für Struktur; jeder Agent nur seinen eigenen Block |
| `docs/fehlerprotokoll.md`, `docs/build-agenten.md` | Lead |

Braucht ein Bau-Agent eine Änderung an einem Vertrag, ändert er nichts, sondern meldet den
Bedarf im Abschnitt „Wünsche an den Lead“ seines STAND-Blocks. Der Lead entscheidet und ändert zentral.

STAND.md ist als ein Block pro Aufgabe aufgebaut (nicht als eine große Tabelle), damit
gleichzeitige Änderungen aus verschiedenen Worktrees ohne Konflikt zusammenlaufen.

## 6. Risiken und Gegenmaßnahmen

| Risiko | Gegenmaßnahme |
|---|---|
| Abgabe morgen, Umfang groß | Phase 1 klein und stabil halten; Stubs für alle 40 früh; Kürzungsreihenfolge siehe unten |
| Agent weicht vom Vertrag ab (eigene Bus-Logik, direkter SDK-Aufruf) | Tests im Kern: kein `anthropic`-Import außerhalb `src/core/llm.py`; Prüfer mit Checkliste |
| Merge-Konflikte | Ordnerbesitz, Registry vorab vollständig, STAND.md in Blöcken |
| Mock verdeckt echte Modellprobleme | Eval-Bericht trennt klar Mock-Werte (Mechanik) von Live-Werten (Qualität); Live-Stichprobe mit kleinem Budget, sobald ein Key vorliegt |
| Rechner hat kein Python 3.12 (lokal 3.9.6) | Tests, ruff und Läufe laufen im Container; `make test` ruft Docker auf |
| 12-h-Live-Lauf passt nicht vor die Abgabe | DoD verlangt „bereit“; nachgewiesen wird 1 h Mock plus kurzer Live-Lauf, der Dauerlauf wird gestartet und im README ehrlich als laufend/geplant ausgewiesen |

Kürzungsreihenfolge bei Zeitnot (zuletzt genannt fällt zuerst): Kern und Selbstheilung →
4 Playbooks im Mock → Dashboard → Kritiker/Orchestrator → Eval → Chaos → Feinschliff Dashboard →
Tiefe der Mock-Handler einzelner Abrechnungsagenten.

## 7. Offene Punkte für die Freigabe

1. **Zählung 30/10 stimmt nicht mit der Liste überein.** Nach der Agentenliste sind es 31 LLM-
   und 9 regelbasierte Agenten. Vorschlag: `ueb-fristen-waechter` regelbasiert bauen
   (Fristvergleich gegen die simulierte Uhr ist reine Rechnung) → genau 30/10.
2. **Tests im Container** statt lokaler Python-Installation (lokal ist nur 3.9.6 vorhanden).
3. **`fakeredis` als Test-Abhängigkeit** für schnelle Unit-Tests; Integrationstests und Chaos
   laufen gegen echtes Redis in Compose.
4. **Ein Worktree pro Build-Agent** (statt pro Team): strengere Trennung, gleiche Teamstruktur.
5. **Git-Repo** wird in Phase 0 lokal angelegt; gepusht wird erst auf deine ausdrückliche Anweisung.
