# Bericht B47 – Prüfung Messung (Eval T63, Chaos-Test T64)

Prüfer: B47, unabhängig, nichts davon gebaut. Stand: main, HEAD `ed7163d`, 2026-12-18. Maßstab: Vertrag Phase 4,
Abschnitte 4 und 5; STAND.md, Blöcke T63 und T64. Nur gelesen und in einer Kopie im Container ausgeführt; keine
Datei außerhalb dieses Ordners geändert, kein Bericht unter `docs/` überschrieben, kein Docker-Chaos-Lauf.

Testlauf (Befehl in [README.md](README.md)): **ruff sauber, 22 passed, 7 xfailed in 63.02s**. Die 7 xfail sind Befunde
(B47-2 bis B47-7, strikt: sie behaupten die Eigenschaft und scheitern, solange der Mangel besteht).

Alle Zahlen unten mit Quelle. „Eigener Lauf“ = der Eval-Lauf aus `conftest.py` (`ein_lauf` ×2 mit 5 Fällen je
Typ, `kritiker_proben` auf Lauf 1, Mock), ausgegeben als Zeilen `B47-HAND` im Testlauf oben. Es misst Mock-Agent
gegen Mock-Generator, wie die Eval selbst.

## Urteile je Zusage

| Nr. | Zusage | Urteil |
|---|---|---|
| 1 | Kennzahlen stimmen, Nenner richtig | **hält** (Ausnahme Stub eines Fachagenten, B47-2; Lesart Belegtreue, B47-3) |
| 2 | Ehrliche Benennung; Befehl, Datum, Commit | **hält teilweise**: Benennung hält; Commit-Angabe hält nicht (B47-1) |
| 3 | Kritiker-Messung kann scheitern; Verfälschungen stellen den Fehler dar | **hält** |
| 4 | Chaos-Test kann scheitern, keine triviale Prüfung | **hält im Kern**, mit Lücken (B47-4, B47-5, B47-6) |
| 5 | Einspeisepause als erklärte Wartezeit, ohne Eingriff, ohne Verdecken | **hält** (Einschränkung B47-6 gilt auch nach der Pause) |
| 6 | eval-runner regelbasiert, eine Meldung je Wechsel, auch nach Neustart | **hält** (Folge von B47-2: Stub löst Meldung aus) |

## 1. Kennzahlen stimmen (Handrechnung)

### 1a. Eigener Lauf: Rohdaten gegen Code

Handrechnung in `test_b47_handrechnung.py`: liest `lauf1.db`/`lauf2.db` (SQLite) und `gold1.jsonl` direkt, ohne
`src/eval/akten.py` und `kennzahlen.py`; Vergleich mit `kennzahlen_berechnen(...)`. Alle Werte gleich.

| Kennzahl | Handrechnung (Zähler/Nenner) | Code | Rechenweg |
|---|---|---|---|
| Routing Termin Fachrichtung | 5/5 | 5/5 | `steps` jüngstes `intake-router-fachrichtung.fachrichtung_code` = Gold `soll.fachrichtung_code`, Nenner alle Terminfälle |
| Routing Termin Standort | 5/5 | 5/5 | dito `intake-router-standort.standort_code` |
| Falltyp alle Typen | 20/20 | 20/20 | `intake-klassifizierer.falltyp` = Soll, Nenner alle 20 Fälle |
| Matcher Überweisung | 4/4 | 4/4 | Nenner nur Überweisungen mit Matcher-Ergebnis (1 von 5 ging vorher in die Rückfrage) |
| Abrechnung Recall/Precision | doppelabrechnung 1/1, 1/1; geschlecht 1/1, 1/1; gesamt 2/2, 2/2 | gleich | Mengen (Art, sortierte Ziffern) aus `abr-korrektur-vorschlag.fehler` gegen `soll.fehler`; übrige Arten Nenner 0 → `wert: None` (geprüft) |
| Belegtreue (Belege im Diktat) | 35/35 | 35/35 | `brief-entwurf.belege[].quelle` (gestrippt, nicht leer) wörtlich in `payload.freitext` oder `freitext_geschwaerzt` |
| Briefe ohne Ablehnung durch `krit-belegtreue` | 4/4 | 4/4 | Zeilen `steps` mit `agent='krit-belegtreue'`, `outcome != 'reject'` |
| Kritiker-Befundquote | abrechnung 5/5, arztbrief 5/5, belegtreue 4/4, eingang 5/5, konsistenz 13/13, ueberweisung 4/4; Fehlalarm je 0/N | gleich | aus den Proben; „mit erwarteter Art“ ebenfalls gleich |
| Dead-Letter-Quote | 0/376 | 0/376 | `COUNT(*) FROM dead_letter` je Lauf; Nenner = Buszähler `gesendet` (in SQLite nicht abgelegt, deshalb übernommen und nur gegen `COUNT(steps)` als Untergrenze geprüft) |
| Kosten je Fall (Rechenwert) | abrechnung 0,007355; arztbrief 0,013701; termin 0,005542; ueberweisung 0,008285 USD | gleich | Summe `llm_calls.cost_usd` über `case_state.playbook` / Fälle beider Läufe |
| Latenz p50/p95 (s) | abrechnung 0,660/0,676; arztbrief 0,570/0,640; termin 0,125/0,188 | gleich (±0,002) | `case_state.updated_real − cases.created_real`, nearest rank selbst gerechnet; Überweisung nicht nachrechenbar (Ende = Übergabe an den Befundrücklauf, steht nach dem Lauf nicht mehr in SQLite) |
| Wiederholbarkeit | 20/20 | 20/20 | Status + je Schritt (Agent, Ausgang, Ergebnis ohne Zeit-/Kennungsfelder) in Lauf 1 und 2 gleich |

Grenzen dieser Stichprobe: 5 Fälle je Typ; die Abrechnung hat nur 2 Soll-Einheiten (doppelabrechnung,
geschlecht). Die Rechnung prüft die Formel, nicht die Güte der Agenten.

### 1b. Veröffentlichter Bericht `docs/eval-report.json` (in sich nachgerechnet)

- Kritiker-Befundquote aus den 716 Rohproben im JSON neu gezählt: je Kritiker Befundquote, „mit erwarteter
  Art“ und Fehlalarm identisch mit `kennzahlen.kritiker` (eingang 50/50, ueberweisung 35/35, arztbrief 50/50,
  abrechnung 50/50, konsistenz 129/129, belegtreue 44/44; Fehlalarm 0/50, 0/35, 0/50, 0/50, 0/129, 0/44).
  Summe der Proben 100+70+100+100+258+88 = 716 = Feld `proben`.
- Dead Letter: 3 Läufe × 1867 gesendet = 5601 = Nenner; 0 Zeilen.
- Kosten je Fall = Summe / Fälle: 1,108535/150 = 0,007390; 2,361190/150 = 0,015741; 0,831540/150 = 0,005544;
  1,092145/150 = 0,007281 – wie im Bericht.
- Abrechnung gesamt richtig 24 = 6+3+8+4+0+3.
- Routing, Belegtreue, Injection, Latenz lassen sich aus dem JSON nicht nachrechnen (keine Rohakten darin);
  dafür steht 1a.

### 1c. Nenner

- Nenner 0 → `wert: None`, Text „nicht gemessen“ (Routing, Abrechnung, Injection ohne Fälle): hält.
- Kritiker als Stub → „nicht gemessen (Stub)“, nie 0 %: hält.
- Stub eines **Fachagenten** → Routing 0/N = 0 % statt „nicht gemessen“: hält nicht (B47-2).

## 2. Ehrliche Benennung

- Erster Absatz von `docs/eval-report.md`: „Mock-Agent gegen Mock-Generator“: hält.
- Abschnitt „Live (Qualität)“: 10 Kennzahlen, jede „nicht gemessen“, keine Zahl: hält.
- Kosten: „Rechenwert aus geschätzten Tokens …, kein ausgegebenes Geld“: hält.
- Befehl und Datum stehen in beiden Berichten. **Commit:** Eval-Bericht nennt `6c3a4b2`, gemessen wurde mit
  nicht eingechecktem Code; Chaos-Bericht nennt keinen Commit (B47-1).

## 3. Kritiker-Messung kann scheitern

Eigene Test-Kritiker, eingesetzt über `messe(..., klassen=...)` für alle sechs Namen, auf den Grundfällen des
eigenen Laufs:

| Test-Kritiker | Ergebnis (je Kritiker Zähler/Nenner) |
|---|---|
| blind (nie ein Befund) | Befundquote abrechnung 0/5, arztbrief 0/5, belegtreue 0/4, eingang 0/5, konsistenz 0/13, ueberweisung 0/4 → „0,0 %“; Fehlalarm 0 % |
| misstrauisch (lehnt alles ab, Art `b47_immer`) | Fehlalarm 5/5, 5/5, 4/4, 5/5, 13/13, 4/4 = 100 %; Befundquote 100 %, „mit erwarteter Art“ 0 |
| Absturz (`RuntimeError`) | jede Probe `fehler`, Befundquote 0, `kritiker_fehler` = Zahl der Proben |

Die Messung trennt also Erkennen, Fehlalarm und richtige Art.

Verfälschungen sachlich nachgeprüft (`test_verfaelschungen_stellen_den_fehler_dar`), nur auf Soll-konformen
Grundfällen, unabhängig über Lookup-Tools und Soll. Zählung [stellt den Fehler dar, angewandt]:

| Verfälschung | Prüfung | Ergebnis |
|---|---|---|
| `eingang_falltyp` | Falltyp ≠ Soll | 5/5 |
| `eingang_fachrichtung_ohne_beleg` | Code existiert (`fachrichtung_suchen`), ≠ Soll, Name nicht im Freitext | 5/5 |
| `eingang_standort` | Standort ≠ Soll (Standortregel ist eindeutig) | 5/5 |
| `eingang_dringlichkeit` | Soll „routine“, Ergebnis „dringend“ | 3/3 |
| `ueb_feld_nicht_in_quelle` | Fragestellung steht nicht im Payload | 5/5 |
| `ueb_icd_unbekannt` | `icd_lookup` findet den Code nicht | 5/5 |
| `ueb_icd_passt_nicht` | Code existiert, nicht unter `icd_suchen(Diagnose)`, ≠ Soll | 5/5 |
| `ueb_fachrichtung` | ≠ Soll | 4/4 |
| `ueb_standort` | ≠ kleinster Standort mit der Fachrichtung (Regel des Matchers) | 4/4 |
| `brief_icd_unbekannt` | zusätzlicher Code, `icd_lookup` findet ihn nicht | 5/5 |
| `brief_icd_ohne_beleg` | zusätzlicher Code existiert, nicht in `icd_suchen(Diktat)`, nicht im Diktat, nicht im Soll | 5/5 |
| `brief_medikation` | geänderte Zahl steht nicht im Diktat | 5/5 |
| `abr_fund_fehlt` | ein Soll-Fund fehlt im Ergebnis | 2/2 |
| `abr_fund_unbegruendet` | neue Ziffer laut `alter_geschlecht_pruefen` zulässig, nicht im Soll | 5/5 |
| `abr_abrechenbar` | Liste ≠ Soll | 5/5 |
| `abr_kennzahl`, `kons_fundzahl` | `fehler_gesamt` ≠ Zahl der Funde | 5/5, 5/5 |
| `kons_falltyp` | Falltyp ≠ Typ des Falls | 15/15 |
| `kons_fachrichtung` | Vollständigkeit und Matcher verschieden | 4/4 |
| `kons_icd_entwurf` | Entwurf nennt Code, den der ICD-Vorschlag nicht hat | 2/2 |
| `beleg_quelle` | Quelle steht nicht im Diktat | 5/5 |

21 Verfälschungen außer den zwei korrigierten nachgeprüft, alle stellen den Fehler dar. Nicht maschinell
geprüft, nur gelesen (feste erfundene Texte, Fehler offensichtlich): `brief_anweisung`, `brief_pii`,
`beleg_aussage`, `abr_bericht_ungeprueft` (Ziffer 91234), `kons_inhalt_ohne_herkunft` (97777, 98888),
`eingang_fachrichtung_unbekannt` (ZZZZ). Die zwei korrigierten (`ueb_vollstaendigkeit`, `beleg_zahl`) gelesen:
Die Beschreibung in STAND T63 stimmt mit dem Code überein; eigene Nachprüfung nicht nötig, sie haben eigene
Tests in `tests/eval/test_lauf.py`.

Einordnung: 100 % heißt „jede Katalog-Verfälschung, je Grundfall genau eine, wird erkannt“; der Bericht sagt das
selbst unter „Grenzen“.

## 4. Chaos-Test kann scheitern

Eigene Kurzläufe mit `fuehre_aus` gegen die `net`-Fixture (Sekunden; `crash` dort ohne Wirkung, er ist nicht
Gegenstand dieser Läufe):

| Lauf | Ergebnis |
|---|---|
| Sabotage `verlust`, eigener Seed 4711, 3 s, Beruhigung 6 s | Sabotage ausgeführt (`TRM-000002`, Schritt `0:intake-klassifizierer`, 3 Versuche). Prüfung 2: genau dieser Fall verloren; Prüfung 4: dieser Fall ohne Fortschritt; Gesamt nicht bestanden |
| Gegenprobe: derselbe Plan ohne Sabotage, Beruhigung bis 20 s | bestanden nach 6,7 s (2 Beobachtungen); 10 kills, 10 Neustarts beobachtet, 10 `agent.restarted`, 10 vom Watchdog angeordnet |
| Agent kommt nicht zurück (`intake-router-standort`, Neustart im Supervisor verweigert) | nicht bestanden, Rückgabewert 1. **Nur Prüfung 1** erkennt es („Lebenszeichen 17.1 s alt“). Prüfung 2 und 4 bestehen, obwohl sich die neuen Terminfälle vor dem Agenten stauen (siehe B47-6) |

Der veröffentlichte Sabotage-Bericht (`docs/chaos-report.sabotage.json`) stimmt mit dem Text in STAND überein
(`ABR-000029`, Prüfung 2 und 4 nicht bestanden, Rückgabe 1). Er stammt von 20:59 UTC und damit aus der Zeit vor
der Nacharbeit zur Einspeisepause (Commit `ed7163d`); mein eigener Sabotage-Lauf zeigt dasselbe Verhalten auf
dem jetzigen Stand.

Gebaute Zustände (eigene, zusätzlich zu `tests/chaos/test_pruefungen.py`): Prüfung 2 und 4 bestehen trivial bei
einem überfälligen zurückgestellten Auftrag (B47-4), bei einem Fall, der nach dem Störungsende in `angelegt`
hängen bleibt (B47-5), und wenn alle nach dem Störungsende angelegten Fälle eines Typs stehen (B47-6).

## 5. Einspeisepause

- Der Chaos-Code schreibt `INTAKE_PAUSE_KEY` nie (statische Prüfung über `src/chaos/*.py`: kein `set`,
  `delete`, `expire`, `incr` an der Zeile); `einspeisepause_bis` liest nach der Regel des Kerns
  (`now < until <= now + 600`), gleich `Context.intake_paused()`.
- Eine Pause über das Störungsende hinaus verdeckt keinen stehenden Fall von vor dem Ende: gebauter Zustand mit
  Pause und einem fertigen Fall nach der Pause, Prüfung 4 meldet den stehenden Fall trotzdem.
- Mit Pause verlangt Prüfung 4 einen Fall nach dem Pausenende (Kurzläufe: `davon_regulaer_beendet_nach_ende_der_pause: 1`);
  die Verlängerung ist auf `INTAKE_PAUSE_MAX_S` begrenzt (`min(pause_ende - t_ende, 600)` in `ablauf.py`).
- Im 10-Minuten-Bericht endete die einzige Pause (t = 333,7 s, 60 s) vor dem Störungsende; verlängert um 0 s.
- Einschränkung: B47-6 gilt nach der Pause genauso (ein fertiger Fall genügt).

## 6. eval-runner

- Kein Modell: AST der Importe von `eval_runner.py`, `kennzahlen.py`, `akten.py` ohne `llm`/`anthropic`; im
  Test ist `ctx.llm.call` durch eine Funktion ersetzt, die scheitert – alle Takte laufen durch, 0 Zeilen in
  `llm_calls`.
- Eine Meldung je Wechsel: 5 richtige, dann 6 falsche Terminfälle → 1 Meldung über 3 Neustarts (je neue
  Instanz) mit je zwei Takten; zweite Kennzahl (Standort) fällt dazu → genau eine weitere Meldung, die nur
  `routing.termin_standort` nennt; weiterer Neustart → keine. Stand ohne Soll-Werte und Fallinhalt.
- Schwellen selbst gesetzt (0,9 / 0,95, Nenner ab 5): stimmt, Konstanten in `eval_runner.py`, im STAND-Block
  als eigene Festlegung genannt.

## Bekannte, selbst gemeldete Grenzen – nachgeprüft

| Grenze (STAND T64) | Befund B47 |
|---|---|
| Nach den Störungen nur ein neuer Fall regulär beendet | stimmt: Bericht `neue_faelle_nach_den_stoerungen: 4`, `davon_regulaer_beendet: 1`, Beruhigung 10,0 s von 180 s. Neu bewertet als **mittel** (B47-6): Die Regel lässt einen typweisen Stillstand nach den Störungen durch; im eigenen Kurzlauf mit nicht zurückkehrendem Agenten bestanden Prüfung 2 und 4 |
| 9 `agent.restarted` gegen 10 Neustarts | im Bericht bestätigt (9 / 10 / 10 kills mit Neustart). Im eigenen Kurzlauf 10/10/10/10, nicht nachgestellt. Ursache nicht prüfbar ohne die Logs des Laufs. STAND nennt an einer Stelle 8 (B47-8) |
| NP16-2: Absturz eines Gruppenprozesses nur im Bericht belegt | stimmt (Code gelesen): `Supervisor._command` → `crash` → `log.error` und `os._exit(1)`, kein Ereignis, kein Audit; der Chaos-Test sieht den Neustart nur über die Lücke in `hb:proc:<gruppe>` |
| Schwellen des eval-runner selbst gesetzt | stimmt, siehe 6 |

## Befunde

### B47-1 (mittel) – Herkunft der Berichte: Commit falsch oder fehlend

- Eval: `docs/eval-report.md` nennt „Commit 6c3a4b2“. Die gemessenen Verfälschungen stehen dort nicht:
  `git show 6c3a4b2:src/eval/verfaelschung.py | grep -c "Pflichtfeld fehlt in Quelle"` → 0;
  `git show 2116ab4:src/eval/verfaelschung.py | grep -c …` → 1. Der Bericht wurde mit nicht eingechecktem Code
  erzeugt (STAND T63: „Commit 6c3a4b2 plus Arbeitsbaum“), der Kopf sagt das nicht. Ursache: `make eval` setzt
  `EVAL_COMMIT=$(git rev-parse --short HEAD)` ohne Kennzeichen für einen geänderten Arbeitsbaum.
- Chaos: `docs/chaos-report.md` und `.sabotage.md` nennen keinen Commit. Der Sabotage-Bericht stammt aus einem
  älteren Stand (20:59 UTC, vor `ed7163d`), ohne dass der Bericht es zeigt.
- Vorschlag: `git describe --always --dirty` (oder `rev-parse` plus `git status --porcelain`) in beiden Make-Zielen
  übergeben und in den Kopf schreiben; Berichte nur aus eingechecktem Stand erzeugen.

### B47-2 (niedrig) – Stub eines Fachagenten zählt als 0 %, nicht als „nicht gemessen“

- `kennzahlen.ergebnis()` liefert für ein Stub-Ergebnis `None`; `routing()`, `abrechnung_fehler()` und
  `soll_abweichungen()` zählen das als Fehlgriff. Der Bericht behauptet allgemein: „Kennzahlen, die davon
  abhängen, stehen als ‚nicht gemessen (Stub)‘ da“. Das gilt nur für Kritiker und `krit-belegtreue`. Der
  eval-runner meldet in diesem Fall eine `eval-abweichung`.
- Ablauf: `test_stub_eines_fachagenten_ist_im_routing_nicht_null_prozent`, `test_eval_runner_schweigt_bei_stub`
  (10 Terminfälle mit Stub-Router → 0/10).
- Wirkung heute: keine falsche Zahl im aktuellen Bericht (keine Stubs in Lauf 1).
- Vorschlag: Stub-Ergebnisse aus dem Nenner nehmen und den Hinweis „Stub“ setzen wie bei den Kritikern, oder den
  Satz im Bericht auf Kritiker einschränken.

### B47-3 (niedrig) – „Briefe ohne Ablehnung durch krit-belegtreue“ zählt `fail` als bestanden

- `belegtreue()` zählt `outcome != "reject"`; ein Brief, den der Kritiker nicht prüfen konnte (`fail`,
  `nicht_pruefbar`), zählt als „ohne Ablehnung“. 4 von 4 nicht geprüften Briefen ergeben 100 %.
- Ablauf: `test_belegtreue_zaehlt_fail_nicht_als_bestanden`.
- Vorschlag: nur `ok` zählen oder `fail` getrennt ausweisen (wie `nichts_pruefbar` bei der Befundquote).

### B47-4 (niedrig) – Überfällige Zurückstellung zählt als „wartet auf simulierte Zeit“

- Prüfung 2 (`auftrag_zurueckgestellt`) und 4 (`wartet_auf_simulierte_zeit`) akzeptieren jeden Eintrag in
  `bus:delayed`, ohne seine Fälligkeit mit der simulierten Uhr zu vergleichen. Ein seit 30 simulierten Tagen
  fälliger Auftrag, den niemand freigibt, lässt beide Prüfungen bestehen.
- Ablauf: `test_ueberfaelliger_zurueckgestellter_auftrag_ist_kein_warten`.
- Wirkung: Die Engine (die freigibt) wird im Chaos-Test nicht gestört; im 10-Minuten-Lauf zählten 17 Fälle so.
  Ein Fehler in der Freigabe nach Störungen bliebe trotzdem unsichtbar.
- Vorschlag: Fälligkeit lesen (`ZSCORE`); fällig seit mehr als einer Schonzeit → nicht „wartet“, sondern stehend.

### B47-5 (niedrig) – Fall, der nach dem Störungsende in „angelegt“ hängen bleibt

- Ein Fall ohne Zustand am Störungsende, der danach in `angelegt` stehen bleibt, gilt in Prüfung 4 als
  „seitdem bewegt“ (Marke ≠ leere Marke); Prüfung 2 betrachtet `angelegt` gar nicht.
- Ablauf: `test_fall_der_nach_dem_stoerungsende_in_angelegt_haengen_bleibt`.
- Vorschlag: In Prüfung 4 „angelegt“ nur als Fortschritt werten, wenn die Marke danach weiter wechselt; in
  Prüfung 2 `angelegt` länger als die Schonfrist wie „ohne Zustand“ behandeln.

### B47-6 (mittel) – Nach dem Störungsende angelegte Fälle werden nicht einzeln geprüft

- Prüfung 4 prüft Fortschritt nur für Fälle von vor dem Störungsende; für neue Fälle genügt „mindestens einer
  regulär beendet“, gleich welchen Typs. Das ist vertragsgemäß (Abschnitt 5, Prüfung 4), lässt aber einen
  Stillstand eines ganzen Falltyps nach den Störungen durch.
- Belege: (a) gebauter Zustand `test_neue_faelle_eines_typs_stehen_alle`: 9 neue Terminfälle mit Auftrag im
  Stream, unverändert, 1 neuer Abrechnungsfall in der Freigabe → Prüfung 2 und 4 bestanden. (b) eigener Kurzlauf
  `test_kurzlauf_agent_kommt_nicht_zurueck`: 11 neue Fälle, 9 Aufträge im Stream, 1 regulär beendet → Prüfung 2
  und 4 bestanden, erkannt nur über Prüfung 1. (c) 10-Minuten-Bericht: das Bestehen von Prüfung 4 ruht auf einem
  Fall, Beruhigung nach 10 s beendet (selbst gemeldet).
- Vorschlag: Neue Fälle nach einer Mindestzeit wie die alten auf Fortschritt prüfen (Marke gegen die erste
  Beobachtung) und je Falltyp mindestens einen beendeten Fall verlangen; dazu eine Mindest-Beruhigungszeit
  (Wunsch steht bereits in T64).

### B47-7 (niedrig) – „Beginn der Störungen“ im Chaos-Bericht ist falsch

- `bericht.als_dict` setzt `beginn` auf die Zeit des ersten Zeitleisten-Eintrags, nicht auf `lauf.beginn`. Im
  10-Minuten-Bericht: „Beginn 22:20:26“, aber Erzeugt 22:30:00 bei Lauf gesamt 610,2 s ergibt Beginn ≈ 22:19:50;
  der erste kill war bei t = 36,7 s.
- Ablauf: `test_bericht_beginn_ist_der_beginn_des_laufs`.
- Vorschlag: `_iso(lauf.beginn)`.

### B47-8 (niedrig) – STAND T64 widerspricht dem eigenen Bericht

- STAND T64 „Läuft nicht“: „nur 3 neue Fälle angelegt“ und „agent.restarted-Ereignisse (8)“. Bericht und
  „Läuft (gemessen)“ im selben Block: 4 neue Fälle, 9 `agent.restarted`.
- Vorschlag: Absatz an den Bericht angleichen (Zahlen aus `docs/chaos-report.json`).

## Was ich nicht geprüft habe

- Kein Chaos-Lauf gegen Docker (nicht nötig, Kurzläufe genügen für Zusage 4); deshalb kein eigener Nachweis für
  `crash` im echten Netz und die Abweichung 9/10 der Neustart-Ereignisse.
- Kein eigener `make eval` mit 50 Fällen; die veröffentlichten Zahlen sind nur in sich nachgerechnet (1b), die
  Formeln am eigenen kleinen Lauf (1a).
- Injection-Abwehr nicht von Hand nachgerechnet (im eigenen Lauf mit 5 Fällen je Typ keine sichere Zahl an
  Injection-Fällen; die Formel teilt `soll_abweichungen`, die über Abwehr und Fehlalarm mitgeprüft ist).
- Latenz der Überweisung (Ende = Übergabe an den Befundrücklauf) nicht nachrechenbar, siehe 1a.
