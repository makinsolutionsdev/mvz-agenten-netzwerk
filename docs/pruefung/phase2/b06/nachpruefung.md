# NP06 – Nachprüfung der Nacharbeit im Strang Wissen (zu T23, Befunde B06-1 bis B06-10)

- Stand: Commit `abd4756` (main), eigener Worktree, Branch `worktree-agent-a233a3a4ef15a0fb6`
- Datum: 2026-12-17
- Prüfer: NP06 (unabhängig; hat an T20–T22 und an der Prüfung B06 nicht mitgearbeitet)
- Geändert wurde nur `docs/pruefung/phase2/b06/nach/` und dieser Bericht. Kein Produktivcode, keine Tests
  unter `tests/`, nicht STAND.md, nicht die Dateien von B06.

**Gesamturteil: Zustimmung mit Auflagen.** Neun der zehn Befunde sind so behoben, wie in T23 behauptet
(B06-8 ist dort als offen geführt und ist offen). Die Nacharbeit hat keinen der alten Mängel zurückgelassen,
den ich vorführen konnte. Auflagen: NP06-1 (gemeinsame Verbindung ist nicht threadfest, liefert dann still
falsche Ergebnisse) vor dem ersten Aufruf der Tools aus mehr als einem Thread; NP06-2 (Vorsatz „Beispiel: “
steht wörtlich in den erzeugten Fällen) vor der Eval.

## Befehle

Alles im Container, aus der Worktree-Wurzel.

| Zweck | Befehl | Ergebnis |
|---|---|---|
| Suite | `make test` | `837 passed, 2 skipped in 58.60s`, ruff ohne Befund |
| Originaltests B06 | Befehl aus `docs/pruefung/phase2/b06/README.md`, unverändert | `3 failed, 174 passed in 0.09s` |
| Eigene Tests | `sh docs/pruefung/phase2/b06/nach/lauf.sh tests` | `1 failed, 72 passed in 20.78s` (rot: NP06-1) |
| Messungen | `sh docs/pruefung/phase2/b06/nach/lauf.sh messung` | `9 passed`, Zahlen als `MESSUNG …`-Zeilen |
| Mutationsprobe B06 | `sh docs/pruefung/phase2/b06/mutationen.sh` | 25: 21 bemerkt, 1 nicht bemerkt, 3 nicht anwendbar |
| Eigene Mutationsprobe | `sh docs/pruefung/phase2/b06/nach/mutationen_np.sh` | 29: 26 bemerkt, 3 nicht bemerkt |

Die eigenen Dateien heißen absichtlich nicht `test_*.py`: Der Originalbefehl von B06 kopiert den ganzen Ordner
`b06` und würde sie sonst mitzählen. Nach dem Anlegen von `nach/` erneut gemessen: weiter `3 failed, 174 passed`.
Nach beiden Mutationsläufen zeigte `git status --short` nur `docs/pruefung/phase2/b06/nach/`.

## Urteil je Befund

| Nr. | Urteil | Beleg (eigene Tests in `nach/np06_wissen.py`, wenn nicht anders genannt) |
|---|---|---|
| B06-1 | **behoben** | `test_np_b06_1_*` (5 Tests) grün. Für jede der 16 Ziffern mit Diagnosepflicht und jedes der 35 Präfixe 25 Abwandlungen (Anhängsel, Nullbreite, BOM, Kleinschreibung, SQL-Fragment, Platzhalter, vollbreit): keine erfüllt die Pflicht, keine steht in `passende`. 4000 Zufallseingaben: `passende`, `unbekannt`, `erfuellt` jedes Mal wie im Vertragsnachtrag. Eigene Datenbank mit hinterlegten Nachbarn `I1`, `I100`, `I10X`: passen nicht auf Präfix `I10`. Mutationen N01, N05–N08 werden von der Suite bemerkt. |
| B06-2 | **behoben** | Die fünf Punkte stehen im Text (`test_np_b06_2_regeltext_abrechnung_nennt_die_fuenf_punkte`). Stärker: `test_np_b06_2_soll_des_generators_gleich_tools_nach_regeltext` rechnet 3000 Abrechnungsfälle nur mit den Tools und nach dem Wortlaut von `abrechnung.md` nach (Diagnosepflicht über `diagnose_pruefen`, Ausschluss je Tag, Alter = Quartalsjahr − Geburtsjahr, Doppelabrechnung): 0 Abweichungen vom Soll des Generators, alle sechs Fehlerarten kamen vor. Einschränkung: N27 (siehe NP06-5). |
| B06-3 | **behoben** | `test_np_b06_3_kein_fremdes_zeichen_…`: Für jedes Zeichen aus den acht Fachrichtungsnamen und fünf Regionen über alle 1 114 112 Codepunkte gilt nur das Zeichen selbst und sein Groß-/Klein-Gegenstück als gleich. `test_np_b06_3_oeffentliche_suche_…`: über 1000 Ersetzungen durch casefold-/NFKC-gleiche Zeichen, keine wird von `fachrichtung_suchen` oder `standort_suchen` angenommen. Groß/klein geht weiter (`…_gross_klein_geht_weiter`). Folgen der Behebung siehe unten. |
| B06-4 | **behoben, soweit prüfbar** | 55 von 55 Bezeichnungen beginnen mit „Beispiel: “, keine doppelt, keine der vier Wendungen; `build` lehnt 9 von 9 Gegenproben ab (`test_np_b06_4_*`). Nicht prüfbar: Nähe zum amtlichen Wortlaut (kein Verzeichnis im Repo, siehe „Ungeprüft“). Die Durchsetzung reicht genau so weit wie die vier wörtlichen Wendungen (NP06-3). Nebenwirkung der Behebung: NP06-2. |
| B06-5 | **behoben** | DDL in `schema.py` und in der Testdatenbank von B04 wörtlich gleich dem Vertrag. Eigene Matrix mit 41 Regelverstößen in einer Kopie der Daten: `build` lehnt 41 von 41 ab; die unveränderte Kopie baut und gleicht `connect()`. Mutationen M13–M17, M20 (am Prüftag nicht bemerkt) und N20–N23 werden heute bemerkt. Was `build` weiterhin annimmt: NP06-4. |
| B06-6 | **behoben** | Name ohne „synthetisch“ und Ort ohne Kennwort werden abgelehnt (Matrix, Fälle `name-ohne-kennwort`, `ort-ohne-kennwort`, `ort-kennwort-klein`); M25, N17, N18, N19 bemerkt. Geschlecht und Altersfenster von Ziffer und passender Diagnose vertragen sich für alle 16 Pflichtziffern. Das Kennwort wird als Wortteil gesucht (NP06-4). |
| B06-7 | **behoben** | Arztbrief: Die drei Sätze stehen im Text. Eingang: `test_np_b06_7_standortregel_…` wendet die Standortregel aus `eingang.md` nur mit `standort_suchen` an und erhält für alle 32 Paare (8 Fachrichtungen × 4 Wunschstandorte) das Soll von `gen_termin.soll_standort`; Wunschregion „Mitte“ fällt auf den kleinsten Code zurück. Einschränkung: Der Test der Autoren bemerkt die Umkehrung des Arztbrief-Satzes nicht (N28, NP06-5). |
| B06-8 | **nicht behoben (wie gemeldet offen)** | N04, N27, N28: drei wortzahlgleiche Umkehrungen von Leitplanken und Nachtragsregeln bleiben in `tests/knowledge` grün. M22 fällt heute nur auf, weil die Mutation den Text über 600 Wörter hebt (`test_wortzahl_unter_der_grenze[abrechnung]`), nicht am Inhalt. |
| B06-9 | **teilweise** | Die Listen stehen in STAND.md (T20, T22), gelesen. „Vollständig“ stimmt nicht ganz (NP06-6). Kein Lauf, nur Lesen. |
| B06-10 | **behoben** | `test_np_b06_10_*` (3 Tests) grün: 100 verschiedene mit beliebig vielen Dubletten gehen, 101 verschiedene sind `fehler`, 10 000 rohe gehen, 10 001 sind `fehler`, getrimmte Dubletten zählen einmal, ein ungültiger Eintrag hinter 500 Dubletten bleibt `fehler`. Laufzeit mit 10 000 rohen Einträgen: 1,2 ms (`ausschluss_pruefen`) und 2,5 ms (`diagnose_pruefen`). N12–N14 bemerkt. |

### Was die Behebung von B06-3 verändert hat (gemessen, `MESSUNG fachrichtung_suchen`, `standort_suchen_region`)

- Gefunden: `GYNÄKOLOGIE`, `süd`, `SÜD`, Name mit geschütztem Leerzeichen am Rand.
- Nicht gefunden bzw. `fehler`: zerlegte Unicode-Form (`Gynäkologie`, `Orthopädie`, `Süd` als Buchstabe +
  kombinierendes Zeichen), `Gynaekologie`, `Sued`, `Sud`, weiches Trennzeichen im Wort, Nullbreite oder BOM am Rand.
- Das ist die in T21 dokumentierte Folge, kein neuer Fehler. Die Daten und die Regionen im Code liegen in
  zusammengesetzter Form vor (`test_np_b06_3_beispieldaten_liegen_in_zusammengesetzter_unicode_form`, grün).
  Schluss, nicht gemessen: Kommt ein Name aus einer Quelle in zerlegter Form (z. B. Dateinamen unter macOS,
  manche PDF-Auszüge), meldet das Tool „nicht gefunden“; das ist ehrlich, aber unerwartet. Eine Normalisierung
  auf NFC vor dem Vergleich würde das beheben, ohne Verwechslungszeichen wieder anzunehmen (NFC, nicht NFKC).

## Neue Befunde

### NP06-1 · mittel · Gemeinsame Verbindung ist nicht threadfest, Lookups liefern dann still falsche Ergebnisse
- Fundstelle: `src/knowledge/schema.py:311` (`check_same_thread=False`, eine Verbindung je Prozess),
  `src/knowledge/tools/lookups.py:52` (`execute` und `fetchall` ohne Sperre).
- Nachstellung: `sh docs/pruefung/phase2/b06/nach/lauf.sh tests` →
  `test_np_gemeinsame_verbindung_aus_vielen_threads` rot. Zahlen aus `lauf.sh messung` (`MESSUNG threads`),
  je Thread 400 Durchläufe mit sechs Lookups:

  | Threads | Aufrufe | Ausnahmen | falsches Ergebnis ohne Ausnahme |
  |---|---|---|---|
  | 1 | 2 400 | 0 | 0 |
  | 2 | 4 800 | 17 | 48 |
  | 16 | 38 400 | 1 847 | 2 712 |

  Ausnahmen u. a. `InterfaceError: bad parameter or other API misuse`, `ValueError: zip() argument 2 is shorter`.
  Falsche Ergebnisse betreffen alle sechs geprüften Funktionen. Python 3.12.16, SQLite 3.46.1,
  `sqlite3.threadsafety == 3`. Die Zahlen stammen aus einem Lauf und schwanken (Wettlauf); der Test
  mit 16 Threads war in zwei von zwei Läufen rot.
- Einordnung: B03 und B04 haben genau das als „Ungeprüft“ gemeldet; der Test der Autoren
  (`tests/knowledge/test_schema.py:374`) nutzt nur einen einzelnen fremden Thread. Heute ruft kein Produktivcode
  die Wissensbasis aus Threads auf (gemessen: `to_thread`, `run_in_executor`, `ThreadPool` kommen in `src/`
  nicht vor, `threading` nur in `src/core/store.py` und `schema.py`). Der Mangel ist also schlafend. Er ist
  trotzdem „mittel“, weil der Vertrag (1.2) die Verbindung ausdrücklich für fremde Threads öffnet und das
  Fehlerbild die Kernzusage „rät nie“ bricht: Es kommt ein plausibel aussehendes, falsches Ergebnis zurück.
- Vorschlag: eine Sperre um `execute` + `fetchall` (in `schema.py` bereitstellen, in `_zeilen` benutzen) oder eine
  Verbindung je Thread; dazu ein Test mit mindestens 8 Threads. Bis dahin in CLAUDE.md festhalten: Lookups nur
  aus der Ereignisschleife.

### NP06-2 · mittel · Der Vorsatz „Beispiel: “ aus B06-4 steht wörtlich in den erzeugten Fällen
- Fundstelle: `src/agents/fallstrom/gen_ueberweisung_diktat.py:470` und `:570` (übernimmt `icd.bezeichnung`
  unverändert); zum Vergleich `src/agents/fallstrom/gen_abrechnung.py:597` (`_kern` entfernt den Vorsatz).
- Nachstellung: `lauf.sh messung`, `MESSUNG gen_ueberweisung_diktat_600_entwuerfe` (600 Entwürfe im Mock):
  - Arztbrief: 300 von 300 Diktaten enthalten „Beispiel:“ im Freitext, z. B.
    `Diagnose Doppelpunkt Beispiel: zu schneller Herzschlag als Beschwerde ICD R00.0 Punkt neuer Absatz`.
  - Überweisung: 272 von 300 tragen im Feld `diagnose` die Bezeichnung mit Vorsatz, 112 beginnen mit
    `V. a. Beispiel:`, 29 verweisen in einer Überweisung auf „im Diktat“ bzw. „im Fall“ (z. B.
    `Bluthochdruck, im Diktat nicht genauer beschrieben`). Von den übrigen 28 tragen 4 einen anderen Text (Platzhalter),
    24 keinen Eintrag im Feld (Differenz, nicht einzeln gezählt).
  - Abrechnung (600 Fälle, 1080 Diagnosen): 1080 von 1080 ohne Vorsatz, keine Notiz enthält „Beispiel:“.
- Zum offenen Hinweis in T23 („Bezeichnungstexte in den Generatoren weichen von `icd.json` ab“): **heute nicht
  mehr so.** Kein Generator führt eigene Bezeichnungen. `gen-ueberweisung-diktat` nimmt sie wörtlich,
  `gen-abrechnung` wörtlich ohne den Vorsatz (0 andere Texte in 1080).
- Folgen (Schluss, nicht gemessen): (a) Jede Diagnose im Diktat trägt dieselbe Marke; die Aufgabe „Diagnose im
  Diktat finden“ wird zur Suche nach „Beispiel:“ und sagt in der Eval wenig. (b) Zwei Generatoren schreiben
  dieselbe Bezeichnung verschieden; das geplante `icd_suchen(text)` („exakt auf Wortebene“, Vertragsnachtrag
  B13-1) muss beide Formen treffen. (c) Eine Überweisung mit „im Diktat nicht genauer beschrieben“ ist als
  Testmaterial unstimmig.
- Vorschlag: eine gemeinsame Stelle, die die Kennzeichnung für Falltexte entfernt (wie `_kern`); die neun
  ICD-Texte mit Fallbezug neutral fassen (NP06-3). Zuständig: Strang Fallstrom und B03, nicht T21.

### NP06-3 · niedrig · Neun ICD-Bezeichnungen umschreiben die Katalogwendung mit Bezug auf „den Fall“; `build` prüft nur vier wörtliche Wendungen
- Fundstelle: `data/knowledge/icd.json:3` („im Diktat nicht genauer beschrieben“) und acht weitere Zeilen mit
  „im Fall offen“ / „im Fall nicht beschrieben“ (gezählt mit `grep -c "im Diktat\|im Fall" data/knowledge/icd.json` → 9);
  `src/knowledge/schema.py:114` und `:203`.
- Nachstellung: `MESSUNG build_icd_bezeichnung`: `build` nimmt an: „o. n. A.“ (mit Leerzeichen), „nicht naeher
  bezeichnet“, „n.n.bez.“, „andernorts nicht klassifiziert“, „nicht näher  bezeichnet“ (zwei Leerzeichen),
  beliebigen Text hinter dem Vorsatz, einen einzelnen Buchstaben.
- Einordnung: Die Aussage „`build` setzt das durch“ stimmt für den Vorsatz und vier Zeichenketten. Dass ein Text
  kein Katalogwortlaut ist, kann `build` nicht feststellen; das bleibt Annahme A08.
- Vorschlag: In STAND/README so benennen („prüft Vorsatz und vier Wendungen“); Fallbezug aus den neun Texten nehmen.

### NP06-4 · niedrig · `build` nimmt Werte an, die Lookups unerreichbar oder mehrdeutig machen
- Fundstelle: `src/knowledge/schema.py:182`–`205` (Inhaltsregeln), keine Regel für `icd.code`, leere Texte, Namen.
- Nachstellung: `MESSUNG build_sonstige`, alle „angenommen“: `icd.code` klein geschrieben, mit Leerzeichen am Rand,
  leer; `icd.kapitel`, `ebm.bezeichnung`, `fachrichtung.name`, `ebm_ausschluss.grund`, `ueberweisungsregel.hinweis`
  leer; `ebm.code` als Zahl und `ebm.punkte` als Text (SQLite wandelt um; von B03 als bekannt gemeldet);
  Fachrichtungsname doppelt in anderer Schreibweise oder gleich einem fremden Code; Ort `Testorf` oder
  `Demonstranten` (Kennwort als Wortteil); Standortname nur „synthetisch“; zwei Standorte in einer Region.
- Folgen (Schluss): Ein ICD-Code mit Leerzeichen am Rand wäre für `icd_lookup` nie auffindbar, weil die Eingabe
  getrimmt wird. Zwei Standorte je Region lässt `build` zu, `gen_termin.stammdaten()` laut eigenem Modulkopf
  nicht (gelesen, nicht ausgeführt).
- Vorschlag: `icd.code` gegen ein Muster und getrimmt prüfen, Pflichttexte nicht leer, Fachrichtungsnamen ohne
  Groß-/Kleinschreibung eindeutig, Kennwort am Wortanfang. Für die heutigen Daten ohne Wirkung (alle sauber).

### NP06-5 · niedrig · Stichworttests bemerken umgekehrte Regeln der Nacharbeit nicht (Teil von B06-8)
- Fundstelle: `tests/knowledge/test_regelwissen.py:144` (`test_regeln_aus_den_nachtraegen_vorhanden`).
- Nachstellung: `mutationen_np.sh`, alle drei wortzahlgleich und `364 passed`:
  - N04 `abrechnung.md`: „… beurteilt der Bereich nicht.“ → „… beurteilt der Agent selbst.“
  - N27 `abrechnung.md`: „Das ist weder ein Treffer noch ein ‚nicht gefunden‘.“ → „Das ist dann ein Treffer, …“ (Kern von B06-2, Fehlerzustand)
  - N28 `arztbrief.md`: „Dass es den Code gibt, genügt nicht.“ → „… genügt völlig.“ (Kern von B06-7)
- Bemerkt werden dagegen N24, N25, N26, N29 (unbekannte Codes, Behandlungstag, Altersformel, kleinster Code).
- Vorschlag: bis T51 je Nachtragsregel den ganzen Satz prüfen statt eines Stichworts; die Texte sind stabil und
  ändern sich selten.

### NP06-6 · niedrig · Liste der eigenen Regelsetzungen (B06-9) ist nicht vollständig
- Fundstelle (gelesen, kein Lauf): Regeln im Text, die in der Liste in STAND.md T22 fehlen:
  `src/knowledge/regeln/abrechnung.md:54` („Punktsummen werden berechnet, nie geschätzt“),
  `src/knowledge/regeln/ueberweisung.md:20` („deutet keine Abkürzung, deren Bedeutung nicht aus dem Text hervorgeht“),
  `src/knowledge/regeln/ueberweisung.md:40` („Der Versand enthält nur die Angaben, die die empfangende Stelle … braucht“).
  Stichprobe über `abrechnung.md`, `arztbrief.md`, `eingang.md`, `ueberweisung.md`; `datenschutz.md` nicht abgeglichen.
- Vorschlag: Liste ergänzen oder „vollständig“ streichen.

### NP06-7 · niedrig (Hinweis) · „Leerraum am Rand“ ist mehr als das Leerzeichen
- Fundstelle: `src/knowledge/tools/lookups.py:70` (`str.strip()`).
- Nachstellung: `MESSUNG randzeichen_icd_lookup_gefunden`: Ein Code wird trotz Randzeichen gefunden bei Tab,
  Zeilenumbruch, U+001F, U+0085, geschütztem Leerzeichen U+00A0, U+2003, U+3000; nicht bei Nullbreite U+200B,
  BOM U+FEFF, NUL. `diagnose_pruefen` verhält sich gleich.
- Einordnung: dokumentiert als „Leerraum am Rand“; kein Verstoß gegen den Vertrag, aber neben „Codes zeichengenau“
  erklärungsbedürftig. Kein Handlungsbedarf, wenn so gewollt; sonst nur ASCII-Leerraum abschneiden.

### Hinweis ohne Befundnummer: Präfixvergleich in den Generatoren
`gen_abrechnung.py:187`, `:255`, `:269` und `gen_ueberweisung_diktat.py:74` vergleichen mit einfachem Wortanfang
und ohne Blick in `icd`; das Tool vergleicht seit B06-1 auf der Punktgrenze und nur hinterlegte Codes. Gemessen
(`MESSUNG praefix_treffer`): heute 35 Paare nach beiden Regeln, kein Unterschied; 3000 Fälle ohne Abweichung
(B06-2 oben). Abgesichert ist das durch `tests/knowledge/test_schema.py:602`, nicht durch gleichen Code.

## Originaltests von B06

Gemessen: `3 failed, 174 passed` – die Zahl des Leads stimmt. Die Einordnung der drei roten stimmt ebenfalls:

| Test | Einordnung des Leads | Nachprüfung |
|---|---|---|
| `test_jede_fachrichtung_erreichbar_und_jede_region_besetzt` | Region „Mitte“ ohne Standort ist gewollt | Stimmt: steht im Vertragsnachtrag zu 1.3. Der Nachtrag ist nach dem Befund entstanden; es ist eine Entscheidung des Leads, kein Nachweis, dass der Befund falsch war. Das Tool liefert für „Mitte“ eine leere Trefferliste ohne `fehler` (B06-Test dazu grün). |
| `test_gemeldete_wortzahlen` | vergleicht mit den Wortzahlen vor der Nacharbeit | Stimmt. Gemessen: abrechnung 599, arztbrief 599, datenschutz 584, eingang 588, ueberweisung 577 – gleich den Zahlen in T22, alle ≤ 600. |
| `test_regeltext_und_tool_zu_nicht_gefundenem_code_stimmen_ueberein` | sucht den alten Wortlaut; Tool-Verhalten vom Lead nicht nachgemessen | Stimmt, und nachgemessen: Rot ist nur die erste Zeile (alter Satz). Der neue Satz lautet „Codes, die das Tool unter ‚unbekannt‘ nennt, begründen nichts …“. Das Tool passt dazu: `diagnose_pruefen("90110", ["E11.12345"])` → `erfuellt: false`, `passende: []`, `unbekannt: ["E11.12345"]` (`test_np_b06_2_tool_verhalten_zum_regeltext_nicht_gefundener_code`, grün). **Text und Tool stimmen heute überein.** |

## Mutationsprobe

**Original (`mutationen.sh`, 25 Mutationen):** am Prüftag 16 bemerkt, 9 nicht. Heute:

- bemerkt: 21 (M01–M03, M05, M07–M22, M25)
- nicht bemerkt: 1 – **M24** (Früherkennung für Männer als `w` in `ebm.json`; `364 passed`)
- nicht anwendbar: 3 – M04, M06, M23 („Muster nicht genau einmal gefunden (0x)“, der Code bzw. Text lautet anders)

Von den neun am Prüftag nicht bemerkten (M13–M17, M20, M22, M24, M25) werden heute acht bemerkt. Zwei davon nur
bedingt: M13–M15 fallen allein über den wörtlichen DDL-Vergleich auf (kein Verhaltenstest), M22 allein über die
Wortgrenze (siehe N04).

**Eigene Probe (`nach/mutationen_np.sh`, 29 Mutationen):** 26 bemerkt, 3 nicht bemerkt.

- Ersatz für die nicht anwendbaren: N01 (für M04), N02 (für M06), N03 (für M23) – alle bemerkt.
- N04 (M22 wortzahlgleich): nicht bemerkt.
- Stellen der Nacharbeit: B06-1 N05–N08, B06-3 N09–N11, B06-10 N12–N14, B06-4 N15–N16, B06-6 N17–N19,
  B06-5 N20–N23 – alle 19 bemerkt.
- Regeltexte ins Gegenteil: N24–N26, N29 bemerkt; N27, N28 nicht bemerkt (NP06-5).

Zusammen, ohne Doppelzählung der ersetzten: 51 anwendbare Mutationen, 47 bemerkt, 4 nicht bemerkt
(M24, N04, N27, N28). Alle vier betreffen Inhalte, die nur ein fachlicher Abgleich oder das Regel-Audit (T51)
prüfen kann, keine die Tools.

## Harte Regeln

- Kennzeichnung: Alle 9 JSON-Dateien beginnen mit `_hinweis` „Vereinfachter Beispielauszug …“, `meta.kennzeichnung`
  gleich `schema.KENNZEICHNUNG` (B06-Test grün, Matrix `kennzeichnung-anders`/`-fehlt` abgelehnt), alle 5 Regeltexte
  beginnen mit „Vereinfachtes Beispiel“. ICD-Bezeichnungen zusätzlich je Zeile mit „Beispiel: “. EBM-Bezeichnungen
  tragen keine Kennzeichnung je Zeile (0 von 39), nur über Datei, `meta.ebm_hinweis` und die Tool-Beschreibung
  („EBM-Beispielziffer“).
- Selbst formuliert: ICD-Texte sind Umschreibungen in Alltagssprache (gelesen, alle 55). EBM-Ziffern liegen im
  Bereich 9xxxx (B06-Test grün). Ob ein Text zufällig einem Katalogwortlaut gleicht, ist nicht prüfbar (unten).
- Echte Namen, Praxen, Kassennummern (`MESSUNG harte_regeln`, `standorte`): in `data/knowledge/*.json` keine
  Ziffernfolge ab 6 Stellen, keine Mail-Adresse, keine URL; in den Regeltexten keine Ziffer. Standorte heißen
  „Musterpraxis-Verbund … (synthetisch)“ in „Beispielhafen“, „Testingen am Musterberg“, „Probestedt-Fiktiv“,
  „Demohausen-Erfunden“. In `src/agents/fallstrom/` gelesen: Namenslisten erkennbar erfunden („Mustrid“,
  „Beispielmann“), Versichertennummer `X000…`, Vorwahl `0000`, Postleitzahl `00000`, „Synthetische Hausarztpraxis NN“.
  Kein Fund.

## Ungeprüft

- Nähe der ICD- und EBM-Bezeichnungen zum amtlichen Wortlaut: Es liegt kein Verzeichnis im Repo, ein Abgleich aus
  dem Gedächtnis wäre geraten. Ebenso, ob die vier Ortsnamen oder eine 9xxxx-Ziffer zufällig real existieren.
- Live-Modus: kein Aufruf eines echten Modells. Ob ein Modell die Tools richtig benutzt, die Regeltexte befolgt
  und ob die Texte im Cache landen, ist offen (wie in T21/T22 gemeldet).
- `make test-int` (Suite gegen echtes Redis) habe ich nicht ausgeführt; die Wissensbasis nutzt kein Redis.
- B06-9: nur gelesen; `datenschutz.md` nicht gegen die Liste abgeglichen.
- NP06-1: nur im Test-Container gemessen (Python 3.12.16, SQLite 3.46.1); Ursache im Einzelnen nicht untersucht.
- NP06-2: nur der Mock-Pfad der Generatoren; was ein echtes Modell aus den Fakten formuliert, ist offen.
- Verhalten von `gen_termin.stammdaten()` bei zwei Standorten je Region (NP06-4): gelesen, nicht ausgeführt.
- Das Dashboard und die Agenten der Phase 3 als Nutzer der Tools gibt es noch nicht bzw. waren nicht Auftrag.
