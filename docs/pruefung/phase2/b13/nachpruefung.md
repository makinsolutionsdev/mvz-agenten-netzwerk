# Nachprüfung der Nacharbeit im Strang Fallstrom (Befunde B13-1 bis B13-12)

- Geprüfter Stand: Commit `711731f`, Branch `worktree-agent-a7dd29ca7123ab197`. Datum: 2026-12-17.
- Prüfer: unabhängiger Nachprüfer, nicht Autor der geprüften Dateien. Produktivcode, `tests/`, STAND.md und die
  Dateien von B13 wurden nicht verändert. Alles lief im Container; Mock-Modus, kein API-Key, kein echtes Modell.
- Eigenes Material: `docs/pruefung/phase2/b13/nach/` (Skripte), Rohergebnisse in `nach/ergebnisse/`.

**Gesamturteil: Zustimmung mit Auflagen.** Die gemeldeten Behebungen wirken. Offen bleiben zwei Restfehler am
Gold (NP13-1, NP13-2), eine im laufenden Netz nicht erreichte Rate (NP13-3) und vier Lücken in den Tests der
Autoren (NP13-4).

## Befehle

Vorspann für alle Befehle: `docker compose --profile test run --rm --no-deps -T` (kurz `DC`).

| Kürzel | Befehl |
|---|---|
| M-soll, M-icd, M-abrq, M-namen, M-takt | `DC -e PYTHONPATH=/app -e PYTHONDONTWRITEBYTECODE=1 test sh -c "cd /app && timeout 580 python docs/pruefung/phase2/b13/nach/np_messung.py <soll\|icd\|abrq\|namen\|takt>"` |
| M-alt | wie oben mit `termin_alt <pfad>`; die alte Datei stammt aus `git show a861165:src/agents/fallstrom/gen_termin.py` |
| T-eigen | `tar -C docs/pruefung/phase2/b13/nach -cf - test_np_basis.py \| DC test sh -c "<Kopie nach /tmp/app, Datei nach tests/_np13> && timeout 400 pytest -q tests/_np13 -p no:cacheprovider -rfs -s"` |
| T-b13 | Befehl aus dem README von B13, zusätzlich `nach/conftest_b13_kopie.py` als `tests/_b13/conftest.py` in der Kopie (hebt `MAX_RATE`/`MAX_BURST` an) |
| T-redis | T-b13 und T-eigen ohne `--no-deps`, mit `-e TEST_REDIS_URL=redis://redis:6379/15` |
| Mut-b13 | `mutationen.py` von B13 in der Kopie, in zwei Teilen |
| Mut-np | `nach/np_mutationen.py N1 … N18` in der Kopie (Tests der Autoren, Liste `SUITE` im Skript) |
| Mut-np-eigen | wie Mut-np mit `NP_SUITE=tests/_np13\|-k\|…` (eigene Tests) für N1, N2, N4, N5, N6, N18 |
| Live | `DASHBOARD_PORT=8084 CASES_PER_HOUR=10800 make mock`; `docker compose exec -T betrieb python - <sek> <schritt> < nach/np_live.py`; `… python - 60 < nach/np_live_llm.py`; `docker compose stop engine` / `start engine`; `make down` |
| Suite | `make test` → `837 passed, 2 skipped`; `make test-int` → `837 passed, 1 skipped, 1 xfailed`; ruff „All checks passed“ |

## Urteile je Befund

| Nr. | Urteil | Beleg (gemessen, wenn nicht anders vermerkt) |
|---|---|---|
| B13-1 | offen wie gemeldet, Zahlen bestätigt | M-icd: Überweisung 976 von 2614 Soll-Codes nur als Text, Diktat 1935 von 3867; 0 ohne Code und ohne Text. Einzelheiten unten |
| B13-2 | **behoben** | T-eigen: ohne Leser Pause bei genau der Schwelle (50 von 50), Status „Backpressure: Einspeisung pausiert“; ohne Engine-Gruppe 0 Fälle; nach Wiederanlauf 20 von 20 Fällen in 60 s. Live: Engine gestoppt → Stillstand bei Rückstau 201 nach rund 70 s, `ops:backpressure.aktiv=true`, `engster_agent="engine"`, 1 `ops.alert`; nach Start der Engine Rückstau 0 in unter 15 s, zweiter Alert (aus), kein Schwall |
| B13-3 | **behoben** | M-soll: 5000 Fälle, keine Leistung nach dem Eingang, keine außerhalb des Quartals, `payload.quartal == soll.quartal`. M-abrq: 16 Uhrstände × 1500 Fälle (Quartals- und Jahreswechsel, 29.02.2028, 29.02.2024) ohne Verstoß |
| B13-4 | **teilweise** | T-eigen: 3, 6, 6 und 8 Prozesse, bis zu 320 eingestreute abgerissene Zeilen: alle 360/720/720/960 ganzen Zeilen lesbar, keine Leerzeile; leere und fast leere Datei in Ordnung. Rest: NP13-1 und NP13-2 |
| B13-5 | **behoben** | T-eigen: Zählerverlust bei 2, 20, 500 Fällen → nächster Aufruf baut die nächste freie Nummer; 20000 vorhandene Nummern in 0,09 s übersprungen; keine Lücke, keine doppelte Nummer, auch bei zwei Läufen nach Zählerverlust und im Absturzfall. Zähler höher als die Datenbank (30 bei 20 Fällen): weiter mit 31, Nummern 21–30 bleiben leer (Beobachtung, kein Fehler der Behebung) |
| B13-6 | offen wie gemeldet, Grenze bestätigt; **Zusatz NP13-3** | M-takt (mit Leser): 30 bis 10800/h höchstens 0,06 % daneben. Darüber still zu wenig, Einzelheiten unten |
| B13-7 | **behoben** | M-abrq: Fall n über alle 16 Uhrstände gleich (0 Abweichungen nach Ausblenden der Zeitfelder), Tagesversatz 0–89 |
| B13-8 | **behoben** | M-namen: 20000 Pseudonyme des Generators von B11 ohne Doppel; 30000 über alle Generatoren ohne Doppel. Das Pseudonym verrät nur die Fallnummer, die auch in der `case_id` steht (geschlossen) |
| B13-9 | **behoben** | T-eigen: Zusatzfeld wird in drei Formen abgelehnt |
| B13-10 | **behoben** | T-eigen: kein Name der Wissensbasis als Literal im Modul von B11; geänderter Name in der Wissensbasis erscheint im Fall. Hinweis: `gen_termin.py:247` enthält `"allgemeinmedizin"` als Suchwort der Textprüfung (klein geschrieben, keine Ausgabe) |
| B13-11 | **behoben** | M-alt: 5000 Fälle alt gegen neu, 0 Unterschiede außer dem Vornamen. M-namen: kein Treffer in meiner Liste gebräuchlicher Vornamen, alle Namen mit Kunstwortstamm. Hinweis NP13-5 |
| B13-12 | **behoben** | Mut-b13: B4 und A5 werden bemerkt |

## Neue Befunde

**NP13-1 (niedrig) – `read_gold` bricht ganz ab, wenn eine Zeile mitten in einem Umlaut abreißt.**
`src/agents/fallstrom/basis.py:82-86`. Die Datei wird im Textmodus gelesen, abgefangen wird nur `ValueError` im
Schleifenkörper; `UnicodeDecodeError` entsteht beim Lesen der Zeile. Reproduktion: T-eigen,
`test_gold_abriss_mitten_in_einem_umlaut` → „'utf-8' codec can't decode byte 0xc3 in position 90“. Folge: Das ganze
Gold ist unlesbar, nicht nur die eine Zeile. `read_gold` hat in `src/` derzeit keinen Aufrufer außerhalb der Basis.
Vorschlag: binär lesen und je Zeile dekodieren, oder `errors="replace"`.

**NP13-2 (niedrig) – Fall ohne Gold bei kurzem Schreibvorgang.** `basis.py:72`. Der Rückgabewert von `os.write`
wird nicht geprüft. Reproduktion: T-eigen, `test_gold_kurzer_schreibvorgang_…` (Dateigrößengrenze im Kindprozess):
60 Bytes geschrieben, Fall `PRB-000001` angelegt, Zähler 1, kein Fehler, Gold-Zeile unlesbar. Vorschlag: Länge
prüfen und bei Abweichung Fehler werfen, bevor der Fall angelegt wird.

**NP13-3 (niedrig) – Im laufenden Netz werden 10800/h nicht erreicht, ohne Hinweis.** Live mit
`CASES_PER_HOUR=10800`: 300 Fälle in 120,2 s, das sind rund 8985/h (−17 %). Ursache gemessen: Die Grenze von
5 Modellaufrufen je Sekunde ist ausgeschöpft (300 Aufrufe in 60 s), die Generatoren bekommen davon 150. Nach dem
Wiederanlauf der Engine waren es 89 Generator-Aufrufe in 60 s. Der Status meldet nur „N Fälle erzeugt“. Die Grenze
10800/h aus B13-6 gilt also nur ohne übrige Last. Vorschlag: in README „Grenzen“ neben B13-6 nennen; Status mit
Soll-Ist-Hinweis.

**NP13-4 (niedrig) – Lücken in den Tests der Autoren.** Mut-np: 14 von 18 bemerkt. Unbemerkt: N2 (Zeilenende vor
abgerissener Zeile entfernt), N4 (Überspringen abgeschaltet), N6 (nach dem Überspringen nicht weitergezählt), N10
(Fenster 92 statt 90 Tage). N2, N4 und N6 werden von meinen Tests bemerkt (Mut-np-eigen: 5 von 6; N18 dort nicht,
aber von den Autoren). N10 fällt nicht auf, weil die Tests nur am Simulationsstart laufen; dass M-abrq es bemerkt,
ist geschlossen, nicht gemessen. Mut-b13: 31 von 32 bemerkt, 0 nicht anwendbar; unbemerkt bleibt B10 (zweite
Prüfung vor `new_case`).

**NP13-5 (Hinweis) – Zwei Kunstwörter sind nach meiner Kenntnis seltene echte Namen:** „Probert“
(`gen_termin.py:111`, `gen_ueberweisung_diktat.py:172`) und „Synthia“ (`gen_ueberweisung_diktat.py:171`). Nicht an
einer Quelle geprüft.

**NP13-6 (Hinweis) – Prüfbefehl im README von B13 läuft nicht mehr durch.** Ohne angehobene Ratengrenze (F24)
kein Ergebnis in 400 s. Die Zahl des Leads ist nur mit `conftest_b13_kopie.py` nachvollziehbar.

**NP13-7 (Hinweis) – Quartalsgrenze.** `gen_abrechnung.py:687/691`: Das Quartal wird vor dem Modellaufruf gelesen,
`eingang_sim` danach gesetzt. M-abrq: genau 1 Fall je Lauf, der um 23:59:59 am letzten Quartalstag beginnt, trägt
das Quartal vor dem Vorquartal seines Eingangs. Fachlich unschädlich.

**NP13-8 (Hinweis) – Alter.** `gen_abrechnung.py:496` rechnet nach Vertrag (Jahr des Leistungsquartals). In
5000 von 5000 Fällen ist „Jahr des Eingangs − Geburtsjahr“ um 1 größer; in 9 Fällen kippt damit das Ergebnis der
Altersprüfung. Agenten in Phase 3 müssen das Jahr aus `quartal` nehmen, nicht aus `eingang_sim`.

## Messung zu B13-1 und Empfehlung für `icd_suchen`

M-icd, 3000 Überweisungen, 3000 Diktate, 5000 Abrechnungen; `icd.json` hat 55 Einträge.

- 55 von 55 Bezeichnungen beginnen mit „Beispiel: “. Die Aussage von B11 dazu ist falsch.
- Überweisung: 2614 Fälle mit `soll.icd_code`, 1638 mit Code im Fall, **976 nur als Text**, 0 ohne beides. Der Text
  steht im Feld `diagnose`, nie im Freitext; 1073-mal mit Vorsatz „V. a. “.
- Diktat: 3867 Soll-Codes, 1932 mit Code im Text, **1935 nur als Text**, 0 ohne beides.
- Abweichung der Texte von `icd.json`: Diktat 0 von 3867 (zeichengleich im Freitext). Überweisung: von den 976
  Nur-Text-Fällen sind 561 zeichengleich, 415 weichen ab (Vorsatz). Abrechnung: alle 9361 Nennungen ohne
  „Beispiel: “, der Code steht dort aber immer dabei; das Soll enthält keine ICD-Codes.
- Suchverfahren auf den Nur-Text-Fällen: exakte Gleichheit des Feldes findet 561 von 976; nach Entfernen von
  „V. a. “ und „Beispiel:“ 976 von 976; Teilzeichenkette und Wortmenge 976 von 976 sowie 1935 von 1935 im Diktat,
  in 3000 von 3000 Diktaten genau die Soll-Menge, kein fremder Treffer.
- Verwechslungsgefahr: Wortmengen aller 55 Einträge eindeutig, keine ist Teilmenge einer anderen. Ähnlichste Paare
  nach `difflib`: N41.0/N76.0 mit 0,89, M16.9/M17.9 mit 0,82.

**Empfehlung:** Exakte Textgleichheit reicht nicht. `icd_suchen` soll normalisieren (Groß/Klein, „Beispiel:“,
„V. a.“) und dann prüfen, ob alle Wörter einer Bezeichnung im übergebenen Text vorkommen (Wortmenge; der Text darf
ein ganzer Abschnitt sein). Unscharfe Suche ist nicht nötig und wegen des Paares mit 0,89 riskant.

## Taktmessung

M-takt, Ereignisse werden gelesen, Ticks mit 0,5–0,65 s Unruhe, Fälle ist/soll:

| Rate/h | Ist / Soll | | Rate/h (10 min) | Ist / Soll |
|---|---|---|---|---|
| 30 | 60 / 60,0 | | 11000–14400 | höchstens 0,21 % daneben |
| 100 | 100 / 100,0 | | 18000 | 983 / 996,7 (−1,37 %) |
| 999 | 333 / 332,8 | | 21600 | 1043 / 1197 (−12,8 %) |
| 3600 | 1200 / 1199,3 | | 36000 | 1045 / 1993 |
| 7200 | 2400 / 2398,7 | | 72000 | 1046 / 3987 |
| 10800 | 3599 / 3598,0 | | | |

- Über der Grenze steht im Status nur „N Fälle erzeugt“. Echte Schleife (T-eigen, 14 s): 10800/h 12 von 12,
  21600/h 24 von 24, 43200/h 24 von 48.
- Ohne Leser: 3600/h und 10800/h bleiben bei 200 Fällen stehen, 30/h läuft durch (60).
- Toter Leser: Halt bei 200 ungelesenen, 0 Fälle in weiteren 6 h simulierter Zeit, Status sichtbar; nach Wiederanlauf
  10 Fälle in 30 s, kein Schwall. Nach 4 h Stillstand 4 Fälle in 10 s. Langsamer Leser (halbes Tempo, 4 h): 2599
  statt 4800 Fälle, Rückstau 199. Ein toter Leser hält die Generatoren also dauerhaft an; das ist gewollt und
  sichtbar (Status, `ops:backpressure`, `ops.alert`), live bestätigt.
- Live, 10800/h: siehe NP13-3. Gold: 373, 707 und 839 Fälle gleich 373, 707 und 839 Zeilen gleich Zählersumme.

## Soll gegen Wissensbasis

M-soll, über die Lookup-Tools nachgerechnet: Termin 5000, Überweisung 3000, Diktat 3000, Abrechnung 5000 →
0 Abweichungen. `soll.pii == []` bei Abrechnung, `korrekt_abrechenbar` stimmt.

M-namen: keine E-Mail, URL, IBAN, echte PLZ, Telefonnummer oder Titel. 9926 Versichertennummern, alle `X000…`;
987 davon mit formal gültiger Prüfziffer (Algorithmus aus dem Gedächtnis, nicht an der Quelle geprüft). Praxisnamen
nur „Synthetische Hausarztpraxis/Facharztpraxis NN“.

## Originaltests von B13

- README-Befehl unverändert: kein Ergebnis in 400 s (NP13-6).
- T-b13 (fakeredis): `9 failed, 65 passed, 1 skipped`. Die Zahl des Leads stimmt. T-redis: `9 failed, 66 passed`
  (der Zwei-Prozess-Test läuft und ist grün).
- Einordnung der 9: zwei zu B13-1 (1935 und 976, offen laut E17). Sieben Takt-Tests laufen ohne Leser und halten
  bei 200: `[999-3600]`, `[3600-3600]`, `[10800-600]`, `test_nach_rueckstau_kein_nachhol_schwall_und_gleiche_nummer`
  (nur neue Bremse) sowie `[18000-600]`, `sehr_hohe_rate[36000]`, `[72000]` (Bremse und B13-6). Der Lead zählt
  „5 Bremse + 2 B13-6“; nach meiner Zählung sind es 4 und 3, denn `[18000-600]` liegt über der Grenze.

## Hinweise ohne Nummer aus T30

- Dauerfehler in `build` ohne `ops.alert`: gilt weiter. T-eigen: 7 Versuche, 7 Fehler, 0 Fälle, 0 Ereignisse.
- Zwei Prozesse desselben Generators: gilt weiter. T-eigen: 60 Bauaufrufe, 30 Fälle, 60 Gold-Zeilen (je Fall zwei
  Zeilen; die letzte gilt, im Mock inhaltsgleich). Keine doppelte oder fehlende Nummer.

## Ungeprüft

- Live-Modus mit echtem Modell. Ob doppelte Gold-Zeilen dort inhaltlich voneinander abweichen, ist offen.
- Ob README „Grenzen“ B13-6 und die Zahl 10800 nennt, habe ich nicht gelesen.
- Echte Seltenheit von „Probert“ und „Synthia“; Prüfziffernregel der Versichertennummer.
- N10 gegen meine Messung M-abrq; N7–N17 gegen meine eigenen Tests.
- M-takt, M-soll, M-icd, M-abrq, M-namen nur mit fakeredis. Mit echtem Redis liefen T-b13 und T-eigen
  (`2 failed, 36 passed`, dieselben zwei wie im Mock: NP13-1, NP13-2).
- Im Live-Lauf stand `delay_s` des Budgets bei 2,0 bei Stufe „normal“; nicht untersucht, gehört nicht zum Strang.
- Verhalten bei mehr als 100000 zu überspringenden Nummern.
