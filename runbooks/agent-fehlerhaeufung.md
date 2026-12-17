---
name: agent-fehlerhaeufung
ausloeser:
  - ops.alert:agent-fehlerhaeufung
  - ops.alert:prozess-ausgefallen
  - ops.alert:neustart-gescheitert
  - step.timeout:ohne-behandler
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - fall_wiederholen
standard_massnahme: mensch_informieren
grenzen:
  abklingzeit_s: 300
  modellaufrufe_pro_stunde: 10
---
# Runbook: Gehäufte Fehler eines Agenten

## Auslöser

- `ops.alert` mit `art: agent-fehlerhaeufung` (Watchdog: ein Agent wurde im Fenster mehrfach neu
  gestartet), `art: prozess-ausgefallen` (Watchdog: der Prozess einer ganzen Gruppe antwortet nicht) oder
  `art: neustart-gescheitert` (Supervisor: ein Agent lässt sich nicht starten).
- `step.timeout` ohne Behandler: Die Frist eines Schritts ist abgelaufen und das Playbook nennt dafür
  nichts, oder der Behandler selbst antwortet nicht. Die Engine eskaliert den Fall dann an einen
  Menschen. Fristen, für die das Playbook einen Behandler vorsieht (zum Beispiel der Fristen-Wächter
  beim Befundrücklauf), sind kein Auslöser.

## Maßnahmen

- Standard: `mensch_informieren`. Ein Agent, der immer wieder ausfällt, oder ein Prozess, der nicht
  antwortet, braucht jemanden, der die Ursache ansieht.
- `fall_wiederholen` nur bei `step.timeout` mit Fallbezug: Der aktuelle Schritt des hängenden Falls wird
  einmal neu beauftragt (zusammen mit einem Hinweis an den Betrieb). Hängt er erneut, bleibt der Fall
  beim Menschen.
- `nichts_tun`, wenn der Fall inzwischen weitergelaufen oder beendet ist.

## Grenzen

- Der Orchestrator startet keine Agenten und keine Prozesse neu. Neustarts ordnet allein der Watchdog an,
  Prozesse startet Docker.
- Wiederholen: je Fall und Schritt höchstens einmal durch den Orchestrator; die Engine lässt insgesamt
  höchstens zwei Wiederholungen eines Schritts zu und eskaliert danach.
- Der Orchestrator bricht keinen Fall ab.
- Je Agent, Gruppe oder Fall höchstens eine Entscheidung in 300 Sekunden.
- Höchstens 10 Modellaufrufe je Stunde für dieses Runbook.

## Wann ein Mensch informiert wird

Bei jeder Meldung über einen Agenten oder Prozess (Standardmaßnahme). Bei einem hängenden Fall liegt der
Fall durch die Eskalation der Engine schon in der Freigabe-Queue. Auch wenn der Schritt wiederholt wird,
geht ein Hinweis hinaus: Der offene Eintrag in der Freigabe-Queue bleibt stehen, und der Mensch soll wissen,
dass der Fall wieder läuft. Der Orchestrator entscheidet diesen Eintrag nicht.
