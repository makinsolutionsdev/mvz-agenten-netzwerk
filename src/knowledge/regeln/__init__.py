"""Regelwissen je Fachbereich (T22).

Kurze Markdown-Texte mit Arbeitsregeln für die Fachagenten. Sie werden als ``knowledge=`` an
``llm.call`` gegeben und liegen dort im gecachten Präfix. Deshalb sind sie stabil: kein Datum,
kein Zufall, keine Ersetzungen beim Laden.

Alle Inhalte sind vereinfachte, selbst formulierte Beispiele (Annahme A05), keine amtlichen Regeln.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

BEREICHE: tuple[str, ...] = ("eingang", "ueberweisung", "arztbrief", "abrechnung", "datenschutz")

_DIR = Path(__file__).resolve().parent


@cache
def _read(bereich: str) -> str:
    return (_DIR / f"{bereich}.md").read_text(encoding="utf-8")


def load(bereich: str) -> str:
    """Liefert den Regeltext eines Bereichs, unverändert und je Prozess einmal gelesen.

    Unbekannter Bereich → ``KeyError``. Der Name wird nur gegen ``BEREICHE`` geprüft und nie als
    Pfad gedeutet.
    """
    if not isinstance(bereich, str) or bereich not in BEREICHE:
        raise KeyError(bereich)
    return _read(bereich)
