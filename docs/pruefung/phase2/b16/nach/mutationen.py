"""NP16: Mutationen im Dashboard-Code. Bemerkt die Suite der Autoren, wenn ein Befund zurückkäme?

Je Mutation: eine Textstelle ersetzen, Tests laufen lassen, Datei mit `git checkout` zurücksetzen.
Testbefehl je Mutation (der Teil von `make test`, der das Dashboard berührt: ruff über `src`, dazu die
beiden einzigen Testdateien, die `src.dashboard` importieren):
    docker compose --profile test run --rm --no-deps -T test sh -c \
      "ruff check src && ruff format --check src && pytest -q -p no:cacheprovider tests/dashboard tests/nachpruefung/test_b02_nach_befunde.py"

Aufruf (Host, Repo-Wurzelordner): python3 docs/pruefung/phase2/b16/nach/mutationen.py
Am Ende muss `git status --short src tests` leer sein.
"""

import subprocess
import sys

API = "src/dashboard/api/"
UI = "src/dashboard/static/app.js"
TEST = [
    "docker", "compose", "--profile", "test", "run", "--rm", "--no-deps", "-T", "test", "sh", "-c",
    "ruff check src && ruff format --check src && pytest -q -p no:cacheprovider tests/dashboard tests/nachpruefung/test_b02_nach_befunde.py",
]  # fmt: skip

MUTATIONEN = [
    (
        "M01",
        "B16-2/6",
        API + "daten.py",
        'ALERT_AKTIONEN = ("ops.alert", "agent.restarted", "agent.stale")',
        'ALERT_AKTIONEN = ("ops.alert",)',
        "Meldungen nur noch ops.alert (Neustart und ausbleibendes Lebenszeichen fehlen)",
    ),
    (
        "M02",
        "B16-2",
        API + "daten.py",
        '" ORDER BY id DESC LIMIT ?",\n            (*ALERT_AKTIONEN, limit),',
        '" ORDER BY id ASC LIMIT ?",\n            (*ALERT_AKTIONEN, limit),',
        "Meldungen älteste zuerst statt neueste zuerst",
    ),
    (
        "M03",
        "B16-3",
        API + "__main__.py",
        "SHUTDOWN_FRIST_S = 3",
        "SHUTDOWN_FRIST_S = 60",
        "Frist beim Beenden 60 s statt 3 s",
    ),
    (
        "M04",
        "B16-4",
        API + "lesen.py",
        '"aktiv": engine_alter is not None and engine_alter <= stale_after_s,',
        '"aktiv": engine_alter is not None,',
        "Engine gilt als aktiv, sobald es irgendein (auch altes) Lebenszeichen gibt",
    ),
    (
        "M05",
        "B16-4",
        API + "lesen.py",
        "if a is None or a > stale_after_s:",
        "if a is None:",
        "Gruppenprozess mit veraltetem Lebenszeichen zählt als aktiv",
    ),
    (
        "M06",
        "B16-4",
        API + "daten.py",
        '" WHERE s.case_id IS NULL"',
        '" WHERE s.case_id IS NULL AND 1=0"',
        "ohne_zustand immer 0",
    ),
    (
        "M07",
        "B16-5",
        API + "app.py",
        "event: fehler\\ndata: {text}",
        "event: stoerung\\ndata: {text}",
        "SSE-Ereignis bei gestörter Quelle heißt nicht mehr `fehler`",
    ),
    ("M08", "B16-8", API + "app.py", 'ERLAUBT = ("GET", "HEAD")', 'ERLAUBT = ("GET",)', "HEAD wieder 405"),
    (
        "M09",
        "B16-9",
        API + "app.py",
        'GESPERRT = ("dev",)',
        'GESPERRT = ("dev_",)',
        "dev/ wird wieder ausgeliefert",
    ),
    (
        "M10",
        "neu",
        API + "app.py",
        'response.headers["X-Total-Count"] = str(total)',
        'response.headers["X-Total-Count"] = str(len(rows))',
        "X-Total-Count nennt die Länge des Ausschnitts statt der Gesamtzahl",
    ),
    (
        "M11",
        "Vertrag",
        API + "daten.py",
        '" c.created_sim, s.updated_real" + quelle + " ORDER BY c.rowid DESC LIMIT ?"',
        '" c.created_sim, s.updated_real" + quelle + " ORDER BY c.rowid ASC LIMIT ?"',
        "Fallliste älteste zuerst",
    ),
    ("M12", "Vertrag", API + "daten.py", "LIMIT_MAX = 500", "LIMIT_MAX = 5000", "limit bis 5000 erlaubt"),
    (
        "M13",
        "nur lesen",
        API + "daten.py",
        '?mode=ro"\n    db = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S, isolation_level=None)\n    db.row_factory = sqlite3.Row\n    db.execute("PRAGMA query_only=ON")',
        '?mode=rw"\n    db = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S, isolation_level=None)\n    db.row_factory = sqlite3.Row\n    db.execute("PRAGMA query_only=OFF")',
        "SQLite-Verbindung schreibbar (mode=rw, query_only aus)",
    ),
    (
        "M14",
        "nur lesen",
        API + "app.py",
        'if scope["type"] == "http" and scope["method"] not in self.ERLAUBT:',
        'if scope["type"] == "http" and scope["method"] not in (*self.ERLAUBT, "POST"):',
        "Sperrschicht lässt POST zum Routing durch",
    ),
    (
        "M15",
        "nur lesen",
        API + "lesen.py",
        '{"get", "mget", "hgetall", "xlen", "xinfo_groups", "xpending", "xrange", "xrevrange", "zcard"}',
        '{"get", "mget", "hgetall", "xlen", "xinfo_groups", "xpending", "xrange", "xrevrange", "zcard", "set", "delete"}',
        "Redis-Fassade erlaubt zusätzlich set und delete",
    ),
    (
        "M16",
        "B16-4",
        API + "app.py",
        '"ausgefallen": len(registry.agents) - aktiv,',
        '"ausgefallen": 0,',
        "overview.agents.ausgefallen immer 0",
    ),
    (
        "M17",
        "B16-11",
        UI,
        'if (Math.abs(s) < 5 || (s < 0 && !future)) return "gerade eben";',
        'if (Math.abs(s) < 5) return "gerade eben";',
        "Oberfläche: Zeit in der Zukunft wird wieder als „in … s“ gezeigt",
    ),
    (
        "M18",
        "B16-5",
        UI,
        'if (err.name === "HttpError" && err.status >= 500) noteFailure(path, err.text);',
        'if (err.name === "HttpError" && err.status >= 600) noteFailure(path, err.text);',
        "Oberfläche: HTTP 503 eines Teilbereichs macht die Übersicht nicht mehr zur Störung",
    ),
    (
        "M19",
        "B16-6",
        UI,
        'if (art === "agent.restarted") return { kind: "warn", sym: "↻", label: "Neustart" };',
        'if (art === "agent.restarted") return { kind: "info", sym: "↻", label: "Neustart" };',
        "Oberfläche: Neustart-Meldung macht die Befundzeile nicht mehr „Auffällig“",
    ),
    (
        "M20",
        "XSS",
        UI,
        'else if (key === "text") el.textContent = String(val);',
        'else if (key === "text") el.innerHTML = String(val);',
        "Oberfläche: Texte werden als HTML eingesetzt",
    ),
]

ergebnisse = []
for nr, bezug, datei, alt, neu, text in MUTATIONEN:
    with open(datei, encoding="utf-8") as f:
        inhalt = f.read()
    if inhalt.count(alt) != 1:
        ergebnisse.append(
            (nr, bezug, datei, text, f"NICHT ANGEWENDET (Stelle {inhalt.count(alt)}-mal gefunden)", "")
        )
        continue
    try:
        with open(datei, "w", encoding="utf-8") as f:
            f.write(inhalt.replace(alt, neu))
        lauf = subprocess.run(TEST, capture_output=True, text=True, timeout=600)
    finally:
        subprocess.run(["git", "checkout", "--", datei], check=True)
    zeilen = [z for z in lauf.stdout.splitlines() if z.strip()]
    schluss = zeilen[-1] if zeilen else ""
    fehlgeschlagen = sorted(
        {z.split("::")[1].split(" ")[0] for z in zeilen if z.startswith("FAILED ") and "::" in z}
    )
    urteil = "bemerkt" if lauf.returncode != 0 else "NICHT bemerkt"
    ergebnisse.append(
        (
            nr,
            bezug,
            datei,
            text,
            urteil,
            (", ".join(fehlgeschlagen[:4]) + " | " if fehlgeschlagen else "") + schluss,
        )
    )
    print(nr, urteil, schluss, file=sys.stderr, flush=True)

print(
    "| Nr. | Bezug | Datei | Mutation | Suite | Fehlgeschlagene Tests / Schlusszeile |\n|---|---|---|---|---|---|"
)
for e in ergebnisse:
    print("| " + " | ".join(e) + " |")
print(f"\nbemerkt: {sum(1 for e in ergebnisse if e[4] == 'bemerkt')} von {len(ergebnisse)}")
