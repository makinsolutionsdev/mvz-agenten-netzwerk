# Bericht B47 – Prüfung Messung (Eval T63, Chaos-Test T64)

Prüfer: B47, unabhängig, nichts davon gebaut. Stand: main, HEAD `d005c06`, 2026-12-18. Maßstab: Vertrag Phase 4,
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
- Befehl und Datum stehen in beiden Berichten. **Commit:** Eval-Bericht nennt `35f4bb8`, gemessen wurde mit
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
der Nacharbeit zur Einspeisepause (Commit `d005c06`); mein eigener Sabotage-Lauf zeigt dasselbe Verhalten auf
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

- Eval: `docs/eval-report.md` nennt „Commit 35f4bb8“. Die gemessenen Verfälschungen stehen dort nicht:
  `git show 35f4bb8:src/eval/verfaelschung.py | grep -c "Pflichtfeld fehlt in Quelle"` → 0;
  `git show 77a14ac:src/eval/verfaelschung.py | grep -c …` → 1. Der Bericht wurde mit nicht eingechecktem Code
  erzeugt (STAND T63: „Commit 35f4bb8 plus Arbeitsbaum“), der Kopf sagt das nicht. Ursache: `make eval` setzt
  `EVAL_COMMIT=$(git rev-parse --short HEAD)` ohne Kennzeichen für einen geänderten Arbeitsbaum.
- Chaos: `docs/chaos-report.md` und `.sabotage.md` nennen keinen Commit. Der Sabotage-Bericht stammt aus einem
  älteren Stand (20:59 UTC, vor `d005c06`), ohne dass der Bericht es zeigt.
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

---

# Nachprüfung (2026-12-18, main bei `80c2780`, während des Laufs `7c18e59`)

Auftrag: Behebungen von B44 (`2c04076`), B45 (`caf0f3e`), Makefile (`e240d7e`) unabhängig nachprüfen, Umgehungen
versuchen, Abweichung der Neustart-Ereignisse klären. Bestehende Testdateien unverändert; neu:
`test_b47_nach_behebungen.py` (positive Fassungen), `test_b47_nach_umgehungen.py`, `test_b47_nach_neustarts.py`.

Lauf (Befehl in README): **ruff sauber; 7 failed, 31 passed, 4 xfailed in 77.75s**. Die 7 „failed“ sind genau
die sieben strikten xfail-Tests der ersten Runde, alle als `XPASS(strict)` (B47-2 ×2, B47-3, B47-4, B47-5,
B47-6, B47-7): Die Mängel bestehen in der gebauten Form nicht mehr. Ihre positiven Fassungen in
`test_b47_nach_behebungen.py` bestehen (7 passed). Die 4 xfail sind neue Befunde (B47-10 bis B47-13).

## Je Befund

| Befund | Urteil | Beleg |
|---|---|---|
| B47-1 Commit | **teilweise** | Kennung im Kopf beider Berichte, `-dirty` bei geänderter Datei unter `src/`, `data/`, `Makefile` (im Wegwerf-Klon nachgestellt, siehe B47-9). Neue, nicht eingecheckte Dateien erkennt sie nicht (B47-9). Eval-Bericht steht auf `e240d7e`; seitdem geändert: Kritiker (`038baaa`, `2e903ce`), Orchestrator, Engine. Die Kritiker-Befundquote im Bericht misst also nicht den Endstand |
| B47-2 Stub = 0 % | **behoben**, Rest B47-13 | Routing, Falltyp, Matcher, Injection, Korrektur selbst: Stub → aus dem Nenner, „nicht gemessen (Stub)“; eval-runner schweigt. Nicht erfasst: Stub eines vorgelagerten Abrechnungsprüfers |
| B47-3 `fail` als bestanden | **behoben** | nur `ok` zählt, `fail` getrennt unter `kritiker_nicht_pruefbar` |
| B47-4 überfällige Zurückstellung | **behoben** | Fälligkeit gegen `now_sim`; Toleranz 60 echte Sekunden × Zeitfaktor (10 080 simulierte s im Bericht). Die Engine gibt alle 0,5 s frei; 60 s sind großzügig, decken aber nur Ausfälle der Freigabe ab, die mehr als 60 s vor der Prüfung begannen (Grenze, kein eigener Befund) |
| B47-5 hängt in `angelegt` | **behoben** | Prüfung 2 meldet `angelegt` über der Schonfrist (45 s), Prüfung 4 jeden alten Fall in `angelegt` |
| B47-6 neue Fälle nicht einzeln geprüft | **teilweise** | Regel vorhanden (neue Fälle ab 60 s unverändert = stehend; mind. 3 neue regulär beendet). Im 10-Minuten-Lauf greift sie nicht, weil die Beruhigung nach 10 s endet (B47-10) |
| B47-7 Beginn | **behoben** | Kopf nennt „Beginn des Laufs (t = 0)“ und „erstes Störereignis“ getrennt |
| B47-8 STAND | **behoben** | STAND T64 nennt 4 neue Fälle und 9 Ereignisse wie der alte Bericht |

## Umgehungsversuche

- **B47-1, `-dirty`:** im Wegwerf-Klon unter dem Scratchpad (kein Eingriff ins Repo) die Makefile-Formel
  ausgeführt: sauber → `80c2780`; Zeile an `src/eval/kennzahlen.py` → `80c2780-dirty`; Änderung an
  `data/knowledge/*` → `-dirty`; an `Makefile` → `-dirty`; vorgemerkt (staged) unter `src/` → `-dirty`; Änderung
  unter `docs/` → ohne Kennzeichen (gewollt); **neue, nicht eingecheckte Datei `src/eval/neu_b47.py` → ohne
  Kennzeichen** (B47-9).
- **B47-6, neuer Fall, der sich nur scheinbar bewegt:** Die Prüfung vergleicht `updated_real`; ein Fall, dessen
  Zustand ohne Fortschritt neu geschrieben wird, gälte als bewegt. Im Code schreibt nur die Engine den Zustand,
  und nur bei Schrittwechseln; ich habe keinen Weg gefunden, der `updated_real` ohne Fortschritt erneuert. Nicht
  als Befund gewertet.
- **B47-6, Schwellen 60 s / 3 Fälle:** Mit den Werten des 10-Minuten-Laufs bestehen Prüfung 2 und 4, wenn neun
  neue Terminfälle seit ihrer Anlage stehen und drei neue Abrechnungsfälle in der Freigabe liegen, sobald die
  neuen Fälle jünger als 60 s sind. Die Beruhigung endet nach zwei bestandenen Beobachtungen; im Bericht nach
  10,1 s. Gegenprobe: dieselben Fälle 70 s nach Störungsende → Prüfung 4 meldet alle neun (B47-10).
- **Ausnahme „Warteschlange eines tätigen Agenten“ (300 s):** Ein Auftrag, der einem Verbraucher zugestellt
  wurde, der danach verschwand (kill mitten im Schritt), steht in der Pending-Liste und damit „im Stream“. Ist der
  Agent anderweitig tätig, gilt der seit 200 s unveränderte Fall als wartend; Prüfung 2 zählt ihn ebenfalls als
  „Auftrag im Stream“. Genau diesen Fehler (Zustellung geht beim kill verloren) soll der Test finden. Gegenprobe:
  nach 310 s wird er gemeldet (B47-11).
- **B47-2, vorgelagerter Stub:** `abr-korrektur-vorschlag` führt die Funde von fünf Prüfern zusammen. Ist
  `abr-doppelabrechnung` ein Stub, ergibt die Doppelabrechnung Recall 0/5 = 0,0 % statt „nicht gemessen“
  (B47-13).

## Punkt 3: 4 `agent.restarted` gegen 9 angeordnete Neustarts

**Ursache: Zählung im Bericht, keine verlorenen Ereignisse.** `_ereignisse` (`src/chaos/ablauf.py`) zählt am
Ende des Laufs die Einträge in `stream:events` seit `t0`. Der Audit-Logger kürzt diesen Stream alle 10 s auf die
neuesten `KEEP_NEWEST = 2000` Einträge, sobald alle Gruppen gelesen haben (`audit_logger.trim`). Im Bericht steht
also nur der Rest des Streams.

Belege aus `docs/chaos-report.json` (`9036fe0`):
- Summe aller gezählten Ereignisse 2064 (≈ Grenze 2000 plus Zuwachs seit der letzten Kürzung).
- `case.created` 103, angelegt wurden im Test 143 Fälle.
- `agent.stale` 4 und `agent.restarted` 4 gehören zu den letzten vier Kills (t = 312,4 / 314,4 / 454,4 / 477,2 s).
  Die sechs früheren fehlen.
- Erwartet wären 10 `agent.restarted`: 9 vom Watchdog angeordnet und 1 Selbstheilung des Watchdogs durch den
  Supervisor (`_heal_watchdog`, kill bei t = 142,5 s). Diese ist ein Neustart ohne Anordnung des Watchdogs.
- Das erklärt auch die älteren Zahlen. Sabotage-Lauf (kurz, Stream nicht gekürzt): 11 Ereignisse = 10
  Anordnungen + 1 Selbstheilung (Watchdog-kill bei t = 22,7 s). Früherer 10-Minuten-Lauf: 9 statt 10, durch die
  Kürzung.
- `restart()` meldet bei jedem Neustart auf Befehl, außer wenn der Agent nicht startet. Dann meldet es
  `ops.alert` „neustart-gescheitert“.
- Nachgestellt mit der `net`-Fixture (`test_b47_nach_neustarts.py`, `audit_keep_newest = 40`): Kurzlauf mit 10
  Kills.
  - Bericht: `neustarts_ereignis_agent_restarted = 0` und `case.created = 4`.
  - Audit-Trail im selben Lauf: 10 `agent.restarted`.
  - Watchdog: 10 Anordnungen, 10 beobachtete Neustarts.

Das betrifft den ganzen Block `betrieb.ereignisse` des Berichts, nicht nur die Neustarts (B47-12).

## Neue Befunde

### B47-9 (niedrig) – `-dirty` übersieht neue, nicht eingecheckte Dateien
- `git diff --quiet HEAD` sieht keine unversionierten Dateien. `make chaos` baut das Image mit `COPY . .`, und
  `make eval` hängt den Arbeitsbaum ein. Eine neue Datei unter `src/` wirkt also mit, ohne dass die Kennung es
  zeigt.
- Kopf und Docstrings nennen `git describe --dirty`, das Makefile nutzt `git diff`. Auch `describe` übersieht
  neue Dateien.
- Ablauf: Klon, `echo x=1 > src/eval/neu.py`, Formel aus dem Makefile → Kennung ohne `-dirty`.
- Vorschlag: zusätzlich `git ls-files --others --exclude-standard -- . ':(exclude)docs'` prüfen; Text an die
  Formel angleichen.

### B47-10 (mittel) – Die Beruhigung endet, bevor neue Fälle als stehend gelten können (Rest von B47-6)
- Neue Fälle gelten erst nach 60 s ohne Änderung als stehend. Die Beruhigung endet schon nach zwei bestandenen
  Beobachtungen (5 s Abstand), im Bericht nach 10,1 s. Alle neuen Fälle sind dann jünger als 60 s. Es bleibt die
  Bedingung „3 neue Fälle regulär beendet, gleich welchen Typs“. Der Stillstand eines ganzen Falltyps nach den
  Störungen fällt also im 10-Minuten-Lauf weiterhin nicht auf.
- Ablauf: `test_neue_faelle_stehen_seit_dem_ende_der_stoerungen_beruhigung_10_s`, mit Gegenprobe nach 70 s.
- Vorschlag (eine der beiden Regeln):
  - Vorzeitiges Ende erst, wenn jeder neue offene Fall älter als `stillstand_s` oder beendet ist. Das ist eine
    Mindest-Beruhigung von `stillstand_s`.
  - Je Falltyp, der nach den Störungen angelegt wurde, mindestens einen regulär beendeten Fall verlangen.

### B47-11 (mittel) – Die Ausnahme „Warteschlange eines tätigen Agenten“ verdeckt eine hängende Zustellung
- Prüfung 4 nimmt einen unveränderten Fall bis 300 s aus, wenn sein Auftrag „im Stream“ liegt und der Agent
  tätig ist. „Im Stream“ umfasst auch Aufträge, die einem anderen Verbraucher zugestellt und nie bestätigt
  wurden (Pending-Liste). Prüfung 2 zählt sie ebenso.
- Ein kill mitten im Schritt, nach dem der Auftrag nicht zurückgeholt wird, bleibt so bis 300 s unentdeckt. Im
  10-Minuten-Lauf liegen 5 der 10 Kills in den letzten 300 s der Störungen.
- Vor der Behebung hätte Prüfung 4 einen solchen alten Fall gemeldet; die Ausnahme ist neu.
- Ablauf: `test_haengender_auftrag_bei_taetigem_agenten`, mit Gegenprobe nach 310 s.
- Vorschlag: Die Ausnahme nur für Aufträge gelten lassen, die noch nicht zugestellt sind (Rückstau). Bei
  zugestellten Aufträgen die Leerlaufzeit aus `XPENDING` gegen die Zurückhol-Schwelle der Agenten prüfen.

### B47-12 (mittel) – Ereigniszahlen im Chaos-Bericht zählen nur den nicht gekürzten Rest von `stream:events`
- Ursache und Belege: siehe Punkt 3.
- Wirkung: `neustarts_ereignis_agent_restarted` und alle Werte unter `ereignisse` (z. B. `case.created`,
  `step.completed`) sind im 10-Minuten-Lauf zu klein. Der Bericht stellt sie als Zahlen des Laufs dar.
- Ablauf: `test_bericht_zaehlt_alle_neustart_ereignisse_des_laufs`.
- Vorschlag: aus dem Audit-Trail zählen (`SELECT action, COUNT(*) FROM audit WHERE ts_real >= t0 GROUP BY
  action`). Er ist dauerhaft und dedupliziert über die Stream-ID. Dazu die Selbstheilung des Watchdogs getrennt
  ausweisen.

### B47-13 (niedrig) – Stub eines vorgelagerten Abrechnungsprüfers ergibt 0 % (Rest von B47-2)
- `abrechnung_fehler` prüft nur `abr-korrektur-vorschlag` auf Stub. Ist einer der fünf Prüfer davor ein Stub,
  zählt dessen Fehlerart als verfehlt.
- Ablauf: `test_stub_eines_vorgelagerten_abrechnungspruefers` (0/5 = 0,0 %).
- Vorschlag: Fehlerart → zuständiger Prüfer; die Art bei Stub aus dem Nenner nehmen.
- Heute ohne Wirkung, weil keine Abrechnungsprüfer Stubs sind.

## Reicht das Vorgehen des Leads?

- Den 10-Minuten-Lauf am Ende auf dem Endstand zu wiederholen ist nötig. Es reicht aber nur, wenn vorher B47-12
  behoben ist, sonst stimmen die Ereigniszahlen wieder nicht. Ohne B47-10 und B47-11 beruht das Bestehen von
  Prüfung 4 weiter auf schwachen Bedingungen.
- **Auch der Eval-Bericht muss auf dem Endstand neu laufen:** Er steht auf `e240d7e`, seitdem haben sich alle
  drei geänderten Kritiker und der Orchestrator geändert. Die Kritiker-Befundquote gilt also nicht für den
  ausgelieferten Code.
- Den Sabotage-Bericht (`2e903ce`) halte ich für ausreichend: Seitdem hat sich nur `src/` außerhalb des
  Chaos-Codes geändert, und mein eigener Sabotage-Kurzlauf auf dem jetzigen Stand erkennt den Verlust weiterhin.

## Urteil aus Sicht Messung

**Zustimmung zu Phase 4 nur unter Bedingungen.**

Bedingungen vor dem Abschluss:
1. B47-12 beheben. Ein veröffentlichter Bericht darf keine zu kleinen Ereigniszahlen als Zahlen des Laufs
   ausweisen.
2. Eval und 10-Minuten-Chaos-Lauf auf dem eingecheckten Endstand neu erzeugen, beide Köpfe ohne `-dirty`.

Bleiben B47-9, B47-10, B47-11 und B47-13 offen, müssen sie in der README unter „Grenzen“ stehen:
- Die Commit-Kennung erkennt keine neuen, nicht eingecheckten Dateien.
- Prüfung 4 erkennt einen Stillstand neuer Fälle erst nach 60 s; die Beruhigung endet aber meist früher.
- Ein zugestellter, nicht bestätigter Auftrag gilt bei tätigem Agenten bis 300 s als Warten.
- Der Stub eines vorgelagerten Abrechnungsprüfers zählt als 0 %.

---

# Schlussprüfung (2026-12-18, main bei `05fb4f8`, während des Laufs `6855b8b`, nur Dokumente dazwischen)

Lauf (Befehl in README): **ruff sauber; 11 failed, 35 passed in 101.88s**. Die 11 „failed“ sind die strikten
xfail-Tests der ersten Runde und der Nachprüfung (B47-2 ×2, B47-3, -4, -5, -6, -7, -10, -11, -12, -13). Alle
melden `XPASS(strict)`, alle Mängel sind in der gebauten Form behoben. Ihre positiven Fassungen bestehen:
`test_b47_nach_behebungen.py` (7) und neu `test_b47_schluss_behebungen.py` (4). Alle übrigen Tests bestehen,
darunter die drei Chaos-Kurzläufe, die Handrechnung und die Test-Kritiker.

## Je Befund

| Befund | Urteil | Beleg |
|---|---|---|
| B47-1 | behoben | beide Berichte auf `d896d8b`, ohne `-dirty`; der Kopf beschreibt die Prüfung jetzt neutral |
| B47-2, B47-13 | behoben | XPASS; vorgelagerter Abrechnungsprüfer als Stub → „nicht gemessen“ |
| B47-3 bis B47-8 | behoben | wie in der Nachprüfung, unverändert XPASS |
| B47-9 | behoben | siehe Ablauf unten |
| B47-10 | behoben | Prüfung 4 besteht erst nach `stillstand_s` (60 s) Beobachtung; Bericht: Beruhigung 60,2 s, 12 Beobachtungen |
| B47-11 | behoben | zugestellte Aufträge über `XPENDING`; in Arbeit nur bei eigenem Verbraucher und Leerlauf < 60 s |
| B47-12 | behoben | Zählung aus `audit`; Kurzlauf mit gekürztem Stream: Bericht 10 = Audit 10 = Watchdog 10 |

Ablauf zu B47-9 (Wegwerf-Klon unter dem Scratchpad, danach gelöscht): Die Formel aus dem Makefile wurde über
eine zusätzliche Make-Datei außerhalb des Klons ausgegeben. Ergebnisse:
- sauber → `05fb4f8`
- neue Datei unter `src/` → `-dirty`
- geänderte Datei unter `src/` → `-dirty`
- neue Datei unter `data/knowledge/` → `-dirty`
- neue Datei unter `playbooks/` → `-dirty`
- neue Markdown-Datei im Wurzelordner → `-dirty`; vorsichtig, ausgenommen sind nur STAND, README, CLAUDE
- neue Datei unter `docs/` → ohne Kennzeichen, gewollt

## Die drei Abweichungen von B45

1. **„Wartet auf simulierte Zeit“ zählt je Typ wie beendet: angemessen.**
   - Eine Überweisung schließt erst nach 14 simulierten Tagen. Bei Zeitfaktor 168 sind das rund 2 echte Stunden,
     also weit jenseits jeder Beruhigung.
   - Dass dieses Warten echt ist, sichert die Überfällig-Prüfung (B47-4): Ein Auftrag, der mehr als 60 echte
     Sekunden über seiner Fälligkeit liegt, zählt nicht als Warten.
   - Restrisiko: Ein Typ, dessen neue Fälle alle wegen eines fehlerhaften Defer weit in die Zukunft
     zurückgestellt werden, gälte als erreicht. Das ist ein fachlicher Fehler und kein Ausfall; der Chaos-Test
     muss ihn nicht finden.
2. **Zugestellte Aufträge nach 60 s statt nach der Zurückhol-Schwelle: angemessen.**
   - Die Abweichung fällt zur strengen Seite aus: Ein Schritt, der länger als 60 s läuft, würde als hängend
     gemeldet (Fehlalarm), nicht verdeckt.
   - Im Mock dauert kein Schritt annähernd so lange. Im Live-Betrieb mit langsamen Modellaufrufen könnte der Test
     fälschlich scheitern. Das gehört in die Grenzen.
3. **Regel je Typ erst ab einer Beruhigung von mindestens 60 s: angemessen.**
   - Betrifft nur Kurzläufe in Tests. `make chaos` nutzt höchstens 180 s; im Bericht steht
     `je_falltyp_ein_beendeter_neuer_fall: true`.

## Die Berichte, kritisch gelesen

**Chaos (`docs/chaos-report.*`, `d896d8b`, bestanden)**
- **Kopf.** Commit, Befehl, Seed, Beginn des Laufs und erstes Störereignis stehen getrennt da.
  - Störungen 600,3 s + Beruhigung 60,2 s = 660,5 s Lauf gesamt.
  - Beginn 00:46:06 + 660,5 s ≈ 00:57:07, das entspricht „Erzeugt“.
- **Neustarts.** 10 Kills, 10 mit beobachtetem Neustart, 10 vom Watchdog angeordnet, 10 `agent.restarted`,
  0 durch Selbstheilung (der Watchdog wurde diesmal nicht gekillt), 0 Lücken im Audit.
  - Auch `agent.stale` steht bei 10.
- **Stimmige Zahlen.**
  - `step.completed` 1435 = Schritt-Ergebnisse in Prüfung 3.
  - `step.dispatched` 1454 − 1435 = 19 = zurückgestellte Aufträge in Prüfung 2 und „wartet auf simulierte Zeit“
    in Prüfung 4.
  - Bei Ende offen: 16 alte + 3 neue = 19, alle zurückgestellt und nicht überfällig.
- **Neue Fälle nach den Störungen: 20**, jeder Typ vertreten.
  - Abrechnung 7/7, Arztbrief 2/3, Termin 6/6, Überweisung 3/4 beendet oder erklärt wartend.
  - 15 sind regulär beendet. Die übrigen 2 stehen laut Statusübersicht in Rückfrage oder Eskalation, also bei
    einem Menschen.
- **Kleine Unstimmigkeit:** `case.created` ist 164, im Test angelegt wurden 161 Fälle (3 bestanden schon vorher).
  - Ursache: `audit.ts_real` ist die Schreibzeit des Audit-Logger-Eintrags, nicht die Zeit des Ereignisses.
  - Ereignisse von kurz vor `t0`, die erst danach geschrieben wurden, zählen mit. Gilt sinngemäß für alle Werte
    unter `ereignisse`.
  - Wirkung: wenige Einträge zu viel, auf die Neustarts hier ohne Einfluss. Niedrig, siehe Grenzen.

**Eval (`docs/eval-report.*`, `d896d8b`)**
- Kopf korrekt: Commit, neutraler Text zur Prüfung des Arbeitsbaums, Modus, 50 Fälle je Typ, 3 Läufe.
- Die Zahlen sind gleich wie in der ersten Runde. Bei deterministischem Mock ist das plausibel; meine
  Stimmigkeitsprüfung (716 Proben, Nenner der Dead Letter 5601) besteht weiter.
  - Kritiker 50/50, 50/50, 44/44, 50/50, 129/129, 35/35, Fehlalarm je 0.
  - Abrechnung 24/24.
  - Belege 401/401.
  - Dead Letter 0/5601.
- Auch nach den Änderungen an den Kritikern erkennt jeder Kritiker jede Katalog-Verfälschung ohne Fehlalarm. Die
  Grenze dazu („nur der Katalog, je Grundfall genau eine“) steht im Bericht.
- Live: 10 × „nicht gemessen“. Kosten als Rechenwert ausgewiesen (Test `test_bericht_benennung` besteht).

**Sabotage-Bericht (`2e903ce`) – reicht mit Hinweis.**
- Er zeigt den Kern: Der Verlust wird erkannt, Rückgabewert 1. Sein Kopf nennt den Stand ehrlich.
- Er stammt aber aus dem Chaos-Code vor `a5ffacc`: Ereignisse noch aus dem Stream gezählt, noch ohne die
  Beobachtungs-Mindestzeit.
- Mein Sabotage-Kurzlauf (Seed 4711, `test_kurzlauf_sabotage_verlust_eigener_seed`) erkennt den Verlust auf
  dem jetzigen Code: Prüfung 2 und 4 nennen genau den sabotierten Fall.
- Ein Neulauf mit `CHAOS_MINUTES=1` kostet rund zweieinhalb Minuten. Ich empfehle ihn, setze ihn aber nicht als
  Bedingung. Bleibt er aus, gehört der Hinweis in die README.

## Niedrige Punkte für die README unter „Grenzen“ (keine neuen Befunde)

- Die Ereigniszahlen im Chaos-Bericht zählen nach der Schreibzeit des Audit-Eintrags: Im Lauf auf `d896d8b`
  steht `case.created` bei 164, angelegt wurden 161 Fälle. Abhilfe wäre der Zeitstempel aus der Stream-ID
  (`dedup_key`).
- Ein zugestellter, unbestätigter Auftrag gilt nach 60 s als hängend. Im Live-Betrieb mit langen Modellaufrufen
  kann der Chaos-Test deshalb fälschlich scheitern; gemessen ist nur der Mock.
- Ein Falltyp gilt als „erreicht“, wenn ein neuer Fall dieses Typs erklärt auf simulierte Zeit wartet. Ob die
  Wartezeit fachlich richtig gesetzt ist, prüft der Chaos-Test nicht.
- Der Sabotage-Bericht stammt aus dem Chaos-Code vor der dritten Runde (`2e903ce`), falls er nicht neu erzeugt wird.
- Aus der ersten Runde unverändert: Die Kritiker-Befundquote misst nur den Katalog. Die Schwellen des eval-runner
  sind selbst gesetzt. NP16-2: Der Absturz eines Gruppenprozesses ist nur im Chaos-Bericht belegt.

## Urteil

**Zustimmung zu Phase 4 aus Sicht Messung: ja.**
- Beide Bedingungen der Nachprüfung sind erfüllt:
  - B47-12 ist behoben.
  - Eval und 10-Minuten-Chaos-Lauf stehen auf dem eingecheckten Endstand `d896d8b`, ohne `-dirty`.
- Alle Befunde B47-1 bis B47-13 sind behoben.
- Es bleiben die niedrigen Punkte oben als Vorbehalt. Sie müssen in der README unter „Grenzen“ stehen.
