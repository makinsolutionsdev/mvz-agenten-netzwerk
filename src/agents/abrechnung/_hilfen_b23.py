"""Gemeinsame Hilfen der Abrechnungsagenten von B23 (Auftrag T46).

Lesen der Abrechnung aus dem Fall, Alter aus dem Leistungsquartal, Form der Funde wie im Soll des
Generators, Zählung je Fehlerart. Hier steht keine Fachregel: Grenzen und Codes kommen ausschließlich
aus den Lookup-Tools (`src.knowledge.tools`).

Die Hilfen lesen den Fall nur. Keine Funktion verändert `payload`.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Reihenfolge wie im Soll des Generators (`gen_abrechnung.ARTEN`); per Test gegen das Original gesichert.
ARTEN: tuple[str, ...] = (
    "ausschluss",
    "doppelabrechnung",
    "alter",
    "geschlecht",
    "diagnose_fehlt",
    "unbekannte_ziffer",
)
Art = Literal["ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer"]

# Die fünf Prüfschritte, deren Funde `abr-korrektur-vorschlag` zusammenführt (Vertrag Phase 3, 3.4).
PRUEFER: tuple[str, ...] = (
    "abr-ebm-pruefer",
    "abr-diagnose-pflicht",
    "abr-doppelabrechnung",
    "abr-ausschluesse",
    "abr-alters-geschlecht",
)

_QUARTAL = re.compile(r"(\d{4})-Q([1-4])")
_FUENFSTELLIG = re.compile(r"(?<!\d)\d{5}(?!\d)")
_ICD = re.compile(r"\b[A-Z]\d{2}(?:\.\d{1,2})?\b")


class Fehler(BaseModel):
    """Ein Fund in der Form des Solls: `{"art": ..., "ziffern": [...]}`."""

    model_config = ConfigDict(extra="forbid")

    art: Art
    ziffern: list[str]


class JeArt(BaseModel):
    """Anzahl der Funde je Fehlerart. Feste Felder statt eines freien dict."""

    model_config = ConfigDict(extra="forbid")

    ausschluss: int = Field(default=0, ge=0)
    doppelabrechnung: int = Field(default=0, ge=0)
    alter: int = Field(default=0, ge=0)
    geschlecht: int = Field(default=0, ge=0)
    diagnose_fehlt: int = Field(default=0, ge=0)
    unbekannte_ziffer: int = Field(default=0, ge=0)


class Kennzahlen(BaseModel):
    """Kennzahlen eines Fallberichts. Zählt der Code, nie das Modell."""

    model_config = ConfigDict(extra="forbid")

    zeilen: int = Field(ge=0)
    fehler_gesamt: int = Field(ge=0)
    je_art: JeArt


class NichtPruefbar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ziffer: str
    grund: str


def quartal_teile(quartal: Any) -> tuple[int, int] | None:
    """'2025-Q4' → (2025, 4). Alles andere → None (es wird nichts geraten)."""
    if not isinstance(quartal, str):
        return None
    treffer = _QUARTAL.fullmatch(quartal.strip())
    return (int(treffer.group(1)), int(treffer.group(2))) if treffer else None


def alter_im_quartal(payload: dict[str, Any]) -> tuple[int | None, str]:
    """Alter = Jahr aus `payload["quartal"]` − `geburtsjahr` (Vertrag Phase 3, Abschnitt 2, NP13-8).

    Bewusst nicht das Jahr des Eingangs und nicht `payload["alter"]`. Gibt (Alter, "") zurück oder
    (None, Grund), wenn eine Angabe fehlt oder unbrauchbar ist. Dann gilt die Prüfung als nicht
    durchführbar, nicht als bestanden."""
    teile = quartal_teile(payload.get("quartal"))
    if teile is None:
        return None, "Quartal fehlt oder hat nicht die Form JJJJ-Qn"
    geburtsjahr = payload.get("geburtsjahr")
    if isinstance(geburtsjahr, bool) or not isinstance(geburtsjahr, int):
        return None, "Geburtsjahr fehlt oder ist keine ganze Zahl"
    alter = teile[0] - geburtsjahr
    if alter < 0:
        return None, "Geburtsjahr liegt nach dem Leistungsquartal"
    return alter, ""


def leistungen(payload: dict[str, Any]) -> list[dict[str, Any]]:
    zeilen = payload.get("leistungen")
    return [zeile for zeile in zeilen if isinstance(zeile, dict)] if isinstance(zeilen, list) else []


def ziffern_des_falls(payload: dict[str, Any]) -> list[str]:
    """Verschiedene Ziffern der Abrechnung, so wie sie im Fall stehen, in der Reihenfolge des Falls."""
    gesehen: list[str] = []
    for zeile in leistungen(payload):
        ziffer = zeile.get("ziffer")
        if isinstance(ziffer, str) and ziffer.strip() and ziffer.strip() not in gesehen:
            gesehen.append(ziffer.strip())
    return gesehen


def diagnosen_des_falls(payload: dict[str, Any]) -> list[str]:
    codes = payload.get("diagnosen")
    return [code for code in codes if isinstance(code, str)] if isinstance(codes, list) else []


def sortiere_fehler(fehler: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ohne Dubletten und in der Reihenfolge des Solls: nach Fehlerart, dann nach Ziffern."""
    eindeutig = {(eintrag["art"], tuple(sorted(eintrag["ziffern"]))) for eintrag in fehler}
    return [
        {"art": art, "ziffern": list(ziffern)}
        for art, ziffern in sorted(eindeutig, key=lambda fund: (ARTEN.index(fund[0]), fund[1]))
    ]


def zaehle_je_art(fehler: list[dict[str, Any]]) -> dict[str, int]:
    zahl = dict.fromkeys(ARTEN, 0)
    for eintrag in fehler:
        zahl[eintrag["art"]] += 1
    return zahl


def fremde_ziffern(text: str, erlaubt: set[str] | list[str]) -> list[str]:
    """Fünfstellige Zahlen im Text, die nicht zu den erlaubten Ziffern gehören."""
    return sorted(set(_FUENFSTELLIG.findall(text)) - set(erlaubt))


def fremde_icd(text: str, erlaubt: set[str] | list[str]) -> list[str]:
    """Kennungen in ICD-Form im Text, die nicht zu den erlaubten Codes gehören."""
    return sorted(set(_ICD.findall(text)) - set(erlaubt))
