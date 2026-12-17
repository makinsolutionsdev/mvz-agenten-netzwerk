"""Wissensbasis: Tabellen und Laden der Beispielauszüge (Vertrag Phase 2, Abschnitt 1.1 und 1.2).

Alle Inhalte unter ``data/knowledge`` sind vereinfachte, selbst formulierte Beispiele (Annahme A05).
Ziffern, Punktwerte, Altersgrenzen, Ausschlüsse und Fristen sind frei gewählt und haben keinen
fachlichen Anspruch. Die Wissensbasis ist eine eigene In-Memory-Datenbank, nicht ``medic.db``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

DATA_DIR: Path = Path(__file__).resolve().parents[2] / "data" / "knowledge"

KENNZEICHNUNG: str = (
    "Vereinfachter Beispielauszug für eine Arbeitsprobe: selbst formuliert, kein Originalkatalog, "
    "ohne fachliche Gültigkeit. Ziffern, Punktwerte, Altersgrenzen, Ausschlüsse und Fristen sind "
    "frei gewählte Beispiele. Nicht für echte Abrechnung oder Behandlung verwenden."
)

HINWEIS_BEGINN = "Vereinfachter Beispielauszug"

SCHEMA_SQL: str = """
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

# Ladereihenfolge: Eltern vor Kindern, damit Fremdschlüssel beim Einfügen greifen.
TABELLEN: tuple[str, ...] = (
    "meta",
    "fachrichtung",
    "standort",
    "standort_fachrichtung",
    "icd",
    "ebm",
    "ebm_ausschluss",
    "ebm_diagnose",
    "ueberweisungsregel",
)

REGIONEN = frozenset({"Nord", "Süd", "Ost", "West", "Mitte"})
GESCHLECHTER = frozenset({"w", "m"})

# Prüfbare Regel für erkennbar erfundene Standorte: Kennwort im Namen und eines der Kennworte im Ort.
SYNTHETIK_KENNWORT_NAME = "synthetisch"
SYNTHETIK_KENNWORTE_ORT: tuple[str, ...] = (
    "Beispiel",
    "Test",
    "Probe",
    "Demo",
    "Muster",
    "Fiktiv",
    "Erfunden",
)

# ICD-Bezeichnungen sind eigene Beschreibungen, kein Katalogwortlaut: fester Beginn, keine Katalogwendungen.
ICD_BEZEICHNUNG_BEGINN = "Beispiel: "
ICD_KATALOGWENDUNGEN: tuple[str, ...] = ("nicht näher bezeichnet", "ohne nähere angabe", "o.n.a.", "sonstige")
PFLICHTFELDER_ERLAUBT = frozenset(
    {"diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit", "zuweiser"}
)


class WissensbasisFehler(ValueError):
    """Die Quelldaten der Wissensbasis sind unvollständig oder verletzen eine Regel."""


def _lies_datei(tabelle: str) -> list[dict]:
    pfad = DATA_DIR / f"{tabelle}.json"
    if not pfad.is_file():
        raise WissensbasisFehler(f"{pfad.name}: Datei fehlt in {DATA_DIR}")
    try:
        inhalt = json.loads(pfad.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise WissensbasisFehler(f"{pfad.name}: kein gültiges JSON ({exc})") from exc
    if not isinstance(inhalt, list) or not inhalt or not all(isinstance(z, dict) for z in inhalt):
        raise WissensbasisFehler(f"{pfad.name}: erwartet wird eine nicht leere Liste von Objekten")
    hinweis = inhalt[0].get("_hinweis")
    if (
        set(inhalt[0]) != {"_hinweis"}
        or not isinstance(hinweis, str)
        or not hinweis.startswith(HINWEIS_BEGINN)
    ):
        raise WissensbasisFehler(
            f"{pfad.name}: das erste Objekt muss genau ein Feld '_hinweis' haben, "
            f"dessen Text mit '{HINWEIS_BEGINN}' beginnt"
        )
    return inhalt[1:]


def _lade_tabelle(conn: sqlite3.Connection, tabelle: str) -> None:
    spalten = [zeile[1] for zeile in conn.execute(f"PRAGMA table_info({tabelle})")]
    for nummer, zeile in enumerate(_lies_datei(tabelle), start=1):
        ort = f"{tabelle}.json, Zeile {nummer} ({json.dumps(zeile, ensure_ascii=False)})"
        unbekannt = sorted(set(zeile) - set(spalten))
        if unbekannt:
            raise WissensbasisFehler(f"{ort}: unbekannte Spalte(n) {unbekannt}; erlaubt sind {spalten}")
        felder = [s for s in spalten if s in zeile]
        werte = [
            json.dumps(zeile[s], ensure_ascii=False) if isinstance(zeile[s], list) else zeile[s]
            for s in felder
        ]
        sql = f"INSERT INTO {tabelle} ({', '.join(felder)}) VALUES ({', '.join('?' for _ in felder)})"  # noqa: S608
        try:
            conn.execute(sql, werte)
        except sqlite3.IntegrityError as exc:
            raise WissensbasisFehler(f"{ort}: Regel der Tabelle verletzt ({exc})") from exc
        except sqlite3.Error as exc:
            raise WissensbasisFehler(f"{ort}: nicht ladbar ({exc})") from exc


def _pruefe_inhalt(conn: sqlite3.Connection) -> None:
    """Regeln, die die DDL nicht ausdrückt. Meldet alle Verstöße gesammelt."""
    fehler: list[str] = []

    verwaist = conn.execute("PRAGMA foreign_key_check").fetchall()
    for zeile in verwaist:
        fehler.append(f"{zeile[0]}: Fremdschlüssel verletzt (rowid {zeile[1]}, verweist auf {zeile[2]})")

    kennzeichnung = conn.execute("SELECT value FROM meta WHERE key='kennzeichnung'").fetchone()
    if kennzeichnung is None:
        fehler.append("meta: Pflichtzeile key='kennzeichnung' fehlt")
    elif kennzeichnung[0] != KENNZEICHNUNG:
        fehler.append("meta: 'kennzeichnung' weicht von schema.KENNZEICHNUNG ab")

    for code, region in conn.execute("SELECT code, region FROM standort"):
        if region not in REGIONEN:
            fehler.append(f"standort {code}: Region {region!r} ist nicht erlaubt ({sorted(REGIONEN)})")
    for code, name, ort in conn.execute("SELECT code, name, ort FROM standort"):
        if SYNTHETIK_KENNWORT_NAME not in name.lower():
            fehler.append(
                f"standort {code}: Name {name!r} trägt das Kennwort '{SYNTHETIK_KENNWORT_NAME}' nicht"
            )
        if not any(wort in ort for wort in SYNTHETIK_KENNWORTE_ORT):
            fehler.append(
                f"standort {code}: Ort {ort!r} enthält keines der Kennworte {list(SYNTHETIK_KENNWORTE_ORT)}"
            )

    for code, bezeichnung in conn.execute("SELECT code, bezeichnung FROM icd"):
        if (
            not bezeichnung.startswith(ICD_BEZEICHNUNG_BEGINN)
            or not bezeichnung[len(ICD_BEZEICHNUNG_BEGINN) :].strip()
        ):
            fehler.append(
                f"icd {code}: Bezeichnung muss mit '{ICD_BEZEICHNUNG_BEGINN}' beginnen und Text haben"
            )
        for wendung in ICD_KATALOGWENDUNGEN:
            if wendung in bezeichnung.lower():
                fehler.append(f"icd {code}: Bezeichnung enthält die katalogtypische Wendung {wendung!r}")

    for tabelle in ("ebm", "icd"):
        for code, geschlecht, min_alter, max_alter in conn.execute(
            f"SELECT code, geschlecht, min_alter, max_alter FROM {tabelle}"  # noqa: S608
        ):
            if geschlecht is not None and geschlecht not in GESCHLECHTER:
                fehler.append(
                    f"{tabelle} {code}: Geschlecht {geschlecht!r} ist nicht erlaubt (w, m oder leer)"
                )
            for name, wert in (("min_alter", min_alter), ("max_alter", max_alter)):
                if wert is not None and (not isinstance(wert, int) or wert < 0):
                    fehler.append(f"{tabelle} {code}: {name} {wert!r} ist keine Zahl ab 0")
            if isinstance(min_alter, int) and isinstance(max_alter, int) and min_alter > max_alter:
                fehler.append(f"{tabelle} {code}: min_alter {min_alter} liegt über max_alter {max_alter}")

    for code, pflicht, punkte, max_q in conn.execute(
        "SELECT code, diagnose_pflicht, punkte, max_pro_quartal FROM ebm"
    ):
        if not (isinstance(code, str) and len(code) == 5 and code.isdigit()):
            fehler.append(f"ebm {code!r}: Ziffer muss ein fünfstelliger Text aus Ziffern sein")
        if pflicht not in (0, 1):
            fehler.append(f"ebm {code}: diagnose_pflicht {pflicht!r} muss 0 oder 1 sein")
        if not isinstance(punkte, int) or punkte <= 0:
            fehler.append(f"ebm {code}: punkte {punkte!r} muss eine Zahl über 0 sein")
        if max_q is not None and (not isinstance(max_q, int) or max_q < 1):
            fehler.append(f"ebm {code}: max_pro_quartal {max_q!r} muss leer oder mindestens 1 sein")

    for (code,) in conn.execute(
        "SELECT code FROM ebm WHERE diagnose_pflicht=1 "
        "AND code NOT IN (SELECT ebm_code FROM ebm_diagnose) ORDER BY code"
    ):
        fehler.append(f"ebm {code}: Diagnosepflicht ohne Eintrag in ebm_diagnose")
    for (code,) in conn.execute(
        "SELECT DISTINCT d.ebm_code FROM ebm_diagnose d JOIN ebm e ON e.code=d.ebm_code "
        "WHERE e.diagnose_pflicht=0 ORDER BY 1"
    ):
        fehler.append(f"ebm_diagnose {code}: Präfix für eine Ziffer ohne Diagnosepflicht")
    for ebm_code, praefix in conn.execute(
        "SELECT ebm_code, icd_praefix FROM ebm_diagnose d WHERE icd_praefix='' OR NOT EXISTS "
        "(SELECT 1 FROM icd WHERE icd.code = d.icd_praefix "
        "OR substr(icd.code, 1, length(d.icd_praefix) + 1) = d.icd_praefix || '.') ORDER BY 1, 2"
    ):
        fehler.append(f"ebm_diagnose {ebm_code}: Präfix {praefix!r} trifft keinen ICD-Code")

    for code, roh, frist in conn.execute(
        "SELECT fachrichtung_code, pflichtfelder, befund_frist_tage FROM ueberweisungsregel"
    ):
        try:
            felder = json.loads(roh)
        except (TypeError, json.JSONDecodeError):
            felder = None
        if not isinstance(felder, list) or not felder or len(set(felder)) != len(felder):
            fehler.append(
                f"ueberweisungsregel {code}: pflichtfelder muss eine nicht leere Liste ohne Doppelte sein"
            )
        elif not set(felder) <= PFLICHTFELDER_ERLAUBT:
            fremd = sorted(set(felder) - PFLICHTFELDER_ERLAUBT)
            fehler.append(f"ueberweisungsregel {code}: unbekannte Pflichtfelder {fremd}")
        if not isinstance(frist, int) or frist < 1:
            fehler.append(f"ueberweisungsregel {code}: befund_frist_tage {frist!r} muss mindestens 1 sein")
    for (code,) in conn.execute(
        "SELECT code FROM fachrichtung WHERE code NOT IN (SELECT fachrichtung_code FROM ueberweisungsregel) "
        "ORDER BY code"
    ):
        fehler.append(f"fachrichtung {code}: Überweisungsregel fehlt")
    for (code,) in conn.execute(
        "SELECT code FROM fachrichtung WHERE code NOT IN "
        "(SELECT fachrichtung_code FROM standort_fachrichtung) ORDER BY code"
    ):
        fehler.append(f"fachrichtung {code}: an keinem Standort vorhanden")

    if fehler:
        raise WissensbasisFehler("Wissensbasis fehlerhaft:\n- " + "\n- ".join(fehler))


def build(conn: sqlite3.Connection) -> None:
    """Legt die Tabellen an und lädt ``data/knowledge/*.json``.

    Schlägt mit ``WissensbasisFehler`` fehl, wenn eine Datei fehlt oder eine Fremdschlüssel-, CHECK-
    oder Inhaltsregel verletzt ist. Die Meldung nennt Datei, Zeile und Ursache.
    """
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        conn.executescript(SCHEMA_SQL)
    except sqlite3.Error as exc:
        raise WissensbasisFehler(f"Tabellen lassen sich nicht anlegen ({exc})") from exc
    try:
        for tabelle in TABELLEN:
            _lade_tabelle(conn, tabelle)
        _pruefe_inhalt(conn)
    except WissensbasisFehler:
        conn.rollback()
        raise
    conn.commit()


_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def connect() -> sqlite3.Connection:
    """Gibt die je Prozess einmal gebaute, nur lesbare In-Memory-Wissensbasis zurück.

    Es ist eine Verbindung für alle Threads. Gleichzeitige Abfragen darauf liefern ohne Sperre still
    falsche Zeilen (Befund NP06-1). Die Lookup-Tools sperren selbst; wer die Verbindung daneben direkt aus
    mehreren Threads benutzt, führt Ausführen und Abholen unter
    ``src.knowledge.tools.lookups.ABFRAGE_SPERRE`` aus."""
    global _conn
    with _lock:
        if _conn is None:
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                build(conn)
            except Exception:
                conn.close()
                raise
            conn.execute("PRAGMA query_only=ON")
            _conn = conn
        return _conn
