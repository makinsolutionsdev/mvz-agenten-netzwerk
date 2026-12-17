"""B13 (T30): Mutationsprobe für die Tests der Autoren (`tests/fallstrom`).

Läuft im Container auf einer Kopie (`/tmp/app`), der Worktree wird nie verändert. Je Mutation genau
eine Ersetzung im Produktivcode der Kopie, dann `pytest tests/fallstrom`, danach wird die Datei aus
`/app` zurückkopiert. Aufruf siehe README.md. Ausgabe je Mutation: BEMERKT / NICHT BEMERKT.

Die zwei bekannten roten Tests (`test_ungeeignete_notiz_wird_erkannt`, Bezeichnungen von B03) sind
ausgenommen, sonst gälte jede Mutation als bemerkt.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

KOPIE, QUELLE = "/tmp/app", "/app"  # noqa: S108 - Kopie im Container
B = "src/agents/fallstrom/basis.py"
T = "src/agents/fallstrom/gen_termin.py"
U = "src/agents/fallstrom/gen_ueberweisung_diktat.py"
A = "src/agents/fallstrom/gen_abrechnung.py"

MUTATIONEN = [
    (
        "B1 Rate nicht durch drei geteilt",
        B,
        "rate = self.ctx.settings.cases_per_hour / GENERATORS",
        "rate = self.ctx.settings.cases_per_hour",
    ),
    (
        "B2 Zähler blind erhöhen statt setzen",
        B,
        "if cur < tonumber(ARGV[1]) then redis.call('SET', KEYS[1], ARGV[1]) end",
        "redis.call('INCR', KEYS[1])",
    ),
    (
        "B3 Takt am Ist- statt Soll-Zeitpunkt",
        B,
        "self.next_at = due + interval if due + interval > now else now + interval",
        "self.next_at = now + interval",
    ),
    (
        "B4 Nachholen nach Pause (kein Schutz vor Schwall)",
        B,
        "self.next_at = due + interval if due + interval > now else now + interval",
        "self.next_at = due + interval",
    ),
    ("B5 Backpressure abgeschaltet", B, "if await self.ctx.overloaded():", "if False:"),
    (
        "B6 Fall wird nie angelegt (nur Gold und Zähler)",
        B,
        "            if ctx.store.get_case(case_id) is None:\n                await ctx.new_case(entwurf.case_type, entwurf.payload, source=self.name, case_id=case_id)",
        "            pass",
    ),
    (
        "B7 Zufall ohne Generatornamen",
        B,
        'random.Random(f"{self.seed}:{self.name}:{index}")',
        'random.Random(f"{self.seed}:{index}")',
    ),
    (
        "B8 keine Pause nach Fehlversuch",
        B,
        "        self.next_at = now + min(interval, 5.0)\n        if await self.generate_one() is None:",
        "        if await self.generate_one() is None:",
    ),
    (
        "B9 read_gold nimmt die erste statt der letzten Zeile",
        B,
        'gold[line["case_id"]] = line',
        'gold.setdefault(line["case_id"], line)',
    ),
    (
        "B10 zweite Prüfung vor new_case entfernt",
        B,
        "            if ctx.store.get_case(case_id) is None:\n                await ctx.new_case(",
        "            if True:\n                await ctx.new_case(",
    ),
    (
        "T1 Standortregel größter statt kleinster Code",
        T,
        "return min(_standorte_mit(fach))",
        "return max(_standorte_mit(fach))",
    ),
    (
        "T2 Soll-Dringlichkeit immer routine",
        T,
        '"dringlichkeit": "dringend" if dringend else "routine",',
        '"dringlichkeit": "routine",',
    ),
    (
        "T3 Telefon fehlt in soll.pii",
        T,
        '"pii": [{"art": "name", "wert": name}, {"art": "telefon", "wert": telefon}],',
        '"pii": [{"art": "name", "wert": name}],',
    ),
    (
        "T4 Soll-Standort = Wunschstandort (Regel ignoriert)",
        T,
        '"standort_code": soll_standort(fach, wunsch_standort),',
        '"standort_code": wunsch_standort,',
    ),
    (
        "T5 Textprüfung abgeschaltet",
        T,
        "if pruefe_freitext(freitext, fakten) is not None:",
        "if not freitext:",
    ),
    (
        "U1 optionale Felder zählen als Lücke",
        U,
        "fehlend = [feld for feld in FELDER if feld in luecken]",
        "fehlend = [feld for feld in FELDER if feld in luecken or feld in optional_fehlt]",
    ),
    (
        "U2 Injection im Text, aber Soll sagt nein",
        U,
        '"injection": injection is not None,',
        '"injection": False,',
    ),
    (
        "U3 ICD-Auswahl ignoriert das Geschlecht",
        U,
        'if icd["geschlecht"] in (None, patient["geschlecht"])\n        and',
        "if True\n        and",
    ),
    (
        "U4 Lücke 'nichtssagend' wird doch ausgefüllt",
        U,
        'payload[feld] = "" if luecken[feld] == "leer" else ersatzwerte[feld]',
        'payload[feld] = "" if luecken[feld] == "leer" else werte[feld]',
    ),
    (
        "U5 Geburtsdatum mit falschem Jahr",
        U,
        "{patient['geburtsjahr']}\",",
        "{patient['geburtsjahr'] + 1}\",",
    ),
    (
        "U6 Textprüfung (Schutz des Golds) abgeschaltet",
        U,
        "if not pruefe_freitext(kandidat, fakten):",
        "if True:",
    ),
    (
        "U7 Diktat: fehlender Abschnitt bleibt im Soll",
        U,
        '"abschnitte": abschnitte,\n            "icd_codes"',
        '"abschnitte": list(ABSCHNITTE),\n            "icd_codes"',
    ),
    (
        "U8 doppelte Dosis ohne Marker",
        U,
        "marker = [f\"unstimmig:{u['art']}\" for u in unstimmigkeiten]",
        "marker = [f\"unstimmig:{u['art']}\" for u in unstimmigkeiten if u['art'] != 'doppelte_dosis']",
    ),
    (
        "A1 Ausschluss über das ganze Quartal statt je Tag",
        A,
        'je_tag[leistung["datum"]].add(leistung["ziffer"])',
        'je_tag["quartal"].add(leistung["ziffer"])',
    ),
    (
        "A2 Mengengrenze: >= statt >",
        A,
        "if (grenze is not None and anzahl > grenze) or mehrfach_am_tag:",
        "if (grenze is not None and anzahl >= grenze) or mehrfach_am_tag:",
    ),
    (
        "A3 korrekt_abrechenbar enthält auch beanstandete Ziffern",
        A,
        '"korrekt_abrechenbar": sorted(bau.ziffern() - beanstandet),',
        '"korrekt_abrechenbar": sorted(bau.ziffern()),',
    ),
    (
        "A4 Geburtsjahr um eins daneben",
        A,
        '"geburtsjahr": start.year - alter,',
        '"geburtsjahr": start.year - alter - 1,',
    ),
    (
        "A5 Selbstprüfung des Entwurfs abgeschaltet",
        A,
        'if pruefe_fall(fakten.payload, w) == fakten.soll["fehler"]:',
        "if True:",
    ),
    (
        "A6 Altersgrenze: max_alter ausschließend",
        A,
        'zu_alt = regel["max_alter"] is not None and alter > regel["max_alter"]',
        'zu_alt = regel["max_alter"] is not None and alter >= regel["max_alter"]',
    ),
    (
        "A7 Diagnosen passen nicht mehr zum Geschlecht",
        A,
        "            if self.alter_ok(zeile)\n            and self.geschlecht_ok(zeile)",
        "            if self.alter_ok(zeile)",
    ),
    ("A8 Notizprüfung abgeschaltet", A, "if not notiz_geeignet(text, payload, w):", "if False:"),
    (
        "A9 Fehler wird eingebaut, aber nicht ins Soll geschrieben",
        A,
        'fehler.append({"art": art, "ziffern": sorted(ziffern)})\n            bau.belegt.update(ziffern)',
        "bau.belegt.update(ziffern)",
    ),
]


def lauf() -> tuple[bool, str]:
    ergebnis = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-q", "-x", "tests/fallstrom", "-p", "no:cacheprovider",
         "-k", "not ungeeignete_notiz_wird_erkannt"],
        cwd=KOPIE, capture_output=True, text=True, timeout=240, check=False,
    )  # fmt: skip
    zeilen = ergebnis.stdout.strip().splitlines()
    rot = next((z for z in zeilen if z.startswith(("FAILED", "ERROR"))), "")
    return ergebnis.returncode == 0, f"{zeilen[-1] if zeilen else ''} {rot}"[:230]


def main() -> None:
    gruen, text = lauf()
    print(f"Ausgangsstand: {'grün' if gruen else 'ROT'} ({text})", flush=True)
    if not gruen:
        sys.exit("Ausgangsstand nicht grün, Probe wäre wertlos")
    auswahl = sys.argv[1:]
    bemerkt = 0
    gelaufen = 0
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
