---
name: budget-knapp
ausloeser:
  - ops.alert:budget-drossel
  - ops.alert:budget-stopp
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - einspeisung_pausieren
standard_massnahme: einspeisung_pausieren
grenzen:
  abklingzeit_s: 600
  modellaufrufe_pro_stunde: 0
  pause_sekunden: 300
  pause_sekunden_max: 600
  mensch_immer: true
---
# Runbook: Budget knapp

## Auslöser

Der Kosten-Wächter meldet auf `stream:events` ein `ops.alert` mit `art: budget-drossel` (ab 80 % des
Tagesbudgets) oder `art: budget-stopp` (Tagesbudget ausgeschöpft, keine Modellaufrufe mehr bis zum
nächsten Tag). Gemeldet wird jeder Wechsel der Stufe einmal.

## Maßnahmen

- Standard: `einspeisung_pausieren` für 300 Sekunden. Neue Fälle würden nur den Rückstau vergrößern,
  solange Modellaufrufe gebremst oder gestoppt sind. Fälle, die schon laufen, bleiben unberührt und
  warten an ihrem Schritt.
- `mensch_informieren` allein, wenn eine Pause nichts bringt.
- `nichts_tun` ist erlaubt, aber kaum je richtig.

Für dieses Runbook wird das Modell nicht befragt (`modellaufrufe_pro_stunde: 0`): Ein Aufruf würde selbst
Budget kosten oder am Stopp scheitern. Es gilt immer die Standardmaßnahme.

## Grenzen

- Der Orchestrator hebt das Budget nicht an und setzt den Tageszähler nicht zurück. Dafür gibt es keine
  Maßnahme.
- Eine Pause dauert höchstens 600 Sekunden; der Kern begrenzt zusätzlich. Danach greift der gewöhnliche
  Rückstau-Schutz der Generatoren.
- Je Stufe (`budget-drossel`, `budget-stopp`) höchstens eine Entscheidung in 600 Sekunden.

## Wann ein Mensch informiert wird

Immer. Jede Entscheidung dieses Runbooks erzeugt einen Hinweis `orchestrator-hinweis` an den Betrieb: Ob
das Budget für den Tag reicht oder erhöht wird, entscheidet ein Mensch.
