# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: bestanden** (Rückgabewert 0)
- Befehl: `CHAOS_MINUTES=10 CHAOS_SEED=1797554766 CHAOS_SETTLE_S=180 make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Commit: `f384b41` (eingecheckter Stand)
- Erzeugt: 2026-12-18T00:57:07+00:00 (UTC) · Beginn des Laufs (t = 0): 2026-12-18T00:46:06+00:00 · erstes Störereignis: 2026-12-18T00:46:50+00:00
- Seed: `1797554766` (aus der Uhrzeit, nicht vorgegeben)
- Dauer der Störungen: 600.3 s (geplant 600 s), Beruhigungszeit 60.2 s von höchstens 180 s, Lauf gesamt 660.5 s
- Modus: mock · Vorbedingung: 11 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
- Gemessene Einspeisung während der Störungen: 846 Fälle/h (141 Fälle; während des 429 und bei Rückstau pausiert sie)

## Prüfungen

| Nr. | Prüfung | Urteil |
|---|---|---|
| 1 | Alle Agenten laufen | bestanden |
| 2 | Keine Nachricht verloren | bestanden |
| 3 | Kein Ergebnis doppelt | bestanden |
| 4 | Jeder Fall läuft im Playbook weiter | bestanden |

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
| faelle_gesamt | 164 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 19 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 0 |
| auftrag_zurueckgestellt | 19 |
| zurueckgestellt_ueberfaellig | 0 |
| in_angelegt_ueber_schonfrist | 0 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 0 |
| verloren | 0 |

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 1435 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 81 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 19 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 55 |
| quartale_mit_abweichung | 0 |

Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):

- höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`: **ja**
- höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`: **ja**
- höchstens ein (Mock-)Versand je Überweisung: **nein, nur geprüft**
- Quartalssummen zählen jeden Fall einmal: **nein, nur geprüft**

### 4. Jeder Fall läuft im Playbook weiter: bestanden

| Zahl | Wert |
|---|---|
| faelle_vor_ende_der_stoerungen | 144 |
| davon_bei_ende_offen | 16 |
| seitdem_bewegt | 0 |
| wartet_auf_simulierte_zeit | 19 |
| in_warteschlange_eines_taetigen_agenten | 0 |
| in_arbeit_zugestellt | 0 |
| zustellung_haengt | 0 |
| zurueckgestellt_ueberfaellig | 0 |
| neue_faelle_nach_den_stoerungen | 20 |
| davon_offen | 3 |
| davon_regulaer_beendet | 15 |
| stehend_beobachtet | 0 |
| stehend | 0 |
| davon_neue_faelle | 0 |
| mindestens_regulaer_beendet | 3 |
| stillstand_ab_s | 60.0 |
| warteschlange_hoechstens_s | 300.0 |
| beobachtet_seit_ende_s | 60.2 |
| beobachtung_mindestens_s | 60.0 |
| neue_faelle_je_typ | abrechnung: 7, arztbrief: 3, termin: 6, ueberweisung: 4 |
| davon_beendet_oder_wartend_je_typ | abrechnung: 7, arztbrief: 2, termin: 6, ueberweisung: 3 |
| typen_ohne_neuen_fall | [] |

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 43.2 | 00:46:50 | kill | brief-icd-vorschlag | Gruppe arztbrief, Zustand davor: bereit |
| 52.3 | 00:46:59 | neustart | brief-icd-vorschlag | 9.0 s nach dem kill |
| 164.4 | 00:48:51 | kill | brief-medikation-abgleich | Gruppe arztbrief, Zustand davor: bereit |
| 170.9 | 00:48:57 | crash | eingang | Gruppenprozess hart beendet |
| 172.1 | 00:48:58 | neustart | brief-medikation-abgleich | 7.8 s nach dem kill |
| 172.5 | 00:48:59 | prozess-zurueck | eingang | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 1.5 s (Schwelle 1.5 s) |
| 254.4 | 00:50:21 | 429-beginn | llm.call | für 120 s |
| 255.9 | 00:50:22 | einspeisepause | Generatoren | vom Orchestrator angeordnet, wirkt bis 00:51:22 |
| 301.6 | 00:51:08 | kill | intake-klassifizierer | Gruppe eingang, Zustand davor: bereit |
| 310.2 | 00:51:16 | kill | krit-eingang | Gruppe kritiker, Zustand davor: bereit |
| 310.7 | 00:51:17 | neustart | intake-klassifizierer | 9.0 s nach dem kill |
| 318.7 | 00:51:25 | neustart | krit-eingang | 8.5 s nach dem kill |
| 319.2 | 00:51:26 | kill | brief-diktat-struktur | Gruppe arztbrief, Zustand davor: bereit |
| 327.3 | 00:51:34 | neustart | brief-diktat-struktur | 8.1 s nach dem kill |
| 364.1 | 00:52:10 | kill | orchestrator | Gruppe betrieb, Zustand davor: bereit |
| 372.2 | 00:52:18 | neustart | orchestrator | 8.0 s nach dem kill |
| 374.4 | 00:52:21 | 429-ende | llm.call | geplantes Ende |
| 380.2 | 00:52:26 | kill | abr-diagnose-pflicht | Gruppe abrechnung, Zustand davor: arbeitet |
| 388.2 | 00:52:35 | neustart | abr-diagnose-pflicht | 8.0 s nach dem kill |
| 495.7 | 00:54:22 | kill | gen-abrechnung | Gruppe fallstrom, Zustand davor: bereit |
| 503.8 | 00:54:30 | neustart | gen-abrechnung | 8.0 s nach dem kill |
| 514.8 | 00:54:41 | kill | ds-policy-pruefer | Gruppe datenschutz, Zustand davor: bereit |
| 524.4 | 00:54:51 | neustart | ds-policy-pruefer | 9.6 s nach dem kill |
| 553.0 | 00:55:19 | kill | abr-doppelabrechnung | Gruppe abrechnung, Zustand davor: bereit |
| 561.1 | 00:55:27 | neustart | abr-doppelabrechnung | 8.1 s nach dem kill |
| 600.3 | 00:56:07 | ende-der-stoerungen | – | 144 Fälle im Speicher |

## Einspeisepause des Orchestrators

Der Orchestrator darf die Einspeisung pausieren (`ops:orchestrator:einspeisung_pause_bis`). Der Test liest die Pause nur. Wirkt sie über das Ende der Störungen hinaus, zählt sie als erklärte Wartezeit: Prüfung 4 verlangt dann einen Fall, der nach dem Ende der Pause angelegt und regulär beendet wurde, und die Beruhigungszeit verlängert sich um die Restdauer der Pause (höchstens 600 s).

- Wirkte über das Ende der Störungen hinaus: nein · letztes gesehenes Ende: 2026-12-18T00:51:22+00:00 (UTC) · Beruhigungszeit verlängert um 0.0 s
- Entscheidungen des Orchestrators im Lauf: 1

Zeilen aus `orchestrator_decisions` mit `einspeisung_pausieren`:

| t (s) | Zeit (UTC) | Auslöser | Runbook | Pause (s) | bis (UTC) | Mensch informiert |
|---|---|---|---|---|---|---|
| 255.8 | 00:50:22 | ops.alert:rate-backoff | api-stoerung | 60 | 00:51:22 | nein |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 4 |
| neustarts_ereignis_agent_restarted | 10 |
| davon_selbstheilung_des_watchdogs_durch_den_supervisor | 0 |
| davon_ohne_selbstheilung | 10 |
| neustarts_vom_watchdog_angeordnet | 10 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 10 |
| neustart_nach_kill_s_min | 7.8 |
| neustart_nach_kill_s_max | 9.6 |
| treffer_429_in_rl_hits | 24 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | abgebrochen: 1, gedrosselt: 99, ok: 1328 |
| ereignisse | agent.restarted: 10, agent.stale: 10, case.completed: 56, case.created: 164, case.escalated: 4, case.review_pending: 77, case.rueckfrage: 8, ops.alert: 24, ops.alert:rate-backoff: 24, orchestrator.decision: 1, orchestrator.entscheidung: 1, step.completed: 1435, step.dispatched: 1454 |
| ereignisse_quelle | Tabelle audit (ts_real ab Beginn des Laufs) |
| audit_bei_zaehlung_eingeholt | True |
| luecken_im_audit | 0 |
| crash | gruppe: eingang, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 1.5, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 3 |
| im_test_angelegt | 161 |
| davon_waehrend_der_stoerungen | 141 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 846 |
| im_test_angelegt_nach_typ | abrechnung: 54, arztbrief: 26, termin: 55, ueberweisung: 26 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 55, eskaliert: 4, laeuft: 18, wartet_auf_freigabe: 76, wartet_auf_rueckfrage: 8 |

## Was die Prüfungen genau fragen

1. Jedes Replikat jedes Agenten der Registry hat ein Lebenszeichen, das höchstens `grenze_lebenszeichen_s` alt ist, meldet nicht `gestoppt` und steht in `agent_status` nicht als `ausgefallen`.
2. Jeder Fall hat einen Zustand (Schonfrist 45 s nach der Anlage; die Engine holt Fälle ohne Zustand nach 30 s nach). Jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein gespeichertes Ergebnis, einen Auftrag im Stream des Agenten (auch unbestätigt), einen zurückgestellten Auftrag in `bus:delayed` oder einen Dead-Letter-Eintrag. Ein zurückgestellter Auftrag zählt nur, wenn er nicht überfällig ist (Fälligkeit höchstens `ueberfaellig_ab_simulierte_s` vor der simulierten Uhr, siehe Beruhigung). Ein Fall in `angelegt` länger als die Schonfrist hat keinen Auftrag. Wer nichts davon hat und in zwei Beobachtungen unverändert so steht, ist verloren.
3. Siehe Tabelle; die Quartalssummen werden aus den gespeicherten Berichten nachgerechnet (Fälle, Zeilen, Funde) und mit den Summen in Redis verglichen.
4. Ein Fall von vor dem Ende der Störungen, der damals offen war, muss sich seitdem bewegt haben. Jeder offene Fall, alt oder nach den Störungen angelegt, darf nicht länger als `stillstand_ab_s` unverändert in `angelegt` oder `laeuft` stehen. Ausgenommen sind das Warten mit einem zurückgestellten, nicht überfälligen Auftrag (Befundrücklauf) und das Anstehen eines noch nicht zugestellten Auftrags bei einem tätigen Agenten (Ergebnis in der Stillstandszeit oder Lebenszeichen arbeitet/gedrosselt/wiederholt), dies höchstens `warteschlange_hoechstens_s`. Dazu müssen mindestens `mindestens_regulaer_beendet` nach den Störungen angelegte Fälle `abgeschlossen` oder `wartet_auf_freigabe` erreicht haben; die Beruhigungszeit endet nicht vorher (höchstens bis zu ihrer Obergrenze) und nicht, bevor seit dem Ende der Störungen bzw. der Einspeisepause `beobachtung_mindestens_s` vergangen sind. Je Falltyp mit neuen Fällen muss mindestens einer regulär beendet sein oder erklärt auf simulierte Zeit warten (`davon_beendet_oder_wartend_je_typ`; Typen ohne neuen Fall stehen in `typen_ohne_neuen_fall`). Ein zugestellter, unbestätigter Auftrag zählt nur als in Arbeit, wenn er bei einem Verbraucher des Agenten liegt und seit weniger als `stillstand_ab_s` zugestellt ist. Wirkte eine Einspeisepause des Orchestrators über das Ende der Störungen hinaus, zählen nur Fälle, die nach dem Ende der Pause angelegt wurden.

## Grenzen

- Ein per `docker compose kill` von außen beendeter Container wird nicht geprüft: Docker startet ihn mit `unless-stopped` nicht neu (B01-3). Der Test beendet den Gruppenprozess von innen (`crash`).
- Ob der Gruppenprozess nach `crash` wirklich neu gestartet ist, sieht der Test nur indirekt: Der Befehl verschwindet aus der Steuerliste, und das Lebenszeichen `hb:proc:<gruppe>` setzt länger aus als die Schwelle (Vergleichswert: Höchstalter bei den ungestörten Gruppen, unter „Betrieb“). Den Neustart des Containers selbst sieht er nicht; Docker wird aus dem Container heraus nicht befragt.
- Engine, Redis und Dashboard werden nicht gestört. Ein Absturz der Engine oder ein Ausfall von Redis ist nicht Teil dieses Tests.
- Mock-Modus: Der 429 ist simuliert (`chaos:llm429_until`), kein echtes Modell und keine echte API sind beteiligt. Agenten, die noch Stubs sind, zählen als laufend; ihre Zahl steht bei Prüfung 1.
- Ein Lauf ist ein Seed: Die Aussage gilt für diese Reihenfolge der Störungen, nicht für jede.
- Ob ein kill einen Agenten mitten in einem Schritt trifft, ist Zufall; der Zustand unmittelbar davor steht in der Zeitleiste. Viele kills treffen einen wartenden Agenten.
- Fällt ein kill in die Zeit, in der die Gruppe des Agenten gerade neu startet, kommt der Agent mit dem Prozess zurück und der Neustart-Zähler bleibt gleich; die Zeitleiste nennt das dann „kein-neustart-beobachtet“.
- Prüfung 2 und 4 beobachten ein laufendes Netz. Verloren oder stehend ist nur, was in zwei aufeinanderfolgenden Beobachtungen so gesehen wurde; ein Verlust in den letzten Sekunden vor dem Ende des Laufs kann deshalb unentdeckt bleiben.
- Prüfung 2 sucht verlorene Aufträge an Agenten. Ob jedes Ereignis auf `stream:events` die Engine erreicht hat, wird nicht einzeln geprüft, sondern nur über den Fortschritt der Fälle (Prüfung 4).
- Prüfung 3: Ein doppeltes Schritt-Ergebnis und eine zweite offene Freigabe verhindert SQLite durch eindeutige Schlüssel; diese Teilprüfungen können nur scheitern, wenn der Schlüssel fehlt. Der (Mock-)Versand ist nur als Schritt-Ergebnis sichtbar, es gibt keine Gegenstelle, die mitzählt.
- Ereigniszahlen (`betrieb.ereignisse`, Neustarts) stammen aus der Tabelle `audit`, nicht aus `stream:events`, den der Audit-Logger auf die neuesten Einträge kürzt. Vor dem Zählen wird bis 15 s gewartet, bis der Audit-Logger den Stream eingeholt hat (`audit_bei_zaehlung_eingeholt`). Die Selbstheilung des Watchdogs durch den Supervisor steht getrennt; sie hat keine Anordnung des Watchdogs.
- Festlegungen ohne Messgrundlage: Ein offener Fall gilt nach 60 s ohne Zustandswechsel als stehend (kürzere Läufe: ein Drittel der Beruhigungszeit), ein zurückgestellter Auftrag nach 60 s echter Zeit über seiner Fälligkeit als überfällig, ein Anstehen bei einem tätigen Agenten zählt höchstens fünf Stillstandszeiten, mindestens 3 neue Fälle müssen regulär enden, je Falltyp einer (Kurzläufe unter 60 s Beruhigung: 1 Fall, ohne Regel je Typ). Je Falltyp zählt auch ein neuer Fall, der erklärt auf simulierte Zeit wartet, weil eine Überweisung erst nach simulierten Tagen (im Netz Stunden) mit dem Befund abschließt. Ein zugestellter Auftrag gilt nach 60 s ohne Bestätigung als hängend, früher als die Zurückhol-Schwelle der Agenten.
- Die Beruhigungszeit endet, sobald die Prüfungen 1, 2 und 4 bestehen. Was danach geschieht, sieht der Test nicht.
- Eine Einspeisepause des Orchestrators wird beobachtet, nicht geprüft: Ob sie angemessen war, beurteilt der Test nicht. Er sieht die Pause nur in seinen Beobachtungsabständen (höchstens 5 s); eine kürzere Pause dazwischen steht nur über `orchestrator_decisions` im Bericht.
- Fälle aus der Zeit vor dem Test (Volume mit Altdaten) gehen in die Prüfungen ein; ihre Zahl steht unter „Fälle“.
