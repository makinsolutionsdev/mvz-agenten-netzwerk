"""NP06 (Nachprüfer Wissen): eigene Tests zur Nacharbeit an B06-1 bis B06-10.

Die Tests behaupten die zugesagte Eigenschaft. Ein roter Test ist ein Befund. Sie gehören nicht zur
Suite. Der Dateiname beginnt absichtlich nicht mit `test_`, damit der Originalbefehl von B06 (der den
ganzen Ordner `b06` kopiert) sie nicht einsammelt. Ausführen:
`sh docs/pruefung/phase2/b06/nach/lauf.sh tests` (Bericht: `../nachpruefung.md`).
Alle Daten sind die synthetischen Beispieldaten des Repos.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import sqlite3
import threading
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from src.agents.fallstrom import gen_abrechnung, gen_termin
from src.knowledge import regeln, schema
from src.knowledge import tools as t
from src.knowledge.tools import lookups

ROOT = Path(schema.__file__).resolve().parents[2]
ZWSP, NBSP, BOM = "​", " ", "﻿"


def _rows(sql: str, *params):
    return schema.connect().execute(sql, params).fetchall()


def _bau_mit(tmp_path, monkeypatch, tabelle: str, aendern) -> sqlite3.Connection:
    """Baut eine Wissensbasis aus einer Kopie der Beispieldaten, in der `aendern(zeilen)` eine Tabelle
    verändert hat. `zeilen` ist die Liste ohne das Hinweisobjekt."""
    ziel = tmp_path / "k"
    shutil.copytree(schema.DATA_DIR, ziel)
    pfad = ziel / f"{tabelle}.json"
    inhalt = json.loads(pfad.read_text(encoding="utf-8"))
    kopf, zeilen = inhalt[0], inhalt[1:]
    neu = aendern(zeilen)
    pfad.write_text(
        json.dumps([kopf, *(zeilen if neu is None else neu)], ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(schema, "DATA_DIR", ziel)
    conn = sqlite3.connect(":memory:")
    schema.build(conn)
    return conn


def _setze(schluessel: str, wert, feld: str, neu):
    def aendern(zeilen):
        treffer = [z for z in zeilen if z[schluessel] == wert]
        assert len(treffer) == 1, (schluessel, wert, len(treffer))
        treffer[0][feld] = neu

    return aendern


# =====================================================================================================
# B06-1: diagnose_pruefen zählt nur hinterlegte Codes, auf Punktgrenze
# =====================================================================================================


def _varianten(praefix: str, hinterlegt: str) -> list[str]:
    return [
        praefix + "0",
        praefix + "00",
        praefix + ".777",
        praefix + "XYZ",
        praefix + " ",  # wird getrimmt → nackter Präfix
        praefix + ".",
        praefix + "..9",
        praefix + ".9" + ZWSP,
        ZWSP + hinterlegt,
        hinterlegt + ZWSP,
        hinterlegt + BOM,
        hinterlegt.lower(),
        hinterlegt + "0",
        hinterlegt + ".0",
        hinterlegt.replace(".", ","),
        hinterlegt.replace(".", " ."),
        hinterlegt + "' OR '1'='1",
        hinterlegt + "%",
        "%",
        "_" * len(hinterlegt),
        praefix + "%",
        hinterlegt + "\x00",
        hinterlegt + "\n" + hinterlegt,
        "Ｉ" + hinterlegt[1:],  # vollbreiter Buchstabe
        unicodedata.normalize("NFKD", hinterlegt) + "́",
    ]


def test_np_b06_1_nicht_hinterlegter_code_erfuellt_keine_pflicht_alle_ziffern():
    """Für JEDE Ziffer mit Diagnosepflicht und JEDES Präfix: Abwandlungen, die nicht in `icd` stehen,
    erfüllen die Pflicht nicht und stehen nicht in `passende`."""
    hinterlegte = {r[0] for r in _rows("SELECT code FROM icd")}
    verstoesse, geprueft = [], 0
    for (ebm,) in _rows("SELECT code FROM ebm WHERE diagnose_pflicht=1"):
        for (praefix,) in _rows("SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code=?", ebm):
            echte = [c for c in hinterlegte if c == praefix or c.startswith(praefix + ".")]
            assert echte, (ebm, praefix)
            for variante in _varianten(praefix, echte[0]):
                if variante.strip() in hinterlegte:
                    continue  # nach dem dokumentierten Trimmen ein echter Code
                geprueft += 1
                ergebnis = t.diagnose_pruefen(ebm, [variante])
                if "fehler" in ergebnis:
                    continue
                if ergebnis["erfuellt"] is not False or ergebnis["passende"] != []:
                    verstoesse.append((ebm, variante, ergebnis))
    assert geprueft > 500
    assert verstoesse == []


def test_np_b06_1_zufallseingaben_halten_die_zusagen():
    """`passende` ⊆ hinterlegte Codes ∩ Punktgrenze; `unbekannt` = nicht hinterlegte; erfuellt ⇔ passende."""
    rng = random.Random(606)
    hinterlegte = sorted(r[0] for r in _rows("SELECT code FROM icd"))
    alphabet = "IEKMNGLZCRJ0123459. " + ZWSP + "%_'ikKK"
    ziffern = [r[0] for r in _rows("SELECT code FROM ebm")]
    for _ in range(4000):
        ebm = rng.choice(ziffern)
        codes = []
        for _ in range(rng.randint(0, 6)):
            wurf = rng.random()
            if wurf < 0.35:
                codes.append(rng.choice(hinterlegte))
            elif wurf < 0.7:
                basis = rng.choice(hinterlegte)
                stelle = rng.randrange(len(basis) + 1)
                codes.append(basis[:stelle] + rng.choice(alphabet) + basis[stelle:])
            else:
                codes.append("".join(rng.choice(alphabet) for _ in range(rng.randint(1, 7))))
        ergebnis = t.diagnose_pruefen(ebm, codes)
        if "fehler" in ergebnis:
            assert any(not c.strip() for c in codes), (codes, ergebnis)
            continue
        praefixe = [r[0] for r in _rows("SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code=?", ebm)]
        getrimmt = list(dict.fromkeys(c.strip() for c in codes))
        erwartet = [
            c for c in getrimmt if c in hinterlegte and any(c == p or c.startswith(p + ".") for p in praefixe)
        ]
        assert ergebnis["passende"] == erwartet, (ebm, codes, ergebnis)
        assert ergebnis["unbekannt"] == [c for c in getrimmt if c not in hinterlegte], (ebm, codes, ergebnis)
        assert ergebnis["erfuellt"] is (bool(erwartet) if ergebnis["pflicht"] else True)
        for code in ergebnis["passende"]:
            assert t.icd_lookup(code)["gefunden"] is True


def test_np_b06_1_punktgrenze_auch_bei_hinterlegten_nachbarn():
    """Eigene Datenbank: `I1`, `I100`, `I10X` sind hinterlegt, passen aber nicht auf Präfix `I10`."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(schema.SCHEMA_SQL)
    conn.execute("INSERT INTO ebm (code, bezeichnung, punkte, diagnose_pflicht) VALUES ('90001','x',1,1)")
    conn.execute("INSERT INTO ebm_diagnose VALUES ('90001','I10')")
    for code in ["I1", "I10", "I10.9", "I10.90", "I100", "I10X", "I11.0", "XI10.9"]:
        conn.execute("INSERT INTO icd (code, bezeichnung, kapitel) VALUES (?,?,?)", (code, "x", "x"))
    alle = ["I1", "I100", "I10X", "I11.0", "XI10.9", "I10.9", "I10", "I10.90", "I10.777"]
    ergebnis = t.diagnose_pruefen("90001", alle, conn=conn)
    assert ergebnis["passende"] == ["I10.9", "I10", "I10.90"]
    assert ergebnis["unbekannt"] == ["I10.777"]
    for code in ["I1", "I100", "I10X", "I11.0", "XI10.9", "I10.777"]:
        assert t.diagnose_pruefen("90001", [code], conn=conn)["erfuellt"] is False, code


def test_np_b06_1_ueber_die_tool_huelle_und_gemischt():
    fn = t.TOOLS["diagnose_pruefen"].fn
    ergebnis = fn({"ebm_code": "91011", "icd_codes": ["I20.777", "I200", "E11.9", "I20" + ZWSP]})
    assert ergebnis["erfuellt"] is False and ergebnis["passende"] == []
    assert ergebnis["unbekannt"] == ["I20.777", "I200", "I20" + ZWSP]
    ergebnis = fn({"ebm_code": "91011", "icd_codes": ["I20.777", "I25.9"]})
    assert ergebnis["erfuellt"] is True and ergebnis["passende"] == ["I25.9"]
    assert "hinterlegt" in t.TOOLS["diagnose_pruefen"].description


def test_np_b06_1_praefixe_aus_ebm_lookup_und_diagnose_pruefen_sind_dieselben():
    for (ebm,) in _rows("SELECT code FROM ebm WHERE diagnose_pflicht=1"):
        for praefix in t.ebm_lookup(ebm)["diagnose_praefixe"]:
            echte = [
                r[0]
                for r in _rows("SELECT code FROM icd")
                if r[0] == praefix or r[0].startswith(praefix + ".")
            ]
            assert echte and t.diagnose_pruefen(ebm, echte)["passende"] == echte, (ebm, praefix)


# =====================================================================================================
# B06-1 / B06-2: Soll des Abrechnungsgenerators gegen die Tools, gerechnet nach dem Wortlaut von
# abrechnung.md (Diagnosepflicht, Ausschluss je Tag, Alter = Quartalsjahr − Geburtsjahr, Doppelabrechnung)
# =====================================================================================================


def _befunde_nach_regeltext(payload: dict) -> list[dict]:
    alter = int(payload["quartal"][:4]) - payload["geburtsjahr"]
    je_tag: dict[str, set[str]] = defaultdict(set)
    summe: Counter[str] = Counter()
    zeilen: Counter[tuple[str, str]] = Counter()
    for leistung in payload["leistungen"]:
        je_tag[leistung["datum"]].add(leistung["ziffer"])
        summe[leistung["ziffer"]] += leistung["anzahl"]
        zeilen[(leistung["ziffer"], leistung["datum"])] += 1
    funde: set[tuple[str, tuple[str, ...]]] = set()
    for ziffer, anzahl in summe.items():
        ebm = t.ebm_lookup(ziffer)
        assert "fehler" not in ebm
        if not ebm["gefunden"]:
            funde.add(("unbekannte_ziffer", (ziffer,)))
            continue
        grenze = ebm["max_pro_quartal"]
        if (grenze is not None and anzahl > grenze) or any(
            n > 1 for (z, _), n in zeilen.items() if z == ziffer
        ):
            funde.add(("doppelabrechnung", (ziffer,)))
        person = t.alter_geschlecht_pruefen(ziffer, alter, payload["geschlecht"])
        for grund in person["gruende"]:
            funde.add(("alter" if grund.startswith("Alter") else "geschlecht", (ziffer,)))
        diagnose = t.diagnose_pruefen(ziffer, payload["diagnosen"])
        if diagnose["erfuellt"] is not True:
            funde.add(("diagnose_fehlt", (ziffer,)))
    for ziffern in je_tag.values():
        for konflikt in t.ausschluss_pruefen(sorted(ziffern))["konflikte"]:
            funde.add(("ausschluss", (konflikt["code_a"], konflikt["code_b"])))
    arten = list(gen_abrechnung.ARTEN)
    return [{"art": a, "ziffern": list(z)} for a, z in sorted(funde, key=lambda f: (arten.index(f[0]), f[1]))]


def test_np_b06_2_soll_des_generators_gleich_tools_nach_regeltext():
    abweichend, arten = [], Counter()
    for nummer in range(3000):
        fakten = gen_abrechnung.erzeuge_fakten(random.Random(nummer), "2026-Q3")
        assert fakten.payload["alter"] == int(fakten.payload["quartal"][:4]) - fakten.payload["geburtsjahr"]
        nach_text = _befunde_nach_regeltext(fakten.payload)
        for eintrag in fakten.soll["fehler"]:
            arten[eintrag["art"]] += 1
        if nach_text != fakten.soll["fehler"]:
            abweichend.append((nummer, fakten.soll["fehler"], nach_text))
    assert set(arten) == set(gen_abrechnung.ARTEN), arten  # jede Fehlerart kam vor
    assert abweichend == [], abweichend[:3]


def test_np_b06_2_regeltext_abrechnung_nennt_die_fuenf_punkte():
    text = regeln.load("abrechnung")
    for stelle in [
        "Codes, die das Tool unter „unbekannt“ nennt, begründen nichts",
        "weder ein Treffer noch ein „nicht gefunden“",
        "Ein Ausschluss gilt je Behandlungstag",
        "das Jahr des Leistungsquartals minus das Geburtsjahr",
        "häufiger vor, als die Mengengrenze aus `ebm_lookup` zulässt, oder dieselbe Ziffer steht in zwei Zeilen am selben Tag",
    ]:
        assert stelle in text, stelle


def test_np_b06_2_tool_verhalten_zum_regeltext_nicht_gefundener_code():
    """Der zweite Teil des roten Originaltests von B06, ohne den alten Wortlaut."""
    ergebnis = t.diagnose_pruefen("90110", ["E11.12345"])
    assert (
        ergebnis["erfuellt"] is False
        and ergebnis["passende"] == []
        and ergebnis["unbekannt"] == ["E11.12345"]
    )
    assert t.diagnose_pruefen("90110", ["E11.9"])["erfuellt"] is True


# =====================================================================================================
# B06-3: Namensvergleich ohne Unicode-Verwechslungszeichen
# =====================================================================================================


def _namen() -> list[str]:
    return [r[0] for r in _rows("SELECT name FROM fachrichtung")]


def test_np_b06_3_kein_fremdes_zeichen_gilt_als_gleich_ganzer_unicode_bereich():
    """Für jedes Zeichen, das in einem Fachrichtungsnamen oder einer Region vorkommt: Über alle
    Codepunkte gilt als gleich nur das Zeichen selbst und sein gewöhnliches Groß-/Klein-Gegenstück."""
    zeichen = sorted(set("".join(_namen()) + "".join(lookups.REGIONEN)))
    fremd = []
    for x in zeichen:
        erlaubt = {x, x.swapcase()}
        for nummer in range(0x110000):
            c = chr(nummer)
            if lookups._name_gleich(c, x) and c not in erlaubt:
                fremd.append((x, f"U+{nummer:04X}"))
    assert fremd == []


def _aehnliche(x: str) -> list[str]:
    """Zeichen, die über casefold oder Kompatibilitätsnormalform auf dasselbe hinauslaufen wie x."""
    ziel = x.casefold()
    treffer = []
    for nummer in range(0x110000):
        c = chr(nummer)
        if c in (x, x.swapcase()) or 0xD800 <= nummer <= 0xDFFF:
            continue
        if c.casefold() == ziel or unicodedata.normalize("NFKC", c).casefold() == ziel:
            treffer.append(c)
    return treffer


def test_np_b06_3_oeffentliche_suche_nimmt_keine_aehnlichen_zeichen():
    aehnlich = {x: _aehnliche(x) for x in set("".join(_namen()) + "".join(lookups.REGIONEN))}
    assert sum(len(v) for v in aehnlich.values()) > 100  # die Probe ist nicht leer
    angenommen, geprueft = [], 0
    for name in _namen():
        for stelle, x in enumerate(name):
            for c in aehnlich[x]:
                geprueft += 1
                ergebnis = t.fachrichtung_suchen(name[:stelle] + c + name[stelle + 1 :])
                if ergebnis.get("gefunden") is not False and set(ergebnis) != {"fehler"}:
                    angenommen.append((name, stelle, f"U+{ord(c):04X}"))
    for region in lookups.REGIONEN:
        for stelle, x in enumerate(region):
            for c in aehnlich[x]:
                geprueft += 1
                ergebnis = t.standort_suchen("HAUS", region[:stelle] + c + region[stelle + 1 :])
                if set(ergebnis) != {"fehler"}:
                    angenommen.append((region, stelle, f"U+{ord(c):04X}"))
    assert geprueft > 1000
    assert angenommen == []


def test_np_b06_3_gross_klein_geht_weiter():
    """Die Behebung darf den zugesagten Vergleich ohne Groß-/Kleinschreibung nicht verloren haben."""
    for code, name in _rows("SELECT code, name FROM fachrichtung"):
        for form in (name, name.upper(), name.lower(), name.swapcase(), f"  {name}\t"):
            ergebnis = t.fachrichtung_suchen(form)
            assert ergebnis.get("gefunden") is True and ergebnis["code"] == code, (form, ergebnis)
    for region in lookups.REGIONEN:
        erwartet = t.standort_suchen("HAUS", region)
        for form in (region.upper(), region.lower(), region.swapcase(), f" {region} "):
            assert t.standort_suchen("HAUS", form) == erwartet, form


def test_np_b06_3_beispieldaten_liegen_in_zusammengesetzter_unicode_form():
    """Der zeichengenaue Vergleich findet nur, was in derselben Unicode-Form vorliegt. Die Daten müssen
    deshalb in der üblichen zusammengesetzten Form (NFC) stehen, ebenso die Regionen im Code."""
    for pfad in sorted(schema.DATA_DIR.glob("*.json")):
        text = pfad.read_text(encoding="utf-8")
        assert text == unicodedata.normalize("NFC", text), pfad.name
    for region in lookups.REGIONEN:
        assert region == unicodedata.normalize("NFC", region)


def test_np_b06_3_kein_name_ist_zugleich_code_und_namen_sind_eindeutig():
    codes = {r[0] for r in _rows("SELECT code FROM fachrichtung")}
    namen = [n.strip().lower() for n in _namen()]
    assert len(set(namen)) == len(namen)
    assert not {n.upper() for n in namen} & codes and not set(_namen()) & codes


# =====================================================================================================
# B06-4: ICD-Bezeichnungen sind eigene Beispieltexte, `build` setzt das durch
# =====================================================================================================


def test_np_b06_4_alle_icd_bezeichnungen_beginnen_mit_beispiel_und_ohne_katalogwendung():
    zeilen = _rows("SELECT code, bezeichnung FROM icd")
    assert len(zeilen) == 55
    for code, bezeichnung in zeilen:
        assert bezeichnung.startswith("Beispiel: ") and len(bezeichnung) > len("Beispiel: ") + 5, code
        assert not re.search(
            r"nicht näher bezeichnet|ohne nähere angabe|o\.\s*n\.\s*a\.|sonstige", bezeichnung, re.I
        ), code
    assert len({b for _, b in zeilen}) == 55  # keine Bezeichnung doppelt


@pytest.mark.parametrize(
    "bezeichnung",
    [
        "Bluthochdruck",
        "beispiel: Bluthochdruck",
        "Beispiel:Bluthochdruck",
        "Beispiel: ",
        "Beispiel: Bluthochdruck, nicht näher bezeichnet",
        "Beispiel: Bluthochdruck, NICHT NÄHER BEZEICHNET",
        "Beispiel: Bluthochdruck ohne nähere Angabe",
        "Beispiel: Bluthochdruck o.n.A.",
        "Beispiel: Sonstige Formen von Bluthochdruck",
    ],
)
def test_np_b06_4_build_lehnt_ab(tmp_path, monkeypatch, bezeichnung):
    with pytest.raises(schema.WissensbasisFehler, match="icd I10.9"):
        _bau_mit(tmp_path, monkeypatch, "icd", _setze("code", "I10.9", "bezeichnung", bezeichnung))


# =====================================================================================================
# B06-5 / B06-6: DDL wörtlich, Inhaltsregeln und Synthetik-Regel werden von `build` durchgesetzt
# =====================================================================================================


def test_np_b06_5_ddl_woertlich_wie_vertrag_in_produktivcode_und_testdatenbank():
    text = (ROOT / "docs" / "vertraege-phase2.md").read_text(encoding="utf-8")
    vertrag = re.search(r"```sql\n(.*?)```", text, re.S).group(1).strip()
    from tests.knowledge.conftest import SCHEMA_SQL

    assert schema.SCHEMA_SQL.strip() == vertrag
    assert SCHEMA_SQL.strip() == vertrag


def _entferne(schluessel: str, wert):
    return lambda zeilen: [z for z in zeilen if z[schluessel] != wert]


def _fuege(zeile: dict):
    return lambda zeilen: [*zeilen, zeile]


VERSTOESSE = {
    "region-fremd": ("standort", _setze("code", "S01", "region", "Bayern")),
    "region-klein": ("standort", _setze("code", "S01", "region", "nord")),
    "name-ohne-kennwort": ("standort", _setze("code", "S01", "name", "Praxisverbund Nord")),
    "ort-ohne-kennwort": ("standort", _setze("code", "S01", "ort", "Hamburg")),
    "ort-kennwort-klein": ("standort", _setze("code", "S01", "ort", "beispielhafen")),
    "ebm-vierstellig": ("ebm", _setze("code", "90010", "code", "9001")),
    "ebm-buchstabe": ("ebm", _setze("code", "90010", "code", "9001A")),
    "ebm-vollbreit": ("ebm", _setze("code", "90010", "code", "９００１０")),
    "ebm-geschlecht-d": ("ebm", _setze("code", "90010", "geschlecht", "d")),
    "ebm-geschlecht-gross": ("ebm", _setze("code", "90010", "geschlecht", "W")),
    "ebm-min-ueber-max": ("ebm", _setze("code", "90101", "min_alter", 70)),
    "ebm-alter-negativ": ("ebm", _setze("code", "90101", "min_alter", -1)),
    "ebm-punkte-null": ("ebm", _setze("code", "90010", "punkte", 0)),
    "ebm-punkte-komma": ("ebm", _setze("code", "90010", "punkte", 60.5)),
    "ebm-pflicht-zwei": ("ebm", _setze("code", "90010", "diagnose_pflicht", 2)),
    "ebm-max-null": ("ebm", _setze("code", "90011", "max_pro_quartal", 0)),
    "ebm-pflicht-ohne-praefix": ("ebm", _setze("code", "90010", "diagnose_pflicht", 1)),
    "ebm-fach-unbekannt": ("ebm", _setze("code", "91000", "fachrichtung_code", "XXXX")),
    "ebm-doppelt": ("ebm", lambda z: [*z, dict(z[0])]),
    "icd-geschlecht": ("icd", _setze("code", "C61", "geschlecht", "x")),
    "icd-min-ueber-max": ("icd", _setze("code", "Z34.9", "min_alter", 60)),
    "icd-kapitel-fehlt": ("icd", _setze("code", "C61", "kapitel", None)),
    "praefix-ohne-pflicht": ("ebm_diagnose", _fuege({"ebm_code": "90010", "icd_praefix": "I10"})),
    "praefix-trifft-nichts": ("ebm_diagnose", _fuege({"ebm_code": "91011", "icd_praefix": "Q99"})),
    "praefix-nur-wortanfang": ("ebm_diagnose", _fuege({"ebm_code": "91011", "icd_praefix": "I2"})),
    "praefix-leer": ("ebm_diagnose", _fuege({"ebm_code": "91011", "icd_praefix": ""})),
    "praefix-ziffer-unbekannt": ("ebm_diagnose", _fuege({"ebm_code": "99999", "icd_praefix": "I10"})),
    "ausschluss-unsortiert": ("ebm_ausschluss", _fuege({"code_a": "97040", "code_b": "90010", "grund": "x"})),
    "ausschluss-unbekannt": ("ebm_ausschluss", _fuege({"code_a": "90010", "code_b": "99999", "grund": "x"})),
    "ausschluss-mit-sich": ("ebm_ausschluss", _fuege({"code_a": "90010", "code_b": "90010", "grund": "x"})),
    "regel-fehlt": ("ueberweisungsregel", _entferne("fachrichtung_code", "URO")),
    "regel-feld-fremd": (
        "ueberweisungsregel",
        _setze("fachrichtung_code", "URO", "pflichtfelder", ["diagnose", "blutgruppe"]),
    ),
    "regel-feld-doppelt": (
        "ueberweisungsregel",
        _setze("fachrichtung_code", "URO", "pflichtfelder", ["diagnose", "diagnose"]),
    ),
    "regel-felder-leer": ("ueberweisungsregel", _setze("fachrichtung_code", "URO", "pflichtfelder", [])),
    "regel-frist-null": ("ueberweisungsregel", _setze("fachrichtung_code", "URO", "befund_frist_tage", 0)),
    "fach-ohne-standort": ("standort_fachrichtung", _entferne("fachrichtung_code", "GYN")),
    "zuordnung-fach-unbekannt": (
        "standort_fachrichtung",
        _fuege({"standort_code": "S01", "fachrichtung_code": "XXXX"}),
    ),
    "zuordnung-standort-unbekannt": (
        "standort_fachrichtung",
        _fuege({"standort_code": "S99", "fachrichtung_code": "HAUS"}),
    ),
    "kennzeichnung-anders": (
        "meta",
        _setze("key", "kennzeichnung", "value", "Vereinfachter Beispielauszug, gekürzt"),
    ),
    "kennzeichnung-fehlt": ("meta", _entferne("key", "kennzeichnung")),
    "spalte-fremd": ("icd", _setze("code", "C61", "quelle", "amtlich")),
}


@pytest.mark.parametrize("fall", list(VERSTOESSE))
def test_np_b06_5_und_6_build_lehnt_regelverstoss_ab(tmp_path, monkeypatch, fall):
    tabelle, aendern = VERSTOESSE[fall]
    with pytest.raises(schema.WissensbasisFehler):
        _bau_mit(tmp_path, monkeypatch, tabelle, aendern)


def test_np_b06_5_unveraenderte_kopie_baut_und_gleicht_connect(tmp_path, monkeypatch):
    """Gegenprobe zur Matrix oben: Die Kopie ohne Änderung wird angenommen."""
    conn = _bau_mit(tmp_path, monkeypatch, "icd", lambda z: None)
    for tabelle in schema.TABELLEN:
        neu = conn.execute(f"SELECT * FROM {tabelle} ORDER BY 1, 2").fetchall()
        alt = [tuple(r) for r in schema.connect().execute(f"SELECT * FROM {tabelle} ORDER BY 1, 2")]
        assert neu == alt, tabelle


def test_np_b06_6_geschlecht_und_alter_von_ziffer_und_diagnose_vertragen_sich():
    for e in _rows("SELECT code, geschlecht, min_alter, max_alter FROM ebm WHERE diagnose_pflicht=1"):
        erfuellbar = False
        for (p,) in _rows("SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code=?", e["code"]):
            for i in _rows("SELECT code, geschlecht, min_alter, max_alter FROM icd"):
                if not (i["code"] == p or i["code"].startswith(p + ".")):
                    continue
                assert e["geschlecht"] is None or i["geschlecht"] in (None, e["geschlecht"]), (
                    e["code"],
                    i["code"],
                )
                lo = max(e["min_alter"] or 0, i["min_alter"] or 0)
                hi = min(
                    e["max_alter"] if e["max_alter"] is not None else 200,
                    i["max_alter"] if i["max_alter"] is not None else 200,
                )
                assert lo <= hi, (e["code"], i["code"])
                erfuellbar = True
        assert erfuellbar, e["code"]


# =====================================================================================================
# B06-7: Arztbrief verlangt Abgleich der Bezeichnung; Eingang nennt die Standortregel
# =====================================================================================================


def test_np_b06_7_arztbrief_bezeichnung_muss_passen():
    text = regeln.load("arztbrief")
    assert (
        "Ein gefundener Code gilt nur, wenn die Bezeichnung aus dem Tool zur Fundstelle im Diktat passt"
        in text
    )
    assert "Dass es den Code gibt, genügt nicht" in text
    assert "kein passender Code gefunden" in text


def _standort_nach_regeltext(fach: str, wunschregion: str) -> tuple[str | None, bool]:
    """eingang.md: Standort der Wunschregion aus der Trefferliste, sonst kleinster Code ohne Region."""
    in_region = t.standort_suchen(fach, wunschregion)
    assert "fehler" not in in_region and in_region["fachrichtung_gefunden"]
    if in_region["treffer"]:
        return min(s["code"] for s in in_region["treffer"]), False
    alle = t.standort_suchen(fach)["treffer"]
    return (min(s["code"] for s in alle) if alle else None), True


def test_np_b06_7_standortregel_im_text_ergibt_das_soll_des_termin_generators():
    daten = gen_termin.stammdaten()
    geprueft = abweichungen = 0
    for fach in sorted(daten.fachrichtungen):
        for wunsch, region in daten.standorte.items():
            geprueft += 1
            standort, abweichung = _standort_nach_regeltext(fach, region)
            assert standort == gen_termin.soll_standort(fach, wunsch), (fach, wunsch)
            abweichungen += abweichung
        standort, abweichung = _standort_nach_regeltext(fach, "Mitte")  # Region ohne Standort
        assert abweichung and standort == min(s["code"] for s in t.standort_suchen(fach)["treffer"])
    assert geprueft == 32 and abweichungen > 0
    text = regeln.load("eingang")
    assert "kleinsten Code" in text and "Trefferliste von `standort_suchen`" in text


# =====================================================================================================
# B06-10: Listengrenze nach dem Entfernen der Dubletten
# =====================================================================================================


def test_np_b06_10_grenze_zaehlt_verschiedene_eintraege():
    hundert = [f"{80000 + i}" for i in range(100)]
    for funktion, args in ((t.ausschluss_pruefen, ()), (lambda c: t.diagnose_pruefen("91011", c), ())):
        assert "fehler" not in funktion(hundert * 3, *args)
        assert "fehler" not in funktion([f" {c}\t" for c in hundert] + hundert, *args)
        assert set(funktion([*hundert, "80100"], *args)) == {"fehler"}
        assert "fehler" not in funktion(["90010"] * 10_000, *args)
        assert set(funktion(["90010"] * 10_001, *args)) == {"fehler"}
    ergebnis = t.ausschluss_pruefen(["90010", "90011", "90010", " 90011 "] * 2000)
    assert [(k["code_a"], k["code_b"]) for k in ergebnis["konflikte"]] == [("90010", "90011")]
    assert ergebnis["unbekannt"] == []
    ergebnis = t.diagnose_pruefen("91011", ["I20.9", " I20.9", "I20.9 ", "I20.777", "I20.777"])
    assert ergebnis["passende"] == ["I20.9"] and ergebnis["unbekannt"] == ["I20.777"]


def test_np_b06_10_ungueltiger_eintrag_bleibt_fehler_auch_hinter_vielen_dubletten():
    assert set(t.ausschluss_pruefen(["90010"] * 500 + [90011])) == {"fehler"}
    assert set(t.ausschluss_pruefen(["90010"] * 500 + [""])) == {"fehler"}
    assert set(t.diagnose_pruefen("91011", ["I20.9"] * 500 + [None])) == {"fehler"}


def test_np_b06_10_beschreibung_und_verhalten_stimmen():
    for name, feld in (("ausschluss_pruefen", "codes"), ("diagnose_pruefen", "icd_codes")):
        assert "höchstens 100 verschiedene" in t.TOOLS[name].input_schema["properties"][feld]["description"]


# =====================================================================================================
# Von B03/B04 als ungeprüft gemeldet: gemeinsame Verbindung aus vielen Threads
# =====================================================================================================


def test_np_gemeinsame_verbindung_aus_vielen_threads():
    erwartet = {
        "ebm": t.ebm_lookup("96020"),
        "icd": t.icd_lookup("Z34.9"),
        "aus": t.ausschluss_pruefen(["90100", "90101", "90102"]),
        "dia": t.diagnose_pruefen("91020", ["I25.9", "I48.9", "X"]),
        "fach": t.fachrichtung_suchen("gynäkologie"),
        "ort": t.standort_suchen("URO", "Nord"),
    }
    fehler: list[object] = []

    def arbeit():
        try:
            for _ in range(400):
                jetzt = {
                    "ebm": t.ebm_lookup("96020"),
                    "icd": t.icd_lookup("Z34.9"),
                    "aus": t.ausschluss_pruefen(["90100", "90101", "90102"]),
                    "dia": t.diagnose_pruefen("91020", ["I25.9", "I48.9", "X"]),
                    "fach": t.fachrichtung_suchen("gynäkologie"),
                    "ort": t.standort_suchen("URO", "Nord"),
                }
                if jetzt != erwartet:
                    fehler.append(jetzt)
        except Exception as exc:  # noqa: BLE001 - jede Ausnahme ist hier der Befund
            fehler.append(exc)

    threads = [threading.Thread(target=arbeit) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not any(thread.is_alive() for thread in threads)
    assert fehler == []
