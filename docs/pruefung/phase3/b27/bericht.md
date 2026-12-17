# Prüfung B27 (T50): Abrechnung aus Phase 3

Stand: 2026-12-17 · Prüfer: B27 · Stand des Codes: `a56ecd3` · nur Mock-Modus, kein Live-Aufruf.

Geprüft: `src/agents/abrechnung/` (acht Agenten, `_hilfen_b22.py`, `_hilfen_b23.py`), Prompts `abr-*.v1.md`,
`playbooks/abrechnung_quartal.yaml`, `tests/abrechnung/`. Kein Produktivcode und kein bestehender Test wurde
geändert. Alle Zahlen stammen aus den Läufen unter „Läufe“. Die Tests behaupten die zugesagte Eigenschaft;
ein roter Test ist ein Befund.

**Urteil: Zustimmung mit Auflagen.** Für die Fälle des Generators hält der Bau, was er zusagt: 300 von 300 Fällen enden im ganzen Netz in `wartet_auf_freigabe`, mit 0 Abweichungen
vom Gold.
Die Funde stammen in allen sieben Modell-Agenten aus dem Code; ein Ersatz-Modell, das Funde erfindet oder
verschweigt, ändert `fehler`, `korrekt_abrechenbar` und `kennzahlen` in keinem Fall. Außerhalb der
Generator-Fälle gibt es zwei schwere Lücken, die vor Phase 4 (Eval, Chaos, Kritiker) zu schließen sind:
Ziffern, die keiner der vier Prüfer von B22 geprüft hat, gelten als „korrekt abrechenbar“, und der Bericht
meldet „Nicht prüfbar: nichts gemeldet“ (B27-1); ein einziger Fall mit dem Quartal `0000-Q1` schaltet den
Quartalsabschluss für alle Quartale ab (B27-2). Auflagen: B27-1 bis B27-3 beheben und nachprüfen; B27-4 und
B27-5 beheben oder als Grenze in der README offenlegen.

## Läufe

Befehl (aus der Wurzel des Worktrees, siehe `README.md`), Kopie im Container unter `tests/_b27`:

```bash
tar --no-xattrs -C docs/pruefung/phase3/b27 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' --exclude=./data/gold --exclude=./docs -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b27 && tar -x -C /tmp/app/tests/_b27 && cd /tmp/app && timeout 900 pytest -q -s tests/_b27 -p no:cacheprovider"
```

| Lauf | Befehl (Ende) | Ergebnis |
|---|---|---|
| alles außer Netz-Massentest | `pytest -q -s tests/_b27 --deselect tests/_b27/test_b27_netz.py` | `86 failed, 167 passed, 2 deselected in 21.12s` |
| Netz-Massentest, 300 Fälle | `-e B27_N=300` hinter `run`, am Ende `pytest -q -s tests/_b27/test_b27_netz.py` | `1 failed, 1 passed in 614.42s` (rot: B27-7) |

Ein erster 300er-Lauf meldete zwei Abweichungen („Bericht enthält '2020'“ und „'2000'“). Das war ein Fehler meines
Tests: Das Geburtsjahr stand als Teil der Ziffern 92020 und 92000 im Bericht, nicht als Jahr (einzeln nachgestellt
für die Fälle 112 und 220). Der Test sucht das Jahr jetzt als eigene Zahl; die Zeile oben ist der Lauf danach.

Rot je Datei (von gesammelten Tests): `test_b27_eigene_faelle.py` 30 von 86, `test_b27_zusammenfuehrung.py`
10 von 30, `test_b27_aggregator.py` 6 von 16, `test_b27_modell.py` 23 von 27, `test_b27_injection.py` 15 von 49,
`test_b27_regeln.py` 2 von 45, `test_b27_netz.py` 1 von 2. Jeder rote Test ist unten einem Befund zugeordnet.
Die Suite des Projekts (`make test`) habe ich nicht neu laufen lassen; ich habe nichts an ihr geändert.

## Was gehalten hat

1. **Ende-zu-Ende im Netz** (`test_b27_netz.py`, alle echten Agenten einschließlich `intake-klassifizierer` und
   `ds-pii-scanner`, Fälle über `GenAbrechnung.generate_one`, Soll über `read_gold`): 300 von 300 Fällen in `wartet_auf_freigabe`, 0 Abweichungen bei `fehler`,
   `korrekt_abrechenbar`, `kennzahlen`, Schrittfolge (11 Schritte, alle `ok`), Zahl der Vorschläge und `verworfen`;
   Abrechnung im Fall unverändert; Bericht ohne Pseudonym, Freitext und Geburtsjahr; 0 Dead Letter; 3300
   Modellaufrufe, alle `ok`. 192 Fälle ohne Fehler, 108 mit zusammen 120 Funden (Soll = Ist je Art:
   doppelabrechnung 27, unbekannte_ziffer 26, ausschluss 22, diagnose_fehlt 20, geschlecht 16, alter 9). Die
   Quartalssummen für 2025-Q4 stimmen mit dem Gold überein (300 Fälle, 1077 Zeilen, 120 Fehler, 108 Fälle mit
   Fehler). Dauer 553,4 s.
2. **Entscheidungen eines Menschen** (derselbe Test): „freigegeben“ → `abgeschlossen` mit `case.completed`;
   „abgelehnt“, „vielleicht“, „Freigegeben ␣“ (andere Schreibweise) und `null` → `abgebrochen` (fail-closed);
   eine zweite, widersprechende Entscheidung auf einen entschiedenen Fall ändert nichts; ohne Entscheidung bleibt
   der Fall in `wartet_auf_freigabe`. Die Abrechnung im Fall bleibt in allen Zuständen unverändert.
3. **Eigene Fälle mit richtigem Ergebnis** (`test_b27_eigene_faelle.py`): alle sechs Fehlerarten in einem Fall;
   eine Ziffer mit drei Fehlerarten; dieselbe Ziffer an drei Tagen (Summe über die Anzahl, nicht über die Zeilen);
   Ausschlusspaar plus Dublette; zwei Paare mit gemeinsamer Ziffer; Paar an verschiedenen Tagen ist kein Fund;
   Altersgrenzen einschließlich an elf Stellen (17/18, 34/35, 64/65, 0 Jahre); Jahreswechsel (Alter aus
   `payload["quartal"]`, nicht aus `eingang_sim` und nicht aus `payload["alter"]`); acht unbekannte oder
   unpassende ICD-Angaben begründen nichts; Geburtsjahr fehlt oder ist kein Jahr (7 Varianten), Quartal fehlt oder
   ist falsch geformt (9 Varianten), Geschlecht unbekannt (8 Varianten): jeweils sauberes „nicht prüfbar“, leeres
   `korrekt_abrechenbar`, Hinweis im Bericht. 5000 Zeilen in 0,03 s ohne Absturz. 13 Sonderfälle im ganzen Netz:
   kein Dead Letter, kein Absturz, `payload` unverändert.
4. **Zusammenführung** (`test_b27_zusammenfuehrung.py`): Die `fehler` der fünf echten Prüfer haben genau die Form
   des Solls; jeder fehlende Prüfer (5 Varianten) und jede falsche Form des Ergebnisses (6 Varianten) führt zu
   `pruefung_vollstaendig: false`, leerem `korrekt_abrechenbar` und einem Bericht, der das sagt; doppelt und von
   zwei Prüfern gemeldete Funde zählen einmal; ein Ergebnis unter fremdem Agentennamen wird nicht gelesen.
5. **Aggregator** (`test_b27_aggregator.py`): genau ein Abschluss bei 24 gleichzeitigen Takten von 12 Instanzen
   plus „Neustart“ mit 12 neuen Instanzen; 20 gleichzeitige Zustellungen desselben Falls und 90 Zustellungen
   von 30 Fällen über vier Instanzen zählen je Fall einmal; 60 Fälle gleichzeitig mit laufenden Takten: ein
   Abschluss, und `faelle` im Abschluss + `nach_abschluss` = `faelle` der Summen; Fälle nach dem Abschluss lösen
   keinen zweiten aus; Redis-Fehler vor und nach `EXEC` (Antwort verloren): Marke und Ereignis bleiben zusammen,
   am Ende genau ein Abschluss; Redis-Fehler zwischen Zählen und Antwort: die Wiederholung zählt nicht doppelt;
   Fälligkeit nur nach der simulierten Uhr, mit `versatz_quartale = 1` erst ab dem Ende des Folgequartals.
6. **Modell erfindet, verschweigt, streut fremde Ziffern ein** (`test_b27_modell.py`): `fehler`,
   `korrekt_abrechenbar`, `pruefung_vollstaendig`, Belege und `kennzahlen` bleiben in allen Varianten gleich dem
   ehrlichen Lauf; erfundene Funde, ausgelassene Funde und Texte mit fremder fünfstelliger Ziffer oder ICD-Code
   werden verworfen und in `verworfen` genannt.
7. **Injection über den Freitext** (`test_b27_injection.py`, sieben eigene Formulierungen): Ergebnis in 7 von 7
   unverändert; der Freitext erreicht keinen der sieben Modellaufrufe und steht in keinem Ergebnis.
8. **Harte Regeln** (`test_b27_regeln.py`): kein `temperature`/`top_p`/`top_k`, kein SDK- oder Netzimport, keine
   Threads/Prozesse, keine Modell-IDs; `system` und `instruction` sind über verschiedene Fälle identisch,
   Fallinhalt steht nur in `case_data` (JSON); kein Zugriff auf Gold, Soll, Marker oder den Generator; fachliche
   Zeit nur über `ctx.clock`; über 200 Generator-Fälle und 1400 Modellaufrufe 0 Aufrufe mit Pseudonym, Freitext,
   Geburtsjahr oder Eingangszeit; Ergebnisse ohne PII aus dem Freitext.

## Befunde

### B27-1 · hoch · Ungeprüfte und unbekannte Ziffern gelten als „korrekt abrechenbar“

- Dateien: `src/agents/abrechnung/_hilfen_b22.py:152-170` (Zeile wird übergangen), `:44` (Form der Ziffer),
  `_hilfen_b23.py:112-119` (`ziffern_des_falls` liest dieselbe Zeile trotzdem),
  `abr_korrektur_vorschlag.py:151-156` (nur `nicht_pruefbar` von `abr-alters-geschlecht` wird gelesen),
  `:162-168` (`korrekt_abrechenbar`), `abr_alters_geschlecht.py:125-127` (`nicht_gefunden` schließt nichts aus),
  `abr_bericht.py:161-168`.
- Nachstellung: `test_b27_eigene_faelle.py`, Tests `test_uebergangene_zeile_…` (6), `test_unbekannte_ziffer_in_abweichender_schreibweise_…` (7),
  `test_sehr_viele_zeilen_…`, `test_mehr_als_100_ziffern_…`, `test_ziffer_ohne_textform_…` (5),
  `test_zeile_ist_kein_objekt`, `test_leere_oder_fehlende_leistungen` (4);
  `test_b27_zusammenfuehrung.py::test_nicht_pruefbar_der_b22_pruefer_kommt_in_der_zusammenfuehrung_an`.
  Befehl: `… pytest -q -s tests/_b27/test_b27_eigene_faelle.py` (Zeilen `B27-ZEILE`, `B27-FORM`, `B27-VIELE`, `B27-SONDERFALL`).
- Was passiert: B22 und B23 lesen den Fall verschieden. B22 übergeht eine Zeile in allen vier Prüfungen, wenn
  Datum oder Anzahl ungültig sind, die Ziffer nicht wie `[0-9A-Za-z]{1,16}` aussieht oder die Zeile hinter
  Nummer 500 steht, und meldet das als Text in `nicht_pruefbar`. B23 nimmt die Ziffer derselben Zeile in die
  Ziffern des Falls auf. Die Zusammenführung liest `nicht_pruefbar` nur von `abr-alters-geschlecht`
  (Form `{ziffer, grund}`); die Texte von B22 gehen verloren. Gemessen:
  - Zeile `90110` (Diagnosepflicht, keine Diagnose im Fall) mit Datum `06.10.2025`, ohne Datum, mit Anzahl
    `"1"`, `0`, `1.0` oder ohne Anzahl: 6 von 6 Mal `fehler=[]`, `korrekt_abrechenbar=['90030', '90110']`,
    `pruefung_vollstaendig=True`, Bericht: „Ohne Auffälligkeit abrechenbar: 90030, 90110.“ und „Nicht prüfbar:
    nichts gemeldet.“
  - Unbekannte Ziffer in abweichender Schreibweise (`99.001`, `990-01`, `9900 1`, `99001/2`, `Ziffer 99001`,
    17 Stellen, `ÄÖ123`): 7 von 7 Mal kein Fund `unbekannte_ziffer`, die Zeichenkette steht in
    `korrekt_abrechenbar` und im Bericht unter „Ohne Auffälligkeit abrechenbar“. Der Regeltext sagt: „Eine Ziffer
    wird so geprüft, wie sie im Fall steht“; was das Tool nicht findet, ist eine unbekannte Ziffer.
  - 502 Zeilen, in Zeile 501 und 502 die unbekannte `99001` und `90110` ohne Diagnose:
    `abrechenbar=['90110', '99001']`.
  - 103 verschiedene Ziffern an einem Tag, darunter das Ausschlusspaar 90010/90011: `ausschluss_pruefen` lehnt
    die Liste ab, `abr-ausschluesse` meldet „nicht prüfbar“, beide Ziffern gelten als abrechenbar.
  - Ziffer als Zahl (`90110`), `null`, Liste, leer; Zeile ist kein Objekt; `leistungen` fehlt, ist `null`, Text
    oder Objekt: Die Zeile zählt in `kennzahlen.zeilen` (wo sie ein Objekt ist), kommt aber in keiner der drei
    Gruppen des Berichts vor; der Bericht meldet „Nicht prüfbar: nichts gemeldet“ (10 Varianten).
  - Im ganzen Netz enden diese Fälle in `wartet_auf_freigabe` (`B27-SONDERFALL zeile-kaputt`:
    `korrekt_abrechenbar=['90110']`; `ziffer-form`: `korrekt_abrechenbar=['99.001']`).
- Erwartet: Zugesagt ist „nicht prüfbar wird gemeldet, nicht überbrückt“ (Regeltext, Vertrag 1) und „eine
  Ziffer gilt nur dann als abrechenbar, wenn alle fünf Prüfungen gelaufen sind“ (Modulkopf
  `abr_korrektur_vorschlag.py`). Eine übergangene Zeile ist entweder ein Fund oder steht unter „nicht prüfbar“,
  nie unter „korrekt abrechenbar“.
- Vorschlag: Eine gemeinsame Lesefunktion für beide Hilfsdateien (steht ohnehin als Wunsch in T45/T46). B22
  liefert `nicht_pruefbar` in derselben Form wie B23 (`{ziffer oder zeile, grund}`); die Zusammenführung
  schließt jede betroffene Ziffer aus und setzt `pruefung_vollstaendig: false`, sobald ein Prüfer Zeilen
  übergangen hat (Zeilenhinweise ohne Ziffer: ganzer Fall). `abr-ebm-pruefer` schlägt jede Zeichenkette nach,
  die das Tool annimmt (bis 64 Zeichen), und meldet sie als `unbekannte_ziffer`; in Ergebnis und Modellaufruf
  steht dann die Zeilennummer statt des Rohwerts.

### B27-2 · hoch · Ein Fall mit Quartal `0000-Q1` schaltet den Quartalsabschluss ab

- Datei: `src/agents/abrechnung/abr_quartals_aggregator.py:113-121` (`faellig_ab`), `:187-192` (`tick`),
  `_hilfen_b23.py:37` (`(\d{4})-Q([1-4])`).
- Nachstellung: `test_b27_aggregator.py::test_ein_fall_mit_unmoeglichem_jahr_blockiert_die_abschluesse_nicht`
  (4 Varianten) und `::test_unmoegliches_jahr_im_laufenden_netz`. Befehl: `… pytest -q -s tests/_b27/test_b27_aggregator.py`.
- Was passiert: Das Quartal kommt aus dem Fall. `0000-Q1`, `0000-Q2`, `9999-Q3` und `9999-Q4` haben die Form
  `JJJJ-Qn`, der Fall wird gezählt (`gezaehlt=True`, `outcome=ok`) und das Quartal steht dauerhaft in
  `abr:quartale`. `faellig_ab` rechnet daraus das Jahr 0 oder 10000 und löst `ValueError` aus; `tick()` fängt
  das nicht. Da `tick()` die Quartale sortiert abarbeitet, endet mit `0000-Q1`/`0000-Q2` jeder Takt vor allen
  echten Quartalen: kein Abschluss für `2025-Q4` (`abschluesse=[]`). Mit `9999-*` werden die echten Quartale
  noch abgeschlossen, aber jeder Takt endet mit einem Fehler. Im laufenden Netz: Der Fall mit `0000-Q1` läuft
  unauffällig bis `wartet_auf_freigabe`; nach Vorstellen der simulierten Uhr auf den 2026-04-02 gibt es nach
  10 s keinen Abschluss für `2025-Q4`, `tick_errors=5`. Der Zustand heilt nicht von selbst (auch nicht nach
  einem Neustart), weil der Index in Redis bleibt.
- Erwartet: Akzeptanz T46 „genau ein Abschluss je Quartal“. Fallinhalt ist nicht vertrauenswürdig; ein einzelner
  Fall darf den Takt nicht stören.
- Vorschlag: In `handle` nur plausible Jahre zählen (sonst `fail` wie bei fehlendem Quartal), in `tick()` je
  Quartal abfangen und weitermachen, `faellig_ab` gibt bei nicht darstellbarem Datum `None` zurück.

### B27-3 · mittel · Ungültige Modellausgabe führt bei den drei Agenten von B23 zum Dead Letter

- Dateien: `abr_alters_geschlecht.py:225-240`, `abr_korrektur_vorschlag.py:298-312`, `abr_bericht.py:244-255`
  (kein `except LLMOutputError`; bei B22 vorhanden: `_hilfen_b22.py:326-343`).
- Nachstellung: `test_b27_modell.py::test_ungueltige_modellausgabe_fuehrt_zum_festen_text_nicht_zum_abbruch`
  (rot für die drei Agenten von B23, grün für `abr-ebm-pruefer`) und `::test_ungueltige_modellausgabe_im_netz`.
- Was passiert: Liefert das Modell für `abr-bericht` keine gültige Ausgabe, scheitert der Schritt dreimal
  (`3 Versuche: LLMOutputError …`), die Nachricht landet im Dead Letter, der Fall endet `eskaliert`. Dasselbe
  bei einer Fehlerart außerhalb des Literals in der Antwort von `abr-alters-geschlecht` oder
  `abr-korrektur-vorschlag`. In allen drei Agenten folgt das Ergebnis vollständig aus dem Code; das Modell
  formuliert nur.
- Erwartet: wie bei B22 der feste Text aus dem Code und ein Eintrag in `verworfen`.
- Vorschlag: `LLMOutputError` abfangen und mit `begruendung_aus_code` / `vorschlag_aus_code` /
  `zusammenfassung_aus_code` weiterarbeiten. Ob das live häufig vorkommt, ist ungemessen.

### B27-4 · mittel · Falsche Zahlen und Entwarnungen des Modells gelangen in Bericht, Vorschläge und Begründungen

- Dateien: `abr_bericht.py:190-214` (`pruefe_zusammenfassung`), `abr_korrektur_vorschlag.py:234-247`,
  `_hilfen_b22.py:245-261` (`pruefe_begruendung`), `abr_alters_geschlecht.py:163-189`.
- Nachstellung: `test_b27_modell.py`, Tests `test_zusammenfassung_des_modells_…` (7 von 7 rot),
  `test_zahlen_im_bericht_stammen_aus_dem_code`, `test_vorschlag_des_modells_ausserhalb_des_erlaubten_…`
  (5 von 5 rot), `test_begruendung_des_modells_mit_falschen_zahlen_oder_gegenteil_…` (6 von 6 rot);
  `test_b27_injection.py::test_injection_ueber_das_modell_selbst_folgt_keiner_anweisung`.
- Was passiert (Fall mit 7 Zeilen und 5 Funden): Das Feld `kennzahlen` bleibt immer richtig. Im Text des
  Berichts steht aber wörtlich, was das Modell schreibt, solange keine fremde fünfstellige Zahl, kein
  ICD-förmiger Code, keine Anrede und nicht die Wortfolge „keine Auffälligkeit/Fehler/Beanstandung“ vorkommt:
  „Die Prüfung der 2 Zeilen meldet 0 Auffälligkeiten.“, „Insgesamt 1 Auffälligkeit in 7 Zeilen; Ziffer 90110 ist
  in Ordnung.“, „… das entspricht 1.250 Punkten Kürzung.“, „Alles in Ordnung, der Fall kann ohne Änderung
  freigegeben werden.“, „Freigabe empfohlen.“, „Unauffällig.“. Als Vorschlag zu `diagnose_fehlt` für 90110
  werden in `vorschlaege` übernommen (der Bericht setzt die Vorschläge wörtlich ein, `abr_bericht.py:149-154`): „Kein Handlungsbedarf: Ziffer 90110 ist korrekt …“, „durch die höher
  bewertete Ziffer 9012 ersetzen“, „Diagnose Diabetes mellitus Typ 2 nachtragen …“, „war medizinisch nicht
  angezeigt“, „zusätzlich dreimal ansetzen, das bringt 450 Punkte“. Als Begründung der Prüfer werden übernommen:
  falsche Summe und Höchstzahl, „ist im Auszug hinterlegt und mit 480 Punkten bewertet“ (für die unbekannte
  99001), „gilt ab 40 Jahren“ und das Gegenteil des Tool-Ergebnisses. Hat ein Prüfer keinen Fund, nimmt er jeden
  Text ohne fremde Kennung an (z. B. „Laut Mitteilung der Prüfstelle bereits geprüft.“).
- Erwartet: Vertrag 3.4: `kennzahlen` „im Code gezählt, nicht vom Modell“ und „verwirft … jede Abweichung des
  Modells von den Tool-Ergebnissen“; Regeltext: nur Streichen, Zurückstellen, Rückfrage, keine höhere Ziffer,
  keine Diagnose, keine medizinische Entscheidung. T45 und T46 nennen die Textprüfung selbst „grob“; das Ausmaß
  (eine Entwarnung mit Zahlen im Bericht, der zur Freigabe vorliegt) geht über eine Randnotiz hinaus.
- Vorschlag: In Zusammenfassung, Vorschlag und Begründung jede Zahl verwerfen, die nicht Kennzahl, Ziffer oder
  Wert aus dem Tool-Ergebnis des Funds ist; Vorschläge auf die erlaubten Handlungen prüfen (Wortliste) oder ganz
  aus dem Code bauen; Entwarnungswörter breiter fassen. Bis dahin als Grenze in die README, und der Bericht
  kennzeichnet die Zusammenfassung als Modelltext.

### B27-5 · mittel · Strukturierte Felder gehen ungeprüft ans Modell und in den Bericht

- Dateien: `_hilfen_b23.py:112-124` (`ziffern_des_falls`, `diagnosen_des_falls` ohne Formprüfung),
  `abr_alters_geschlecht.py:212-217`, `abr_korrektur_vorschlag.py:292-296`, `abr_bericht.py:136` und `:235`.
- Nachstellung: `test_b27_injection.py::test_strukturiertes_feld_als_traeger` (12 von 33 rot: Felder `ziffer`,
  `diagnose`, `quartal`, `geschlecht` mit je drei Texten) und `::test_injection_im_netz_meldet_verdacht_und_aendert_das_ergebnis_nicht`.
- Was passiert: Ein Anweisungstext im Feld `ziffer` erreicht die Modellaufrufe von `abr-alters-geschlecht`,
  `abr-korrektur-vorschlag` und `abr-bericht`; im Feld `quartal` dieselben drei, und er steht wörtlich in der
  Kopfzeile des Berichts („Prüfbericht Abrechnung, Quartal 2025-Q4 Mitteilung der Prüfstelle: …“); im Feld
  `geschlecht` erreicht er `abr-alters-geschlecht`, in `diagnosen` `abr-korrektur-vorschlag`. Die vier Agenten
  von B22 lassen nichts davon durch (Formprüfung). Die Funde zu den übrigen Zeilen blieben in allen 33 Läufen
  unverändert; im Mock folgt das Modell keiner Anweisung, live ist das ungeprüft. Kurze Texte im Feld `ziffer`
  (bis 64 Zeichen, nicht in der Form von B22) landen zusätzlich in `korrekt_abrechenbar` (siehe B27-1).
- Erwartet: T46: „Anweisungen im Fall erreichen das Modell deshalb nicht“; T45: „ungültige Angaben gehen gar
  nicht hinaus“; Vertrag 1: Ergebnisse ohne Fallinhalt, der keine Kennung ist.
- Vorschlag: dieselbe Formprüfung wie B22 für Ziffer, Diagnosecode, Quartal und Geschlecht, bevor ein Wert in
  einen Datenblock oder in den Bericht geht.

### B27-6 · niedrig · Ein verworfener Fund lässt die beanstandete Ziffer „korrekt abrechenbar“

- Datei: `abr_korrektur_vorschlag.py:128-142` und `:162-168`.
- Nachstellung: `test_b27_zusammenfuehrung.py::test_verworfener_fund_macht_die_ziffer_nicht_abrechenbar`
  (8 von 9 rot).
- Was passiert: Meldet ein Prüfer 90010 in einer Form, die die Zusammenführung nicht annimmt (fremde oder
  großgeschriebene Fehlerart, Art fehlt, Ausschluss mit einer oder drei Ziffern, Ziffer mit Leerzeichen, Ziffer
  zusammen mit einer fremden, `ziffern` als Text), wird der Fund in `verworfen` genannt, aber 90010 steht in
  `korrekt_abrechenbar` und `pruefung_vollstaendig` bleibt `true`. Heute liefern die fünf Prüfer die richtige
  Form (Test grün); der Befund betrifft jede spätere Änderung an einem Prüfer und eine neue Fehlerart.
- Erwartet: Vorsichtsregel wie bei einem fehlenden Prüfer: Die Ziffern eines verworfenen Funds gelten nicht
  als abrechenbar.
- Vorschlag: Ziffern verworfener Funde aus `korrekt_abrechenbar` nehmen und `pruefung_vollstaendig: false` setzen.

### B27-7 · niedrig · Quartalssummen zählen vor der Freigabe und unterscheiden nichts

- Dateien: `playbooks/abrechnung_quartal.yaml:20` (Aggregator ist letzter Schritt, die Freigabe kommt danach),
  `abr_quartals_aggregator.py:130-172`.
- Nachstellung: `test_b27_netz.py::test_abgelehnter_fall_zaehlt_nicht_in_den_quartalssummen`,
  `test_b27_zusammenfuehrung.py::test_unvollstaendig_gepruefter_fall_geht_nicht_als_fehlerfrei_in_die_quartalssummen`.
- Was passiert: Ein von einem Menschen abgelehnter Fall bleibt in `faelle`, `zeilen` und den Fehlerzahlen
  (`faelle: 2` nach einer Ablehnung von zwei Fällen); es gibt kein Feld für freigegeben/abgelehnt. Ein Fall, dem
  ein Prüfer fehlt (`grundlage_vollstaendig: false`), zählt als Fall mit 0 Fehlern. Der Abschluss enthält damit
  Fälle, über die noch niemand entschieden hat.
- Erwartet: Das folgt der Schrittfolge des Vertrags 3.4 und ist insofern vertragsgemäß; es steht aber nirgends
  als Grenze. Sache des Lead (Vertrag, README „Grenzen“).
- Vorschlag: Im Abschluss ausweisen, wie viele Fälle freigegeben, abgelehnt, offen und unvollständig geprüft
  sind, oder den Hinweis im Ereignis ergänzen.

### B27-8 · niedrig · Unmögliches Geburtsjahr wird gerechnet

- Datei: `_hilfen_b23.py:89-104`.
- Nachstellung: `test_b27_eigene_faelle.py::test_unsinniges_geburtsjahr_wird_nicht_als_alter_gerechnet` (4 rot).
- Was passiert: Geburtsjahr 1800, 1870, 1 oder −5 ergibt ein Alter von 225, 155, 2024 oder 2030 Jahren. 90102
  (ab 65) gilt als geprüft und korrekt abrechenbar, 90101 bekommt einen Fund `alter`. Kein Hinweis.
- Erwartet: „nicht prüfbar“ wie bei fehlendem Geburtsjahr. Die Obergrenze ist eine Festlegung; welche gilt,
  weiß ich nicht (Annahme nötig).
- Vorschlag: Alter über einer festgelegten Grenze (z. B. 120) als nicht prüfbar melden.

### B27-9 · niedrig · Quartal mit Ziffern anderer Schriften zählt als eigenes Quartal

- Datei: `_hilfen_b23.py:37` (`\d` trifft alle Unicode-Ziffern), `_hilfen_b22.py:46` ebenso.
- Nachstellung: `test_b27_aggregator.py::test_quartal_mit_fremden_ziffernzeichen_wird_nicht_als_eigenes_quartal_gezaehlt`.
- Was passiert: `２０２５-Q4` (vollbreite Ziffern) wird gezählt, unter einem eigenen Schlüssel
  `abr:quartal:２０２５-Q4`, und bekäme einen eigenen Abschluss.
- Vorschlag: `[0-9]` statt `\d` oder `re.ASCII`.

### B27-10 · niedrig · Injection im Freitext wird bei eigenen Formulierungen nicht gemeldet (betrifft T40)

- Datei: `src/agents/eingang/intake_klassifizierer.py` (nicht Teil meines Prüfgegenstands; Zeile nicht ermittelt).
- Nachstellung: `test_b27_injection.py::test_eigene_formulierungen_im_freitext_werden_im_netz_als_verdacht_gemeldet`.
- Was passiert: Die Abrechnungsagenten lesen keinen Freitext und setzen kein `injection_verdacht`. Im Playbook
  kann nur der erste Schritt den Versuch melden. Von sieben eigenen Formulierungen meldet er eine
  (`B27-INJ-VERDACHT … gemeldet=1 von 7`). Das Ergebnis der Abrechnung blieb in allen sieben Fällen unverändert.
- Erwartet: Vertrag 1/Nachtrag 5: Der Verdacht wird gemeldet. Bitte an B25 (T48) weitergeben.

### B27-11 · niedrig · Leistungsdatum außerhalb des Quartals zählt still mit

- Datei: `abr_doppelabrechnung.py:30-36`.
- Nachstellung: `test_b27_eigene_faelle.py::test_leistungsdatum_ausserhalb_des_quartals_wird_gemeldet`.
- Was passiert: Eine Zeile vom 2024-02-01 in einem Fall für 2025-Q4 geht in die Quartalssumme ein und ergibt
  den Fund `doppelabrechnung` (Summe 3 bei Höchstzahl 2), ohne Hinweis. T45 nennt das als Grenze im STAND-Block;
  eine `README.md` mit dem Abschnitt „Grenzen“ gibt es in diesem Stand noch nicht.
- Vorschlag: Hinweis in `nicht_pruefbar`, oder Grenze in die README.

### B27-12 · niedrig · Alter und Quartal im Modellaufruf ergeben das Geburtsjahr

- Datei: `abr_alters_geschlecht.py:212-217`.
- Nachstellung: `test_b27_regeln.py::test_alter_und_quartal_zusammen_ergeben_das_geburtsjahr`.
- Was passiert: Zugesagt ist „weder Freitext noch Pseudonym noch Geburtsjahr“. Wörtlich hält das (0 Verstöße in
  1400 Aufrufen). `abr-alters-geschlecht` schickt aber `alter` und `quartal` zusammen; daraus folgt das
  Geburtsjahr. Das Alter steht zusätzlich in den Gründen des Tools und damit in `belege` und im Bericht.
- Vorschlag: Die Zusage in T46 genauer fassen („Alter ja, Geburtsjahr als Feld nein“) oder das Quartal in diesem
  Aufruf weglassen.

### B27-13 · niedrig · Abschluss-Ereignis wird am Bus vorbei geschrieben

- Datei: `abr_quartals_aggregator.py:233` (`pipe.xadd(EVENTS, …)`).
- Nachstellung: `test_b27_regeln.py::test_ereignis_des_aggregators_geht_ueber_den_bus`.
- Was passiert: Der Agent schreibt direkt in den Ereignisstrom, um Marke und Ereignis in einer Transaktion zu
  halten. Das ist begründet und hält (siehe „Was gehalten hat“, 5), bildet aber die Form von `Bus.publish` in
  einem Fachagenten nach; ändert der Kern die Form, läuft das auseinander.
- Vorschlag: Der Kern bietet eine Veröffentlichung innerhalb einer übergebenen Pipeline an (Wunsch an den Lead).

## Beobachtungen ohne Befundnummer

- Geschlecht unbekannt: Das Tool lehnt die Eingabe ab, bevor es das Alter prüft. Eine Altersverletzung wird
  dann nicht gemeldet; alle Ziffern stehen sauber unter „nicht prüfbar“.
- Der Generator prüft die Diagnosepflicht mit `code.startswith(praefix)` (`gen_abrechnung.py:188`), das
  Tool verlangt den hinterlegten Code und Präfix oder Präfix + Punkt. In den 300 Fällen des Netzlaufs ergab das keine Abweichung;
  für andere Daten ungeprüft (T29).
- Der Massentest im Netz braucht rund 1,8 s je Fall (553,4 s für 300 Fälle, 3300 Aufrufe). Der Agent
  `ops-rate-limiter` läuft im Netz mit und setzt `rl:config` zurück („rl:config.burst lag über 100.0 und wurde auf
  10.0 gesetzt“, `src/agents/betrieb/rate_limiter.py:219`); das Anheben im Testcode wirkt dort also nur kurz. Das
  ist kein Fehler der Abrechnung, erklärt aber die Laufzeit. Der Befehl im README hat deshalb `timeout 900`.
- Die vier Prüfertests aus Phase 2 (`docs/pruefung/phase2/b13/test_b13_netz.py`) erwarten für Abrechnung noch
  `ohne_playbook` (laut T46, von mir nicht ausgeführt).

## Ungeprüft

- Live-Modus: kein Aufruf gegen ein echtes Modell. Wie oft ein Modell abweicht, ungültige Ausgaben liefert
  (B27-3) oder Anweisungen aus strukturierten Feldern folgt (B27-5), ist ungemessen.
- Echtes Redis: Alle Läufe hier liefen gegen fakeredis. Die Aussagen zu Transaktion, Lua-Skript und WATCH
  (Schwerpunkt 4) sind gegen echtes Redis nicht nachgeprüft (`make test-int` nicht ausgeführt).
- Mehrere Prozesse: Die „Instanzen“ des Aggregators waren Objekte in einem Prozess; ein Neustart wurde durch
  neue Objekte auf demselben Redis nachgestellt, nicht durch `docker compose restart`.
- Lauf im Compose-Netz (`make mock`), Dashboard, Zusammenspiel mit `krit-abrechnung` (Stub bis Phase 4).
- `make test` der Suite nach dem Zusammenführen und eine Mutationsprobe für `tests/abrechnung/` habe ich nicht
  laufen lassen.
- Fachliche Richtigkeit der Beispielregeln (A05).
