# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: NICHT BESTANDEN** (Rückgabewert 1)
- Befehl: `CHAOS_MINUTES=1 CHAOS_SEED=5 CHAOS_SETTLE_S=60 CHAOS_SABOTAGE=verlust make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Commit: `42bb021` (eingecheckter Stand)
- Erzeugt: 2026-12-18T00:22:02+00:00 (UTC) · Beginn des Laufs (t = 0): 2026-12-18T00:19:30+00:00 · erstes Störereignis: 2026-12-18T00:19:37+00:00
- Seed: `5`
- Dauer der Störungen: 92.1 s (geplant 60 s), Beruhigungszeit 60.2 s von höchstens 60 s, Lauf gesamt 152.3 s
- Modus: mock · Vorbedingung: 15 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
- Gemessene Einspeisung während der Störungen: 313 Fälle/h (8 Fälle; während des 429 und bei Rückstau pausiert sie)

## Sabotage (der Test soll scheitern)

`CHAOS_SABOTAGE=verlust`: Am Ende der Störungen wurde absichtlich ein Auftrag aus einem Agenten-Stream gelöscht. Erwartet: Prüfung 2 und 4 scheitern, Rückgabewert 1.

- ausgeführt: ja
- Agent: `intake-klassifizierer`, Versuche: 2
- Fall `TRM-000002`, Schritt `0:intake-klassifizierer`, Nachricht `1797553239323-0`

## Prüfungen

| Nr. | Prüfung | Urteil |
|---|---|---|
| 1 | Alle Agenten laufen | bestanden |
| 2 | Keine Nachricht verloren | NICHT BESTANDEN |
| 3 | Kein Ergebnis doppelt | bestanden |
| 4 | Jeder Fall läuft im Playbook weiter | NICHT BESTANDEN |

### 1. Alle Agenten laufen: bestanden

| Zahl | Wert |
|---|---|
| erwartet | 40 |
| frisch_und_laufend | 40 |
| nicht_in_ordnung | 0 |
| davon_stubs | 0 |
| grenze_lebenszeichen_s | 8.0 |

### 2. Keine Nachricht verloren: NICHT BESTANDEN

| Zahl | Wert |
|---|---|
| faelle_gesamt | 32 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 6 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 0 |
| auftrag_zurueckgestellt | 5 |
| zurueckgestellt_ueberfaellig | 0 |
| in_angelegt_ueber_schonfrist | 0 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 1 |
| verloren | 1 |

Befunde (1, gezeigt höchstens 20):

- TRM-000002: steht seit 84 s auf Schritt 0:intake-klassifizierer (Agent intake-klassifizierer) ohne Ergebnis und ohne Auftrag

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 281 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 16 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 5 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 11 |
| quartale_mit_abweichung | 0 |

Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):

- höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`: **ja**
- höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`: **ja**
- höchstens ein (Mock-)Versand je Überweisung: **nein, nur geprüft**
- Quartalssummen zählen jeden Fall einmal: **nein, nur geprüft**

### 4. Jeder Fall läuft im Playbook weiter: NICHT BESTANDEN

| Zahl | Wert |
|---|---|
| faelle_vor_ende_der_stoerungen | 11 |
| davon_bei_ende_offen | 7 |
| seitdem_bewegt | 4 |
| wartet_auf_simulierte_zeit | 5 |
| in_warteschlange_eines_taetigen_agenten | 0 |
| zurueckgestellt_ueberfaellig | 0 |
| neue_faelle_nach_den_stoerungen | 21 |
| davon_offen | 3 |
| davon_regulaer_beendet | 17 |
| stehend_beobachtet | 1 |
| stehend | 1 |
| davon_neue_faelle | 0 |
| mindestens_regulaer_beendet | 3 |
| stillstand_ab_s | 20.0 |
| warteschlange_hoechstens_s | 100.0 |

Befunde (1, gezeigt höchstens 20):

- TRM-000002: ohne Fortschritt in laeuft auf Schritt 0:intake-klassifizierer (Agent intake-klassifizierer) seit 84 s

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 7.0 | 00:19:37 | 429-beginn | llm.call | für 12 s |
| 7.3 | 00:19:37 | kill | ueb-befund-ruecklauf | Gruppe ueberweisung, Zustand davor: bereit |
| 8.8 | 00:19:39 | einspeisepause | Generatoren | vom Orchestrator angeordnet, wirkt bis 00:20:39 |
| 11.8 | 00:19:42 | kill | abr-diagnose-pflicht | Gruppe abrechnung, Zustand davor: bereit |
| 15.7 | 00:19:46 | kill | abr-ausschluesse | Gruppe abrechnung, Zustand davor: bereit |
| 15.7 | 00:19:46 | neustart | ueb-befund-ruecklauf | 8.5 s nach dem kill |
| 19.0 | 00:19:49 | 429-ende | llm.call | geplantes Ende |
| 21.8 | 00:19:52 | neustart | abr-diagnose-pflicht | 10.0 s nach dem kill |
| 22.7 | 00:19:53 | kill | watchdog | Gruppe betrieb, Zustand davor: bereit |
| 23.3 | 00:19:53 | kill | intake-router-fachrichtung | Gruppe eingang, Zustand davor: bereit |
| 23.3 | 00:19:53 | kein-neustart-beobachtet | intake-router-fachrichtung | Neustart-Zähler unverändert |
| 23.9 | 00:19:54 | kill | rate-limiter | Gruppe betrieb, Zustand davor: bereit |
| 24.8 | 00:19:55 | kill | ds-pii-scanner | Gruppe datenschutz, Zustand davor: bereit |
| 39.3 | 00:20:09 | neustart | watchdog | 16.7 s nach dem kill |
| 42.7 | 00:20:13 | crash | eingang | Gruppenprozess hart beendet |
| 43.4 | 00:20:13 | kill | krit-konsistenz | Gruppe kritiker, Zustand davor: bereit |
| 44.3 | 00:20:14 | prozess-zurueck | eingang | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 1.6 s (Schwelle 1.5 s) |
| 47.4 | 00:20:17 | neustart | abr-ausschluesse | 31.6 s nach dem kill |
| 47.4 | 00:20:17 | neustart | rate-limiter | 23.5 s nach dem kill |
| 47.4 | 00:20:17 | neustart | ds-pii-scanner | 22.6 s nach dem kill |
| 51.3 | 00:20:21 | kill | brief-entwurf | Gruppe arztbrief, Zustand davor: bereit |
| 51.3 | 00:20:21 | kill | ds-policy-pruefer | Gruppe datenschutz, Zustand davor: bereit |
| 51.6 | 00:20:22 | neustart | krit-konsistenz | 8.2 s nach dem kill |
| 57.7 | 00:20:28 | neustart | ds-policy-pruefer | 6.4 s nach dem kill |
| 59.8 | 00:20:30 | neustart | brief-entwurf | 8.5 s nach dem kill |
| 60.1 | 00:20:30 | sabotage-kill | intake-klassifizierer | Versuch 1 |
| 67.7 | 00:20:38 | sabotage-kill | intake-klassifizierer | Versuch 2 |
| 92.1 | 00:21:02 | sabotage-verlust | TRM-000002 | Auftrag 0:intake-klassifizierer aus stream:agent:intake-klassifizierer gelöscht (Nachricht 1797553239323-0) |
| 92.1 | 00:21:02 | ende-der-stoerungen | – | 11 Fälle im Speicher |

## Einspeisepause des Orchestrators

Der Orchestrator darf die Einspeisung pausieren (`ops:orchestrator:einspeisung_pause_bis`). Der Test liest die Pause nur. Wirkt sie über das Ende der Störungen hinaus, zählt sie als erklärte Wartezeit: Prüfung 4 verlangt dann einen Fall, der nach dem Ende der Pause angelegt und regulär beendet wurde, und die Beruhigungszeit verlängert sich um die Restdauer der Pause (höchstens 600 s).

- Wirkte über das Ende der Störungen hinaus: nein · letztes gesehenes Ende: 2026-12-18T00:20:39+00:00 (UTC) · Beruhigungszeit verlängert um 0.0 s
- Entscheidungen des Orchestrators im Lauf: 1

Zeilen aus `orchestrator_decisions` mit `einspeisung_pausieren`:

| t (s) | Zeit (UTC) | Auslöser | Runbook | Pause (s) | bis (UTC) | Mensch informiert |
|---|---|---|---|---|---|---|
| 8.7 | 00:19:39 | ops.alert:rate-backoff | api-stoerung | 60 | 00:20:39 | nein |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 1 |
| neustarts_ereignis_agent_restarted | 11 |
| neustarts_vom_watchdog_angeordnet | 10 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 9 |
| neustart_nach_kill_s_min | 6.4 |
| neustart_nach_kill_s_max | 31.6 |
| treffer_429_in_rl_hits | 3 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | gedrosselt: 5, ok: 247 |
| ereignisse | agent.restarted: 11, agent.stale: 10, case.completed: 8, case.created: 29, case.escalated: 1, case.review_pending: 15, case.rueckfrage: 1, ops.alert: 1, ops.alert:rate-backoff: 1, orchestrator.decision: 1, step.completed: 266, step.dispatched: 270 |
| crash | gruppe: eingang, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 1.6, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 3 |
| im_test_angelegt | 29 |
| davon_waehrend_der_stoerungen | 8 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 313 |
| im_test_angelegt_nach_typ | abrechnung: 10, arztbrief: 5, termin: 9, ueberweisung: 5 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 8, eskaliert: 1, laeuft: 5, wartet_auf_freigabe: 14, wartet_auf_rueckfrage: 1 |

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
