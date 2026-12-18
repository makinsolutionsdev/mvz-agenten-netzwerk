# Prüfung Phase 5 – B37 (Abgabeprüfer)

Bericht: [bericht.md](bericht.md). Alle Befehle im Repo-Wurzelordner. Prüfstand: Commit `4ff77d6` (`main`).

## Skripte (lokal, Python 3, keine Pakete)

| Datei | Zweck | Befehl |
|---|---|---|
| `secret_scan.py` | Secret-Scan über Arbeitsbaum und ganze Historie (`git log -p --all`), Secret-Datei je eingecheckt? Gibt nur maskierte Proben aus | `python3 docs/pruefung/phase5/b37/secret_scan.py` |
| `namen_scan.py` | Treffer der lokalen Schwärzungsmuster (nur Zahlen) in Arbeitsbaum, Session-Logs, Aktivitätslog, Historie; Git-Identitäten; E-Mail-Domains, Telefonnummern, Nutzerpfade, Hostnamen | `python3 docs/pruefung/phase5/b37/namen_scan.py <pfad-zu-redact.local>` |
| `identitaeten.py` | Commits mit einer Identität, die auf ein Schwärzungsmuster passt: Anzahl, Zeitraum, Felder (keine Werte) | `python3 docs/pruefung/phase5/b37/identitaeten.py <pfad-zu-redact.local>` |
| `readme_gegen_registry.py` | Agententabelle README Abschnitt 4 gegen `src/agents/registry.yaml` | `python3 docs/pruefung/phase5/b37/readme_gegen_registry.py` |

Die Schwärzungsmuster liegen lokal in `.claude/redact.local` des Hauptordners (ignoriert); aus einem Worktree
unter `.claude/worktrees/<name>/` ist das `../../redact.local`. Die Skripte geben die Muster nie aus.

## Gegentests zur Dauerlauf-Messung (`test_b37_dauerlauf.py`)

Jeder Test behauptet, dass der Dauerlauf bei einer Störung **nicht** besteht; ein roter Test ist ein Befund.
Ausführen in einer Kopie im Container (die Wissensbasis `data/knowledge` muss mitkopiert werden, deshalb ohne
`--exclude=./data`):

```bash
COPYFILE_DISABLE=1 tar --no-xattrs -C docs/pruefung/phase5/b37 -cf - conftest.py test_b37_dauerlauf.py | docker compose --profile test run --rm --no-deps -T test sh -c "mkdir -p /tmp/app && tar -C /app --exclude='./.[a-zA-Z]*' -c . | tar -x -C /tmp/app && mkdir -p /tmp/app/tests/_b37 && tar -x -C /tmp/app/tests/_b37 && touch /tmp/app/tests/_b37/__init__.py && cd /tmp/app && timeout 500 pytest -q -s -rfs tests/_b37 -p no:cacheprovider"
docker compose --profile test down
```

Der Container nutzt das Image `medic-center:dev`; es muss aus dem geprüften Stand gebaut sein
(`docker compose build engine`).

Ergebnis auf `4ff77d6` (2026-12-18, abschließender Lauf): `4 failed, 3 passed in 209.64s` — rot:
`test_engine_steht_am_ende_des_fensters_still` (zeitabhängig: in zwei früheren Läufen grün),
`test_engine_steht_mitten_im_fenster_still`, `test_ein_fall_bleibt_dauerhaft_mitten_im_playbook_stehen`,
`test_einspeisung_versiegt_nach_wenigen_sekunden` (Befunde B37-2 bis B37-4). Grün: hängender Agent, doppelter
Versand, Freigabe durch `mensch`.
