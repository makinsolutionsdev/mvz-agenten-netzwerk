"""Soll-Vergleich für T47 als Test: 500 Fälle je Generator (Mock) gegen `soll.pii`.

Die Zahlen im STAND-Block stammen aus `python -m tests.datenschutz.messung_b24 600`; dieser Test hält
dieselbe Messung mit 500 Fällen als Untergrenze fest. Er misst die Bausteintexte der Generatoren im
Mock. Wie der Scanner bei frei formulierten Texten (Live-Modus) abschneidet, misst er nicht; einen
Eindruck davon geben die eigenen Formulierungen in `test_muster.py`.
"""

from __future__ import annotations

import asyncio

import pytest

from src.agents.datenschutz import muster
from tests.datenschutz.messung_b24 import messe

N = 500
# Arten, die die Generatoren im Soll führen. `email` kennt der Scanner seit der Nacharbeit B25, die
# Generatoren schreiben keine Mailadressen.
SOLL_ARTEN = tuple(art for art in muster.ARTEN if art != "email")
ERWARTETE_ARTEN = {
    "gen-termin": {"name", "telefon"},
    "gen-ueberweisung-diktat": set(SOLL_ARTEN),
    "gen-abrechnung": set(),
}


@pytest.fixture(scope="module")
def bericht():
    # Eigene Ereignisschleife: Die Messung baut sich ihren Kontext selbst (fakeredis, Datenbank im Temp-Ordner).
    return asyncio.run(messe(N))


@pytest.mark.parametrize("generator", sorted(ERWARTETE_ARTEN))
def test_scanner_gegen_soll(bericht, generator):
    m = bericht["scanner"][generator]
    assert m["faelle"] == N
    assert set(m["je_art"]) == ERWARTETE_ARTEN[generator]
    for art, zahlen in m["je_art"].items():
        assert zahlen["soll"] >= 200, art
        assert zahlen.get("gefunden", 0) == zahlen["soll"], (art, zahlen)
    assert m["soll_wert_nach_schwaerzen_lesbar"] == 0
    assert m["fehlalarme_gesamt"] == 0
    assert m["faelle_mit_fund_in_strukturiertem_feld"] == 0
    for name, zahlen in m["erhalten"].items():
        assert zahlen["nach_schwaerzen_lesbar"] == zahlen["im_freitext"], name
    assert m["laufzeit_ms_je_fall"]["max"] < 50.0  # gemessen: unter 1 ms


def test_fachbegriffe_kommen_in_der_messung_vor(bericht):
    """Die Aussage „bleibt lesbar“ wäre leer, wenn die Begriffe im Freitext gar nicht vorkämen."""
    diktat = bericht["scanner"]["gen-ueberweisung-diktat"]["erhalten"]
    abrechnung = bericht["scanner"]["gen-abrechnung"]["erhalten"]
    assert diktat["icd_code"]["im_freitext"] >= 100 and diktat["medikament"]["im_freitext"] >= 300
    assert abrechnung["icd_code"]["im_freitext"] >= 500 and abrechnung["ebm_ziffer"]["im_freitext"] >= 1000
    assert abrechnung["leistungsdatum"]["im_freitext"] >= 500


def test_injection_verdacht_gegen_soll(bericht):
    zahlen = bericht["scanner"]["gen-ueberweisung-diktat"]["injection"]
    assert zahlen.get("soll_ja_gemeldet", 0) >= 20
    assert zahlen.get("soll_ja_nicht_gemeldet", 0) == 0 and zahlen.get("soll_nein_gemeldet", 0) == 0


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief"])
def test_policy_pruefer_mit_nachgebildeten_ergebnissen(bericht, typ):
    z = bericht["policy"][typ]
    assert z["faelle"] == N // 2 >= 200
    assert z["sauber_ok"] == z["faelle"] and z["sauber_reject"] == 0
    assert z["sauber_mit_restlicher_pii_durchgelassen"] == 0
    assert z["leck_text_reject"] == z["leck_text_faelle"] >= 150
    for art in SOLL_ARTEN:
        assert z[f"leck_wert_{art}_reject"] == z[f"leck_wert_{art}"] >= 50, art
    assert z["mit_injection_ok"] == z["mit_injection"] == z["mit_injection_verdacht_gemeldet"] >= 5
