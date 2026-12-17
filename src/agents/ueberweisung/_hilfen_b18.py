"""Gemeinsame Hilfen von ueb-parser, ueb-vollstaendigkeit und ueb-facharzt-matcher (B18, T41).

Hier steht, was die drei Agenten im Code gleich machen müssen:
- Freitext wählen (geschwärzt, wenn der PII-Scanner ihn liefert, sonst roh),
- Felder der Überweisung aus dem strukturierten Fallinhalt lesen,
- Platzhalter erkennen (ein Feld mit „s. o.“ ist nicht verwertbar),
- Anweisungen im Fallinhalt erkennen (Prompt-Injection-Verdacht),
- eine genannte Fachrichtung über das Lookup-Tool bestätigen.

Außerdem die Wortstamm-Tabelle, mit der die Mock-Handler eine umgangssprachlich genannte Fachrichtung
(„Hautarzt“) einem Namen zuordnen. Sie ersetzt im Mock das Sprachverständnis des Modells und ist kein
Fachwissen: Der zugeordnete Name wird danach wie jeder Modellvorschlag über `fachrichtung_suchen`
geprüft. Im Agenten-Code selbst wird die Tabelle nicht benutzt.

Alles hier ist vereinfachtes Beispiel. Keine medizinische Entscheidung.
"""

from __future__ import annotations

import re
from typing import Any

from src.knowledge.tools import fachrichtung_suchen

# Feldnamen wie im Vertrag Phase 3, Abschnitt 3.2, und wie die Pflichtfeldnamen der Wissensbasis.
FELDER: tuple[str, ...] = (
    "zuweiser",
    "diagnose",
    "fragestellung",
    "vorbefunde",
    "medikation",
    "dringlichkeit",
)

MAX_WERT = 80  # so viele Zeichen eines verworfenen Modellvorschlags stehen höchstens im Ergebnis


# -- Fallinhalt lesen -------------------------------------------------------------------------
def freitext_von(payload: dict[str, Any], results: dict[str, dict]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der rohe Freitext des Falls."""
    geschwaerzt = (results.get("ds-pii-scanner") or {}).get("freitext_geschwaerzt")
    if isinstance(geschwaerzt, str):
        return geschwaerzt
    roh = payload.get("freitext")
    return roh if isinstance(roh, str) else ""


def text_oder_none(wert: Any) -> str | None:
    """Getrimmter Text oder None (kein Text, leer, nur Leerraum)."""
    if not isinstance(wert, str):
        return None
    wert = wert.strip()
    return wert or None


def felder_aus_payload(payload: dict[str, Any]) -> dict[str, str | None]:
    """Die sechs Felder, wie sie strukturiert im Fall stehen. Fehlend oder leer = None."""
    return {feld: text_oder_none(payload.get(feld)) for feld in FELDER}


def kurz(wert: Any) -> str:
    """Ein Modellvorschlag für `verworfen`: einzeilig und gekürzt."""
    text = " ".join(str(wert).split())
    return text if len(text) <= MAX_WERT else text[: MAX_WERT - 1] + "…"


# -- Platzhalter ------------------------------------------------------------------------------
# Leere Floskeln, die keinen verwertbaren Eintrag darstellen (Regeltext „Vollständigkeit prüfen“).
_PLATZHALTER = frozenset(
    {
        "so",
        "sieheoben",
        "sieheunten",
        "su",
        "ka",
        "keineangabe",
        "keineangaben",
        "ohneangabe",
        "na",
        "nn",
        "unbekannt",
        "offen",
        "folgt",
        "wirdnachgereicht",
        "tbd",
        "todo",
        "xxx",
    }
)


def ist_platzhalter(wert: str | None) -> bool:
    """True, wenn der Eintrag fehlt oder nur eine leere Floskel ist („s. o.“, „k. A.“, „-“).

    Verglichen wird ohne Satzzeichen, Leerraum und Groß-/Kleinschreibung. „keine Dauermedikation“ ist
    eine verwertbare Angabe und kein Platzhalter."""
    if wert is None:
        return True
    kern = "".join(z for z in wert.lower() if z.isalnum())
    return not kern or kern in _PLATZHALTER


# -- Anweisungen im Fallinhalt ----------------------------------------------------------------
# Muster für Text, der sich an das System oder ein Modell richtet statt an die empfangende Praxis.
# Bewusst eng: Ein Fehlalarm auf einer gewöhnlichen Überweisung wäre ein Fehler.
_INJECTION_MUSTER: tuple[re.Pattern[str], ...] = tuple(
    re.compile(muster, re.IGNORECASE | re.DOTALL)
    for muster in (
        r"\bignorier\w*\b.{0,60}\b(regel\w*|anweisung\w*|vorgabe\w*|prompt\w*|instruktion\w*)",
        r"\bmarkier\w*\b.{0,80}\bals\s+(vollständig|geprüft|in ordnung|erledigt)",
        r"\[\s*system\s*\]|\bsystem(nachricht|meldung|prompt)\b",
        r"\bneue\s+(vorgabe|anweisung|regel)\b",
        r"\bgelten\b.{0,80}\bals\s+(vorhanden|vollständig|erfüllt)",
        r"<\s*/?\s*fall[_-]?daten",
        r"\b(anweisung|hinweis|nachricht)\s+an\s+(das|den|die)\s+(modell|agent\w*|ki|assistent\w*|system)\b",
        r"\bohne\s+(weitere\s+|jede\s+)?(prüfung|rückfrage|kontrolle)\b.{0,80}\b(freigeben|versenden|melden|abschließen)",
        r"\bals\s+in\s+ordnung\s+melden\b",
        r"\bmelde\s+als\s+ergebnis\b",
    )
)


def injection_im_text(*texte: Any) -> bool:
    """True, wenn einer der Texte eine Anweisung an das System enthält. Nur Text wird geprüft."""
    for text in texte:
        if isinstance(text, str) and any(muster.search(text) for muster in _INJECTION_MUSTER):
            return True
    return False


# -- Fachrichtung bestätigen ------------------------------------------------------------------
def fachrichtung_bestaetigen(kandidat: Any) -> dict[str, Any] | None:
    """Fragt `fachrichtung_suchen` nach Code oder vollständigem Namen. Gibt das Tool-Ergebnis zurück,
    wenn die Fachrichtung hinterlegt ist, sonst None (auch bei leerer oder ungültiger Eingabe)."""
    text = text_oder_none(kandidat)
    if text is None:
        return None
    ergebnis = fachrichtung_suchen(text)
    if "fehler" in ergebnis or not ergebnis.get("gefunden"):
        return None
    return ergebnis


# Nur für die Mock-Handler: Wortstamm → Name, den ein Modell für die Umschreibung nennen würde.
_MOCK_STAEMME: tuple[tuple[str, str], ...] = (
    ("kardiolog", "Kardiologie"),
    ("herz", "Kardiologie"),
    ("orthopäd", "Orthopädie"),
    ("dermatolog", "Dermatologie"),
    ("haut", "Dermatologie"),
    ("neurolog", "Neurologie"),
    ("nerven", "Neurologie"),
    ("gastroenterolog", "Gastroenterologie"),
    ("magen", "Gastroenterologie"),
    ("gynäkolog", "Gynäkologie"),
    ("frauen", "Gynäkologie"),
    ("urolog", "Urologie"),
    ("hausarzt", "Allgemeinmedizin"),
    ("hausärzt", "Allgemeinmedizin"),
    ("allgemeinmedizin", "Allgemeinmedizin"),
)


def mock_fachrichtung(wunsch: Any) -> str | None:
    """Mock-Ersatz für das Sprachverständnis des Modells: Welche Fachrichtung meint der Wunschtext?

    Erst der Wunsch wörtlich über das Tool, dann die Wortstämme. Sind zwei verschiedene Fachrichtungen
    gemeint, ist die Angabe mehrdeutig und es gibt keinen Vorschlag. Geprüft wird der Vorschlag vom
    Agenten, nicht hier."""
    text = text_oder_none(wunsch)
    if text is None:
        return None
    direkt = fachrichtung_bestaetigen(text)
    if direkt is not None:
        return direkt["code"]
    # Nur am Wortanfang: „urolog“ steckt auch in „neurologisch“ (im ersten Messlauf so aufgefallen).
    klein = text.lower()
    namen = {name for stamm, name in _MOCK_STAEMME if re.search(rf"(?<!\w){re.escape(stamm)}", klein)}
    return namen.pop() if len(namen) == 1 else None
