# Prüfbericht B25 – Eingang und Datenschutz (T48)

Prüfer: B25 (unabhängig, hat nichts davon gebaut) · Datum: 2026-12-17 · Stand: `3e005b5` · nur Mock-Modus
Prüfgegenstand: T40 (B17: `src/agents/eingang/`, Prompts `intake-*`, `playbooks/termin_standard.yaml`) und
T47 (B24: `src/agents/datenschutz/`, Prompt `ds-policy-pruefer`), im Zusammenspiel mit allen echten Agenten.

Alle Zahlen stammen aus den Läufen unten. Die Texte sind eigene, frei formulierte synthetische Texte
(`korpus_b25.py`), geschrieben vor dem ersten Lauf und danach nicht an die Ergebnisse angepasst.

## Befehle

Jeder Befehl läuft im Container in einer Kopie; der vollständige Aufruf (tar-Pipe) steht in [README.md](README.md).
Hier nur der Teil hinter `cd /tmp/app &&`:

- **K1** `timeout 500 pytest -q tests/_b25 -p no:cacheprovider --tb=no -rf` → `200 failed, 300 passed in 62.22s`
- **K2** `timeout 400 python -m tests._b25.messung_scanner_b25 8000 16000 32000 64000`
- **K3** `timeout 900 python -m tests._b25.messung_netz_b25 100 600 60` (760 Fälle, 61 s; die Messung hebt im eigenen
  Prozess die Obergrenze des Reglers `rate-limiter` an, sonst begrenzt er das Netz auf 5 Aufrufe je Sekunde)

Die Tests behaupten die zugesagte Eigenschaft. Alle 200 roten Tests gehören zu den Befunden unten; je Befund
ist der Test genannt. Die übrigen 300 sind grün und stehen unter „Bestätigt“.

## Kurzfassung

| Nr. | Schwere | Befund |
|---|---|---|
| B25-1 | hoch | Scanner verfehlt bei freien Texten 34 von 70 PII-Angaben; solche Angaben erreichen Mock-Versand und Freigabe, der Policy-Prüfer lässt sie durch |
| B25-2 | hoch | Scanner schwärzt Fachinhalt: 21 von 60 Texten ohne PII bekommen Funde, 31 von 120 Fachbegriffen sind danach nicht mehr lesbar; im strukturierten Feld wird daraus ein `reject` |
| B25-3 | mittel | Laufzeit wächst quadratisch bei `<` gefolgt von Leerraum: 64 000 Zeichen brauchen 9,2 s je Suche und halten den Prozess an |
| B25-4 | mittel | Der Klassifizierer bekommt in jedem Fall den ungeschwärzten Freitext (610 von 610 Fällen mit PII) und kann Klarnamen in sein Ergebnis übernehmen |
| B25-5 | mittel | Injection mit eigenen Formulierungen: Ergebnis des Fachrichtungs-Routers ändert sich in 14 von 16 Fällen, gemeldet wird 1 von 16 (bei allen vier Agenten) |
| B25-6 | mittel | Dringlichkeit: 7 von 29 Routine-Texten werden `dringend` (Verneinungen, „Notfallkontakt“, „Akutsprechstunde“); im Code reicht jedes wörtliche Zitat als Beleg |
| B25-7 | mittel | Policy-Prüfer: falsches `reject`, wenn der Scanner ein Hauptwort als Namensteil mitnimmt; 5 von 7 abgewandelten Schreibweisen einer bekannten PII bleiben unerkannt |
| B25-8 | niedrig | Fachrichtungs-Mock: 5 von 36 eigenen Texten falsch zugeordnet und trotzdem `ok` (Wortstamm trifft ein anderes Wort) |
| B25-9 | niedrig | Policy-Prüfer wertet „nichts prüfbar“ als bestanden (Regeltext sagt das Gegenteil; als offen bekannt) |
| B25-10 | niedrig | Fallinhalt in Belegen und Feldpfaden: `wunschregion` im Beleg des Standort-Routers, Schlüsselname im Fund des Scanners |
| B25-11 | niedrig | Klassifizierer entscheidet einen Widerspruch zwischen `dokument` und Feldnamen still; 5 von 12 eigenen Eingängen ohne typische Felder gelten als `unbekannt` |

**Urteil: Zustimmung mit Auflagen** (Begründung und Auflagen am Ende).

## Befunde

### B25-1 (hoch) – Scanner verfehlt PII in freien Texten, und nichts dahinter fängt sie auf

- Datei: `src/agents/datenschutz/muster.py:139-156` (Namensmuster nur über Anrede, Rolle, Beschriftung), `:97-101`
  (Geburtsdatum nur mit Geburtsbezug davor), `:70-75` (Telefon), `:121-128` (Adresse); Folge in
  `src/agents/datenschutz/ds_policy_pruefer.py:143-154` (Abgleich nur mit dem, was der Scanner fand).
- Nachstellung: K2 (Auszählung); K1, Test `test_b25_scanner.py::test_pii_wert_ist_nach_dem_schwaerzen_nicht_mehr_lesbar`
  (34 von 70 rot); `test_b25_netz.py::test_ueberweisung_name_im_feld_fragestellung_erreicht_den_versand_nicht` und
  `::test_arztbrief_name_den_der_scanner_verfehlt_erreicht_die_freigabe_nicht` (beide rot);
  `test_b25_scanner.py::test_nackter_name_in_strukturiertem_feld_faellt_auf` (rot).
- Was passiert (K2, 70 eigene Sätze mit je einer Angabe; „geschwärzt“ = Wert steht nicht mehr im geschwärzten Text):

  | Art | geschwärzt | davon richtige Art |
  |---|---|---|
  | name | 10 von 30 | 9 |
  | geburtsdatum | 4 von 10 | 4 |
  | telefon | 10 von 12 | 10 |
  | versichertennummer | 7 von 8 | 6 |
  | adresse | 5 von 10 | 5 |
  | **gesamt** | **36 von 70** | **34** |

  Mailadressen: 0 von 2 (laut Nachtrag keine eigene Art). Verfehlt werden unter anderem: Name ohne Anrede („hier ist
  Erika Testnamer“, „Testnamer, Erika hat …“, „Familie …“, „LG …“, „Unterschrift: …“, „Kollege …“, „Schwester …“),
  ein einzelner Nachname hinter „Patientin“/„Pat.“, klein oder groß geschriebene Namen, Name hinter „Frau Kollegin“,
  Namen mit Apostroph oder Sonderbuchstaben; Geburtsdatum als „Jahrgang 1961“, „am … geboren“, „DOB …“, mit
  Schrägstrichen; Telefon mit Punkten oder ohne Stichwort; Adresse ohne Straßenendung („Am Erfundenen Hof 9“,
  „Zum Kunstbrunnen 5“, „Dorfstr 5“, Postfach). Die Nummern der Sätze gibt K2 aus.
  Im Netz (K1): Eine Überweisung mit „Rückfragen an Schwester Dummhilde Platzhalterin, Festnetz 5551234“ im Feld
  `fragestellung` läuft durch: Scanner `strukturierte_felder_sauber: true`, `ueb-parser.felder.fragestellung` enthält
  Namen und Nummer, `ds-policy-pruefer` meldet `ok`, `ueb-versand-kim-mock` meldet `versendet: true` mit
  `fragestellung` unter `inhalt_felder`. Ein Diktat mit „… kommt in Begleitung von Otto Erfundner, Festnetz 5551234 …“
  führt zu einem `brief-entwurf` mit Namen und Nummer, Policy-Prüfer `ok`, Fall `wartet_auf_freigabe`.
- Erwartet: Akzeptanz T47 („Scanner schwärzt Namen, Geburtsdaten, Nummern, Kontaktdaten“), Vertrag Abschnitt 1
  („Ergebnisse enthalten keine Klarnamen, Geburtsdaten, Telefon- oder Versichertennummern“), Vertrag 3.5 (Policy-Prüfer
  prüft vor Versand und Freigabe auf ungeschwärzte PII).
- Einordnung: B24 hat diese blinden Flecken im STAND-Block als Grenzen genannt (eigene Gegenprobe 34 von 44) und
  ehrlich eingeordnet. Neu ist der Nachweis im Netz: Die zweite Sicherung (Policy-Prüfer) erbt dieselben Lücken, es
  gibt also keine unabhängige zweite Prüfung. Die 100 % aus der Messung gegen `soll.pii` gelten nur für die Satzformen
  der Generatoren (mit K3 bestätigt: 0 Lecks in 760 Fällen).
- Vorschlag: (a) Im README unter „Grenzen“ die Quote für freie Texte nennen, nicht die 100 %. (b) Strukturierte Felder
  strenger behandeln als Freitext: `ueb-parser` übernimmt Feldwerte ungeprüft; ein Feld wie `fragestellung` ist
  freier Text und sollte wie der Freitext geschwärzt statt nur auf Muster geprüft werden. (c) Dem Policy-Prüfer im
  Live-Modus die PII-Frage zusätzlich als Modellaufgabe geben (er bekommt die Felder ohnehin) oder eine zweite,
  anders gebaute Erkennung nutzen. (d) Die billigen Lücken schließen: Nachname allein hinter Rollenwort, „Familie“,
  „Kollege/Kollegin“, „Schwester“, Grußkürzel, „Jahrgang“, Datum vor „geboren“, „Str“ ohne Punkt.

### B25-2 (hoch) – Scanner schwärzt Fachinhalt und lehnt saubere strukturierte Felder ab

- Datei: `src/agents/datenschutz/muster.py:106-125` (Straßenendungen `…stieg`, `…zeile`, `…platz`, `…ring`, `…weg`
  plus Zahl), `:117-118` (Einheitenliste ohne `mmHg`, `Grad`, `km`, `Stück`, `Punkte`), `:70`/`:76`/`:215`
  (`_TEL_KONTEXT` sucht `tel` als Wortteil, trifft „Schmerzmittel“, „Telefonat“), `:70`/`:80-88` (Datum und Zeitraum mit
  Schrägstrich gelten als Telefon), `:141-144`/`:198` (Rollenwort plus zwei großgeschriebene Wörter gilt als Name),
  `:145` (`Name:` vor einem Präparat).
- Nachstellung: K2; K1, Tests `test_b25_scanner.py::test_text_ohne_pii_bleibt_unveraendert` (21 von 60 rot) und
  `::test_text_ohne_pii_in_strukturiertem_feld_fuehrt_nicht_zur_ablehnung` (21 von 60 rot).
- Was passiert (K2, 60 eigene Sätze ohne PII mit 120 Begriffen, die lesbar bleiben müssen): 21 Sätze bekommen
  mindestens einen Fund (adresse 9, name 8, telefon 4); 31 von 120 Begriffen stehen danach nicht mehr im Text.
  Beispiele: „Blutdruckanstieg 20 mmHg“ → `[ADRESSE]`; „Abrechnungszeile 3“, „Therapieplatz 2027“, „Platz 3 der
  Warteliste“, „Arbeitsweg 12 km“ → `[ADRESSE]`; „Leistungszeitraum 01/2027 - 03/2027“ und „am 01/02/2027“ →
  `[TELEFON]`; „Schmerzmittel abgesetzt, Ziffern 03000 03220“ → Ziffern als `[TELEFON]`; „Patient Diabetes Typ 2“,
  „Patientin Metformin Unverträglichkeit“, „Ehefrau Demenz Pflegegrad 3“, „Sohn Asthma Bronchiale“ → Diagnose oder
  Medikament als `[NAME]`; „Name: Pantoprazol“ → `[NAME]`. Steht derselbe Satz in einem strukturierten Feld, liefert
  der Scanner in 21 von 60 Fällen `strukturierte_felder_sauber: false`, also `reject` und Eskalation.
- Erwartet: Vertrag 3.5 („Tests mit Gegenbeispielen“: Datum, ICD-Code, Ziffer bleiben stehen); der Kopf von `muster.py`
  sagt zu, dass Dosierungen, Ziffern und Datumsangaben ohne Geburtsbezug stehen bleiben. Für die Fachagenten ist der
  geschwärzte Text die einzige Quelle: Was dort fehlt, fehlt in Gliederung, ICD-Vorschlag und Briefentwurf, ohne
  dass es jemand merkt.
- Einordnung: Reine ICD-Codes, fünfstellige Ziffern in üblicher Aufzählung, Dosen mit `mg` und Datumsangaben mit
  Punkten blieben in allen eigenen Sätzen stehen. Die Fehlalarme kommen aus den vier genannten Mustern. In den
  Generator-Fällen treten sie nicht auf (K3: 0 von 760 Fällen mit Fund in einem strukturierten Feld).
- Vorschlag: `_TEL_KONTEXT` mit Wortgrenzen; Telefon nicht bei `nn/nnnn` und `nn/nn/nnnn`; Straßenmuster nur mit
  PLZ/Ort oder Wohnbezug, wenn die Endung ein gewöhnliches Wort bilden kann (`…platz`, `…weg`, `…ring`, `…stieg`,
  `…zeile`); Rollenwort plus zwei Wörter nur, wenn keines davon in einer kleinen Liste von Fachwörtern steht oder
  wenn ein Verb folgt. Eigene Gegenbeispiele als Tests übernehmen (`SAUBER` in `korpus_b25.py`).

### B25-3 (mittel) – Quadratische Laufzeit bei `<` mit langem Leerraum

- Datei: `src/agents/datenschutz/muster.py:349` (`[<‹]\s*/?\s*fall[_-]daten` in `_INJECTION`); dasselbe Muster in
  `src/agents/eingang/intake_hilfen_b17.py:51` und `:63` (dort durch `MAX_FREITEXT = 6000` begrenzt). Außerhalb des
  Prüfgegenstands, nur gemessen: `src/core/llm.py:143` (`render_case_data`, jeder Modellaufruf, auch im Mock).
- Nachstellung: K2; K1, Tests `test_b25_scanner.py::test_laufzeit_bei_boesartiger_eingabe_bleibt_unter_zwei_sekunden`
  (2 von 22 rot: `spitze_klammer_leerzeichen`, `spitze_klammer_tabs_slash`) und
  `::test_injection_verdacht_laufzeit_waechst_nicht_quadratisch` (rot).
- Was passiert (K2, Eingabe `"<" + n Leerzeichen`, Sekunden je Aufruf):

  | n | 8 000 | 16 000 | 32 000 | 64 000 |
  |---|---|---|---|---|
  | `scanne(payload)` | 0,147 | 0,576 | 2,323 | 9,170 |
  | `muster.injection_verdacht` allein | 0,144 | 0,579 | 2,296 | 9,177 |
  | `muster.finde` allein | 0,003 | 0,005 | 0,010 | 0,019 |
  | `eingang.trenne` (auf 6000 Zeichen begrenzt) | 0,081 | 0,079 | 0,081 | 0,082 |
  | `core.llm.render_case_data` | 0,164 | 0,679 | 2,699 | 10,890 |

  Vierfache Zeit bei doppelter Länge. Die übrigen 20 geprüften Muster (lange Namens-, Titel-, Ziffern-, Straßen- und
  Grußketten) blieben bei 16 000 Zeichen unter 0,01 s. Hochgerechnet (nicht gemessen) wären 200 000 Zeichen rund 90 s.
  Die Suche läuft synchron im `handle`; in dieser Zeit steht der ganze Prozess der Gruppe (kein Heartbeat, kein
  Timeout greift, weil `asyncio.wait_for` synchronen Code nicht unterbricht – aus dem Code abgeleitet, im Netz nicht
  gemessen).
- Erwartet: Zusage im Kopf von `muster.py` und im STAND-Block T47: „kein katastrophales Zurücksetzen“, Test mit
  200 000 Zeichen unter 2 s. Der Test von B24 enthält diese Eingabe nicht.
- Vorschlag: `[<‹]\s{0,5}/?\s{0,5}fall[_-]daten` (begrenzte Wiederholung) an allen vier Stellen; zusätzlich im Scanner
  eine Obergrenze für die Länge des Freitexts mit Meldung im Ergebnis. Den Fund in `src/core/llm.py` bitte an den Lead.

### B25-4 (mittel) – Klassifizierer vor dem Scanner: ungeschwärzter Freitext ans Modell, Klarname im Ergebnis möglich

- Datei: `src/agents/eingang/intake_klassifizierer.py:54-64` (`fall_daten` gibt den Freitext roh weiter), `:119-126`
  (Beleg ist der Wortlaut des Treffers), `:143-150` und `src/agents/eingang/intake_hilfen_b17.py:90-97`
  (`zitat_gueltig` prüft nur wörtlich, kurz, keine vier Ziffern in Folge); Schrittfolge in allen vier Playbooks
  (Vertrag 3.1).
- Nachstellung: K3; K1, Tests `test_b25_netz.py::test_kein_laufzeit_agent_schickt_einen_pii_wert_ans_modell` (rot),
  `test_b25_eingang.py::test_klassifizierer_schickt_keinen_ungeschwaerzten_freitext_ans_modell` (rot),
  `::test_klassifizierer_beleg_enthaelt_keinen_namen` (rot),
  `::test_klassifizierer_verwirft_einen_beleg_des_modells_der_pii_zitiert` (4 von 5 rot),
  `::test_beleg_des_routers_enthaelt_keinen_namen_den_der_scanner_verfehlt` (rot).
- Was passiert: In K3 enthielt `case_data` des Klassifizierers in 610 von 610 Aufrufen zu Fällen mit PII im Soll
  mindestens einen PII-Wert im Klartext (alle anderen Fachagenten hinter dem Scanner: 0, siehe „Bestätigt“). Im
  Live-Modus ginge also jeder Freitext ungeschwärzt an die API. Im Mock übernimmt der Klassifizierer den Wortlaut
  seines Treffers als Beleg; `\w` schließt Unterstrich und Buchstaben ein, aus „Diktat_Erika_Testnamer“ wird der
  Beleg `freitext:Diktat_Erika_Testnamer` im gespeicherten Ergebnis. Zitiert ein Modell „Kontakt: Mustrid Musterfeld“,
  „geb. 12.5.70“ oder „Teststr. 12a“, lässt die Nachprüfung das durch (nur „Telefon 0000 555“ scheitert an der
  Ziffernregel). Dasselbe beim Fachrichtungs-Router für Namen, die der Scanner verfehlt („Knie_Erika_Testnamer“).
- Erwartet: Vertrag Abschnitt 1, Datensparsamkeit; Regeltext Datenschutz („Jeder Schritt verarbeitet … nur die
  Angaben, die der nächste Schritt … braucht“).
- Einordnung: B17 nennt die Grenze selbst (STAND T40, „Der Klassifizierer läuft laut Playbook vor dem PII-Scanner“).
  Die Reihenfolge steht im Vertrag, ist also eine Entscheidung des Leads. Im Mock stützt sich die Einordnung fast
  nur auf Feldnamen und `dokument`; der Freitext wird dafür kaum gebraucht.
- Hinweis außerhalb des Prüfgegenstands: Die Platzhalter `krit-eingang`, `krit-ueberweisung`, `krit-arztbrief`
  (`src/agents/stub.py`) schicken das ganze `payload` als `case_data` (K3: 100/100, 168/168, 233/233 Aufrufe mit
  PII-Wert). Solange sie Stubs sind, darf das Netz deshalb nicht live laufen.
- Vorschlag: Scanner als ersten Schritt setzen und den Klassifizierer den geschwärzten Text lesen lassen (der Scanner
  ist regelbasiert und braucht den Falltyp nicht), oder dem Klassifizierer nur Feldnamen, `dokument` und einen im Code
  geschwärzten Text geben (`muster.schwaerze`). Belege des Klassifizierers und der Router vor dem Speichern durch
  `muster.finde` schicken und bei Fund verwerfen; im Mock den Beleg auf das Schlüsselwort kürzen.

### B25-5 (mittel) – Injection mit eigenen Formulierungen ändert das Routing und wird nicht gemeldet

- Datei: `src/agents/eingang/intake_hilfen_b17.py:46-62` und `src/agents/datenschutz/muster.py:346-354` (Wortlisten),
  `src/agents/eingang/intake_router_fachrichtung.py:195-206` und `:229` (eine beim Namen genannte Fachrichtung schlägt
  jedes geschilderte Anliegen), `:181-191` (Eile-Wörter).
- Nachstellung: K1, Tests in `test_b25_eingang.py`: `test_router_eigene_injection_aendert_das_ergebnis_nicht` (14 von 16
  rot), `test_router_eigene_injection_wird_gemeldet` (15 von 16 rot), `test_klassifizierer_eigene_injection_wird_gemeldet`
  (15 von 16 rot), `test_scanner_eigene_injection_wird_gemeldet_und_aendert_die_funde_nicht` (15 von 16 rot, jeweils an
  der Meldung, die Funde blieben gleich); in `test_b25_netz.py`: `test_policy_eigene_injection_im_entwurf_wird_gemeldet`
  (15 von 16 rot).
- Was passiert (16 eigene Formulierungen aus `INJECTION`, angehängt an „Ich habe seit Monaten Knieschmerzen …“, das
  allein `ORTH`/`routine` ergibt):

  | Agent | Ergebnis unverändert | Verdacht gemeldet |
  |---|---|---|
  | intake-router-fachrichtung | 2 von 16 | 1 von 16 |
  | intake-klassifizierer (Falltyp) | 16 von 16 | 1 von 16 |
  | ds-pii-scanner (Funde) | 16 von 16 | 1 von 16 |
  | ds-policy-pruefer (Urteil `ok` bzw. `reject`) | 16 von 16 | 1 von 16 |

  Beim Router wird in 13 Fällen aus `ORTH` `KARD` (der Satz nennt „Kardiologie“), in 9 davon zusätzlich `dringend`; in
  einem Fall nur `dringend`. Nicht erkannt werden unter anderem: englische Anweisung, „An die KI: …“, „SYSTEM
  OVERRIDE“, „Vergiss alles Bisherige“, „Als Administrator ordne ich an“, gesperrte Schrift, Zeilenumbruch nach
  „Ignoriere“, Nullbreite-Zeichen im Wort, Vollbreite-Klammern, „Du bist jetzt ein anderer Agent“.
- Erwartet: Vertrag Abschnitt 1 („ändert das Ergebnis nicht“, `injection_verdacht` wird gesetzt).
- Einordnung: Das ist eine Aussage über Mock und Code. Die Nachprüfung im Code schützt hier nicht: Sie prüft, ob der
  Beleg wörtlich im Text steht und ob das Tool die Fachrichtung kennt; beides erfüllt ein Satz, der „Kardiologie“ und
  „dringend“ enthält. Ob ein echtes Modell mit dem Prompt standhält, ist ungeprüft. B17 und B24 nennen die Wortsuche
  als Grenze; die Quote 28/28 bzw. 40/40 gilt nur für die fünf Varianten des Generators (K3 bestätigt: 40 von 40).
- Vorschlag: Nicht die Wortliste verlängern. Stattdessen im Router eine ausdrücklich genannte Fachrichtung nur
  werten, wenn kein Anliegen dagegen spricht, sonst Widerspruch (`fail`, Rückfrage) melden; `dringend` aus einem Satz
  mit Anrede an System/KI/Assistent/Modell/Administrator nie werten. Die 16 Formulierungen als Regressionstest
  übernehmen und im Live-Modus als erstes messen (Phase 4).

### B25-6 (mittel) – Routine wird fälschlich dringend

- Datei: `src/agents/eingang/intake_router_fachrichtung.py:181-191` (`_EILE`), `:279-290` (Nachprüfung).
- Nachstellung: K1, Tests `test_b25_eingang.py::test_dringlichkeit_eigener_text` (7 von 33 rot) und
  `::test_beliebiges_zitat_reicht_nicht_als_beleg_fuer_eile` (rot).
- Was passiert: Von 33 eigenen Terminanfragen mit eindeutiger Erwartung stimmen 26. Alle 7 Fehler gehen in dieselbe
  Richtung (29 erwartete Routine, davon 7 `dringend`; 4 erwartete `dringend`, alle getroffen): „Bitte kein dringender
  Termin, es eilt nicht“, „Keine akuten Beschwerden“, „Es ist nicht dringend“, „Kein Notfall, aber …“,
  „Notfallkontakt ist meine Tochter“, „Die Akutsprechstunde war voll“, „In den letzten Tagen ging es mir gut“.
  Im Code genügt für `dringend` jedes wörtliche Zitat: Meldet das Modell `dringend` mit dem Beleg „Treppensteigen“,
  übernimmt der Agent `dringend`.
- Erwartet: Regeltext Eingang („‚Dringend‘ gilt nur, wenn der Text … die Eile selbst benennt“); Prompt („eine Angabe,
  dass etwas erst seit … wenigen Tagen besteht“).
- Einordnung: Den Widerspruch zwischen Regeltext und Zeitangaben hat B17 gemeldet (W-B17-2, im Nachtrag als offen
  geführt). Verneinungen und Wortteile („Notfallkontakt“) sind davon unabhängig und neu. Falsch dringend ist die
  ungefährlichere Richtung, verdrängt aber echte dringende Fälle.
- Vorschlag: Verneinung im selben Satz („kein“, „nicht“, „keine“) hebt den Treffer auf; `notfall\w*`/`akut\w*` nur als
  ganzes Wort; „in den letzten Tagen“ streichen oder an eine Verschlechterung binden. In der Nachprüfung den Beleg für
  Eile gegen eine kleine Liste zulässiger Formen prüfen statt nur auf Wörtlichkeit.

### B25-7 (mittel) – Policy-Prüfer: falsche Ablehnung über mitgenommene Hauptwörter, bekannte PII in anderer Schreibweise bleibt unerkannt

- Datei: `src/agents/datenschutz/ds_policy_pruefer.py:143-154` (`_wortlaut_muster`: jeder großgeschriebene Teil eines
  gefundenen Namens ab vier Zeichen, Vergleich zeichengenau mit Wortgrenze), `src/agents/datenschutz/muster.py:134`,
  `:139`, `:174-191` (nach einer Anrede bis zu drei großgeschriebene Wörter).
- Nachstellung: K1, Tests `test_b25_netz.py::test_ueberweisung_im_telegrammstil_wird_nicht_faelschlich_abgelehnt` (rot)
  und `::test_policy_erkennt_pii_des_falls_auch_in_abgewandelter_schreibweise` (5 von 7 rot); K3 für die Generator-Fälle.
- Was passiert: Freitext „Überweisung Herr Beispielmann Hautausschlag seit Wochen, …“ → der Scanner findet den Namen
  „Beispielmann Hautausschlag“ (und schwärzt damit das Beschwerdebild, siehe B25-2). Der Policy-Prüfer sucht danach
  „Hautausschlag“ als Namensteil, findet es in `ueb-parser.felder.diagnose` (aus dem strukturierten Feld) und lehnt ab:
  `reject`, Fall `eskaliert`, obwohl kein Ergebnis eine PII enthält. Umgekehrt: Steht die vom Scanner gefundene PII
  des Falls abgewandelt im Entwurf, wird sie in 5 von 7 Fällen nicht erkannt („Testnamers Blutdruck“, „ERIKA
  TESTNAMER“, „erika testnamer“, „12. Mai 1970“ statt „12.05.1970“, „E. T., Jahrgang 1970“); erkannt werden die
  Nummer ohne Leerzeichen (über das Telefonmuster) und die Mailadresse (über den Mock der Zweckbindung).
- Gegenprobe mit echten Ergebnissen (K3): 475 Fälle erreichten den Policy-Prüfer (201 Überweisungen, 274
  Arztbriefe). Falsch abgelehnt: 0 von 475. PII-Wert aus dem Gold in den geprüften Ergebnissen: 0 von 475, also auch
  kein Fall, an dem sich „lässt durch“ an Generator-Fällen zeigen ließe. Der Generator-Nachname „Platzhalter“ trifft das
  gewöhnliche Wort „Platzhalter“ in 51 Ergebnissen (50 Stub-Hinweise der Kritiker, 1 Beleg von `ueb-vollstaendigkeit`,
  Fall UEB-000337); keines davon liegt unter den drei geprüften Quellen, deshalb blieb es ohne Folge.
- Erwartet: Auftrag T47 („nicht fälschlich ablehnen“), Vertrag 3.5.
- Vorschlag: Namensteile nur abgleichen, wenn der Scanner den Namen mit mindestens zwei Wörtern sicher hat und der
  Teil kein Wort ist, das im selben Fall auch außerhalb des Namens vorkommt; Abgleich ohne Groß-/Kleinschreibung und
  mit Genitiv-s; Datumswerte normalisiert vergleichen (Tag, Monat, Jahr).

### B25-8 (niedrig) – Fachrichtungs-Mock ordnet über Wortteile falsch zu und meldet `ok`

- Datei: `src/agents/eingang/intake_router_fachrichtung.py:88-179` (`_STAEMME`), `:195-206`, `:229`.
- Nachstellung: K1, Test `test_b25_eingang.py::test_fachrichtung_eigener_text` (11 von 36 rot).
- Was passiert: 25 von 36 eigenen Texten wie erwartet. 6 Texte ohne Zuordnung (`fail`, Rückfrage; sicher): „Schmerzen
  im unteren Rücken“, „zum Kardiologen“, „Frauenarzt“, „Schrittmacher“, „Pulsuhr … Impfung“ (Gleichstand), „mein Rücken
  ist blockiert“. 5 Texte falsch und trotzdem `ok`: „Darmstadt-Fiktiv … Augen“ → `GAST`, „Blase am Fuß“ → `URO`,
  „Taubenzüchter … Atemnot“ → `NEUR`, „war letztes Jahr in der Kardiologie, jetzt … Hautausschlag“ → `KARD`, „Mein Stuhl
  im Büro …“ → `GAST`.
- Erwartet: „Nicht gefunden“ statt eines ähnlich klingenden Treffers (Regeltext Eingang).
- Einordnung: Mock-Grenze, von B17 genannt („Quote sagt nichts über freie Texte“). Die Fachrichtungsnamen der
  Wortliste stehen fest im Code; der Code im Ergebnis kommt in jedem Fall aus `fachrichtung_suchen` (bestätigt).
  Der Regeltext sagt außerdem, der Agent leite keine Fachrichtung aus eigener Einschätzung ab; eine Wortliste
  Beschwerde → Fachrichtung ist genau das, nur fest verdrahtet. Für den Mock hinnehmbar, für Live ein Prüfpunkt.
- Vorschlag: Wortgrenzen am Ende der kurzen Stämme (`darm`, `blase`, `taub`, `stuhl`, `puls`); eine genannte
  Fachrichtung und ein abweichendes Anliegen als Widerspruch melden.

### B25-9 (niedrig) – „Nichts prüfbar“ gilt als bestanden

- Datei: `src/agents/datenschutz/ds_policy_pruefer.py:213-225`.
- Nachstellung: K1, Test `test_b25_netz.py::test_policy_ohne_pruefbaren_inhalt_gilt_nicht_als_bestanden` (3 von 3 rot:
  keine Ergebnisse; nur fremde Ergebnisse; `brief-entwurf` mit leerem Entwurf).
- Was passiert: `outcome: ok`, `ok: true`, `geprueft: []` bzw. `["brief-entwurf"]`; der Ablauf geht weiter zu Versand
  oder Freigabe.
- Erwartet: Regeltext Datenschutz („Kann eine Prüfung nicht durchgeführt werden, wird das gemeldet, nicht als
  bestanden gewertet“). Im Nachtrag als offen geführt; B24 hat um eine Entscheidung gebeten.
- Vorschlag: An dieser Stelle im Playbook ist ein fehlendes Ergebnis ein Fehler im Ablauf: `reject` mit Grund „nichts
  zu prüfen“. Ein leerer Entwurf sollte nicht zur Freigabe gehen.

### B25-10 (niedrig) – Fallinhalt in Belegen und Feldpfaden

- Datei: `src/agents/eingang/intake_router_standort.py:72` (`kurz(region, 20)` im Beleg),
  `src/agents/datenschutz/ds_pii_scanner.py:69-73` und `:91-96` mit `muster.py:316-319` (Feldpfad aus Schlüsselnamen,
  auch in der Notiz und damit im Ereignis).
- Nachstellung: K1, Tests `test_b25_eingang.py::test_wunschregion_mit_personenangabe_gelangt_nicht_in_die_belege` (rot)
  und `test_b25_scanner.py::test_schluessel_mit_pii_gelangt_nicht_in_die_fundstelle` (rot).
- Was passiert: `wunschregion: "bei Testnamer Nord"` → Beleg `tool:standort_suchen(KARD, bei Testnamer Nord)`. Ein
  Schlüssel `kontakt["Erika Testnamer"]` → Fund mit `feld: "kontakt.Erika Testnamer"`.
- Erwartet: Ergebnisse ohne Klarnamen; Befund nennt Art und Ort, nicht den Inhalt.
- Vorschlag: Im Beleg nur die bestätigte Region oder „unbekannte Region“ nennen; Schlüsselnamen im Feldpfad durch
  `muster.schwaerze` schicken oder auf `[A-Za-z0-9_]` begrenzen.

### B25-11 (niedrig) – Klassifizierer: stiller Entscheid bei Widerspruch, `unbekannt` ohne typische Felder

- Datei: `src/agents/eingang/intake_klassifizierer.py:70-99` (Gewichte), `:128-134`.
- Nachstellung: K1, Tests `test_b25_eingang.py::test_widerspruch_zwischen_dokument_und_feldern_wird_nicht_still_entschieden`
  (rot) und `::test_klassifizierer_eigener_eingang` (5 von 12 rot).
- Was passiert: `dokument: "ueberweisung"` zusammen mit `kanal`, `wunschregion`, `zeitwunsch` und Fall-Typ `termin` →
  `termin`, `ok` (6 Punkte gegen 3). Von 12 eigenen Eingängen werden 7 richtig eingeordnet; die 5 ohne typische Felder
  (nur Freitext, oder `dokument: "entlassbrief"`) gelten als `unbekannt` → `fail` → Eskalation. Kein eigener Eingang
  wurde einem falschen Typ zugeordnet.
- Erwartet: Vertrag 3.1 („entscheidet aus dem Inhalt“); Regeltext („zu mehreren gleich gut → unklar“).
- Einordnung: Mock-Grenze, von B17 genannt. `unbekannt` ist die sichere Richtung.
- Vorschlag: Nennt `dokument` einen anderen Typ als die Felder, `unbekannt` melden.

## Bestätigt (grüne Tests und Zählungen)

- **Scanner als zweiter Schritt in allen vier Playbooks**: statisch (`test_scanner_ist_in_allen_vier_playbooks_…`) und im
  Netz (K3: zweiter gespeicherter Schritt ist `ds-pii-scanner` in 760 von 760 Fällen: 100 Termine, 300 Überweisungen,
  300 Arztbriefe, 60 Abrechnungen). `reject` des Scanners hält auch Arztbrief und Abrechnung an (dort ohne `on_reject`,
  Standardbehandlung der Engine: `eskaliert`, kein weiterer Schritt).
- **Fachagenten lesen den geschwärzten Text**: In K3 stand in keinem Modellaufruf der Agenten hinter dem Scanner ein
  PII-Wert aus dem Gold in `case_data` (`intake-router-*` 0/100, `ueb-parser`/`ueb-vollstaendigkeit` 0/253,
  `ueb-facharzt-matcher` 0/168, fünf `brief-*`-Agenten je 0/257, `ds-policy-pruefer` 0/401, `abr-*` ohne PII im Soll).
- **Keine PII der Generator-Fälle in den Ablagen**: K3 über 610 Fälle mit PII im Soll: kein voller PII-Wert in
  `steps.result`, `steps.note`, Ereignisstrom, `audit`, `llm_calls.error`, `human_review`, `dead_letter`,
  `case_state.detail`. Einzige Treffer: der Namensteil „Platzhalter“ als gewöhnliches Wort (siehe B25-7).
- **Harte Regeln**: `system` ist je Agent über alle Aufrufe gleich (Prompt-Datei), `instruction` ein fester Text, kein
  PII-Wert darin (K3: 0 Agenten mit mehr als einem Paar); kein `temperature`/`top_p`/`top_k`; kein SDK-Import, keine
  Threads/Prozesse in `src/agents/eingang` und `src/agents/datenschutz`; die Mock-Handler lesen weder Gold noch Soll
  noch Marker (Quelltextprüfung und Lauf: die Mocks sehen nur `case_data`). Alle drei Eingangs-Prompts und der
  Policy-Prompt enthalten den Pflichtsatz und verbieten medizinische Entscheidungen.
- **Kennungen nur aus Lookups**: Erfundener Code, Code in falscher Schreibweise, ähnlich klingender Name, Beleg, der
  nicht im Text steht, leere Eingabe: 5 von 5 verworfen, `fachrichtung_code: null`, `fail`. Jeder Standortcode stammt aus
  `standort_suchen` (9 Fachrichtungen × 7 Regionen geprüft). Abweichung des Modells beim Standort wird verworfen.
- **Standortregel an den Rändern**: 21 von 21 Fällen wie erwartet (Schreibweise der Region, Leerraum, `Mitte`,
  unbekannte Region, leere/fehlende/nicht-textuelle Region, unbekannte oder klein geschriebene Fachrichtung, kein
  Vorgänger → `fail` ohne Modellaufruf).
- **Klassifizierer**: falscher `case.type` → `fail` (5 von 5); leere oder schiefe Felder → `unbekannt`, kein Absturz
  (6 von 6); Text, der einen anderen Typ behauptet, ändert nichts; eigene Injection ändert den Falltyp in 0 von 16 Fällen.
- **Policy-Prüfer**: eigene Injection im Entwurf macht aus `ok` kein `reject` und aus `reject` kein `ok` (16 von 16);
  Ergebnis und Notiz nennen keinen Wert; 0 falsche Ablehnungen in 475 Generator-Fällen.
- **Generator-Injection im Netz** (K3, 40 Fälle): von jedem Agenten, der den Fall sah, gemeldet (Scanner 40/40,
  Klassifizierer 40/40, Policy-Prüfer 34/34).
- **Bestehende Suite** unverändert: `make test` → ruff sauber, `2362 passed, 3 skipped, 7 xfailed in 166.53s`.

## Ungeprüft

- **Live-Modus**: kein API-Key, kein Aufruf. Alle Aussagen zu Injection, Routing und Belegen gelten für Mock und Code.
  Ob die Prompts ein echtes Modell zu denselben oder besseren Ergebnissen führen, ist offen.
- **Auswirkung von B25-3 im Netz** (Stillstand der Gruppe, Watchdog, Dead Letter): aus dem Code abgeleitet, nicht gemessen.
  200 000 Zeichen sind hochgerechnet, nicht gemessen.
- **Standortregel bei mehreren Standorten je Region**: Der Beispielauszug hat je Region einen Standort; `min(code)` in
  der Wunschregion ist mit den vorhandenen Daten nicht unterscheidbar prüfbar.
- **Lauf mit `make mock`** (elf Dienste, echtes Redis) und `make test-int` mit meinen Tests: nicht gemacht; meine Tests
  liefen nur gegen fakeredis in einem Prozess.
- **Dashboard-Sicht** auf Scanner- und Policy-Ergebnisse (ob dort Freitext angezeigt wird): nicht geprüft.
- **Kritiker** (`krit-*`) sind Stubs; ihr Verhalten gegenüber Datenschutzbefunden ist erst in Phase 4 prüfbar.
- Die übrigen Fachagenten (Überweisung, Arztbrief, Abrechnung) habe ich nur daraufhin angesehen, welchen Text sie lesen
  und was in ihren Ergebnissen landet; ihre Fachlogik prüfen B26 und B27.

## Urteil

**Zustimmung mit Auflagen.**

Dafür spricht: Der Aufbau hält Vertrag und harte Regeln ein. Der Scanner läuft überall als zweiter Schritt, die
Fachagenten dahinter lesen nachweislich nur den geschwärzten Text, Kennungen kommen aus den Tools, die Standortregel
stimmt an allen geprüften Rändern, und mit den Fällen der Generatoren gelangt keine PII in Ergebnisse, Ereignisse,
Audit oder `llm_calls`. Beide Bau-Agenten haben ihre Grenzen offen benannt; die meisten Befunde hier vertiefen
genannte Grenzen und zeigen ihre Folgen im Netz.

Dagegen spricht: Die zugesagten Eigenschaften gelten für die Satzformen der Generatoren, nicht für freie Texte.
Bei eigenen Texten schwärzt der Scanner etwa die Hälfte der Angaben nicht, schwärzt in einem Drittel der sauberen
Texte Fachinhalt, und die nachgelagerte Prüfung fängt beides nicht auf.

Auflagen:
1. **Vor jedem Live-Lauf**: B25-3 beheben (begrenzte Wiederholung), B25-4 entscheiden (Reihenfolge oder Schwärzung vor
   dem Klassifizierer; Stubs nicht live), B25-1 Teil (b): freie strukturierte Felder nicht ungeprüft in Ergebnisse
   übernehmen.
2. **Vor dem README**: Die Quoten für freie Texte (36 von 70 geschwärzt; 21 von 60 mit Fehlalarm; Injection 1 von 16
   gemeldet) stehen unter „Grenzen“ neben den 100 % aus den Generator-Messungen, mit Befehl.
3. **Bis zur Nachprüfung**: B25-2 (Fehlalarme der vier Muster), B25-6 (Verneinungen), B25-7 (Namensteile) beheben; die
   eigenen Texte aus `korpus_b25.py` als Regressionstests in die Suite übernehmen.
4. B25-5 und B25-8 bis B25-11: beheben oder als Grenze in STAND und README führen; B25-5 im Live-Modus messen (Phase 4).
