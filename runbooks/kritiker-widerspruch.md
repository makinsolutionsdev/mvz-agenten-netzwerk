---
name: kritiker-widerspruch
ausloeser:
  - "case.escalated:on_reject:krit-*"
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
standard_massnahme: mensch_informieren
grenzen:
  abklingzeit_s: 3600
  modellaufrufe_pro_stunde: 10
---
# Runbook: Widerspruch eines Kritikers

## Auslöser

Die Engine meldet `case.escalated` mit `data.anlass: on_reject`, und der ablehnende Agent ist ein Kritiker
(`data.agent` beginnt mit `krit-`). Der Kritiker hat im Ergebnis eines Fachagenten mindestens einen Befund
gefunden; das Playbook hat den Fall deshalb an einen Menschen eskaliert. Ablehnungen anderer Agenten
(zum Beispiel des Datenschutz-Prüfers) und Eskalationen nach `on_fail` sind kein Auslöser.

## Maßnahmen

- Standard: `mensch_informieren`. Der Fall liegt bereits in der Freigabe-Queue; der Hinweis macht den
  Widerspruch zusätzlich im Betrieb sichtbar, damit gehäufte Ablehnungen desselben Kritikers auffallen.
- `nichts_tun`, wenn der Hinweis keinen Wert hat.

## Grenzen

- Der Orchestrator wiederholt keinen abgelehnten Kritiker-Schritt und lässt den Fall nicht weiterlaufen:
  Eine Wiederholung könnte eine Ablehnung ohne Menschen aufheben. `fall_wiederholen` ist hier nicht
  erlaubt.
- Er erteilt keine Freigabe, ändert kein Ergebnis und bewertet den Befund nicht fachlich. Er bekommt den
  Befund auch nicht zu sehen, nur Kritiker, Schritt und Playbook.
- `fall_eskalieren` ist nicht erlaubt: Der Fall liegt schon bei einem Menschen.
- Je Fall höchstens eine Entscheidung in 3600 Sekunden.
- Höchstens 10 Modellaufrufe je Stunde für dieses Runbook.

## Wann ein Mensch informiert wird

Bei der Standardmaßnahme immer. Über den Fall selbst entscheidet in jedem Fall der Mensch in der
Freigabe-Queue.
