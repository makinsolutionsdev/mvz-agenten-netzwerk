# Dauerlauf ohne Eingriff – Bericht

Erzeugt von `python -m src.dauerlauf` (Aufgabe T72). Belegt die Definition of Done 2 des Auftrags: „Alle 4 Playbooks laufen im Mock-Modus 1 h ohne Eingriff“. Der Lauf beobachtet das laufende Netz nur, er schreibt nichts in Redis oder die Datenbank. Alle Zahlen stammen aus genau diesem Lauf; im Mock arbeiten Mock-Agenten.

- **Gesamturteil: bestanden** (Rückgabewert 0)
- Befehl: `DAUERLAUF_MINUTES=60 DAUERLAUF_INTERVALL_S=60 DAUERLAUF_SETTLE_S=180 make dauerlauf` (im Container: `python -m src.dauerlauf`)
- Commit: `4ff77d6` (eingecheckter Stand)
- Zeitraum (UTC): Beginn 2026-12-18T08:09:37+00:00, Ende des Fensters 2026-12-18T09:09:37+00:00, Ende 2026-12-18T09:09:47+00:00
- Fenster 3600.0 s (eingestellt 60 min), Stichproben alle 60 s, Endprüfung 10.1 s von höchstens 180 s, Lauf gesamt 3610.1 s
- Netz: LLM_MODE=mock, TIME_FACTOR=168.0, CASES_PER_HOUR=30.0, Grenze Lebenszeichen 8.0 s, BACKPRESSURE_MAX_LEN=200 (Einstellungen des Prozesses, der beobachtet)
- Vorbedingung: 11 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
- Gemessene Einspeisung im Fenster: 549 Fälle/h (549 Fälle)

## Prüfungen

| Nr. | Prüfung | Urteil |
|---|---|---|
| 1 | Alle Agenten laufen | bestanden |
| 2 | Keine Nachricht verloren | bestanden |
| 3 | Kein Ergebnis doppelt | bestanden |
| 4 | Jeder Fall läuft im Playbook weiter | bestanden |
| 5 | Jedes Playbook erreicht sein Ende | bestanden |
| 6 | Kein Dead Letter im Lauf | bestanden |
| 7 | Nur Mock, kein Eingriff eines Menschen | bestanden |

## Zahlen je Playbook

Fälle, die im Lauf angelegt wurden (Fenster und Endprüfung), mit ihrem Zustand am Ende. „erreicht“ zählt die Fälle im erwarteten Ende oder gültigen Wartezustand.

| Playbook | erwartet | neu | erreicht | Zustände am Ende |
|---|---|---|---|---|
| termin_standard | abgeschlossen | 184 | 183 | abgeschlossen: 183, laeuft: 1 |
| ueberweisung_standard | abgeschlossen oder wartet_nach_versand | 92 | 60 | abgeschlossen: 15, laeuft: 1, wartet_auf_rueckfrage: 31, wartet_nach_versand: 45 |
| arztbrief_standard | wartet_auf_freigabe | 92 | 80 | eskaliert: 11, laeuft: 1, wartet_auf_freigabe: 80 |
| abrechnung_quartal | wartet_auf_freigabe | 184 | 182 | laeuft: 2, wartet_auf_freigabe: 182 |

### 1. Alle Agenten laufen: bestanden

| Zahl | Wert |
|---|---|
| erwartet | 40 |
| frisch_und_laufend | 40 |
| nicht_in_ordnung | 0 |
| davon_stubs | 0 |
| grenze_lebenszeichen_s | 8.0 |

### 2. Keine Nachricht verloren: bestanden

| Zahl | Wert |
|---|---|
| faelle_gesamt | 555 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 51 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 5 |
| auftrag_zurueckgestellt | 46 |
| zurueckgestellt_ueberfaellig | 0 |
| in_angelegt_ueber_schonfrist | 0 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 0 |
| verloren | 0 |

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 4856 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 274 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 61 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 183 |
| quartale_mit_abweichung | 0 |

Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):

- höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`: **ja**
- höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`: **ja**
- höchstens ein (Mock-)Versand je Überweisung: **nein, nur geprüft**
- Quartalssummen zählen jeden Fall einmal: **nein, nur geprüft**

### 4. Jeder Fall läuft im Playbook weiter: bestanden

| Zahl | Wert |
|---|---|
| faelle_vor_ende_der_stoerungen | 3 |
| davon_bei_ende_offen | 3 |
| seitdem_bewegt | 2 |
| wartet_auf_simulierte_zeit | 46 |
| in_warteschlange_eines_taetigen_agenten | 0 |
| in_arbeit_zugestellt | 0 |
| zustellung_haengt | 0 |
| zurueckgestellt_ueberfaellig | 0 |
| neue_faelle_nach_den_stoerungen | 552 |
| davon_offen | 50 |
| davon_regulaer_beendet | 460 |
| stehend_beobachtet | 0 |
| stehend | 0 |
| davon_neue_faelle | 0 |
| mindestens_regulaer_beendet | 3 |
| stillstand_ab_s | 60.0 |
| warteschlange_hoechstens_s | 300.0 |
| beobachtet_seit_ende_s | 3610.1 |
| beobachtung_mindestens_s | 60.0 |
| neue_faelle_je_typ | abrechnung: 184, arztbrief: 92, termin: 184, ueberweisung: 92 |
| davon_beendet_oder_wartend_je_typ | abrechnung: 182, arztbrief: 80, termin: 183, ueberweisung: 60 |
| typen_ohne_neuen_fall | [] |

### 5. Jedes Playbook erreicht sein Ende: bestanden

| Zahl | Wert |
|---|---|
| je_playbook | termin_standard: 183 von 184 erreicht, ueberweisung_standard: 60 von 92 erreicht, arztbrief_standard: 80 von 92 erreicht, abrechnung_quartal: 182 von 184 erreicht |
| eskaliert | 11 |
| neue_faelle_ohne_bekanntes_playbook | 0 |

### 6. Kein Dead Letter im Lauf: bestanden

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| je_agent | – |

### 7. Nur Mock, kein Eingriff eines Menschen: bestanden

| Zahl | Wert |
|---|---|
| modellaufrufe_nach_modus | mock: 4523 |
| simulierte_kosten_usd | 4.440328 |
| freigaben_im_lauf_entschieden | 0 |
| modus | 4523 Modellaufrufe im Fenster, alle im Mock |

## Stichproben

13 von 61 Stichproben gezeigt (gleichmäßig verteilt, erste und letzte immer); alle stehen im JSON. Neue Fälle seit Beginn je Playbook: T Termin, Ü Überweisung, A Arztbrief, R Abrechnung. Rückstau: Summe über die Agenten-Streams (nicht zugestellt plus unbestätigt), dazu der größte einzelne.

| t (s) | Zeit (UTC) | Agenten | Rückstau Summe / größter | Engine | zurückgestellt | neue Fälle | offen | Dead Letter | Neustarts | Eskalationen | Pause / Rückstau über Grenze | simulierte Kosten (USD) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.0 | 08:09:37 | 40/40 | 3 / 1 (intake-router-standort) | 0 | 0 | T 0 Ü 0 A 0 R 0 | 3 | 0 | 0 | 0 | – / nein | 0 |
| 300.1 | 08:14:37 | 40/40 | 0 / 0 | 0 | 5 | T 16 Ü 8 A 8 R 16 | 5 | 0 | 0 | 2 | – / nein | 0.374721 |
| 600.1 | 08:19:37 | 40/40 | 0 / 0 | 0 | 12 | T 33 Ü 16 A 17 R 33 | 12 | 0 | 0 | 3 | – / nein | 0.811777 |
| 900.1 | 08:24:37 | 40/40 | 0 / 0 | 0 | 17 | T 49 Ü 24 A 25 R 49 | 17 | 0 | 0 | 4 | – / nein | 1.194522 |
| 1200.1 | 08:29:37 | 40/40 | 0 / 0 | 0 | 25 | T 66 Ü 33 A 33 R 66 | 25 | 0 | 0 | 5 | – / nein | 1.623439 |
| 1500.0 | 08:34:37 | 40/40 | 0 / 0 | 0 | 27 | T 83 Ü 41 A 42 R 83 | 27 | 0 | 0 | 5 | – / nein | 2.048899 |
| 1800.1 | 08:39:37 | 40/40 | 3 / 1 (ueb-parser) | 0 | 32 | T 100 Ü 50 A 50 R 100 | 35 | 0 | 0 | 6 | – / nein | 2.440903 |
| 2100.1 | 08:44:37 | 40/40 | 0 / 0 | 0 | 37 | T 116 Ü 58 A 58 R 116 | 37 | 0 | 0 | 8 | – / nein | 2.823156 |
| 2400.0 | 08:49:37 | 40/40 | 0 / 0 | 0 | 39 | T 133 Ü 66 A 67 R 133 | 39 | 0 | 0 | 10 | – / nein | 3.222724 |
| 2700.1 | 08:54:37 | 40/40 | 0 / 0 | 0 | 41 | T 149 Ü 74 A 75 R 149 | 41 | 0 | 0 | 10 | – / nein | 3.613362 |
| 3000.1 | 08:59:37 | 40/40 | 0 / 0 | 0 | 46 | T 165 Ü 82 A 83 R 165 | 46 | 0 | 0 | 11 | Pause / nein | 4.005566 |
| 3300.1 | 09:04:37 | 40/40 | 4 / 3 (intake-klassifizierer) | 0 | 42 | T 167 Ü 83 A 84 R 167 | 46 | 0 | 0 | 11 | – / nein | 4.014749 |
| 3600.0 | 09:09:37 | 40/40 | 4 / 1 (intake-router-fachrichtung) | 0 | 46 | T 183 Ü 91 A 92 R 183 | 50 | 0 | 0 | 11 | – / nein | 4.427488 |

Über alle Stichproben:

| Zahl | Wert |
|---|---|
| stichproben | 61 |
| agenten_frisch_min | 40 |
| agenten_erwartet | 40 |
| stichproben_mit_fehlenden_agenten | 0 |
| rueckstau_summe_max | 5 |
| rueckstau_einzelagent_max | 3 |
| ereignisse_engine_max | 0 |
| stichproben_mit_rueckstau_ueber_grenze | 0 |
| stichproben_mit_einspeisepause | 5 |
| faelle_offen_max | 51 |
| dead_letter_am_ende | 0 |
| neustarts_watchdog_am_ende | 0 |
| eskalationen_am_ende | 11 |
| simulierte_kosten_usd_am_ende | 4.427488 |

## Einspeisepause des Orchestrators

Gesehen (nur gelesen, nie verändert):

- gesehen 2026-12-18T08:59:37+00:00, wirkt bis 2026-12-18T09:04:11+00:00

## Betrieb (kein Bestehenskriterium außer Dead Letter)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 11 |
| neustarts_vom_watchdog_angeordnet | 0 |
| neustarts_ereignis_agent_restarted | 0 |
| davon_selbstheilung_des_watchdogs_durch_den_supervisor | 0 |
| modellaufrufe_nach_status | ok: 4523 |
| entscheidungen_des_orchestrators | einspeisung_pausieren: 1 |
| ereignisse | case.completed: 199, case.created: 555, case.escalated: 11, case.review_pending: 263, case.rueckfrage: 31, ops.alert: 2, ops.alert:budget-drossel: 1, ops.alert:orchestrator-hinweis: 1, orchestrator.decision: 1, orchestrator.entscheidung: 1, step.completed: 4856, step.dispatched: 4907 |
| ereignisse_quelle | Tabelle audit (ts_real ab Beginn des Laufs) |
| audit_bei_zaehlung_eingeholt | True |
| luecken_im_audit | 0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_lauf_vorhanden | 3 |
| im_lauf_angelegt | 552 |
| davon_im_fenster | 549 |
| gemessene_einspeisung_je_stunde_im_fenster | 549 |
| im_lauf_angelegt_nach_typ | abrechnung: 184, arztbrief: 92, termin: 184, ueberweisung: 92 |
| im_lauf_angelegt_nach_status_am_ende | abgeschlossen: 198, eskaliert: 11, laeuft: 50, wartet_auf_freigabe: 262, wartet_auf_rueckfrage: 31 |

## Was die Prüfungen genau fragen

1. bis 4. sind die Prüfungen des Chaos-Tests (`src/chaos/pruefungen.py`, Bedeutung im Chaos-Bericht). Bezugspunkt ist hier der Beginn des Laufs: Wo die Zahlen von „Störungen“ sprechen, ist der Beginn des Fensters gemeint. Prüfung 4: Jeder Fall, der bei Beginn offen war, hat sich seitdem bewegt oder wartet erklärt; kein offener Fall steht länger als `stillstand_ab_s` unverändert; mindestens 3 im Lauf angelegte Fälle sind regulär beendet.
5. Jedes der vier Playbooks hat im Lauf angelegte Fälle, und mindestens einer davon hat das erwartete Ende erreicht: Termin `abgeschlossen`; Überweisung `abgeschlossen` oder nach dem (Mock-)Versand wartend (`laeuft` mit gespeichertem Versandergebnis `versendet: true`); Arztbrief und Abrechnung `wartet_auf_freigabe`. Eskalierte Fälle zählen nicht als erreicht, sind aber kein Fehler; ihre Zahl steht bei der Prüfung.
6. Kein Eintrag in `dead_letter` seit Beginn des Laufs.
7. Alle Modellaufrufe seit Beginn im Mock (mindestens einer), keine Freigabe durch einen Menschen im Lauf entschieden. Kosten sind kein Kriterium: Der Mock bucht simulierte Kosten nach `config/preise.yaml` (Modelle `mock-*`), es fließt kein Geld.

Die Endprüfung wiederholt 1, 2, 4 und 5, bis alle bestehen (mindestens zwei Beobachtungen) oder die Beruhigungszeit vorbei ist; 3, 6 und 7 folgen danach einmal.

## Was dieser Lauf nicht zeigt

- Mock gegen Mock: Alle Agenten antworten im Mock-Modus deterministisch, kein Modell und keine API sind beteiligt. Über Qualität, Laufzeit oder Kosten im Live-Modus sagt der Lauf nichts. Die Kosten im Bericht sind vom Mock simuliert (Preise der Modelle `mock-*` in `config/preise.yaml`), nicht bezahlt.
- Simulierte Zeit: Fachliche Fristen laufen nach TIME_FACTOR (Wert unter „Parameter“). Eine Stunde echter Zeit ist bei TIME_FACTOR 168 eine simulierte Woche; eine Überweisung schließt nach bis zu 14 simulierten Tagen ab und zählt deshalb schon als erreicht, wenn sie nach dem (Mock-)Versand auf den Befund wartet.
- Arztbrief und Abrechnung enden in `wartet_auf_freigabe`. Freigeben kann nur ein Mensch; das wäre ein Eingriff und kommt im Lauf nicht vor. Was nach einer Freigabe geschieht, zeigt dieser Lauf nicht.
- Die Last ist die eingestellte Fallrate (CASES_PER_HOUR); die gemessene Einspeisung steht unter „Fälle“. Höhere Last, längere Läufe oder ein Netz mit Altdaten aus vielen Stunden sind damit nicht belegt.
- Kein Eingriff heißt: Dieser Lauf schreibt nichts. Ob jemand anderes während des Laufs eingegriffen hat, sieht er nur teilweise: Freigaben durch Menschen und Modellaufrufe außerhalb des Mock (Prüfung 7). Befehle über die Steuerlisten `control:` und Eingriffe direkt in Redis oder die Datenbank sieht er nicht.
- Neustarts durch den Watchdog gehören zum Netz und sind kein Eingriff; sie werden gezählt, nicht bewertet. Ein Neustart eines Containers durch Docker ist nur sichtbar, wenn danach Agenten fehlen (Stichproben).
- Stichproben sind Momentaufnahmen im Abstand DAUERLAUF_INTERVALL_S. Was zwischen zwei Stichproben geschieht (kurzer Ausfall, kurzer Rückstau), sieht der Lauf nur, wenn es Spuren hinterlässt (Neustart-Zähler, Dead Letter, Ereignisse im Audit).
- Prüfung 2 und 4 beobachten ein laufendes Netz. Verloren oder stehend ist nur, was in zwei aufeinanderfolgenden Beobachtungen der Endprüfung so gesehen wurde; ein Verlust in den letzten Sekunden kann unentdeckt bleiben.
- Engine, Redis und Dashboard werden nur über ihre Wirkung beobachtet (Fälle bewegen sich, Lebenszeichen). Ob das Dashboard 40 aktive Agenten zeigt, prüft dieser Lauf nicht (Definition of Done 1).
- Festlegungen ohne Messgrundlage, übernommen aus dem Chaos-Test: Stillstand ab 60 s ohne Zustandswechsel (kürzere Beruhigung: ein Drittel davon), überfällig 60 s echter Zeit nach der Fälligkeit, mindestens 3 im Lauf angelegte Fälle regulär beendet.
