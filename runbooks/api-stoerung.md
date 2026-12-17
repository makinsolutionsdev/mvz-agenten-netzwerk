---
name: api-stoerung
ausloeser:
  - ops.alert:rate-backoff
  - cb:offen
erlaubte_massnahmen:
  - nichts_tun
  - mensch_informieren
  - einspeisung_pausieren
standard_massnahme: einspeisung_pausieren
grenzen:
  abklingzeit_s: 120
  modellaufrufe_pro_stunde: 6
  pause_sekunden: 60
  pause_sekunden_max: 300
---
# Runbook: Störung der Modell-Schnittstelle

## Auslöser

- Der Rate-Limiter meldet ein `ops.alert` mit `art: rate-backoff`: Die Schnittstelle hat mit 429 oder 529
  geantwortet, die Aufrufrate wurde gesenkt und ein Backoff-Fenster läuft.
- Ein Circuit Breaker ist offen (`cb:<modell>:open_until` liegt in der Zukunft): Für dieses Modell sind
  mehrere Aufrufe in Folge gescheitert. Das ist kein Ereignis auf dem Stream; der Orchestrator liest die
  Schlüssel im Takt.

## Maßnahmen

- Standard: `einspeisung_pausieren` für 60 Sekunden. Laufende Fälle warten an ihrem Schritt, ohne
  Versuche zu verbrauchen; neue Fälle kämen nur dazu.
- `mensch_informieren`, wenn ein Breaker offen ist: Das deutet auf einen Ausfall oder einen
  Konfigurationsfehler (Key, Modell-ID) hin, den nur ein Mensch beheben kann.
- `nichts_tun`, wenn die Zahlen zeigen, dass die Störung schon vorbei ist.

Während einer Störung ist meist auch das Modell des Orchestrators nicht erreichbar. Dann gilt sofort die
Standardmaßnahme.

## Grenzen

- Der Orchestrator hebt die Aufrufrate nicht an, schließt keinen Breaker und verkürzt kein
  Backoff-Fenster. Das regeln Rate-Limiter und Kern.
- Eine Pause dauert höchstens 300 Sekunden.
- Je Auslöser-Art (und je Modell beim Breaker) höchstens eine Entscheidung in 120 Sekunden; weitere
  Meldungen in dieser Zeit werden gezählt.
- Höchstens 6 Modellaufrufe je Stunde für dieses Runbook.

## Wann ein Mensch informiert wird

Wenn die Maßnahme `mensch_informieren` ist oder das Modell bei offenem Breaker zusätzlich einen Hinweis
vorschlägt. Kurze Rate-Limits ohne offenen Breaker brauchen keinen Menschen.
