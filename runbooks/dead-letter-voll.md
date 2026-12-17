---
name: dead-letter-voll
ausloeser:
  - step.dead_letter:schwelle
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - einspeisung_pausieren
standard_massnahme: mensch_informieren
grenzen:
  abklingzeit_s: 600
  modellaufrufe_pro_stunde: 4
  pause_sekunden: 120
  pause_sekunden_max: 600
  schwelle: 5
  fenster_s: 600
---
# Runbook: Dead Letter läuft voll

## Auslöser

Ein Agent meldet `step.dead_letter` (ein Auftrag ist nach allen Versuchen gescheitert), und in der Tabelle
`dead_letter` stehen damit mindestens 5 Einträge aus den letzten 600 Sekunden. Einzelne Dead Letter unter
der Schwelle sind kein Auslöser: Den betroffenen Fall behandelt die Engine nach Playbook (Behandler oder
Eskalation an einen Menschen).

## Maßnahmen

- Standard: `mensch_informieren`. Viele gescheiterte Aufträge in kurzer Zeit deuten auf einen Fehler im
  Netz, nicht in einem einzelnen Fall.
- `einspeisung_pausieren` (Standarddauer 120 Sekunden), damit nicht weitere Fälle in denselben Fehler
  laufen, zusammen mit einem Hinweis an den Betrieb.
- `nichts_tun`, wenn die Zahlen knapp an der Schwelle liegen und nicht weiter steigen.

## Grenzen

- Der Orchestrator stellt keine Dead Letter erneut zu, löscht keine und wiederholt keine Fälle aus diesem
  Runbook. Die Schwelle ist ein Zustand des Netzes, kein Fallbezug.
- Eine Pause dauert höchstens 600 Sekunden.
- Höchstens eine Entscheidung in 600 Sekunden; weitere Dead Letter in dieser Zeit werden gezählt und in
  der nächsten Entscheidung genannt.
- Höchstens 4 Modellaufrufe je Stunde für dieses Runbook.

## Wann ein Mensch informiert wird

Bei der Standardmaßnahme immer; bei einer Pause, wenn das Modell den Hinweis zusätzlich vorschlägt. Die
betroffenen Fälle selbst liegen nach Playbook ohnehin bei einem Menschen oder einem Behandler.
