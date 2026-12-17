---
name: fall-ohne-playbook
ausloeser:
  - case.no_playbook
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - fall_eskalieren
standard_massnahme: fall_eskalieren
grenzen:
  abklingzeit_s: 3600
  modellaufrufe_pro_stunde: 5
  karenz_s: 2
---
# Runbook: Fall ohne Playbook

## Auslöser

Die Engine meldet `case.no_playbook`: Für den Falltyp greift kein Playbook. Der Fall steht im Zustand
`ohne_playbook` und liegt bei niemandem.

## Maßnahmen

- Standard: `fall_eskalieren`. Der Fall kommt in die Freigabe-Queue eines Menschen. Dort kann er
  abgelehnt (abgebrochen) oder, nachdem ein passendes Playbook ergänzt wurde, freigegeben und neu
  gestartet werden.
- `mensch_informieren`, wenn der Fall schon bei einem Menschen liegt.
- `nichts_tun`, wenn der Fall inzwischen beendet ist.

## Grenzen

- Der Orchestrator wählt kein Playbook, ordnet den Fall keinem Falltyp zu und bearbeitet ihn nicht selbst.
- Er bricht den Fall nicht ab.
- Eskaliert wird nur, wenn der Fall nicht schon bei einem Menschen liegt und nicht beendet ist.
- Karenzzeit: Der Orchestrator entscheidet frühestens 2 Sekunden, nachdem er das Ereignis gesehen hat,
  und prüft dann den Zustand des Falls erneut.
- Je Fall höchstens eine Entscheidung in 3600 Sekunden.
- Höchstens 5 Modellaufrufe je Stunde für dieses Runbook; darüber gilt ohne Modell die Standardmaßnahme.

## Wann ein Mensch informiert wird

Immer: Die Eskalation legt den Fall einem Menschen vor. Ist sie nicht ausführbar, geht stattdessen ein
Hinweis an den Betrieb.
