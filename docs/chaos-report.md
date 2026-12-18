# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: bestanden** (Rückgabewert 0)
- Befehl: `CHAOS_MINUTES=10 CHAOS_SEED=1797552196 CHAOS_SETTLE_S=180 make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Commit: `6e8d807` (eingecheckter Stand)
- Erzeugt: 2026-12-18T00:13:26+00:00 (UTC) · Beginn des Laufs (t = 0): 2026-12-18T00:03:16+00:00 · erstes Störereignis: 2026-12-18T00:04:00+00:00
- Seed: `1797552196` (aus der Uhrzeit, nicht vorgegeben)
- Dauer der Störungen: 600.0 s (geplant 600 s), Beruhigungszeit 10.1 s von höchstens 180 s, Lauf gesamt 610.1 s
- Modus: mock · Vorbedingung: 14 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
- Gemessene Einspeisung während der Störungen: 840 Fälle/h (140 Fälle; während des 429 und bei Rückstau pausiert sie)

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
| faelle_gesamt | 146 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 17 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 0 |
| auftrag_zurueckgestellt | 17 |
| zurueckgestellt_ueberfaellig | 0 |
| in_angelegt_ueber_schonfrist | 0 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 0 |
| verloren | 0 |

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 1281 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 73 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 17 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 48 |
| quartale_mit_abweichung | 0 |

Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):

- höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`: **ja**
- höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`: **ja**
- höchstens ein (Mock-)Versand je Überweisung: **nein, nur geprüft**
- Quartalssummen zählen jeden Fall einmal: **nein, nur geprüft**

### 4. Jeder Fall läuft im Playbook weiter: bestanden

| Zahl | Wert |
|---|---|
| faelle_vor_ende_der_stoerungen | 143 |
| davon_bei_ende_offen | 17 |
| seitdem_bewegt | 0 |
| wartet_auf_simulierte_zeit | 17 |
| in_warteschlange_eines_taetigen_agenten | 0 |
| zurueckgestellt_ueberfaellig | 0 |
| neue_faelle_nach_den_stoerungen | 3 |
| davon_offen | 0 |
| davon_regulaer_beendet | 3 |
| stehend_beobachtet | 0 |
| stehend | 0 |
| davon_neue_faelle | 0 |
| mindestens_regulaer_beendet | 3 |
| stillstand_ab_s | 60.0 |
| warteschlange_hoechstens_s | 300.0 |

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 43.5 | 00:04:00 | kill | ueb-befund-ruecklauf | Gruppe ueberweisung, Zustand davor: bereit |
| 51.6 | 00:04:08 | neustart | ueb-befund-ruecklauf | 8.1 s nach dem kill |
| 77.9 | 00:04:34 | 429-beginn | llm.call | für 120 s |
| 81.4 | 00:04:38 | einspeisepause | Generatoren | vom Orchestrator angeordnet, wirkt bis 00:05:38 |
| 92.5 | 00:04:49 | kill | orchestrator | Gruppe betrieb, Zustand davor: bereit |
| 101.1 | 00:04:57 | neustart | orchestrator | 8.6 s nach dem kill |
| 142.5 | 00:05:39 | kill | watchdog | Gruppe betrieb, Zustand davor: bereit |
| 158.7 | 00:05:55 | neustart | watchdog | 16.2 s nach dem kill |
| 197.9 | 00:06:34 | 429-ende | llm.call | geplantes Ende |
| 218.5 | 00:06:55 | kill | ueb-fristen-waechter | Gruppe ueberweisung, Zustand davor: bereit |
| 227.1 | 00:07:03 | neustart | ueb-fristen-waechter | 8.6 s nach dem kill |
| 275.1 | 00:07:51 | kill | abr-alters-geschlecht | Gruppe abrechnung, Zustand davor: bereit |
| 276.1 | 00:07:52 | kill | brief-entwurf | Gruppe arztbrief, Zustand davor: bereit |
| 282.7 | 00:07:59 | neustart | abr-alters-geschlecht | 7.6 s nach dem kill |
| 282.7 | 00:07:59 | neustart | brief-entwurf | 6.6 s nach dem kill |
| 312.4 | 00:08:29 | kill | krit-konsistenz | Gruppe kritiker, Zustand davor: bereit |
| 314.4 | 00:08:31 | kill | abr-ausschluesse | Gruppe abrechnung, Zustand davor: bereit |
| 321.5 | 00:08:38 | neustart | krit-konsistenz | 9.1 s nach dem kill |
| 323.5 | 00:08:40 | neustart | abr-ausschluesse | 9.1 s nach dem kill |
| 454.4 | 00:10:51 | kill | gen-abrechnung | Gruppe fallstrom, Zustand davor: bereit |
| 462.5 | 00:10:59 | neustart | gen-abrechnung | 8.1 s nach dem kill |
| 468.1 | 00:11:04 | crash | fallstrom | Gruppenprozess hart beendet |
| 469.6 | 00:11:06 | prozess-zurueck | fallstrom | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 2.3 s (Schwelle 1.5 s) |
| 477.2 | 00:11:14 | kill | krit-belegtreue | Gruppe kritiker, Zustand davor: bereit |
| 484.8 | 00:11:21 | neustart | krit-belegtreue | 7.6 s nach dem kill |
| 600.0 | 00:13:16 | ende-der-stoerungen | – | 143 Fälle im Speicher |

## Einspeisepause des Orchestrators

Der Orchestrator darf die Einspeisung pausieren (`ops:orchestrator:einspeisung_pause_bis`). Der Test liest die Pause nur. Wirkt sie über das Ende der Störungen hinaus, zählt sie als erklärte Wartezeit: Prüfung 4 verlangt dann einen Fall, der nach dem Ende der Pause angelegt und regulär beendet wurde, und die Beruhigungszeit verlängert sich um die Restdauer der Pause (höchstens 600 s).

- Wirkte über das Ende der Störungen hinaus: nein · letztes gesehenes Ende: 2026-12-18T00:05:38+00:00 (UTC) · Beruhigungszeit verlängert um 0.0 s
- Entscheidungen des Orchestrators im Lauf: 1

Zeilen aus `orchestrator_decisions` mit `einspeisung_pausieren`:

| t (s) | Zeit (UTC) | Auslöser | Runbook | Pause (s) | bis (UTC) | Mensch informiert |
|---|---|---|---|---|---|---|
| 81.4 | 00:04:38 | ops.alert:rate-backoff | api-stoerung | 60 | 00:05:38 | nein |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 4 |
| neustarts_ereignis_agent_restarted | 4 |
| neustarts_vom_watchdog_angeordnet | 9 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 10 |
| neustart_nach_kill_s_min | 6.6 |
| neustart_nach_kill_s_max | 16.2 |
| treffer_429_in_rl_hits | 35 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | gedrosselt: 88, ok: 1181 |
| ereignisse | agent.restarted: 4, agent.stale: 4, case.completed: 35, case.created: 103, case.escalated: 2, case.review_pending: 52, case.rueckfrage: 6, step.completed: 925, step.dispatched: 933 |
| crash | gruppe: fallstrom, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 2.3, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 3 |
| im_test_angelegt | 143 |
| davon_waehrend_der_stoerungen | 140 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 840 |
| im_test_angelegt_nach_typ | abrechnung: 47, arztbrief: 25, termin: 47, ueberweisung: 24 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 47, eskaliert: 4, laeuft: 16, wartet_auf_freigabe: 68, wartet_auf_rueckfrage: 8 |

## Was die Prüfungen genau fragen

1. Jedes Replikat jedes Agenten der Registry hat ein Lebenszeichen, das höchstens `grenze_lebenszeichen_s` alt ist, meldet nicht `gestoppt` und steht in `agent_status` nicht als `ausgefallen`.
2. Jeder Fall hat einen Zustand (Schonfrist 45 s nach der Anlage; die Engine holt Fälle ohne Zustand nach 30 s nach). Jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein gespeichertes Ergebnis, einen Auftrag im Stream des Agenten (auch unbestätigt), einen zurückgestellten Auftrag in `bus:delayed` oder einen Dead-Letter-Eintrag. Ein zurückgestellter Auftrag zählt nur, wenn er nicht überfällig ist (Fälligkeit höchstens `ueberfaellig_ab_simulierte_s` vor der simulierten Uhr, siehe Beruhigung). Ein Fall in `angelegt` länger als die Schonfrist hat keinen Auftrag. Wer nichts davon hat und in zwei Beobachtungen unverändert so steht, ist verloren.
3. Siehe Tabelle; die Quartalssummen werden aus den gespeicherten Berichten nachgerechnet (Fälle, Zeilen, Funde) und mit den Summen in Redis verglichen.
4. Ein Fall von vor dem Ende der Störungen, der damals offen war, muss sich seitdem bewegt haben. Jeder offene Fall, alt oder nach den Störungen angelegt, darf nicht länger als `stillstand_ab_s` unverändert in `angelegt` oder `laeuft` stehen. Ausgenommen sind das Warten mit einem zurückgestellten, nicht überfälligen Auftrag (Befundrücklauf) und das Anstehen bei einem tätigen Agenten (Ergebnis in der Stillstandszeit oder Lebenszeichen arbeitet/gedrosselt/wiederholt), dies höchstens `warteschlange_hoechstens_s`. Dazu müssen mindestens `mindestens_regulaer_beendet` nach den Störungen angelegte Fälle `abgeschlossen` oder `wartet_auf_freigabe` erreicht haben; die Beruhigungszeit endet nicht vorher (höchstens bis zu ihrer Obergrenze). Wirkte eine Einspeisepause des Orchestrators über das Ende der Störungen hinaus, zählen nur Fälle, die nach dem Ende der Pause angelegt wurden.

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
- Festlegungen ohne Messgrundlage: Ein offener Fall gilt nach 60 s ohne Zustandswechsel als stehend (kürzere Läufe: ein Drittel der Beruhigungszeit), ein zurückgestellter Auftrag nach 60 s echter Zeit über seiner Fälligkeit als überfällig, ein Anstehen bei einem tätigen Agenten zählt höchstens fünf Stillstandszeiten, und mindestens 3 neue Fälle müssen regulär enden. Je Falltyp wird kein beendeter Fall verlangt (Überweisungen warten simulierte Tage auf den Befund); ein Stillstand eines Typs fällt über die Einzelprüfung der offenen Fälle auf.
- Die Beruhigungszeit endet, sobald die Prüfungen 1, 2 und 4 bestehen. Was danach geschieht, sieht der Test nicht.
- Eine Einspeisepause des Orchestrators wird beobachtet, nicht geprüft: Ob sie angemessen war, beurteilt der Test nicht. Er sieht die Pause nur in seinen Beobachtungsabständen (höchstens 5 s); eine kürzere Pause dazwischen steht nur über `orchestrator_decisions` im Bericht.
- Fälle aus der Zeit vor dem Test (Volume mit Altdaten) gehen in die Prüfungen ein; ihre Zahl steht unter „Fälle“.
