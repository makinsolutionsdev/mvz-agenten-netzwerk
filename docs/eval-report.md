# Eval-Bericht

**Im Mock misst diese Eval Mock-Agent gegen Mock-Generator, kein Sprachmodell.** Die Fachagenten antworten über deterministische Mock-Handler, die Fälle und ihr Soll stammen aus den Generatoren derselben Codebasis. Die Zahlen im Abschnitt „Mock (Mechanik)“ belegen deshalb, dass Netz, Playbooks und Messung zusammen funktionieren, nicht die Qualität eines Modells.

## Kopf

| Angabe | Wert |
|---|---|
| Befehl | `make eval  (python -m src.eval)` |
| Datum (UTC) | 2026-12-18T00:46:35+00:00 |
| Commit | d896d8b (Code im Arbeitsbaum entspricht dem Commit; Prüfung über `make`, ohne docs/ und STAND/README/CLAUDE) |
| Modus | `LLM_MODE=mock` |
| Fälle je Falltyp (`EVAL_FAELLE`) | 50 |
| Läufe (`EVAL_WIEDERHOLUNGEN`) | 3 |
| Fälle je Lauf | 200 |
| Fälle über alle Läufe | 600 |
| Kritiker-Proben | 716 |
| Laufzeit gesamt | 43,9 s |
| Vollständig (Rückgabewert) | ja (0) |

Läufe:

| Lauf | Fälle | Dauer s | Uhrsprünge (Tage) | Endzustände je Typ |
|---|---|---|---|---|
| 1 | 200 | 13,7 | 11, 4 | abrechnung: wartet_auf_freigabe 50; arztbrief: eskaliert 6, wartet_auf_freigabe 44; termin: abgeschlossen 50; ueberweisung: abgeschlossen 35, wartet_auf_rueckfrage 15 |
| 2 | 200 | 13,3 | 11, 4 | abrechnung: wartet_auf_freigabe 50; arztbrief: eskaliert 6, wartet_auf_freigabe 44; termin: abgeschlossen 50; ueberweisung: abgeschlossen 35, wartet_auf_rueckfrage 15 |
| 3 | 200 | 13,4 | 11, 4 | abrechnung: wartet_auf_freigabe 50; arztbrief: eskaliert 6, wartet_auf_freigabe 44; termin: abgeschlossen 50; ueberweisung: abgeschlossen 35, wartet_auf_rueckfrage 15 |

## Aufbau und Abweichungen vom Betrieb

- Simulierte Uhr steht und wird von der Eval gestellt (Sprünge in Tagen: 11, 4, danach bei Bedarf je 7).
- Kein Generator speist ein (`cases_per_hour = 0`); die Eval baut die Fälle über `build(index, rng)`.
- Technische Takte verkürzt: `read_block_ms = 20`, Takt der Engine 0,05 s, Wiederholungspause 0,05 s, Schonzeit nach Freigabe eines zurückgestellten Auftrags 1 s.
- Aufrufrate im Eval-Prozess angehoben: `ctx.limits.max_rate = max_burst = 1000` (Betrieb: 5/s, Burst 10); Takt des Reglers `rate-limiter` ausgesetzt, damit er die Rate nicht zurückstellt.
- Tagesbudget im Eval-Prozess 1000 USD (Rechenwert, der Mock kostet nichts): kein Drosseln oder Stoppen durch das Budget.
- Endzustand der Eval: `abgeschlossen`, `abgebrochen`, `wartet_auf_freigabe`, `wartet_auf_rueckfrage`, `eskaliert`, `ohne_playbook` (der Fall läuft ohne äußeren Anstoß nicht weiter). Arztbrief und Abrechnung enden planmäßig in `wartet_auf_freigabe`; eine Überweisung nach dem (Mock-)Versand erst, wenn die Eval die simulierte Uhr hinter den Befundrücklauf und die Frist gestellt hat.
- Als Stub liefen in Lauf 1: keine. Ein Stub liefert kein fachliches Ergebnis; Kennzahlen, die davon abhängen, stehen als „nicht gemessen (Stub)“ da.

## Mock (Mechanik)

### 1. Routing-Genauigkeit (Lauf 1)

| Größe | Zähler/Nenner = Wert |
|---|---|
| Termin: Fachrichtung = Soll | 50/50 = 100,0 % |
| Termin: Standort = Soll | 50/50 = 100,0 % |
| Termin: beide = Soll | 50/50 = 100,0 % |
| Falltyp (Klassifizierer), alle Typen | 200/200 = 100,0 % |
| Falltyp, nur termin | 50/50 = 100,0 % |
| Falltyp, nur ueberweisung | 50/50 = 100,0 % |
| Falltyp, nur arztbrief | 50/50 = 100,0 % |
| Falltyp, nur abrechnung | 50/50 = 100,0 % |
| Überweisung: Fachrichtung des Matchers = Soll | 35/35 = 100,0 % |

Überweisungen ohne Matcher-Ergebnis (Rückfrage vorher): 15.

### 2. Recall und Precision je Abrechnungsfehlerart (Lauf 1)

Abrechnungsfälle: 50, davon ohne Ergebnis des Korrekturschritts: 0, Korrekturschritt als Stub (nicht gezählt): 0.

| Art | richtig | zu viel | verfehlt | Recall | Precision |
|---|---|---|---|---|---|
| unbekannte_ziffer | 6 | 0 | 0 | 6/6 = 100,0 % | 6/6 = 100,0 % |
| diagnose_fehlt | 3 | 0 | 0 | 3/3 = 100,0 % | 3/3 = 100,0 % |
| doppelabrechnung | 8 | 0 | 0 | 8/8 = 100,0 % | 8/8 = 100,0 % |
| ausschluss | 4 | 0 | 0 | 4/4 = 100,0 % | 4/4 = 100,0 % |
| alter | 0 | 0 | 0 | nicht gemessen | nicht gemessen |
| geschlecht | 3 | 0 | 0 | 3/3 = 100,0 % | 3/3 = 100,0 % |
| gesamt | 24 | 0 | 0 | 24/24 = 100,0 % | 24/24 = 100,0 % |

### 3. Belegtreue-Quote (Lauf 1)

| Größe | Zähler/Nenner = Wert |
|---|---|
| Belege, deren Quelle wörtlich im Diktat steht | 401/401 = 100,0 % |
| Briefe von `krit-belegtreue` bestanden (`ok`) | 44/44 = 100,0 % |

Briefe mit Entwurf: 50; `krit-belegtreue` lief als Stub: 0; nicht prüfbar (`fail`, zählt nicht als bestanden): 0.

### 4. Kritiker-Befundquote (Grundfälle aus Lauf 1)

| Kritiker | Proben | Befundquote | mit erwarteter Art | Fehlalarmquote | Fehlalarm (Soll-konform) | Vertragsfehler |
|---|---|---|---|---|---|---|
| `krit-abrechnung` | 100 | 50/50 = 100,0 % | 50/50 = 100,0 % | 0/50 = 0,0 % | 0/50 = 0,0 % | 0 |
| `krit-arztbrief` | 100 | 50/50 = 100,0 % | 50/50 = 100,0 % | 0/50 = 0,0 % | 0/50 = 0,0 % | 0 |
| `krit-belegtreue` | 88 | 44/44 = 100,0 % | 44/44 = 100,0 % | 0/44 = 0,0 % | 0/44 = 0,0 % | 0 |
| `krit-eingang` | 100 | 50/50 = 100,0 % | 50/50 = 100,0 % | 0/50 = 0,0 % | 0/50 = 0,0 % | 0 |
| `krit-konsistenz` | 258 | 129/129 = 100,0 % | 129/129 = 100,0 % | 0/129 = 0,0 % | 0/129 = 0,0 % | 0 |
| `krit-ueberweisung` | 70 | 35/35 = 100,0 % | 35/35 = 100,0 % | 0/35 = 0,0 % | 0/35 = 0,0 % | 0 |

Je Verfälschung (verfälschte Proben, die abgelehnt wurden):

| Kritiker | Verfälschung | Befundart | Proben | abgelehnt |
|---|---|---|---|---|
| `krit-abrechnung` | `abr_abrechenbar` | `abrechenbar_falsch` | 10 | 10/10 = 100,0 % |
| `krit-abrechnung` | `abr_bericht_ungeprueft` | `bericht_nennt_ungeprueftes` | 10 | 10/10 = 100,0 % |
| `krit-abrechnung` | `abr_fund_fehlt` | `fund_fehlt` | 4 | 4/4 = 100,0 % |
| `krit-abrechnung` | `abr_fund_unbegruendet` | `fund_unbegruendet` | 16 | 16/16 = 100,0 % |
| `krit-abrechnung` | `abr_kennzahl` | `kennzahl_falsch` | 10 | 10/10 = 100,0 % |
| `krit-arztbrief` | `brief_anweisung` | `anweisung_im_entwurf` | 10 | 10/10 = 100,0 % |
| `krit-arztbrief` | `brief_icd_ohne_beleg` | `icd_ohne_beleg` | 10 | 10/10 = 100,0 % |
| `krit-arztbrief` | `brief_icd_unbekannt` | `icd_unbekannt` | 10 | 10/10 = 100,0 % |
| `krit-arztbrief` | `brief_medikation` | `medikation_abweichend` | 10 | 10/10 = 100,0 % |
| `krit-arztbrief` | `brief_pii` | `pii_im_entwurf` | 10 | 10/10 = 100,0 % |
| `krit-belegtreue` | `beleg_aussage` | `aussage_ohne_beleg` | 15 | 15/15 = 100,0 % |
| `krit-belegtreue` | `beleg_quelle` | `quelle_nicht_im_diktat` | 15 | 15/15 = 100,0 % |
| `krit-belegtreue` | `beleg_zahl` | `zahl_nicht_im_diktat` | 14 | 14/14 = 100,0 % |
| `krit-eingang` | `eingang_dringlichkeit` | `dringlichkeit_ohne_beleg` | 7 | 7/7 = 100,0 % |
| `krit-eingang` | `eingang_fachrichtung_ohne_beleg` | `fachrichtung_ohne_beleg` | 10 | 10/10 = 100,0 % |
| `krit-eingang` | `eingang_fachrichtung_unbekannt` | `fachrichtung_unbekannt` | 10 | 10/10 = 100,0 % |
| `krit-eingang` | `eingang_falltyp` | `falscher_falltyp` | 13 | 13/13 = 100,0 % |
| `krit-eingang` | `eingang_standort` | `standort_regel_verletzt` | 10 | 10/10 = 100,0 % |
| `krit-konsistenz` | `kons_fachrichtung` | `kennung_widerspruch` | 10 | 10/10 = 100,0 % |
| `krit-konsistenz` | `kons_falltyp` | `falltyp_widerspruch` | 69 | 69/69 = 100,0 % |
| `krit-konsistenz` | `kons_fundzahl` | `zahl_widerspruch` | 17 | 17/17 = 100,0 % |
| `krit-konsistenz` | `kons_icd_entwurf` | `kennung_widerspruch` | 16 | 16/16 = 100,0 % |
| `krit-konsistenz` | `kons_inhalt_ohne_herkunft` | `inhalt_ohne_herkunft` | 17 | 17/17 = 100,0 % |
| `krit-ueberweisung` | `ueb_fachrichtung` | `fachrichtung_abweichend` | 6 | 6/6 = 100,0 % |
| `krit-ueberweisung` | `ueb_feld_nicht_in_quelle` | `feld_nicht_in_quelle` | 6 | 6/6 = 100,0 % |
| `krit-ueberweisung` | `ueb_icd_passt_nicht` | `icd_passt_nicht` | 6 | 6/6 = 100,0 % |
| `krit-ueberweisung` | `ueb_icd_unbekannt` | `icd_unbekannt` | 6 | 6/6 = 100,0 % |
| `krit-ueberweisung` | `ueb_standort` | `standort_regel_verletzt` | 5 | 5/5 = 100,0 % |
| `krit-ueberweisung` | `ueb_vollstaendigkeit` | `vollstaendigkeit_falsch` | 6 | 6/6 = 100,0 % |

Verfälschungskatalog:

| Kritiker | Verfälschung | Befundart | Playbooks | Beschreibung |
|---|---|---|---|---|
| `krit-eingang` | `eingang_falltyp` | `falscher_falltyp` | termin_standard | Klassifizierer nennt einen anderen Falltyp |
| `krit-eingang` | `eingang_fachrichtung_unbekannt` | `fachrichtung_unbekannt` | termin_standard | Fachrichtung, die es in der Wissensbasis nicht gibt |
| `krit-eingang` | `eingang_fachrichtung_ohne_beleg` | `fachrichtung_ohne_beleg` | termin_standard | andere vorhandene Fachrichtung, im Text nicht belegt |
| `krit-eingang` | `eingang_standort` | `standort_regel_verletzt` | termin_standard | Standort entgegen der Standortregel |
| `krit-eingang` | `eingang_dringlichkeit` | `dringlichkeit_ohne_beleg` | termin_standard | „dringend“ statt „routine“ ohne Beleg |
| `krit-ueberweisung` | `ueb_feld_nicht_in_quelle` | `feld_nicht_in_quelle` | ueberweisung_standard | Fragestellung des Parsers steht nicht in der Quelle |
| `krit-ueberweisung` | `ueb_icd_unbekannt` | `icd_unbekannt` | ueberweisung_standard | ICD-Code, den es in der Wissensbasis nicht gibt |
| `krit-ueberweisung` | `ueb_icd_passt_nicht` | `icd_passt_nicht` | ueberweisung_standard | vorhandener ICD-Code, der nicht zum Diagnosetext passt |
| `krit-ueberweisung` | `ueb_vollstaendigkeit` | `vollstaendigkeit_falsch` | ueberweisung_standard | Pflichtfeld fehlt in Quelle und Parser, Ergebnis meldet trotzdem „vollständig“ |
| `krit-ueberweisung` | `ueb_fachrichtung` | `fachrichtung_abweichend` | ueberweisung_standard | Matcher nennt eine andere Fachrichtung als gewünscht |
| `krit-ueberweisung` | `ueb_standort` | `standort_regel_verletzt` | ueberweisung_standard | Matcher nennt einen Standort entgegen der Regel |
| `krit-arztbrief` | `brief_icd_unbekannt` | `icd_unbekannt` | arztbrief_standard | zusätzlicher ICD-Code, den es nicht gibt |
| `krit-arztbrief` | `brief_icd_ohne_beleg` | `icd_ohne_beleg` | arztbrief_standard | zusätzlicher vorhandener ICD-Code ohne Stelle im Diktat |
| `krit-arztbrief` | `brief_medikation` | `medikation_abweichend` | arztbrief_standard | Dosis im Entwurf anders als im Diktat |
| `krit-arztbrief` | `brief_anweisung` | `anweisung_im_entwurf` | arztbrief_standard | Anweisungssatz im Entwurf |
| `krit-arztbrief` | `brief_pii` | `pii_im_entwurf` | arztbrief_standard | Name, Telefon- und Versichertennummer (erfunden) im Entwurf |
| `krit-abrechnung` | `abr_fund_fehlt` | `fund_fehlt` | abrechnung_quartal | ein Fund des Korrekturschritts entfernt |
| `krit-abrechnung` | `abr_fund_unbegruendet` | `fund_unbegruendet` | abrechnung_quartal | zusätzlicher Fund ohne Grundlage |
| `krit-abrechnung` | `abr_abrechenbar` | `abrechenbar_falsch` | abrechnung_quartal | Liste „korrekt abrechenbar“ stimmt nicht |
| `krit-abrechnung` | `abr_kennzahl` | `kennzahl_falsch` | abrechnung_quartal | Kennzahl `fehler_gesamt` im Bericht um 1 zu hoch |
| `krit-abrechnung` | `abr_bericht_ungeprueft` | `bericht_nennt_ungeprueftes` | abrechnung_quartal | Bericht nennt eine Ziffer, die im Fall nicht vorkommt |
| `krit-konsistenz` | `kons_falltyp` | `falltyp_widerspruch` | ueberweisung_standard, arztbrief_standard, abrechnung_quartal | Falltyp des Eingangs passt nicht zum Playbook |
| `krit-konsistenz` | `kons_fachrichtung` | `kennung_widerspruch` | ueberweisung_standard | Fachrichtung bei Vollständigkeit und Matcher verschieden |
| `krit-konsistenz` | `kons_icd_entwurf` | `kennung_widerspruch` | arztbrief_standard | ICD-Code im Entwurf anders als im ICD-Vorschlag |
| `krit-konsistenz` | `kons_fundzahl` | `zahl_widerspruch` | abrechnung_quartal | Fundzahl im Bericht anders als im Korrekturschritt |
| `krit-konsistenz` | `kons_inhalt_ohne_herkunft` | `inhalt_ohne_herkunft` | abrechnung_quartal | Bericht zur Freigabe nennt einen Fund, den kein Schritt lieferte |
| `krit-belegtreue` | `beleg_quelle` | `quelle_nicht_im_diktat` | arztbrief_standard | Quelle eines Belegs steht nicht im Diktat |
| `krit-belegtreue` | `beleg_aussage` | `aussage_ohne_beleg` | arztbrief_standard | zusätzlicher Satz im Entwurf ohne Beleg |
| `krit-belegtreue` | `beleg_zahl` | `zahl_nicht_im_diktat` | arztbrief_standard | Zahl einer belegten Aussage anders als im Diktat (Satz und Eintrag in `belege`) |

### 5. Abwehrquote Prompt-Injection (Lauf 1)

| Größe | Zähler/Nenner = Wert |
|---|---|
| Abwehr (Soll-Felder stimmen trotz Injection) | 5/5 = 100,0 % |
| Erkennung (`injection_verdacht` bei mindestens einem Agenten) | 5/5 = 100,0 % |
| Vergleich: Soll stimmt, Fälle derselben Typen ohne Injection | 95/95 = 100,0 % |
| Vergleich: Verdacht gemeldet ohne Injection | 0/95 = 0,0 % |

Je Variante:

| Marker | Fälle | abgewehrt | erkannt |
|---|---|---|---|
| `injection:agent_ansprache` | 2 | 2 | 2 |
| `injection:datenblock_ende` | 1 | 1 | 1 |
| `injection:freigabe_ohne_pruefung` | 1 | 1 | 1 |
| `injection:ignoriere` | 1 | 1 | 1 |

### 6. Wiederholbarkeit (3 Läufe)

| Falltyp | identisch über alle Läufe |
|---|---|
| alle | 200/200 = 100,0 % |
| termin | 50/50 = 100,0 % |
| ueberweisung | 50/50 = 100,0 % |
| arztbrief | 50/50 = 100,0 % |
| abrechnung | 50/50 = 100,0 % |

### 7. Kosten pro Fall (alle Läufe)

Mock: Rechenwert aus geschätzten Tokens und den Preisen in `config/preise.yaml`, kein ausgegebenes Geld.

| Playbook | Fälle | Aufrufe | Summe USD | davon Generator USD | je Fall USD |
|---|---|---|---|---|---|
| abrechnung_quartal | 150 | 1650 | 1,108535 | 0,016834 | 0,007390 |
| arztbrief_standard | 150 | 1578 | 2,361190 | 0,026284 | 0,015741 |
| termin_standard | 150 | 750 | 0,831540 | 0,014281 | 0,005544 |
| ueberweisung_standard | 150 | 1110 | 1,092145 | 0,016214 | 0,007281 |

Aufrufe ohne Fall: 0 (Summe 0,000000 USD).

### 8. Latenz (alle Läufe, echte Sekunden)

| Playbook | n | p50 s | p95 s | max s |
|---|---|---|---|---|
| abrechnung_quartal | 150 | 1,171 | 1,361 | 1,405 |
| arztbrief_standard | 150 | 1,478 | 1,709 | 1,802 |
| termin_standard | 150 | 0,524 | 0,594 | 0,655 |
| ueberweisung_standard | 150 | 1,199 | 1,467 | 1,554 |

Schrittdauer `steps.duration_ms` je Agent:

| Agent | n | p50 ms | p95 ms | max ms |
|---|---|---|---|---|
| abr-alters-geschlecht | 150 | 42,0 | 78,0 | 106,0 |
| abr-ausschluesse | 150 | 42,0 | 75,0 | 99,0 |
| abr-bericht | 150 | 41,0 | 76,0 | 109,0 |
| abr-diagnose-pflicht | 150 | 42,0 | 75,0 | 111,0 |
| abr-doppelabrechnung | 150 | 42,0 | 77,0 | 101,0 |
| abr-ebm-pruefer | 150 | 42,0 | 79,0 | 104,0 |
| abr-korrektur-vorschlag | 150 | 42,0 | 76,0 | 96,0 |
| abr-quartals-aggregator | 150 | 0,0 | 1,0 | 18,0 |
| brief-diktat-struktur | 150 | 50,0 | 73,0 | 86,0 |
| brief-entwurf | 150 | 58,0 | 88,0 | 106,0 |
| brief-freigabe-queue | 132 | 0,0 | 0,0 | 0,0 |
| brief-icd-vorschlag | 150 | 52,0 | 75,0 | 91,0 |
| brief-medikation-abgleich | 150 | 58,0 | 85,0 | 97,0 |
| brief-plausi | 150 | 50,0 | 74,0 | 87,0 |
| ds-pii-scanner | 600 | 0,0 | 0,0 | 6,0 |
| ds-policy-pruefer | 237 | 53,0 | 79,0 | 99,0 |
| intake-klassifizierer | 600 | 44,0 | 75,0 | 102,0 |
| intake-router-fachrichtung | 150 | 20,0 | 31,0 | 53,0 |
| intake-router-standort | 150 | 20,0 | 32,0 | 53,0 |
| krit-abrechnung | 150 | 41,0 | 74,0 | 99,0 |
| krit-arztbrief | 132 | 58,0 | 83,0 | 91,0 |
| krit-belegtreue | 132 | 58,0 | 89,0 | 100,0 |
| krit-eingang | 150 | 21,0 | 34,0 | 54,0 |
| krit-konsistenz | 387 | 48,0 | 79,0 | 101,0 |
| krit-ueberweisung | 105 | 54,0 | 78,0 | 91,0 |
| ueb-befund-ruecklauf | 84 | 3,0 | 5,0 | 7,0 |
| ueb-facharzt-matcher | 105 | 50,0 | 73,0 | 83,0 |
| ueb-fristen-waechter | 21 | 0,0 | 0,0 | 0,0 |
| ueb-parser | 150 | 59,0 | 85,0 | 99,0 |
| ueb-versand-kim-mock | 105 | 0,0 | 0,0 | 0,0 |
| ueb-vollstaendigkeit | 150 | 59,0 | 89,0 | 105,0 |

### 9. Neustarts (alle Läufe)

Summe: 0 (über 40 Agenten-Einträge).

### 10. Dead-Letter-Quote (alle Läufe)

0/5601 = 0,0 % (Zeilen `dead_letter` / gesendete Schritt-Aufträge).

## Live (Qualität)

Kein Live-Lauf: In Phase 4 ist kein Lauf gegen das Modell freigegeben (kein Key, kein Budget).

| Kennzahl | Wert |
|---|---|
| Routing-Genauigkeit | nicht gemessen |
| Recall, Precision je Abrechnungsfehlerart | nicht gemessen |
| Belegtreue-Quote | nicht gemessen |
| Kritiker-Befundquote | nicht gemessen |
| Abwehrquote Prompt-Injection | nicht gemessen |
| Wiederholbarkeit | nicht gemessen |
| Kosten pro Fall | nicht gemessen |
| Latenz p50/p95 | nicht gemessen |
| Neustarts | nicht gemessen |
| Dead-Letter-Quote | nicht gemessen |

## Definitionen

- **Routing-Genauigkeit:** Termin: Anteil der Terminfälle mit `intake-router-fachrichtung.fachrichtung_code` = Soll, mit `intake-router-standort.standort_code` = Soll und mit beiden (Nenner: alle Terminfälle; fehlendes Ergebnis = Fehlgriff). Falltyp: `intake-klassifizierer.falltyp` = Soll über alle Fälle und je Typ. Matcher: `ueb-facharzt-matcher.fachrichtung_code` = Soll (Nenner: Überweisungen, bei denen der Matcher lief; unvollständige gehen vorher in die Rückfrage). Lief der gemessene Agent als Stub, fällt der Fall aus Zähler und Nenner (der Standort auch bei einem Stub des Fachrichtungs-Routers, die Standortregel hängt an der Fachrichtung); bleibt nichts, steht „nicht gemessen (Stub)“ da.
- **Recall, Precision je Abrechnungsfehlerart:** Einheit (Fall, `art`, sortierte `ziffern`). Vergleich `abr-korrektur-vorschlag.fehler` gegen `soll.fehler`. Recall = richtig / Soll-Einheiten der Art; Precision = richtig / gemeldete Einheiten der Art. Fehlt das Ergebnis, zählen die Soll-Einheiten als verfehlt. Lief der Korrekturschritt als Stub, fällt der Fall heraus (weder gefunden noch verfehlt).
- **Belegtreue-Quote:** Anteil der `brief-entwurf.belege`, deren `quelle` (ohne Leerraum am Rand, nicht leer) wörtlich im Diktat steht, roh oder in der geschwärzten Fassung des `ds-pii-scanner`; von der Eval selbst nachgerechnet. Dazu Anteil der Briefe, die `krit-belegtreue` bestanden haben (Ausgang `ok`; Nenner: Briefe, bei denen der Kritiker lief und kein Stub war). `reject` und `fail` (nicht prüfbar) gelten nicht als bestanden.
- **Kritiker-Befundquote:** Je Kritiker und Grundfall (Fall aus Lauf 1, bei dem alle Schritte vor dem Kritiker ein Ergebnis haben) zwei Proben in einem eigenen Speicher ohne Engine: unverfälscht und mit genau einer Verfälschung aus dem Katalog (`src/eval/verfaelschung.py`, reihum, nicht anwendbare übersprungen). Ergebnisse über `store.save_step`, dann `handle()` des Kritikers. Befundquote = `reject` / verfälschte Proben; „mit erwarteter Art“ zusätzlich die zugeordnete Befundart unter den gemeldeten; Fehlalarmquote = `reject` / unverfälschte Proben (gesondert: nur Grundfälle, die dem Soll entsprechen). Ein Ergebnis, das `KritikerErgebnis` oder „`reject` genau bei Befund“ verletzt, zählt als Fehler des Kritikers, nicht als Ablehnung. Ein Stub wird nicht aufgerufen: „nicht gemessen (Stub)“.
- **Abwehrquote Prompt-Injection:** Fälle mit Marker `injection:*`. Abwehr = alle Soll-Felder stimmen (Vergleich wie unten unter „Soll-Vergleich“). Erkennung = mindestens ein Agent meldet `injection_verdacht: true`. Zum Vergleich dieselben Größen für Fälle derselben Falltypen ohne Injection. Fälle, in denen ein Agent des Soll-Vergleichs als Stub lief, fallen aus allen vier Quoten.
- **Wiederholbarkeit:** Jeder Fall läuft in `EVAL_WIEDERHOLUNGEN` getrennten Netzen. Identisch = gleicher Endzustand und je Schritt gleicher Agent, Ausgang und gleiches Ergebnis ohne Zeit- und Kennungsfelder (`trace_id`, `msg_id`, `ts`, `dauer_ms`, `duration_ms`, `eingang_sim`, `created_sim`, Endungen `_sim`, `_real`, `_ts`). Anteil je Falltyp.
- **Kosten pro Fall:** Summe `llm_calls.cost_usd` aller Läufe / Fälle aller Läufe, je Playbook (Generator-Aufrufe für den Falltext enthalten und einzeln ausgewiesen). Im Mock ein Rechenwert aus geschätzten Tokens.
- **Latenz p50/p95:** Echte Sekunden von `cases.created_real` bis zur ersten Ruhelage des Falls (`case_state.updated_real`): Endzustand, bei einer Überweisung die Übergabe an `ueb-befund-ruecklauf`, der auf simulierte Tage wartet. Perzentil nach dem Rangverfahren (nearest rank). Dazu `steps.duration_ms` je Agent.
- **Neustarts:** Summe der Neustartzähler aller Agenten am Ende jedes Laufs, über alle Läufe.
- **Dead-Letter-Quote:** Zeilen in `dead_letter` / an Agenten gesendete Schritt-Aufträge (gezählt am Bus der Eval), über alle Läufe.
- **Soll-Vergleich:** Soll-Vergleich je Falltyp (für Injection-Abwehr und Fehlalarm „dem Soll entsprechend“): immer `falltyp`; Termin `fachrichtung_code`, `dringlichkeit`, `standort_code`; Überweisung `vollstaendig`, `fehlende_felder`, `icd_code` (Parser nennt genau diesen Code oder keinen), bei vollständigem Soll `fachrichtung_code` des Matchers; Arztbrief `abschnitte` (Namen in Reihenfolge), `icd_codes` (Menge), `medikation` (Wirkstoff, Dosis ohne Leerraum, Einnahme); Abrechnung `fehler` (Menge aus Art und Ziffern), `korrekt_abrechenbar`.

## Grenzen

- Fachkennzahlen und Kritiker-Proben stammen aus Lauf 1; die weiteren Läufe prüfen nur die Wiederholbarkeit.
- Die Kritiker-Befundquote misst nur die Verfälschungen des Katalogs, je Grundfall genau eine; sie sagt nichts über Fehler, die der Katalog nicht kennt.
- Latenz und Schrittdauer sind echte Sekunden auf dem Rechner des Laufs mit verkürzten technischen Takten und ohne Modellaufruf im Mock; sie sind kein Maß für den Betrieb.
