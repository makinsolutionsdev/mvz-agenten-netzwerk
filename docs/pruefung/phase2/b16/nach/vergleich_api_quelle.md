| Wert | API | Quelle | Ergebnis |
|---|---|---|---|
| Fälle gesamt (overview.cases.gesamt ↔ COUNT cases) | 501 | 501 | gleich |
| Fälle je Status (overview.cases.je_status ↔ case_state GROUP BY status) | {"abgeschlossen": 84, "ohne_playbook": 417} | {"abgeschlossen": 84, "ohne_playbook": 417} | gleich |
| Fälle ohne Zustand (overview.cases.ohne_zustand ↔ cases ohne case_state) | 0 | 0 | gleich |
| Fälle je Playbook und Status (/api/cases/summary ↔ GROUP BY playbook, status) | [{"playbook": "", "status": "ohne_playbook", "n": 417}, {"playbook": "ueberweisung_stan… | [{"playbook": "", "status": "ohne_playbook", "n": 417}, {"playbook": "ueberweisung_stan… | gleich |
| Fälle vom Typ abrechnung (X-Total-Count ↔ COUNT) | 167 | 167 | gleich |
| Fälle vom Typ arztbrief (X-Total-Count ↔ COUNT) | 83 | 83 | gleich |
| Fälle vom Typ termin (X-Total-Count ↔ COUNT) | 167 | 167 | gleich |
| Fälle vom Typ ueberweisung (X-Total-Count ↔ COUNT) | 84 | 84 | gleich |
| Fälle im Status abgeschlossen (X-Total-Count ↔ COUNT) | 84 | 84 | gleich |
| Fälle im Status ohne_playbook (X-Total-Count ↔ COUNT) | 417 | 417 | gleich |
| Dead Letter (overview.dlq ↔ COUNT dead_letter) | 0 | 0 | gleich |
| Offene Freigaben (overview.offene_freigaben ↔ human_review offen) | 0 | 0 | gleich |
| Tagesbudget (overview.kosten.spent_usd ↔ Redis budget:spent:<Tag>) | 0.1371964 | 0.1371964 | gleich |
| Tagesbudget (costs.spent_usd ↔ Redis) | 0.1371964 | 0.1371964 | gleich |
| Kosten gesamt (Summe costs.je_agent.cost_usd ↔ SUM llm_calls.cost_usd) | 0.1371964 | 0.1371964 | gleich |
| Aufrufe gesamt (Summe costs.je_agent.calls ↔ COUNT llm_calls) | 1005 | 1005 | gleich |
| Kosten je Agent, 9 Agenten (calls, cost, input, output) | {"krit-ueberweisung": [84, 0.062944, 22652, 1764], "gen-ueberweisung-diktat": [167, 0.0… | {"gen-abrechnung": [167, 0.0186062, 100842, 17044], "gen-termin": [167, 0.0159589, 9224… | gleich |
| Aufrufe je Modell | {"mock-worker": [921, 0.0742524], "mock-critic": [84, 0.062944]} | {"mock-critic": [84, 0.062944], "mock-worker": [921, 0.0742524]} | gleich |
| Aufrufe je Status | {"ok": 1005} | {"ok": 1005} | gleich |
| Agenten mit Lebenszeichen (overview.agents.aktiv ↔ hb:<agent>:* höchstens 8 s alt (stale_after_s)) | 37 | 37 | gleich |
| davon Stub (overview.agents.stub ↔ hb mit stub) | 33 | 33 | gleich |
| Neustarts (Summe /api/agents.restarts ↔ Summe hb.restarts) | 1 | 1 | gleich |
| Prozesse aktiv (overview.prozesse.aktiv ↔ hb:proc:* höchstens 8 s alt) | 7 | 7 | gleich |
| Engine aktiv (overview.engine.aktiv ↔ hb:engine vorhanden und jung) | true | true | gleich |
| Ereignisstrom (queues.events_length ↔ XLEN stream:events) | 2000 | 2000 | gleich |
| Zurückgestellt (queues.delayed ↔ ZCARD bus:delayed) | 0 | 0 | gleich |
| Rückstau gesamt (Summe queues.agents.backlog ↔ Summe pending+lag) | 0 | 0 | gleich |
| Meldungen (X-Total-Count /api/alerts ↔ audit mit den drei Aktionen) | 2 | 2 | gleich |
| Fallspur UEB-000167 (steps, llm_calls, audit) | [8, 7, 18] | [8, 7, 18] | gleich |

29 Vergleiche, Abweichungen: 0
