# Nachprüfung der Nacharbeit zu B09 (Strang Betrieb und Kern)

- Prüfer: NP-Betrieb (unabhängig; kein Produktivcode, keine Tests unter `tests/`, keine Datei von B09 geändert)
- Stand: Commit `abd4756`, Branch `worktree-agent-a8bf656e4d2956da5` · Datum: 2026-12-17
- Gegenstand: Behebungen zu B09-1 bis B09-18 in `src/core/{llm,limits,runner,bus,agent}.py` (Lead, `a676086`),
  `src/agents/betrieb/{kosten_waechter,rate_limiter}.py` (B07), `src/agents/betrieb/{watchdog,audit_logger}.py` (B08)
- Eigene Tests und Mutationen: `docs/pruefung/phase2/b09/nach/` (laufen in einer Kopie im Container)

## Gesamturteil

**Zustimmung mit Auflagen.**

Von den 18 Befunden sind 14 behoben, B09-10 war es schon, B09-2 ist wie ausgewiesen offen, B09-11 und B09-15 sind
teilweise behoben (B09-15 so ausgewiesen, B09-11 als „behoben“ gemeldet). Kein Befund ist „neu kaputt“. Die Behebungen
halten meinen eigenen Tests stand, gegen fakeredis und gegen Redis 7.4.

Auflagen (Begründung in den Abschnitten unten):

1. **NP09-15**: Der Suite-Test `tests/betrieb/test_watchdog_e2e.py::test_b01_9_…` ist auf unverändertem Code
   wechselnd rot und grün (allein 6 von 12 Läufen rot). „pytest grün“ ist damit Zufall, und Mutationsergebnisse, die nur
   an diesem Test hängen, zählen nicht.
2. **NP09-7**: B09-11 ist nur teilweise behoben. Die aufgegebene Instanz schreibt weiter das Lebenszeichen der neuen;
   der Watchdog startet deshalb die gesunde neue Instanz noch einmal neu.
3. **NP09-1**: Ein Abbruch (Schritt-Timeout), während die Antwort auf das Reservieren aussteht, hinterlässt eine
   verwaiste Reservierung. B09-2 tritt damit ohne Prozessabbruch auf; die Einordnung „nur nach hartem Prozessabbruch“
   in Block T26 stimmt nicht.
4. Die neuen Kernstellen sind in der Suite nicht abgesichert: 7 von 24 eigenen Mutationen bleiben unbemerkt, darunter
   beide zur Abschirmung (B09-1), die Transaktion beim Bestätigen (B09-17) und `stop()` vor dem Aufgeben (B09-11).
5. Block T26 nennt nur den Lauf gegen fakeredis (11 rot). Gegen echtes Redis sind es 12.

## Befehle

Alles im Container, aus dem Worktree:

| Zweck | Befehl | Ergebnis |
|---|---|---|
| Tests von B09, fakeredis | `sh docs/pruefung/phase2/b09/lauf.sh fake --runxfail -rf` | `11 failed, 133 passed in 62.92s` |
| Tests von B09, echtes Redis | `sh docs/pruefung/phase2/b09/lauf.sh real --runxfail -rf` | `12 failed, 132 passed in 146.96s` |
| Eigene Tests, fakeredis | `sh docs/pruefung/phase2/b09/nach/lauf.sh fake -rxXf` | `523 passed, 21 xfailed in 82.68s` |
| Eigene Tests, echtes Redis | `sh docs/pruefung/phase2/b09/nach/lauf.sh real -rxXf` | `523 passed, 21 xfailed in 213.09s` |
| Mutationsprobe von B09 | `sh docs/pruefung/phase2/b09/lauf.sh mutationen` | siehe „Mutationsprobe“ |
| Eigene Mutationsprobe | `sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen` | siehe „Mutationsprobe“ |
| Gegenprobe mit eigenen Tests | `NP_EIGENE=1 sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen N01 N02 N03 N07 N09 N12 N18 W07` | 7 von 8 bemerkt (nicht N03) |
| Wechselhafter Test, allein | `docker compose --profile test run --rm --no-deps -T test sh -c 'for i in 1 … 12; do pytest -q -p no:cacheprovider tests/betrieb/test_watchdog_e2e.py; done'` | 6 von 12 Läufen `1 failed` |
| Suite | `docker compose --profile test run --rm --no-deps -T test sh -c "ruff check . && ruff format --check . && pytest -q -p no:cacheprovider"` | `All checks passed!` · `91 files already formatted` · `837 passed, 2 skipped in 58.18s` (ein Lauf; siehe NP09-15) |

Die 21 `xfailed` der eigenen Tests sind die Tests zu den neuen Befunden (`np_befund`, `strict`): Sie belegen den
Fehler und werden grün gemeldet, sobald er behoben ist (dann schlägt der Lauf als `XPASS(strict)` an).

## Urteil je Befund

| Nr. | Stand laut T26 | Urteil | Beleg (Tests in `nach/`) |
|---|---|---|---|
| B09-1 | behoben | **behoben** | `test_np_kern_llm.py::test_b09_1_echter_abbruch_waehrend_des_abrechnens_zaehler_stimmt[vor|nach]`: echter `cancel()` vor und nach dem Lua-Aufruf, Zähler = tatsächliche Kosten, `budget:reserviert` leer. Nebenwirkungen: NP09-2, NP09-3. Die Suite sichert die Stelle nicht (N01, N02 unbemerkt). |
| B09-2 | offen | **nicht behoben** (wie ausgewiesen) | `…::test_b09_2_verwaiste_reservierung_haelt_den_stopp_bis_mitternacht`; zwei Tests von B09 rot. Weiter als ausgewiesen: NP09-1, NP09-2 erzeugen Waisen ohne Prozessabbruch. |
| B09-3 | behoben | **behoben** | `test_np_regler.py::test_b09_3_abgleich_laesst_einen_intakten_zaehler_in_ruhe[11|12|13]` (je 150 zufällige Schritte: Aufrufe über `llm.call`, Abgleiche, neue Instanzen, Abgleich bei laufendem Aufruf; Zähler nie verändert; nach Verlust genau Log + offen). Zu hoher Zähler sinkt nie (so gewollt, E08 bemerkt). |
| B09-4 | behoben | **behoben** | `test_np_kern_limits.py`: Raster aus unsinnigen `rate`/`burst` bleibt ≤ (5, 10); Durchsatz über 60 simulierte Sekunden; falscher Redis-Typ. `BURST_KERN_MAX = 100` ist wirkungslos (gemessen, siehe unten). |
| B09-5 | behoben | **behoben**, Rest NP09-6 | Die drei Tests von B09 mit richtiger Vorrichtung nachgebaut: Pause = halber Schritt-Timeout für `inf`, `1e12`, `86400`, `1e999`, `61`, `2.6`; `build_context` reicht den halben Timeout durch. N07 (Durchreichen entfernt) bemerkt die Suite nicht. |
| B09-6 | behoben | **behoben** | `test_np_regler.py::test_b09_6_*`: `delay_for` über 400 Auslastungen × 9 Timeouts nie unter 2,0; Regler korrigiert 0,3 auf ≥ 2,0. |
| B09-7 | behoben | **behoben**, Folge NP09-11 | `…::test_b09_7_ein_laufender_aufruf_knapp_unter_der_grenze_meldet_nichts`, `…_echter_verbrauch_…_wird_weiter_sofort_gemeldet`. |
| B09-8 | behoben | **behoben** | `…::test_b09_8_*` (Zukunftstreffer zählt einmal, echter Treffer danach wirkt, Rate steigt wieder auf 5,0, zurückgestellte Uhr). |
| B09-9 | behoben | **behoben** | `test_np_watchdog_audit.py::test_b09_9_abstand_waechst_bis_zur_obergrenze_und_faellt_nie`: 6 Stunden dauerhaft tot, Abstände 16, 32, 64, 128, 256, 300, danach nur 300; eine Häufungsmeldung. Einordnung: fällt ein Agent alle 25 Minuten kurz aus, kommt die Häufungsmeldung bei jedem Ausfall (10 Meldungen bei 12 Neustarts in 5 Stunden, `…_einordnung_agent_faellt_alle_25_minuten_aus…`). |
| B09-10 | schon behoben | **behoben** (kurz geprüft) | `…::test_b09_10_haengender_takt_ist_am_lebenszeichen_zu_sehen`. |
| B09-11 | behoben | **teilweise** | `test_np_runner.py`: Die alte Instanz endet nach ihrem Schritt, die neue arbeitet c2 bis c4 ab (grün). Aber NP09-7 (Lebenszeichen, zweiter Neustart), NP09-8 (ganzer Stapel), NP09-10. N12 bemerkt die Suite nicht. |
| B09-12 | behoben | **behoben** bis auf NP09-5 | `test_np_kern_llm.py::test_b09_12_*` für `unsinn`, `-3`, leer, `nan`, `-nan`, `inf`, `-inf`, `1e999`, `[]`, `1,5`. |
| B09-13 | behoben | **behoben**, Rest NP09-12 | `test_np_watchdog_audit.py::test_b09_13_prozess_stirbt_keine_befehle_keine_gezaehlten_neustarts` (9 Kombinationen der Alter), Gegenprobe: einzelner toter Agent wird nach 8,5 s neu gestartet. |
| B09-14 | behoben für die Engine | **behoben** (im ausgewiesenen Umfang) | `…::test_b09_14_ohne_engine_gruppe_wird_nicht_gekuerzt_und_die_engine_bekommt_alles`; Grenze für andere spätere Gruppen bestätigt. |
| B09-15 | teilweise | **teilweise** (wie ausgewiesen) | Anzahl stimmt genau (70; zweite Lücke 31 = 30 Ereignisse und die eigene Meldung der ersten). Von den vier nicht erkannten Fällen drei per Test bestätigt (1, 3, 4); Fall 2 ließ sich nicht herstellen. Dazu NP09-14. |
| B09-16 | behoben | **behoben**, Grenze weiter als ausgewiesen (NP09-13) | `…::test_b09_16_*`: 15 Freitexte werden ersetzt, Ende-zu-Ende in den Spalten `actor`, `action`, `detail`. |
| B09-17 | behoben | **behoben**, Rest NP09-9 | `test_np_kern_bus.py`: Bestätigen und Löschen unteilbar; `backlog` gegen die Wahrheit über zufällige Folgen (4 Saaten × Gruppe früh/spät), mehrere Gruppen, leerer und fehlender Stream; die Zählgrenze 5000 kann die Bremse weder unterlaufen noch festhalten. Auf beiden Redis-Varianten. N09 bemerkt die Suite nicht. |
| B09-18 | behoben | **behoben** | E01 (Schlüssel nicht übergeben) und M02 werden heute von `tests/betrieb/test_kosten_waechter.py::test_aufruf_ueber_mitternacht_…` bemerkt; eigener Test `test_np_regler.py::test_mitternacht_aufruf_ueber_den_tageswechsel_…`. |

### Zu den heiklen Stellen

- **`llm.py`, Abschirmung**: Abbruch vor, während und nach `settle` hinterlässt keinen falschen Zähler und keine
  Reservierung. Drei Lücken daneben: Abbruch während `reserve` (NP09-1), Redis-Fehler in `settle` (NP09-2), Log
  nach Abbruch (NP09-3, NP09-4).
- **`limits.py`, Obergrenzen**: `nan`, `inf`, negativ, nicht numerisch, Liste, Komma-Zahl in `rl:config` und
  `budget:delay` ergeben immer Werte in den Grenzen. `_SETTLE_LUA` lässt unlesbare und negative Zähler stehen;
  Ausnahme sind Zeichenketten, die nur Lua als Zahl liest (NP09-5).
- **`bus.py`**: `ack(delete=True)` ist unteilbar (ein `CancelledError` im Client-`xdel` ändert nichts). `backlog`
  stimmt bei `lag is None` auf fakeredis und Redis 7.4 mit der Wahrheit überein. Abweichung nur in fakeredis: Nach
  `XTRIM MAXLEN` hinter die Leseposition meldet fakeredis 10 statt 7 (zu hoch, sichere Seite); Redis 7.4 genau 7.
- **`runner.py`**: siehe B09-11. Eine zweite Instanz arbeitet nach ihrem laufenden Schritt nicht dauerhaft weiter.
  Wirft `stop()`, endet `Supervisor.run` (NP09-10); hängen kann `stop()` nicht (synchron, setzt ein Event).
- **`agent.py`, `max_backlog`**: Fehlt die Engine-Gruppe, hält die Bremse und löst sich, sobald die Engine liest.
  Eine neu gestartete Engine holt ihr eigenes Unbestätigtes ab. Unbestätigtes eines **anderen** Consumers in
  `g:engine` übernimmt niemand; die Bremse bleibt dann an (NP09-9).
- **B07**: Der Abgleich hebt nur an; ein zu hoher Zähler sinkt bis Mitternacht nicht (gewollt, sichere Seite).
  Mitternacht: Stopp von gestern wird nach der Haltezeit entwarnt, der neue Tag bleibt unberührt; ein Aufruf über
  den Tageswechsel zählt am neuen Tag höchstens einmal zusätzlich (ausgewiesen).
- **B08**: siehe B09-9, -13, -14, -15, -16.
- **`BURST_KERN_MAX = 100`** (`rate_limiter.py:60`): ohne Wirkung auf die Bremse. Gemessen
  (`test_np_kern_limits.py`, Test zu `BURST_KERN_MAX`): Der wirksame Burst ist mit und ohne Regler immer 10. Rein
  kosmetisch: Rohwerte 11 bis 100 bleiben in `rl:config` stehen, Werte über 100 setzt der Regler auf 10; Kommentar
  und Logtext nennen 100 als Obergrenze des Kerns.

## Neue Befunde

Schwere: mittel = falsches Verhalten im Betrieb ohne seltene Vorbedingung oder entwertete Nachweise; niedrig =
seltene Vorbedingung, sichere Seite oder nur Anzeige.

### mittel

**NP09-15 – Suite-Test wechselnd rot und grün** · `tests/betrieb/test_watchdog_e2e.py:84`
- `test_b01_9_haenger_wird_neu_gestartet_nachricht_geht_nicht_verloren` scheitert auf unverändertem Code an
  `assert … ["busy_since"] is None`: allein 6 von 12 Läufen rot; als Ausgangsstand der Mutationsläufe (Suite ohne
  Wissensbasis, 345 Tests) 2 von 9 rot. Derselbe Test wurde bei 8 Mutationen rot, die mit ihm nichts zu tun haben
  (M07, E12, N04, N10, N11, N12, N13, N17).
- Folgen: `make test` kann ohne Codeänderung rot sein. Die Mutation M07 von B09 gilt nur durch diesen Test als
  „bemerkt“ (in 4 von 5 Läufen mit M07; im fünften unbemerkt).
- Ursache nicht untersucht. Vermutung (nicht gemessen): Die Zeile liest das Lebenszeichen ohne `wait_for`; es stammt
  noch aus dem Schritt der neuen Instanz. Möglich ist auch ein Zusammenhang mit NP09-7.
- Vorschlag: Zeile 84 in `wait_for` fassen oder die Ursache klären; bis dahin Mutationsergebnisse, die nur an diesem
  Test hängen, nicht zählen.

**NP09-7 – Aufgegebene Instanz überschreibt das Lebenszeichen der neuen** · `src/core/runner.py:112-119`,
`src/core/agent.py:206-210`
- `_cancel` ruft `stop()` und gibt die Task auf. Die Lebenszeichen-Schleife der alten Instanz läuft weiter und
  schreibt in denselben Schlüssel `hb:<agent>:0`, mit ihrem `busy_since`. Gemessen: im Schlüssel wechseln
  `{(restarts 0, busy True), (restarts 1, busy False)}`. Der Watchdog liest „hängt seit 1s in einem Schritt“ und
  zählt einen Neustart der gesunden neuen Instanz (`restarts_gesamt: 1`).
- Tests: `test_np_runner.py::test_b09_11_lebenszeichen_gehoert_waehrend_des_haengers_nur_der_neuen_instanz`,
  `…::test_b09_11_watchdog_startet_die_gesunde_neue_instanz_nicht_erneut`.
- Vorschlag: In `_cancel` vor dem Aufgeben auch die Lebenszeichen-Task der alten Instanz beenden (oder `beat()`
  nach `stop()` nichts mehr schreiben lassen).

**NP09-1 – Abbruch während des Reservierens hinterlässt eine verwaiste Reservierung** · `src/core/llm.py:337-347`,
`src/core/limits.py:205-215`
- Trifft der Abbruch (Schritt-Timeout, Neustart), während die Antwort von `_RESERVE_LUA` aussteht, ist in Redis
  reserviert, aber `acct["reserved"]` noch 0; der `finally`-Zweig gibt nichts frei. Gemessen: `budget:reserviert`
  und Zähler bleiben um eine Obergrenze erhöht. Das ist B09-2 ohne Prozessabbruch.
- Test: `test_np_kern_llm.py::test_abbruch_waehrend_des_reservierens_hinterlaesst_keine_reservierung`.
- Vorschlag: `reserve` ebenfalls abschirmen und das Ergebnis im Abbruchfall noch eintragen, oder `acct["reserved"]`
  vor dem Aufruf setzen und bei Ablehnung zurücknehmen.

### niedrig bis mittel

**NP09-11 – Stopp des Kerns ohne Meldung** · `src/agents/betrieb/kosten_waechter.py:283`
- Seit B09-7 meldet der Kosten-Wächter nach dem Verbrauch ohne Reservierungen; der Kern stoppt nach dem vollen
  Zähler. Stehen verwaiste Reservierungen (B09-2, NP09-1, NP09-2), lehnt der Kern ab, ohne dass je
  „budget-stopp“ gemeldet wird. Gemessen mit 70 % Verbrauch und 31 % Waisen: `BudgetStopped`, über 14 Minuten
  Regler keine Meldung, `ops:budget` zeigt `normal`, nur `ops:budget:kern` zeigt `stopp`. Das Dashboard liest
  `ops:budget:kern` nicht (aus dem Code gelesen, nicht im Lauf geprüft).
- Größe im Betrieb: Summe der verwaisten Obergrenzen; eine einzelne ist klein. Deshalb nicht „mittel“.
- Test: `test_np_regler.py::test_b09_7_ein_stopp_des_kerns_wird_gemeldet`.
- Vorschlag: Weicht die Stufe des Kerns länger als die Laufzeit einer Reservierung (900 s) von der gemeldeten ab,
  melden; `ops:budget:kern` im Dashboard zeigen.

**NP09-2 – Redis-Fehler beim Abrechnen lässt die Reservierung stehen** · `src/core/llm.py:365-366`
- Die Reservierung wird vor `settle` ausgetragen. Wirft `settle` (Verbindungsfehler), gibt der `finally`-Zweig nichts
  mehr frei: Zähler bleibt auf der Obergrenze, Reservierung verwaist, Logzeile „fehler“ mit Kosten 0. Vor der
  Behebung hätte der `finally`-Zweig einen zweiten Versuch gemacht. Fällt zur sicheren Seite aus.
- Test: `test_np_kern_llm.py::test_redis_fehler_beim_abrechnen_hinterlaesst_keine_reservierung`.
- Vorschlag: Bei einer Ausnahme (nicht bei Abbruch) aus `settle` die Reservierung wieder eintragen.

### niedrig

| Nr. | Befund | Ort | Test in `nach/` | Vorschlag |
|---|---|---|---|---|
| NP09-3 | Abbruch während des abgeschirmten Abrechnens: Zähler enthält die Kosten, die Logzeile nennt 0. Log und Zähler laufen auseinander; der Abgleich gleicht das nicht aus (hebt nur an). | `src/core/llm.py:366-367` | `test_np_kern_llm.py::test_abbruch_waehrend_des_abrechnens_log_nennt_die_gebuchten_kosten` | `acct["booked"]` vor dem `await` setzen |
| NP09-4 | Abbruch während der Freigabe im `finally`-Zweig: `suppress(Exception)` fängt `CancelledError` nicht, `log_llm_call` entfällt, der Aufruf hat keine Zeile in `llm_calls`. | `src/core/llm.py:318-321` | `…::test_abbruch_waehrend_der_freigabe_im_finally_schreibt_trotzdem_die_logzeile` | Logzeile in eigenem `finally` |
| NP09-5 | `_SETTLE_LUA` liest `0x1`, `0X2` als Zahl (Python-Seite nicht) und macht daraus einen gültigen Zähler: Stopp aufgehoben. Nur bei von Hand verfälschtem Zähler. | `src/core/limits.py:98-102` | `…::test_b09_12_auch_fuer_zeichenketten_die_nur_lua_als_zahl_liest` | zusätzlich Muster `^%d` prüfen |
| NP09-6 | Die Obergrenze „halber Schritt-Timeout“ gilt je Aufruf. Ein Agent mit zwei LLM-Aufrufen je Schritt landet bei `budget:delay = inf` im Dead Letter („2 Versuche: Zeitüberschreitung“). Ob ein Agent heute zwei Aufrufe je Schritt macht, habe ich nicht geprüft. | `src/core/limits.py:203` | `test_np_kern_limits.py::test_b09_5_zwei_aufrufe_je_schritt_landen_nicht_im_dead_letter` | als Grenze ausweisen oder Verzögerung je Schritt begrenzen |
| NP09-8 | Die gestoppte alte Instanz arbeitet nach dem Hänger erst ihren ganzen Stapel eigener unbestätigter Nachrichten ab (gemessen c1, c2, c3 statt c1), parallel zur neuen. | `src/core/agent.py:223-228`, `237-240` | `test_np_runner.py::test_b09_11_kill_alte_instanz_arbeitet_nach_dem_haenger_nichts_weiteres_ab` | `_stop` auch in der inneren Schleife prüfen |
| NP09-9 | Unbestätigtes eines fremden Consumers in `g:engine` (z. B. `engine-1` nach Umbenennung) übernimmt niemand; `max_backlog` bleibt für immer darüber, die Generatoren pausieren dauerhaft, wenn es die Schwelle erreicht. | `src/core/engine.py:87-100`, `src/core/agent.py:120` | `test_np_kern_bus.py::test_unbestaetigtes_eines_fremden_engine_consumers_haelt_nicht_dauerhaft_an` | Engine übernimmt wie die Agenten per `claim_stale` |
| NP09-10 | Wirft `agent.stop()` (überschrieben), endet `Supervisor.run` mit der Ausnahme: ganze Gruppe ohne Befehlsschleife. Heute überschreibt kein Agent `stop()` (hypothetisch). | `src/core/runner.py:116-117` | `test_np_runner.py::test_b09_11_fehler_in_stop_reisst_die_gruppe_nicht_mit` | `suppress(Exception)` um `stop()` |
| NP09-12 | Stirbt der Prozess, während ein Schritt innerhalb von `stale/2` (4 s) die Hänger-Grenze erreicht, ordnet der Watchdog einen Neustart an und zählt ihn (gemessen: 1 Befehl, `restarts_gesamt: 1`). „Hängt“ wird aus `busy_since` gerechnet, nicht aus dem Alter des Lebenszeichens. | `src/agents/betrieb/watchdog.py:160`, `204-216` | `test_np_watchdog_audit.py::test_b09_13_haenger_grenze_wird_kurz_nach_dem_tod_des_prozesses_erreicht` | „hängt“ nur bei frischem Lebenszeichen des Agenten werten |
| NP09-13 | Das Bezeichner-Muster lässt mehr durch als „ein einzelnes kleingeschriebenes Wort“: Datum (`1985-03-07`), Ziffernfolgen (`030-1234567`, `k123456789`), zusammengesetzte Namen (`erika.mustermann`, `mustermann_erika_1985-03-07`), `i10.90`. | `src/agents/betrieb/audit_logger.py:83` | `…::test_b09_16_daten_nummern_und_zusammengesetzte_namen_werden_ersetzt` (6 Fälle) | Grenze so ausweisen oder `typ`/`schritt` gegen bekannte Werte prüfen |
| NP09-14 | Der Audit-Eintrag der Lücke trägt `dedup_key = luecke:<Leseposition>`. Eine zweite Lücke an derselben Position (Gruppe neu angelegt, wieder `0-0`) bekommt keinen Eintrag; nur die flüchtige Meldung kommt. | `src/agents/betrieb/audit_logger.py:279` | `…::test_b09_15_zweite_luecke_an_derselben_leseposition_bekommt_einen_eigenen_eintrag` | erste vorhandene ID in den Schlüssel aufnehmen |

## Tests von B09, Einordnung je rotem Test

`sh docs/pruefung/phase2/b09/lauf.sh fake --runxfail -rf` → `11 failed, 133 passed`: Die Zahl des Leads stimmt.
Gegen echtes Redis ist ein zwölfter Test rot, den Block T26 nicht nennt.

| Roter Test (Datei unter `docs/pruefung/phase2/b09/`) | Meldung | Einordnung des Leads | Mein Urteil |
|---|---|---|---|
| `test_b09_budget.py::test_verwaiste_reservierung_nach_absturz…` | 1.29 statt 0 | B09-2 offen | stimmt: echter offener Befund |
| `test_b09_budget.py::…sperrt_die_ein_aufruf_regel…` | `BudgetStopped` | B09-2 offen | stimmt |
| `test_b09_regler.py::test_budget_delay_hat_eine_obergrenze_unter_dem_schritt_timeout[inf]`, `[1e12]`, `[86400]` | `60.0 < 5.0` | Vorrichtung ohne Schritt-Timeout | stimmt: mit richtiger Vorrichtung grün (`test_np_kern_limits.py`, sechs Werte) |
| `test_b09_budget.py::test_gleichzeitige_aufrufe_an_der_grenze…` | `17 == 57` | Burst 1000 wird gekappt | stimmt: mit im Code angehobenem `max_burst` grün (`test_np_regler.py::test_nachgestellt_gleichzeitige_aufrufe_…`) |
| `test_b09_budget.py::test_b09_1_bei_kleinem_zaehler…` | 5.6e-06 statt 0.0 | altes Verhalten | stimmt: Der Test beschrieb die Folge des Fehlers; heute steht der richtige Wert (tatsächliche Kosten) |
| `test_b09_regler.py::test_erster_abgleich…` | Name `log-plus-reserviert` | alter Verfahrensname | stimmt: ohne die Namenszeile grün (`…::test_b09_3_nachgestellt_erster_abgleich_des_tages`) |
| `test_b09_regler.py::test_auf_log_verfahren…` | 3.2 statt 3.0 | altes Verhalten | stimmt: Der Test hielt den Fehler fest; Gegenstück `…::test_b09_3_nachgestellt_laufende_reservierung_bleibt_beim_abgleich_erhalten` |
| `test_b09_audit_backpressure.py::test_zwei_instanzen_mit_abstuerzen_jedes_ereignis_genau_einmal` | `1284 == 50` | Kürzen ohne Engine-Gruppe | stimmt: nur die letzte Zeile; mit Engine-Gruppe grün (`test_np_watchdog_audit.py::test_nachgestellt_zwei_instanzen_…`) |
| `test_b09_audit_backpressure.py::test_b09_14_einordnung_case_created_wird_von_der_engine_nachgeholt` | Ereignis ist noch im Stream | Kürzen ohne Engine-Gruppe | stimmt: Voraussetzung entfällt (`…::test_nachgestellt_b09_14_case_created_…`) |
| **nur echtes Redis:** `test_b09_budget.py::test_n5_ueberziehung_hoechstens_eine_obergrenze_auch_bei_gleichzeitigen_aufrufen` | `assert 19 == 59` | nicht genannt | veraltet wie der Burst-Test (Burst 1000 gekappt, Rest `RateLimited`); mit angehobenem `max_burst` grün (`test_np_regler.py::test_nachgestellt_n5_…`), auch gegen echtes Redis |

Ergebnis: 2 offen (B09-2), 9 veraltet oder an der Vorrichtung gescheitert (gegen echtes Redis 10). Die Einordnung
des Leads stimmt Test für Test; die Zählung „5 + 1 + 3“ ergibt dieselben neun. Kein roter Test verdeckt einen
weiteren offenen Fehler.

## Mutationsprobe

Suite der Probe wie bei B09: `tests/` ohne `tests/knowledge`, drei Generator-Dateien, `test_hooks.py`,
`test_regeln.py`; Ausgangsstand `343 passed, 2 skipped`.

**Mutationen von B09** (`sh docs/pruefung/phase2/b09/lauf.sh mutationen`, 25 Stück; am Prüftag 19 bemerkt):

- Nicht mehr anwendbar (Textstelle gibt es nicht mehr): 7 – M01, M03, M08, M11, M12, M17, M21.
- Anwendbar: 18. Laut Lauf 17 bemerkt, 1 unbemerkt (M05). M07 wurde dabei nur durch den wechselhaften Test
  (NP09-15) rot; insgesamt fünf Läufe mit M07 (drei mit dem Skript von B09, zwei ohne `-x` als W07): viermal nur dieser Test rot, einmal unbemerkt. Verlässlich
  bemerkt sind damit **16 von 18**; unbemerkt M05, nicht verlässlich M07. M23 ist verlässlich
  (`test_b01_n2_haengender_watchdog_wird_neu_gestartet`).
- Von den sechs am Prüftag unbemerkten: M02, M10, M16 heute bemerkt; M01 nicht anwendbar, Ersatz E01 bemerkt; M05
  und M07 weiter offen (M07 bemerken meine Tests: `test_settle_wird_nie_negativ_und_raeumt_die_offene_summe`).
- Gleichwertiger Ersatz für die sieben nicht anwendbaren (E01, E03, E08, E11, E12, E17, E21 in
  `nach/mutationen_np.py`): **7 von 7 bemerkt**.
- Zusammen, auf 25 gerechnet: 23 verlässlich bemerkt, M05 unbemerkt, M07 nicht verlässlich.

**Eigene Mutationen für die Stellen der Nacharbeit** (`sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen`, N01 bis
N24): **17 von 24 bemerkt, 7 unbemerkt.**

| Nr. | Mutation | Suite `tests/` | Eigene Tests (`NP_EIGENE=1`) |
|---|---|---|---|
| N01 | `llm._settle`: Abrechnung nicht abgeschirmt | **unbemerkt** | bemerkt (`test_b09_1_echter_abbruch_…[vor]`) |
| N02 | `llm._settle`: Reservierung erst nach dem Abrechnen ausgetragen (B09-1 wieder da) | **unbemerkt** | bemerkt, aber nur als Hänger: Lauf endet an der Zeitgrenze von 600 s |
| N03 | `llm.call`, `finally`: Freigabe nicht abgeschirmt | **unbemerkt** | **unbemerkt** (der Test zu NP09-4 ist ohnehin rot erwartet) |
| N07 | `build_context` übergibt den Schritt-Timeout nicht an `Limits` | **unbemerkt** | bemerkt (`test_b09_5_build_context_uebergibt_den_halben_schritt_timeout`) |
| N09 | `bus.ack(delete=True)`: zwei einzelne Befehle statt Transaktion | **unbemerkt** | bemerkt (`test_b09_17_ack_und_loeschen_sind_ein_schritt`) |
| N12 | `runner._cancel`: kein `stop()` vor dem Aufgeben (B09-11 wieder da) | **unbemerkt** (im Gesamtlauf nur der wechselhafte Test rot; einzeln wiederholt: `343 passed, 2 skipped`) | bemerkt (`test_b09_11_alte_instanz_endet_nach_ihrem_schritt_…`) |
| N18 | Rate-Limiter korrigiert unsinnigen `burst` nicht mehr | **unbemerkt** (ohne Wirkung, der Kern kappt) | bemerkt (nur am Rohwert in `rl:config`, drei Fälle über 100) |

Bemerkt: N04, N05 (Obergrenzen `rl:config`), N06 (`throttle_delay`), N08 (`_SETTLE_LUA`), N10, N11 (`backlog`,
Löschen), N13 (`max_backlog`), N14 bis N17 (B07), N19 bis N24 (B08). Bei N04, N10, N11, N13, N17 war zusätzlich der
wechselhafte Test rot; sie werden auch ohne ihn bemerkt.

Der Hinweis in Block T26 „B09-11: kein eigener Test in der Suite“ trifft zu (N12). Dasselbe gilt für B09-1 (N01,
N02), die Transaktion aus B09-17 (N09) und das Durchreichen aus B09-5 (N07).

## Ungeprüft

- Mehrere echte Prozesse, Redis-Verlust, Replikate > 1, echte 429/529, Startreihenfolge im Compose-Netz,
  `EVENTS_MAXLEN` in echter Größe: wie bei B09 nicht geprüft. Das laufende Netz (`make mock`) habe ich nicht gestartet.
- Live-Modus: kein einziger echter Modellaufruf.
- Ursache von NP09-15 (nur Vermutung, siehe dort); ob M07 den Test ursächlich beeinflusst.
- NP09-1, NP09-3, NP09-4: Der Abbruch wird im Test an der genauen Stelle ausgelöst. Wie oft das Fenster im Betrieb
  getroffen wird, ist nicht gemessen.
- NP09-6: ob ein Agent im Repo mehr als einen LLM-Aufruf je Schritt macht.
- NP09-11: Anzeige im Dashboard nur aus dem Code gelesen.
- B09-15, Fall 2 („`entries-read` unbekannt“): nicht herstellbar; ob er auf Redis 7.4 überhaupt eintritt, weiß ich
  nicht. Weitere Redis-Versionen nicht geprüft.
- `test_np_runner.py` prüft den Supervisor in einem Prozess mit einer Gruppe; echte Prozessgrenzen nicht.
- B09-10 nur mit einem Test.
- Die Dateien von B09 und die Tests unter `tests/` habe ich gelesen, aber nicht einzeln bewertet.
