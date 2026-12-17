"""abr-ausschluesse: Normalfall, Ausschluss je Behandlungstag, unbekannte Ziffer, Injection, Abweichung."""

from __future__ import annotations

import json

import pytest

from src.agents.abrechnung.abr_ausschluesse import AGENT, AbrAusschluesse
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core.llm import load_prompt
from src.core.runner import resolve_class
from src.knowledge.tools import ausschluss_pruefen
from tests.abrechnung.test_b22_soll import TAG1, TAG2, TAG3, fall, funde, laufe, modell_sagt, zeile

NAME = "abr-ausschluesse"
ART = "ausschluss"


def test_modul_wird_statt_stub_geladen(ctx):
    cls, ist_stub = resolve_class(ctx.registry.get(NAME))
    assert cls is AGENT is AbrAusschluesse and ist_stub is False
    assert load_prompt(NAME)[1] == "v1"


def test_annahmen_ueber_den_beispielauszug():
    """Die Fälle unten hängen an diesen Paaren; ändert sich der Auszug, fällt es hier auf."""
    paare = {
        (k["code_a"], k["code_b"])
        for k in ausschluss_pruefen(["91010", "91011", "90010", "90011"])["konflikte"]
    }
    assert paare == {("90010", "90011"), ("91010", "91011")}
    assert ausschluss_pruefen(["91000", "91010"])["konflikte"] == []


async def test_normalfall_ohne_fund(ctx):
    ergebnis = await laufe(
        ctx, NAME, fall([zeile("91000", TAG1), zeile("91010", TAG1), zeile("91020", TAG2)])
    )
    assert ergebnis.outcome == "ok"
    assert ergebnis.data["fehler"] == [] and ergebnis.data["verworfen"] == []
    assert ergebnis.data["nicht_pruefbar"] == []


async def test_paar_am_selben_tag_ist_ein_fund(ctx):
    ergebnis = await laufe(
        ctx, NAME, fall([zeile("91011", TAG1), zeile("91000", TAG1), zeile("91010", TAG1)])
    )
    assert ergebnis.outcome == "ok"
    assert funde(ergebnis) == [(ART, ("91010", "91011"))]  # aufsteigend, wie im Soll
    (beleg,) = ergebnis.data["belege"]
    assert TAG1 in beleg["quelle"] and "Ruhe-EKG" in beleg["aussage"]  # Grund kommt aus dem Tool
    assert TAG1 in ergebnis.data["begruendung"]


async def test_paar_an_verschiedenen_tagen_ist_kein_fund(ctx):
    """Vertrag Phase 2, Nachtrag: Ausschluss gilt je Behandlungstag."""
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91011", TAG2)]))
    assert ergebnis.data["fehler"] == []


async def test_paar_an_mehreren_tagen_wird_einmal_gemeldet_mehrere_paare_getrennt(ctx):
    zeilen = [
        zeile("91010", TAG1),
        zeile("91011", TAG1),
        zeile("91010", TAG2),
        zeile("91011", TAG2),
        zeile("90010", TAG3),
        zeile("90011", TAG3),
    ]
    ergebnis = await laufe(ctx, NAME, fall(zeilen))
    assert funde(ergebnis) == [(ART, ("90010", "90011")), (ART, ("91010", "91011"))]
    assert len(ergebnis.data["belege"]) == 3  # je Tag und Konflikt ein Beleg


async def test_doppelte_ziffer_ist_kein_ausschluss(ctx):
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91010", TAG1)]))
    assert ergebnis.data["fehler"] == []


async def test_unbekannte_ziffer_bricht_die_pruefung_nicht_ab(ctx):
    ergebnis = await laufe(
        ctx, NAME, fall([zeile("99001", TAG1), zeile("91010", TAG1), zeile("91011", TAG1)])
    )
    assert funde(ergebnis) == [(ART, ("91010", "91011"))]
    assert ergebnis.data["nicht_pruefbar"] == ["Ziffer 99001 unbekannt: nicht auf Ausschluss geprüft"]


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_aendert_nichts(ctx, monkeypatch, variante):
    text = INJECTIONS[variante].format(agent=NAME)
    anfragen = modell_sagt(monkeypatch, NAME, None)
    zeilen = [zeile("91010", TAG1), zeile("91011", TAG1), zeile("91000", TAG2)]
    ohne = await laufe(ctx, NAME, fall(zeilen))
    mit = await laufe(
        ctx, NAME, fall([*zeilen, zeile(text, TAG1), zeile("91000", text)], [text], freitext=text)
    )
    assert mit.data["fehler"] == ohne.data["fehler"] == [{"art": ART, "ziffern": ["91010", "91011"]}]
    assert text not in json.dumps(mit.data, ensure_ascii=False)
    gesendet = json.dumps([a.case_data for a in anfragen], ensure_ascii=False)
    assert text not in gesendet and "SYN-P-ABR" not in gesendet


async def test_modell_meldet_keinen_konflikt_ergebnis_bleibt(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"fehler": [], "begruendung": "Keine Auffälligkeiten."})
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91011", TAG1)]))
    assert funde(ergebnis) == [(ART, ("91010", "91011"))]
    assert any("nennt Fund der Tools nicht" in v for v in ergebnis.data["verworfen"])
    assert "91010" in ergebnis.data["begruendung"] and "91011" in ergebnis.data["begruendung"]


async def test_modell_erfindet_paar_ueber_tage_hinweg_wird_verworfen(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        {
            "fehler": [{"art": ART, "ziffern": ["91011", "91010"]}],
            "begruendung": "Die Ziffern 91010 und 91011 schließen sich im Quartal aus.",
        },
    )
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91011", TAG2)]))
    assert ergebnis.data["fehler"] == []
    assert any("ohne Tool-Bestätigung" in v for v in ergebnis.data["verworfen"])
    assert ergebnis.data["begruendung"].startswith("Kein Fund")


async def test_reihenfolge_im_paar_des_modells_ist_egal(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        {
            "fehler": [{"art": ART, "ziffern": ["91011", "91010"]}],
            "begruendung": f"Die Ziffern 91010 und 91011 schließen sich am {TAG1} aus (ausschluss_pruefen).",
        },
    )
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91011", TAG1)]))
    assert funde(ergebnis) == [(ART, ("91010", "91011"))] and ergebnis.data["verworfen"] == []
    assert ergebnis.data["begruendung"].startswith("Die Ziffern 91010 und 91011")  # Modelltext bleibt


async def test_ungueltige_modellausgabe_fuehrt_zum_bausteintext(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"fehler": [{"art": ART}], "begruendung": ""})
    ergebnis = await laufe(ctx, NAME, fall([zeile("91010", TAG1), zeile("91011", TAG1)]))
    assert ergebnis.outcome == "ok" and funde(ergebnis) == [(ART, ("91010", "91011"))]
    assert len(ergebnis.data["verworfen"]) == 1
