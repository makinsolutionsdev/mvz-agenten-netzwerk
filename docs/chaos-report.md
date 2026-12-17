# Chaos-Test – Bericht

Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.

- **Gesamturteil: bestanden** (Rückgabewert 0)
- Befehl: `CHAOS_MINUTES=10 CHAOS_SEED=1797545989 CHAOS_SETTLE_S=180 make chaos` (im Container: `python -m src.chaos`; ein freier Dashboard-Port wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)
- Erzeugt: 2026-12-17T22:30:00+00:00 (UTC) · Beginn der Störungen: 2026-12-17T22:20:26+00:00
- Seed: `1797545989` (aus der Uhrzeit, nicht vorgegeben)
- Dauer der Störungen: 600.2 s (geplant 600 s), Beruhigungszeit 10.0 s von höchstens 180 s, Lauf gesamt 610.2 s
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
| faelle_gesamt | 148 |
| ohne_zustand | 0 |
| ohne_zustand_in_schonfrist | 0 |
| in_laeuft | 19 |
| mit_ergebnis | 0 |
| auftrag_im_stream | 2 |
| auftrag_zurueckgestellt | 17 |
| im_dead_letter | 0 |
| ohne_auftrag_beobachtet | 0 |
| verloren | 0 |

### 3. Kein Ergebnis doppelt: bestanden

| Zahl | Wert |
|---|---|
| schritt_ergebnisse | 1263 |
| doppelte_schritt_ergebnisse | 0 |
| offene_freigaben | 69 |
| faelle_mit_mehreren_offenen_freigaben | 0 |
| ueberweisungen_mit_versand | 17 |
| ueberweisungen_mit_mehrfachem_versand | 0 |
| nachricht_kennungen_in_mehreren_faellen | 0 |
| quartale | 1 |
| in_quartalssummen_gezaehlte_faelle | 45 |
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
| davon_bei_ende_offen | 20 |
| seitdem_bewegt | 3 |
| wartet_auf_simulierte_zeit | 17 |
| stehend_beobachtet | 0 |
| stehend | 0 |
| neue_faelle_nach_den_stoerungen | 4 |
| davon_regulaer_beendet | 1 |

## Zeitleiste

Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten gestiegen ist.

| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |
|---|---|---|---|---|
| 36.7 | 22:20:26 | kill | ueb-vollstaendigkeit | Gruppe ueberweisung, Zustand davor: bereit |
| 46.7 | 22:20:36 | neustart | ueb-vollstaendigkeit | 10.1 s nach dem kill |
| 188.2 | 22:22:58 | kill | brief-plausi | Gruppe arztbrief, Zustand davor: bereit |
| 190.7 | 22:23:00 | kill | brief-icd-vorschlag | Gruppe arztbrief, Zustand davor: bereit |
| 196.8 | 22:23:06 | neustart | brief-plausi | 8.6 s nach dem kill |
| 198.8 | 22:23:08 | neustart | brief-icd-vorschlag | 8.1 s nach dem kill |
| 260.0 | 22:24:09 | kill | krit-ueberweisung | Gruppe kritiker, Zustand davor: bereit |
| 266.5 | 22:24:16 | neustart | krit-ueberweisung | 6.6 s nach dem kill |
| 316.5 | 22:25:06 | kill | brief-medikation-abgleich | Gruppe arztbrief, Zustand davor: bereit |
| 324.1 | 22:25:14 | neustart | brief-medikation-abgleich | 7.6 s nach dem kill |
| 327.7 | 22:25:17 | 429-beginn | llm.call | für 120 s |
| 333.8 | 22:25:23 | einspeisepause | Generatoren | vom Orchestrator angeordnet, wirkt bis 22:26:23 |
| 411.8 | 22:26:41 | crash | arztbrief | Gruppenprozess hart beendet |
| 413.4 | 22:26:43 | prozess-zurueck | arztbrief | Lebenszeichen des Prozesses wieder frisch nach 1.6 s, größte Lücke 2.1 s (Schwelle 1.5 s) |
| 440.7 | 22:27:10 | kill | ueb-facharzt-matcher | Gruppe ueberweisung, Zustand davor: bereit |
| 447.7 | 22:27:17 | 429-ende | llm.call | geplantes Ende |
| 450.3 | 22:27:20 | neustart | ueb-facharzt-matcher | 9.6 s nach dem kill |
| 464.5 | 22:27:34 | kill | intake-router-fachrichtung | Gruppe eingang, Zustand davor: bereit |
| 470.5 | 22:27:40 | kill | eval-runner | Gruppe betrieb, Zustand davor: bereit |
| 473.1 | 22:27:42 | kill | ds-pii-scanner | Gruppe datenschutz, Zustand davor: bereit |
| 473.1 | 22:27:42 | neustart | intake-router-fachrichtung | 8.6 s nach dem kill |
| 479.2 | 22:27:49 | neustart | eval-runner | 8.6 s nach dem kill |
| 480.7 | 22:27:50 | kill | brief-entwurf | Gruppe arztbrief, Zustand davor: bereit |
| 481.2 | 22:27:51 | neustart | ds-pii-scanner | 8.1 s nach dem kill |
| 489.3 | 22:27:59 | neustart | brief-entwurf | 8.6 s nach dem kill |
| 600.2 | 22:29:50 | ende-der-stoerungen | – | 144 Fälle im Speicher |

## Einspeisepause des Orchestrators

Der Orchestrator darf die Einspeisung pausieren (`ops:orchestrator:einspeisung_pause_bis`). Der Test liest die Pause nur. Wirkt sie über das Ende der Störungen hinaus, zählt sie als erklärte Wartezeit: Prüfung 4 verlangt dann einen Fall, der nach dem Ende der Pause angelegt und regulär beendet wurde, und die Beruhigungszeit verlängert sich um die Restdauer der Pause (höchstens 600 s).

- Wirkte über das Ende der Störungen hinaus: nein · letztes gesehenes Ende: 2026-12-17T22:26:23+00:00 (UTC) · Beruhigungszeit verlängert um 0.0 s
- Entscheidungen des Orchestrators im Lauf: 1

Zeilen aus `orchestrator_decisions` mit `einspeisung_pausieren`:

| t (s) | Zeit (UTC) | Auslöser | Runbook | Pause (s) | bis (UTC) | Mensch informiert |
|---|---|---|---|---|---|---|
| 333.7 | 22:25:23 | ops.alert:rate-backoff | api-stoerung | 60 | 22:26:23 | nein |

## Betrieb während des Tests (kein Bestehenskriterium)

| Zahl | Wert |
|---|---|
| dead_letter | 0 |
| eskalationen | 4 |
| neustarts_ereignis_agent_restarted | 9 |
| neustarts_vom_watchdog_angeordnet | 10 |
| kills_gesendet | 10 |
| kills_mit_beobachtetem_neustart | 10 |
| neustart_nach_kill_s_min | 6.6 |
| neustart_nach_kill_s_max | 10.1 |
| treffer_429_in_rl_hits | 32 |
| rl_hits_ist_auf_200_begrenzt | True |
| modellaufrufe_nach_status | abgebrochen: 1, gedrosselt: 82, ok: 1171 |
| ereignisse | agent.restarted: 9, agent.stale: 9, case.completed: 38, case.created: 106, case.escalated: 2, case.review_pending: 47, case.rueckfrage: 6, ops.alert: 12, ops.alert:rate-backoff: 12, orchestrator.decision: 1, step.completed: 898, step.dispatched: 912 |
| crash | gruppe: arztbrief, befehl_abgeholt_nach_s: 0.0, ausfall_beobachtet: True, groesste_luecke_proc_lebenszeichen_s: 2.1, schwelle_s: 1.5, zurueck_nach_s: 1.6 |
| hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s | 1.0 |

## Fälle

| Zahl | Wert |
|---|---|
| vor_dem_test_vorhanden | 3 |
| im_test_angelegt | 145 |
| davon_waehrend_der_stoerungen | 141 |
| gemessene_einspeisung_je_stunde_waehrend_der_stoerungen | 846 |
| im_test_angelegt_nach_typ | abrechnung: 46, arztbrief: 24, termin: 51, ueberweisung: 24 |
| im_test_angelegt_nach_status_am_ende | abgeschlossen: 51, eskaliert: 4, laeuft: 18, wartet_auf_freigabe: 64, wartet_auf_rueckfrage: 8 |

## Was die Prüfungen genau fragen

1. Jedes Replikat jedes Agenten der Registry hat ein Lebenszeichen, das höchstens `grenze_lebenszeichen_s` alt ist, meldet nicht `gestoppt` und steht in `agent_status` nicht als `ausgefallen`.
2. Jeder Fall hat einen Zustand (Schonfrist 45 s nach der Anlage; die Engine holt Fälle ohne Zustand nach 30 s nach). Jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein gespeichertes Ergebnis, einen Auftrag im Stream des Agenten (auch unbestätigt), einen zurückgestellten Auftrag in `bus:delayed` oder einen Dead-Letter-Eintrag. Wer nichts davon hat und in zwei Beobachtungen unverändert so steht, ist verloren.
3. Siehe Tabelle; die Quartalssummen werden aus den gespeicherten Berichten nachgerechnet (Fälle, Zeilen, Funde) und mit den Summen in Redis verglichen.
4. Verglichen wird mit dem Zustand am Ende der Störungen. Ein Fall von davor, der noch offen war, muss sich seitdem bewegt haben oder mit zurückgestelltem Auftrag auf simulierte Zeit warten (Befundrücklauf). Dazu muss mindestens ein danach angelegter Fall `abgeschlossen` oder `wartet_auf_freigabe` erreicht haben. Wirkte eine Einspeisepause des Orchestrators über das Ende der Störungen hinaus, muss dieser Fall nach dem Ende der Pause angelegt sein.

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
- Eine Einspeisepause des Orchestrators wird beobachtet, nicht geprüft: Ob sie angemessen war, beurteilt der Test nicht. Er sieht die Pause nur in seinen Beobachtungsabständen (höchstens 5 s); eine kürzere Pause dazwischen steht nur über `orchestrator_decisions` im Bericht.
- Fälle aus der Zeit vor dem Test (Volume mit Altdaten) gehen in die Prüfungen ein; ihre Zahl steht unter „Fälle“.
