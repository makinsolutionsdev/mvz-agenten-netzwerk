# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: NICHT BESTANDEN** (Rückgabewert 1)
- Befehl: `CHAOS_MINUTES=1 CHAOS_SEED=5 CHAOS_SETTLE_S=60 CHAOS_SABOTAGE=verlust make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Erzeugt: 2026-12-17T20:59:35+00:00 (UTC) · Beginn der Störungen: 2026-12-17T20:57:26+00:00
- Seed: `5`
- Dauer der Störungen: 75.8 s (geplant 60 s), Beruhigungszeit 60.2 s von höchstens 60 s, Lauf gesamt 136.0 s
- Modus: mock · Vorbedingung: 588 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
- Gemessene Einspeisung während der Störungen: 332 Fälle/h (7 Fälle; während des 429 und bei Rückstau pausiert sie)

## Sabotage (der Test soll scheitern)

`CHAOS_SABOTAGE=verlust`: Am Ende der Störungen wurde absichtlich ein Auftrag aus einem Agenten-Stream gelöscht. Erwartet: Prüfung 2 und 4 scheitern, Rückgabewert 1.

- ausgeführt: ja
- Agent: `intake-klassifizierer`, Versuche: 1
- Fall `ABR-000029`, Schritt `0:intake-klassifizierer`, Nachricht `1797541105328-0`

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
| davon_stubs | 8 |
| grenze_lebenszeichen_s | 8.0 |

### 2. Keine Nachricht verloren: NICHT BESTANDEN

| Zahl | Wert |
|---|---|
| faelle_gesamt | 98 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 14 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 2 |
| auftrag_zurueckgestellt | 11 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 1 |
| verloren | 1 |

Befunde (1, gezeigt höchstens 20):

- ABR-000029: steht seit 70 s auf Schritt 0:intake-klassifizierer (Agent intake-klassifizierer) ohne Ergebnis und ohne Auftrag

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 840 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 48 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 11 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 33 |
| quartale_mit_abweichung | 0 |

Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):

- höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`: **ja**
- höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`: **ja**
- höchstens ein (Mock-)Versand je Überweisung: **nein, nur geprüft**
- Quartalssummen zählen jeden Fall einmal: **nein, nur geprüft**

### 4. Jeder Fall läuft im Playbook weiter: NICHT BESTANDEN

| Zahl | Wert |
|---|---|
| faelle_vor_ende_der_stoerungen | 86 |
| davon_bei_ende_offen | 12 |
| seitdem_bewegt | 2 |
| wartet_auf_simulierte_zeit | 9 |
| stehend_beobachtet | 1 |
| stehend | 1 |
| neue_faelle_nach_den_stoerungen | 12 |
| davon_regulaer_beendet | 9 |

Befunde (1, gezeigt höchstens 20):

- ABR-000029: ohne Fortschritt in laeuft auf Schritt 0:intake-klassifizierer (Agent intake-klassifizierer)

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 6.9 | 20:57:26 | 429-beginn | llm.call | für 12 s |
| 7.2 | 20:57:27 | kill | ueb-befund-ruecklauf | Gruppe ueberweisung, Zustand davor: bereit |
| 11.8 | 20:57:31 | kill | abr-diagnose-pflicht | Gruppe abrechnung, Zustand davor: bereit |
| 14.2 | 20:57:33 | neustart | ueb-befund-ruecklauf | 6.9 s nach dem kill |
| 15.7 | 20:57:35 | kill | abr-ausschluesse | Gruppe abrechnung, Zustand davor: bereit |
| 18.9 | 20:57:38 | 429-ende | llm.call | geplantes Ende |
| 20.2 | 20:57:39 | neustart | abr-diagnose-pflicht | 8.4 s nach dem kill |
| 22.6 | 20:57:42 | kill | watchdog | Gruppe betrieb, Zustand davor: bereit |
| 23.2 | 20:57:42 | kill | intake-router-fachrichtung | Gruppe eingang, Zustand davor: bereit |
| 23.2 | 20:57:42 | kein-neustart-beobachtet | intake-router-fachrichtung | Neustart-Zähler unverändert |
| 23.8 | 20:57:43 | kill | rate-limiter | Gruppe betrieb, Zustand davor: bereit |
| 24.7 | 20:57:44 | kill | ds-pii-scanner | Gruppe datenschutz, Zustand davor: bereit |
| 39.2 | 20:57:58 | neustart | watchdog | 16.6 s nach dem kill |
| 42.9 | 20:58:02 | crash | eingang | Gruppenprozess hart beendet |
| 43.4 | 20:58:03 | kill | krit-konsistenz | Gruppe kritiker, Zustand davor: bereit |
| 44.5 | 20:58:04 | prozess-zurueck | eingang | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 2.1 s (Schwelle 1.5 s) |
| 47.2 | 20:58:06 | neustart | abr-ausschluesse | 31.5 s nach dem kill |
| 47.2 | 20:58:06 | neustart | rate-limiter | 23.4 s nach dem kill |
| 47.2 | 20:58:06 | neustart | ds-pii-scanner | 22.5 s nach dem kill |
| 51.4 | 20:58:11 | kill | brief-entwurf | Gruppe arztbrief, Zustand davor: bereit |
| 51.4 | 20:58:11 | kill | ds-policy-pruefer | Gruppe datenschutz, Zustand davor: arbeitet |
| 53.5 | 20:58:13 | neustart | krit-konsistenz | 10.2 s nach dem kill |
| 59.6 | 20:58:19 | neustart | brief-entwurf | 8.1 s nach dem kill |
| 59.6 | 20:58:19 | neustart | ds-policy-pruefer | 8.1 s nach dem kill |
| 60.2 | 20:58:19 | sabotage-kill | intake-klassifizierer | Versuch 1 |
| 75.8 | 20:58:35 | sabotage-verlust | ABR-000029 | Auftrag 0:intake-klassifizierer aus stream:agent:intake-klassifizierer gelöscht (Nachricht 1797541105328-0) |
| 75.8 | 20:58:35 | ende-der-stoerungen | – | 86 Fälle im Speicher |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 0 |
| neustarts_ereignis_agent_restarted | 10 |
| neustarts_vom_watchdog_angeordnet | 9 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 9 |
| neustart_nach_kill_s_min | 6.9 |
| neustart_nach_kill_s_max | 31.5 |
| treffer_429_in_rl_hits | 8 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | abgebrochen: 1, gedrosselt: 83, ok: 157 |
| ereignisse | agent.restarted: 10, agent.stale: 9, case.completed: 6, case.created: 19, case.review_pending: 11, ops.alert: 6, ops.alert:agent-fehlerhaeufung: 3, ops.alert:rate-backoff: 3, step.completed: 170, step.dispatched: 172 |
| crash | gruppe: eingang, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 2.1, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 79 |
| im_test_angelegt | 19 |
| davon_waehrend_der_stoerungen | 7 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 332 |
| im_test_angelegt_nach_typ | abrechnung: 8, arztbrief: 3, termin: 5, ueberweisung: 3 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 5, laeuft: 6, wartet_auf_freigabe: 8 |

## Was die Prüfungen genau fragen

1. Jedes Replikat jedes Agenten der Registry hat ein Lebenszeichen, das höchstens `grenze_lebenszeichen_s` alt ist, meldet nicht `gestoppt` und steht in `agent_status` nicht als `ausgefallen`.
2. Jeder Fall hat einen Zustand (Schonfrist 45 s nach der Anlage; die Engine holt Fälle ohne Zustand nach 30 s nach). Jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein gespeichertes Ergebnis, einen Auftrag im Stream des Agenten (auch unbestätigt), einen zurückgestellten Auftrag in `bus:delayed` oder einen Dead-Letter-Eintrag. Wer nichts davon hat und in zwei Beobachtungen unverändert so steht, ist verloren.
3. Siehe Tabelle; die Quartalssummen werden aus den gespeicherten Berichten nachgerechnet (Fälle, Zeilen, Funde) und mit den Summen in Redis verglichen.
4. Verglichen wird mit dem Zustand am Ende der Störungen. Ein Fall von davor, der noch offen war, muss sich seitdem bewegt haben oder mit zurückgestelltem Auftrag auf simulierte Zeit warten (Befundrücklauf). Dazu muss mindestens ein danach angelegter Fall `abgeschlossen` oder `wartet_auf_freigabe` erreicht haben.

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
- Die Beruhigungszeit endet, sobald die Prüfungen 1, 2 und 4 bestehen. Was danach geschieht, sieht der Test nicht.
- Fälle aus der Zeit vor dem Test (Volume mit Altdaten) gehen in die Prüfungen ein; ihre Zahl steht unter „Fälle“.
