"""Exakte Lookups über der Wissensbasis (Vertrag 1.3).

Grundsätze, die für alle neun Funktionen gelten (`icd_suchen` vergleicht Wörter statt Codes, siehe dort):
- Es wird nie geraten. Unbekannter Schlüssel → `gefunden: false`, kein „ähnlicher Code“, keine
  unscharfe Suche.
- Eingaben werden nur getrimmt (Leerraum am Rand). **Codes** (EBM, ICD, Fachrichtung, Standort) werden
  danach zeichengenau verglichen, also MIT Unterscheidung von Groß- und Kleinschreibung: `i10.9` ist
  nicht `I10.9`, `kard` ist nicht `KARD`. **Namen** (Fachrichtungsname, Region) werden ohne
  Unterscheidung von Groß- und Kleinschreibung verglichen, sonst ebenfalls exakt. Gleich gilt dabei nur
  ein gewöhnliches Paar aus Groß- und Kleinbuchstabe (`K`/`k`, `Ä`/`ä`), Zeichen für Zeichen. Zeichen,
  die nur durch Unicode-Faltung gleich würden, gelten nicht: Kelvin-Zeichen (U+212A) ist kein `k`,
  langes s (U+017F) kein `s`, `ß` nicht `ss` (Befund B06-3; deshalb kein `str.casefold`).
- Listen: erst trimmen und Dubletten entfernen, dann gilt die Grenze von 100 verschiedenen Einträgen
  (B06-10). Zum Schutz werden höchstens 10 000 rohe Einträge angenommen.
- Ungültige Eingaben (leer, falscher Typ, negatives Alter, Geschlecht außer w/m) liefern
  `{"fehler": "<Text>"}` und keine Exception, weil das Ergebnis als Tool-Ergebnis ans Modell geht.
  Fehler der Datenbank selbst (z. B. fehlende Tabelle) sind kein Eingabefehler und werden nicht verdeckt.
- Nur lesende, parametrisierte SQL-Abfragen. Eingaben stehen nie im SQL-Text.
- Jede Funktion nimmt optional `conn`. Nur ohne `conn` wird `src.knowledge.schema.connect()` benutzt
  (Import erst im Aufruf).

Die Inhalte der Wissensbasis sind ein vereinfachter Beispielauszug, keine Originalkataloge.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
from typing import Any

MAX_CODE_LAENGE = 64
MAX_NAME_LAENGE = 200
MAX_LISTE = 100  # verschiedene Einträge nach dem Entfernen von Dubletten
MAX_LISTE_ROH = 10_000  # rohe Einträge, reiner Schutz vor übergroßen Eingaben
MAX_SUCHTEXT_LAENGE = 20_000  # Zeichen; ein Diktat oder ein Absatz passt, mehr nimmt `icd_suchen` nicht an
MAX_SUCHTREFFER = 10
BEZEICHNUNG_VORSATZ = "Beispiel:"  # Kennzeichnung am Anfang jeder Bezeichnung der Wissensbasis
REGIONEN = ("Nord", "Süd", "Ost", "West", "Mitte")
GESCHLECHTER = ("w", "m")

Ergebnis = dict[str, Any]

# Eine Sperre für den ganzen Prozess um Ausführen plus Abholen jeder Abfrage (Befund NP06-1). Die
# Wissensbasis ist eine einzige, für fremde Threads geöffnete Verbindung; eine Verbindung je Thread hieße,
# die In-Memory-Datenbank je Thread neu zu bauen. Wiedereintritt ist erlaubt, damit ein Aufrufer mehrere
# Lookups bündeln kann. Die Abfragen sind kurze Schlüsselzugriffe, die Sperre kostet praktisch nichts.
ABFRAGE_SPERRE = threading.RLock()


# -- Hilfen --------------------------------------------------------------------------------
def _verbindung(conn: sqlite3.Connection | None) -> sqlite3.Connection:
    if conn is not None:
        return conn
    from src.knowledge.schema import connect  # bewusst erst hier: Modul gehört B03 (Vertrag 1.2)

    return connect()


def _zeilen(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """Führt eine lesende Abfrage aus; unabhängig von der row_factory der Verbindung.

    Ausführen und Abholen laufen zusammen unter einer Sperre für den ganzen Prozess: Die Verbindung der
    Wissensbasis wird von allen Threads geteilt, und ohne Sperre liefern gleichzeitige Abfragen still
    falsche Zeilen (Befund NP06-1). Die Sperre gilt auch für eine übergebene Verbindung."""
    with ABFRAGE_SPERRE:
        cur = conn.execute(sql, params)
        try:
            spalten = [d[0] for d in cur.description]
            zeilen = cur.fetchall()
        finally:
            cur.close()
    return [dict(zip(spalten, zeile, strict=True)) for zeile in zeilen]


def _zeile(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
    zeilen = _zeilen(conn, sql, params)
    return zeilen[0] if zeilen else None


def _fehler(text: str) -> Ergebnis:
    return {"fehler": text}


def _text(wert: Any, feld: str, max_laenge: int = MAX_CODE_LAENGE) -> tuple[str, str | None]:
    """Prüft und trimmt eine Texteingabe. Gibt (Wert, Fehlertext oder None) zurück."""
    if not isinstance(wert, str):
        return "", f"{feld} muss ein Text sein, erhalten: {type(wert).__name__}"
    wert = wert.strip()
    if not wert:
        return "", f"{feld} darf nicht leer sein"
    if len(wert) > max_laenge:
        return "", f"{feld} ist zu lang (höchstens {max_laenge} Zeichen)"
    return wert, None


def _textliste(wert: Any, feld: str, leer_erlaubt: bool) -> tuple[list[str], str | None]:
    """Prüft eine Liste von Codes, trimmt jeden Eintrag und entfernt Dubletten (Reihenfolge bleibt)."""
    if not isinstance(wert, list | tuple):
        return [], f"{feld} muss eine Liste von Texten sein, erhalten: {type(wert).__name__}"
    if not wert and not leer_erlaubt:
        return [], f"{feld} darf nicht leer sein"
    if len(wert) > MAX_LISTE_ROH:
        return [], f"{feld} hat zu viele Einträge (höchstens {MAX_LISTE_ROH})"
    eindeutig: list[str] = []
    gesehen: set[str] = set()
    for index, eintrag in enumerate(wert):
        text, fehler = _text(eintrag, f"{feld}[{index}]")
        if fehler:
            return [], fehler
        if text not in gesehen:
            gesehen.add(text)
            eindeutig.append(text)
    if len(eindeutig) > MAX_LISTE:  # erst nach dem Entfernen der Dubletten (B06-10)
        return [], f"{feld} hat zu viele verschiedene Einträge (höchstens {MAX_LISTE})"
    return eindeutig, None


def _gleiches_zeichen(a: str, b: str) -> bool:
    """Gleich oder ein gewöhnliches Paar aus Groß- und Kleinbuchstabe, das in beide Richtungen aufgeht.

    Das Kelvin-Zeichen wird zwar zu `k` verkleinert, aber `k` wird nicht zum Kelvin-Zeichen vergrößert;
    solche einseitigen Abbildungen zählen nicht."""
    return a == b or (a.lower() == b and b.upper() == a) or (b.lower() == a and a.upper() == b)


def _name_gleich(a: str, b: str) -> bool:
    """Namensvergleich ohne Groß-/Kleinschreibung, ohne Unicode-Verwechslungszeichen (B06-3)."""
    return len(a) == len(b) and all(_gleiches_zeichen(x, y) for x, y in zip(a, b, strict=True))


def _platzhalter(anzahl: int) -> str:
    """`?, ?, ?` für IN-Listen. Enthält nie Eingabewerte, nur Fragezeichen."""
    return ", ".join("?" for _ in range(anzahl))


def _vorhandene(conn: sqlite3.Connection, tabelle_sql: str, codes: list[str]) -> set[str]:
    if not codes:
        return set()
    return {
        z["code"] for z in _zeilen(conn, tabelle_sql.format(liste=_platzhalter(len(codes))), tuple(codes))
    }


# -- 1. EBM --------------------------------------------------------------------------------
def ebm_lookup(code: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Schlägt eine EBM-Beispielziffer exakt nach. Treffer: alle Spalten und `diagnose_praefixe`."""
    code, fehler = _text(code, "code")
    if fehler:
        return _fehler(fehler)
    conn = _verbindung(conn)
    zeile = _zeile(
        conn,
        "SELECT code, bezeichnung, fachrichtung_code, punkte, min_alter, max_alter, geschlecht, "
        "diagnose_pflicht, max_pro_quartal FROM ebm WHERE code = ?",
        (code,),
    )
    if zeile is None:
        return {"gefunden": False, "code": code}
    praefixe = _zeilen(
        conn, "SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code = ? ORDER BY icd_praefix", (code,)
    )
    return {"gefunden": True, **zeile, "diagnose_praefixe": [p["icd_praefix"] for p in praefixe]}


# -- 2. ICD --------------------------------------------------------------------------------
def icd_lookup(code: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Schlägt einen ICD-Beispielcode exakt nach. Treffer: alle Spalten."""
    code, fehler = _text(code, "code")
    if fehler:
        return _fehler(fehler)
    zeile = _zeile(
        _verbindung(conn),
        "SELECT code, bezeichnung, kapitel, geschlecht, min_alter, max_alter FROM icd WHERE code = ?",
        (code,),
    )
    if zeile is None:
        return {"gefunden": False, "code": code}
    return {"gefunden": True, **zeile}


# -- 3. Ausschlüsse ------------------------------------------------------------------------
def ausschluss_pruefen(codes: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Prüft eine Liste von EBM-Ziffern auf hinterlegte Ausschlusspaare.

    Die Reihenfolge der Eingabe spielt keine Rolle. Eine doppelt genannte Ziffer ist kein Ausschluss
    (Doppelabrechnung prüft ein anderer Schritt). Ziffern, die es in der Wissensbasis nicht gibt,
    stehen in `unbekannt` und nehmen an der Prüfung nicht teil."""
    eindeutig, fehler = _textliste(codes, "codes", leer_erlaubt=False)
    if fehler:
        return _fehler(fehler)
    conn = _verbindung(conn)
    bekannt = _vorhandene(conn, "SELECT code FROM ebm WHERE code IN ({liste})", eindeutig)
    unbekannt = [c for c in eindeutig if c not in bekannt]
    geprueft = [c for c in eindeutig if c in bekannt]
    konflikte: list[dict[str, Any]] = []
    if len(geprueft) >= 2:
        liste = _platzhalter(len(geprueft))
        konflikte = _zeilen(
            conn,
            f"SELECT code_a, code_b, grund FROM ebm_ausschluss "  # noqa: S608 - nur Fragezeichen eingesetzt
            f"WHERE code_a IN ({liste}) AND code_b IN ({liste}) ORDER BY code_a, code_b",
            (*geprueft, *geprueft),
        )
    return {"konflikte": konflikte, "unbekannt": unbekannt}


# -- 4. Alter und Geschlecht ---------------------------------------------------------------
def alter_geschlecht_pruefen(
    code: Any, alter: Any, geschlecht: Any, conn: sqlite3.Connection | None = None
) -> Ergebnis:
    """Prüft Alters- und Geschlechtsgrenzen einer EBM-Ziffer oder eines ICD-Codes.

    Grenzen gelten einschließlich: `min_alter = 18` lässt 18 zu, `max_alter = 65` lässt 65 zu.
    `gruende` nennt jede verletzte Grenze; leer heißt zulässig."""
    code, fehler = _text(code, "code")
    if fehler:
        return _fehler(fehler)
    if isinstance(alter, bool) or not isinstance(alter, int):
        return _fehler(f"alter muss eine ganze Zahl in Jahren sein, erhalten: {type(alter).__name__}")
    if alter < 0:
        return _fehler("alter darf nicht negativ sein")
    if not isinstance(geschlecht, str):
        return _fehler(f"geschlecht muss 'w' oder 'm' sein, erhalten: {type(geschlecht).__name__}")
    geschlecht = geschlecht.strip()
    if geschlecht not in GESCHLECHTER:
        return _fehler("geschlecht muss 'w' oder 'm' sein")

    conn = _verbindung(conn)
    spalten = "code, min_alter, max_alter, geschlecht"
    ebm = _zeile(conn, f"SELECT {spalten} FROM ebm WHERE code = ?", (code,))  # noqa: S608 - feste Spaltenliste
    icd = _zeile(conn, f"SELECT {spalten} FROM icd WHERE code = ?", (code,))  # noqa: S608 - feste Spaltenliste
    if ebm is None and icd is None:
        return {"gefunden": False, "code": code}
    if ebm is not None and icd is not None:
        return _fehler(
            "code steht sowohl in der EBM- als auch in der ICD-Tabelle und ist deshalb nicht eindeutig"
        )
    art, zeile = ("ebm", ebm) if ebm is not None else ("icd", icd)
    assert zeile is not None  # noqa: S101 - für die Typprüfung, oben ausgeschlossen
    gruende: list[str] = []
    if zeile["min_alter"] is not None and alter < zeile["min_alter"]:
        gruende.append(
            f"Alter {alter} liegt unter der Mindestgrenze {zeile['min_alter']} Jahre (einschließlich)"
        )
    if zeile["max_alter"] is not None and alter > zeile["max_alter"]:
        gruende.append(
            f"Alter {alter} liegt über der Höchstgrenze {zeile['max_alter']} Jahre (einschließlich)"
        )
    if zeile["geschlecht"] is not None and zeile["geschlecht"] != geschlecht:
        gruende.append(f"Geschlecht '{geschlecht}' passt nicht zur Vorgabe '{zeile['geschlecht']}'")
    return {"gefunden": True, "code": code, "art": art, "zulaessig": not gruende, "gruende": gruende}


# -- 5. Diagnosepflicht --------------------------------------------------------------------
def diagnose_pruefen(ebm_code: Any, icd_codes: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Prüft, ob zu einer EBM-Ziffer eine passende Diagnose vorliegt.

    Vertrag 1.3 mit Nachtrag nach B06-1: Ein ICD-Code passt nur, wenn er in `icd` hinterlegt ist UND
    gleich einem hinterlegten Präfix ist oder mit Präfix + `.` beginnt. Präfix `I10` passt also auf die
    hinterlegten Codes `I10` und `I10.9`, nicht auf `I1`, `I100` oder ein nicht hinterlegtes `I10.777`.
    `passende` enthält nur hinterlegte Codes. Nicht hinterlegte Codes stehen in `unbekannt` und
    begründen nichts. Ohne Diagnosepflicht gilt `pflicht: false, erfuellt: true`. Eine leere
    Diagnoseliste ist eine gültige Eingabe."""
    ebm_code, fehler = _text(ebm_code, "ebm_code")
    if fehler:
        return _fehler(fehler)
    eindeutig, fehler = _textliste(icd_codes, "icd_codes", leer_erlaubt=True)
    if fehler:
        return _fehler(fehler)
    conn = _verbindung(conn)
    zeile = _zeile(conn, "SELECT diagnose_pflicht FROM ebm WHERE code = ?", (ebm_code,))
    if zeile is None:
        return {"gefunden": False, "ebm_code": ebm_code}
    pflicht = bool(zeile["diagnose_pflicht"])
    praefixe = [
        p["icd_praefix"]
        for p in _zeilen(conn, "SELECT icd_praefix FROM ebm_diagnose WHERE ebm_code = ?", (ebm_code,))
    ]
    bekannt = _vorhandene(conn, "SELECT code FROM icd WHERE code IN ({liste})", eindeutig)
    passende = [
        c for c in eindeutig if c in bekannt and any(c == p or c.startswith(p + ".") for p in praefixe)
    ]
    return {
        "gefunden": True,
        "ebm_code": ebm_code,
        "pflicht": pflicht,
        "erfuellt": bool(passende) if pflicht else True,
        "passende": passende,
        "unbekannt": [c for c in eindeutig if c not in bekannt],
    }


# -- 6. Fachrichtung -----------------------------------------------------------------------
def fachrichtung_suchen(name_oder_code: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Sucht eine Fachrichtung über ihren Code (zeichengenau) oder ihren Namen (ohne Groß-/Kleinschreibung).

    Treffer: Zeile der Fachrichtung und `standorte` (Standortzeilen, die sie anbieten)."""
    suche, fehler = _text(name_oder_code, "name_oder_code", MAX_NAME_LAENGE)
    if fehler:
        return _fehler(fehler)
    conn = _verbindung(conn)
    zeile = _zeile(conn, "SELECT code, name, beschreibung FROM fachrichtung WHERE code = ?", (suche,))
    if zeile is None:
        # Namensvergleich in Python: SQLite vergleicht ohne Zusatz nur ASCII ohne Groß-/Kleinschreibung.
        alle = _zeilen(conn, "SELECT code, name, beschreibung FROM fachrichtung ORDER BY code")
        treffer = [z for z in alle if _name_gleich(z["name"].strip(), suche)]
        if len(treffer) > 1:
            return _fehler(
                "name ist nicht eindeutig, bitte den Code verwenden: " + ", ".join(z["code"] for z in treffer)
            )
        zeile = treffer[0] if treffer else None
    if zeile is None:
        return {"gefunden": False, "name_oder_code": suche}
    standorte = _zeilen(
        conn,
        "SELECT s.code, s.name, s.ort, s.region FROM standort s "
        "JOIN standort_fachrichtung sf ON sf.standort_code = s.code "
        "WHERE sf.fachrichtung_code = ? ORDER BY s.code",
        (zeile["code"],),
    )
    return {"gefunden": True, **zeile, "standorte": standorte}


# -- 7. Standort ---------------------------------------------------------------------------
def standort_suchen(
    fachrichtung_code: Any, region: Any = None, conn: sqlite3.Connection | None = None
) -> Ergebnis:
    """Listet Standorte, die eine Fachrichtung anbieten, optional nur in einer Region.

    `fachrichtung_gefunden: false` unterscheidet „Code unbekannt“ von „kein Standort“."""
    fachrichtung_code, fehler = _text(fachrichtung_code, "fachrichtung_code")
    if fehler:
        return _fehler(fehler)
    if region is not None:
        region, fehler = _text(region, "region")
        if fehler:
            return _fehler(fehler)
        passend = [r for r in REGIONEN if _name_gleich(r, region)]
        if not passend:
            return _fehler("region muss eine von " + ", ".join(REGIONEN) + " sein")
        region = passend[0]
    conn = _verbindung(conn)
    if _zeile(conn, "SELECT code FROM fachrichtung WHERE code = ?", (fachrichtung_code,)) is None:
        return {"fachrichtung_gefunden": False, "treffer": []}
    sql = (
        "SELECT s.code, s.name, s.ort, s.region FROM standort s "
        "JOIN standort_fachrichtung sf ON sf.standort_code = s.code WHERE sf.fachrichtung_code = ?"
    )
    params: tuple[Any, ...] = (fachrichtung_code,)
    if region is not None:
        sql += " AND s.region = ?"
        params += (region,)
    return {"fachrichtung_gefunden": True, "treffer": _zeilen(conn, sql + " ORDER BY s.code", params)}


# -- 8. Überweisungsregel ------------------------------------------------------------------
def ueberweisungsregel(fachrichtung_code: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Liefert Pflichtfelder, Befundfrist und Hinweis für Überweisungen an eine Fachrichtung."""
    fachrichtung_code, fehler = _text(fachrichtung_code, "fachrichtung_code")
    if fehler:
        return _fehler(fehler)
    zeile = _zeile(
        _verbindung(conn),
        "SELECT fachrichtung_code, pflichtfelder, befund_frist_tage, hinweis "
        "FROM ueberweisungsregel WHERE fachrichtung_code = ?",
        (fachrichtung_code,),
    )
    if zeile is None:
        return {"gefunden": False, "fachrichtung_code": fachrichtung_code}
    try:
        pflichtfelder = json.loads(zeile["pflichtfelder"])
    except (TypeError, ValueError):
        pflichtfelder = None
    if not isinstance(pflichtfelder, list) or not all(isinstance(f, str) for f in pflichtfelder):
        return _fehler(
            f"Wissensbasis fehlerhaft: pflichtfelder für {fachrichtung_code} ist keine JSON-Liste von Texten"
        )
    return {
        "gefunden": True,
        "fachrichtung_code": zeile["fachrichtung_code"],
        "pflichtfelder": pflichtfelder,
        "befund_frist_tage": zeile["befund_frist_tage"],
        "hinweis": zeile["hinweis"],
    }


# -- 9. ICD-Suche über die Bezeichnung -----------------------------------------------------
# „V. a.“ / „V.a.“ (Verdacht auf) als eigenes Kürzel, nicht als Ende eines längeren Wortes.
_VERDACHT = re.compile(r"(?<!\w)[Vv]\.\s*[Aa]\.")


def _wortzeichen(zeichen: str) -> bool:
    """Buchstabe, Ziffer oder Kombinationszeichen (zerlegter Umlaut); alles andere trennt Wörter."""
    return zeichen.isalnum() or unicodedata.category(zeichen).startswith("M")


def _klein(zeichen: str) -> str:
    """Kleinbuchstabe nur für ein gewöhnliches Paar, das in beide Richtungen aufgeht (wie
    `_gleiches_zeichen`): Das Kelvin-Zeichen bleibt, was es ist, und wird kein `k` (B06-3)."""
    klein = zeichen.lower()
    return klein if len(klein) == 1 and klein.upper() == zeichen else zeichen


def _wort(roh: str) -> str:
    """Normalisiert ein Wort: NFC (zerlegter Umlaut = zusammengesetzter Umlaut), dann Kleinschreibung.

    NFC würde einzelne Verwechslungszeichen auf gewöhnliche Buchstaben abbilden (Kelvin-Zeichen → `K`,
    Ångström-Zeichen → `Å`). Ein Wort mit einem solchen Zeichen bleibt deshalb unverändert und trifft
    nichts (B06-3)."""
    if all(unicodedata.normalize("NFC", z) == z for z in roh):
        roh = unicodedata.normalize("NFC", roh)
    return "".join(_klein(z) for z in roh)


def _wortmenge(text: str) -> frozenset[str]:
    """Menge der normalisierten Wörter eines Textes. Satzzeichen und Leerraum trennen Wörter."""
    getrennt = "".join(z if _wortzeichen(z) else " " for z in text)
    return frozenset(_wort(w) for w in getrennt.split())


def _bezeichnung_wortmenge(bezeichnung: str) -> frozenset[str]:
    """Wortmenge einer Bezeichnung der Wissensbasis ohne den Vorsatz „Beispiel:“."""
    kern = bezeichnung.strip()
    if _name_gleich(kern[: len(BEZEICHNUNG_VORSATZ)], BEZEICHNUNG_VORSATZ):
        kern = kern[len(BEZEICHNUNG_VORSATZ) :]
    return _wortmenge(kern)


def icd_suchen(text: Any, conn: sqlite3.Connection | None = None) -> Ergebnis:
    """Findet die ICD-Beispielcodes, deren Bezeichnung vollständig in einem Text steht.

    Der Text darf ein Feld, ein Satz oder ein ganzes Diktat sein. Ein Eintrag trifft genau dann, wenn
    **jedes** Wort seiner Bezeichnung als ganzes Wort im Text vorkommt (Wortmenge der Bezeichnung ist
    Teilmenge der Wortmenge des Textes). Reihenfolge und Abstand der Wörter spielen keine Rolle,
    zusätzliche Wörter im Text auch nicht. Keine unscharfe Suche, keine Ähnlichkeit, keine Teilwörter:
    Fehlt ein Wort oder steht es nur als Teil eines längeren Wortes da, trifft der Eintrag nicht.

    Normalisierung auf beiden Seiten: Groß-/Kleinschreibung egal (nur gewöhnliche Paare, keine
    Unicode-Faltung, B06-3), NFC, Satzzeichen trennen Wörter. Der Vorsatz „Beispiel:“ der Bezeichnung und
    ein „V. a.“ / „V.a.“ im Text zählen nicht.

    Folgen dieser Regel, die der Aufrufer kennen muss: Ist die Wortmenge einer Bezeichnung Teilmenge
    einer anderen, liefert ein Text mit der längeren beide Codes. Und die Wörter müssen nicht
    nebeneinander stehen; in einem langen Text können sie aus verschiedenen Sätzen stammen. Das Tool
    liefert Kandidaten aus dem Wortlaut, keine Diagnose.

    Ausgabe: `{"gefunden", "treffer": [{"code", "bezeichnung"}], "abgeschnitten"}`; Treffer nach Code
    sortiert, höchstens 10. Kein Treffer ist ein gültiges Ergebnis."""
    if not isinstance(text, str):
        return _fehler(f"text muss ein Text sein, erhalten: {type(text).__name__}")
    if not text.strip():
        return _fehler("text darf nicht leer sein")
    if len(text) > MAX_SUCHTEXT_LAENGE:
        return _fehler(f"text ist zu lang (höchstens {MAX_SUCHTEXT_LAENGE} Zeichen)")
    woerter = _wortmenge(_VERDACHT.sub(" ", text))
    treffer: list[dict[str, Any]] = []
    if woerter:
        for zeile in _zeilen(_verbindung(conn), "SELECT code, bezeichnung FROM icd"):
            gesucht = _bezeichnung_wortmenge(zeile["bezeichnung"])
            if gesucht and gesucht <= woerter:  # leere Wortmenge träfe sonst jeden Text
                treffer.append({"code": zeile["code"], "bezeichnung": zeile["bezeichnung"]})
    treffer.sort(key=lambda t: t["code"])
    return {
        "gefunden": bool(treffer),
        "treffer": treffer[:MAX_SUCHTREFFER],
        "abgeschnitten": len(treffer) > MAX_SUCHTREFFER,
    }
