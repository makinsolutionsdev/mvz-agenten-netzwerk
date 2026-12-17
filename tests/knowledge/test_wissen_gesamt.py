"""Zusammenspiel nach dem Zusammenführen (Lead): Lookup-Tools gegen die echten Beispieldaten.

B04 hat die Tools gegen eine eigene Test-Datenbank gebaut, B03 parallel die Daten, B05 die
Regeltexte. Hier wird geprüft, dass die drei Teile zusammenpassen.
"""

from __future__ import annotations

import json

from src.knowledge import schema
from src.knowledge import tools as t
from tests.knowledge.test_regelwissen import TOOLNAMEN


def _rows(sql: str):
    return schema.connect().execute(sql).fetchall()


def test_toolnamen_im_regelwissen_sind_die_echten_tools():
    assert set(t.TOOLS) == set(TOOLNAMEN)


def test_jede_ziffer_und_jeder_code_ist_ueber_das_tool_auffindbar():
    for row in _rows("SELECT code FROM ebm"):
        result = t.ebm_lookup(row["code"])
        assert result["gefunden"] is True, row["code"]
        json.dumps(result)
    for row in _rows("SELECT code FROM icd"):
        assert t.icd_lookup(row["code"])["gefunden"] is True, row["code"]
    assert t.ebm_lookup("00000")["gefunden"] is False
    assert t.icd_lookup("Z99.999")["gefunden"] is False


def test_kein_code_steht_zugleich_in_ebm_und_icd():  # Annahme B04-A2
    assert _rows("SELECT code FROM ebm INTERSECT SELECT code FROM icd") == []


def test_jede_diagnosepflicht_ist_mit_einem_echten_icd_code_erfuellbar():  # Annahme B04-A3
    icd = [r["code"] for r in _rows("SELECT code FROM icd")]
    for row in _rows("SELECT code FROM ebm WHERE diagnose_pflicht = 1"):
        result = t.diagnose_pruefen(row["code"], icd)
        assert result["pflicht"] is True and result["erfuellt"] is True, row["code"]
        assert t.diagnose_pruefen(row["code"], [])["erfuellt"] is False


def test_jedes_ausschlusspaar_wird_in_beiden_reihenfolgen_gefunden():
    for row in _rows("SELECT code_a, code_b FROM ebm_ausschluss"):
        for codes in ([row["code_a"], row["code_b"]], [row["code_b"], row["code_a"]]):
            konflikte = t.ausschluss_pruefen(codes)["konflikte"]
            assert len(konflikte) == 1, codes


def test_alters_und_geschlechtsgrenzen_der_echten_daten_greifen():
    for row in _rows("SELECT code, min_alter FROM ebm WHERE min_alter IS NOT NULL AND geschlecht IS NULL"):
        assert t.alter_geschlecht_pruefen(row["code"], row["min_alter"], "w")["zulaessig"] is True
        assert t.alter_geschlecht_pruefen(row["code"], row["min_alter"] - 1, "w")["zulaessig"] is False
    for row in _rows("SELECT code, geschlecht, min_alter, max_alter FROM ebm WHERE geschlecht IS NOT NULL"):
        anderes = "m" if row["geschlecht"] == "w" else "w"
        alter = row["min_alter"] or row["max_alter"] or 40
        assert t.alter_geschlecht_pruefen(row["code"], alter, anderes)["zulaessig"] is False


def test_fachrichtung_standort_und_regel_fuer_alle_acht():
    for row in _rows("SELECT code, name FROM fachrichtung"):
        assert t.fachrichtung_suchen(row["name"].upper())["gefunden"] is True
        assert t.standort_suchen(row["code"])["treffer"], row["code"]
        regel = t.ueberweisungsregel(row["code"])
        assert (
            regel["gefunden"] is True and isinstance(regel["pflichtfelder"], list) and regel["pflichtfelder"]
        )
