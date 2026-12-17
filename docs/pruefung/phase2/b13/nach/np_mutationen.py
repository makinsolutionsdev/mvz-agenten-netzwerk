"""Nachprüfung B13: Mutationsprobe für die Stellen der Nacharbeit (Dateisperre, Überspringen,
Engine-Rückstau, Vorquartal, Pseudonym, Zusatzfelder, Vornamen).

Läuft im Container auf einer Kopie (`/tmp/app`); der Worktree wird nie verändert. Je Mutation genau eine
Ersetzung, dann die Tests der Autoren zu diesen Stellen (`SUITE`), danach wird die Datei aus `/app`
zurückkopiert. Aufruf: python np_mutationen.py [N1 N2 ...]
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

KOPIE, QUELLE = "/tmp/app", "/app"  # noqa: S108 - Kopie im Container
B = "src/agents/fallstrom/basis.py"
K = "src/core/agent.py"
T = "src/agents/fallstrom/gen_termin.py"
U = "src/agents/fallstrom/gen_ueberweisung_diktat.py"
A = "src/agents/fallstrom/gen_abrechnung.py"
# Tests der Autoren und des Leads zu Basis, Kern-Rückstau und Generatoren. Die ganze Suite läuft in der
# Kopie nicht grün (`tests/test_hooks.py` braucht `.claude/`, das die Kopie auslässt).
# Mit NP_SUITE (Argumente durch "|" getrennt) laufen stattdessen andere Tests, z. B. die des Nachprüfers.
SUITE = [teil for teil in os.environ.get("NP_SUITE", "").split("|") if teil] or [
    "tests/fallstrom",
    "tests/betrieb/test_backpressure.py",
    "tests/test_agent.py",
    "tests/test_kern_b09.py",
    "tests/test_bus_store.py",
    "tests/nachpruefung",
]

MUTATIONEN = [
    ("N1 Dateisperre entfernt", B, "fcntl.flock(fd, fcntl.LOCK_EX)", "pass"),
    ("N2 kein Zeilenende vor abgerissener Zeile", B, 'data = b"\\n" + data', "pass"),
    (
        "N3 Engine-Rückstau zählt nicht",
        K,
        'worst = await self.bus.backlog(EVENTS, group_name("engine"))',
        "worst = 0",
    ),
    ("N4 Überspringen abgeschaltet", B, "while skipped < 100_000 and", "while False and"),
    (
        "N5 Überspringen prüft die eigene statt der nächsten Nummer (Lücke nach Absturzfall)",
        B,
        "ctx.store.get_case(self.case_id_for(index + 1)) is not None:",
        "ctx.store.get_case(self.case_id_for(index)) is not None:",
    ),
    (
        "N6 nach dem Überspringen wird nicht weitergezählt",
        B,
        "await ctx.redis.eval(_ADVANCE_LUA, 1, counter_key(self.name), index)\n            index += 1",
        "await ctx.redis.eval(_ADVANCE_LUA, 1, counter_key(self.name), index)",
    ),
    (
        "N7 Quartal der Uhr statt Vorquartal",
        A,
        "erzeuge_fakten(rng, vorquartal(self.ctx.clock.quarter()), w)",
        "erzeuge_fakten(rng, self.ctx.clock.quarter(), w)",
    ),
    (
        "N8 Fenster = wirkliche Quartalslänge (Fall n hängt wieder am Quartal)",
        A,
        "start, tage_im_quartal = quartal_tage(quartal)[0], FENSTER_TAGE",
        "start, tage_im_quartal = quartal_tage(quartal)",
    ),
    (
        "N9 Vorquartal von Q1 bleibt im selben Jahr",
        A,
        'return f"{jahr - 1}-Q4" if nummer == 1',
        'return f"{jahr}-Q4" if nummer == 1',
    ),
    ("N10 Fenster 92 Tage (Leistung im Folgequartal möglich)", A, "FENSTER_TAGE = 90", "FENSTER_TAGE = 92"),
    (
        "N11 soll.quartal weicht vom payload ab",
        A,
        '"quartal": quartal,\n        "fehler": fehler,',
        '"quartal": vorquartal(quartal),\n        "fehler": fehler,',
    ),
    (
        "N12 soll.pii fehlt bei Abrechnung",
        A,
        '        "pii": [],  # Abrechnungsfälle tragen nur ein Pseudonym\n',
        "",
    ),
    (
        "N13 Pseudonym wieder gewürfelt",
        U,
        '"pseudonym": f"SYN-P-U{index:06d}",',
        '"pseudonym": f"SYN-P-U{rng.randrange(10**6):06d}",',
    ),
    (
        "N14 Ausgabemodell von B11 nimmt Zusatzfelder an",
        U,
        '    model_config = ConfigDict(extra="forbid")\n\n    text: str',
        "    model_config = ConfigDict()\n\n    text: str",
    ),
    (
        "N15 Fachname als Literal statt aus der Wissensbasis",
        U,
        'wunsch = rng.choice([wissen()[fach]["name"], *bausteine["wunsch"]])',
        'wunsch = rng.choice(["Kardiologie", *bausteine["wunsch"]])',
    ),
    ("N16 gebräuchlicher Vorname", T, 'VORNAMEN_W = ("Mustrid",', 'VORNAMEN_W = ("Anna",'),
    (
        "N17 Rückstau-Pause meldet nichts im Status",
        B,
        'self._set("bereit", "Backpressure: Einspeisung pausiert")',
        "pass",
    ),
    (
        "N18 abgerissene Zeile: Prüfung am falschen Byte",
        B,
        "os.pread(fd, 1, size - 1)",
        "os.pread(fd, 1, 0)",
    ),
]


def lauf() -> tuple[bool, str]:
    ergebnis = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-q", "-x", *SUITE, "-p", "no:cacheprovider"],
        cwd=KOPIE, capture_output=True, text=True, timeout=400, check=False,
    )  # fmt: skip
    zeilen = ergebnis.stdout.strip().splitlines()
    rot = next((z for z in zeilen if z.startswith(("FAILED", "ERROR"))), "")
    return ergebnis.returncode == 0, f"{zeilen[-1] if zeilen else ''} {rot}"[:260]


def main() -> None:
    auswahl = sys.argv[1:]
    if "ohne-ausgang" not in auswahl:
        gruen, text = lauf()
        print(f"Ausgangsstand: {'grün' if gruen else 'ROT'} ({text})", flush=True)
        if not gruen:
            sys.exit("Ausgangsstand nicht grün, Probe wäre wertlos")
    bemerkt = gelaufen = 0
    for name, datei, alt, neu in MUTATIONEN:
        if auswahl and name.split()[0] not in auswahl:
            continue
        pfad = f"{KOPIE}/{datei}"
        with open(pfad, encoding="utf-8") as handle:
            quelle = handle.read()
        if quelle.count(alt) != 1:
            print(f"{name}: UNGÜLTIG (Muster {quelle.count(alt)}x gefunden)", flush=True)
            continue
        with open(pfad, "w", encoding="utf-8") as handle:
            handle.write(quelle.replace(alt, neu))
        try:
            gruen, text = lauf()
        except subprocess.TimeoutExpired:
            gruen, text = False, "Zeitgrenze (Tests hängen)"
        shutil.copyfile(f"{QUELLE}/{datei}", pfad)
        gelaufen += 1
        bemerkt += not gruen
        print(f"{name}: {'NICHT BEMERKT' if gruen else 'BEMERKT'} ({text})", flush=True)
    print(f"Summe: {bemerkt} von {gelaufen} Mutationen bemerkt", flush=True)


if __name__ == "__main__":
    main()
