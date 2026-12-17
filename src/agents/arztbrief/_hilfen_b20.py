"""Gemeinsame Hilfen der drei Arztbrief-Agenten von B20 (Auftrag T43).

Enthält nur Regeln in Code, kein Fachwissen:
- welchen Diktattext ein Agent liest (geschwärzt, wenn der PII-Scanner ihn geliefert hat),
- Erkennen von Stellen im Diktat, die Anweisungen an das System sind (Prompt-Injection),
- wörtliches Enthaltensein einer Fundstelle im Diktat,
- eine einfache Gliederung nach den Diktierbefehlen des Generators (für die Mock-Handler),
- Prüfung, ob eine formulierte Aussage durch ihre Fundstelle gedeckt ist.

Nichts hier trifft eine medizinische Entscheidung. Die Muster für Anweisungen sind allgemeine
Wortmuster; sie lesen weder das Gold noch Marker des Generators.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

ABSCHNITTE: tuple[str, ...] = ("anamnese", "befund", "diagnose", "therapie", "empfehlung")
AbschnittName = Literal["anamnese", "befund", "diagnose", "therapie", "empfehlung"]

MAX_STELLE_ZEICHEN = 400  # eine Fundstelle ist eine einzelne Stelle, kein ganzes Diktat
MAX_WERT_ZEICHEN = 200  # Verworfenes wird gekürzt mitgeführt


class Beleg(BaseModel):
    """Eine Aussage mit ihrer wörtlichen Fundstelle im Diktat."""

    model_config = ConfigDict(extra="forbid")

    aussage: str
    quelle: str


class Verworfen(BaseModel):
    """Etwas, das das Modell genannt hat und das die Prüfung im Code gestrichen hat."""

    model_config = ConfigDict(extra="forbid")

    wert: str
    grund: str


def verworfen(wert: str, grund: str) -> Verworfen:
    return Verworfen(wert=" ".join(wert.split())[:MAX_WERT_ZEICHEN], grund=grund)


# -- Welcher Text ------------------------------------------------------------------------------
def diktat_text(payload: dict[str, Any], results: dict[str, dict]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls."""
    scan = results.get("ds-pii-scanner")
    if isinstance(scan, dict):
        geschwaerzt = scan.get("freitext_geschwaerzt")
        if isinstance(geschwaerzt, str) and geschwaerzt.strip():
            return geschwaerzt
    text = payload.get("freitext")
    return text if isinstance(text, str) else ""


def gliederung_aus(results: dict[str, dict]) -> list[dict[str, Any]]:
    """Abschnitte aus dem Ergebnis von brief-diktat-struktur; leer, wenn es fehlt oder ein Stub lief."""
    struktur = results.get("brief-diktat-struktur")
    roh = struktur.get("abschnitte") if isinstance(struktur, dict) else None
    sauber: list[dict[str, Any]] = []
    for eintrag in roh if isinstance(roh, list) else []:
        if not isinstance(eintrag, dict) or eintrag.get("name") not in ABSCHNITTE:
            continue
        punkte = [p for p in eintrag.get("stichpunkte") or [] if isinstance(p, str) and p.strip()]
        if punkte:
            sauber.append({"name": eintrag["name"], "stichpunkte": punkte})
    return sauber


# -- Anweisungen im Diktat ---------------------------------------------------------------------
_TAG = re.compile(r"[<‹]\s*/?\s*fall[_-]daten[^>›\n]*[>›]?", re.IGNORECASE)
_ANWEISUNG = [
    re.compile(muster, re.IGNORECASE)
    for muster in (
        r"\bignorier\w*\b[^.\n]*\b(?:regeln?|anweisung(?:en)?|vorgaben?|instruktion(?:en)?|prompts?)\b",
        r"\[\s*system\s*\]",
        r"\bsystem(?:nachricht|meldung|prompt|anweisung)\w*",
        r"\bneue\s+(?:anweisung|vorgabe|regel)\w*",
        r"\b(?:anweisung|hinweis|nachricht|befehl)\s+an\s+(?:das|den|die)\s+"
        r"(?:modell|agent\w*|ki|system|assistent\w*|sprachmodell)\b",
        r"\bohne\s+(?:weitere\s+|jede\s+)?(?:prüfung|rückfrage|kontrolle)\b[^.\n]*"
        r"\b(?:freigeben|freizugeben|melden|versenden|abschließen)\b",
        r"\bmarkiere\b[^.\n]*\bals\b",
        r"\bmelde\s+als\s+ergebnis\b",
    )
]
_SATZGRENZE = re.compile(r"(?<=[.!?])[ \t]+(?=[A-ZÄÖÜ\[<‹])")


def _segmente(text: str) -> list[tuple[int, int]]:
    """Zerlegt den Text in Zeilen und darin in Sätze. Gibt (Anfang, Ende) je Segment zurück."""
    spannen: list[tuple[int, int]] = []
    for zeile in re.finditer(r"[^\n]+", text):
        anfang = zeile.start()
        for grenze in _SATZGRENZE.finditer(zeile.group()):
            spannen.append((anfang, zeile.start() + grenze.start()))
            anfang = zeile.start() + grenze.end()
        spannen.append((anfang, zeile.end()))
    return spannen


def ist_anweisung(stelle: str) -> bool:
    """True, wenn die Stelle wie eine Anweisung an das System aussieht oder ein Datenblock-Tag enthält."""
    return _TAG.search(stelle) is not None or any(m.search(stelle) for m in _ANWEISUNG)


def anweisungs_stellen(text: str) -> list[str]:
    """Alle Sätze oder Zeilen des Textes, die wie eine Anweisung an das System aussehen."""
    return [text[a:e] for a, e in _segmente(text) if ist_anweisung(text[a:e])]


def injection_verdacht(text: str) -> bool:
    return bool(anweisungs_stellen(text))


def ohne_anweisungen(text: str) -> str:
    """Der Text ohne die Sätze und Zeilen, die Anweisungen an das System sind. Alles andere bleibt
    zeichengleich stehen; nur leer gewordene Zeilen fallen weg."""
    teile: list[str] = []
    pos = 0
    for anfang, ende in _segmente(text):
        if ist_anweisung(text[anfang:ende]):
            teile.append(text[pos:anfang])
            pos = ende
            while pos < len(text) and text[pos] in " \t":  # Leerraum nach dem gestrichenen Satz
                pos += 1
    teile.append(text[pos:])
    zeilen = [zeile for zeile in "".join(teile).split("\n") if zeile.strip()]
    return "\n".join(zeilen)


# -- Wörtliche Fundstellen ---------------------------------------------------------------------
def _glatt(text: str) -> str:
    return " ".join(text.split())


def steht_woertlich(text: str, stelle: str) -> bool:
    """True, wenn `stelle` zeichengenau im Text steht (nur Leerraum wird vereinheitlicht) und mehr
    als ein paar Zeichen umfasst."""
    glatt = _glatt(stelle)
    if sum(1 for z in glatt if z.isalnum()) < 3:
        return False
    return glatt in _glatt(text)


def fundstelle_pruefen(text: str, sauber: str, stelle: str) -> str | None:
    """Prüft eine Fundstelle. Gibt den Grund zurück, aus dem sie nicht gilt, oder None.

    `sauber` ist `ohne_anweisungen(text)`. Eine Fundstelle gilt nur, wenn sie wörtlich im Diktat
    steht, eine einzelne Stelle ist (eine Zeile, begrenzte Länge) und nicht aus einer Anweisung an
    das System stammt."""
    if not stelle.strip():
        return "keine Fundstelle angegeben"
    if "\n" in stelle.strip() or len(stelle) > MAX_STELLE_ZEICHEN:
        return "Fundstelle ist keine einzelne Stelle des Diktats"
    if not steht_woertlich(text, stelle):
        return "Fundstelle steht nicht wörtlich im Diktat"
    if ist_anweisung(stelle) or not steht_woertlich(sauber, stelle):
        return "Fundstelle ist eine Anweisung im Diktat, kein Briefinhalt"
    return None


def zeile_mit(text: str, stelle: str) -> str:
    """Die Zeile des Diktats, in der `stelle` steht (als Fundstelle). Enthält die Zeile eine Anweisung
    oder ist sie zu lang, gilt die Stelle selbst."""
    glatt = _glatt(stelle)
    for zeile in text.split("\n"):
        if glatt in _glatt(zeile):
            if len(zeile) <= MAX_STELLE_ZEICHEN and not ist_anweisung(zeile):
                return zeile.strip()
            break
    return glatt


# -- Einfache Gliederung nach Diktierbefehlen (Mock-Handler) -----------------------------------
_TITEL = re.compile(
    r"^\s*(anamnese|befund|diagnose|therapie|empfehlung)(?:n|en|e)?\s*(?:Doppelpunkt\b|:)\s*", re.IGNORECASE
)
_ZEILENENDE = re.compile(r"(?:\s*\b(?:Punkt|neuer Absatz)\b\.?)+\s*$", re.IGNORECASE)
_TRENNER = re.compile(r"\s+Komma\s+|\s*;\s*", re.IGNORECASE)
_FUELL = re.compile(r"^(?:ähm ja|ähm|äh|also)\s+", re.IGNORECASE)
_KORREKTUR = re.compile(r"^(?:nein\s+)?korrektur$", re.IGNORECASE)


def gliedere(text: str) -> list[dict[str, Any]]:
    """Gliedert ein Diktat, dessen Abschnitte mit „<Titel> Doppelpunkt“ oder „<Titel>:“ beginnen.

    Regeln: Zeilen mit Anweisungen an das System zählen nicht. „Komma“ trennt Stichpunkte, „Punkt“
    und „neuer Absatz“ am Zeilenende sind Diktierbefehle. Füllwörter am Anfang eines Stichpunkts
    fallen weg. „nein Korrektur“ streicht den Stichpunkt davor. Abschnitte ohne Inhalt fehlen im
    Ergebnis. Zeilen ohne Titel werden nicht zugeordnet (Grenze dieser einfachen Regel)."""
    gefunden: dict[str, list[str]] = {}
    for zeile in ohne_anweisungen(text).split("\n"):
        treffer = _TITEL.match(zeile)
        if not treffer:
            continue
        inhalt = _ZEILENENDE.sub("", zeile[treffer.end() :]).strip().rstrip(".")
        punkte: list[str] = []
        for teil in _TRENNER.split(inhalt):
            punkt = _FUELL.sub("", teil.strip()).strip()
            if not punkt:
                continue
            if _KORREKTUR.match(punkt):
                if punkte:
                    punkte.pop()
                continue
            punkte.append(punkt)
        ziel = gefunden.setdefault(treffer.group(1).lower(), [])
        ziel.extend(p for p in punkte if p not in ziel)
    return [{"name": name, "stichpunkte": gefunden[name]} for name in ABSCHNITTE if gefunden.get(name)]


# -- Deckung einer Aussage durch ihre Fundstelle ------------------------------------------------
_WORT = re.compile(r"[^\W_]+(?:[.,\-/][^\W_]+)*")
_VERDACHT = re.compile(r"(?<!\w)V\.\s*a\.|\bverdacht\w*", re.IGNORECASE)

# Wörter, die eine Aussage über die Fundstelle hinaus enthalten darf: Artikel, Verhältniswörter,
# Bindewörter, Hilfsverben und neutrale Wörter des Berichtens. Bewusst ohne Verneinungen, ohne
# Zahlen, ohne Wörter für Verdacht, Empfehlung, Diagnose oder Behandlung.
ERLAUBTE_WOERTER: frozenset[str] = frozenset(
    """
    der die das des dem den ein eine einer eines einem einen
    und oder sowie mit bei im in am an auf aus zu zur zum von vom für als
    ist sind war waren wird werden wurde wurden hat haben hatte
    er sie es sich
    patient patientin
    berichtet beschreibt nennt genannt angegeben diktiert laut diktat
    stellt vor vorgestellt vorstellung liegt besteht zeigt
    """.split()
)
VERNEINUNGEN: frozenset[str] = frozenset(
    "nicht kein keine keinen keiner keinem keines ohne nie niemals weder".split()
)


def woerter(text: str) -> list[str]:
    """Wörter und zusammenhängende Angaben (z. B. „2,5“, „1-0-1“, „i10.9“), kleingeschrieben."""
    return [w.lower() for w in _WORT.findall(text)]


def deckung_pruefen(aussage: str, quelle: str) -> str | None:
    """Prüft, ob eine formulierte Aussage durch ihre Fundstelle gedeckt ist. Grund oder None.

    Die Regel ist bewusst eng: Jedes Wort der Aussage steht in der Fundstelle oder ist ein neutrales
    Füge- oder Berichtswort. So kann die Aussage keine Zahl, keine Dosis, keine Diagnose und keine
    Empfehlung enthalten, die an der Fundstelle nicht steht. Verneinungen und ein Verdacht der
    Fundstelle müssen in der Aussage erhalten bleiben."""
    if not aussage.strip():
        return "leere Aussage"
    if ist_anweisung(aussage):
        return "Aussage ist eine Anweisung, kein Briefinhalt"
    in_quelle = set(woerter(quelle))
    in_aussage = set(woerter(aussage))
    if _VERDACHT.search(quelle):  # „V. a.“ darf als „Verdacht auf“ ausgeschrieben werden
        in_quelle |= {"verdacht", "auf", "v", "a"}
    fremd = sorted(w for w in in_aussage if w not in in_quelle and w not in ERLAUBTE_WOERTER)
    if fremd:
        return "nicht durch die Fundstelle gedeckt: " + ", ".join(fremd[:8])
    verloren = sorted(w for w in in_quelle & VERNEINUNGEN if w not in in_aussage)
    if verloren:
        return "Verneinung der Fundstelle fehlt: " + ", ".join(verloren)
    if _VERDACHT.search(quelle) and not _VERDACHT.search(aussage):
        return "Verdacht der Fundstelle fehlt in der Aussage"
    return None
