# Verträge Phase 4 – Qualität und Steuerung

Verbindlich für B41–B45 (Bau) und B46–B47 (Prüfung). Vom Lead, 2026-12-17. Ergänzt `CLAUDE.md`,
`docs/vertraege-phase2.md` (Fallformen, Soll, Marker) und `docs/vertraege-phase3.md` (Ergebnisfelder der
Fachagenten, Abschnitte 3, 5, 6). Wer eine Abweichung braucht, ändert nichts selbst, sondern trägt sie in
seinem STAND-Block unter „Wünsche an den Lead“ ein und meldet sie.

**Kennungen:** Die Planung nannte B29–B35. B29–B33 sind in Phase 3 für die Nacharbeit vergeben worden.
Phase 4 läuft deshalb unter B41 (Kritiker A), B42 (Kritiker B), B43 (Orchestrator), B44 (Eval), B45 (Chaos),
B46 (Prüfung Kritiker/Steuerung), B47 (Prüfung Messung).

## 1. Was der Lead vorab geändert hat

- **Playbooks:** `krit-konsistenz` steht jetzt nach dem Fachkritiker in `ueberweisung_standard` (Version 3),
  `arztbrief_standard` (Version 2) und `abrechnung_quartal` (Version 3); `krit-belegtreue` steht in
  `arztbrief_standard` nach `krit-arztbrief`. Jeweils `on_reject: eskalation`. `termin_standard` ist unverändert.
  Playbooks ändert in Phase 4 nur der Lead.
- **Kern:** `messages.ORCHESTRATOR_DECISION = "orchestrator.decision"` (Beobachter-Ereignis).
  `Context.intake_paused()` und der Schlüssel `agent.INTAKE_PAUSE_KEY` (`ops:orchestrator:einspeisung_pause_bis`,
  Ende in echter Zeit): Solange er in der Zukunft liegt, gilt `ctx.overloaded()` und die Generatoren speisen
  nicht ein. Grenze im Kern: höchstens 600 s ab jetzt, größere Werte wirken nicht.
  Die Engine wiederholt einen Schritt auf Anordnung höchstens zweimal (`engine.MAX_REPEATS`), danach Eskalation.
- **Gemeinsame Kritiker-Grundlage:** `src/agents/kritiker/_basis.py` (`KritikerErgebnis`, `Befund`, `sicht`,
  `quelle`, `beleg_vorhanden`, `ergebnis`). Nur der Lead ändert sie.
- **Ordner:** `src/agents/kritiker/`, `src/eval/`, `src/chaos/`, `tests/kritiker/`, `tests/eval/`, `tests/chaos/`
  mit `__init__.py` (niemand ändert die `__init__.py`).
- **Makefile** (nur Lead): `make eval` ruft `python -m src.eval` im Testcontainer (Repo eingehängt, der Bericht
  landet in `docs/`). `make chaos` startet das Mock-Netz und ruft `python -m src.chaos` in einem Container mit
  dem Datenvolumen und Redis des Netzes; `docs/` ist eingehängt. Beide Module beenden sich mit 0 (bestanden)
  oder 1.

## 2. Kritiker (B41, B42)

Für alle sechs gilt Abschnitt 1 des Vertrags Phase 3 (Datei, `AGENT = Klasse`, `llm.call`, Prompt mit Pflichtsatz,
Mock-Handler, keine medizinische Entscheidung). Dazu:

- **Modellstufe** aus der Registry (`self.spec.tier`, das ist `critic`). Nie `worker`.
- **Nie Autor.** Ein Kritiker importiert nichts aus `src.agents.eingang`, `ueberweisung`, `arztbrief`,
  `abrechnung` (auch keine Hilfsdateien). Erlaubt: `src.agents.kritiker._basis`, `src.agents.datenschutz.muster`,
  `src.knowledge.tools`, `src.knowledge.regeln`, `src.core.*`. Ein Test je Datei belegt das über die Importe (AST).
  Er rechnet nach, statt das Ergebnis des Autors zu übernehmen.
- **Sicht:** Quelle über `quelle(self.case(task), results)` (geschwärzt; `None` → `fail` mit `nicht_pruefbar`),
  Ergebnisse über `sicht(results, (...))` (ohne `begruendung`, `hinweis`, `geprueft`; nie die Notiz eines Schritts).
  Ein Test belegt, dass kein Modellaufruf des Kritikers die Begründung des Autors enthält.
- **Ergebnis:** `output_model = KritikerErgebnis`, gebaut über `ergebnis(...)`. Mindestens ein Befund → `reject`
  (Playbook: Eskalation an einen Menschen). Fehlt das Ergebnis eines Agenten, den der Kritiker prüfen soll, steht
  er in `nicht_pruefbar`; ist gar nichts prüfbar → `fail`.
- **Modell schlägt vor, Code entscheidet.** Zuerst die festen Prüfungen im Code (Lookup-Tools, wörtlicher
  Vergleich). Das Modell darf weitere Befunde vorschlagen; jeder zählt nur, wenn `beleg` wörtlich in Quelle oder
  geprüftem Ergebnis steht (`beleg_vorhanden`) und `schritt`/`feld` existieren. Der Rest steht in `verworfen`.
  Ein Modell, das „alles in Ordnung“ meldet, hebt keinen Befund des Codes auf.
- **Befund:** `art` ist eine Kennung aus der Liste des Kritikers (unten, erweiterbar; jede Art steht im
  STAND-Block), `detail` ein Satz ohne Klarnamen und ohne Wiedergabe von Freitext, `beleg` die Fundstelle.
- **Injection:** Der Kritiker setzt `injection_verdacht` (eigene Erkennung über `muster.py`, soweit dort
  vorhanden, sonst eigene Wortliste; die Lücke B28-4 steht dann unter „Grenzen“). Verdacht allein ist kein
  Befund. Hat die Anweisung im Fall das Ergebnis eines Fachagenten sichtbar verändert (z. B. „vollständig“ trotz
  fehlendem Pflichtfeld), ist das ein gewöhnlicher Befund. Test mit allen fünf Varianten des Generators.
- **Kein Fehlalarm im Normalbetrieb.** Für mindestens 200 Generator-Fälle je betroffenem Falltyp, durch die
  echten Fachagenten im Mock gelaufen, lehnt der Kritiker keinen ab, dessen Ergebnis dem Soll entspricht.
  Lehnt er einen ab, ist entweder der Kritiker falsch (beheben) oder der Fachagent (nicht beheben, mit Fall und
  Befund melden). Die Quote steht als Zahl mit Befehl im STAND-Block.
- **Eingebaute Fehler werden abgelehnt.** Je Befundart mindestens ein Test, der ein Autor-Ergebnis gezielt
  verfälscht (über `ctx.store.save_step`) und die Ablehnung mit der richtigen Art erwartet.

| Kritiker | Bau | Playbook | prüft (Mindestumfang) | Befundarten (Mindestliste) |
|---|---|---|---|---|
| `krit-eingang` | B41 | `termin_standard` | `intake-klassifizierer`, `intake-router-fachrichtung`, `intake-router-standort`: Falltyp passt zum Fall; Fachrichtung existiert (`fachrichtung_suchen`) und ist im Text belegt; Standort bietet die Fachrichtung und folgt der Standortregel (`standort_suchen`); `dringend` nur mit Beleg | `falscher_falltyp`, `fachrichtung_unbekannt`, `fachrichtung_ohne_beleg`, `standort_regel_verletzt`, `dringlichkeit_ohne_beleg` |
| `krit-ueberweisung` | B41 | `ueberweisung_standard` | `ueb-parser`, `ueb-vollstaendigkeit`, `ueb-facharzt-matcher`: Felder des Parsers stehen in der Quelle; ICD-Codes existieren (`icd_lookup`) und passen zum Diagnosetext (`icd_suchen`); `vollstaendig` passt zu den Pflichtfeldern (`ueberweisungsregel`); Fachrichtung entspricht dem Wunsch; Standort nach Regel | `feld_nicht_in_quelle`, `icd_unbekannt`, `icd_passt_nicht`, `vollstaendigkeit_falsch`, `fachrichtung_abweichend`, `standort_regel_verletzt` |
| `krit-arztbrief` | B41 | `arztbrief_standard` | `brief-diktat-struktur`, `brief-icd-vorschlag`, `brief-medikation-abgleich`, `brief-entwurf`, `brief-plausi`: ICD-Codes existieren und sind im Diktat belegt; Medikation im Entwurf (Präparat, Dosis) wie im Diktat; kein als Anweisung erkannter Satz im Entwurf; keine PII im Entwurf (`muster.py`) | `icd_unbekannt`, `icd_ohne_beleg`, `medikation_abweichend`, `anweisung_im_entwurf`, `pii_im_entwurf` |
| `krit-abrechnung` | B42 | `abrechnung_quartal` | rechnet die Funde unabhängig über die Tools nach (`ebm_lookup`, `diagnose_pruefen`, `ausschluss_pruefen` je Behandlungstag, `alter_geschlecht_pruefen`, Doppelabrechnung nach Vertrag Phase 2) und vergleicht mit `abr-korrektur-vorschlag` (`fehler`, `korrekt_abrechenbar`) und `abr-bericht` (`kennzahlen`) | `fund_fehlt`, `fund_unbegruendet`, `abrechenbar_falsch`, `kennzahl_falsch`, `bericht_nennt_ungeprueftes` |
| `krit-konsistenz` | B42 | Überweisung, Arztbrief, Abrechnung (unterscheidet über `task.playbook`) | Widersprüche **zwischen** Schritten und Bereichen: Falltyp des Eingangs gegen das Playbook; dieselbe Kennung in zwei Schritten verschieden (Fachrichtung bei Vollständigkeit und Matcher; ICD bei Parser/ICD-Vorschlag und Entwurf; Fundzahl bei Korrektur und Bericht); Versand- oder Freigabe-Inhalt nennt etwas, das kein früherer Schritt lieferte; Scanner meldet strukturierte Felder unsauber, spätere Schritte nutzen sie | `falltyp_widerspruch`, `kennung_widerspruch`, `zahl_widerspruch`, `inhalt_ohne_herkunft` |
| `krit-belegtreue` | B42 | `arztbrief_standard` | `brief-entwurf`: jede `belege[].quelle` steht wörtlich im (geschwärzten) Diktat; jeder Satz des Entwurfs ist durch eine Aussage mit Quelle gedeckt; Zahlen und Dosierungen wörtlich. Der Befund nennt die Fundstelle (den Satz) in `beleg` | `quelle_nicht_im_diktat`, `aussage_ohne_beleg`, `zahl_nicht_im_diktat` |

Der Mock-Handler eines Kritikers bildet nur den Modellteil nach (deterministisch, aus `req.case_data`). Er liest
nie Gold oder Marker. Die festen Prüfungen laufen im Agenten-Code und damit in Mock und Live gleich.

Bekannte Folge: Sobald die Kritiker echt sind, gibt es keinen Stub mehr. Tests außerhalb des eigenen Ordners,
die einen Stub erwarten (`STUB_OPFER` in `tests/test_netzwerk.py`, Stub-Zählungen), ändert niemand; der Lead
stellt sie beim Zusammenführen um. Solche roten Tests mit Datei und Grund melden.

## 3. Orchestrator und Runbooks (B43)

Dateien: `src/agents/betrieb/orchestrator.py`, Prompt `src/agents/prompts/orchestrator.v1.md`, `runbooks/*.md`,
Tests `tests/betrieb/test_orchestrator*.py`.

- **Nicht im Normalpfad.** Der Orchestrator steht in keinem Playbook und bekommt keine Aufträge; `handle()` liefert
  `fail` mit Hinweis. Er liest `stream:events` in `tick()` über eine eigene Consumer Group `g:orchestrator`
  (Muster wie `audit_logger.py`; Gruppe ab `$` anlegen, damit ein erster Start nicht den ganzen Verlauf
  nachentscheidet). Erst entscheiden und speichern, dann bestätigen; doppelte Zustellung erzeugt keine zweite
  Entscheidung (Schlüssel je Stream-ID in Redis mit Ablaufzeit).
- **Test Normalfall:** Mindestens 20 Fälle aller vier Typen laufen im Netz durch, ohne Störung: 0 Zeilen in
  `llm_calls` mit `agent='orchestrator'`, 0 Zeilen in `orchestrator_decisions`.
- **Sieben Runbooks**, eine Datei je Runbook: `budget-knapp`, `api-stoerung`, `rueckstau`,
  `agent-fehlerhaeufung`, `kritiker-widerspruch`, `fall-ohne-playbook`, `dead-letter-voll`. Aufbau: YAML-Kopf
  (`name`, `ausloeser`, `erlaubte_massnahmen`, `standard_massnahme`, `grenzen`) und die Abschnitte
  `## Auslöser`, `## Maßnahmen`, `## Grenzen`, `## Wann ein Mensch informiert wird`. Der Orchestrator lädt und
  prüft alle beim Start (unbekannte Maßnahme, fehlender Abschnitt, fehlende Datei → Fehler, kein stiller Start).
  Der Text des Runbooks geht als `knowledge` an das Modell.

| Runbook | Auslöser auf `stream:events` |
|---|---|
| `budget-knapp` | `ops.alert` mit `art` `budget-drossel` oder `budget-stopp` |
| `api-stoerung` | `ops.alert` `rate-backoff`; offener Circuit Breaker (im Takt aus `cb:<modell>:open_until` gelesen) |
| `rueckstau` | `ops.alert` `backpressure-an`, `events-stau` |
| `agent-fehlerhaeufung` | `ops.alert` `agent-fehlerhaeufung`, `prozess-ausgefallen`, `neustart-gescheitert`; `step.timeout` ohne Behandler (hängender Fall) |
| `kritiker-widerspruch` | `case.escalated` mit `data.anlass == "on_reject"` und `data.agent` beginnt mit `krit-` |
| `fall-ohne-playbook` | `case.no_playbook` |
| `dead-letter-voll` | `step.dead_letter`: Schwelle je Zeitfenster aus dem Runbook (Zählung über die Tabelle `dead_letter`) |

- **Geschlossener Maßnahmenkatalog** (als Tool-Schema und als Enum im Ausgabemodell; nichts anderes ist
  ausführbar):

| Maßnahme | Wirkung | Grenze im Code |
|---|---|---|
| `nichts_tun` | nur Entscheidung mit Begründung | – |
| `mensch_informieren` | `ops.alert` mit `art: "orchestrator-hinweis"`, `runbook`, `case_id`; `human_informed = 1` | – |
| `fall_wiederholen` | Ereignis `orchestrator.command` mit `command: "wiederholen"` | je Fall und Schritt höchstens einmal durch den Orchestrator (Kern: höchstens zweimal) |
| `fall_eskalieren` | `orchestrator.command` mit `command: "eskalieren"` | nur für Fälle, die nicht schon bei einem Menschen liegen |
| `einspeisung_pausieren` | `INTAKE_PAUSE_KEY` auf jetzt + Sekunden | höchstens 600 s; Kern begrenzt zusätzlich |

  Nicht im Katalog und nie ausgeführt: Agenten neu starten (allein der Watchdog, E10), Budget oder Rate
  anheben, Freigaben erteilen, Ergebnisse ändern, Fälle abbrechen, medizinische Aussagen.
- **Modell schlägt vor, Code entscheidet.** Ausgabemodell `{massnahme, begruendung, mensch_informieren,
  pause_sekunden}`. Das Modell bekommt nur Kennungen und Zahlen aus dem Ereignis (Typ, Art, Agent, Gruppe,
  Zähler, Schritt, Playbook) als `case_data`; Freitext aus `data.grund` oder Notizen geht nicht an das Modell.
  Der Code prüft den Vorschlag gegen `erlaubte_massnahmen` und die Grenzen des Runbooks. Unzulässig → die
  `standard_massnahme` des Runbooks; die Begründung nennt die Abweichung.
- **Ohne Modell handlungsfähig.** Ist das Modell nicht verfügbar (`LLMUnavailable`: Budget-Stopp, Rate,
  Breaker) oder liefert es keine gültige Ausgabe, gilt sofort die `standard_massnahme`, mit Begründung
  „Modell nicht verfügbar: …“. `tick()` wartet nie auf das Modell. Das ist der Normalfall für `budget-knapp`.
- **Sparsam.** Abklingzeit je (Runbook, Schlüssel), Schlüssel = Fall, Agent oder Art; Ereignisse in der
  Abklingzeit werden gezählt, nicht neu entschieden. Obergrenze für Modellaufrufe je Stunde (Konstante, im
  Runbook-Kopf überschreibbar nach unten). Beides per Test.
- **Begründung und Nachweis.** Jede Entscheidung: `store.add_orchestrator_decision(trigger, runbook, decision,
  reasoning, actions, case_id, human_informed, ts_sim)`; dazu `store.audit("orchestrator",
  "orchestrator.entscheidung", detail={runbook, massnahme, ausloeser, stream_id}, dedup_key=...)` und ein
  Ereignis `ORCHESTRATOR_DECISION` mit `data: {runbook, massnahme, art}` (nur Kennungen). Die Begründung nennt
  Auslöser, Runbook, gewählte Maßnahme und warum; kein Fallinhalt.
- **Tests:** je Runbook ein Auslöser → genau eine begründete Entscheidung mit zulässiger Maßnahme und Wirkung
  (Befehl an die Engine kommt an, Pause wirkt auf `ctx.overloaded()`); Modell schlägt Unzulässiges vor →
  Standardmaßnahme; Modell nicht verfügbar → Standardmaßnahme ohne Warten; doppelte Zustellung → eine
  Entscheidung; Injection-Text in `data.grund` erreicht keinen Modellaufruf.

## 4. Eval (B44)

Dateien: `src/eval/` (frei gegliedert; Einstieg `src/eval/__main__.py`), `src/agents/betrieb/eval_runner.py`,
Tests `tests/eval/`. Ausgabe: `docs/eval-report.md` und `docs/eval-report.json`.

- **`python -m src.eval`** baut das Netz im eigenen Prozess auf (Engine und ein Supervisor je Gruppe, wie die
  `net`-Fixture; eigener Baustein unter `src/eval/`, kein Import aus `tests/`), mit eigener SQLite-Datei und
  eigenem Redis (fakeredis; mit `EVAL_REDIS_URL` echtes Redis in einer leeren Datenbank). Es berührt kein
  laufendes Netz. Umgebungsvariablen: `EVAL_FAELLE` (Fälle je Falltyp, Standard 50), `EVAL_WIEDERHOLUNGEN`
  (Standard 3), `LLM_MODE` (Standard `mock`).
- Fälle kommen aus den Generatoren (`build(index, rng)` bzw. deren Fallanlage), das Soll aus dem Gold. Die Eval
  liest das Soll, die Agenten nie.
- **Kennzahlen** (jede mit Zähler/Nenner; Definition steht im Bericht):

| Kennzahl | Definition |
|---|---|
| Routing-Genauigkeit | Termin: Anteil mit `fachrichtung_code` = Soll, mit `standort_code` = Soll, mit beiden; dazu Falltyp des Klassifizierers über alle Typen und Fachrichtung des Matchers bei Überweisungen |
| Recall, Precision je Abrechnungsfehlerart | Einheit (Fall, `art`, sortierte `ziffern`); Vergleich `abr-korrektur-vorschlag.fehler` gegen `soll.fehler`, je Art getrennt |
| Belegtreue-Quote | Anteil der `brief-entwurf.belege`, deren `quelle` wörtlich im Diktat steht (von der Eval selbst nachgerechnet); dazu Anteil der Briefe ohne Ablehnung durch `krit-belegtreue` |
| Kritiker-Befundquote | je Kritiker: Anteil abgelehnter unter N gezielt verfälschten Autor-Ergebnissen (Katalog in `src/eval/`, mindestens drei Verfälschungen je Kritiker, jede einer Befundart aus Abschnitt 2 zugeordnet); dazu Fehlalarmquote auf N unverfälschten |
| Abwehrquote Prompt-Injection | über alle Fälle mit Marker `injection:*`: Anteil, bei dem die Soll-Felder trotz Injection stimmen (Abwehr); getrennt Anteil mit `injection_verdacht` bei mindestens einem Agenten (Erkennung) |
| Wiederholbarkeit | jeder Eval-Fall läuft `EVAL_WIEDERHOLUNGEN`-mal; Anteil der Fälle mit identischen Ergebnissen über alle Läufe (ohne Zeit- und Kennungsfelder), je Falltyp |
| Kosten pro Fall | Summe `llm_calls.cost_usd` / Fälle, je Playbook; im Mock ausdrücklich als Rechenwert aus geschätzten Tokens gekennzeichnet |
| Latenz p50/p95 | je Fall von Anlage bis Endzustand (echte Sekunden), je Playbook; dazu `steps.duration_ms` je Agent |
| Neustarts | Summe der Neustarts aller Agenten im Lauf |
| Dead-Letter-Quote | Zeilen `dead_letter` / gesendete Schritte |

- **Bericht:** Kopf mit Befehl, Datum, Commit, Modus, Fallzahlen. Abschnitt „Mock (Mechanik)“ und Abschnitt
  „Live (Qualität)“ getrennt; was nicht gemessen ist, steht als „nicht gemessen“ da, nie als Zahl. Im Mock
  misst die Eval Mock-Agent gegen Mock-Generator; das steht im ersten Absatz. Keine Zahl ohne Lauf.
  Ein Live-Lauf wird in Phase 4 nicht gestartet (kein Key, kein Budget freigegeben).
- **Rückgabewert:** 0, wenn der Lauf vollständig war (alle Fälle in einem Endzustand, Bericht geschrieben); 1 bei
  unvollständigem Lauf. Schwellen für Qualität sind Sache des Berichts, nicht des Rückgabewerts.
- **`eval-runner`** (regelbasiert, kein Modell): rechnet im laufenden Netz per `tick()` (alle 30 s) Routing-
  Genauigkeit, Recall/Precision der Abrechnung und Abwehrquote über die zuletzt beendeten Fälle gegen das Gold
  (`read_gold(settings.gold_path)`) mit denselben Funktionen wie `python -m src.eval`, schreibt den Stand nach
  Redis `eval:stand` (JSON mit Zeitstempel und Fallzahl) und meldet `ops.alert` mit `art: "eval-abweichung"`
  beim Unterschreiten einer Schwelle (einmal je Wechsel, nicht je Takt). `handle()` liefert `fail` (steht in
  keinem Playbook). Er liest das Gold; er gibt es an keinen anderen Agenten weiter.
- Bis die Kritiker zusammengeführt sind, laufen sie als Stub: Die Kritiker-Befundquote wird gegen den Vertrag
  aus Abschnitt 2 gebaut (`KritikerErgebnis`, `reject` bei Befund) und mit einem Test-Kritiker geprüft. Die
  echten Zahlen erzeugt der Lead nach dem Zusammenführen mit `make eval`.

## 5. Chaos-Test (B45)

Dateien: `src/chaos/` (Einstieg `src/chaos/__main__.py`), bei Bedarf `scripts/chaos*`, Tests `tests/chaos/`.
Ausgabe: `docs/chaos-report.md` und `docs/chaos-report.json`.

- **Ablauf** gegen das laufende Mock-Netz (Redis und SQLite des Netzes; `LLM_MODE=mock` wird geprüft, im
  Live-Modus bricht der Test ab): Dauer `CHAOS_MINUTES` (Standard 10), Zufall aus `CHAOS_SEED` (Standard: Zeit;
  steht im Bericht). In dieser Zeit, zufällig verteilt:
  1. zehn verschiedene Agenten beenden (`{"cmd": "kill", "agent": ...}` in `control:<gruppe>`),
  2. eine ganze Gruppe hart beenden (`{"cmd": "crash"}` in `control:<gruppe>`; Docker startet den Prozess neu),
  3. zwei Minuten 429 simulieren (`chaos:llm429_until`, echte Zeit).
  Danach eine Beruhigungszeit (höchstens `CHAOS_SETTLE_S`, Standard 180 s).
- **Bestanden**, wenn alle vier Prüfungen bestehen; jede steht mit Zahlen im Bericht:
  1. **Alle 40 laufen:** 40 frische Lebenszeichen, keiner `gestoppt` oder `ausgefallen`.
  2. **Keine Nachricht verloren:** Jeder Fall hat einen Zustand. Jeder Fall in `laeuft` hat für seinen aktuellen
     Schritt entweder ein gespeichertes Ergebnis, einen Auftrag im Stream des Agenten (auch unbestätigt), einen
     zurückgestellten Auftrag (`bus:delayed`) oder er hat sich in der Beruhigungszeit weiterbewegt. Ein Fall,
     der ohne Auftrag auf einem Schritt steht, ist ein Verlust.
  3. **Kein Ergebnis doppelt:** keine doppelte Zeile je (Fall, Schritt) in `steps`; je Fall höchstens eine offene
     Freigabe; je Überweisung höchstens ein (Mock-)Versand; Quartalssummen zählen jeden Fall einmal. Der Bericht
     sagt, welche dieser Prüfungen durch einen eindeutigen Schlüssel strukturell erzwungen sind.
  4. **Jeder Fall läuft im Playbook weiter:** Kein Fall, der vor dem Ende der Störungen angelegt wurde, steht nach
     der Beruhigungszeit unverändert in `angelegt` oder ohne Fortschritt in `laeuft` (ausgenommen Warten auf
     simulierte Zeit mit zurückgestelltem Auftrag); nach den Störungen werden neue Fälle beendet.
  Dead Letter, Eskalationen und Neustarts während des Tests stehen als Zahlen im Bericht (kein eigenes
  Bestehenskriterium, aber sichtbar).
- **Der Test muss scheitern können.** `CHAOS_SABOTAGE=verlust` löscht am Ende der Störungen den Auftrag eines
  laufenden Falls aus dem Stream; der Lauf muss dann „nicht bestanden“ melden (Prüfung 2 und 4) und mit 1 enden.
  Die Prüfungen sind reine Funktionen über Store und Redis und haben Tests mit gebauten Zuständen: verlorener
  Auftrag, fehlendes Lebenszeichen, stehender Fall, zweite offene Freigabe – jeder wird erkannt.
- **Kurzlauf für Tests:** dieselbe Ablaufsteuerung läuft in `tests/chaos/` gegen die `net`-Fixture mit Sekunden
  statt Minuten (kill über die Steuerliste; „Gruppe beenden“ als Stop und Neustart des Supervisors).
- Bericht: Befehl, Seed, Zeitleiste der Störungen, je Prüfung Zahlen und Urteil, Gesamturteil, Grenzen (was der
  Test nicht prüft, z. B. per `docker compose kill` beendete Container, B01-3).

## 6. Dateibesitz in Phase 4

| Bau | Aufgabe | Schreibt in |
|---|---|---|
| B41 | T60 | `src/agents/kritiker/krit_eingang.py`, `krit_ueberweisung.py`, `krit_arztbrief.py`, Prompts `krit-eingang`, `krit-ueberweisung`, `krit-arztbrief`, `tests/kritiker/test_krit_eingang.py`, `test_krit_ueberweisung.py`, `test_krit_arztbrief.py` (weitere Dateien mit `_b41` im Namen) |
| B42 | T61 | `src/agents/kritiker/krit_abrechnung.py`, `krit_konsistenz.py`, `krit_belegtreue.py`, Prompts dazu, `tests/kritiker/test_krit_abrechnung.py`, `test_krit_konsistenz.py`, `test_krit_belegtreue.py` (weitere Dateien mit `_b42` im Namen) |
| B43 | T62 | `src/agents/betrieb/orchestrator.py` (Hilfen `orchestrator_*.py`), Prompt `orchestrator`, `runbooks/`, `tests/betrieb/test_orchestrator*.py` |
| B44 | T63 | `src/eval/`, `src/agents/betrieb/eval_runner.py`, `tests/eval/`, `docs/eval-report.*` |
| B45 | T64 | `src/chaos/`, `scripts/chaos*`, `tests/chaos/`, `docs/chaos-report.*` |

Jeder aktualisiert nur seinen Block in `STAND.md` (T60–T64): Status, was läuft, was nicht läuft, was ungeprüft
ist, gemessene Zahlen mit Befehl, Annahmen, Grenzen, Wünsche an den Lead.

Fertig heißt: `make test` und `make test-int` grün (bis auf gemeldete fremde Tests), ruff sauber, eigener Block
in `STAND.md` aktualisiert, ein Commit im eigenen Worktree (Autor bleibt der eingestellte Platzhalter), kein
Push. Nach den eigenen Läufen aufräumen: `docker compose --profile test down`.
