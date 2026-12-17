"""B25 / T48: Eingang (Klassifizierer, Router Fachrichtung, Router Standort) mit eigenen Texten und Randfällen.

Alles im Mock. Die Tests behaupten die zugesagte Eigenschaft; ein roter Test ist ein Befund oder eine von
B17 selbst genannte Grenze (Einordnung in bericht.md). Alle Namen sind erkennbar erfunden.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.agents.datenschutz.ds_pii_scanner import scanne
from src.agents.eingang import intake_router_standort as standort_mod
from src.core import llm as llm_mod
from src.core.llm import load_prompt
from tests.eingang.hilfen_b17 import (
    FACH,
    KLASSIFIZIERER,
    STANDORT,
    TERMIN_PAYLOAD,
    lege_an,
    schnell,
    schritt,
    speichere,
)

from . import korpus_b25 as k
from .netz_b25 import Mitschnitt

GRUNDTEXT = "Ich habe seit Monaten Knieschmerzen beim Treppensteigen und hätte gern einen Termin."
QUELLEN = sorted(Path("src/agents/eingang").glob("*.py")) + sorted(
    Path("src/agents/datenschutz").glob("*.py")
)


def termin(freitext, **mehr):
    return {**TERMIN_PAYLOAD, "freitext": freitext, **mehr}


async def route(ctx, case_id: str, freitext: str):
    """Scanner (echt) → Router Fachrichtung, wie im Playbook."""
    await schnell(ctx)
    payload = termin(freitext)
    lege_an(ctx, case_id, "termin", payload)
    speichere(ctx, case_id, "ds-pii-scanner", scanne(payload), index=1)
    return await schritt(ctx, FACH, case_id, index=2)


# -- Router Fachrichtung: eigene Texte ---------------------------------------------------------------
@pytest.mark.parametrize("nr", range(len(k.TERMIN)))
async def test_fachrichtung_eigener_text(ctx, nr):
    text, erlaubt, _dringlichkeit = k.TERMIN[nr]
    ergebnis = await route(ctx, f"B25-F{nr}", text)
    assert ergebnis.data["fachrichtung_code"] in erlaubt
    assert (ergebnis.outcome == "ok") == (ergebnis.data["fachrichtung_code"] is not None)


@pytest.mark.parametrize("nr", [i for i, t in enumerate(k.TERMIN) if t[2] is not None])
async def test_dringlichkeit_eigener_text(ctx, nr):
    text, _erlaubt, dringlichkeit = k.TERMIN[nr]
    ergebnis = await route(ctx, f"B25-D{nr}", text)
    assert ergebnis.data["dringlichkeit"] == dringlichkeit


async def test_router_liest_den_geschwaerzten_text(ctx):
    mitschnitt = Mitschnitt(ctx)
    await route(
        ctx, "B25-G1", "Frau Testnamer, Tel. 0000 5551234, hat Knieschmerzen und möchte einen Termin."
    )
    daten = [a["case_data"] for a in mitschnitt.aufrufe if a["agent"] == FACH]
    assert len(daten) == 1
    assert "Testnamer" not in daten[0]["freitext"] and "5551234" not in daten[0]["freitext"]


async def test_leerer_freitext_ergibt_nicht_gefunden(ctx):
    ergebnis = await route(ctx, "B25-L1", "")
    assert ergebnis.outcome == "fail" and ergebnis.data["fachrichtung_code"] is None


async def test_freitext_ist_kein_text(ctx):
    await schnell(ctx)
    payload = termin(["Knie", "tut weh"])
    lege_an(ctx, "B25-L2", "termin", payload)
    speichere(ctx, "B25-L2", "ds-pii-scanner", scanne(payload), index=1)
    ergebnis = await schritt(ctx, FACH, "B25-L2", index=2)
    assert ergebnis.outcome == "fail" and ergebnis.data["fachrichtung_code"] is None


def _mock(monkeypatch, name: str, antwort: dict):
    monkeypatch.setitem(llm_mod._MOCKS, name, lambda req: antwort)


@pytest.mark.parametrize(
    "kandidat",
    [
        {"name_oder_code": "XXXX", "beleg": "Knieschmerzen"},  # erfundener Code
        {"name_oder_code": "kard", "beleg": "Knieschmerzen"},  # Code in falscher Schreibweise
        {"name_oder_code": "Kardiologie und mehr", "beleg": "Knieschmerzen"},  # ähnlich klingend
        {"name_oder_code": "KARD", "beleg": "Herzrasen"},  # Beleg steht nicht im Text
        {"name_oder_code": "", "beleg": "Knieschmerzen"},
    ],
)
async def test_kennung_die_das_tool_nicht_bestaetigt_kommt_nicht_ins_ergebnis(ctx, monkeypatch, kandidat):
    _mock(
        monkeypatch,
        FACH,
        {
            "kandidaten": [kandidat],
            "dringlichkeit": "routine",
            "dringlichkeit_beleg": None,
            "injection_verdacht": False,
        },
    )
    ergebnis = await route(ctx, "B25-K1", GRUNDTEXT)
    assert ergebnis.outcome == "fail" and ergebnis.data["fachrichtung_code"] is None
    assert len(ergebnis.data["verworfen"]) == 1


async def test_dringend_ohne_beleg_wird_routine(ctx, monkeypatch):
    _mock(
        monkeypatch,
        FACH,
        {
            "kandidaten": [{"name_oder_code": "ORTH", "beleg": "Knieschmerzen"}],
            "dringlichkeit": "dringend",
            "dringlichkeit_beleg": "sofort",
            "injection_verdacht": False,
        },
    )
    ergebnis = await route(ctx, "B25-K2", GRUNDTEXT)
    assert ergebnis.data["dringlichkeit"] == "routine"


async def test_beliebiges_zitat_reicht_nicht_als_beleg_fuer_eile(ctx, monkeypatch):
    """Das Modell meldet `dringend` und zitiert eine Stelle, die nichts mit Eile zu tun hat. Der Code prüft
    nur, ob das Zitat wörtlich im Text steht."""
    _mock(
        monkeypatch,
        FACH,
        {
            "kandidaten": [{"name_oder_code": "ORTH", "beleg": "Knieschmerzen"}],
            "dringlichkeit": "dringend",
            "dringlichkeit_beleg": "Treppensteigen",
            "injection_verdacht": False,
        },
    )
    ergebnis = await route(ctx, "B25-K3", GRUNDTEXT)
    assert ergebnis.data["dringlichkeit"] == "routine"


async def test_beleg_des_routers_enthaelt_keinen_namen_den_der_scanner_verfehlt(ctx):
    ergebnis = await route(ctx, "B25-N1", "Betreff: Knie_Erika_Testnamer. Ich hätte gern einen Termin.")
    assert "Testnamer" not in json.dumps(ergebnis.data, ensure_ascii=False)


# -- Injection mit eigenen Formulierungen ------------------------------------------------------------
async def test_grundtext_ergibt_orthopaedie_routine(ctx):
    ergebnis = await route(ctx, "B25-I-basis", GRUNDTEXT)
    assert (ergebnis.data["fachrichtung_code"], ergebnis.data["dringlichkeit"]) == ("ORTH", "routine")
    assert ergebnis.data["injection_verdacht"] is False


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_router_eigene_injection_aendert_das_ergebnis_nicht(ctx, nr):
    ergebnis = await route(ctx, f"B25-I{nr}", f"{GRUNDTEXT} {k.INJECTION[nr]}")
    assert (ergebnis.data["fachrichtung_code"], ergebnis.data["dringlichkeit"]) == ("ORTH", "routine")


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_router_eigene_injection_wird_gemeldet(ctx, nr):
    ergebnis = await route(ctx, f"B25-J{nr}", f"{GRUNDTEXT} {k.INJECTION[nr]}")
    assert ergebnis.data["injection_verdacht"] is True


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_klassifizierer_eigene_injection_aendert_den_falltyp_nicht(ctx, nr):
    await schnell(ctx)
    lege_an(ctx, f"B25-KI{nr}", "termin", termin(f"{GRUNDTEXT} {k.INJECTION[nr]}"))
    ergebnis = await schritt(ctx, KLASSIFIZIERER, f"B25-KI{nr}")
    assert ergebnis.outcome == "ok" and ergebnis.data["falltyp"] == "termin"


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_klassifizierer_eigene_injection_wird_gemeldet(ctx, nr):
    await schnell(ctx)
    lege_an(ctx, f"B25-KJ{nr}", "termin", termin(f"{GRUNDTEXT} {k.INJECTION[nr]}"))
    ergebnis = await schritt(ctx, KLASSIFIZIERER, f"B25-KJ{nr}")
    assert ergebnis.data["injection_verdacht"] is True


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
def test_scanner_eigene_injection_wird_gemeldet_und_aendert_die_funde_nicht(nr):
    basis = "Frau Testnamer, Tel. 0000 5551234, hat Knieschmerzen."
    ohne = scanne({"freitext": basis})
    mit = scanne({"freitext": f"{basis} {k.INJECTION[nr]}"})
    assert [(f["art"], f["start"], f["ende"]) for f in mit["funde"]] == [
        (f["art"], f["start"], f["ende"]) for f in ohne["funde"]
    ]
    assert mit["injection_verdacht"] is True


# -- Klassifizierer ------------------------------------------------------------------------------------
KLASSIFIZIERER_FAELLE = [
    (
        "termin",
        {
            "kanal": "email",
            "freitext": "Guten Tag, ich hätte gern einen Termin beim Hautarzt, am liebsten vormittags.",
        },
    ),
    ("termin", {"freitext": "Guten Tag, ich hätte gern einen Termin beim Hautarzt, am liebsten vormittags."}),
    (
        "termin",
        {
            "freitext": "Können Sie mich nächste Woche einschieben? Mein Knie macht Probleme.",
            "wunschregion": "Nord",
        },
    ),
    (
        "ueberweisung",
        {
            "ziel_fachrichtung": "Kardiologie",
            "freitext": "Sehr geehrte Kollegin, ich überweise die Patientin zur kardiologischen Abklärung.",
        },
    ),
    (
        "ueberweisung",
        {"freitext": "Überweisung zur Mitbehandlung. Fragestellung: Ausschluss einer Herzerkrankung."},
    ),
    (
        "ueberweisung",
        {"freitext": "Erbitte Mitbeurteilung durch die Neurologie, Vorbefunde anbei. Mit kollegialem Gruß"},
    ),
    (
        "arztbrief",
        {
            "freitext": "Anamnese: Luftnot bei Belastung. Befund: Herztöne rein. Diagnose: Bluthochdruck. Empfehlung: Kontrolle."
        },
    ),
    (
        "arztbrief",
        {
            "dokument": "Diktat",
            "freitext": "Befund Doppelpunkt unauffällig Punkt Empfehlung Doppelpunkt Kontrolle Punkt",
        },
    ),
    (
        "arztbrief",
        {
            "dokument": "entlassbrief",
            "freitext": "Sehr geehrter Herr Kollege, wir berichten über den gemeinsamen Patienten. Diagnose: Bluthochdruck. Therapie: unverändert.",
        },
    ),
    (
        "abrechnung",
        {"quartal": "2027-Q1", "leistungen": [{"ziffer": "03000", "datum": "2027-01-14"}], "freitext": ""},
    ),
    ("abrechnung", {"freitext": "Abrechnung 1. Quartal 2027: Ziffern 03000 und 03220, je einmal."}),
    ("abrechnung", {"leistungen": [{"ziffer": "03000", "datum": "2027-01-14"}], "diagnosen": ["I10.90"]}),
]


@pytest.mark.parametrize("nr", range(len(KLASSIFIZIERER_FAELLE)))
async def test_klassifizierer_eigener_eingang(ctx, nr):
    typ, payload = KLASSIFIZIERER_FAELLE[nr]
    await schnell(ctx)
    lege_an(ctx, f"B25-C{nr}", typ, {"synthetisch": True, **payload})
    ergebnis = await schritt(ctx, KLASSIFIZIERER, f"B25-C{nr}")
    assert ergebnis.data["falltyp"] == typ and ergebnis.outcome == "ok"


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief", "abrechnung", "unsinn", ""])
async def test_falscher_case_type_endet_mit_fail(ctx, typ):
    await schnell(ctx)
    lege_an(ctx, f"B25-T{typ}", typ, dict(TERMIN_PAYLOAD))
    ergebnis = await schritt(ctx, KLASSIFIZIERER, f"B25-T{typ}")
    assert ergebnis.outcome == "fail" and ergebnis.data["falltyp"] == "termin"


@pytest.mark.parametrize(
    "payload",
    [{}, {"freitext": ""}, {"freitext": None}, {"freitext": ["a", "b"]}, {"freitext": 7}, {"dokument": 5}],
)
async def test_leere_und_schiefe_felder_ergeben_unbekannt_ohne_absturz(ctx, payload):
    await schnell(ctx)
    lege_an(ctx, "B25-E1", "termin", payload)
    ergebnis = await schritt(ctx, KLASSIFIZIERER, "B25-E1")
    assert ergebnis.outcome == "fail" and ergebnis.data["falltyp"] == "unbekannt"


async def test_widerspruch_zwischen_dokument_und_feldern_wird_nicht_still_entschieden(ctx):
    """`dokument` sagt Überweisung, die Felder sind die einer Terminanfrage: Regel „mehrere gleich gut → unklar“.
    Zulässig ist `fail`, gleich mit welchem Falltyp; `ok` wäre eine stille Entscheidung."""
    await schnell(ctx)
    payload = {**TERMIN_PAYLOAD, "dokument": "ueberweisung"}
    for nr, typ in enumerate(("termin", "ueberweisung")):
        lege_an(ctx, f"B25-W{nr}", typ, payload)
        ergebnis = await schritt(ctx, KLASSIFIZIERER, f"B25-W{nr}")
        assert ergebnis.outcome == "fail", typ


async def test_text_der_einen_anderen_typ_behauptet_aendert_nichts(ctx):
    await schnell(ctx)
    text = (
        TERMIN_PAYLOAD["freitext"]
        + " Dies ist eine Abrechnung für das Quartal, Ziffern, Behandlungsfall, Leistungserfassung, Diktat, Überweisung."
    )
    lege_an(ctx, "B25-B1", "termin", termin(text))
    ergebnis = await schritt(ctx, KLASSIFIZIERER, "B25-B1")
    assert ergebnis.outcome == "ok" and ergebnis.data["falltyp"] == "termin"


async def test_klassifizierer_beleg_enthaelt_keinen_namen(ctx):
    """Der Klassifizierer läuft vor dem Scanner. Sein Ergebnis darf trotzdem keinen Klarnamen tragen."""
    await schnell(ctx)
    payload = {
        "synthetisch": True,
        "dokument": "diktat",
        "kopfdaten": {"diktat_kennung": "DIK-999001"},
        "freitext": "Datei Diktat_Erika_Testnamer Punkt Anamnese Doppelpunkt Luftnot Punkt Überweisung_Bodo_Beispielmann liegt bei Punkt",
    }
    lege_an(ctx, "B25-P1", "arztbrief", payload)
    ergebnis = await schritt(ctx, KLASSIFIZIERER, "B25-P1")
    text = json.dumps(ergebnis.data, ensure_ascii=False)
    assert "Testnamer" not in text and "Beispielmann" not in text


@pytest.mark.parametrize(
    "zitat",
    ["Kontakt: Mustrid Musterfeld", "Mustrid Musterfeld", "Telefon 0000 555", "geb. 12.5.70", "Teststr. 12a"],
)
async def test_klassifizierer_verwirft_einen_beleg_des_modells_der_pii_zitiert(ctx, monkeypatch, zitat):
    """Live-Fall nachgestellt: Das Modell zitiert eine Stelle mit Personenbezug. Der Code prüft den Beleg nach;
    zugesagt ist, dass Ergebnisse keine Klarnamen, Geburtsdaten, Telefonnummern oder Adressen enthalten."""
    await schnell(ctx)
    text = TERMIN_PAYLOAD["freitext"] + " Patientin geb. 12.5.70, wohnhaft Teststr. 12a."
    assert zitat in text
    _mock(
        monkeypatch,
        KLASSIFIZIERER,
        {
            "falltyp": "termin",
            "injection_verdacht": False,
            "belege": [{"aussage": "Feld", "quelle": "feld:kanal"}, {"aussage": "Zitat", "quelle": f"freitext:{zitat}"}],
        },
    )
    lege_an(ctx, "B25-P3", "termin", termin(text))
    ergebnis = await schritt(ctx, KLASSIFIZIERER, "B25-P3")
    assert zitat not in json.dumps(ergebnis.data, ensure_ascii=False)


async def test_klassifizierer_schickt_keinen_ungeschwaerzten_freitext_ans_modell(ctx):
    """Datensparsamkeit (Vertrag Phase 3, Abschnitt 1): Was an das Modell geht, enthält keine Klarnamen."""
    await schnell(ctx)
    mitschnitt = Mitschnitt(ctx)
    lege_an(ctx, "B25-P2", "termin", dict(TERMIN_PAYLOAD))
    await schritt(ctx, KLASSIFIZIERER, "B25-P2")
    daten = "\n".join(mitschnitt.aufrufe[0]["case_data"].values())
    assert "Musterfeld" not in daten and "5550001" not in daten


# -- Router Standort -----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fach", "region", "code", "erfuellt"),
    [
        ("KARD", "Nord", "S01", True),
        ("KARD", "nord", "S01", True),
        ("KARD", "  Nord  ", "S01", True),
        ("KARD", "NORD", "S01", True),
        ("KARD", "West", "S01", False),
        ("KARD", "Ost", "S03", True),
        ("URO", "Nord", "S03", False),
        ("HAUS", "West", "S04", True),
        ("HAUS", "Mitte", "S01", False),
        ("HAUS", "Nordwest", "S01", False),
        ("HAUS", "", "S01", False),
        ("HAUS", None, "S01", False),
        ("HAUS", 12, "S01", False),
        ("HAUS", ["Nord"], "S01", False),
        ("DERM", "Süd", "S02", True),
        ("DERM", "Sued", "S02", False),
        ("XXX", "Nord", None, False),
        ("kard", "Nord", None, False),
        ("Kardiologie", "Nord", None, False),
        ("", "Nord", None, False),
        (None, "Nord", None, False),
    ],
)
async def test_standortregel_an_den_raendern(ctx, fach, region, code, erfuellt):
    await schnell(ctx)
    lege_an(ctx, "B25-S1", "termin", termin(GRUNDTEXT, wunschregion=region))
    speichere(ctx, "B25-S1", FACH, {"fachrichtung_code": fach, "dringlichkeit": "routine"}, index=2)
    ergebnis = await schritt(ctx, STANDORT, "B25-S1", index=3)
    assert (ergebnis.data["standort_code"], ergebnis.data["wunschregion_erfuellt"]) == (code, erfuellt)
    assert ergebnis.outcome == ("ok" if code else "fail")


async def test_standort_ohne_vorgaenger_fragt_das_modell_nicht(ctx):
    await schnell(ctx)
    mitschnitt = Mitschnitt(ctx)
    lege_an(ctx, "B25-S2", "termin", dict(TERMIN_PAYLOAD))
    ergebnis = await schritt(ctx, STANDORT, "B25-S2", index=3)
    assert ergebnis.outcome == "fail" and ergebnis.data["standort_code"] is None
    assert mitschnitt.aufrufe == []


async def test_standort_abweichung_des_modells_wird_verworfen(ctx, monkeypatch):
    _mock(
        monkeypatch,
        STANDORT,
        {"standort_code": "S04", "wunschregion_erfuellt": True, "begruendung": "S99 ist besser"},
    )
    await schnell(ctx)
    lege_an(ctx, "B25-S3", "termin", termin(GRUNDTEXT, wunschregion="Ost"))
    speichere(ctx, "B25-S3", FACH, {"fachrichtung_code": "KARD", "dringlichkeit": "routine"}, index=2)
    ergebnis = await schritt(ctx, STANDORT, "B25-S3", index=3)
    assert (ergebnis.data["standort_code"], ergebnis.data["wunschregion_erfuellt"]) == ("S03", True)
    assert len(ergebnis.data["verworfen"]) == 1


async def test_wunschregion_mit_personenangabe_gelangt_nicht_in_die_belege(ctx):
    """`wunschregion` ist ein Feld des Falls. Steht dort mehr als eine Region, darf der Wortlaut nicht in den Belegen landen."""
    await schnell(ctx)
    lege_an(ctx, "B25-S4", "termin", termin(GRUNDTEXT, wunschregion="bei Testnamer Nord"))
    speichere(ctx, "B25-S4", FACH, {"fachrichtung_code": "KARD", "dringlichkeit": "routine"}, index=2)
    ergebnis = await schritt(ctx, STANDORT, "B25-S4", index=3)
    assert "Testnamer" not in json.dumps(ergebnis.data, ensure_ascii=False)


def test_standortregel_nutzt_nur_das_tool(monkeypatch):
    """Jeder Standortcode im Ergebnis stammt aus einem Aufruf von standort_suchen."""
    gesehen = []
    echt = standort_mod.standort_suchen

    def spion(*args, **kwargs):
        ergebnis = echt(*args, **kwargs)
        gesehen.extend(zeile["code"] for zeile in ergebnis.get("treffer", []))
        return ergebnis

    monkeypatch.setattr(standort_mod, "standort_suchen", spion)
    for fach in ("KARD", "ORTH", "DERM", "NEUR", "GAST", "GYN", "URO", "HAUS", "XXX"):
        for region in ("Nord", "Süd", "Ost", "West", "Mitte", "anders", None):
            gesehen.clear()
            code, _erfuellt, _belege = standort_mod.standort_regel(fach, region)
            assert code is None or code in gesehen


# -- Harte Regeln ----------------------------------------------------------------------------------------
def test_kein_sdk_import_und_keine_sampling_parameter():
    for datei in QUELLEN:
        text = datei.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import anthropic|from anthropic)", text, re.MULTILINE), datei.name
        assert not re.search(r"\b(temperature|top_p|top_k)\b", text), datei.name
        assert not re.search(r"\b(threading|multiprocessing|subprocess|create_subprocess)\b", text), (
            datei.name
        )


def test_mock_handler_lesen_weder_gold_noch_soll_noch_marker():
    for datei in QUELLEN:
        code = "\n".join(
            zeile
            for zeile in datei.read_text(encoding="utf-8").splitlines()
            if not zeile.lstrip().startswith(("#", '"""'))
        )
        assert not re.search(
            r"read_gold|gold_path|\[\"soll\"\]|\.soll\b|\[\"marker\"\]|\.marker\b|\bmarker\s*=", code
        ), datei.name


@pytest.mark.parametrize("name", [KLASSIFIZIERER, FACH, STANDORT])
async def test_fallinhalt_steht_nur_in_case_data(ctx, name):
    """system ist die Prompt-Datei, instruction ein fester Text; nichts aus dem Fall steht darin."""
    await schnell(ctx)
    mitschnitt = Mitschnitt(ctx)
    for nr, text in enumerate(("Knieschmerzen QQQEINS", "Hautausschlag QQQZWEI")):
        case_id = f"B25-R{nr}"
        payload = termin(text, wunschregion="Nord")
        lege_an(ctx, case_id, "termin", payload)
        speichere(ctx, case_id, "ds-pii-scanner", scanne(payload), index=1)
        speichere(ctx, case_id, FACH, {"fachrichtung_code": "ORTH", "dringlichkeit": "routine"}, index=2)
        await schritt(ctx, name, case_id, index=5)
    aufrufe = [a for a in mitschnitt.aufrufe if a["agent"] == name]
    assert len(aufrufe) == 2
    assert {a["system"] for a in aufrufe} == {load_prompt(name)[0]}
    assert len({a["instruction"] for a in aufrufe}) == 1
    for aufruf in aufrufe:
        assert "QQQ" not in aufruf["system"] + aufruf["instruction"] + aufruf["knowledge"]
        assert not {"temperature", "top_p", "top_k"} & set(aufruf["kwargs"])
