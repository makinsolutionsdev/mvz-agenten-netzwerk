"""NP06 (Nachprüfer Wissen): Messungen. Diese Funktionen behaupten nichts, sie geben Zahlen aus
(`MESSUNG <name>: <json>`). Ausführen: `sh docs/pruefung/phase2/b06/nach/lauf.sh messung` (Bericht: `../nachpruefung.md`).
"""

from __future__ import annotations

import json
import random
import re
import shutil
import sqlite3
import time
import unicodedata
from collections import Counter

from src.agents.fallstrom import gen_abrechnung
from src.agents.fallstrom import gen_ueberweisung_diktat as gen_ud
from src.knowledge import regeln, schema
from src.knowledge import tools as t


def _aus(name: str, wert) -> None:
    print(f"\nMESSUNG {name}: {json.dumps(wert, ensure_ascii=False, sort_keys=True)}")


def _rows(sql: str, *params):
    return schema.connect().execute(sql, params).fetchall()


def test_messung_wortzahlen_und_mengen():
    _aus("wortzahlen", {b: len(regeln.load(b).split()) for b in regeln.BEREICHE})
    _aus("mengen", {tab: _rows(f"SELECT count(*) FROM {tab}")[0][0] for tab in schema.TABELLEN})


def test_messung_folgen_des_zeichengenauen_namensvergleichs():
    """Was der Vergleich nach B06-3 nicht mehr findet (kein Urteil, nur Bestand)."""
    proben = {
        "zerlegte Form (NFD) Gynäkologie": unicodedata.normalize("NFD", "Gynäkologie"),
        "zerlegte Form (NFD) Orthopädie": unicodedata.normalize("NFD", "Orthopädie"),
        "Gynaekologie": "Gynaekologie",
        "GYNÄKOLOGIE": "GYNÄKOLOGIE",
        "Kardiologie + weiches Trennzeichen": "Kardio­logie",
        "Kardiologie + geschütztes Leerzeichen am Rand": " Kardiologie ",
        "Kardiologie + Nullbreite am Rand": "​Kardiologie",
        "Kardiologie + BOM am Rand": "﻿Kardiologie",
    }
    _aus(
        "fachrichtung_suchen",
        {k: t.fachrichtung_suchen(v).get("gefunden", "fehler") for k, v in proben.items()},
    )
    regionen = {
        "Süd": "Süd",
        "süd": "süd",
        "SÜD": "SÜD",
        "Süd zerlegt (NFD)": unicodedata.normalize("NFD", "Süd"),
        "Sued": "Sued",
        "Sud": "Sud",
    }
    _aus(
        "standort_suchen_region",
        {k: ("fehler" if "fehler" in t.standort_suchen("HAUS", v) else "ok") for k, v in regionen.items()},
    )


def test_messung_was_als_leerraum_am_rand_abgeschnitten_wird():
    """`str.strip()` schneidet mehr ab als das Leerzeichen. Bestand: Welche Randzeichen führen dazu,
    dass ein Code trotzdem gefunden wird?"""
    zeichen = {
        "U+0020 Leerzeichen": " ",
        "U+0009 Tab": "\t",
        "U+000A Zeilenumbruch": "\n",
        "U+001F Trennzeichen": "\x1f",
        "U+0085 NEL": "\x85",
        "U+00A0 geschütztes Leerzeichen": " ",
        "U+2003 Geviert": " ",
        "U+3000 ideografisch": "　",
        "U+200B Nullbreite": "​",
        "U+FEFF BOM": "﻿",
        "U+0000 NUL": "\x00",
    }
    _aus(
        "randzeichen_icd_lookup_gefunden",
        {k: t.icd_lookup("I10.9" + z).get("gefunden") for k, z in zeichen.items()},
    )
    _aus(
        "randzeichen_diagnose_erfuellt",
        {k: t.diagnose_pruefen("91011", ["I20.9" + z])["erfuellt"] for k, z in zeichen.items()},
    )


def _baut(tmp_path, tabelle: str, aendern) -> str:
    ziel = tmp_path / f"k{random.random()}"
    shutil.copytree(schema.DATA_DIR, ziel)
    pfad = ziel / f"{tabelle}.json"
    inhalt = json.loads(pfad.read_text(encoding="utf-8"))
    aendern(inhalt[1:])
    pfad.write_text(json.dumps(inhalt, ensure_ascii=False), encoding="utf-8")
    alt = schema.DATA_DIR
    schema.DATA_DIR = ziel
    try:
        schema.build(sqlite3.connect(":memory:"))
        return "angenommen"
    except schema.WissensbasisFehler:
        return "abgelehnt"
    finally:
        schema.DATA_DIR = alt


def _setze(schluessel, wert, feld, neu):
    def aendern(zeilen):
        (zeile,) = [z for z in zeilen if z[schluessel] == wert]
        zeile[feld] = neu

    return aendern


def test_messung_was_build_annimmt(tmp_path):
    """Grenzen der Durchsetzung in `build`: Bestand, kein Urteil."""
    icd = {
        "Katalogwendung mit Leerzeichen: o. n. A.": "Beispiel: Bluthochdruck o. n. A.",
        "Katalogwendung umschrieben: nicht naeher bezeichnet": "Beispiel: Bluthochdruck, nicht naeher bezeichnet",
        "Katalogwendung abgekürzt: n.n.bez.": "Beispiel: Bluthochdruck n.n.bez.",
        "Katalogwendung: andernorts nicht klassifiziert": "Beispiel: Bluthochdruck, andernorts nicht klassifiziert",
        "Katalogwendung: nicht näher  bezeichnet (zwei Leerzeichen)": "Beispiel: Bluthochdruck, nicht näher  bezeichnet",
        "Fachwort hinter dem Kennwort": "Beispiel: Fachwort Fachwort",
        "nur ein Zeichen Text": "Beispiel: x",
    }
    _aus(
        "build_icd_bezeichnung",
        {k: _baut(tmp_path, "icd", _setze("code", "I10.9", "bezeichnung", v)) for k, v in icd.items()},
    )
    sonst = {
        "icd.code klein geschrieben": ("icd", _setze("code", "J06.9", "code", "j06.9")),
        "icd.code mit Leerzeichen am Rand": ("icd", _setze("code", "J06.9", "code", "J06.9 ")),
        "icd.code leer": ("icd", _setze("code", "J06.9", "code", "")),
        "icd.kapitel leer": ("icd", _setze("code", "J06.9", "kapitel", "")),
        "ebm.bezeichnung leer": ("ebm", _setze("code", "90010", "bezeichnung", "")),
        "ebm.code als Zahl": ("ebm", _setze("code", "90010", "code", 90010)),
        "ebm.punkte als Text": ("ebm", _setze("code", "90010", "punkte", "60")),
        "fachrichtung.name leer": ("fachrichtung", _setze("code", "KARD", "name", "")),
        "fachrichtung.name doppelt (anders geschrieben)": (
            "fachrichtung",
            _setze("code", "KARD", "name", "ORTHOPÄDIE"),
        ),
        "fachrichtung.name gleich fremdem Code": ("fachrichtung", _setze("code", "KARD", "name", "URO")),
        "standort.ort Kennwort als Wortteil (Testorf)": ("standort", _setze("code", "S01", "ort", "Testorf")),
        "standort.ort Kennwort als Wortteil (Demonstranten)": (
            "standort",
            _setze("code", "S01", "ort", "Demonstranten"),
        ),
        "standort.name nur Kennwort": ("standort", _setze("code", "S01", "name", "synthetisch")),
        "zwei Standorte in einer Region": ("standort", _setze("code", "S02", "region", "Nord")),
        "ausschluss.grund leer": ("ebm_ausschluss", lambda z: z[0].__setitem__("grund", "")),
        "ueberweisungsregel.hinweis leer": (
            "ueberweisungsregel",
            _setze("fachrichtung_code", "URO", "hinweis", ""),
        ),
    }
    _aus("build_sonstige", {k: _baut(tmp_path, tab, fn) for k, (tab, fn) in sonst.items()})


def test_messung_praefix_einfach_gegen_punktgrenze():
    """Die Generatoren vergleichen mit einfachem Wortanfang (`startswith(praefix)`), das Tool auf der
    Punktgrenze und nur mit hinterlegten Codes. Unterscheiden sich die Treffermengen in den Daten?"""
    icd = [r[0] for r in _rows("SELECT code FROM icd")]
    paare = _rows("SELECT ebm_code, icd_praefix FROM ebm_diagnose")
    einfach = {(e, c) for e, p in paare for c in icd if c.startswith(p)}
    punkt = {(e, c) for e, p in paare for c in icd if c == p or c.startswith(p + ".")}
    _aus(
        "praefix_treffer",
        {"einfach": len(einfach), "punktgrenze": len(punkt), "unterschied": sorted(einfach ^ punkt)},
    )


def test_messung_listen_laufzeit():
    start = time.perf_counter()
    t.ausschluss_pruefen(["90010"] * 10_000)
    eins = time.perf_counter() - start
    start = time.perf_counter()
    t.diagnose_pruefen("91011", [f"I{i % 100:02d}.9" for i in range(10_000)])
    zwei = time.perf_counter() - start
    _aus(
        "laufzeit_10000_rohe_eintraege_ms",
        {"ausschluss_pruefen": round(eins * 1000, 1), "diagnose_pruefen": round(zwei * 1000, 1)},
    )


async def test_messung_bezeichnungen_in_den_generatoren(ctx):
    """Hinweis in T23: „Bezeichnungstexte in den Generatoren weichen von icd.json ab“."""
    icd = {r["code"]: r["bezeichnung"] for r in _rows("SELECT code, bezeichnung FROM icd")}
    kerne = {b.removeprefix("Beispiel:").strip() for b in icd.values()}

    # gen-abrechnung: Bezeichnung in den Fakten für die Notiz und im Bausteintext
    gleich = nur_kern = anders = 0
    notiz_mit_kennwort = 0
    for nummer in range(600):
        fakten = gen_abrechnung.erzeuge_fakten(random.Random(nummer), "2026-Q3")
        sicht = gen_abrechnung.notiz_fakten(fakten.payload)
        for d in sicht["diagnosen"]:
            if d["bezeichnung"] == icd[d["code"]]:
                gleich += 1
            elif "Beispiel: " + d["bezeichnung"] == icd[d["code"]]:
                nur_kern += 1
            else:
                anders += 1
        notiz_mit_kennwort += "Beispiel:" in gen_abrechnung.notiz_aus_bausteinen(sicht)
    _aus(
        "gen_abrechnung_600_faelle",
        {
            "bezeichnung_woertlich_wie_icd_json": gleich,
            "ohne_vorsatz_Beispiel": nur_kern,
            "anderer_text": anders,
            "notizen_mit_Beispiel:": notiz_mit_kennwort,
        },
    )

    # gen-ueberweisung-diktat: 600 Entwürfe über build (Mock)
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    gen = gen_ud.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    zaehler: Counter[str] = Counter()
    beispiele: dict[str, str] = {}
    for nummer in range(1, 601):
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        typ = entwurf.case_type
        zaehler[f"{typ}: Fälle"] += 1
        payload = entwurf.payload
        if typ == "ueberweisung":
            diagnose = payload.get("diagnose") or ""
            if diagnose.removeprefix("V. a. ") in icd.values():
                zaehler["ueberweisung: Feld diagnose wörtlich wie icd.json (mit Vorsatz „Beispiel: “)"] += 1
                beispiele.setdefault("ueberweisung.diagnose", diagnose)
            elif diagnose.removeprefix("V. a. ") in kerne:
                zaehler["ueberweisung: Feld diagnose ohne Vorsatz"] += 1
            elif diagnose:
                zaehler["ueberweisung: Feld diagnose anderer Text (Lücke/Platzhalter)"] += 1
            if diagnose.startswith("V. a. Beispiel:"):
                zaehler["ueberweisung: Feld diagnose beginnt mit „V. a. Beispiel:“"] += 1
            if re.search(r"im (Diktat|Fall) ", diagnose):
                zaehler["ueberweisung: Feld diagnose verweist auf „im Diktat“/„im Fall“"] += 1
        else:
            text = payload["freitext"]
            treffer = [b for b in icd.values() if b in text]
            if treffer:
                zaehler[
                    "arztbrief: Freitext enthält Bezeichnung wörtlich wie icd.json (mit „Beispiel: “)"
                ] += 1
                beispiele.setdefault(
                    "arztbrief.freitext_zeile", next(z for z in text.splitlines() if "Beispiel:" in z)
                )
            if any(k in text for k in kerne) and not treffer:
                zaehler["arztbrief: Freitext enthält Bezeichnung nur ohne Vorsatz"] += 1
            if "Beispiel:" in text:
                zaehler["arztbrief: Freitext enthält „Beispiel:“"] += 1
            if "freitext:ersatz" in entwurf.marker:
                zaehler["arztbrief: Marker freitext:ersatz"] += 1
    _aus("gen_ueberweisung_diktat_600_entwuerfe", dict(zaehler))
    _aus("gen_ueberweisung_diktat_beispiele", beispiele)


def test_messung_harte_regeln_ziffernfolgen_und_namen():
    """Lange Ziffernfolgen (mögliche Kassen-, Betriebsstätten-, Telefonnummern) in Wissensdaten und
    Regeltexten; Kennzeichnung je Datei."""
    funde = {}
    for pfad in sorted(schema.DATA_DIR.glob("*.json")):
        text = pfad.read_text(encoding="utf-8")
        funde[pfad.name] = {
            "ziffernfolgen_ab_6": sorted(set(re.findall(r"\d{6,}", text))),
            "hinweis": json.loads(text)[0]["_hinweis"][:60],
            "mail_oder_url": bool(re.search(r"@|https?://|www\.", text)),
        }
    for bereich in regeln.BEREICHE:
        text = regeln.load(bereich)
        funde[f"{bereich}.md"] = {
            "ziffern": sorted(set(re.findall(r"\d+", text))),
            "erste_zeile": text.splitlines()[0][:60],
            "mail_oder_url": bool(re.search(r"@|https?://|www\.", text)),
        }
    _aus("harte_regeln", funde)
    _aus("standorte", [tuple(r) for r in _rows("SELECT code, name, ort, region FROM standort")])
    _aus(
        "ebm_bezeichnungen_mit_Beispiel",
        _rows("SELECT count(*) FROM ebm WHERE bezeichnung LIKE 'Beispiel%'")[0][0],
    )


def test_messung_threads_auf_gemeinsamer_verbindung():
    """NP06-1: Wie viele Lookups scheitern oder liefern Falsches, wenn mehrere Threads die eine
    Verbindung aus `schema.connect()` benutzen? Je Thread 400 Durchläufe mit sechs Lookups."""
    import sys
    import threading

    aufrufe = {
        "ebm_lookup": lambda: t.ebm_lookup("96020"),
        "icd_lookup": lambda: t.icd_lookup("Z34.9"),
        "ausschluss_pruefen": lambda: t.ausschluss_pruefen(["90100", "90101", "90102"]),
        "diagnose_pruefen": lambda: t.diagnose_pruefen("91020", ["I25.9", "I48.9", "X"]),
        "fachrichtung_suchen": lambda: t.fachrichtung_suchen("gynäkologie"),
        "standort_suchen": lambda: t.standort_suchen("URO", "Nord"),
    }
    erwartet = {name: fn() for name, fn in aufrufe.items()}
    ergebnis = {}
    for anzahl_threads in (1, 2, 16):
        zaehler: Counter[str] = Counter()
        sperre = threading.Lock()

        def arbeit(zaehler=zaehler, sperre=sperre):
            lokal: Counter[str] = Counter()
            for _ in range(400):
                for name, fn in aufrufe.items():
                    lokal["aufrufe"] += 1
                    try:
                        if fn() != erwartet[name]:
                            lokal[f"falsches Ergebnis ohne Ausnahme: {name}"] += 1
                    except Exception as exc:  # noqa: BLE001
                        lokal[f"Ausnahme {type(exc).__name__}: {str(exc)[:60]}"] += 1
            with sperre:
                zaehler.update(lokal)

        threads = [threading.Thread(target=arbeit) for _ in range(anzahl_threads)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
        ergebnis[f"{anzahl_threads} Threads"] = dict(zaehler)
    _aus("threads", ergebnis)
    _aus(
        "sqlite",
        {
            "python": sys.version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "threadsafety": sqlite3.threadsafety,
        },
    )
    assert {name: fn() for name, fn in aufrufe.items()} == erwartet  # danach wieder in Ordnung?
