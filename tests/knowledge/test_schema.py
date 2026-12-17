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


# --- Nacharbeit nach Prüfung B06 ---------------------------------------------------------------


def test_ddl_woertlich_wie_vertrag():
    """B06-5: ``SCHEMA_SQL`` ist Wort für Wort der SQL-Block aus Vertrag 1.1."""
    import re

    vertrag = schema.DATA_DIR.parents[1] / "docs" / "vertraege-phase2.md"
    block = re.search(r"```sql\n(.*?)```", vertrag.read_text(encoding="utf-8"), re.S).group(1)
    assert schema.SCHEMA_SQL.strip() == block.strip()


def _neue_ziffer(code) -> dict:
    return {
        "code": code,
        "bezeichnung": "Testzeile",
        "fachrichtung_code": None,
        "punkte": 10,
        "min_alter": None,
        "max_alter": None,
        "geschlecht": None,
        "diagnose_pflicht": 0,
        "max_pro_quartal": None,
    }


def _setze(index: int, **werte):
    def aendern(zeilen):
        zeilen[index].update(werte)

    return aendern


def _haenge_an(zeile: dict):
    def aendern(zeilen):
        zeilen.append(zeile)

    return aendern


def _ohne(feld: str, wert: str):
    def aendern(zeilen):
        return [z for z in zeilen if z.get(feld) != wert]

    return aendern


# Je Inhaltsregel aus ``_pruefe_inhalt`` ein Fall: (Kennung, Tabelle, Änderung, erwarteter Meldungsteil).
INHALTSREGELN = [
    ("region", "standort", _setze(1, region="Nordost"), "standort S01: Region 'Nordost' ist nicht erlaubt"),
    (
        "synthetik-name",
        "standort",
        _setze(1, name="Praxis am Markt"),
        "standort S01: Name 'Praxis am Markt' trägt",
    ),
    (
        "synthetik-ort",
        "standort",
        _setze(1, ort="Hafenstadt"),
        "standort S01: Ort 'Hafenstadt' enthält keines",
    ),
    (
        "ziffer-vierstellig",
        "ebm",
        _haenge_an(_neue_ziffer("9999")),
        "ebm '9999': Ziffer muss ein fünfstelliger",
    ),
    (
        "ziffer-buchstabe",
        "ebm",
        _haenge_an(_neue_ziffer("9000A")),
        "ebm '9000A': Ziffer muss ein fünfstelliger",
    ),
    ("punkte-null", "ebm", _setze(1, punkte=0), "ebm 90010: punkte 0 muss eine Zahl über 0 sein"),
    ("punkte-text", "ebm", _setze(1, punkte="viel"), "ebm 90010: punkte 'viel' muss eine Zahl über 0 sein"),
    ("max-pro-quartal", "ebm", _setze(1, max_pro_quartal=0), "ebm 90010: max_pro_quartal 0 muss leer oder"),
    ("pflicht-0-1", "ebm", _setze(1, diagnose_pflicht=2), "ebm 90010: diagnose_pflicht 2 muss 0 oder 1 sein"),
    ("alter-negativ", "ebm", _setze(1, min_alter=-1), "ebm 90010: min_alter -1 ist keine Zahl ab 0"),
    ("ebm-geschlecht", "ebm", _setze(1, geschlecht="d"), "ebm 90010: Geschlecht 'd' ist nicht erlaubt"),
    (
        "praefix-ohne-pflicht",
        "ebm_diagnose",
        _haenge_an({"ebm_code": "90010", "icd_praefix": "I10"}),
        "ebm_diagnose 90010: Präfix für eine Ziffer ohne Diagnosepflicht",
    ),
    (
        "praefix-mitten-im-code",
        "ebm_diagnose",
        _haenge_an({"ebm_code": "90110", "icd_praefix": "E1"}),
        "ebm_diagnose 90110: Präfix 'E1' trifft keinen ICD-Code",
    ),
    (
        "praefix-leer",
        "ebm_diagnose",
        _haenge_an({"ebm_code": "90110", "icd_praefix": ""}),
        "ebm_diagnose 90110: Präfix '' trifft keinen ICD-Code",
    ),
    (
        "frist",
        "ueberweisungsregel",
        _setze(1, befund_frist_tage=0),
        "befund_frist_tage 0 muss mindestens 1 sein",
    ),
    (
        "pflichtfelder-leer",
        "ueberweisungsregel",
        _setze(1, pflichtfelder=[]),
        "pflichtfelder muss eine nicht leere",
    ),
    (
        "pflichtfelder-doppelt",
        "ueberweisungsregel",
        _setze(1, pflichtfelder=["diagnose", "diagnose"]),
        "pflichtfelder muss eine nicht leere",
    ),
    (
        "fachrichtung-ohne-regel",
        "ueberweisungsregel",
        _ohne("fachrichtung_code", "HAUS"),
        "fachrichtung HAUS: Überweisungsregel fehlt",
    ),
    (
        "fachrichtung-ohne-standort",
        "standort_fachrichtung",
        _ohne("fachrichtung_code", "URO"),
        "fachrichtung URO: an keinem Standort vorhanden",
    ),
    (
        "kennzeichnung-anders",
        "meta",
        _setze(1, value="Vereinfachter Beispielauszug, anders"),
        "weicht von schema",
    ),
    (
        "icd-ohne-beginn",
        "icd",
        _setze(1, bezeichnung="Bluthochdruck"),
        "icd I10.9: Bezeichnung muss mit 'Beispiel: '",
    ),
    (
        "icd-nur-beginn",
        "icd",
        _setze(1, bezeichnung="Beispiel: "),
        "icd I10.9: Bezeichnung muss mit 'Beispiel: '",
    ),
    (
        "icd-katalogwendung",
        "icd",
        _setze(1, bezeichnung="Beispiel: Bluthochdruck, nicht näher bezeichnet"),
        "icd I10.9: Bezeichnung enthält die katalogtypische Wendung 'nicht näher bezeichnet'",
    ),
]


@pytest.mark.parametrize(
    ("tabelle", "aendern", "meldung"),
    [pytest.param(*fall[1:], id=fall[0]) for fall in INHALTSREGELN],
)
def test_inhaltsregel_wird_durchgesetzt(tmp_path, monkeypatch, tabelle, aendern, meldung):
    """B06-5: Jede Regel aus ``_pruefe_inhalt`` lehnt passend kaputte Daten mit klarer Meldung ab."""
    conn = kaputt(tmp_path, monkeypatch, tabelle, aendern)
    with pytest.raises(schema.WissensbasisFehler) as fehler:
        schema.build(conn)
    assert meldung in str(fehler.value)
    assert anzahl(conn, "SELECT count(*) FROM ebm") == 0


def test_standorte_sind_erkennbar_synthetisch(db):
    """B06-6: prüfbare Regel – Kennwort im Namen, eines der Kennworte im Ort."""
    for z in db.execute("SELECT code, name, ort FROM standort"):
        assert schema.SYNTHETIK_KENNWORT_NAME in z["name"].lower(), z["code"]
        assert any(wort in z["ort"] for wort in schema.SYNTHETIK_KENNWORTE_ORT), z["code"]


def _passende_icd(db, ebm_code: str) -> list[sqlite3.Row]:
    """ICD-Zeilen, die die Diagnosepflicht der Ziffer erfüllen (Präfix gleich oder Präfix + Punkt)."""
    return db.execute(
        "SELECT DISTINCT i.* FROM ebm_diagnose d JOIN icd i "
        "ON i.code = d.icd_praefix OR substr(i.code, 1, length(d.icd_praefix) + 1) = d.icd_praefix || '.' "
        "WHERE d.ebm_code = ?",
        (ebm_code,),
    ).fetchall()


def test_geschlecht_und_alter_von_ziffer_und_diagnose_passen_zusammen(db):
    """B06-6: Keine Ziffer verlangt eine Diagnose, die sie nach Geschlecht oder Alter selbst ausschließt."""
    geprueft = 0
    for e in db.execute(
        "SELECT code, geschlecht, min_alter, max_alter FROM ebm WHERE diagnose_pflicht=1"
    ).fetchall():
        diagnosen = _passende_icd(db, e["code"])
        assert diagnosen, e["code"]
        for i in diagnosen:
            paar = (e["code"], i["code"])
            if e["geschlecht"] is not None:
                assert i["geschlecht"] in (None, e["geschlecht"]), paar
            unten = max(e["min_alter"] or 0, i["min_alter"] or 0)
            oben = min(
                e["max_alter"] if e["max_alter"] is not None else 200,
                i["max_alter"] if i["max_alter"] is not None else 200,
            )
            assert unten <= oben, paar
            geprueft += 1
    assert geprueft >= anzahl(db, "SELECT count(*) FROM ebm_diagnose")


def test_praefixe_treffen_nur_auf_punktgrenze(db):
    """Nachtrag zu Vertrag 1.3: Ein Präfix passt auf den gleichen Code oder auf Präfix + Punkt, nie mitten hinein."""
    for (praefix,) in db.execute("SELECT DISTINCT icd_praefix FROM ebm_diagnose").fetchall():
        for (code,) in db.execute("SELECT code FROM icd WHERE code LIKE ? || '%'", (praefix,)):
            assert code == praefix or code.startswith(praefix + "."), (praefix, code)


def test_icd_bezeichnungen_sind_eigene_beispieltexte(db):
    """B06-4: fester Beginn, keine Katalogwendungen, jede Bezeichnung einmalig, Codes unverändert."""
    zeilen = db.execute("SELECT code, bezeichnung FROM icd").fetchall()
    for z in zeilen:
        text = z["bezeichnung"]
        assert text.startswith(schema.ICD_BEZEICHNUNG_BEGINN), z["code"]
        assert len(text[len(schema.ICD_BEZEICHNUNG_BEGINN) :].split()) >= 2, z["code"]
        assert not any(w in text.lower() for w in schema.ICD_KATALOGWENDUNGEN), z["code"]
    assert len({z["bezeichnung"] for z in zeilen}) == len(zeilen)
    codes = {z["code"] for z in zeilen}
    assert {
        "I10.9",
        "I20.9",
        "I48.9",
        "I50.9",
        "G40.9",
        "G43.9",
        "J45.9",
        "L30.9",
        "F03",
        "C61",
        "C53.9",
    } <= codes
