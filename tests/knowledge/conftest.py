"""Test-Wissensbasis für die Lookup-Tools (T21).

Die DDL steht wörtlich so in `docs/vertraege-phase2.md`, Abschnitt 1.1. Die Zeilen sind erfundene
Testdaten (Testfach, Testleistung, Testdiagnose) und haben mit den Beispieldaten aus `data/knowledge`
nichts zu tun. Den Test gegen die echten Beispieldaten ergänzt der Lead nach dem Zusammenführen.
"""

from __future__ import annotations

import sqlite3

import pytest

SCHEMA_SQL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- Pflichtzeile: key='kennzeichnung', value beginnt mit 'Vereinfachter Beispielauszug'

CREATE TABLE fachrichtung (
    code TEXT PRIMARY KEY,            -- z. B. 'KARD'
    name TEXT NOT NULL,               -- z. B. 'Kardiologie'
    beschreibung TEXT NOT NULL
);
CREATE TABLE standort (
    code TEXT PRIMARY KEY,            -- z. B. 'S01'
    name TEXT NOT NULL,               -- erfundener Name, erkennbar synthetisch
    ort TEXT NOT NULL,                -- erfundener Ortsname
    region TEXT NOT NULL              -- 'Nord' | 'Süd' | 'Ost' | 'West' | 'Mitte'
);
CREATE TABLE standort_fachrichtung (
    standort_code TEXT NOT NULL REFERENCES standort(code),
    fachrichtung_code TEXT NOT NULL REFERENCES fachrichtung(code),
    PRIMARY KEY (standort_code, fachrichtung_code)
);
CREATE TABLE ebm (
    code TEXT PRIMARY KEY,            -- fünfstellige Beispielziffer als Text
    bezeichnung TEXT NOT NULL,        -- selbst formuliert, kein Katalogwortlaut
    fachrichtung_code TEXT REFERENCES fachrichtung(code),  -- NULL = fachübergreifend
    punkte INTEGER NOT NULL,
    min_alter INTEGER,                -- NULL = keine Grenze, Jahre, einschließlich
    max_alter INTEGER,
    geschlecht TEXT,                  -- NULL | 'w' | 'm'
    diagnose_pflicht INTEGER NOT NULL DEFAULT 0,   -- 1 = braucht eine passende Diagnose
    max_pro_quartal INTEGER           -- NULL = unbegrenzt
);
CREATE TABLE ebm_ausschluss (
    code_a TEXT NOT NULL REFERENCES ebm(code),
    code_b TEXT NOT NULL REFERENCES ebm(code),
    grund TEXT NOT NULL,
    PRIMARY KEY (code_a, code_b),
    CHECK (code_a < code_b)           -- jedes Paar genau einmal, sortiert
);
CREATE TABLE ebm_diagnose (
    ebm_code TEXT NOT NULL REFERENCES ebm(code),
    icd_praefix TEXT NOT NULL,        -- z. B. 'I10' passt auf 'I10' und 'I10.9'
    PRIMARY KEY (ebm_code, icd_praefix)
);
CREATE TABLE icd (
    code TEXT PRIMARY KEY,            -- z. B. 'I10.9'
    bezeichnung TEXT NOT NULL,        -- selbst formuliert
    kapitel TEXT NOT NULL,
    geschlecht TEXT,                  -- NULL | 'w' | 'm'
    min_alter INTEGER,
    max_alter INTEGER
);
CREATE TABLE ueberweisungsregel (
    fachrichtung_code TEXT PRIMARY KEY REFERENCES fachrichtung(code),
    pflichtfelder TEXT NOT NULL,      -- JSON-Liste von Feldnamen, z. B. ["diagnose","fragestellung"]
    befund_frist_tage INTEGER NOT NULL,
    hinweis TEXT NOT NULL
);
"""

TESTDATEN: dict[str, list[tuple]] = {
    "meta": [("kennzeichnung", "Vereinfachter Beispielauszug (nur Testdaten für T21)")],
    "fachrichtung": [
        ("TFA", "Testfach Alpha", "Testbeschreibung Alpha"),
        ("TFB", "Testfach Beta", "Testbeschreibung Beta"),
        ("TFC", "Testfach Ägide", "Testbeschreibung mit Umlaut im Namen"),
        ("TFD", "Testfach Delta", "Testbeschreibung ohne Standort und ohne Regel"),
        ("TFK", "Testfach Kappa", "Testbeschreibung, Name mit k und s für Verwechslungszeichen"),
        ("TD1", "Testfach Doppelt", "Testbeschreibung, Name kommt zweimal vor"),
        ("TD2", "Testfach Doppelt", "Testbeschreibung, Name kommt zweimal vor"),
    ],
    "standort": [
        ("T01", "Teststandort Eins", "Testort A", "Nord"),
        ("T02", "Teststandort Zwei", "Testort B", "Süd"),
        ("T03", "Teststandort Drei", "Testort C", "Nord"),
    ],
    "standort_fachrichtung": [
        ("T01", "TFA"),
        ("T02", "TFA"),
        ("T03", "TFA"),
        ("T01", "TFB"),
        ("T02", "TFC"),
    ],
    # code, bezeichnung, fachrichtung_code, punkte, min_alter, max_alter, geschlecht, diagnose_pflicht, max_pro_quartal
    "ebm": [
        ("90001", "Testleistung ohne Grenzen", "TFA", 100, None, None, None, 0, None),
        ("90002", "Testleistung von 18 bis 65", "TFA", 200, 18, 65, None, 0, 2),
        ("90003", "Testleistung nur w", "TFB", 300, None, None, "w", 0, None),
        ("90004", "Testleistung mit Diagnosepflicht", "TFA", 400, None, None, None, 1, None),
        ("90005", "Testleistung mit Präfix, ohne Pflicht", "TFA", 500, None, None, None, 0, None),
        ("90006", "Testleistung mit Pflicht, ohne Präfix", "TFA", 600, None, None, None, 1, None),
        ("90007", "Testleistung bis 17 nur m", None, 700, None, 17, "m", 0, 1),
        ("ZZ999", "Testleistung, Code auch in icd", None, 1, None, None, None, 0, None),
    ],
    "ebm_ausschluss": [
        ("90001", "90002", "Testgrund A"),
        ("90002", "90004", "Testgrund C"),
        ("90003", "90007", "Testgrund B"),
    ],
    "ebm_diagnose": [
        ("90004", "I10"),
        ("90004", "E11.9"),
        ("90005", "J45"),
    ],
    # code, bezeichnung, kapitel, geschlecht, min_alter, max_alter
    "icd": [
        ("I1", "Testdiagnose kurz", "Testkapitel 1", None, None, None),
        ("I10", "Testdiagnose A", "Testkapitel 1", None, None, None),
        ("I10.9", "Testdiagnose A, Unterform", "Testkapitel 1", None, None, None),
        ("I100", "Testdiagnose ohne Punktgrenze nach I10", "Testkapitel 1", None, None, None),
        ("E11.9", "Testdiagnose B", "Testkapitel 2", None, None, None),
        ("J45.0", "Testdiagnose C", "Testkapitel 3", None, None, None),
        ("N99.1", "Testdiagnose nur w, 12 bis 50", "Testkapitel 4", "w", 12, 50),
        ("P00.1", "Testdiagnose nur im ersten Lebensjahr", "Testkapitel 5", None, None, 0),
        ("ZZ999", "Testdiagnose, Code auch in ebm", "Testkapitel 9", None, None, None),
    ],
    "ueberweisungsregel": [
        ("TFA", '["diagnose", "fragestellung"]', 14, "Testhinweis Alpha"),
        ("TFB", "kein json", 7, "Testhinweis mit kaputter Liste"),
        ("TFC", '{"diagnose": 1}', 7, "Testhinweis mit Objekt statt Liste"),
    ],
}


def baue_testdb(*, row_factory: bool = True, nur_lesen: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    if row_factory:
        conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQL)
    for tabelle, zeilen in TESTDATEN.items():
        platzhalter = ", ".join("?" for _ in zeilen[0])
        conn.executemany(f"INSERT INTO {tabelle} VALUES ({platzhalter})", zeilen)  # noqa: S608 - feste Namen
    conn.commit()
    if nur_lesen:
        conn.execute("PRAGMA query_only=ON")
    return conn


@pytest.fixture
def kb():
    """Wie `schema.connect()` laut Vertrag 1.2: sqlite3.Row, Fremdschlüssel an, nur lesend."""
    conn = baue_testdb()
    yield conn
    conn.close()


@pytest.fixture
def kb_roh():
    """Schreibbar und ohne row_factory: Die Tools dürfen sich auf beides nicht verlassen."""
    conn = baue_testdb(row_factory=False, nur_lesen=False)
    yield conn
    conn.close()
