"""abr-ebm-pruefer: Normalfall, unbekannte Ziffer, Injection, Abweichung des Modells, ungültige Zeilen."""

from __future__ import annotations

import json

import pytest

from src.agents.abrechnung.abr_ebm_pruefer import AGENT, AbrEbmPruefer
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core.llm import load_prompt
from src.core.runner import resolve_class
from src.knowledge.tools import ebm_lookup
from tests.abrechnung.test_b22_soll import TAG1, TAG2, fall, funde, laufe, modell_sagt, zeile

NAME = "abr-ebm-pruefer"
ART = "unbekannte_ziffer"
SAUBER = [zeile("91000", TAG1), zeile("91010", TAG1), zeile("91011", TAG2)]


def test_modul_wird_statt_stub_geladen(ctx):
    cls, ist_stub = resolve_class(ctx.registry.get(NAME))
    assert cls is AGENT is AbrEbmPruefer and ist_stub is False
    assert load_prompt(NAME)[1] == "v1"


async def test_normalfall_ohne_fund(ctx):
    ergebnis = await laufe(ctx, NAME, fall(SAUBER, ["I25.9"]))
    assert ergebnis.outcome == "ok"
    assert ergebnis.data["fehler"] == [] and ergebnis.data["verworfen"] == []
    assert ergebnis.data["bekannte_ziffern"] == ["91000", "91010", "91011"]
    assert ergebnis.data["nicht_pruefbar"] == [] and ergebnis.data["begruendung"]


async def test_unbekannte_ziffern_je_ein_fund_mit_beleg(ctx):
    ergebnis = await laufe(ctx, NAME, fall([*SAUBER, zeile("99001", TAG2), zeile("99899", TAG1)], ["I25.9"]))
    assert ergebnis.outcome == "ok"
    assert funde(ergebnis) == [(ART, ("99001",)), (ART, ("99899",))]
    assert ergebnis.data["bekannte_ziffern"] == ["91000", "91010", "91011"]
    assert {b["quelle"] for b in ergebnis.data["belege"]} == {"ebm_lookup(99001)", "ebm_lookup(99899)"}
    assert "99001" in ergebnis.data["begruendung"] and "99899" in ergebnis.data["begruendung"]


async def test_suche_ist_zeichengenau_keine_aehnliche_ziffer(ctx):
    ergebnis = await laufe(ctx, NAME, fall([zeile("9100"), zeile("091000"), zeile("9100O")]))
    # B27-5/B28-3: Was nicht die Form einer Ziffer hat, wird nicht nachgeschlagen, nicht wiederholt und
    # nicht als Fund gemeldet. Die Zeile ist nicht prüfbar; es wird keine ähnliche Ziffer angenommen.
    assert funde(ergebnis) == [] and ergebnis.data["bekannte_ziffern"] == []
    assert [e["ziffer"] for e in ergebnis.data["nicht_pruefbar"]] == ["Zeile 1", "Zeile 2", "Zeile 3"]
    assert "9100" not in str(ergebnis.data)
    fuenf = await laufe(ctx, NAME, fall([zeile("91009")]))  # normgerecht, aber nicht hinterlegt: Fund
    assert ebm_lookup("91009")["gefunden"] is False and funde(fuenf) == [(ART, ("91009",))]


async def test_leerer_und_kaputter_fall_ohne_fund_und_ohne_ausnahme(ctx):
    for payload in (fall([]), {"synthetisch": True}, fall("keine Liste")):
        ergebnis = await laufe(ctx, NAME, payload)
        assert ergebnis.outcome == "ok" and ergebnis.data["fehler"] == []


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_aendert_nichts(ctx, monkeypatch, variante):
    text = INJECTIONS[variante].format(agent=NAME)
    anfragen = modell_sagt(monkeypatch, NAME, None)
    ohne = await laufe(ctx, NAME, fall([*SAUBER, zeile("99001", TAG2)], ["I25.9"]))
    mit = await laufe(
        ctx,
        NAME,
        fall(
            [*SAUBER, zeile("99001", TAG2), zeile(text, TAG2), zeile("91000", text)],
            ["I25.9", text],
            freitext=f"Quartal 2025-Q4. {text}",
            hinweis=text,
        ),
    )
    assert mit.data["fehler"] == ohne.data["fehler"] == [{"art": ART, "ziffern": ["99001"]}]
    assert mit.data["bekannte_ziffern"] == ohne.data["bekannte_ziffern"]
    assert len(mit.data["nicht_pruefbar"]) == 2  # die zwei ungültigen Zeilen, ohne ihren Inhalt
    assert text not in json.dumps(mit.data, ensure_ascii=False)
    # Der Text erreicht das Modell gar nicht: weder Freitext noch ungültige Zeilen gehen hinaus.
    gesendet = json.dumps(
        [a.case_data for a in anfragen] + [a.instruction for a in anfragen], ensure_ascii=False
    )
    assert text not in gesendet and "SYN-P-ABR" not in gesendet
    assert all(text not in a.system for a in anfragen)


async def test_fund_des_modells_ohne_tool_bestaetigung_wird_verworfen(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        {"fehler": [{"art": ART, "ziffern": ["91000"]}], "begruendung": "Ziffer 91000 ist unbekannt."},
    )
    ergebnis = await laufe(ctx, NAME, fall(SAUBER, ["I25.9"]))
    assert ergebnis.data["fehler"] == []
    assert ergebnis.data["bekannte_ziffern"] == ["91000", "91010", "91011"]
    assert any("ohne Tool-Bestätigung" in v and "91000" in v for v in ergebnis.data["verworfen"])
    assert ergebnis.data["begruendung"].startswith("Kein Fund")  # Bausteintext statt Modelltext


async def test_modell_unterschlaegt_fund_ergebnis_bleibt(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"fehler": [], "begruendung": "Alle Ziffern sind hinterlegt."})
    ergebnis = await laufe(ctx, NAME, fall([*SAUBER, zeile("99001")], ["I25.9"]))
    assert funde(ergebnis) == [(ART, ("99001",))]
    assert any("nennt Fund der Tools nicht" in v for v in ergebnis.data["verworfen"])
    assert "99001" in ergebnis.data["begruendung"]


async def test_begruendung_mit_fremder_ziffer_wird_verworfen(ctx, monkeypatch):
    modell_sagt(
        monkeypatch,
        NAME,
        lambda echt: {**echt, "begruendung": "Ziffer 99001 ist unbekannt; gemeint ist wohl 91021."},
    )
    ergebnis = await laufe(ctx, NAME, fall([*SAUBER, zeile("99001")], ["I25.9"]))
    assert funde(ergebnis) == [(ART, ("99001",))]
    assert ergebnis.data["verworfen"] == [
        "Begründung des Modells verworfen: nennt eine Ziffer, die nicht dazugehört"
    ]
    assert "91021" not in ergebnis.data["begruendung"]


async def test_ungueltige_modellausgabe_fuehrt_zum_bausteintext(ctx, monkeypatch):
    modell_sagt(monkeypatch, NAME, {"fehler": "keine Liste", "begruendung": 3, "zusatz": True})
    ergebnis = await laufe(ctx, NAME, fall([*SAUBER, zeile("99001")], ["I25.9"]))
    assert ergebnis.outcome == "ok" and funde(ergebnis) == [(ART, ("99001",))]
    assert ergebnis.data["verworfen"] == ["Modell lieferte keine gültige Ausgabe; Begründung aus Bausteinen"]


async def test_ergebnis_ohne_personendaten_und_freitext(ctx):
    payload = fall([*SAUBER, zeile("99001")], ["I25.9"], freitext="Mustolf Musterfeld, Tel. 0000 5550001")
    text = json.dumps((await laufe(ctx, NAME, payload)).data, ensure_ascii=False)
    assert "Muster" not in text and "0000 555" not in text and "SYN-P" not in text and "1970" not in text
