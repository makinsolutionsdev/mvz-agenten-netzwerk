# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: bestanden** (Rückgabewert 0)
- Befehl: `CHAOS_MINUTES=10 CHAOS_SEED=1797541197 CHAOS_SETTLE_S=180 make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Erzeugt: 2026-12-17T21:10:07+00:00 (UTC) · Beginn der Störungen: 2026-12-17T21:00:39+00:00
- Seed: `1797541197` (aus der Uhrzeit, nicht vorgegeben)
- Dauer der Störungen: 600.3 s (geplant 600 s), Beruhigungszeit 10.0 s von höchstens 180 s, Lauf gesamt 610.3 s
- Modus: mock · Vorbedingung: 15 Modellaufrufe im Fenster, alle im Mock; 40 Agenten laufen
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
| davon_stubs | 8 |
| grenze_lebenszeichen_s | 8.0 |

### 2. Keine Nachricht verloren: bestanden

| Zahl | Wert |
|---|---|
| faelle_gesamt | 146 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 18 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 1 |
| auftrag_zurueckgestellt | 17 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 0 |
| verloren | 0 |

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 1285 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 73 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 17 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 49 |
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
| davon_bei_ende_offen | 21 |
| seitdem_bewegt | 4 |
| wartet_auf_simulierte_zeit | 17 |
| stehend_beobachtet | 0 |
| stehend | 0 |
| neue_faelle_nach_den_stoerungen | 3 |
| davon_regulaer_beendet | 1 |

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 42.1 | 21:00:39 | kill | krit-eingang | Gruppe kritiker, Zustand davor: bereit |
| 43.6 | 21:00:40 | kill | abr-ebm-pruefer | Gruppe abrechnung, Zustand davor: bereit |
| 50.2 | 21:00:47 | neustart | krit-eingang | 8.0 s nach dem kill |
| 52.2 | 21:00:49 | neustart | abr-ebm-pruefer | 8.5 s nach dem kill |
| 123.4 | 21:02:00 | kill | ueb-facharzt-matcher | Gruppe ueberweisung, Zustand davor: bereit |
| 132.5 | 21:02:09 | neustart | ueb-facharzt-matcher | 9.0 s nach dem kill |
| 258.9 | 21:04:15 | kill | brief-icd-vorschlag | Gruppe arztbrief, Zustand davor: bereit |
| 267.4 | 21:04:24 | neustart | brief-icd-vorschlag | 8.5 s nach dem kill |
| 286.0 | 21:04:43 | kill | ds-policy-pruefer | Gruppe datenschutz, Zustand davor: bereit |
| 296.0 | 21:04:53 | neustart | ds-policy-pruefer | 10.0 s nach dem kill |
| 313.6 | 21:05:10 | kill | brief-freigabe-queue | Gruppe arztbrief, Zustand davor: bereit |
| 317.1 | 21:05:14 | 429-beginn | llm.call | für 120 s |
| 322.6 | 21:05:19 | neustart | brief-freigabe-queue | 9.0 s nach dem kill |
| 326.1 | 21:05:23 | kill | brief-entwurf | Gruppe arztbrief, Zustand davor: bereit |
| 335.1 | 21:05:32 | neustart | brief-entwurf | 9.0 s nach dem kill |
| 378.3 | 21:06:15 | kill | abr-doppelabrechnung | Gruppe abrechnung, Zustand davor: bereit |
| 385.8 | 21:06:22 | neustart | abr-doppelabrechnung | 7.5 s nach dem kill |
| 437.1 | 21:07:14 | 429-ende | llm.call | geplantes Ende |
| 466.6 | 21:07:43 | kill | ueb-versand-kim-mock | Gruppe ueberweisung, Zustand davor: bereit |
| 475.6 | 21:07:52 | neustart | ueb-versand-kim-mock | 9.0 s nach dem kill |
| 497.7 | 21:08:14 | crash | abrechnung | Gruppenprozess hart beendet |
| 499.3 | 21:08:16 | prozess-zurueck | abrechnung | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 2.0 s (Schwelle 1.5 s) |
| 548.1 | 21:09:05 | kill | abr-ausschluesse | Gruppe abrechnung, Zustand davor: bereit |
| 555.1 | 21:09:12 | neustart | abr-ausschluesse | 7.0 s nach dem kill |
| 600.3 | 21:09:57 | ende-der-stoerungen | – | 143 Fälle im Speicher |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 4 |
| neustarts_ereignis_agent_restarted | 8 |
| neustarts_vom_watchdog_angeordnet | 10 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 10 |
| neustart_nach_kill_s_min | 7.0 |
| neustart_nach_kill_s_max | 10.0 |
| treffer_429_in_rl_hits | 24 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | gedrosselt: 136, ok: 1184 |
| ereignisse | agent.restarted: 8, agent.stale: 8, case.completed: 33, case.created: 101, case.escalated: 2, case.review_pending: 50, case.rueckfrage: 6, ops.alert: 24, ops.alert:rate-backoff: 24, step.completed: 912, step.dispatched: 922 |
| crash | gruppe: abrechnung, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 2.0, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 3 |
| im_test_angelegt | 143 |
| davon_waehrend_der_stoerungen | 140 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 840 |
| im_test_angelegt_nach_typ | abrechnung: 49, arztbrief: 24, termin: 46, ueberweisung: 24 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 46, eskaliert: 4, laeuft: 17, wartet_auf_freigabe: 68, wartet_auf_rueckfrage: 8 |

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
