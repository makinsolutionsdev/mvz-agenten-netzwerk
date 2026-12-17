"""Lookup-Tools der Wissensbasis: Funktionen und Tool-Definitionen für `llm.call` (Vertrag 1.3).

    from src.knowledge.tools import ebm_lookup, tools_for
    ebm_lookup("01234")                                  # direkt im Code
    await self.ctx.llm.call(..., tools=tools_for("ebm_lookup", "ausschluss_pruefen"))

`TOOLS` enthält alle neun Definitionen gegen die Standard-Wissensbasis. `tools_for(*namen)` wählt
daraus aus; ohne Namen ist die Liste leer (ein Agent bekommt nur, was er ausdrücklich nennt), ein
unbekannter Name ist ein Programmierfehler und löst `KeyError` aus. `tools_for(..., conn=...)` bindet
die Tools an eine andere Verbindung (Tests).

`fn` nimmt das Eingabe-dict des Modells. Unbekannte oder fehlende Felder führen zu
`{"fehler": ...}`, nicht zu einer Exception. Das Schema ist strikt geschrieben (Typen, alle Felder in
`required`, `additionalProperties: false`); ein optionales Feld ist deshalb als `null` erlaubt.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

from src.core.llm import Tool
from src.knowledge.tools.lookups import (
    GESCHLECHTER,
    REGIONEN,
    alter_geschlecht_pruefen,
    ausschluss_pruefen,
    diagnose_pruefen,
    ebm_lookup,
    fachrichtung_suchen,
    icd_lookup,
    icd_suchen,
    standort_suchen,
    ueberweisungsregel,
)

__all__ = [
    "TOOLS",
    "alter_geschlecht_pruefen",
    "ausschluss_pruefen",
    "diagnose_pruefen",
    "ebm_lookup",
    "fachrichtung_suchen",
    "icd_lookup",
    "icd_suchen",
    "standort_suchen",
    "tools_for",
    "ueberweisungsregel",
]

_EXAKT = (
    " Das Tool schlägt exakt in einem vereinfachten Beispielauszug nach: keine unscharfe Suche, keine "
    "ähnlichen Treffer, keine Schätzung. Codes werden zeichengenau verglichen (Groß-/Kleinschreibung zählt). "
    "Was nicht hinterlegt ist, wird als nicht gefunden gemeldet; ein Ergebnis mit dem Feld fehler heißt, "
    "dass die Eingabe ungültig war."
)

# Für die Suche über Bezeichnungen: derselbe Grundsatz, aber verglichen werden ganze Wörter, keine Codes.
_EXAKT_WORT = (
    " Das Tool vergleicht exakt auf ganzen Wörtern in einem vereinfachten Beispielauszug: keine unscharfe "
    "Suche, keine Teilwörter, keine ähnlichen Treffer, keine Schätzung. Was nicht hinterlegt ist oder nicht "
    "vollständig im Text steht, wird als nicht gefunden gemeldet; ein Ergebnis mit dem Feld fehler heißt, "
    "dass die Eingabe ungültig war."
)


def _schema(felder: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"type": "object", "properties": felder, "required": list(felder), "additionalProperties": False}


_TEXT = {"type": "string"}
_TEXTLISTE = {"type": "array", "items": {"type": "string"}}

# name → (Funktion, Beschreibung, Felder, optionale Felder)
_DEFINITIONEN: dict[
    str, tuple[Callable[..., dict[str, Any]], str, dict[str, dict[str, Any]], frozenset[str]]
] = {
    "ebm_lookup": (
        ebm_lookup,
        "Schlägt eine EBM-Beispielziffer nach und liefert Bezeichnung, Fachrichtung, Punkte, Alters- und "
        "Geschlechtsgrenzen, Diagnosepflicht, Höchstzahl je Quartal und die hinterlegten Diagnose-Präfixe. "
        "Unbekannte Ziffer: gefunden=false." + _EXAKT,
        {"code": {**_TEXT, "description": "EBM-Ziffer, fünfstellig, als Text"}},
        frozenset(),
    ),
    "icd_lookup": (
        icd_lookup,
        "Schlägt einen ICD-Beispielcode nach und liefert Bezeichnung, Kapitel sowie Alters- und "
        "Geschlechtsgrenzen. Unbekannter Code: gefunden=false." + _EXAKT,
        {"code": {**_TEXT, "description": "ICD-Code, z. B. in der Form A00.0"}},
        frozenset(),
    ),
    "ausschluss_pruefen": (
        ausschluss_pruefen,
        "Prüft, ob sich EBM-Ziffern einer Liste gegenseitig ausschließen. Liefert konflikte (Paare mit Grund) "
        "und unbekannt (Ziffern, die nicht hinterlegt sind und deshalb nicht geprüft wurden). Die Reihenfolge "
        "ist egal; eine doppelt genannte Ziffer ist kein Ausschluss." + _EXAKT,
        {"codes": {**_TEXTLISTE, "description": "EBM-Ziffern, mindestens eine, höchstens 100 verschiedene"}},
        frozenset(),
    ),
    "alter_geschlecht_pruefen": (
        alter_geschlecht_pruefen,
        "Prüft, ob eine EBM-Ziffer oder ein ICD-Code für Alter und Geschlecht zulässig ist. Altersgrenzen gelten "
        "einschließlich. Liefert zulaessig und gruende (jede verletzte Grenze). Unbekannter Code: "
        "gefunden=false." + _EXAKT,
        {
            "code": {**_TEXT, "description": "EBM-Ziffer oder ICD-Code"},
            "alter": {"type": "integer", "description": "Alter in vollen Jahren, nicht negativ"},
            "geschlecht": {**_TEXT, "enum": list(GESCHLECHTER), "description": "w oder m"},
        },
        frozenset(),
    ),
    "diagnose_pruefen": (
        diagnose_pruefen,
        "Prüft, ob zu einer EBM-Ziffer mit Diagnosepflicht eine passende Diagnose vorliegt. Ein ICD-Code passt "
        "nur, wenn er selbst hinterlegt ist und gleich einem hinterlegten Präfix ist oder mit Präfix und Punkt "
        "beginnt. Liefert pflicht, erfuellt, passende (nur hinterlegte Codes) und unbekannt (übergebene "
        "ICD-Codes, die nicht hinterlegt sind; sie begründen nichts). Ohne Diagnosepflicht: pflicht=false, "
        "erfuellt=true. "
        "Unbekannte Ziffer: gefunden=false." + _EXAKT,
        {
            "ebm_code": {**_TEXT, "description": "EBM-Ziffer"},
            "icd_codes": {
                **_TEXTLISTE,
                "description": "ICD-Codes des Falls, darf leer sein, höchstens 100 verschiedene",
            },
        },
        frozenset(),
    ),
    "fachrichtung_suchen": (
        fachrichtung_suchen,
        "Sucht eine Fachrichtung über ihren Code oder ihren vollständigen Namen (Name ohne Unterscheidung von "
        "Groß- und Kleinschreibung, sonst Zeichen für Zeichen gleich; ähnlich aussehende Sonderzeichen gelten "
        "nicht) und liefert Beschreibung und Standorte. Keine Teilwortsuche. Unbekannt: "
        "gefunden=false." + _EXAKT,
        {"name_oder_code": {**_TEXT, "description": "Code oder vollständiger Name der Fachrichtung"}},
        frozenset(),
    ),
    "standort_suchen": (
        standort_suchen,
        "Listet die Standorte, die eine Fachrichtung anbieten, auf Wunsch nur in einer Region. Liefert treffer "
        "(kann leer sein) und fachrichtung_gefunden (false, wenn der Code nicht hinterlegt ist)." + _EXAKT,
        {
            "fachrichtung_code": {**_TEXT, "description": "Code der Fachrichtung"},
            "region": {
                "type": ["string", "null"],
                "enum": [*REGIONEN, None],
                "description": "Region oder null für alle Regionen",
            },
        },
        frozenset({"region"}),
    ),
    "ueberweisungsregel": (
        ueberweisungsregel,
        "Liefert für eine Fachrichtung die Pflichtfelder einer Überweisung, die Befundfrist in Tagen und einen "
        "Hinweis. Keine Regel hinterlegt: gefunden=false." + _EXAKT,
        {"fachrichtung_code": {**_TEXT, "description": "Code der Fachrichtung"}},
        frozenset(),
    ),
    "icd_suchen": (
        icd_suchen,
        "Sucht in einem Text (Diagnosefeld, Satz oder ganzes Diktat) nach den Bezeichnungen der "
        "ICD-Beispielcodes und liefert treffer (Code und Bezeichnung, nach Code sortiert, höchstens 10; bei "
        "mehr ist abgeschnitten=true). Ein Eintrag trifft nur, wenn jedes Wort seiner Bezeichnung als ganzes "
        "Wort im Text steht; Reihenfolge, Groß-/Kleinschreibung, Satzzeichen, ein V. a. und zusätzliche Wörter "
        "sind egal. Die Wörter müssen nicht nebeneinander stehen: Treffer sind Kandidaten aus dem Wortlaut, "
        "keine Diagnose. Kein Treffer: gefunden=false, treffer leer." + _EXAKT_WORT,
        {"text": {**_TEXT, "description": "Text, in dem gesucht wird, nicht leer, höchstens 20000 Zeichen"}},
        frozenset(),
    ),
}


def _fn(name: str, conn: sqlite3.Connection | None) -> Callable[[dict[str, Any]], dict[str, Any]]:
    funktion, _beschreibung, felder, optional = _DEFINITIONEN[name]

    def aufruf(eingabe: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(eingabe, dict):
            return {"fehler": f"Eingabe muss ein Objekt sein, erhalten: {type(eingabe).__name__}"}
        fremd = sorted(str(k) for k in eingabe if k not in felder)
        if fremd:
            return {"fehler": "unbekannte Felder: " + ", ".join(fremd)[:200]}
        fehlend = [k for k in felder if k not in eingabe and k not in optional]
        if fehlend:
            return {"fehler": "fehlende Felder: " + ", ".join(fehlend)}
        return funktion(**eingabe, conn=conn)

    return aufruf


def _tool(name: str, conn: sqlite3.Connection | None = None) -> Tool:
    _funktion, beschreibung, felder, _optional = _DEFINITIONEN[name]
    return Tool(name=name, description=beschreibung, input_schema=_schema(felder), fn=_fn(name, conn))


TOOLS: dict[str, Tool] = {name: _tool(name) for name in _DEFINITIONEN}


def tools_for(*namen: str, conn: sqlite3.Connection | None = None) -> list[Tool]:
    """Tool-Definitionen in der genannten Reihenfolge. Unbekannter Name → KeyError."""
    unbekannt = [n for n in namen if n not in _DEFINITIONEN]
    if unbekannt:
        raise KeyError(f"Unbekannte Lookup-Tools: {', '.join(map(str, unbekannt))}")
    if conn is None:
        return [TOOLS[n] for n in namen]
    return [_tool(n, conn) for n in namen]
