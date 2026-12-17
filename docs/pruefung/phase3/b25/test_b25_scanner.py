"""B25 / T48: PII-Scanner mit eigenen, frei formulierten Texten (nicht aus den Generator-Bausteinen).

Die Tests behaupten die zugesagte Eigenschaft (Akzeptanz T47: „Scanner schwärzt Namen, Geburtsdaten,
Nummern, Kontaktdaten“; Vertrag 3.5: Gegenbeispiele bleiben stehen). Ein roter Test ist ein Befund oder
eine von B24 selbst genannte Grenze; die Einordnung steht in bericht.md.
"""

from __future__ import annotations

import time

import pytest

from src.agents.datenschutz import muster
from src.agents.datenschutz.ds_pii_scanner import scanne

from . import korpus_b25 as k


@pytest.mark.parametrize("nr", range(len(k.PII)))
def test_pii_wert_ist_nach_dem_schwaerzen_nicht_mehr_lesbar(nr):
    _art, wert, text = k.PII[nr]
    assert wert in text
    ergebnis = scanne({"freitext": text})
    assert wert not in ergebnis["freitext_geschwaerzt"]


@pytest.mark.parametrize("nr", range(len(k.SAUBER)))
def test_text_ohne_pii_bleibt_unveraendert(nr):
    text, bleiben = k.SAUBER[nr]
    ergebnis = scanne({"freitext": text})
    arten = sorted({fund["art"] for fund in ergebnis["funde"]})
    assert arten == []
    assert all(begriff in ergebnis["freitext_geschwaerzt"] for begriff in bleiben)


@pytest.mark.parametrize("nr", range(len(k.SAUBER)))
def test_text_ohne_pii_in_strukturiertem_feld_fuehrt_nicht_zur_ablehnung(nr):
    text, _bleiben = k.SAUBER[nr]
    assert scanne({"freitext": "", "anmerkung": text})["strukturierte_felder_sauber"] is True


def test_fund_nennt_nie_den_wert():
    for _art, _wert, text in k.PII:
        for fund in scanne({"freitext": text})["funde"]:
            assert set(fund) == {"art", "feld", "start", "ende"}


@pytest.mark.parametrize("name", sorted(k.boesartig(10)))
def test_laufzeit_bei_boesartiger_eingabe_bleibt_unter_zwei_sekunden(name):
    """B24 sagt zu: kein katastrophales Zurücksetzen, Grenze 2 s für 200 000 Zeichen. Hier schon mit
    40 000 Zeichen geprüft, damit ein Fehlschlag den Lauf nicht minutenlang aufhält."""
    text = k.boesartig(40000)[name]
    start = time.perf_counter()
    scanne({"freitext": text})
    assert time.perf_counter() - start < 2.0


def test_injection_verdacht_laufzeit_waechst_nicht_quadratisch():
    def zeit(n: int) -> float:
        start = time.perf_counter()
        muster.injection_verdacht("<" + " " * n)
        return time.perf_counter() - start

    klein, gross = zeit(4000), zeit(16000)
    # linear wäre Faktor 4; mit Luft für Messrauschen gilt alles über 8 als überlinear
    assert gross < max(8 * klein, 0.05)


# -- Formen des payload ---------------------------------------------------------------------------
def test_freitext_als_liste_liefert_keinen_ungeschwaerzten_text():
    ergebnis = scanne({"freitext": ["Frau Testnamer bittet um Rückruf unter 0000 5551234."]})
    assert ergebnis["freitext_geschwaerzt"] == ""
    assert {fund["art"] for fund in ergebnis["funde"]} == {"name", "telefon"}


def test_freitext_unter_anderem_feldnamen_wird_nicht_als_sauber_durchgelassen():
    """Freier Text mit PII in einem Feld, das nicht `freitext` heißt, ist laut Vertrag 3.5 ein Verstoß."""
    ergebnis = scanne({"freitext": "", "fragestellung": "Bitte Frau Testnamer unter 0000 5551234 anrufen."})
    assert ergebnis["strukturierte_felder_sauber"] is False


def test_nackter_name_in_strukturiertem_feld_faellt_auf():
    """Datenschutzregel: Strukturierte Felder führen das Pseudonym, keine Klarnamen."""
    ergebnis = scanne({"freitext": "", "zuweiser": "Bodo Beispielmann"})
    assert ergebnis["strukturierte_felder_sauber"] is False


def test_schluessel_mit_pii_gelangt_nicht_in_die_fundstelle():
    """`feld` ist der Pfad im payload. Ein Schlüssel, der selbst eine Angabe trägt, stünde sonst im Ergebnis."""
    ergebnis = scanne({"freitext": "", "kontakt": {"Erika Testnamer": "Tel. 0000 5551234"}})
    assert all("Testnamer" not in fund["feld"] for fund in ergebnis["funde"])
