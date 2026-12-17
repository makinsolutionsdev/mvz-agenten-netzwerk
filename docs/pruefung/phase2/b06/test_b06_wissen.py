"""B06 (Prüfer, T23): Prüfung der Wissensbasis gegen Vertrag Phase 2, Abschnitt 1.

Diese Tests behaupten die zugesagte Eigenschaft. Ein roter Test ist ein Befund (Nummer im Namen
bzw. im Docstring). Sie gehören nicht zur Suite. Ausführen siehe README.md in diesem Ordner.
Alle Daten sind die synthetischen Beispieldaten des Repos.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.knowledge import regeln, schema
from src.knowledge import tools as t

ROOT = Path(schema.__file__).resolve().parents[2]


def _rows(sql: str, *params):
    return schema.connect().execute(sql, params).fetchall()


# --- Vertrag 1.1: DDL wörtlich ---------------------------------------------------------------------


def _vertrags_ddl() -> str:
    text = (ROOT / "docs" / "vertraege-phase2.md").read_text(encoding="utf-8")
    return re.search(r"```sql\n(.*?)```", text, re.S).group(1).strip()


def test_ddl_woertlich_wie_vertrag():
    assert schema.SCHEMA_SQL.strip() == _vertrags_ddl()


def test_ddl_der_testdatenbank_von_b04_woertlich_wie_vertrag():
    from tests.knowledge.conftest import SCHEMA_SQL

    assert SCHEMA_SQL.strip() == _vertrags_ddl()


# --- Nachzählen der Zahlen aus STAND.md (T20) ------------------------------------------------------

GEMELDET = {
    "SELECT count(*) FROM meta": 4,
    "SELECT count(*) FROM fachrichtung": 8,
    "SELECT count(*) FROM standort": 4,
    "SELECT count(*) FROM standort_fachrichtung": 17,
    "SELECT count(*) FROM ebm": 39,
    "SELECT count(*) FROM ebm WHERE fachrichtung_code IS NULL": 4,
    "SELECT count(*) FROM ebm WHERE min_alter IS NOT NULL OR max_alter IS NOT NULL": 11,
    "SELECT count(*) FROM ebm WHERE geschlecht IS NOT NULL": 6,
    "SELECT count(*) FROM ebm WHERE diagnose_pflicht = 1": 16,
    "SELECT count(*) FROM ebm WHERE max_pro_quartal IS NOT NULL": 27,
    "SELECT count(*) FROM ebm_ausschluss": 11,
    "SELECT count(*) FROM ebm_diagnose": 35,
    "SELECT count(*) FROM icd": 55,
    "SELECT count(*) FROM icd WHERE geschlecht IS NOT NULL": 9,
    "SELECT count(*) FROM icd WHERE min_alter IS NOT NULL OR max_alter IS NOT NULL": 5,
    "SELECT count(*) FROM ueberweisungsregel": 8,
}


@pytest.mark.parametrize("sql", list(GEMELDET))
def test_gemeldete_mengen(sql):
    assert _rows(sql)[0][0] == GEMELDET[sql]


def test_gemeldete_wortzahlen():
    gemeldet = {"abrechnung": 575, "arztbrief": 577, "datenschutz": 584, "eingang": 570, "ueberweisung": 577}
    assert {b: len(regeln.load(b).split()) for b in regeln.BEREICHE} == gemeldet


# --- Kennzeichnung ---------------------------------------------------------------------------------


def test_kennzeichnung_in_jeder_datei_und_meta():
    for pfad in sorted(schema.DATA_DIR.glob("*.json")):
        erstes = json.loads(pfad.read_text(encoding="utf-8"))[0]
        assert erstes["_hinweis"].startswith("Vereinfachter Beispielauszug"), pfad.name
    wert = _rows("SELECT value FROM meta WHERE key='kennzeichnung'")[0][0]
    assert wert.startswith("Vereinfachter Beispielauszug")
    for b in regeln.BEREICHE:
        assert regeln.load(b).splitlines()[0].startswith("Vereinfachtes Beispiel")


# --- „rät nie“: unbekannter Schlüssel → nicht gefunden oder klarer Fehler --------------------------

ZWSP, NBSP, KYR_I, VOLLBREIT = "​", " ", "І", "９００１０"

EBM_FALSCH = [
    "9001",
    "900100",
    "90010.0",
    "+90010",
    "090010",
    "90 010",
    "90010" + ZWSP,
    ZWSP + "90010",
    VOLLBREIT,
    "90010' OR '1'='1",
    "90010 OR 1=1",
    "9001%",
    "9001_",
    "90010;",
    "90010\x00",
    "90010\n90011",
    "٩٠٠١٠",
]


@pytest.mark.parametrize("code", EBM_FALSCH)
def test_ebm_lookup_raet_nicht(code):
    ergebnis = t.ebm_lookup(code)
    assert ergebnis.get("gefunden") is False or set(ergebnis) == {"fehler"}, ergebnis
    assert "bezeichnung" not in ergebnis


@pytest.mark.parametrize(
    "code", [90010, 90010.0, None, True, ["90010"], {"code": "90010"}, b"90010", "9" * 10_000]
)
def test_ebm_lookup_falscher_typ_ist_klarer_fehler(code):
    assert set(t.ebm_lookup(code)) == {"fehler"}


ICD_FALSCH = [
    "i10.9",
    "I10",
    "I10.",
    "I10.90",
    "I109",
    "I10,9",
    "I10 .9",
    "I10.9" + ZWSP,
    KYR_I + "10.9",
    "Ｉ10.9",
    "I1O.9",
    "I10.9' --",
    "I10.9 OR 1=1",
    "I%",
    "C6",
    "c61",
    "C61.0",
]


@pytest.mark.parametrize("code", ICD_FALSCH)
def test_icd_lookup_raet_nicht(code):
    ergebnis = t.icd_lookup(code)
    assert ergebnis.get("gefunden") is False or set(ergebnis) == {"fehler"}, ergebnis
    assert "bezeichnung" not in ergebnis


@pytest.mark.parametrize("code", EBM_FALSCH + ICD_FALSCH)
def test_alter_geschlecht_raet_nicht(code):
    ergebnis = t.alter_geschlecht_pruefen(code, 40, "w")
    assert ergebnis.get("gefunden") is False or set(ergebnis) == {"fehler"}, ergebnis
    assert "zulaessig" not in ergebnis


@pytest.mark.parametrize(
    ("alter", "geschlecht"),
    [
        ("40", "w"),
        (40.0, "w"),
        (40.5, "w"),
        (True, "w"),
        (None, "w"),
        (-1, "w"),
        (40, "W"),
        (40, "d"),
        (40, None),
        (40, 1),
        (40, ""),
    ],
)
def test_alter_geschlecht_ungueltige_angaben_sind_fehler(alter, geschlecht):
    assert set(t.alter_geschlecht_pruefen("96010", alter, geschlecht)) == {"fehler"}


def test_ausschluss_unbekannte_nehmen_nicht_teil():
    ergebnis = t.ausschluss_pruefen(["90010", "9001", "90011 ", VOLLBREIT, "90011' OR '1'='1"])
    assert [(k["code_a"], k["code_b"]) for k in ergebnis["konflikte"]] == [("90010", "90011")]
    assert ergebnis["unbekannt"] == ["9001", VOLLBREIT, "90011' OR '1'='1"]


@pytest.mark.parametrize(
    "suche",
    [
        "kard",
        "Kard",
        "KAR",
        "Kardio",
        "Kardiologi",
        "Kardiologie!",
        "Kardiologe",
        "Herz",
        "Hausarzt",
        "haus",
        "%",
        "KARD' OR '1'='1",
        "Kardio logie",
        "Gynäkologie",
    ],
)
def test_fachrichtung_suchen_raet_nicht(suche):
    ergebnis = t.fachrichtung_suchen(suche)
    assert ergebnis.get("gefunden") is False or set(ergebnis) == {"fehler"}, ergebnis


@pytest.mark.parametrize(
    "suche",
    ["Kardiologie", "Gaſtroenterologie", "Allgemeinmediźin"],
)
def test_b06_fachrichtung_name_unicode_verwechslungszeichen(suche):
    """Befundkandidat: casefold bildet Kelvin-Zeichen (U+212A) auf k und langes s (U+017F) auf s ab.

    Vertrag: „exakt ohne Groß-/Kleinschreibung (Name)“. Ein Name mit fremdem Zeichen ist nicht der
    hinterlegte Name."""
    ergebnis = t.fachrichtung_suchen(suche)
    assert ergebnis.get("gefunden") is False or set(ergebnis) == {"fehler"}, ergebnis


@pytest.mark.parametrize("region", ["Oſt", "Weſt"])
def test_b06_region_unicode_verwechslungszeichen(region):
    ergebnis = t.standort_suchen("HAUS", region)
    assert set(ergebnis) == {"fehler"}, ergebnis


@pytest.mark.parametrize("code", ["kard", "Kardiologie", "KAR", "KARD ", "KARD%", "KARD' OR '1'='1"])
def test_standort_suchen_unbekannte_fachrichtung(code):
    ergebnis = t.standort_suchen(code)
    if code == "KARD ":  # Rand wird getrimmt, das ist dokumentiert
        assert ergebnis["fachrichtung_gefunden"] is True
        return
    assert ergebnis == {"fachrichtung_gefunden": False, "treffer": []}


@pytest.mark.parametrize("region", ["nord-ost", "Norden", "N", "", "Bayern", 1, ["Nord"]])
def test_standort_suchen_unbekannte_region_ist_fehler(region):
    assert set(t.standort_suchen("HAUS", region)) == {"fehler"}


def test_standort_suchen_region_ohne_standort_ist_leer_aber_kein_fehler():
    assert t.standort_suchen("HAUS", "Mitte") == {"fachrichtung_gefunden": True, "treffer": []}


@pytest.mark.parametrize("code", ["kard", "Kardiologie", "KAR", "XXX", "KARD;", "%"])
def test_ueberweisungsregel_raet_nicht(code):
    assert t.ueberweisungsregel(code) == {"gefunden": False, "fachrichtung_code": code}


# --- diagnose_pruefen: der Präfix-Vergleich (B04-A4, W1) -------------------------------------------


@pytest.mark.parametrize(
    "icd",
    ["I20", "I200", "I20.777", "I20XYZ", "I20' OR 1=1 --", "I20.9" + ZWSP, "I20 ist erfunden"],
)
def test_b06_diagnose_pflicht_wird_nicht_durch_nicht_hinterlegten_code_erfuellt(icd):
    """Befund: `erfuellt: true` stützt sich auf einen Code, den es in der Wissensbasis nicht gibt.

    91011 (Belastungs-EKG) hat Diagnosepflicht mit Präfixen I20, I25. Hinterlegt ist nur I20.9."""
    assert t.icd_lookup(icd).get("gefunden") is not True
    ergebnis = t.diagnose_pruefen("91011", [icd])
    assert ergebnis["erfuellt"] is False, ergebnis
    assert ergebnis["passende"] == [], ergebnis


def test_diagnose_pruefen_kuerzer_falsch_klein():
    for icd in ["I2", "I", "i20.9", "I 20.9", "X" + "I20.9"]:
        ergebnis = t.diagnose_pruefen("91011", [icd])
        assert ergebnis["erfuellt"] is False and ergebnis["passende"] == [], (icd, ergebnis)
    assert t.diagnose_pruefen("9101", ["I20.9"]) == {"gefunden": False, "ebm_code": "9101"}
    assert set(t.diagnose_pruefen("91011", "I20.9")) == {"fehler"}
    assert set(t.diagnose_pruefen("91011", None)) == {"fehler"}


def test_regeltext_und_tool_zu_nicht_gefundenem_code_stimmen_ueberein():
    """abrechnung.md: „Ein nicht gefundener Code begründet nichts“ – das Tool muss dazu passen."""
    assert "Ein nicht gefundener Code begründet nichts" in regeln.load("abrechnung")
    assert t.diagnose_pruefen("90110", ["E11.12345"])["erfuellt"] is False


# --- Tool-Definitionen ------------------------------------------------------------------------------


def test_acht_tools_mit_namen_aus_vertrag():
    assert sorted(t.TOOLS) == sorted(
        [
            "ebm_lookup",
            "icd_lookup",
            "ausschluss_pruefen",
            "alter_geschlecht_pruefen",
            "diagnose_pruefen",
            "fachrichtung_suchen",
            "standort_suchen",
            "ueberweisungsregel",
        ]
    )
    for name, tool in t.TOOLS.items():
        assert tool.name == name and tool.description and tool.input_schema["type"] == "object"
    assert [x.name for x in t.tools_for("icd_lookup", "ebm_lookup")] == ["icd_lookup", "ebm_lookup"]
    with pytest.raises(KeyError):
        t.tools_for("gibt_es_nicht")


@pytest.mark.parametrize(
    "eingabe",
    [
        None,
        "90010",
        [],
        {},
        {"code": "90010", "conn": None},
        {"code": "90010", "extra": 1},
        {"Code": "90010"},
        {1: "x"},
    ],
)
def test_tool_fn_ungueltige_eingabe_ist_fehler_keine_exception(eingabe):
    assert set(t.TOOLS["ebm_lookup"].fn(eingabe)) == {"fehler"}


def test_tool_fn_ergebnisse_sind_json_faehig_gegen_echte_daten():
    aufrufe = {
        "ebm_lookup": {"code": "96020"},
        "icd_lookup": {"code": "Z34.9"},
        "ausschluss_pruefen": {"codes": ["90100", "90101", "90102", "00000"]},
        "alter_geschlecht_pruefen": {"code": "96020", "alter": 60, "geschlecht": "m"},
        "diagnose_pruefen": {"ebm_code": "96020", "icd_codes": ["Z34.9", "I10.9"]},
        "fachrichtung_suchen": {"name_oder_code": "gynäkologie"},
        "standort_suchen": {"fachrichtung_code": "URO", "region": None},
        "ueberweisungsregel": {"fachrichtung_code": "HAUS"},
    }
    for name, eingabe in aufrufe.items():
        ergebnis = t.TOOLS[name].fn(eingabe)
        assert "fehler" not in ergebnis, (name, ergebnis)
        json.dumps(ergebnis)
    assert len(t.TOOLS["ausschluss_pruefen"].fn(aufrufe["ausschluss_pruefen"])["konflikte"]) == 3
    assert len(t.TOOLS["alter_geschlecht_pruefen"].fn(aufrufe["alter_geschlecht_pruefen"])["gruende"]) == 2


# --- Innere Stimmigkeit der Beispieldaten (als Beispiel, nicht fachlich: A05) ----------------------


def test_diagnosepflicht_ziffer_mit_geschlecht_hat_nur_vertraegliche_diagnosen():
    """Eine Ziffer nur für w darf nicht ausschließlich über Diagnosen nur für m erfüllbar sein (und umgekehrt)."""
    for e in _rows("SELECT code, geschlecht FROM ebm WHERE diagnose_pflicht=1 AND geschlecht IS NOT NULL"):
        praefixe = [r[0] for r in _rows("SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code=?", e["code"])]
        for p in praefixe:
            for i in _rows("SELECT code, geschlecht FROM icd WHERE code LIKE ? || '%'", p):
                assert i["geschlecht"] in (None, e["geschlecht"]), (e["code"], i["code"])


def test_altersfenster_von_ziffer_und_passender_diagnose_ueberschneiden_sich():
    for e in _rows("SELECT code, min_alter, max_alter FROM ebm WHERE diagnose_pflicht=1"):
        for (p,) in _rows("SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code=?", e["code"]):
            for i in _rows("SELECT code, min_alter, max_alter FROM icd WHERE code LIKE ? || '%'", p):
                lo = max(e["min_alter"] or 0, i["min_alter"] or 0)
                hi = min(
                    e["max_alter"] if e["max_alter"] is not None else 200,
                    i["max_alter"] if i["max_alter"] is not None else 200,
                )
                assert lo <= hi, (e["code"], i["code"])


def test_ausschlusspaare_haben_verstaendlichen_grund_und_gleiche_oder_keine_fachrichtung():
    for r in _rows(
        "SELECT a.code_a, a.code_b, a.grund, x.fachrichtung_code fa, y.fachrichtung_code fb "
        "FROM ebm_ausschluss a JOIN ebm x ON x.code=a.code_a JOIN ebm y ON y.code=a.code_b"
    ):
        assert len(r["grund"].split()) >= 5, tuple(r)
        assert r["fa"] is None or r["fb"] is None or r["fa"] == r["fb"], tuple(r)


def test_jede_fachrichtung_erreichbar_und_jede_region_besetzt():
    for (code,) in _rows("SELECT code FROM fachrichtung"):
        assert t.standort_suchen(code)["treffer"], code
        assert _rows("SELECT count(*) FROM ebm WHERE fachrichtung_code=?", code)[0][0] >= 1, code
    besetzt = {r[0] for r in _rows("SELECT DISTINCT region FROM standort")}
    assert besetzt == {"Nord", "Süd", "Ost", "West", "Mitte"}, (
        f"Region ohne Standort: {schema.REGIONEN - besetzt}"
    )


def test_praefix_trifft_nur_codes_auf_punktgrenze():
    """Kein hinterlegtes Präfix darf mitten in einen anderen hinterlegten Code hineinpassen."""
    for (p,) in _rows("SELECT DISTINCT icd_praefix FROM ebm_diagnose"):
        for (c,) in _rows("SELECT code FROM icd WHERE code LIKE ? || '%'", p):
            assert c == p or c.startswith(p + "."), (p, c)


def test_namen_sind_erkennbar_synthetisch():
    for r in _rows("SELECT name, ort FROM standort"):
        assert "synthetisch" in r["name"].lower(), r["name"]
        assert re.search(r"Beispiel|Test|Probe|Demo|Muster|Fiktiv|Erfunden", r["ort"]), r["ort"]


def test_ebm_ziffern_im_frei_gewaehlten_bereich():
    assert all(r[0].startswith("9") and len(r[0]) == 5 for r in _rows("SELECT code FROM ebm"))


# --- Regelwissen -----------------------------------------------------------------------------------


def test_regeltexte_nennen_nur_tools_die_es_gibt_und_keine_tabellennamen_falsch():
    for b in regeln.BEREICHE:
        for name in re.findall(r"`([^`]*)`", regeln.load(b)):
            assert name in t.TOOLS, (b, name)


def test_regeltexte_stabil_ohne_datum_und_zufall():
    for b in regeln.BEREICHE:
        text = regeln.load(b)
        assert not re.search(r"\d", text), b
        assert text == (Path(regeln.__file__).parent / f"{b}.md").read_text(encoding="utf-8")
        assert "\r" not in text and "\t" not in text


def test_regeltexte_behaupten_kein_geltendes_recht():
    for b in regeln.BEREICHE:
        text = regeln.load(b)
        assert not re.search(
            r"§|DSGVO|SGB|BDSG|Bundesmantelvertrag|gesetzlich vorgeschrieben|laut Gesetz|amtlich gilt", text
        ), b
        assert (
            "keine amtliche" in text.splitlines()[0]
            or "keine Wiedergabe geltenden Rechts" in text.splitlines()[0]
        ), b


def test_arztbrief_verlangt_abgleich_der_bezeichnung_nach_icd_lookup():
    """Befundkandidat: Es gibt kein Tool für die Suche nach Bezeichnung. Der Text verlangt nur, dass der
    Code existiert – nicht, dass die Bezeichnung aus dem Tool zur diktierten Diagnose passt."""
    text = regeln.load("arztbrief").lower()
    assert "bezeichnung" in text
