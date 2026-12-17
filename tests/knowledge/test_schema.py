"""Wissensbasis (T20): Aufbau, Mengen, Kennzeichnung, Durchsetzung der Regeln, Lesezugriff."""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading

import pytest

from src.knowledge import schema

FACHRICHTUNGEN = {
    "KARD": "Kardiologie",
    "ORTH": "Orthopädie",
    "DERM": "Dermatologie",
    "NEUR": "Neurologie",
    "GAST": "Gastroenterologie",
    "GYN": "Gynäkologie",
    "URO": "Urologie",
    "HAUS": "Allgemeinmedizin",
}
PFLICHTFELDER = {"diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit", "zuweiser"}


@pytest.fixture(scope="module")
def db() -> sqlite3.Connection:
    """Frisch gebaute Datenbank, unabhängig vom Cache in ``connect()``."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema.build(conn)
    yield conn
    conn.close()


def anzahl(conn: sqlite3.Connection, sql: str) -> int:
    return conn.execute(sql).fetchone()[0]


def kaputt(tmp_path, monkeypatch, tabelle: str, aendern) -> sqlite3.Connection:
    """Kopiert die Quelldaten, verändert eine Datei und richtet ``DATA_DIR`` darauf."""
    ziel = tmp_path / "knowledge"
    shutil.copytree(schema.DATA_DIR, ziel)
    pfad = ziel / f"{tabelle}.json"
    zeilen = json.loads(pfad.read_text(encoding="utf-8"))
    zeilen = aendern(zeilen) or zeilen
    pfad.write_text(json.dumps(zeilen, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(schema, "DATA_DIR", ziel)
    return sqlite3.connect(":memory:")


# --- Aufbau und Mengen -------------------------------------------------------------------------


def test_aufbau_legt_alle_tabellen_an(db):
    tabellen = {z[0] for z in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tabellen == set(schema.TABELLEN)
    assert anzahl(db, "PRAGMA foreign_keys") == 1
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_spalten_wie_im_vertrag(db):
    erwartet = {
        "meta": ["key", "value"],
        "fachrichtung": ["code", "name", "beschreibung"],
        "standort": ["code", "name", "ort", "region"],
        "standort_fachrichtung": ["standort_code", "fachrichtung_code"],
        "ebm": [
            "code",
            "bezeichnung",
            "fachrichtung_code",
            "punkte",
            "min_alter",
            "max_alter",
            "geschlecht",
            "diagnose_pflicht",
            "max_pro_quartal",
        ],
        "ebm_ausschluss": ["code_a", "code_b", "grund"],
        "ebm_diagnose": ["ebm_code", "icd_praefix"],
        "icd": ["code", "bezeichnung", "kapitel", "geschlecht", "min_alter", "max_alter"],
        "ueberweisungsregel": ["fachrichtung_code", "pflichtfelder", "befund_frist_tage", "hinweis"],
    }
    for tabelle, spalten in erwartet.items():
        assert [z[1] for z in db.execute(f"PRAGMA table_info({tabelle})")] == spalten, tabelle


def test_mengen_laut_vertrag(db):
    assert anzahl(db, "SELECT count(*) FROM fachrichtung") == 8
    assert anzahl(db, "SELECT count(*) FROM standort") == 4
    assert 30 <= anzahl(db, "SELECT count(*) FROM ebm") <= 40
    assert 40 <= anzahl(db, "SELECT count(*) FROM icd") <= 60
    assert anzahl(db, "SELECT count(*) FROM ebm_ausschluss") >= 8
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE min_alter IS NOT NULL OR max_alter IS NOT NULL") >= 3
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE geschlecht IS NOT NULL") >= 3
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE geschlecht='w'") >= 1
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE geschlecht='m'") >= 1
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE diagnose_pflicht=1") >= 6
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE max_pro_quartal IS NOT NULL") >= 3
    assert anzahl(db, "SELECT count(*) FROM icd WHERE geschlecht IS NOT NULL") >= 3
    assert anzahl(db, "SELECT count(*) FROM icd WHERE min_alter IS NOT NULL OR max_alter IS NOT NULL") >= 3
    assert anzahl(db, "SELECT count(*) FROM ueberweisungsregel") == 8


def test_fachrichtungen_haben_die_vereinbarten_codes(db):
    assert {z["code"]: z["name"] for z in db.execute("SELECT code, name FROM fachrichtung")} == FACHRICHTUNGEN


def test_standorte_und_zuordnung(db):
    standorte = {z["code"]: z["region"] for z in db.execute("SELECT code, region FROM standort")}
    assert standorte == {"S01": "Nord", "S02": "Süd", "S03": "Ost", "S04": "West"}
    je_fach: dict[str, set[str]] = {}
    for z in db.execute("SELECT standort_code, fachrichtung_code FROM standort_fachrichtung"):
        je_fach.setdefault(z["fachrichtung_code"], set()).add(z["standort_code"])
    assert set(je_fach) == set(FACHRICHTUNGEN)
    assert je_fach["HAUS"] == set(standorte)
    nicht_ueberall = [f for f, orte in je_fach.items() if len(orte) < len(standorte)]
    assert sorted(nicht_ueberall) == sorted(set(FACHRICHTUNGEN) - {"HAUS"})


def test_ebm_ziffern_sind_fuenfstelliger_text(db):
    for z in db.execute("SELECT code, typeof(code) AS typ, punkte FROM ebm"):
        assert z["typ"] == "text"
        assert len(z["code"]) == 5 and z["code"].isdigit()
        assert z["punkte"] > 0
    assert anzahl(db, "SELECT count(*) FROM ebm WHERE fachrichtung_code IS NULL") >= 1
    je_fach = {
        z[0]
        for z in db.execute("SELECT DISTINCT fachrichtung_code FROM ebm WHERE fachrichtung_code IS NOT NULL")
    }
    assert je_fach == set(FACHRICHTUNGEN)


def test_alter_und_geschlecht_sind_schluessig(db):
    for tabelle in ("ebm", "icd"):
        for z in db.execute(f"SELECT code, geschlecht, min_alter, max_alter FROM {tabelle}"):
            assert z["geschlecht"] in (None, "w", "m"), z["code"]
            if z["min_alter"] is not None and z["max_alter"] is not None:
                assert z["min_alter"] <= z["max_alter"], z["code"]


# --- Kennzeichnung -----------------------------------------------------------------------------


def test_kennzeichnung_in_meta(db):
    wert = db.execute("SELECT value FROM meta WHERE key='kennzeichnung'").fetchone()[0]
    assert wert == schema.KENNZEICHNUNG
    assert wert.startswith("Vereinfachter Beispielauszug")


def test_jede_json_datei_beginnt_mit_hinweis():
    dateien = sorted(p.name for p in schema.DATA_DIR.glob("*.json"))
    assert dateien == sorted(f"{t}.json" for t in schema.TABELLEN)
    for name in dateien:
        inhalt = json.loads((schema.DATA_DIR / name).read_text(encoding="utf-8"))
        assert list(inhalt[0]) == ["_hinweis"], name
        assert inhalt[0]["_hinweis"].startswith("Vereinfachter Beispielauszug"), name
        assert all("_hinweis" not in zeile for zeile in inhalt[1:]), name


def test_hinweiszeile_wird_nicht_geladen(db):
    for tabelle in schema.TABELLEN:
        zeilen = json.loads((schema.DATA_DIR / f"{tabelle}.json").read_text(encoding="utf-8"))
        assert anzahl(db, f"SELECT count(*) FROM {tabelle}") == len(zeilen) - 1, tabelle


# --- Diagnosepflicht, Ausschlüsse, Überweisungsregeln ------------------------------------------


def test_jede_diagnosepflicht_ziffer_hat_praefix(db):
    pflicht = {z[0] for z in db.execute("SELECT code FROM ebm WHERE diagnose_pflicht=1")}
    mit_praefix = {z[0] for z in db.execute("SELECT DISTINCT ebm_code FROM ebm_diagnose")}
    assert pflicht == mit_praefix


def test_jedes_praefix_trifft_einen_icd_code(db):
    codes = [z[0] for z in db.execute("SELECT code FROM icd")]
    for z in db.execute("SELECT ebm_code, icd_praefix FROM ebm_diagnose"):
        assert z["icd_praefix"]
        assert any(c.startswith(z["icd_praefix"]) for c in codes), (z["ebm_code"], z["icd_praefix"])


def test_ausschlusspaare_sortiert_und_einmalig(db):
    paare = [
        (z["code_a"], z["code_b"]) for z in db.execute("SELECT code_a, code_b, grund FROM ebm_ausschluss")
    ]
    assert all(a < b for a, b in paare)
    assert len(set(paare)) == len(paare)
    assert anzahl(db, "SELECT count(*) FROM ebm_ausschluss WHERE trim(grund)=''") == 0


def test_ueberweisungsregeln_fuer_alle_fachrichtungen(db):
    regeln = db.execute("SELECT * FROM ueberweisungsregel").fetchall()
    assert {z["fachrichtung_code"] for z in regeln} == set(FACHRICHTUNGEN)
    for z in regeln:
        felder = json.loads(z["pflichtfelder"])
        assert isinstance(felder, list) and felder
        assert set(felder) <= PFLICHTFELDER, z["fachrichtung_code"]
        assert len(set(felder)) == len(felder)
        assert z["befund_frist_tage"] >= 1
        assert z["hinweis"].strip()


# --- Kaputte Daten führen zu einer klaren Meldung -----------------------------------------------


def test_fremdschluessel_ebm_fachrichtung(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen[5]["fachrichtung_code"] = "XXXX"

    conn = kaputt(tmp_path, monkeypatch, "ebm", aendern)
    with pytest.raises(schema.WissensbasisFehler) as fehler:
        schema.build(conn)
    meldung = str(fehler.value)
    assert "ebm.json, Zeile 5" in meldung and "XXXX" in meldung and "FOREIGN KEY" in meldung


def test_fremdschluessel_ausschluss_unbekannte_ziffer(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen.append({"code_a": "90010", "code_b": "99999", "grund": "Test"})

    conn = kaputt(tmp_path, monkeypatch, "ebm_ausschluss", aendern)
    with pytest.raises(schema.WissensbasisFehler, match=r"ebm_ausschluss\.json.*99999.*FOREIGN KEY"):
        schema.build(conn)


def test_check_unsortiertes_ausschlusspaar(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen.append({"code_a": "91000", "code_b": "90010", "grund": "Test"})

    conn = kaputt(tmp_path, monkeypatch, "ebm_ausschluss", aendern)
    with pytest.raises(schema.WissensbasisFehler, match=r"ebm_ausschluss\.json.*91000.*CHECK"):
        schema.build(conn)


def test_doppelter_schluessel(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen.append(dict(zeilen[1]))

    conn = kaputt(tmp_path, monkeypatch, "icd", aendern)
    with pytest.raises(schema.WissensbasisFehler, match=r"icd\.json.*UNIQUE"):
        schema.build(conn)


def test_pflichtspalte_fehlt(tmp_path, monkeypatch):
    def aendern(zeilen):
        del zeilen[1]["bezeichnung"]

    conn = kaputt(tmp_path, monkeypatch, "icd", aendern)
    with pytest.raises(schema.WissensbasisFehler, match=r"icd\.json, Zeile 1.*NOT NULL"):
        schema.build(conn)


def test_unbekannte_spalte(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen[1]["preis_euro"] = 12

    conn = kaputt(tmp_path, monkeypatch, "ebm", aendern)
    with pytest.raises(schema.WissensbasisFehler, match="unbekannte Spalte.*preis_euro"):
        schema.build(conn)


def test_diagnosepflicht_ohne_praefix(tmp_path, monkeypatch):
    def aendern(zeilen):
        return [z for z in zeilen if z.get("ebm_code") != "90110"]

    conn = kaputt(tmp_path, monkeypatch, "ebm_diagnose", aendern)
    with pytest.raises(schema.WissensbasisFehler, match="ebm 90110: Diagnosepflicht ohne Eintrag"):
        schema.build(conn)


def test_praefix_ohne_icd_treffer(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen.append({"ebm_code": "90110", "icd_praefix": "Q99"})

    conn = kaputt(tmp_path, monkeypatch, "ebm_diagnose", aendern)
    with pytest.raises(schema.WissensbasisFehler, match="'Q99' trifft keinen ICD-Code"):
        schema.build(conn)


def test_unzulaessige_werte_werden_gesammelt_gemeldet(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen[1]["geschlecht"] = "x"
        zeilen[2]["min_alter"] = 70
        zeilen[2]["max_alter"] = 10

    conn = kaputt(tmp_path, monkeypatch, "icd", aendern)
    with pytest.raises(schema.WissensbasisFehler) as fehler:
        schema.build(conn)
    meldung = str(fehler.value)
    assert "Geschlecht 'x' ist nicht erlaubt" in meldung
    assert "min_alter 70 liegt über max_alter 10" in meldung


def test_unbekanntes_pflichtfeld(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen[1]["pflichtfelder"] = ["diagnose", "lieblingsfarbe"]

    conn = kaputt(tmp_path, monkeypatch, "ueberweisungsregel", aendern)
    with pytest.raises(schema.WissensbasisFehler, match="unbekannte Pflichtfelder.*lieblingsfarbe"):
        schema.build(conn)


def test_kennzeichnung_fehlt(tmp_path, monkeypatch):
    def aendern(zeilen):
        return [z for z in zeilen if z.get("key") != "kennzeichnung"]

    conn = kaputt(tmp_path, monkeypatch, "meta", aendern)
    with pytest.raises(schema.WissensbasisFehler, match="kennzeichnung"):
        schema.build(conn)


def test_hinweis_fehlt(tmp_path, monkeypatch):
    def aendern(zeilen):
        return zeilen[1:]

    conn = kaputt(tmp_path, monkeypatch, "standort", aendern)
    with pytest.raises(schema.WissensbasisFehler, match=r"standort\.json.*_hinweis"):
        schema.build(conn)


def test_datei_fehlt(tmp_path, monkeypatch):
    conn = kaputt(tmp_path, monkeypatch, "icd", lambda zeilen: None)
    (schema.DATA_DIR / "icd.json").unlink()
    with pytest.raises(schema.WissensbasisFehler, match=r"icd\.json: Datei fehlt"):
        schema.build(conn)


def test_fehlgeschlagener_aufbau_hinterlaesst_keine_daten(tmp_path, monkeypatch):
    def aendern(zeilen):
        zeilen.append({"ebm_code": "90110", "icd_praefix": "Q99"})

    conn = kaputt(tmp_path, monkeypatch, "ebm_diagnose", aendern)
    with pytest.raises(schema.WissensbasisFehler):
        schema.build(conn)
    assert anzahl(conn, "SELECT count(*) FROM ebm") == 0


# --- connect(): gecacht und nur lesend ---------------------------------------------------------


def test_connect_ist_gecacht():
    assert schema.connect() is schema.connect()


def test_connect_liefert_zeilen_mit_spaltennamen():
    conn = schema.connect()
    assert conn.row_factory is sqlite3.Row
    zeile = conn.execute("SELECT * FROM fachrichtung WHERE code='KARD'").fetchone()
    assert zeile["name"] == "Kardiologie"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA query_only").fetchone()[0] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO fachrichtung (code, name, beschreibung) VALUES ('TEST', 'Test', 'Test')",
        "UPDATE ebm SET punkte = 1",
        "DELETE FROM icd",
        "DROP TABLE meta",
        "CREATE TABLE fremd (x TEXT)",
    ],
)
def test_connect_ist_nur_lesend(sql):
    conn = schema.connect()
    vorher = anzahl(conn, "SELECT count(*) FROM icd")
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute(sql)
    assert anzahl(conn, "SELECT count(*) FROM icd") == vorher


def test_connect_aus_anderem_thread_nutzbar():
    ergebnis: list = []

    def lesen():
        try:
            conn = schema.connect()
            ergebnis.append((conn, conn.execute("SELECT count(*) FROM standort").fetchone()[0]))
        except Exception as exc:  # noqa: BLE001
            ergebnis.append(exc)

    faden = threading.Thread(target=lesen)
    faden.start()
    faden.join(timeout=10)
    assert ergebnis == [(schema.connect(), 4)]


def test_wissensbasis_ist_nicht_medic_db():
    dateien = schema.connect().execute("PRAGMA database_list").fetchall()
    assert [z["file"] for z in dateien] == [""]
