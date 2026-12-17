"""Tool-Definitionen der Wissensbasis (T21): Schema, Beschreibung, Aufruf über `fn`."""

from __future__ import annotations

import json
import sys
import types

import jsonschema
import pytest

from src.core.llm import Tool
from src.knowledge import tools as wissen
from src.knowledge.tools import TOOLS, tools_for

NAMEN = [
    "ebm_lookup",
    "icd_lookup",
    "ausschluss_pruefen",
    "alter_geschlecht_pruefen",
    "diagnose_pruefen",
    "fachrichtung_suchen",
    "standort_suchen",
    "ueberweisungsregel",
    "icd_suchen",
]

# name → (schema-gültige Eingabe, Erwartung an das Ergebnis)
BEISPIELE: dict[str, list[tuple[dict, dict]]] = {
    "ebm_lookup": [
        ({"code": "90001"}, {"gefunden": True, "punkte": 100}),
        ({"code": "99999"}, {"gefunden": False}),
    ],
    "icd_lookup": [({"code": "I10.9"}, {"gefunden": True}), ({"code": "Q99.9"}, {"gefunden": False})],
    "ausschluss_pruefen": [
        ({"codes": ["90002", "90001", "99999"]}, {"unbekannt": ["99999"]}),
        ({"codes": ["90001"]}, {"konflikte": [], "unbekannt": []}),
    ],
    "alter_geschlecht_pruefen": [
        ({"code": "90002", "alter": 18, "geschlecht": "m"}, {"gefunden": True, "zulaessig": True}),
        ({"code": "N99.1", "alter": 51, "geschlecht": "w"}, {"gefunden": True, "zulaessig": False}),
        ({"code": "99999", "alter": 0, "geschlecht": "w"}, {"gefunden": False}),
    ],
    "diagnose_pruefen": [
        ({"ebm_code": "90004", "icd_codes": ["I10.9"]}, {"pflicht": True, "erfuellt": True}),
        ({"ebm_code": "90004", "icd_codes": []}, {"pflicht": True, "erfuellt": False}),
        ({"ebm_code": "99999", "icd_codes": ["I10"]}, {"gefunden": False}),
    ],
    "fachrichtung_suchen": [
        ({"name_oder_code": "testfach beta"}, {"gefunden": True, "code": "TFB"}),
        ({"name_oder_code": "Testfach"}, {"gefunden": False}),
    ],
    "standort_suchen": [
        ({"fachrichtung_code": "TFA", "region": None}, {"fachrichtung_gefunden": True}),
        ({"fachrichtung_code": "TFA", "region": "Süd"}, {"fachrichtung_gefunden": True}),
        ({"fachrichtung_code": "XXX", "region": None}, {"fachrichtung_gefunden": False, "treffer": []}),
    ],
    "ueberweisungsregel": [
        ({"fachrichtung_code": "TFA"}, {"gefunden": True, "befund_frist_tage": 14}),
        ({"fachrichtung_code": "TFD"}, {"gefunden": False}),
    ],
    "icd_suchen": [
        (
            {"text": "Befund unauffällig. V. a. testdiagnose b, Kontrolle in vier Wochen."},
            {
                "gefunden": True,
                "treffer": [{"code": "E11.9", "bezeichnung": "Testdiagnose B"}],
                "abgeschnitten": False,
            },
        ),
        (
            {"text": "Testdiagnosen ohne Buchstaben"},
            {"gefunden": False, "treffer": [], "abgeschnitten": False},
        ),
    ],
}

# name → Eingaben, die das Schema ablehnt; `fn` muss trotzdem ein fehler-dict liefern (keine Exception).
SCHEMA_UNGUELTIG: dict[str, list[dict]] = {
    "ebm_lookup": [{}, {"code": 90001}, {"code": "90001", "extra": 1}, {"ziffer": "90001"}],
    "icd_lookup": [{}, {"code": None}, {"code": "I10", "conn": "x"}],
    "ausschluss_pruefen": [{}, {"codes": "90001"}, {"codes": [90001]}, {"codes": ["90001"], "x": 1}],
    "alter_geschlecht_pruefen": [
        {"code": "90002", "alter": 18},
        {"code": "90002", "alter": "18", "geschlecht": "m"},
        {"code": "90002", "alter": 18.5, "geschlecht": "m"},
        {"code": "90002", "alter": 18, "geschlecht": "d"},
        {"code": "90002", "alter": 18, "geschlecht": "m", "conn": None},
    ],
    "diagnose_pruefen": [
        {"ebm_code": "90004"},
        {"ebm_code": "90004", "icd_codes": "I10"},
        {"icd_codes": ["I10"]},
    ],
    "fachrichtung_suchen": [{}, {"name_oder_code": 1}, {"name": "Testfach Alpha"}],
    "standort_suchen": [
        {"region": "Nord"},
        {"fachrichtung_code": "TFA", "region": "Nordwest"},
        {"fachrichtung_code": 1, "region": None},
    ],
    "ueberweisungsregel": [
        {},
        {"fachrichtung_code": ["TFA"]},
        {"fachrichtung_code": "TFA", "region": "Nord"},
    ],
    "icd_suchen": [
        {},
        {"text": 5},
        {"text": ["Testdiagnose B"]},
        {"text": "x", "conn": None},
        {"diagnose": "x"},
    ],
}


def test_tools_enthaelt_genau_die_neun_definitionen():
    assert len(NAMEN) == 9
    assert list(TOOLS) == NAMEN
    for name, tool in TOOLS.items():
        assert isinstance(tool, Tool)
        assert tool.name == name
        assert callable(tool.fn)
        assert callable(getattr(wissen, name))
    assert set(BEISPIELE) == set(NAMEN) == set(SCHEMA_UNGUELTIG)


@pytest.mark.parametrize("name", NAMEN)
def test_schema_ist_strikt(name):
    schema = TOOLS[name].input_schema
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == list(schema["properties"])
    for feld, knoten in schema["properties"].items():
        assert "type" in knoten, feld
        assert knoten.get("description"), feld
        if knoten["type"] == "array":
            assert knoten["items"] == {"type": "string"}
    # Was die API als Tool-Definition bekommt, muss JSON sein.
    json.dumps(
        {"name": name, "description": TOOLS[name].description, "input_schema": schema}, ensure_ascii=False
    )


@pytest.mark.parametrize("name", NAMEN)
def test_beschreibung_sagt_exakt_und_nicht_gefunden(name):
    text = TOOLS[name].description
    assert "exakt" in text
    assert "nicht gefunden" in text
    assert "keine Schätzung" in text
    assert "Beispielauszug" in text
    assert len(text) < 1024


@pytest.mark.parametrize("name", NAMEN)
def test_fn_mit_schema_gueltiger_eingabe_liefert_json(kb, name):
    (tool,) = tools_for(name, conn=kb)
    for eingabe, erwartet in BEISPIELE[name]:
        jsonschema.validate(eingabe, tool.input_schema)
        ergebnis = tool.fn(dict(eingabe))
        assert isinstance(ergebnis, dict)
        assert "fehler" not in ergebnis, ergebnis
        for schluessel, wert in erwartet.items():
            assert ergebnis[schluessel] == wert, (eingabe, ergebnis)
        # So verpackt llm.call das Tool-Ergebnis für das Modell.
        assert json.loads(json.dumps(ergebnis, ensure_ascii=False)) == ergebnis


@pytest.mark.parametrize("name", NAMEN)
def test_fn_mit_schema_ungueltiger_eingabe_liefert_fehler_statt_exception(kb, name):
    (tool,) = tools_for(name, conn=kb)
    validator = jsonschema.Draft202012Validator(tool.input_schema)
    for eingabe in SCHEMA_UNGUELTIG[name]:
        assert not validator.is_valid(eingabe), eingabe
        ergebnis = tool.fn(dict(eingabe))
        assert set(ergebnis) == {"fehler"}, (eingabe, ergebnis)
        json.dumps(ergebnis, ensure_ascii=False)


@pytest.mark.parametrize("eingabe", [None, "90001", ["90001"], 5])
def test_fn_lehnt_eingabe_ab_die_kein_objekt_ist(kb, eingabe):
    (tool,) = tools_for("ebm_lookup", conn=kb)
    assert set(tool.fn(eingabe)) == {"fehler"}


def test_standort_suchen_region_darf_im_aufruf_fehlen(kb):
    """Schema verlangt `region` (strikt, null erlaubt); `fn` nimmt es trotzdem ohne."""
    (tool,) = tools_for("standort_suchen", conn=kb)
    assert tool.fn({"fachrichtung_code": "TFA"}) == tool.fn({"fachrichtung_code": "TFA", "region": None})


def test_fn_veraendert_die_eingabe_nicht(kb):
    (tool,) = tools_for("ausschluss_pruefen", conn=kb)
    eingabe = {"codes": [" 90002 ", "90001", "90001"]}
    tool.fn(eingabe)
    assert eingabe == {"codes": [" 90002 ", "90001", "90001"]}


def test_tools_for_waehlt_in_der_genannten_reihenfolge():
    auswahl = tools_for("icd_lookup", "ebm_lookup")
    assert [t.name for t in auswahl] == ["icd_lookup", "ebm_lookup"]
    assert auswahl[0] is TOOLS["icd_lookup"]
    assert tools_for() == []
    assert [t.name for t in tools_for(*NAMEN)] == NAMEN


def test_tools_for_unbekannter_name_ist_keyerror():
    with pytest.raises(KeyError, match="gibt_es_nicht"):
        tools_for("ebm_lookup", "gibt_es_nicht")


def test_tools_for_mit_conn_laesst_tools_unberuehrt(kb):
    (gebunden,) = tools_for("ebm_lookup", conn=kb)
    assert gebunden is not TOOLS["ebm_lookup"]
    assert gebunden.input_schema == TOOLS["ebm_lookup"].input_schema
    assert gebunden.description == TOOLS["ebm_lookup"].description


def test_tools_nutzen_ohne_conn_die_standard_wissensbasis(kb, monkeypatch):
    attrappe = types.ModuleType("src.knowledge.schema")
    attrappe.connect = lambda: kb
    monkeypatch.setitem(sys.modules, "src.knowledge.schema", attrappe)
    for name in NAMEN:
        eingabe, erwartet = BEISPIELE[name][0]
        ergebnis = TOOLS[name].fn(dict(eingabe))
        for schluessel, wert in erwartet.items():
            assert ergebnis[schluessel] == wert


def test_modul_importiert_schema_nicht_auf_modulebene():
    from pathlib import Path

    for datei in Path(wissen.__file__).parent.glob("*.py"):
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            if "knowledge.schema" in zeile and "import" in zeile:
                assert zeile.startswith(("    ", "\t")), f"{datei.name}: {zeile}"


def test_kein_sdk_import_in_den_tools():
    from pathlib import Path

    for datei in Path(wissen.__file__).parent.glob("*.py"):
        text = datei.read_text(encoding="utf-8")
        assert "import anthropic" not in text and "from anthropic" not in text, datei.name
