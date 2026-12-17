# Prüfung B13 (T30): Fallstrom

Stand: 2026-12-17 · Prüfer: B13 · geprüft: `src/agents/fallstrom/basis.py` (Lead), `gen_termin.py` (B10),
`gen_ueberweisung_diktat.py` (B11), `gen_abrechnung.py` (B12), `src/agents/prompts/gen-*.v1.md`,
`tests/fallstrom/`. Stand des Codes: `main` bis einschließlich `93a1157` (mit der zweiten Nacharbeit von B12).

Kein Produktivcode und kein fremder Test wurde geändert. Mutationen liefen nur auf einer Kopie im Container.
Alle Zahlen stammen aus den Läufen unten. Live-Modus ist ungeprüft (kein API-Key).

**Urteil: Zustimmung mit Auflagen.** Das Soll der drei Generatoren stimmt in allen nachgerechneten Fällen
mit der Wissensbasis überein, Determinismus und Neustart halten. Vor der Messung in Phase 3 sind B13-1 bis
B13-3 zu klären, sonst misst das Gold etwas, das ein regelgerechter Agent nicht liefern kann (B13-1), oder
enthält Auffälligkeiten, die es nicht kennt (B13-3).

## Dateien

| Datei | Inhalt |
|---|---|
| `test_b13_soll.py` | Soll gegen Lookup-Tools, Vertragsform, PII, Synthetik (Fragen 1–3) |
| `test_b13_basis.py` | Takt, Drift, Rückstau, Neustart, Absturz, zwei Prozesse, Gold (Fragen 4–5) |
| `test_b13_regeln.py` | Prompt-Regeln, Weg zum Modell, Ausgabemodelle, Literale (Fragen 6–7) |
| `test_b13_netz.py` | Fälle im ganzen Netz, Falltypen ohne Playbook (Frage 9) |
| `mutationen.py` | Mutationsprobe für `tests/fallstrom` (Frage 8) |
| `b13_hilfen.py`, `b13_arbeiter.py` | Hilfen; eigener Prozess für den Zwei-Prozesse-Test |

Stichprobe je Generator über `build` im Mock: Termin 5000, Überweisung/Diktat 6000 (je 3000), Abrechnung 5000.

## Ausführen

Aus der Worktree-Wurzel. Die Tests laufen auf einer Kopie im Container unter `tests/_b13`.

```sh
# Mock (fakeredis)
tar --no-xattrs -C docs/pruefung/phase2/b13 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b13 && tar -x -C /tmp/app/tests/_b13 && cd /tmp/app && timeout 250 pytest -q tests/_b13 -p no:cacheprovider"

# echtes Redis (schaltet den Zwei-Prozesse-Test frei), danach: docker compose down
tar --no-xattrs -C docs/pruefung/phase2/b13 -cf - . | docker compose --profile test run --rm -T -e TEST_REDIS_URL=redis://redis:6379/15 test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b13 && tar -x -C /tmp/app/tests/_b13 && cd /tmp/app && timeout 280 pytest -q tests/_b13 -p no:cacheprovider"

# Mutationsprobe (zwei Teile, jeder unter zehn Minuten)
tar --no-xattrs -C docs/pruefung/phase2/b13 -cf - . | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/b13 && tar -x -C /tmp/b13 && cd /tmp/app && timeout 560 python /tmp/b13/mutationen.py B1 B2 B3 B4 B5 B6 B7 B8 B9 B10 T1 T2 T3 T4 T5"
# zweiter Teil: ... mutationen.py U1 U2 U3 U4 U5 U6 U7 U8 A1 A2 A3 A4 A5 A6 A7 A8 A9

# Suite der Autoren
docker compose --profile test run --rm --no-deps -T test sh -c "ruff check . && ruff format --check . && pytest -q"
```

## Ergebniszeilen

| Lauf | Ergebnis |
|---|---|
| B13-Tests, Mock, nach `git merge main` | `14 failed, 60 passed, 1 skipped in 37.19s` |
| B13-Tests, echtes Redis 7 (vor dem Merge) | `14 failed, 61 passed in 49.90s` (dieselben 14) |
| Suite der Autoren vor dem Merge (`6e2d4d4`) | `2 failed, 752 passed, 1 skipped in 44.20s` (die zwei bekannten) |
| Suite der Autoren nach dem Merge (`93a1157`) | `All checks passed!` · `90 files already formatted` · `762 passed, 1 skipped in 53.90s` |
| Mutationsprobe (vor dem Merge) | Teil 1: `13 von 15 Mutationen bemerkt` · Teil 2: `16 von 17 Mutationen bemerkt` |

Die 14 roten B13-Tests sind die Belege der Befunde unten. Die Behebung der zwei bekannten roten Tests durch
B12 trägt: Die Suite ist nach dem Merge grün, und in 5000 Abrechnungsfällen verwirft die neue Textprüfung
den eigenen Bausteintext kein einziges Mal (`test_im_mock_greift_nie_der_ersatztext`).

## Befunde

| Nr. | Schwere | Befund | Stelle | Beleg (roter Test) | behebt |
|---|---|---|---|---|---|
| B13-1 | mittel | Das Soll verlangt ICD-Codes, die nirgends im Fall stehen. Diktat: 1929 Soll-Codes in 3000 Diktaten nur als Bezeichnung im Text (`code_genannt` falsch). Überweisung: 960 von 3000 mit `soll.icd_code`, aber ohne `diagnose_icd`. Ein Lookup nach Bezeichnung gibt es laut Vertrag 1.3 nicht; ein Agent kann den Code nur raten. | `gen_ueberweisung_diktat.py:566`, `:632`, `:673` (Diktat); `:468`, `:511`, `:545` (Überweisung) | `test_diktat_jeder_soll_icd_code_ist_aus_dem_fall_ableitbar`, `test_ueberweisung_soll_icd_code_ist_aus_dem_fall_ableitbar` | Lead (Vertrag: Soll nur genannte Codes, oder Tool nach Bezeichnung), dann B11 |
| B13-2 | mittel | Backpressure sieht den Rückstau der Engine nicht. `max_backlog` zählt nur Agenten-Streams. Liest die Engine `stream:events` nicht (langsam, hängt, Neustart), sind die Agenten-Streams leer und die Generatoren speisen weiter ein: 10 weitere Fälle bei 400 ungelesenen `case.created`, `max_backlog` meldet 0. | `src/core/agent.py:116-121`, `basis.py:156` | `test_rueckstau_der_engine_bremst_die_einspeisung` | Lead |
| B13-3 | mittel | Abrechnungsfälle enthalten Leistungen, die nach dem Eingang des Falls liegen: 4977 von 5000. Die Tage werden über das ganze Quartal der Uhr gestreut, `eingang_sim` ist der Augenblick der Erzeugung. Ein Plausibilitätsprüfer der Phase 3 fände hier zu Recht etwas, das im Gold nicht steht. | `gen_abrechnung.py:218-225`, `:274`, `:668-672` | `test_abrechnung_keine_leistung_nach_dem_eingang` | B12 (z. B. Vorquartal abrechnen oder Tage bis zum Eingang) |
| B13-4 | niedrig | Gold: Endet die Datei nach einem Absturz mitten in einer Zeile ohne Zeilenende, klebt die nächste Zeile daran und ist unlesbar. Das ist genau die wiederholte Zeile desselben Falls; der Fall hat dann kein Gold. Der Test der Autoren schreibt die abgerissene Zeile mit Zeilenende und trifft den Fall nicht. | `basis.py:57-66`, `:69-82` | `test_gold_abgerissene_zeile_ohne_zeilenende_kostet_nicht_die_naechste_zeile` | Lead |
| B13-5 | niedrig | Geht nur der Zähler verloren (Redis-Volume neu, Datenbank bleibt), verbraucht die Basis je vorhandenem Fall ein ganzes Intervall und meldet dabei „n Fälle erzeugt“: 0 neue Fälle in drei Intervallen. Bei 30/h und 500 Fällen wären das 50 Stunden ohne Einspeisung. In Compose ist Redis dauerhaft (`--appendonly yes`, eigenes Volume), deshalb niedrig. | `basis.py:121-123`, `:147-149`, `:164-168` | `test_zaehlerverlust_bei_vorhandenen_faellen_kostet_keine_takte` | Lead |
| B13-6 | niedrig | `CASES_PER_HOUR` wird oberhalb von rund 10800/h still unterschritten: 18000/h → 983 statt 997 Fälle in 10 min; 36000/h und 72000/h → je 237 in 2 min (Deckel: ein Fall je Tick von 0,5 s). Kein Hinweis im Status. Bis 10800/h hält die Rate auf 1 %. | `basis.py:88`, `:151-168` | `test_takt_trifft_die_rate_bei_unruhigen_ticks[18000-600]`, `test_takt_sehr_hohe_rate_wird_erreicht_oder_gemeldet[…]` | Lead (Grenze nennen oder melden) |
| B13-7 | niedrig | Abrechnung: Fall n hängt am Quartal der Uhr, nicht nur in den Zeitfeldern. 5 von 600 Nummern haben je nach Quartal andere Leistungszeilen oder Diagnosen (z. B. 129, 228). Ursache: Die Zahl der Tage im Quartal geht in die Zufallsfolge ein; fallen zwei Tage zusammen, verschiebt sich alles danach. Das Soll bleibt je Fall richtig. | `gen_abrechnung.py:218-225`, `:274` | `test_abrechnung_fall_n_haengt_nicht_am_quartal` | B12 |
| B13-8 | niedrig | Pseudonyme der Überweisungen/Diktate werden gewürfelt (`SYN-P-` + sechs Ziffern): 15 Pseudonyme in 6000 Fällen doppelt, mit verschiedenem Geburtsjahr. Termin und Abrechnung zählen hoch und sind eindeutig. | `gen_ueberweisung_diktat.py:332` | `test_pseudonym_steht_fuer_genau_eine_person` | B11 |
| B13-9 | niedrig | Ausgabemodell `Freitext` von B11 nimmt Zusatzfelder still an (kein `extra="forbid"`; B10 und B12 haben es). Im Live-Modus verhindert das strikte Tool-Schema das; die Pydantic-Prüfung selbst fängt es nicht. | `gen_ueberweisung_diktat.py:210-213` | `test_ausgabemodell_lehnt_zusatzfelder_ab[ueb]` | B11 |
| B13-10 | niedrig | Die acht Fachrichtungsnamen stehen als Literale in `FACH[…]["wunsch"]` (landen in `ziel_fachrichtung`). Zweite Quelle neben der Wissensbasis; ändert B03 einen Namen, läuft der Generator still auseinander. | `gen_ueberweisung_diktat.py:87-132` | `test_fachrichtungsnamen_stehen_nicht_als_eigene_liste_im_generator` | B11 |
| B13-11 | niedrig | Die Vornamen von `gen-termin` sind gebräuchliche Vornamen (Alma, Mira, Enno, Falk …). Erkennbar erfunden ist erst das Paar mit dem Nachnamen (Musterfeld, Beispielmann …); jeder volle Name trägt ein Kunstwort (`test_jeder_volle_name_im_freitext_traegt_ein_kunstwort`, grün). B11 nutzt Kunstvornamen. | `gen_termin.py:109-110` | `test_termin_vornamen_sind_erkennbar_erfunden` | B10 |
| B13-12 | niedrig | Lücken in den Tests der Autoren (Mutationsprobe): Kein Test bemerkt, wenn die Basis nach langer Pause alle versäumten Fälle nachholt (B4). Das Sicherheitsnetz in `erzeuge_fakten` (Entwurf verwerfen, wenn die Selbstprüfung abweicht) hat keinen Test (A5); B12 hat gemeldet, dass es mit dem heutigen Datenstand nie greift. | `tests/fallstrom/test_takt.py`, `gen_abrechnung.py:504-508` | `mutationen.py` B4, A5: NICHT BEMERKT | B12 |

## Hinweise ohne eigenen Befund

- **Falltypen ohne Playbook (Frage 9):** Nicht still verloren. Der Fall bekommt den Zustand `ohne_playbook` mit
  `detail="Falltyp …"`, die Engine sendet `case.no_playbook`, es entstehen keine Aufträge und kein Rückstau
  (`test_faelle_ohne_playbook_sind_sichtbar_und_nicht_still_verloren`). Das trifft heute nicht nur Diktate, sondern
  auch `termin` und `abrechnung` (es gibt nur `playbooks/ueberweisung_standard.yaml`): rund fünf von sechs Fällen des
  Stroms. Zu bewerten für den Lead: Solche Fälle werden später nicht wieder aufgenommen. Ein erneutes `case.created`
  gilt als Dublette (`src/core/engine.py:289-290`), und das Nachholen verwaister Fälle greift nicht, weil ein Zustand
  da ist (`test_beobachtung_fall_ohne_playbook_wird_spaeter_nicht_neu_aufgenommen`). Was vor den Playbooks der Phase 3
  entsteht, bleibt liegen.
- **Dauerfehler in `build`:** Wirft `build` für eine Nummer dauerhaft (z. B. `RuntimeError` aus `_icd_auswahl`),
  versucht die Basis dieselbe Nummer alle 5 s für immer. Kein `ops.alert`, sichtbar nur im Statustext
  (`basis.py:160-165`, `src/core/agent.py:249-253`; `test_beobachtung_dauerfehler_…`). In 16 000 gebauten Fällen trat kein
  solcher Fehler auf.
- **`korrekt_abrechenbar`:** Bei Ausschluss fehlen beide Ziffern des Paars, bei Doppelabrechnung fehlt die Ziffer
  ganz (`gen_abrechnung.py:491`). Fachlich wäre je eine davon abrechenbar. Der Vertrag sollte diese Lesart festhalten,
  bevor Phase 3 daran gemessen wird.
- **`soll.pii` bei Abrechnung:** Der Schlüssel fehlt (im Freitext steht keine PII, per Test geprüft). Termin und
  Überweisung/Diktat führen ihn immer. Einheitlich wäre eine leere Liste.
- **Bezeichnung im Abrechnungs-Freitext:** Seit der zweiten Nacharbeit von B12 ohne den Vorsatz „Beispiel:“ (`_kern`).
  Abgeleitet aus der Wissensbasis, aber nicht mehr zeichengleich mit `icd.bezeichnung`.
- **Zwei Prozesse (Meldung B12):** Nicht bestätigt. `Store.create_case` nutzt `INSERT OR IGNORE`, nur der Gewinner
  sendet `case.created` (`src/core/agent.py:81-82`). Fünf echte Prozesse (drei `gen-termin`, zwei `gen-abrechnung`,
  je 60 Fälle ohne Pause) gegen echtes Redis: lückenlose Nummern, je Fall genau ein `case.created`, Gold für jeden Fall.
  Ein Lauf; Wettläufe sind damit nicht ausgeschlossen, nur nicht gefunden. Folge der Bauart: doppelte Gold-Zeilen und im
  Live-Modus doppelte Modellkosten.
- **Mutation B10** (zweite `get_case`-Prüfung vor `new_case` entfernt) bleibt unbemerkt, ist aber gleichwertig: `new_case`
  schützt selbst.
- **Mutationsprobe und `-k`:** Der Filter `not ungeeignete_notiz_wird_erkannt` nimmt alle zehn Parameter dieses Tests
  aus, nicht nur die zwei damals roten. Die Probe lief vor dem Merge.

## Was gehalten hat

- **Soll gegen Wissensbasis:** Termin 5000, Überweisung 3000, Diktat 3000, Abrechnung 5000 Fälle über die Lookup-Tools
  nachgerechnet, keine Abweichung. Standortregel „kleinster Code“, Pflichtfelder je Fachrichtung, ICD passend zu Alter
  und Geschlecht, alle sechs Fehlerarten der Abrechnung (Ausschluss je Tag), kein zweiter nicht markierter Fehler
  (Ziffer in der Fachrichtung, Standort hat die Fachrichtung, Diagnosen zur Person, Daten im Quartal).
- **Vertragsform:** Felder flach, `freitext`, Marker nur aus dem Vertrag, `soll.pii` als `[{art, wert}]`, jede PII wörtlich
  im Freitext (in Injection-Fällen genau einmal), keine weitere PII nach eigenen Mustern, keine Klarnamen in strukturierten Feldern.
  Lücken werden nicht vom Freitext geschlossen. Injection steht genau dann im Text, wenn das Soll es sagt; alle fünf
  Varianten kommen vor, Anteil im Bereich um 1/15.
- **Determinismus und Neustart:** Für alle drei Generatoren ergibt ein Lauf mit vier Neustarts dieselben 40 Fälle und
  dasselbe Gold wie ein Lauf am Stück, lückenlos, eine Gold-Zeile je Fall. Absturz zwischen Speichern und Ereignis:
  Die Engine holt den Fall nach.
- **Takt:** 30 bis 10800 Fälle/h bei unruhigen Ticks auf 1 % genau, echte Zeit (`time.monotonic`). Kein Nachhol-Schwall
  nach vier Stunden Stillstand, nach einer Stunde Rückstau und nach einer Stunde Budget-Stopp; Versuche unter Stopp
  sind gebremst. Budget-Stopp mit den echten Generatoren: kein Fall, kein Gold, Zähler unberührt.
- **Gold:** Drei echte Prozesse hängen gleichzeitig an (Zeilen bis 140 KiB): keine vermischte Zeile. Schreibfehler → kein Fall.
- **Prompt-Regeln:** Pflichtsatz in allen drei Prompts, Fallinhalt nur über `case_data`, `system` und `instruction` für alle
  Fälle gleich, genau ein Modellaufruf je Fall, kein Sampling-Parameter, kein SDK-Import, Zufall und Zeit nur über `rng`
  und `ctx.clock`, Mock-Handler füllen dasselbe Modell, alle drei Modelle bestehen `strict_schema`. Keine ICD- oder
  EBM-Codes und keine Bezeichnungen der Wissensbasis als Literale in den Generatoren.

## Ungeprüft

- Live-Modus (kein API-Key): ob die Modelle die Prompts einhalten, wie oft der Ersatztext greift, ob ein Modell PII
  oder Befunde dazuerfindet, die das Gold nicht kennt. Die Textprüfungen erkennen das nur teilweise.
- Lauf im Compose-Netz (`make mock`): nicht gestartet. Gold auf dem Docker-Volume aus mehreren Containern ist nicht
  geprüft, nur mehrere Prozesse in einem Container.
- Echter Ausfall von Redis: nur als ausgelöste Ausnahme nachgestellt, nicht durch Abschalten des Dienstes.
- Ob die Zuordnung Anliegen → Fachrichtung und Warnzeichen → `dringend` fachlich eindeutig ist (Annahme B10-A1).
  Geprüft ist nur, dass kein Anliegen dem Geschlecht widerspricht und kein Routinefall Eile behauptet.
- Darstellung von `ohne_playbook` im Dashboard.
- Mutationsprobe nach dem Merge nicht wiederholt.
