# Abgabeprüfung Phase 5 – Bericht B37

Prüfer: B37 (unabhängig; kein Code und keine Doku dieses Repos von mir). Datum: 2026-12-18.
Geprüfter Stand: `main` = `6dcc68d` („Makefile: Ziel dauerlauf (Wunsch B38)“). Behoben habe ich nichts.
Befehle und Skripte: [README.md](README.md). Zahlen ohne eigenen Lauf übernehme ich nicht; was ich nicht prüfen
konnte, steht unter „Nicht geprüft“.

**Urteil: Zustimmung mit Auflagen** (Auflagen am Ende). Der hohe Befund B37-1 betrifft die Veröffentlichung:
Vor einem Push muss er behoben sein, sonst ist DoD 5 nicht erfüllt.

## Übersicht der Befunde

| Nr. | Schwere | Kurz |
|---|---|---|
| B37-1 | hoch | 157 von 216 Commits auf `main` tragen als Autor und Committer eine echte Identität (Name und E-Mail passen auf die lokalen Schwärzungsmuster) |
| B37-2 | mittel | Dauerlauf besteht, obwohl die Engine 40 % des Fensters stillstand |
| B37-3 | mittel | Dauerlauf besteht, obwohl die Einspeisung nach 15 % des Fensters versiegte |
| B37-4 | mittel | Ein Fall, der mitten im Playbook dauerhaft zurückgestellt ist, gilt als „wartet auf simulierte Zeit“; der Dauerlauf besteht |
| B37-9 | mittel | `make test` und `make test-int` rot: 1 Test scheitert seit `8400356` ohne API-Key in der Umgebung |
| B37-5 | niedrig | Fehlende Modell-ID: kein Eintrag in `llm_calls`, Breaker unter Kunstnamen `stufe-<tier>` |
| B37-6 | niedrig | Gemeinsames Image-Tag `medic-center:dev` für alle Compose-Projekte; mein Klon hat es neu gesetzt |
| B37-7 | niedrig | Prüferanleitung `docs/pruefung/README.md`: Befehl entfernt `data/knowledge`, Netz-Tests scheitern |
| B37-8 | niedrig | README Abschnitt 12 und CLAUDE.md nennen `make dauerlauf` nicht |

## 1. Frischer Klon, Start in 3 Befehlen (DoD 1)

Isolation (meine, nicht von der README verlangt): `COMPOSE_PROJECT_NAME=b37klon DASHBOARD_PORT=8095`. Projekt
`lauf1h` und Port 8082 nicht berührt (vorher und nachher 12 Container `lauf1h-*` laufend).

```
git clone --branch main <Hauptordner> <scratchpad>/b37klon      → 6dcc68d
make setup     → .env aus .env.example, .venv mit ruff, Image gebaut (5,6 s; Schichten bis auf COPY aus dem Cache)
make mock      → 11 Container gestartet, „Dashboard: http://localhost:8095“ (8,9 s)
```

- `docker compose ps` nach 31 s: alle 11 Dienste `(healthy)`; nach 14 min ebenso.
- `curl /api/health` → `{"ok":true}`.
- `curl /api/overview` → `agents: {gesamt: 40, aktiv: 40, stub: 0, ausgefallen: 0}`, `llm_mode: mock`;
  `curl /api/agents` → 40 Einträge, alle `status: bereit`.
- Oberfläche im Browser (`get_page_text` auf `http://localhost:8095/`): „AGENTEN AKTIV (MIT STUBS) 40/40, davon
  Stub 0 alle aktiv“, „PROZESSE DER GRUPPEN 8/8“, Modus MOCK, Dead Letter 0.
- Nach rund 14 min (simulierte Uhr 2026-01-01 09:27 → 2026-01-02 23:20, Faktor 168) `curl /api/cases/summary`:
  `abrechnung_quartal wartet_auf_freigabe 3`, `arztbrief_standard wartet_auf_freigabe 1`,
  `termin_standard abgeschlossen 3`, `ueberweisung_standard laeuft 2` (Schritt `9:ueb-befund-ruecklauf`) →
  **Fälle in allen 4 Playbooks**. Nach 5 min waren es erst 3 Fälle ohne Arztbrief (Standardrate 30/h).
- `docker compose logs | grep -ci traceback` → `0`; einzige Warnung: Redis „Memory overcommit“.
- Aufgeräumt: `COMPOSE_PROJECT_NAME=b37klon docker compose down -v` (Volumes und Netz entfernt), Klon gelöscht.

**DoD 1 aus frischem Klon: erfüllt.**

## 2. Secret-Scan (DoD 5, Teil 1)

`python3 docs/pruefung/phase5/b37/secret_scan.py` (687 Dateien des Arbeitsbaums, 222 772 Zeilen `git log -p --all`):

- Muster: Anthropic-Key `sk-ant-…`, `sk-…` (32+), AWS `AKIA…`, GitHub-Token, Slack-Token, Google-Key, private
  Schlüssel (`-----BEGIN … PRIVATE KEY`), Bearer, JWT, Zuweisungen `password|secret|api_key|token = <8+ Zeichen>`;
  dazu `…API_KEY|SECRET|TOKEN|PASSWORD = <12+>` über Arbeitsbaum und Historie.
- Treffer: je 1 in `tests/dashboard/test_api.py` (Zeile 351 `token = _in_anfrage.set(True)`, Python-Code) und
  in einer Session-Log-Datei (dieselbe Zeile als Zitat). Keine Schlüssel, keine Passwörter.
- Secret-Datei: `git check-ignore` → `.gitignore:2` greift; in Index und Historie (`git log --all --name-only`,
  `git rev-list --all --objects`) kommt nur `.env.example` vor (ein Commit, `752a73d`), keine echte Secret-Datei.
  `.env.example` enthält `ANTHROPIC_API_KEY=` leer. Keine `.pem`, `.key`, `id_rsa`, `id_ed25519`, `.p12` in der Historie.

**Secret-Scan: sauber.**

## 3. Namen und persönliche Daten (DoD 5, Teil 2)

Schwärzungsmuster per Python gelesen (2 Muster, ohne Kommentarzeilen); ausgegeben nur Zahlen.
`python3 docs/pruefung/phase5/b37/namen_scan.py ../../redact.local`:

| Bereich | Dateien | Treffer |
|---|---|---|
| Arbeitsbaum ohne Logs | 568 | 0 |
| `docs/session-logs/` | 119 | 0 |
| `docs/dev-activity.jsonl` | 1 | 0 |
| Historie, hinzugefügte Zeilen, alle Refs | – | 0 |
| Commit-Nachrichten, Ref-Namen | – | 0 |

Git-Identitäten (`git log --all --format='%an|%ae|%cn|%ce'`, gezählt): Platzhalter `Lead (B00) <lead@example.invalid>`
27, `B01`–`B38 (…) <bNN@example.invalid>` zusammen 32; **eine weitere Identität 157-mal** als Autor und Committer.

### B37-1 (hoch): echte Identität in 157 Commits

`python3 docs/pruefung/phase5/b37/identitaeten.py ../../redact.local`:
```
main: Commits 216, davon mit Muster-Identität 157; betroffene Felder {'an ae cn ce'}
  Zeitraum 2026-12-17 10:13:41 +0100 bis 2026-12-18 08:17:09 +0100; ältester e97bf39, jüngster 5900d90
--all: Commits 216, davon mit Muster-Identität 157; …
Domains der betroffenen E-Mails: 1; davon .invalid/.example: 0
```
Autorname, Autor-E-Mail, Committer-Name und Committer-E-Mail passen in allen 157 Commits auf die lokalen
Schwärzungsmuster; die E-Mail-Domain ist kein Platzhalter. Werte schreibe ich nicht aus. Das widerspricht der
Absprache in STAND („Commits lokal mit Platzhalter-Autor ‚Lead (B00)‘“, E15) und würde mit jedem Push der Historie
veröffentlicht. Die Inhalte (Session-Logs, Aktivitätslog) sind sauber geschwärzt; nur die Metadaten nicht.
Abhilfe (Entscheidung des Auftraggebers): Historie vor dem Veröffentlichen umschreiben (z. B. Mailmap mit
`git filter-repo`) oder ohne Historie veröffentlichen; danach `identitaeten.py` erneut → 0.

Weitere Muster in allen versionierten Dateien:
- E-Mail-Adressen: nur Domains `beispiel.invalid`, `example.org`, `mail.invalid`, `praxis-post.invalid`,
  `test.invalid`, `domain.tld` sowie Fehltreffer `pytest.fixture` u. ä. in Session-Logs.
- Telefonartige Nummern: Testnummern der Prüfer (`030-1234567`, `0170/9876543`), Vorwahl `0000` der Generatoren,
  sonst Zahlen (Kosten wie `015741`, Kennungen). Keine echte Rufnummer erkennbar (Stichprobe, nicht abschließend).
- Pfade mit Benutzernamen: `/Users/USER` (1678× Aktivitätslog, 5760× Session-Logs, 1× Hook), `/home/USER` 1×,
  `/home/u` 1× (Test). Alle geschwärzt bzw. Platzhalter.
- Hostnamen: keine (`*.local`-Treffer sind Dateinamen wie `redact.local`, `settings.local`).

## 4. Synthetik

- `data/knowledge/*.json`: jede der 9 Dateien beginnt mit `_hinweis` „Vereinfachter Beispielauszug … selbst
  formuliert, kein Originalkatalog …“. ICD: 55 Einträge, alle Bezeichnungen beginnen mit „Beispiel:“ (gezählt per
  Python); EBM: 39 Ziffern im erfundenen Bereich 90010–97040. Standorte „Musterpraxis-Verbund … (synthetisch)“ in
  „Beispielhafen“, „Testingen am Musterberg“ usw. Die ICD-Codes sehen echt aus (offen benannt als A08).
- Generatoren: Namen als Kunstwörter (`Testina`, `Fiktor`, `Beispielmann` …), Telefon `0000 …`, PLZ `00000`,
  Versichertennummer `X000…` („Muster, die es real nicht gibt“, `gen_ueberweisung_diktat.py` Z. 169f.).
- Stichprobe aus dem Klon-Netz (`/api/trace/UEB-000001`): `synthetisch: true`, Zuweiser „Synthetische
  Hausarztpraxis 17“, Patient „Fiktor Beispielmann“, Musterallee 89, 00000 Musterstadt, X000357762, 0000 219690.
- Keine Kassennummern (IK), keine echten Praxen gefunden.

**Synthetik: kein Befund.**

## 5. README gegen Quellen

- Abschnitt 9, Eval: alle 11 Zeilen stimmen mit `docs/eval-report.md` überein (200/200, 50/50, 35/35 und 15
  Rückfragen, 24/24 und „alter“ nicht gemessen, 401/401, 100 %/0 % bei 716 Proben, 5/5, 5/5, 0/95, 200/200,
  0,005544 bis 0,015741 USD, Latenz Termin 0,524/0,594 s und Arztbrief 1,478/1,709 s, 0 und 0/5601),
  Commit `d896d8b`, 600 Fälle.
- Abschnitt 9, Chaos: alle 10 Zeilen stimmen mit `docs/chaos-report.md` (bestanden 4/4, 40/40, 164/0,
  1435/0, 10 von 10 in 7,8–9,6 s, 1,6 s, 1 Entscheidung `api-stoerung` 60 s, 0/4, 846/h); Befehl und Seed gleich.
  Sabotage: `NICHT BESTANDEN`, Prüfungen 2 und 4 rot, `verloren 1`, Commit `8fa64be` — stimmt.
- Commit-Kennungen `d896d8b`, `8fa64be`, `6855b8b`, `14266b1`, `05fb4f8`, `8ea85a4`, `8400356` existieren
  (`git log -1`). Seit `d896d8b` geändert: `src/core/llm.py`, `src/core/config.py` (nur Live-Pfad), Kommentar in
  `engine.py`, neu `src/dauerlauf`. Die Mock-Berichte sind davon nicht berührt; neu erzeugt sind sie nicht.
- Abschnitt 8: 59 Sessions (3 Lead) in `INDEX.md` gezählt; 27 Kennungen F01–F26, F-P4-1 im Fehlerprotokoll;
  38 geplante Agenten (`zerlegungsplan.md`); vergebene Kennungen B00–B33, B36–B38, B41–B47 = 44.
- Abschnitt 4: `python3 docs/pruefung/phase5/b37/readme_gegen_registry.py` → Registry 40 (30 llm, 10 rule),
  README 40 (30 LLM, 10 regel), Name, Gruppe, Art und Zweck je Zeile gleich, jede Zeile mit Trennungsbegründung,
  0 Abweichungen.
- Abschnitt 3/Architektur: 7 Runbooks, 9 Tabellen (`CREATE TABLE` in `store.py`), `stream:agent:<name>`,
  `stream:events` — stimmen. Mermaid: Flowchart und Sequenzdiagramm von Hand geprüft (Subgraph-Syntax, Kanten
  mit Beschriftung, `alt/else/end`); kein Renderer benutzt.
- Zitierte Tests und Dateien in Abschnitt 1 existieren (4 Testfunktionen, 13 Pfade geprüft).
- Pflichtabschnitte: Architekturbild drei Ebenen, Tabelle 40 Agenten mit Begründung, Entscheidungen, Grenzen mit
  „Selbstheilung ist nur technisch“, Ausbaupfad mit Temporal und MCP, Bau mit Agenten, Start in 3 Befehlen,
  Kennzahlen — alle vorhanden.
- Abschnitt 10 ist Platzhalter, DoD 2/3/5 „offen“, DoD 1 „teilweise belegt“, DoD 4 „erfüllt (Mock)“ mit Berichten:
  nichts steht als erfüllt da, was nicht belegt ist.
- B37-8 (niedrig): Abschnitt 12 (Befehlstabelle) und CLAUDE.md („Konventionen und Befehle“) führen `make dauerlauf`
  nicht; Abschnitt 10 nennt nur `python -m src.dauerlauf`.

## 6. Dauerlauf-Messung (`src/dauerlauf`, B38)

Tests von B38: siehe Abschnitt 8 (in `make test` und `make test-int` enthalten) und Einzellauf unten.

Gelesen: `__main__.py`, `ablauf.py`, `bericht.py`, die vier Testdateien. Die Endprüfung bewertet nur den Zustand
**am Ende** (Prüfungen 1–5) und Summen über das Fenster (6, 7). Die Stichproben im Fenster stehen im Bericht,
werden aber nicht bewertet; es gibt keine Mindest-Einspeisung und keine Prüfung, dass das Netz durchgehend lief.

Eigene Gegentests (`test_b37_dauerlauf.py`, Befehl im README). Abschließender Lauf auf `6dcc68d`:
`4 failed, 3 passed in 209.64s` (rot = Befund: Engine-Stillstand am Ende und in der Mitte, dauerhaft
zurückgestellter Fall, versiegende Einspeisung). Der Dauerlauf scheitert richtig bei einem hängenden
Agenten, bei doppeltem Versand (Prüfung 3) und bei einer Freigabe durch `mensch` (Prüfung 7). Er besteht aber in drei Fällen, in denen „alle 4 Playbooks laufen 1 h“ nicht
zutrifft:

### B37-2 (mittel): Stillstand der Engine mitten im Fenster bleibt unerkannt
`test_engine_steht_mitten_im_fenster_still`: Fenster 30 s, Engine 12,0 s gestoppt (ab t≈2 s), danach neu
gestartet. Stichproben sahen den Rückstau vor der Engine (bis 54 bzw. 51 Ereignisse in zwei Läufen). Ergebnis: alle 7 Prüfungen grün,
`AssertionError: Engine stand 12.0 s von 30.0 s still, … der Dauerlauf besteht trotzdem`. Übertragen auf 60 min:
rund 24 min Stillstand würden nicht auffallen (in 2 von 2 Läufen dieses Tests bestanden). Selbst ein Stillstand
von 8 s in einem 12-s-Fenster (`test_engine_steht_am_ende_des_fensters_still`) wurde nur in 2 von 3 Läufen erkannt
(Prüfungen 4 und 5 rot); im dritten, abschließenden Lauf holte die Engine in der Beruhigungszeit auf und alle 7
Prüfungen waren grün. Die Erkennung hängt also davon ab, ob der Stillstand bis in die Endprüfung reicht.

### B37-3 (mittel): Versiegende Einspeisung bleibt unerkannt
`test_einspeisung_versiegt_nach_wenigen_sekunden`: Fenster 20 s; nach 3 s erzeugen die Generatoren nichts mehr
(Agenten leben weiter). 9 Fälle im Lauf, 0 danach; alle 7 Prüfungen grün,
`AssertionError: Einspeisung stand 17 von 20 s still, der Dauerlauf besteht trotzdem`. Prüfung 5 verlangt je
Playbook nur einen Fall im ganzen Fenster.

### B37-4 (mittel): Ein dauerhaft zurückgestellter Fall mitten im Playbook gilt als erklärtes Warten
`test_ein_fall_bleibt_dauerhaft_mitten_im_playbook_stehen`: `brief-entwurf` (kein Warteschritt) stellt genau einen
Arztbrief um 10^8 simulierte Sekunden zurück, alle anderen laufen normal. Fenster 30 s, Beruhigung 20 s. Der Fall
steht am Ende in `laeuft` bei `5:brief-entwurf` ohne Frist (`deadline_sim: None`). Prüfung 4 zählt ihn unter
`wartet_auf_simulierte_zeit` (4); alle 7 Prüfungen grün. Ursache: `src/chaos/pruefungen.py` behandelt jeden
zurückgestellten, nicht überfälligen Auftrag als erklärtes Warten, nicht nur den Befundrücklauf. B38s eigener Test
„stillstehendes Playbook“ scheitert nur, weil dort **alle** Arztbriefe zurückgestellt werden (Prüfung 5).
(Ein erster Lauf mit 12-s-Fenster scheiterte an Prüfung 5, weil unter Last noch kein Arztbrief fertig war, also
aus Zeitgründen; das 30-s-Fenster trennt das.)

### „Kein Eingriff“
Statisch: In `src/dauerlauf` nur lesende Redis-Befehle und `SELECT`; die wiederverwendeten Chaos-Prüfungen lesen
(`get`, `xrange`, `zrange`, `xpending_range`, `xinfo_groups`, `smembers`, Pipeline mit `hgetall`/`smembers`).
`build_context` setzt den Uhr-Anker nur mit `SET NX` nach Prüfung auf Existenz. Hinweis, kein Befund:
`Store(...)` öffnet die Datenbank schreibfähig und führt `CREATE … IF NOT EXISTS`, `PRAGMA journal_mode=WAL` und
ggf. eine Migration alter `human_review`-Tabellen aus; auf einer aktuellen Datenbank ändert das nichts. Der
dynamische Test von B38 (Stellvertreter) deckt `build_context` und `Store.__init__` nicht ab. Nicht ausprobiert:
`make dauerlauf` ruft `docker compose up -d` mit `CASES_PER_HOUR=120`; läuft das Netz schon mit anderer Rate, legt
Compose die Container vermutlich neu an (Eingriff vor dem Fenster, nicht im Fenster). Eingriffe über `control:`
oder direkt in Redis/DB sieht der Lauf nicht; das steht offen in seinen Grenzen.

## 7. Kernänderung Live-Modus (`8400356`)

Gelesen: Diff von `src/core/config.py`, `src/core/llm.py`, `tests/test_llm.py`; `src/core/agent.py`
(Behandlung von `LLMUnavailable`), `src/agents/fallstrom/basis.py`, `src/agents/betrieb/orchestrator.py`.

- Fehlende Modell-ID (`ModelMissing`, Unterklasse von `ValueError`) wird in `llm.call` vor allem anderen zu
  `LLMUnavailable("Konfigurationsfehler …", retry_after=30)`. Fehlender Key (`KeyMissing`) wird in `_call_live` zu
  `LLMUnavailable`. Agenten behandeln `LLMUnavailable` ohne Versuch zu verbrauchen und setzen den Zustellzähler
  zurück (`agent.py` Z. 400–412) → **kein Dead Letter**; Generatoren fangen es (`basis.py` Z. 152) → **kein
  Traceback**; der Orchestrator fällt bei `LLMUnavailable` auf die Standardmaßnahme zurück. `model_for` wird nur in
  `llm.py` aufgerufen. Im Mock greift der Pfad nicht (`_model` liefert die `mock-*`-Namen). Korrekt.
- Restwege: Eine unbekannte Stufe (`tier` vertippt) wirft weiter `ValueError` → Fehler → nach Wiederholungen Dead
  Letter (Programmierfehler, vertretbar). Ungültiger, aber gesetzter Key (401) und falsche Modell-ID (404) sind
  nur gegen Attrappen getestet, nicht live.
- B37-5 (niedrig): Der `ModelMissing`-Zweig liegt vor dem `try/finally`, das `llm_calls` schreibt: Der Fehler
  erscheint nicht in `llm_calls` (anders als beim fehlenden Key, Test prüft dort `status='gedrosselt'`). Der Breaker
  heißt `cb:stufe-<tier>`; der Orchestrator kennt den Namen nicht und meldet ihn als `unbekannt-<Prüfsumme>`
  (`orchestrator.py` Z. 531–539). Beim fehlenden Key legt `_get_client` bei jedem Aufruf einen neuen
  `AsyncAnthropic` an, ohne ihn zu schließen. Nur aus dem Code gelesen, nicht im Netz beobachtet.
- Tests: `tests/test_llm.py` ist Teil von `make test`/`make test-int` (Ergebnis Abschnitt 8).

## 8. Ganze Suite

Image `medic-center:dev` aus dem sauberen Klon von `6dcc68d` (siehe B37-6), Worktree ohne Secret-Datei.

```
make test      → All checks passed! · 278 files already formatted ·
                 1 failed, 3245 passed, 4 skipped, 6 xfailed, 1 xpassed in 507.76s (0:08:27)
make test-int  → 1 failed, 3246 passed, 2 skipped, 7 xfailed, 1 xpassed in 754.16s (0:12:34)
FAILED tests/test_haertung.py::test_b02_16_22_live_pfad_sdk_vorgaben_und_doppelte_ergebnisse   (beide Läufe)
docker compose --profile test run --rm --no-deps test pytest -q tests/dauerlauf   → 29 passed in 105.03s
docker compose --profile test run --rm --no-deps test pytest -q <obiger Test> tests/test_llm.py → 1 failed, 16 passed
docker compose --profile test down
```

### B37-9 (mittel): Suite rot auf `main` durch die Kernänderung `8400356`
Der Test ruft `LLM(live, …)._get_client()` ohne Key auf. Seit `8400356` wirft `_get_client` dann `KeyMissing`
(`src/core/llm.py:441`); vorher entstand der Client ohne Fehler. Der Test besteht deshalb nur, wenn in der Umgebung
des Test-Containers ein API-Key steht (über die Secret-Datei, `env_file` in Compose). Ohne Key — wie im frischen
Klon und auf jedem Rechner eines Lesers — ist `make test` rot. Gegenprobe mit gesetzter Attrappe nicht ausgeführt:
Der Sperr-Hook lehnt Befehle mit API-Key ab; die Aussage folgt aus dem Code (Z. 343f. des Tests, Z. 440f. in
`llm.py`). Der Lead nannte „zwei Tests in `tests/test_llm.py`“, B38 meldete nach `8400356` „3244 passed“ ohne
Fehler (STAND T72); womit dieser Lauf grün war (Key in der Umgebung oder älteres Image unter demselben Tag, B37-6),
kann ich nicht klären. DoD 2 verlangt „pytest grün“: auf `6dcc68d` ohne Key nicht erfüllt.

## Weitere Befunde

- **B37-6 (niedrig):** `docker-compose.yml` setzt für alle Dienste `image: medic-center:dev`. Jedes Compose-Projekt
  (auch mit eigenem `COMPOSE_PROJECT_NAME`) baut und nutzt dasselbe Tag. Mein `make setup` im Klon hat das Tag von
  `sha256:b14bb140…` (darauf laufen die Container von `lauf1h`) auf ein neues Image `26e23fad…` aus dem sauberen Klon
  von `6dcc68d` gesetzt. Laufende Container behalten ihr Image; ein späteres `docker compose run` im Projekt des
  Leads nutzt aber das neue. Gleicher Commit, daher inhaltlich gleich; B38 umging das mit eigenem Tag.
- **B37-7 (niedrig):** Der Befehl in `docs/pruefung/README.md` schließt `./data` aus und kopiert die Wissensbasis
  nicht zurück; mein erster Lauf damit: `5 failed`, `WissensbasisFehler: meta.json: Datei fehlt in
  /tmp/app/data/knowledge`. Die Anleitungen von B46/B47 machen es richtig.

## Nicht geprüft

- Bau des Images auf einem Rechner ohne Docker-Cache (Download von `python:3.12-slim`, `pip install`): Die Schichten
  kamen aus dem Cache; Dauer und Netzabhängigkeit eines echten Erstbaus sind ungemessen.
- `make setup` ohne vorhandenes `python3`/Netz für `pip install ruff` nicht ausprobiert.
- Der 1-h-Lauf selbst (läuft beim Lead, Projekt `lauf1h`; nicht berührt) und damit DoD 2.
- Live-Modus mit echtem Key (DoD 3): kein Key, kein Budget; jeder echte API-Aufruf ungeprüft (A03, A06, A09).
- Mermaid mit einem Renderer.
- Telefonnummern und E-Mail-Adressen in Session-Logs nur über Muster, nicht jede Zeile gelesen.
- Ob `make dauerlauf` ein schon laufendes Netz neu anlegt (siehe Abschnitt 6).

## Urteil

**Zustimmung mit Auflagen.** Netz, Start aus frischem Klon, README-Zahlen, Agententabelle, Secret-Scan und
Synthetik sind in Ordnung; die Live-Härtung `8400356` ist im Produktivcode korrekt, hat aber einen bestehenden
Test rot gemacht (B37-9).

Auflagen:
0. B37-9: Suite ohne API-Key grün machen (Test an `KeyMissing` anpassen oder Key im Test per `monkeypatch`
   setzen; Änderung an fremdem Test mit Prüfung, vgl. F26) und `make test`/`make test-int` erneut ausführen.
1. B37-1 vor jeder Veröffentlichung beheben (Historie ohne echte Identität) und mit `identitaeten.py` nachweisen;
   bis dahin DoD 5 nicht als erfüllt eintragen.
2. B37-2 bis B37-4: Entweder die Dauerlauf-Messung um Kontinuität ergänzen (z. B. Stichproben bewerten: Agenten
   frisch, Rückstau der Engine, Mindestzahl neuer und beendeter Fälle je Abschnitt; zurückgestellte Aufträge nur bei
   `ueb-befund-ruecklauf` als erklärtes Warten) oder diese Grenzen ausdrücklich in den Dauerlauf-Bericht und in
   README Abschnitt 10/11 schreiben, bevor DoD 2 als erfüllt gilt.
3. B37-5 bis B37-8 nach Ermessen des Leads; B37-8 vor der Abgabe (Befehlstabelle).
