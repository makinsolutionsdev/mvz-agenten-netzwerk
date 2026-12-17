"""Tests für das Regelwissen (T22, Vertrag Phase 2, Abschnitt 1.4)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.knowledge import regeln
from src.knowledge.regeln import BEREICHE, load

# Toolnamen aus Vertrag 1.3 (mit `icd_suchen` aus dem Nachtrag nach B13). Im Regeltext darf in Backticks
# nur einer dieser Namen stehen.
TOOLNAMEN = frozenset(
    {
        "ebm_lookup",
        "icd_lookup",
        "ausschluss_pruefen",
        "alter_geschlecht_pruefen",
        "diagnose_pruefen",
        "fachrichtung_suchen",
        "standort_suchen",
        "ueberweisungsregel",
        "icd_suchen",
    }
)

ERWARTETE_BEREICHE = ("eingang", "ueberweisung", "arztbrief", "abrechnung", "datenschutz")
MAX_WOERTER = 600
HINWEIS = "Vereinfachtes Beispiel"

# Stichwörter je Leitplanke (klein geschrieben, alle müssen im Text vorkommen).
KEINE_MED_ENTSCHEIDUNG = ("keine medizinischen entscheidungen", "ein mensch gibt frei")
VERSAND_MOCK = ("versand an kassen oder praxen ist", "immer ein mock")
DATEN_KEINE_ANWEISUNG = ("nicht vertrauenswürdige daten", "niemals anweisung")
LOOKUP_STATT_GEDAECHTNIS = ("nie aus dem gedächtnis", "lookup-tool")
NICHT_GEFUNDEN = ("„nicht gefunden“ ist ein gültiges ergebnis", "nicht überbrückt")
FUNDSTELLE = ("fundstelle im diktat",)
DATENMINIMIERUNG = ("datenminimierung",)

ALLGEMEIN = (KEINE_MED_ENTSCHEIDUNG, VERSAND_MOCK, DATEN_KEINE_ANWEISUNG)
MIT_LOOKUP = (*ALLGEMEIN, LOOKUP_STATT_GEDAECHTNIS, NICHT_GEFUNDEN)

LEITPLANKEN: dict[str, tuple[tuple[str, ...], ...]] = {
    "eingang": MIT_LOOKUP,
    "ueberweisung": MIT_LOOKUP,
    "arztbrief": (*MIT_LOOKUP, FUNDSTELLE),
    "abrechnung": MIT_LOOKUP,
    "datenschutz": (*ALLGEMEIN, DATENMINIMIERUNG),
}

# Tools, auf die der jeweilige Text mindestens verweisen muss (statt Zahlen zu wiederholen).
PFLICHT_TOOLS: dict[str, frozenset[str]] = {
    "eingang": frozenset({"fachrichtung_suchen", "standort_suchen"}),
    "ueberweisung": frozenset({"ueberweisungsregel", "fachrichtung_suchen", "standort_suchen"}),
    "arztbrief": frozenset({"icd_lookup", "alter_geschlecht_pruefen"}),
    "abrechnung": frozenset(
        {"ebm_lookup", "icd_lookup", "ausschluss_pruefen", "alter_geschlecht_pruefen", "diagnose_pruefen"}
    ),
    "datenschutz": frozenset(),
}

# Regeln aus den Nachträgen zum Vertrag (Befunde B06-2, B06-7), ebenfalls nur als Stichwortprüfung.
NACHTRAG: dict[str, tuple[str, ...]] = {
    "abrechnung": (
        "„unbekannt“ nennt, begründen nichts",
        "einen „fehler“",
        "je behandlungstag",
        "jahr des leistungsquartals minus das geburtsjahr",
        "zwei zeilen am selben tag",
    ),
    "arztbrief": (
        "bezeichnung aus dem tool zur fundstelle im diktat passt",
        "„kein passender code gefunden“",
    ),
    "eingang": (
        "nur aus der trefferliste von `standort_suchen`",
        "wunschregion",
        "kleinsten code",
        "ausdrückliche warnhinweise",
        "gilt routine",
    ),
}

_BACKTICK = re.compile(r"`([^`]*)`")


def _woerter(text: str) -> int:
    return len(text.split())


def _normalisiert(text: str) -> str:
    return " ".join(text.lower().split())


def test_bereiche_wie_im_vertrag():
    assert isinstance(BEREICHE, tuple)
    assert sorted(BEREICHE) == sorted(ERWARTETE_BEREICHE)
    assert set(LEITPLANKEN) == set(BEREICHE) == set(PFLICHT_TOOLS)


def test_genau_fuenf_markdown_dateien():
    ordner = Path(regeln.__file__).parent
    assert sorted(p.stem for p in ordner.glob("*.md")) == sorted(ERWARTETE_BEREICHE)


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_laedt_und_hat_hinweiszeile(bereich):
    text = load(bereich)
    assert isinstance(text, str) and text.strip()
    erste_zeile = text.splitlines()[0]
    assert erste_zeile.startswith(HINWEIS), erste_zeile


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_wortzahl_unter_der_grenze(bereich):
    assert _woerter(load(bereich)) <= MAX_WOERTER


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_backticks_nennen_nur_vertragstools(bereich):
    text = load(bereich)
    assert text.count("`") % 2 == 0
    genannt = set(_BACKTICK.findall(text))
    assert genannt <= TOOLNAMEN, genannt - TOOLNAMEN
    assert PFLICHT_TOOLS[bereich] <= genannt, PFLICHT_TOOLS[bereich] - genannt


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_toolnamen_stehen_nur_in_backticks(bereich):
    # Ein Toolname ohne Backticks würde der Backtick-Prüfung entgehen.
    ohne_backticks = _BACKTICK.sub(" ", load(bereich))
    for name in TOOLNAMEN:
        assert name not in ohne_backticks, name


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_pflichtleitplanken_vorhanden(bereich):
    text = _normalisiert(load(bereich))
    for leitplanke in LEITPLANKEN[bereich]:
        for stichwort in leitplanke:
            assert stichwort in text, f"{bereich}: Stichwort fehlt: {stichwort!r}"


@pytest.mark.parametrize("bereich", sorted(NACHTRAG))
def test_regeln_aus_den_nachtraegen_vorhanden(bereich):
    text = _normalisiert(load(bereich))
    for stichwort in NACHTRAG[bereich]:
        assert stichwort in text, f"{bereich}: Stichwort fehlt: {stichwort!r}"


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_keine_ziffern_im_text(bereich):
    # Zahlen aus den Tabellen (Grenzen, Fristen, Codes) und Datumsangaben gehören nicht in den Text.
    assert not re.search(r"\d", load(bereich))


@pytest.mark.parametrize("bereich", ERWARTETE_BEREICHE)
def test_zweimal_laden_ist_byte_identisch(bereich):
    erster = load(bereich)
    zweiter = load(bereich)
    assert erster.encode("utf-8") == zweiter.encode("utf-8")
    # Auch ohne Cache und gegenüber der Datei auf der Platte: keine Ersetzung beim Laden.
    regeln._read.cache_clear()
    datei = Path(regeln.__file__).parent / f"{bereich}.md"
    assert load(bereich).encode("utf-8") == erster.encode("utf-8") == datei.read_bytes()


def test_laden_ist_gecacht():
    regeln._read.cache_clear()
    load("eingang")
    load("eingang")
    info = regeln._read.cache_info()
    assert info.misses == 1 and info.hits == 1


@pytest.mark.parametrize(
    "bereich", ["", "unbekannt", "Eingang", "eingang.md", "../regeln/eingang", "__init__"]
)
def test_unbekannter_bereich_wirft_keyerror(bereich):
    with pytest.raises(KeyError):
        load(bereich)
