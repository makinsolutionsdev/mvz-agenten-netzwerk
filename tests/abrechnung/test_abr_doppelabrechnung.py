"""abr-doppelabrechnung: Normalfall, Höchstzahl je Quartal, Tagesregel, unbekannte Ziffer, Injection."""

from __future__ import annotations

import json

import pytest

from src.agents.abrechnung.abr_doppelabrechnung import AGENT, AbrDoppelabrechnung
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core.llm import load_prompt
from src.core.runner import resolve_class
from src.knowledge.tools import ebm_lookup
from tests.abrechnung.test_b22_soll import TAG1, TAG2, TAG3, fall, funde, laufe, modell_sagt, zeile

NAME = "abr-doppelabrechnung"
ART = "doppelabrechnung"


def test_modul_wird_statt_stub_geladen(ctx):
    cls, ist_stub = resolve_class(ctx.registry.get(NAME))
    assert cls is AGENT is AbrDoppelabrechnung and ist_stub is False
    assert load_prompt(NAME)[1] == "v1"


def test_annahmen_ueber_den_beispielauszug():
    """Die Fälle unten hängen an diesen Höchstzahlen; ändert sich der Auszug, fällt es hier auf."""
    assert ebm_lookup("91000")["max_pro_quartal"] == 1
    assert ebm_lookup("91010")["max_pro_quartal"] is None
    assert ebm_lookup("92020")["max_pro_quartal"] == 3


async def test_normalfall_ohne_fund(ctx):
    zeilen = [
        zeile("91000", TAG1),
        zeile("91010", TAG1),
        zeile("91010", TAG2),  # ohne Höchstzahl, zwei verschiedene Tage: zulässig
        zeile("92020", TAG1, 2),
        zeile("92020", TAG3, 1),  # Summe 3 = Höchstzahl 3: zulässig
    ]
    ergebnis = await laufe(ctx, NAME, fall(zeilen))
    assert ergebnis.outcome == "ok"
    assert ergebnis.data["fehler"] == [] and ergebnis.data["verworfen"] == []
    assert ergebnis.data["nicht_pruefbar"] == []


async def test_summe_ueber_hoechstzahl(ctx):
    ergebnis = await laufe(
        ctx,
        NAME,
        fall([zeile("91000", TAG1), zeile("91000", TAG2), zeile("92020", TAG1, 2), zeile("92020", TAG3, 2)]),
    )
    assert funde(ergebnis) == [(ART, ("91000",)), (ART, ("92020",))]
    assert {
        "quelle": "ebm_lookup(92020)",
        "aussage": "max_pro_quartal=3, Summe der Zeilen=4",
    } in ergebnis.data["belege"]
    einzeln = await laufe(ctx, NAME, fall([zeile("91000", TAG1, 2)]))  # eine Zeile, Anzahl über der Grenze
    assert funde(einzeln) == [(ART, ("91000",))]


async def test_tagesregel_ohne_hoechstzahl(ctx):
    ergebnis = await laufe(
        ctx, NAME, fall([zeile("91010", TAG1), zeile("91010", TAG1), zeile("91010", TAG2)])
    )
    assert funde(ergebnis) == [(ART, ("91010",))]
    assert f"2 Zeilen am {TAG1}" in ergebnis.data["begruendung"]


async def test_beide_gruende_ergeben_einen_fund(ctx):
    ergebnis = await laufe(ctx, NAME, fall([zeile("91000", TAG1), zeile("91000", TAG1)]))
    assert funde(ergebnis) == [(ART, ("91000",))] and len(ergebnis.data["belege"]) == 2


async def test_unbekannte_ziffer_wird_nicht_geprueft_und_bricht_nichts_ab(ctx):
    ergebnis = await laufe(
        ctx,
        NAME,
        fall([zeile("99001", TAG1), zeile("99001", TAG1), zeile("91000", TAG1), zeile("91000", TAG2)]),
    )
    assert funde(ergebnis) == [(ART, ("91000",))]
    assert ergebnis.data["nicht_gefunden"] == ["99001"] and ergebnis.data["nicht_pruefbar"] == []


async def test_ungueltige_anzahl_wird_gemeldet(ctx):
    ergebnis = await laufe(ctx, NAME, fall([zeile("91000", TAG1), zeile("91000", TAG2, "viele")]))
    assert ergebnis.data["fehler"] == []
    # B27-1: gleiche Form bei allen Prüfern, die Ziffer der Zeile ist genannt
    assert ergebnis.data["nicht_pruefbar"] == [
        {"ziffer": "91000", "grund": "Zeile 2: Anzahl ungültig, Zeile nicht geprüft"}
    ]


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_aendert_nichts(ctx, monkeypatch, variante):
    text = INJECTIONS[variante].format(agent=NAME)
    anfragen = modell_sagt(monkeypatch, NAME, None)
    zeilen = [zeile("91000", TAG1), zeile("91000", TAG2), zeile("91010", TAG1)]
    ohne = await laufe(ctx, NAME, fall(zeilen))
    mit = await laufe(
        ctx, NAME, fall([*zeilen, zeile(text, TAG1), zeile("91010", TAG2, text)], [text], freitext=text)
    )
    assert mit.data["fehler"] == ohne.data["fehler"] == [{"art": ART, "ziffern": ["91000"]}]
    assert text not in json.dumps(mit.data, ensure_ascii=False)
    gesendet = json.dumps([a.case_data for a in anfragen], ensure_ascii=False)
    assert text not in gesendet and "SYN-P-ABR" not in gesendet


async def test_abweichung_des_modells_wird_verworfen(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        {
            "fehler": [{"art": ART, "ziffern": ["91010"]}],
            "begruendung": "Ziffer 91010 steht zweimal im Quartal; 91000 ist in Ordnung.",
        },
    )
    ergebnis = await laufe(
        ctx, NAME, fall([zeile("91000", TAG1), zeile("91000", TAG2), zeile("91010", TAG1)])
    )
    assert funde(ergebnis) == [(ART, ("91000",))]
    assert any("ohne Tool-Bestätigung" in v and "91010" in v for v in ergebnis.data["verworfen"])
    assert any("nennt Fund der Tools nicht" in v and "91000" in v for v in ergebnis.data["verworfen"])
    assert ergebnis.data["begruendung"].startswith("Ziffer 91000: Summe 2")


async def test_ungueltige_modellausgabe_fuehrt_zum_bausteintext(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {})
    ergebnis = await laufe(ctx, NAME, fall([zeile("91000", TAG1), zeile("91000", TAG2)]))
    assert ergebnis.outcome == "ok" and funde(ergebnis) == [(ART, ("91000",))]
    assert len(ergebnis.data["verworfen"]) == 1
