# Prüfertests B26 (T49): Überweisung und Arztbrief

Bericht: [bericht.md](bericht.md). Die Tests behaupten die zugesagte Eigenschaft; ein roter Test ist ein Befund.

## Ausführen

Aus dem Wurzelordner des Repos, nur Docker nötig (Mock-Modus, kein API-Key):

```sh
sh docs/pruefung/phase3/b26/run.sh 580 -q -s tests/_b26
```

Das Skript kopiert das Repo im Container nach `/tmp/app`, legt die Tests dieses Ordners als `tests/_b26`
hinein und startet `timeout <sekunden> pytest <argumente>`. Erstes Argument ist die Zeitgrenze in Sekunden.

Einzelne Datei oder einzelner Test:

```sh
sh docs/pruefung/phase3/b26/run.sh 300 -q -s tests/_b26/test_b26_ruecklauf.py
sh docs/pruefung/phase3/b26/run.sh 300 -q -s tests/_b26/test_b26_ersatzmodell.py -k verneinung
```

Mehr Fälle im Ende-zu-Ende-Lauf (Standard 200 je Art): `B26_N=400` voranstellen.
Kann Docker kein Netz anlegen: `B26_DOCKER=run` voranstellen (nimmt `docker run --network none`).

## Dateien

| Datei | Schwerpunkt |
|---|---|
| `test_b26_e2e.py` | 1: Generator-Fälle im Netz gegen das Gold, Messzeilen `B26-MESSUNG` |
| `test_b26_ruecklauf.py` | 2: Befundrücklauf und Frist, Uhr von Hand |
| `test_b26_eigene_faelle.py` | 3: eigene Überweisungen und Diktate |
| `test_b26_ersatzmodell.py` | 4: Ersatz-Modelle, Ende beim Menschen |
| `test_b26_versand_injection_regeln.py` | 5 bis 7: Versand, eigene Injections, harte Regeln |
| `b26_hilfen.py` | Hilfen (Uhr, Entscheidungen, `kette` ohne Engine, Ersatz-Modell) |

Erwartetes Ergebnis am Stand `3e005b5`: 68 rot, 115 grün.
