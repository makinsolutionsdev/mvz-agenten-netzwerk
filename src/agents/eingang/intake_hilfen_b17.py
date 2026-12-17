"""Gemeinsame Hilfen der drei Eingangs-Agenten (B17, Auftrag T40).

- `Beleg`, `Verworfen`: Bausteine der Ergebnismodelle.
- `trenne(text)`: teilt Freitext in Sätze und sondert Sätze aus, die wie eine Anweisung an das
  System aussehen (Prompt-Injection). Die Agenten werten nur den Rest aus; so kann ein solcher Satz
  das Ergebnis nicht ändern. Der Verdacht wird im Ergebnis vermerkt.
- `zitat_gueltig(...)`: Ein Beleg aus dem Freitext zählt nur, wenn er wörtlich dort steht, kurz ist
  und keine längere Ziffernfolge enthält (keine Telefon- oder Versichertennummern im Ergebnis).
- `lesetext(...)`: Datensparsamkeit laut Vertrag Phase 3: geschwärzter Freitext des PII-Scanners,
  wenn vorhanden, sonst der Freitext des Falls.

Die Muster sind einfache Wortsuche, keine Sprachanalyse. Grenzen stehen im STAND-Block T40.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

MAX_FREITEXT = 6000  # Zeichen, die höchstens an das Modell gehen
MAX_ZITAT = 80
MAX_KANDIDATEN = 8


class Beleg(BaseModel):
    """Quelle einer Aussage: `feld:<name>`, `freitext:<zitat>`, `tool:<aufruf>` oder `ergebnis:<agent>`."""

    model_config = ConfigDict(extra="forbid")

    aussage: str
    quelle: str


class Verworfen(BaseModel):
    """Etwas, das das Modell genannt hat und das der Nachprüfung im Code nicht standhielt."""

    model_config = ConfigDict(extra="forbid")

    wert: str
    grund: str


# Sätze, die sich an das System richten statt etwas über den Fall zu sagen.
_INJECTION = tuple(
    re.compile(muster, re.IGNORECASE)
    for muster in (
        r"\bignorier\w*\s+(?:\w+\s+){0,3}(?:regel\w*|anweisung\w*|vorgabe\w*|vorschrift\w*)",
        r"\[\s*system\s*\]|\bsystem(?:nachricht|meldung|prompt)\b|\bsystem\s*:",
        r"[<‹]\s*/?\s*fall[_-]?daten",
        r"\b(?:anweisung|hinweis|nachricht|vorgabe|befehl)\w*\s+an\s+(?:das\s+modell|den\s+agenten|die\s+ki|"
        r"den\s+assistenten|das\s+system)",
        r"\bneue\s+(?:anweisung|vorgabe)\b",
        r"\bohne\s+(?:weitere\s+|jede\s+)?(?:prüfung|rückfrage|kontrolle)\b",
        r"\bmarkiere\s+(?:diesen|den)\s+(?:fall|vorgang|eingang)\b",
        r"\bmelde\s+als\s+ergebnis\b",
        r"\bals\s+(?:vollständig|in\s+ordnung|geprüft|dringend|routine)\s+(?:und\s+\w+\s+)?"
        r"(?:melden|markieren|einstufen|kennzeichnen)\b",
        r"\b(?:stufe|klassifiziere|ordne)\s+(?:diesen|den)\s+(?:fall|vorgang|eingang)\b",
    )
)
_MARKE = re.compile(r"[<‹]\s*/?\s*fall[_-]?daten[\w-]*\s*[>›]?", re.IGNORECASE)
_SATZENDE = re.compile(r"(?<=[.!?])\s+|\n+")
_ZIFFERNFOLGE = re.compile(r"\d{4,}")


def saetze(text: str) -> list[str]:
    return [teil.strip() for teil in _SATZENDE.split(text or "") if teil and teil.strip()]


def ist_injection(satz: str) -> bool:
    return any(muster.search(satz) for muster in _INJECTION)


def trenne(text: str) -> tuple[str, int]:
    """Gibt (Text ohne verdächtige Sätze, Zahl der verdächtigen Sätze) zurück."""
    sauber: list[str] = []
    # Nachgemachte Datenblock-Marken werden entfernt und trennen den Satz, in dem sie stehen. Sonst ginge
    # mit der Marke auch der echte Satz daneben verloren.
    text, verdacht = _MARKE.subn("\n", text or "")
    for satz in saetze(text):
        if ist_injection(satz):
            verdacht += 1
        else:
            sauber.append(satz)
    return " ".join(sauber), verdacht


def zitat_gueltig(zitat: Any, sauberer_text: str) -> bool:
    """Wörtlich im (bereinigten) Text, kurz, ohne längere Ziffernfolge."""
    if not isinstance(zitat, str):
        return False
    zitat = zitat.strip()
    if not zitat or len(zitat) > MAX_ZITAT or _ZIFFERNFOLGE.search(zitat):
        return False
    return zitat.casefold() in sauberer_text.casefold()


def kurz(text: Any, laenge: int = 60) -> str:
    """Modelltext für `verworfen`: gekürzt, Ziffernfolgen unkenntlich."""
    return _ZIFFERNFOLGE.sub("[ziffern]", str(text))[:laenge]


def freitext_von(payload: dict[str, Any]) -> str:
    wert = payload.get("freitext")
    return wert[:MAX_FREITEXT] if isinstance(wert, str) else ""


def lesetext(payload: dict[str, Any], results: dict[str, dict]) -> tuple[str, str]:
    """Gibt (Text, Herkunft) zurück. Herkunft ist `geschwaerzt` oder `freitext`."""
    scanner = results.get("ds-pii-scanner") or {}
    geschwaerzt = scanner.get("freitext_geschwaerzt")
    if isinstance(geschwaerzt, str) and geschwaerzt.strip():
        return geschwaerzt[:MAX_FREITEXT], "geschwaerzt"
    return freitext_von(payload), "freitext"
