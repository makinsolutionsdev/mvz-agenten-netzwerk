# NP16 – Auszüge aus der Oberfläche (DOM), 2026-12-17

Weg: eingebauter Browser (Chromium-basiert) gegen `http://127.0.0.1:8082/`. Texte sind mit
`document.querySelector('main').innerText` bzw. gezielten Abfragen ausgelesen, Zeilenumbrüche als ` / `.
Uhrzeiten sind Ortszeit (UTC+1), sofern nicht anders vermerkt. Bildschirmfotos liegen in `bilder/`.

## 1. Leerer Zustand (nur `redis` und `dashboard` gestartet, keine Datenbankdatei) – Bild 01

```
✕ / Störung / Engine: noch nie ein Lebenszeichen /
Prozess ohne Lebenszeichen: Fallstrom, Eingang, Überweisung, Arztbrief, Abrechnung, Kritiker, Betrieb, Datenschutz /
40 Agent(en) ausgefallen oder ohne Lebenszeichen
AGENTEN AKTIV (MIT STUBS) 0/ 40 · ENGINE ▲ kein Lebenszeichen · PROZESSE DER GRUPPEN 0/ 8 · FÄLLE GESAMT 0 · ohne Zustand: 0
FÄLLE JE ZUSTAND 0 gesamt – „Noch keine Fälle im Netz.“
LETZTE MELDUNGEN 0 in den letzten 10 min – „Noch keine Meldungen (Betriebsmeldungen, Neustarts, ausbleibende Lebenszeichen).“
```
Konsole: keine Meldungen. `/data` im Container blieb leer (die API legt keine Datenbank an).

## 2. B16-11: frische Fälle, laufendes Netz – Bild 02

Ansicht Fälle, 20 s lang alle 250 ms alle `<time>`-Elemente geprüft (80 Proben), während neue Fälle eintrafen:
`{"proben": 80, "zukunft": 0, "ersteZeile": "TRM-000219 termin – ? ohne Playbook – Falltyp termin vor 9 s (sim) gerade eben"}`.
Kein Text der Form „in … s“.

## 3. B16-6: nach `kill` von ueb-parser (16:25:21), 44 s später – Bild 03

```
▲ / Auffällig / 2 Warn- oder Ausfallmeldung(en) in den letzten 10 min
AUFFÄLLIGE AGENTEN 0 von 40 – „Kein Agent ist auffällig …“
LETZTE MELDUNGEN 2 in den letzten 10 min · alle anzeigen
↻ Neustart supervisor typ: agent.restarted · agent: supervisor · betrifft: ueb-parser vor 44 s
▲ kein Lebenszeichen watchdog typ: agent.stale · agent: watchdog · betrifft: ueb-parser vor 44 s
```
15 Minuten später (Bild 06): `✓ / Keine Auffälligkeiten / … keine Meldung in den letzten 10 min.`, die beiden
Meldungen stehen weiter unter „Letzte Meldungen“ („vor 15 min“) und in der Ansicht Meldungen.

## 4. B16-4: Engine gestoppt (16:26:31), abgelesen 16:26:56 – Bild 04

```
✕ / Störung / Engine: kein Lebenszeichen seit 23 s / 23 Fall/Fälle ohne Zustand (von der Engine noch nicht übernommen) /
2 Warn- oder Ausfallmeldung(en) in den letzten 10 min
ENGINE ▲ kein Lebenszeichen · kein Lebenszeichen seit 23 s · PROZESSE DER GRUPPEN 8/ 8 alle aktiv · FÄLLE GESAMT 249 · ohne Zustand: 23
```
Fallstrom gestoppt (Bild 05): `✕ / Störung / Prozess ohne Lebenszeichen: Fallstrom / 3 Agent(en) ausgefallen oder ohne Lebenszeichen`,
Kachel `PROZESSE DER GRUPPEN 7/ 8 ohne Lebenszeichen: Fallstrom`.

## 5. B16-5: Redis gestoppt, Aufzeichnung im Browser (alle 200 ms Chip und Befundzeile, nur Änderungen; Zeiten UTC)

```
15:29:37.493 live (SSE) || ▲ / Auffällig / 2 Warn- oder Ausfallmeldung(en) in den letzten 10 min
15:29:50.096 verbunden, Datenquelle gestört || ✕ / Störung / API kann ihre Datenquelle nicht lesen (Redis nicht lesbar (ConnectionError)) – Stand kann veraltet sein / Teilbereich nicht lesbar: Datenquelle (R…
15:30:24.387 live (SSE) || ✕ / Störung / Engine: kein Lebenszeichen seit 36 s / Prozess ohne Lebenszeichen: Fallstrom, Eingang, Überweisung, Arztbrief, Abrechnung, Kritiker, Betrieb, Date…
```
`docker compose stop redis` begann um 16:29:48 Ortszeit (= 15:29:48 UTC), die API antwortete ab 16:29:49 mit 503
(`b16-5_redis_stop_api.txt`). Die Oberfläche zeigte die Störung um 15:29:50,1 UTC, also rund 1 bis 2 s nach dem ersten 503.
`docker compose start redis` um 16:30:23, Chip wieder „live (SSE)“ um 15:30:24,4 UTC ohne Neuladen. Die danach gezeigte
Störung (Engine und alle Prozesse ohne Lebenszeichen) war echt: Alle neun Prozesse hatten sich nach dem Redis-Ausfall
beendet und wurden von Docker neu gestartet (`docker compose ps`: „Up 25 seconds“ um 16:31:10). Um 15:31:15 UTC:
`▲ / Auffällig / 2 Warn- oder Ausfallmeldung(en) … / 40/ 40 / ENGINE ● aktiv`.

## 6. Zahlen der Anzeige bei gestopptem Fallstrom (501 Fälle), zum Vergleich mit `vergleich_api_quelle.md`

```
Übersicht: 37/ 40 · davon Stub 33 · 3 nicht aktiv · PROZESSE 7/ 8 · FÄLLE GESAMT 501 · ohne Zustand: 0 · DEAD LETTER 0 ·
           OFFENE FREIGABEN 0 · TAGESBUDGET 0,1372 $ von 5,00 $ · 2,7 % · normal · ohne Playbook 417 · abgeschlossen 84
Fälle:     Pivot „(ohne Playbook) 417 · 417 / ueberweisung_standard · 84 84 / Summe 417 84 501“; „Angezeigt: die neuesten 50 von 501.“
Kosten:    krit-ueberweisung 84 22.652 1.764 0 0,0629 $ · gen-ueberweisung-diktat 167 135.683 20.514 0 0,0238 $ ·
           gen-abrechnung 167 100.842 17.044 0 0,0186 $ · gen-termin 167 92.244 13.469 0 0,016 $ ·
           mock-worker 921 0,0743 $ · mock-critic 84 0,0629 $ · ok 1.005
Queues:    EREIGNISSTROM 2.000 · ZURÜCKGESTELLT 0 · GRÖSSTER RÜCKSTAU 0
Agenten:   40 Agenten · bereit 37 · kein Lebenszeichen 3 · Stub 33 · ueb-parser: Neustarts 1, Bearbeitet 13
Fallspur:  UEB-000167: SCHRITTE 8 abgeschlossen (API und SQL: 8 Schritte, 7 Aufrufe, 18 Audit-Einträge)
           TRM-000167 (ohne Playbook): SCHRITTE 0 – „Noch kein Schritt abgeschlossen.“, MODELLAUFRUFE 1, AUDIT 2, keine Freigabe
```

## 7. XSS-Proben auf der befüllten Wegwerf-Instanz (`befuellt_gross.py`, 100 000 und 1 000 000 Fälle) – Bilder 07 bis 11

In jeder Ansicht abgefragt: `window.__xss` und
`document.querySelectorAll('main script, main img, main svg, main iframe, main [onerror], main [onload]').length`.

| Ansicht | `window.__xss` | eingeschleuste Elemente | Beobachtung |
|---|---|---|---|
| Übersicht | nicht gesetzt | 0 | Meldungen mit `<script>…` im Akteur, im Schlüssel und im Wert erscheinen als Text |
| Meldungen | nicht gesetzt | 0 | 8 Einträge; `data` als Liste oder `null` → Inhalt „–“ |
| Fälle | nicht gesetzt | 0 | Kennung `javascript:window.__xss=5` wird zu `href="#/spur/javascript%3Awindow.__xss%3D5"`; alle Verweise beginnen mit `#/` |
| Fälle mit Filter aus der Adresse (`status="><img …>`, `playbook=<script>`) | nicht gesetzt | 0 | „Kein Fall passt zu diesem Filter.“ |
| Fallspur des Falls mit Kennung `"><img src=x onerror=…>` | nicht gesetzt | 0 | 3 Freigabe-Einträge, „neuester zuerst“; Frist in der Vergangenheit als „vor 6 h (sim)“ |
| Dead Letter | nicht gesetzt | 0 | „Angezeigt: die neuesten 50 von 700.“ |
| Freigaben | nicht gesetzt | 0 | „9 Einträge, alle angezeigt.“ |
| Entscheidungen | nicht gesetzt | 0 | `actions` als Text, auch wenn kein JSON |
| Agenten | nicht gesetzt | 0 | unbekannter Status `"><img …>` als eigener neutraler Zähler |

Konsole: keine CSP-Meldung, keine Skriptfehler (nur Netzfehler aus den Störfällen davor).

1 000 000 Fälle (Bild 11): Übersicht „FÄLLE GESAMT 1.000.003“, „1.000 Fall/Fälle ohne Zustand“; Fälle mit Filter
`ohne_playbook`: „Angezeigt: die neuesten 50 von 832.669.“; im Browser gemessen (`fetch`, je ein Abruf):
`/api/overview` 210 ms, `/api/alerts?limit=50` 588 ms, `/api/cases?limit=50` 169 ms,
`/api/cases?limit=500&status=ohne_playbook` 960 ms, `/api/costs` 673 ms.

## 8. Meldungstabelle mit langer `data.art` (NP16-4) – Bild 07

Fenster 1440 px: `{"tabelle": 1436, "rahmen": 1212, "spalten": ["Zeit:38", "Art:877", "Quelle:126", "Agent:244", "Inhalt:150"]}`.
Die Spalte „Art“ wird 877 px breit (das Kennzeichen bricht nicht um), „Zeit“ schrumpft auf 38 px („vor / 2 / min“
untereinander), „Inhalt“ liegt außerhalb des sichtbaren Bereichs und ist nur durch Verschieben erreichbar.

## 9. B16-5 wiederholt (drei weitere Redis-Ausfälle) und Gruppe `eingang` gestoppt

Aufzeichnung im Browser (Chip, Kacheln, Befundzeile bei jeder Änderung; daneben eigener Abruf von `/api/overview`
je Sekunde und eine eigene `EventSource`). Ortszeit.

Lauf 3 (`docker compose stop redis` 16:59:00, `start` 16:59:30):
```
API    16:59:00.355 HTTP 503 · 16:59:31.353 aktiv=16 proz=0 · 16:59:57.356 aktiv=40 proz=4 · 16:59:58.356 aktiv=40 proz=8
SSE    16:59:01.356 fehler {"fehler": "Redis nicht lesbar (ConnectionError)"} · 16:59:31.367 update · 16:59:59.390 update aktiv=40 proz=8
Seite  16:59:01.102 „verbunden, Datenquelle gestört“ + „Störung: API kann ihre Datenquelle nicht lesen (Redis nicht lesbar (ConnectionError))“
       16:59:31.104 „live (SSE)“, Störung: Engine kein Lebenszeichen seit 31 s, Prozesse ohne Lebenszeichen
       16:59:59.103 „Keine Auffälligkeiten“, 40/40, 8/8
```
Die Seite zeigte den Ausfall 0,7 s nach dem ersten 503 und folgte der API bei der Erholung mit höchstens 2 s Abstand.

Lauf 2 (stop 16:55:27, start 16:55:57): Seite 16:55:29.022 „Datenquelle gestört“ (erstes 503 der API 16:55:28),
16:56:03.378 wieder „live (SSE)“ (API 200 ab 16:55:58). Lauf 4 (stop 17:01:10, start 17:01:45): Seite 17:01:11.1
„Datenquelle gestört“, 17:01:47.2 „live (SSE)“. In den Läufen 2 und 4 lief der Zeitgeber der Aufzeichnung gedrosselt
(211 statt rund 500 bzw. 181 statt rund 470 Durchläufe, das Browserfenster war zeitweise im Hintergrund); die Zeiten
der Erholung aus diesen beiden Läufen sind deshalb nicht belastbar und werden nicht gewertet.

Gruppe `eingang` gestoppt (16:57:24 bis 16:57:27), gestartet 16:57:47:
```
API    16:57:34 proz=7 · 16:57:35 aktiv=37 · 16:57:48 aktiv=40 · 16:57:49 proz=8
Seite  16:57:27.2 „1 Agent(en) gestoppt“ · 16:57:29.2 „3 Agent(en) gestoppt“ (weiter „Keine Auffälligkeiten“)
       16:57:35.2 „Störung: Prozess ohne Lebenszeichen: Eingang“, 7/8 · 16:57:37.2 „3 Agent(en) ausgefallen oder ohne Lebenszeichen“
       16:57:51.2 „Keine Auffälligkeiten“, 40/40, 8/8
```
Ein sauber gestoppter Prozess gilt 8 s lang als „gestoppt“ (Hinweis), danach als Störung „ohne Lebenszeichen“.
