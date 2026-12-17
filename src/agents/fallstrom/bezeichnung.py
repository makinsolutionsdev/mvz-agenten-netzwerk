"""Gemeinsame Hilfe der Generatoren für Bezeichnungen aus der Wissensbasis (Befund NP06-2).

Jede ICD-Bezeichnung der Wissensbasis beginnt mit „Beispiel: “. Das ist die Kennzeichnung des
Beispielauszugs und bleibt dort so. In einem erzeugten Fall (Diktat, Überweisung, Abrechnungsnotiz) steht
die Bezeichnung ohne diesen Vorsatz: Sonst trüge jede Diagnose dieselbe Marke, und die Aufgabe „Diagnose
im Text finden“ würde zur Suche nach einem festen Wort.

Rückweg für Prüfungen: `VORSATZ + kern(bezeichnung)` ist zeichengleich die Bezeichnung der Wissensbasis.
"""

from __future__ import annotations

VORSATZ = "Beispiel: "


def kern(bezeichnung: str) -> str:
    """Bezeichnung aus der Wissensbasis ohne die Kennzeichnung „Beispiel:“ am Anfang."""
    return bezeichnung.strip().removeprefix(VORSATZ.strip()).strip()
