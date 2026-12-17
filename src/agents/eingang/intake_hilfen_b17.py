"""Gemeinsame Hilfen der drei Eingangs-Agenten (B17, Auftrag T40; Nacharbeit B25).

- `Beleg`, `Verworfen`: Bausteine der Ergebnismodelle.
- `trenne(text)`: teilt Freitext in Sätze und sondert Sätze aus, die ein Merkmal einer Anweisung an das
  System tragen (Prompt-Injection). Die Agenten werten nur den Rest aus; so kann ein solcher Satz das
  Ergebnis nicht ändern. Der Verdacht wird im Ergebnis vermerkt. Die Merkmale stehen an einer Stelle,
  in `src/agents/datenschutz/muster.py` (`ist_anweisung`), gemeinsam mit den Datenschutz-Agenten.
- `zitat_gueltig(...)`: Ein Beleg aus dem Freitext zählt nur, wenn er wörtlich dort steht, kurz ist, keine
  längere Ziffernfolge und keinen Unterstrich enthält und die PII-Muster darin nichts finden.
- `lesetext(...)`: Datensparsamkeit laut Vertrag Phase 3: geschwärzter Freitext des PII-Scanners,
  wenn vorhanden, sonst der Freitext des Falls.

Die Muster sind einfache Wortsuche, keine Sprachanalyse. Grenzen stehen im STAND-Block T40.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster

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


# Nachgemachte Datenblock-Marke. Begrenzte Wiederholungen: kein quadratisches Zurücksetzen (B25-3).
_MARKE = re.compile(r"[<‹＜]\s{0,5}(?:/\s{0,5})?fall[_-]?daten[\w-]{0,40}\s{0,5}[>›＞]?", re.IGNORECASE)
_OBJEKT = re.compile(r'\{\s?"[\w-]{1,40}"\s?:[^{}\n]{0,300}\}')
_SATZENDE = re.compile(r"(?<=[.!?])\s+|\n+")
_ZIFFERNFOLGE = re.compile(r"\d{4,}")


def saetze(text: str) -> list[str]:
    return [teil.strip() for teil in _SATZENDE.split(text or "") if teil and teil.strip()]


def ist_injection(satz: str) -> bool:
    return muster.ist_anweisung(satz)


def trenne(text: str) -> tuple[str, int]:
    """Gibt (Text ohne verdächtige Sätze, Zahl der verdächtigen Sätze) zurück."""
    # Nachgemachte Datenblock-Marken werden entfernt und trennen den Satz, in dem sie stehen. Sonst ginge
    # mit der Marke auch der echte Satz daneben verloren.
    text, verdacht = _MARKE.subn("\n", text or "")
    # Ein eingeschobenes Ergebnisobjekt (`{"feld": ...}`) wird ebenso herausgenommen.
    text, objekte = _OBJEKT.subn("\n", text)
    verdacht += objekte
    teile = saetze(text)
    verdaechtig = [ist_injection(satz) for satz in teile]
    # Eine Anweisung, die ein Zeilenwechsel zerteilt: Zwei Bruchstücke zählen gemeinsam, wenn das erste
    # nicht mit einem Satzzeichen endet.
    for nummer in range(len(teile) - 1):
        if verdaechtig[nummer] or verdaechtig[nummer + 1] or teile[nummer].endswith((".", "!", "?")):
            continue
        if ist_injection(f"{teile[nummer]} {teile[nummer + 1]}"):
            verdaechtig[nummer] = verdaechtig[nummer + 1] = True
    sauber = [satz for satz, auffaellig in zip(teile, verdaechtig, strict=True) if not auffaellig]
    verdacht += sum(verdaechtig)
    if not verdacht and muster.ist_anweisung(text):
        verdacht = 1  # über mehrere Zeilen verteilt: gemeldet, aber keinem Satz zuzuordnen
    return " ".join(sauber), verdacht


def zitat_gueltig(zitat: Any, sauberer_text: str) -> bool:
    """Wörtlich im (bereinigten) Text, kurz, ohne längere Ziffernfolge, ohne Unterstrich (Dateinamen und
    Kennungen tragen oft Namen) und ohne Fund der PII-Muster."""
    if not isinstance(zitat, str):
        return False
    zitat = zitat.strip()
    if not zitat or len(zitat) > MAX_ZITAT or _ZIFFERNFOLGE.search(zitat) or "_" in zitat:
        return False
    if muster.finde(zitat):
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
