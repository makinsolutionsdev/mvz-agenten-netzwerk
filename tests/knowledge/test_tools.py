"""Lookup-Funktionen der Wissensbasis (T21): Treffer, Nichttreffer, Grenzen, ungültige Eingaben."""

from __future__ import annotations

import json
import sys
import types

import pytest

from src.knowledge.tools import (
    alter_geschlecht_pruefen,
    ausschluss_pruefen,
    diagnose_pruefen,
    ebm_lookup,
    fachrichtung_suchen,
    icd_lookup,
    standort_suchen,
    ueberweisungsregel,
)

INJECTION = [
    "90001' OR '1'='1",
    "'; DROP TABLE ebm; --",
    '90001"; DELETE FROM ebm; --',
    "90001 UNION SELECT code FROM icd",
    "%",
    "_____",
    "9000_",
    "90001\x00",
]


def anzahl(conn, tabelle: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {tabelle}").fetchone()[0]  # noqa: S608 - fester Name im Test


# -- ebm_lookup ----------------------------------------------------------------------------
def test_ebm_lookup_treffer_liefert_alle_spalten_und_praefixe(kb):
    assert ebm_lookup("90004", conn=kb) == {
        "gefunden": True,
        "code": "90004",
        "bezeichnung": "Testleistung mit Diagnosepflicht",
        "fachrichtung_code": "TFA",
        "punkte": 400,
        "min_alter": None,
        "max_alter": None,
        "geschlecht": None,
        "diagnose_pflicht": 1,
        "max_pro_quartal": None,
        "diagnose_praefixe": ["E11.9", "I10"],
    }


def test_ebm_lookup_ohne_praefixe_und_mit_grenzen(kb):
    ergebnis = ebm_lookup("90002", conn=kb)
    assert ergebnis["gefunden"] is True
    assert (ergebnis["min_alter"], ergebnis["max_alter"], ergebnis["max_pro_quartal"]) == (18, 65, 2)
    assert ergebnis["diagnose_praefixe"] == []
    assert ebm_lookup("90007", conn=kb)["fachrichtung_code"] is None


def test_ebm_lookup_trimmt_nur_den_rand(kb):
    assert ebm_lookup("  90001\n", conn=kb)["gefunden"] is True
    assert ebm_lookup("900 01", conn=kb) == {"gefunden": False, "code": "900 01"}


@pytest.mark.parametrize("code", ["99999", "9000", "900011", "0090001", "90001.0", "I10"])
def test_ebm_lookup_unbekannt_ist_nicht_gefunden_ohne_vorschlag(kb, code):
    assert ebm_lookup(code, conn=kb) == {"gefunden": False, "code": code}


def test_ebm_lookup_code_ist_zeichengenau(kb):
    assert ebm_lookup("ZZ999", conn=kb)["gefunden"] is True
    assert ebm_lookup("zz999", conn=kb) == {"gefunden": False, "code": "zz999"}


@pytest.mark.parametrize(
    "code", ["", "   ", None, 90001, 90001.0, True, ["90001"], {"code": "90001"}, "9" * 65]
)
def test_ebm_lookup_ungueltige_eingabe_liefert_fehler(kb, code):
    ergebnis = ebm_lookup(code, conn=kb)
    assert set(ergebnis) == {"fehler"}
    assert isinstance(ergebnis["fehler"], str) and ergebnis["fehler"]


# -- icd_lookup ----------------------------------------------------------------------------
def test_icd_lookup_treffer_liefert_alle_spalten(kb):
    assert icd_lookup("N99.1", conn=kb) == {
        "gefunden": True,
        "code": "N99.1",
        "bezeichnung": "Testdiagnose nur w, 12 bis 50",
        "kapitel": "Testkapitel 4",
        "geschlecht": "w",
        "min_alter": 12,
        "max_alter": 50,
    }


@pytest.mark.parametrize("code", ["I10.", "I10.90", "I10.8", "I", "i10.9", "I109", "E11", "90001"])
def test_icd_lookup_kein_praefix_kein_aehnlicher_code(kb, code):
    assert icd_lookup(code, conn=kb) == {"gefunden": False, "code": code}


def test_icd_lookup_kurzer_und_langer_code_sind_verschiedene_zeilen(kb):
    assert icd_lookup("I1", conn=kb)["bezeichnung"] == "Testdiagnose kurz"
    assert icd_lookup("I10", conn=kb)["bezeichnung"] == "Testdiagnose A"
    assert icd_lookup(" I10.9 ", conn=kb)["bezeichnung"] == "Testdiagnose A, Unterform"


@pytest.mark.parametrize("code", ["", " \t ", None, 10, ["I10"]])
def test_icd_lookup_ungueltige_eingabe_liefert_fehler(kb, code):
    assert set(icd_lookup(code, conn=kb)) == {"fehler"}


# -- ausschluss_pruefen --------------------------------------------------------------------
def test_ausschluss_treffer(kb):
    assert ausschluss_pruefen(["90001", "90002"], conn=kb) == {
        "konflikte": [{"code_a": "90001", "code_b": "90002", "grund": "Testgrund A"}],
        "unbekannt": [],
    }


def test_ausschluss_reihenfolge_der_eingabe_ist_egal(kb):
    vorwaerts = ausschluss_pruefen(["90001", "90002", "90004", "90003", "90007"], conn=kb)
    rueckwaerts = ausschluss_pruefen(["90007", "90003", "90004", "90002", "90001"], conn=kb)
    assert vorwaerts == rueckwaerts
    assert [(k["code_a"], k["code_b"]) for k in vorwaerts["konflikte"]] == [
        ("90001", "90002"),
        ("90002", "90004"),
        ("90003", "90007"),
    ]
    assert ausschluss_pruefen(["90007", "90003"], conn=kb)["konflikte"] == [
        {"code_a": "90003", "code_b": "90007", "grund": "Testgrund B"}
    ]


def test_ausschluss_kein_konflikt(kb):
    assert ausschluss_pruefen(["90001", "90004"], conn=kb) == {"konflikte": [], "unbekannt": []}
    assert ausschluss_pruefen(["90001"], conn=kb) == {"konflikte": [], "unbekannt": []}
    # 90001–90002 und 90002–90004 sind Paare; 90001–90004 ist deshalb noch keins.
    assert ausschluss_pruefen(["90004", "90001"], conn=kb)["konflikte"] == []


def test_ausschluss_dubletten_sind_kein_ausschluss(kb):
    assert ausschluss_pruefen(["90001", "90001", " 90001 "], conn=kb) == {"konflikte": [], "unbekannt": []}
    doppelt = ausschluss_pruefen(["90002", "90001", "90002", "90001"], conn=kb)
    assert doppelt["konflikte"] == [{"code_a": "90001", "code_b": "90002", "grund": "Testgrund A"}]


def test_ausschluss_meldet_unbekannte_ziffern(kb):
    ergebnis = ausschluss_pruefen(["90002", "99999", "90001", "I10", "99999"], conn=kb)
    assert ergebnis["unbekannt"] == ["99999", "I10"]
    assert ergebnis["konflikte"] == [{"code_a": "90001", "code_b": "90002", "grund": "Testgrund A"}]
    assert ausschluss_pruefen(["88888", "99999"], conn=kb) == {
        "konflikte": [],
        "unbekannt": ["88888", "99999"],
    }


@pytest.mark.parametrize(
    "codes",
    [
        [],
        None,
        "90001",
        90001,
        ["90001", ""],
        ["90001", None],
        ["90001", 90002],
        [["90001"]],
        [f"8{n:04d}" for n in range(101)],
        ["90001"] * 10_001,
    ],
)
def test_ausschluss_ungueltige_eingabe_liefert_fehler(kb, codes):
    assert set(ausschluss_pruefen(codes, conn=kb)) == {"fehler"}


def test_ausschluss_nimmt_auch_tupel(kb):
    assert ausschluss_pruefen(("90002", "90001"), conn=kb)["konflikte"][0]["grund"] == "Testgrund A"


# -- alter_geschlecht_pruefen --------------------------------------------------------------
@pytest.mark.parametrize(
    ("alter", "zulaessig"),
    [(17, False), (18, True), (19, True), (64, True), (65, True), (66, False), (0, False)],
)
def test_alter_grenzen_einschliesslich_ebm(kb, alter, zulaessig):
    ergebnis = alter_geschlecht_pruefen("90002", alter, "w", conn=kb)
    assert ergebnis["gefunden"] is True
    assert ergebnis["art"] == "ebm"
    assert ergebnis["zulaessig"] is zulaessig
    assert bool(ergebnis["gruende"]) is not zulaessig


def test_gruende_nennen_die_verletzte_grenze(kb):
    unter = alter_geschlecht_pruefen("90002", 17, "m", conn=kb)["gruende"]
    assert len(unter) == 1 and "Mindestgrenze 18" in unter[0] and "17" in unter[0]
    ueber = alter_geschlecht_pruefen("90002", 66, "m", conn=kb)["gruende"]
    assert len(ueber) == 1 and "Höchstgrenze 65" in ueber[0] and "66" in ueber[0]
    geschlecht = alter_geschlecht_pruefen("90003", 40, "m", conn=kb)["gruende"]
    assert len(geschlecht) == 1 and "Geschlecht" in geschlecht[0] and "'w'" in geschlecht[0]


def test_mehrere_verletzte_grenzen_werden_alle_genannt(kb):
    ergebnis = alter_geschlecht_pruefen("90007", 18, "w", conn=kb)
    assert ergebnis["zulaessig"] is False
    assert len(ergebnis["gruende"]) == 2
    assert any("Höchstgrenze 17" in g for g in ergebnis["gruende"])
    assert any("Geschlecht" in g for g in ergebnis["gruende"])
    assert alter_geschlecht_pruefen("90007", 17, "m", conn=kb) == {
        "gefunden": True,
        "code": "90007",
        "art": "ebm",
        "zulaessig": True,
        "gruende": [],
    }


def test_ohne_grenzen_ist_alles_zulaessig(kb):
    for alter, geschlecht in [(0, "w"), (120, "m")]:
        assert alter_geschlecht_pruefen("90001", alter, geschlecht, conn=kb)["zulaessig"] is True


@pytest.mark.parametrize(
    ("alter", "geschlecht", "zulaessig"),
    [(11, "w", False), (12, "w", True), (50, "w", True), (51, "w", False), (30, "m", False)],
)
def test_alter_geschlecht_gilt_auch_fuer_icd(kb, alter, geschlecht, zulaessig):
    ergebnis = alter_geschlecht_pruefen("N99.1", alter, geschlecht, conn=kb)
    assert ergebnis["art"] == "icd"
    assert ergebnis["zulaessig"] is zulaessig


def test_hoechstgrenze_null_jahre(kb):
    assert alter_geschlecht_pruefen("P00.1", 0, "m", conn=kb)["zulaessig"] is True
    assert alter_geschlecht_pruefen("P00.1", 1, "m", conn=kb)["zulaessig"] is False


def test_alter_geschlecht_unbekannter_code(kb):
    assert alter_geschlecht_pruefen("99999", 30, "w", conn=kb) == {"gefunden": False, "code": "99999"}
    assert alter_geschlecht_pruefen("n99.1", 30, "w", conn=kb) == {"gefunden": False, "code": "n99.1"}


def test_code_in_beiden_tabellen_wird_nicht_geraten(kb):
    ergebnis = alter_geschlecht_pruefen("ZZ999", 30, "w", conn=kb)
    assert set(ergebnis) == {"fehler"} and "nicht eindeutig" in ergebnis["fehler"]


@pytest.mark.parametrize(
    ("code", "alter", "geschlecht"),
    [
        ("", 30, "w"),
        (None, 30, "w"),
        (90002, 30, "w"),
        ("90002", -1, "w"),
        ("90002", "30", "w"),
        ("90002", 30.0, "w"),
        ("90002", None, "w"),
        ("90002", True, "w"),
        ("90002", 30, "d"),
        ("90002", 30, "W"),
        ("90002", 30, "weiblich"),
        ("90002", 30, ""),
        ("90002", 30, None),
        ("90002", 30, 1),
    ],
)
def test_alter_geschlecht_ungueltige_eingabe_liefert_fehler(kb, code, alter, geschlecht):
    ergebnis = alter_geschlecht_pruefen(code, alter, geschlecht, conn=kb)
    assert set(ergebnis) == {"fehler"}


def test_ungueltige_eingabe_geht_vor_unbekanntem_code(kb):
    assert set(alter_geschlecht_pruefen("99999", -5, "w", conn=kb)) == {"fehler"}


# -- diagnose_pruefen ----------------------------------------------------------------------
def test_diagnose_praefix_passt_auf_gleichen_und_laengeren_code(kb):
    assert diagnose_pruefen("90004", ["I10"], conn=kb) == {
        "gefunden": True,
        "ebm_code": "90004",
        "pflicht": True,
        "erfuellt": True,
        "passende": ["I10"],
        "unbekannt": [],
    }
    assert diagnose_pruefen("90004", ["I10.9"], conn=kb)["passende"] == ["I10.9"]


def test_diagnose_kuerzerer_code_passt_nicht_auf_praefix(kb):
    # Hinterlegt ist der Präfix I10. Der Code I1 ist kürzer und beginnt nicht mit I10.
    ergebnis = diagnose_pruefen("90004", ["I1"], conn=kb)
    assert (ergebnis["pflicht"], ergebnis["erfuellt"], ergebnis["passende"]) == (True, False, [])
    # E11.9 ist als ganzer Code hinterlegt: E11 allein reicht nicht.
    assert diagnose_pruefen("90004", ["E11"], conn=kb)["erfuellt"] is False
    assert diagnose_pruefen("90004", ["E11.9"], conn=kb)["erfuellt"] is True


def test_diagnose_gross_kleinschreibung_zaehlt(kb):
    assert diagnose_pruefen("90004", ["i10.9"], conn=kb)["erfuellt"] is False


def test_diagnose_mehrere_codes_reihenfolge_und_dubletten(kb):
    ergebnis = diagnose_pruefen("90004", ["J45.0", "I10.9", "E11.9", "I10.9", "Q99.9"], conn=kb)
    assert ergebnis["erfuellt"] is True
    assert ergebnis["passende"] == ["I10.9", "E11.9"]
    assert ergebnis["unbekannt"] == ["Q99.9"]


def test_diagnose_pflicht_ohne_passende_oder_leere_liste(kb):
    for codes in ([], ["J45.0"], ["Q99.9"]):
        ergebnis = diagnose_pruefen("90004", codes, conn=kb)
        assert (ergebnis["pflicht"], ergebnis["erfuellt"], ergebnis["passende"]) == (True, False, [])


def test_diagnose_ohne_pflicht_ist_erfuellt(kb):
    assert diagnose_pruefen("90001", [], conn=kb) == {
        "gefunden": True,
        "ebm_code": "90001",
        "pflicht": False,
        "erfuellt": True,
        "passende": [],
        "unbekannt": [],
    }
    assert diagnose_pruefen("90001", ["I10.9"], conn=kb)["erfuellt"] is True
    # Präfix hinterlegt, aber keine Pflicht: passende wird genannt, erfuellt bleibt true.
    ohne_pflicht = diagnose_pruefen("90005", ["I10", "J45.0"], conn=kb)
    assert (ohne_pflicht["pflicht"], ohne_pflicht["erfuellt"], ohne_pflicht["passende"]) == (
        False,
        True,
        ["J45.0"],
    )
    assert diagnose_pruefen("90005", ["I10"], conn=kb)["erfuellt"] is True


def test_diagnose_pflicht_ohne_hinterlegten_praefix_ist_nie_erfuellt(kb):
    ergebnis = diagnose_pruefen("90006", ["I10.9"], conn=kb)
    assert (ergebnis["pflicht"], ergebnis["erfuellt"], ergebnis["passende"]) == (True, False, [])


def test_diagnose_unbekannte_ziffer(kb):
    assert diagnose_pruefen("99999", ["I10"], conn=kb) == {"gefunden": False, "ebm_code": "99999"}


@pytest.mark.parametrize(
    ("ebm_code", "icd_codes"),
    [
        ("", ["I10"]),
        (None, ["I10"]),
        (90004, ["I10"]),
        ("90004", None),
        ("90004", "I10"),
        ("90004", ["I10", ""]),
        ("90004", [10]),
    ],
)
def test_diagnose_ungueltige_eingabe_liefert_fehler(kb, ebm_code, icd_codes):
    assert set(diagnose_pruefen(ebm_code, icd_codes, conn=kb)) == {"fehler"}


# -- fachrichtung_suchen -------------------------------------------------------------------
ALPHA = {
    "gefunden": True,
    "code": "TFA",
    "name": "Testfach Alpha",
    "beschreibung": "Testbeschreibung Alpha",
    "standorte": [
        {"code": "T01", "name": "Teststandort Eins", "ort": "Testort A", "region": "Nord"},
        {"code": "T02", "name": "Teststandort Zwei", "ort": "Testort B", "region": "Süd"},
        {"code": "T03", "name": "Teststandort Drei", "ort": "Testort C", "region": "Nord"},
    ],
}


@pytest.mark.parametrize(
    "suche", ["TFA", " TFA ", "Testfach Alpha", "testfach alpha", "TESTFACH ALPHA", "  Testfach Alpha\n"]
)
def test_fachrichtung_ueber_code_oder_namen(kb, suche):
    assert fachrichtung_suchen(suche, conn=kb) == ALPHA


def test_fachrichtung_name_mit_umlaut_ohne_gross_kleinschreibung(kb):
    for suche in ("Testfach Ägide", "testfach ägide", "TESTFACH ÄGIDE"):
        assert fachrichtung_suchen(suche, conn=kb)["code"] == "TFC"


def test_fachrichtung_ohne_standort(kb):
    ergebnis = fachrichtung_suchen("TFD", conn=kb)
    assert ergebnis["gefunden"] is True and ergebnis["standorte"] == []


@pytest.mark.parametrize(
    "suche",
    [
        "tfa",
        "TF",
        "Testfach",
        "Testfach Alph",
        "Testfach Alpha X",
        "Testfach  Alpha",
        "Alpha",
        "Testfach%",
        "XXX",
    ],
)
def test_fachrichtung_keine_teilwort_oder_unscharfe_suche(kb, suche):
    assert fachrichtung_suchen(suche, conn=kb) == {"gefunden": False, "name_oder_code": suche}


def test_fachrichtung_mehrdeutiger_name_wird_nicht_geraten(kb):
    ergebnis = fachrichtung_suchen("testfach doppelt", conn=kb)
    assert set(ergebnis) == {"fehler"}
    assert "TD1" in ergebnis["fehler"] and "TD2" in ergebnis["fehler"]
    assert fachrichtung_suchen("TD2", conn=kb)["gefunden"] is True


@pytest.mark.parametrize("suche", ["", "  ", None, 7, ["TFA"], "x" * 201])
def test_fachrichtung_ungueltige_eingabe_liefert_fehler(kb, suche):
    assert set(fachrichtung_suchen(suche, conn=kb)) == {"fehler"}


# -- standort_suchen -----------------------------------------------------------------------
def test_standort_alle_regionen(kb):
    ergebnis = standort_suchen("TFA", conn=kb)
    assert ergebnis["fachrichtung_gefunden"] is True
    assert [s["code"] for s in ergebnis["treffer"]] == ["T01", "T02", "T03"]
    assert ergebnis["treffer"][0] == {
        "code": "T01",
        "name": "Teststandort Eins",
        "ort": "Testort A",
        "region": "Nord",
    }
    assert standort_suchen("TFA", None, conn=kb) == ergebnis


@pytest.mark.parametrize(
    ("region", "codes"),
    [
        ("Nord", ["T01", "T03"]),
        ("nord", ["T01", "T03"]),
        (" NORD ", ["T01", "T03"]),
        ("Süd", ["T02"]),
        ("SÜD", ["T02"]),
        ("Ost", []),
    ],
)
def test_standort_mit_region(kb, region, codes):
    ergebnis = standort_suchen("TFA", region, conn=kb)
    assert ergebnis["fachrichtung_gefunden"] is True
    assert [s["code"] for s in ergebnis["treffer"]] == codes


def test_standort_fachrichtung_ohne_standort_und_unbekannte_fachrichtung(kb):
    assert standort_suchen("TFD", conn=kb) == {"fachrichtung_gefunden": True, "treffer": []}
    assert standort_suchen("XXX", conn=kb) == {"fachrichtung_gefunden": False, "treffer": []}
    assert standort_suchen("tfa", conn=kb) == {"fachrichtung_gefunden": False, "treffer": []}
    assert standort_suchen("Testfach Alpha", conn=kb) == {"fachrichtung_gefunden": False, "treffer": []}


@pytest.mark.parametrize(
    ("code", "region"),
    [
        ("", None),
        (None, None),
        (5, None),
        ("TFA", ""),
        ("TFA", "Nordwest"),
        ("TFA", "Nor"),
        ("TFA", 1),
        ("TFA", ["Nord"]),
    ],
)
def test_standort_ungueltige_eingabe_liefert_fehler(kb, code, region):
    assert set(standort_suchen(code, region, conn=kb)) == {"fehler"}


# -- ueberweisungsregel --------------------------------------------------------------------
def test_ueberweisungsregel_treffer(kb):
    assert ueberweisungsregel(" TFA ", conn=kb) == {
        "gefunden": True,
        "fachrichtung_code": "TFA",
        "pflichtfelder": ["diagnose", "fragestellung"],
        "befund_frist_tage": 14,
        "hinweis": "Testhinweis Alpha",
    }


@pytest.mark.parametrize("code", ["TFD", "XXX", "tfa", "Testfach Alpha"])
def test_ueberweisungsregel_nicht_gefunden(kb, code):
    assert ueberweisungsregel(code, conn=kb) == {"gefunden": False, "fachrichtung_code": code}


@pytest.mark.parametrize("code", ["TFB", "TFC"])
def test_ueberweisungsregel_kaputte_pflichtfelder_sind_fehler_keine_exception(kb, code):
    ergebnis = ueberweisungsregel(code, conn=kb)
    assert set(ergebnis) == {"fehler"} and "Wissensbasis fehlerhaft" in ergebnis["fehler"]


@pytest.mark.parametrize("code", ["", None, 3, ["TFA"]])
def test_ueberweisungsregel_ungueltige_eingabe_liefert_fehler(kb, code):
    assert set(ueberweisungsregel(code, conn=kb)) == {"fehler"}


# -- Sicherheit und Verbindung -------------------------------------------------------------
@pytest.mark.parametrize("boese", INJECTION)
def test_sql_injection_als_code_bleibt_wirkungslos(kb_roh, boese):
    """Schreibbare Verbindung: Was hier nichts ändert, wird vom Parametrisieren gehalten, nicht von query_only."""
    tabellen = [
        "ebm",
        "icd",
        "ebm_ausschluss",
        "ebm_diagnose",
        "fachrichtung",
        "standort",
        "ueberweisungsregel",
    ]
    vorher = {t: anzahl(kb_roh, t) for t in tabellen}
    getrimmt = boese.strip()

    assert ebm_lookup(boese, conn=kb_roh) == {"gefunden": False, "code": getrimmt}
    assert icd_lookup(boese, conn=kb_roh) == {"gefunden": False, "code": getrimmt}
    assert ausschluss_pruefen([boese, "90001", "90002"], conn=kb_roh) == {
        "konflikte": [{"code_a": "90001", "code_b": "90002", "grund": "Testgrund A"}],
        "unbekannt": [getrimmt],
    }
    assert alter_geschlecht_pruefen(boese, 30, "w", conn=kb_roh) == {"gefunden": False, "code": getrimmt}
    assert diagnose_pruefen(boese, ["I10"], conn=kb_roh) == {"gefunden": False, "ebm_code": getrimmt}
    diagnose = diagnose_pruefen("90004", [boese], conn=kb_roh)
    assert (diagnose["erfuellt"], diagnose["passende"], diagnose["unbekannt"]) == (False, [], [getrimmt])
    assert fachrichtung_suchen(boese, conn=kb_roh) == {"gefunden": False, "name_oder_code": getrimmt}
    assert standort_suchen(boese, conn=kb_roh) == {"fachrichtung_gefunden": False, "treffer": []}
    assert set(standort_suchen("TFA", boese, conn=kb_roh)) == {"fehler"}
    assert ueberweisungsregel(boese, conn=kb_roh) == {"gefunden": False, "fachrichtung_code": getrimmt}

    assert {t: anzahl(kb_roh, t) for t in tabellen} == vorher
    assert ebm_lookup("90001", conn=kb_roh)["gefunden"] is True


def test_nur_lesende_parametrisierte_abfragen(kb_roh):
    """Jede abgesetzte Anweisung ist ein SELECT, und kein Eingabewert steht im SQL-Text."""
    gesehen: list[str] = []
    kb_roh.set_trace_callback(gesehen.append)
    ebm_lookup("90004", conn=kb_roh)
    icd_lookup("N99.1", conn=kb_roh)
    ausschluss_pruefen(["90001", "90002", "99999"], conn=kb_roh)
    alter_geschlecht_pruefen("90002", 30, "w", conn=kb_roh)
    diagnose_pruefen("90004", ["I10.9"], conn=kb_roh)
    fachrichtung_suchen("Testfach Alpha", conn=kb_roh)
    standort_suchen("TFA", "Nord", conn=kb_roh)
    ueberweisungsregel("TFA", conn=kb_roh)
    kb_roh.set_trace_callback(None)
    assert len(gesehen) >= 8
    assert all(sql.lstrip().upper().startswith("SELECT") for sql in gesehen), gesehen
    assert kb_roh.total_changes == sum(len(z) for z in _testdaten().values())


def _testdaten():
    from tests.knowledge.conftest import TESTDATEN

    return TESTDATEN


def test_quelltext_enthaelt_keine_schreibenden_anweisungen():
    from pathlib import Path

    import src.knowledge.tools.lookups as lookups

    text = Path(lookups.__file__).read_text(encoding="utf-8").upper()
    for wort in (
        "INSERT ",
        "UPDATE ",
        "DELETE ",
        "DROP ",
        "CREATE ",
        "REPLACE ",
        "ATTACH ",
        "PRAGMA",
    ):
        assert wort not in text, wort


def test_ergebnisse_gleich_mit_und_ohne_row_factory(kb, kb_roh):
    aufrufe = [
        lambda c: ebm_lookup("90004", conn=c),
        lambda c: icd_lookup("N99.1", conn=c),
        lambda c: ausschluss_pruefen(["90003", "90007", "90001", "90002"], conn=c),
        lambda c: alter_geschlecht_pruefen("90007", 18, "w", conn=c),
        lambda c: diagnose_pruefen("90004", ["I10.9", "Q99.9"], conn=c),
        lambda c: fachrichtung_suchen("testfach alpha", conn=c),
        lambda c: standort_suchen("TFA", "Nord", conn=c),
        lambda c: ueberweisungsregel("TFA", conn=c),
    ]
    for aufruf in aufrufe:
        ergebnis = aufruf(kb)
        assert ergebnis == aufruf(kb_roh)
        assert json.loads(json.dumps(ergebnis, ensure_ascii=False)) == ergebnis


def test_ohne_conn_wird_schema_connect_erst_im_aufruf_geholt(kb, monkeypatch):
    """Vertrag 1.2: Standard ist `src.knowledge.schema.connect()`. Hier durch eine Attrappe ersetzt."""
    aufrufe = []

    def connect():
        aufrufe.append(1)
        return kb

    attrappe = types.ModuleType("src.knowledge.schema")
    attrappe.connect = connect
    monkeypatch.setitem(sys.modules, "src.knowledge.schema", attrappe)

    assert ebm_lookup("90001")["gefunden"] is True
    assert ueberweisungsregel("TFA")["befund_frist_tage"] == 14
    assert len(aufrufe) == 2
    # Ungültige Eingabe braucht keine Verbindung.
    assert set(ebm_lookup("")) == {"fehler"}
    assert len(aufrufe) == 2


def test_datenbankfehler_wird_nicht_als_fachergebnis_verkleidet():
    import sqlite3

    leer = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.OperationalError):
        ebm_lookup("90001", conn=leer)
    leer.close()


# -- Nacharbeit nach der Prüfung durch B06 ---------------------------------------------------
ZWSP = "\u200b"
KELVIN = "\u212a"
LANGES_S = "\u017f"


@pytest.mark.parametrize(
    "icd",
    [
        "I100",  # hinterlegt, aber nicht auf der Punktgrenze des Präfixes I10
        "I10.777",  # nicht hinterlegt
        "I10.9" + ZWSP,
        ZWSP + "I10.9",
        "I10XYZ",
        "I10.",
        "I10.90",
        "I10' OR 1=1 --",
        "I10.9' OR '1'='1",
        "I10 ist erfunden",
        "E11.9.1",
        "E11.99",
    ],
)
def test_b06_1_diagnosepflicht_nur_durch_hinterlegten_code_auf_punktgrenze(kb, icd):
    ergebnis = diagnose_pruefen("90004", [icd], conn=kb)
    assert (ergebnis["pflicht"], ergebnis["erfuellt"], ergebnis["passende"]) == (True, False, []), ergebnis
    hinterlegt = icd_lookup(icd, conn=kb).get("gefunden") is True
    assert ergebnis["unbekannt"] == ([] if hinterlegt else [icd.strip()])


def test_b06_1_hinterlegter_code_ohne_punktgrenze_ist_bekannt_aber_passt_nicht(kb):
    assert icd_lookup("I100", conn=kb)["gefunden"] is True
    assert diagnose_pruefen("90004", ["I100"], conn=kb) == {
        "gefunden": True,
        "ebm_code": "90004",
        "pflicht": True,
        "erfuellt": False,
        "passende": [],
        "unbekannt": [],
    }


def test_b06_1_nicht_hinterlegte_codes_begruenden_nichts_neben_einem_passenden(kb):
    ergebnis = diagnose_pruefen("90004", ["I10.777", "I100", "I10.9", "I10", "I10.9" + ZWSP], conn=kb)
    assert ergebnis["erfuellt"] is True
    assert ergebnis["passende"] == ["I10.9", "I10"]
    assert ergebnis["unbekannt"] == ["I10.777", "I10.9" + ZWSP]


def test_b06_1_passende_ohne_pflicht_nennt_ebenfalls_nur_hinterlegte_codes(kb):
    ergebnis = diagnose_pruefen("90005", ["J45.0", "J45.777", "J450"], conn=kb)
    assert (ergebnis["pflicht"], ergebnis["erfuellt"]) == (False, True)
    assert ergebnis["passende"] == ["J45.0"]
    assert ergebnis["unbekannt"] == ["J45.777", "J450"]


@pytest.mark.parametrize(
    "suche",
    [
        "Testfach " + KELVIN + "appa",
        "testfach " + KELVIN + "appa",
        "Te" + LANGES_S + "tfach Kappa",
        "TE" + LANGES_S + "TFACH KAPPA",
        "Te" + LANGES_S + "tfach Alpha",
        "Testfach Kappa" + ZWSP + "x",
        "Testfach K" + ZWSP + "appa",
        "Testfach\u00a0Kappa",
        "Testfach A\u0308gide",  # A + kombinierendes Trema statt Ä
        "Testfach \u0391lpha",  # griechisches Alpha
    ],
)
def test_b06_3_fachrichtungsname_ohne_unicode_verwechslungszeichen(kb, suche):
    assert fachrichtung_suchen(suche, conn=kb) == {"gefunden": False, "name_oder_code": suche}


@pytest.mark.parametrize("suche", ["Testfach Kappa", "testfach kappa", "TESTFACH KAPPA", "tESTFACH kAPPA"])
def test_b06_3_gewoehnliche_gross_kleinschreibung_gilt_weiter(kb, suche):
    assert fachrichtung_suchen(suche, conn=kb)["code"] == "TFK"


@pytest.mark.parametrize(
    "region",
    [
        "O" + LANGES_S + "t",
        "We" + LANGES_S + "t",
        "o" + LANGES_S + "T",
        "Su\u0308d",
        "Sud",
        "Sued",
        "Nord" + ZWSP + "x",
    ],
)
def test_b06_3_region_ohne_unicode_verwechslungszeichen(kb, region):
    assert set(standort_suchen("TFA", region, conn=kb)) == {"fehler"}


def test_b06_3_vergleich_zeichen_fuer_zeichen():
    from src.knowledge.tools.lookups import _name_gleich

    for a, b in [
        ("Kappa", "kAPPA"),
        ("Ägide", "ägide"),
        ("ÄGIDE", "ägide"),
        ("Süd", "SÜD"),
        ("x-1 y", "X-1 Y"),
    ]:
        assert _name_gleich(a, b) and _name_gleich(b, a), (a, b)
    ungleich = [
        (KELVIN, "k"),
        (KELVIN, "K"),
        (LANGES_S, "s"),
        (LANGES_S, "S"),
        ("ß", "ss"),
        ("ß", "SS"),
        ("ß", "\u1e9e"),  # großes ß
        ("i", "\u0130"),  # I mit Punkt
        ("I", "\u0131"),  # i ohne Punkt
        ("\u00c5", "\u212b"),  # Å und Ångström-Zeichen
        ("\u03c3", "\u03c2"),  # Sigma und Schluss-Sigma
        ("a", "\u0430"),  # kyrillisches a
        ("ab", "a"),
        ("", "a"),
    ]
    for a, b in ungleich:
        assert not _name_gleich(a, b) and not _name_gleich(b, a), (a, b)


def test_b06_10_dubletten_zaehlen_nicht_gegen_die_grenze(kb):
    viele = ["90002", "90001"] * 500
    assert ausschluss_pruefen(viele, conn=kb) == {
        "konflikte": [{"code_a": "90001", "code_b": "90002", "grund": "Testgrund A"}],
        "unbekannt": [],
    }
    assert diagnose_pruefen("90004", ["I10.9"] * 5000, conn=kb)["passende"] == ["I10.9"]
    genau_hundert = [f"8{n:04d}" for n in range(100)]
    assert ausschluss_pruefen(genau_hundert * 3, conn=kb) == {"konflikte": [], "unbekannt": genau_hundert}
    zu_viele = ausschluss_pruefen([*genau_hundert, "90001"], conn=kb)
    assert set(zu_viele) == {"fehler"} and "verschiedene" in zu_viele["fehler"]
    assert set(diagnose_pruefen("90004", [f"X{n:02d}.1" for n in range(101)], conn=kb)) == {"fehler"}
