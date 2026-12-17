---
name: rueckstau
ausloeser:
  - ops.alert:backpressure-an
  - ops.alert:events-stau
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - einspeisung_pausieren
standard_massnahme: einspeisung_pausieren
grenzen:
  abklingzeit_s: 120
  modellaufrufe_pro_stunde: 6
  pause_sekunden: 30
  pause_sekunden_max: 300
---
# Runbook: Rückstau

## Auslöser

- Der Watchdog meldet ein `ops.alert` mit `art: backpressure-an`: Der größte Rückstau eines Agenten oder
  der Engine hat die Schwelle erreicht (`max_backlog`, `schwelle`, `engster_agent`).
- Der Audit-Logger meldet `art: events-stau`: `stream:events` wächst, weil eine Lesergruppe nicht
  nachkommt (`gruppe`, `laenge`).

## Maßnahmen

- Standard: `einspeisung_pausieren` für 30 Sekunden. Die Generatoren speisen bei Rückstau ohnehin nicht
  ein; die Pause hält die Einspeisung noch kurz an, nachdem der Rückstau unter die Schwelle gefallen ist,
  damit er sich nicht sofort wieder aufbaut.
- `mensch_informieren` bei `events-stau`: Eine Lesergruppe, die nicht nachkommt, löst sich nicht durch
  Warten.
- `nichts_tun`, wenn der Rückstau knapp an der Schwelle liegt.

## Grenzen

- Der Orchestrator löscht keine Aufträge, startet keine Agenten neu und ändert keine Replikate.
- Eine Pause dauert höchstens 300 Sekunden.
- Je Auslöser-Art höchstens eine Entscheidung in 120 Sekunden.
- Höchstens 6 Modellaufrufe je Stunde für dieses Runbook.

## Wann ein Mensch informiert wird

Bei `events-stau` und wenn die Maßnahme `mensch_informieren` ist. Ein kurzer Rückstau, der sich durch die
Pause auflöst, braucht keinen Menschen; hält er an, meldet ihn der Watchdog erneut.
