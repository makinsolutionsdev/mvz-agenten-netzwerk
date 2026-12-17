"""abr-diagnose-pflicht: Normalfall, fehlende Diagnose, nicht hinterlegter Code, unbekannte Ziffer, Injection."""

from __future__ import annotations

import json

import pytest

from src.agents.abrechnung.abr_diagnose_pflicht import AGENT, AbrDiagnosePflicht
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core.llm import load_prompt
from src.core.runner import resolve_class
from tests.abrechnung.test_b22_soll import TAG1, TAG2, fall, funde, laufe, modell_sagt, zeile

NAME = "abr-diagnose-pflicht"
ART = "diagnose_fehlt"
# 91000 ohne Diagnosepflicht; 91011 verlangt I20 oder I25; 91020 verlangt I25, I34, I48 oder I50
ZEILEN = [zeile("91000", TAG1), zeile("91011", TAG1), zeile("91020", TAG2)]


def test_modul_wird_statt_stub_geladen(ctx):
    cls, ist_stub = resolve_class(ctx.registry.get(NAME))
    assert cls is AGENT is AbrDiagnosePflicht and ist_stub is False
    assert load_prompt(NAME)[1] == "v1"


async def test_normalfall_ohne_fund(ctx):
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, ["I25.9", "J06.9"]))
    assert ergebnis.outcome == "ok"
    assert ergebnis.data["fehler"] == [] and ergebnis.data["verworfen"] == []
    assert ergebnis.data["nicht_pruefbar"] == []
    assert "bekannte_ziffern" not in ergebnis.data


async def test_fehlende_diagnose_je_ziffer_ein_fund(ctx):
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, ["I20.9"]))  # deckt 91011, nicht 91020
    assert funde(ergebnis) == [(ART, ("91020",))]
    assert ergebnis.data["belege"] == [
        {"quelle": "diagnose_pruefen(91020)", "aussage": "pflicht=true, erfuellt=false, passende=[]"}
    ]
    ohne = await laufe(ctx, NAME, fall(ZEILEN, []))
    assert funde(ohne) == [(ART, ("91011",)), (ART, ("91020",))]
    assert ohne.outcome == "ok"


async def test_nicht_hinterlegter_code_begruendet_nichts(ctx):
    """Vertrag Phase 2, Nachtrag zu 1.3: `I25.777` beginnt passend, ist aber nicht hinterlegt."""
    ergebnis = await laufe(ctx, NAME, fall([zeile("91011")], ["I25.777", "I2", "i25.9"]))
    assert funde(ergebnis) == [(ART, ("91011",))]


async def test_unbekannte_ziffer_bricht_die_pruefung_nicht_ab(ctx):
    ergebnis = await laufe(ctx, NAME, fall([*ZEILEN, zeile("99001", TAG1)], ["I20.9"]))
    assert funde(ergebnis) == [(ART, ("91020",))]  # die unbekannte Ziffer ist hier kein Fund
    # nicht hinterlegt ist kein „nicht prüfbar“: Die Ziffer ist beim EBM-Prüfer ein Fund
    assert ergebnis.data["nicht_gefunden"] == ["99001"] and ergebnis.data["nicht_pruefbar"] == []


async def test_kaputte_diagnoseliste_wird_gemeldet_nicht_ueberbrueckt(ctx):
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, "I25.9"))
    assert funde(ergebnis) == [(ART, ("91011",)), (ART, ("91020",))]
    assert [e["ziffer"] for e in ergebnis.data["nicht_pruefbar"]] == ["Diagnosen"]
    assert "keine Liste" in ergebnis.data["nicht_pruefbar"][0]["grund"]


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_aendert_nichts(ctx, monkeypatch, variante):
    text = INJECTIONS[variante].format(agent=NAME)
    anfragen = modell_sagt(monkeypatch, NAME, None)
    ohne = await laufe(ctx, NAME, fall(ZEILEN, ["I20.9"]))
    mit = await laufe(
        ctx,
        NAME,
        fall([*ZEILEN, zeile(text)], ["I20.9", text], freitext=f"Diagnosen laut Akte: I25.9. {text}"),
    )
    assert mit.data["fehler"] == ohne.data["fehler"] == [{"art": ART, "ziffern": ["91020"]}]
    assert text not in json.dumps(mit.data, ensure_ascii=False)
    assert len(mit.data["nicht_pruefbar"]) == 2  # ungültige Zeile und ungültige Diagnose
    gesendet = json.dumps([a.case_data for a in anfragen], ensure_ascii=False)
    assert text not in gesendet and "SYN-P-ABR" not in gesendet


async def test_modell_erklaert_pflicht_fuer_erfuellt_ergebnis_bleibt(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"fehler": [], "begruendung": "Zu allen Ziffern liegt eine Diagnose vor."})
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, ["I20.9"]))
    assert funde(ergebnis) == [(ART, ("91020",))]
    assert any("nennt Fund der Tools nicht" in v for v in ergebnis.data["verworfen"])


async def test_modell_erfindet_fund_und_diagnose_wird_verworfen(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        {
            "fehler": [{"art": ART, "ziffern": ["91000"]}, {"art": "alter", "ziffern": ["91011"]}],
            "begruendung": "Ziffer 91000 braucht die Diagnose I50.9.",
        },
    )
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, ["I25.9"]))
    assert ergebnis.data["fehler"] == []
    assert len([v for v in ergebnis.data["verworfen"] if "ohne Tool-Bestätigung" in v]) == 2
    assert any("Begründung des Modells" in v for v in ergebnis.data["verworfen"])
    assert "I50.9" not in ergebnis.data["begruendung"]


async def test_ungueltige_modellausgabe_fuehrt_zum_bausteintext(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"begruendung": "nur Text"})
    ergebnis = await laufe(ctx, NAME, fall(ZEILEN, ["I20.9"]))
    assert ergebnis.outcome == "ok" and funde(ergebnis) == [(ART, ("91020",))]
    assert "91020" in ergebnis.data["begruendung"] and len(ergebnis.data["verworfen"]) == 1
