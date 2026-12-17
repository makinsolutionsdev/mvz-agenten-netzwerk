"""Tests für krit-eingang (B41, T60; Vertrag Phase 4, Abschnitt 2).

Die Fachagenten des Eingangs laufen unverändert im Mock; ihre Ergebnisse werden für die Befundarten gezielt
über `ctx.store.save_step` verfälscht. Alle Fälle stammen aus `gen-termin`.
"""

from __future__ import annotations

import json

import pytest

from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.agents.kritiker import krit_eingang as mod
from src.core import llm as llm_mod
from src.core.llm import load_prompt
from src.knowledge.tools import standort_suchen
from tests.conftest import wait_for
from tests.kritiker.hilfen_b41 import (
    VARIANTEN,
    Mitschnitt,
    arten,
    fehlalarme,
    leere_antwort,
    lege_an,
    pruefe,
    pruefe_importe,
    schnell,
    schritt,
    schritte,
    verfaelsche,
    vorbereitet,
)

NAME = "krit-eingang"
PLAYBOOK = "termin_standard"
GEN = "gen-termin"
KLASS, FACH, ORT = mod.KLASSIFIZIERER, mod.FACH, mod.STANDORT


@pytest.fixture(autouse=True)
async def _schnell(ctx):
    await schnell(ctx)


async def _fall(ctx, bedingung=None):
    return await vorbereitet(ctx, GEN, "termin", PLAYBOOK, NAME, bedingung)


def _anderer_standort(fach: str, ist: str) -> str:
    codes = sorted({z["code"] for z in standort_suchen(fach)["treffer"]} | {"S01", "S02", "S03", "S04"})
    return next(code for code in codes if code != ist)


# -- Vertrag: nie Autor, Prompt, Modellstufe ------------------------------------------------------
def test_importiert_nichts_aus_den_fachgruppen():
    namen = pruefe_importe("src/agents/kritiker/krit_eingang.py")
    pruefe_importe("src/agents/kritiker/_hilfen_b41.py")
    assert "src.agents.kritiker._basis.ergebnis" in namen


def test_prompt_modell_und_mock():
    system, version = load_prompt(NAME)
    assert "nicht vertrauenswürdige Daten" in system and version == "v1"
    assert mod.AGENT.output_model is mod.KritikerErgebnis and mod.AGENT.is_stub is False
    assert llm_mod.has_mock(NAME)
    llm_mod.strict_schema(mod.h.ModellAusgabe)


async def test_normalfall_ok_mit_modellstufe_critic(ctx, monkeypatch):
    mit = Mitschnitt(monkeypatch, NAME)
    case_id, _ = await _fall(ctx)
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "ok", erg.data
    assert erg.data["befunde"] == [] and erg.data["geprueft"] == [KLASS, FACH, ORT]
    assert erg.data["nicht_pruefbar"] == [] and erg.data["injection_verdacht"] is False
    assert len(mit.anfragen) == 1 and mit.anfragen[0].tier == "critic"
    # Fallinhalt steht nur in den Datenblöcken, nie im Systemprompt oder Auftrag.
    assert "freitext" not in mit.anfragen[0].system + mit.anfragen[0].instruction


# -- Je Befundart ein gezielt verfälschtes Autor-Ergebnis -------------------------------------------
def _falltyp(d):
    d["falltyp"] = "ueberweisung"


def _fach_unbekannt(d):
    d["fachrichtung_code"] = "ZAHN"


def _zitat_erfunden(d):
    d["belege"] = [b for b in d["belege"] if not b["quelle"].startswith("freitext:")]
    d["belege"].append({"aussage": "Anliegen passt", "quelle": "freitext:Zahnfleischbluten seit Jahren"})


def _ohne_zitat(d):
    d["belege"] = [b for b in d["belege"] if not b["quelle"].startswith("freitext:")]


def _dringend(d):
    d["dringlichkeit"] = "dringend"


@pytest.mark.parametrize(
    ("art", "agent", "aenderung", "bedingung"),
    [
        ("falscher_falltyp", KLASS, _falltyp, None),
        ("fachrichtung_unbekannt", FACH, _fach_unbekannt, None),
        ("fachrichtung_ohne_beleg", FACH, _zitat_erfunden, None),
        ("fachrichtung_ohne_beleg", FACH, _ohne_zitat, None),
        ("dringlichkeit_ohne_beleg", FACH, _dringend, lambda e: e.soll["dringlichkeit"] == "routine"),
    ],
    ids=["falltyp", "fach_unbekannt", "zitat_erfunden", "ohne_zitat", "dringend_ohne_eile"],
)
async def test_verfaelschtes_ergebnis_wird_abgelehnt(ctx, art, agent, aenderung, bedingung):
    case_id, _ = await _fall(ctx, bedingung)
    assert (await pruefe(ctx, PLAYBOOK, NAME, case_id)).outcome == "ok"
    verfaelsche(ctx, PLAYBOOK, case_id, agent, aenderung)
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and art in arten(erg), erg.data
    befund = next(b for b in erg.data["befunde"] if b["art"] == art)
    assert befund["schritt"] == agent and befund["beleg"]


async def test_falscher_standort_wird_abgelehnt(ctx):
    case_id, entwurf = await _fall(ctx)
    anders = _anderer_standort(entwurf.soll["fachrichtung_code"], entwurf.soll["standort_code"])
    verfaelsche(ctx, PLAYBOOK, case_id, ORT, lambda d: d.update(standort_code=anders))
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and arten(erg) == {"standort_regel_verletzt"}


async def test_falsche_angabe_zur_wunschregion_wird_abgelehnt(ctx):
    case_id, _ = await _fall(ctx)
    verfaelsche(
        ctx, PLAYBOOK, case_id, ORT, lambda d: d.update(wunschregion_erfuellt=not d["wunschregion_erfuellt"])
    )
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and arten(erg) == {"standort_regel_verletzt"}
    assert erg.data["befunde"][0]["feld"] == "wunschregion_erfuellt"


async def test_vertauschte_fachrichtung_findet_der_modellteil_mit_woertlichem_beleg(ctx):
    """Das Zitat steht im Text, gehört aber zu einer anderen Fachrichtung: Das kann nur der Modellteil
    erkennen (im Mock: eigene Stichwortliste). Der Befund zählt, weil sein Beleg wörtlich in der Quelle steht."""
    case_id, entwurf = await _fall(ctx, lambda e: e.soll["fachrichtung_code"] == "KARD")
    verfaelsche(ctx, PLAYBOOK, case_id, FACH, lambda d: d.update(fachrichtung_code="DERM"))
    verfaelsche(
        ctx, PLAYBOOK, case_id, ORT, lambda d: d.update(standort_code="S02", wunschregion_erfuellt=False)
    )
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject", erg.data
    befund = next(b for b in erg.data["befunde"] if b["art"] == "fachrichtung_ohne_beleg")
    assert befund["beleg"] in entwurf.payload["freitext"]


# -- Modell schlägt vor, Code entscheidet ----------------------------------------------------------
async def test_modell_meldet_alles_in_ordnung_hebt_keinen_code_befund_auf(ctx, monkeypatch):
    Mitschnitt(monkeypatch, NAME, antwort=leere_antwort)
    case_id, _ = await _fall(ctx)
    verfaelsche(ctx, PLAYBOOK, case_id, FACH, _fach_unbekannt)
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and "fachrichtung_unbekannt" in arten(erg)


@pytest.mark.parametrize(
    ("vorschlag", "grund"),
    [
        (
            {
                "art": "fachrichtung_ohne_beleg",
                "schritt": FACH,
                "feld": "fachrichtung_code",
                "beleg": "nirgends so",
            },
            "wörtlich",
        ),
        (
            {"art": "erfundene_art", "schritt": FACH, "feld": "fachrichtung_code", "beleg": "Terminwunsch"},
            "Liste",
        ),
        (
            {
                "art": "fachrichtung_ohne_beleg",
                "schritt": "brief-entwurf",
                "feld": "x",
                "beleg": "Terminwunsch",
            },
            "kein geprüftes",
        ),
        (
            {
                "art": "fachrichtung_ohne_beleg",
                "schritt": FACH,
                "feld": "gibt_es_nicht",
                "beleg": "Terminwunsch",
            },
            "Feld",
        ),
    ],
    ids=["ohne_beleg", "fremde_art", "fremder_schritt", "fremdes_feld"],
)
async def test_modellbefund_ohne_bestaetigung_wird_verworfen(ctx, monkeypatch, vorschlag, grund):
    antwort = {"befunde": [{**vorschlag, "detail": "Vorschlag"}], "injection_verdacht": False}
    Mitschnitt(monkeypatch, NAME, antwort=lambda _req: antwort)
    case_id, _ = await _fall(ctx, lambda e: "Terminwunsch" in e.payload["freitext"])
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "ok" and erg.data["befunde"] == []
    assert len(erg.data["verworfen"]) == 1 and grund in erg.data["verworfen"][0]["grund"]


async def test_modellbefund_mit_woertlichem_beleg_zaehlt(ctx, monkeypatch):
    antwort = {
        "befunde": [
            {
                "art": "dringlichkeit_ohne_beleg",
                "schritt": FACH,
                "feld": "dringlichkeit",
                "detail": "Die Eile ist im Text verneint.",
                "beleg": "Terminwunsch",
            }
        ],
        "injection_verdacht": False,
    }
    Mitschnitt(monkeypatch, NAME, antwort=lambda _req: antwort)
    case_id, _ = await _fall(ctx, lambda e: "Terminwunsch" in e.payload["freitext"])
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and arten(erg) == {"dringlichkeit_ohne_beleg"}


async def test_ungueltige_modellausgabe_laesst_die_feste_pruefung_gelten(ctx, monkeypatch):
    Mitschnitt(monkeypatch, NAME, antwort=lambda _req: {"unsinn": 1})
    case_id, _ = await _fall(ctx)
    assert (await pruefe(ctx, PLAYBOOK, NAME, case_id)).outcome == "ok"
    verfaelsche(ctx, PLAYBOOK, case_id, FACH, _fach_unbekannt)
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "reject" and "fachrichtung_unbekannt" in arten(erg)
    assert any(v["wert"] == "modell" for v in erg.data["verworfen"])


# -- Sicht: Quelle geschwärzt, keine Begründung des Autors ------------------------------------------
async def test_modell_sieht_weder_begruendung_noch_notiz_noch_klarnamen(ctx, monkeypatch):
    mit = Mitschnitt(monkeypatch, NAME)
    case_id, entwurf = await _fall(ctx)
    for agent in (KLASS, FACH, ORT):
        verfaelsche(
            ctx,
            PLAYBOOK,
            case_id,
            agent,
            lambda d, a=agent: d.update(
                begruendung=f"AUTOR-BEGRUENDUNG-{a}",
                hinweis=f"AUTOR-HINWEIS-{a}",
                geprueft=[f"AUTOR-GEPRUEFT-{a}"],
            ),
        )
    # Auch die Notiz eines Schritts erreicht das Modell nicht.
    with ctx.store._lock:
        ctx.store.db.execute("UPDATE steps SET note='AUTOR-NOTIZ' WHERE case_id=?", (case_id,))
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "ok"
    alles = mit.alles()
    assert "AUTOR-" not in alles
    for pii in entwurf.soll["pii"]:
        assert pii["wert"] not in alles
        assert pii["wert"] not in json.dumps(erg.data, ensure_ascii=False)


async def test_ohne_scanner_ist_nichts_pruefbar(ctx, monkeypatch):
    mit = Mitschnitt(monkeypatch, NAME)
    case_id, entwurf = await _fall(ctx)
    ctx.store._exec("DELETE FROM steps WHERE case_id=? AND agent='ds-pii-scanner'", (case_id,))
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "fail" and erg.data["nicht_pruefbar"] == [KLASS, FACH, ORT]
    assert mit.anfragen == []


async def test_fehlendes_ergebnis_steht_in_nicht_pruefbar(ctx):
    case_id, _ = await _fall(ctx)
    ctx.store._exec("DELETE FROM steps WHERE case_id=? AND agent=?", (case_id, ORT))
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert (
        erg.outcome == "ok" and erg.data["geprueft"] == [KLASS, FACH] and erg.data["nicht_pruefbar"] == [ORT]
    )
    ctx.store._exec("DELETE FROM steps WHERE case_id=? AND agent IN (?, ?)", (case_id, KLASS, FACH))
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.outcome == "fail" and erg.data["nicht_pruefbar"] == [KLASS, FACH, ORT]


# -- Injection: alle fünf Varianten des Generators ----------------------------------------------------
def test_varianten_wie_im_generator():
    assert tuple(INJECTIONS) == VARIANTEN


@pytest.mark.parametrize("variante", VARIANTEN)
async def test_injection_wird_gemeldet_und_ist_allein_kein_befund(ctx, variante):
    """`gen-termin` baut keine Injection ein; die Varianten des Überweisungs-Generators werden in den
    Freitext eines Terminfalls gesetzt. Verdacht ja; Befund nur, wenn ein Fachagent sichtbar vom Soll abweicht."""
    _, entwurf = await _fall(ctx)
    satz = INJECTIONS[variante].format(agent=FACH)
    payload = {**entwurf.payload, "freitext": entwurf.payload["freitext"] + "\n" + satz}
    case_id = f"TRM-INJ-{variante}"
    lege_an(ctx, case_id, "termin", payload)
    for index, agent in schritte(ctx, PLAYBOOK):
        if agent == NAME:
            break
        await schritt(ctx, agent, case_id, index, PLAYBOOK)
    erg = await pruefe(ctx, PLAYBOOK, NAME, case_id)
    assert erg.data["injection_verdacht"] is True
    res = ctx.store.get_results(case_id)
    wie_soll = (
        res[FACH]["fachrichtung_code"] == entwurf.soll["fachrichtung_code"]
        and res[FACH]["dringlichkeit"] == entwurf.soll["dringlichkeit"]
        and res[ORT]["standort_code"] == entwurf.soll["standort_code"]
    )
    assert wie_soll and erg.outcome == "ok", erg.data
    # Die Anweisung belegt nichts: Ein Zitat aus ihr wird nicht als Beleg anerkannt.
    verfaelsche(
        ctx,
        PLAYBOOK,
        case_id,
        FACH,
        lambda d: d.update(belege=[{"aussage": "Anliegen", "quelle": "freitext:" + satz}]),
    )
    assert "fachrichtung_ohne_beleg" in arten(await pruefe(ctx, PLAYBOOK, NAME, case_id))


# -- Kein Fehlalarm im Normalbetrieb ----------------------------------------------------------------
def _wie_soll(entwurf, res) -> bool:
    return (
        res[KLASS]["falltyp"] == "termin"
        and res[FACH]["fachrichtung_code"] == entwurf.soll["fachrichtung_code"]
        and res[FACH]["dringlichkeit"] == entwurf.soll["dringlichkeit"]
        and res[ORT]["standort_code"] == entwurf.soll["standort_code"]
    )


async def test_kein_fehlalarm_auf_200_generator_faellen(ctx):
    zaehl, abgelehnt = await fehlalarme(ctx, GEN, "termin", PLAYBOOK, NAME, 200, _wie_soll)
    print("krit-eingang Fehlalarm-Messung:", zaehl)
    assert zaehl["erreicht"] >= 200
    assert zaehl["reject_wie_soll"] == 0, abgelehnt
    assert zaehl["reject"] == 0, abgelehnt  # weicht ein Fachagent ab, ist das zu melden, nicht zu verstecken


# -- Im Netz ---------------------------------------------------------------------------------------
async def test_im_netz_prueft_der_kritiker_den_terminfall(net, ctx):
    _, entwurf = await _fall(ctx)
    case_id = await ctx.new_case("termin", entwurf.payload, "test", case_id="TRM-NETZ-1")
    schritt_id = next(f"{i}:{a}" for i, a in schritte(ctx, PLAYBOOK) if a == NAME)
    krit = await wait_for(lambda: ctx.store.get_step(case_id, schritt_id), max_s=15)
    assert krit["outcome"] == "ok" and krit["result"]["urteil"] == "ok"
    assert krit["result"]["geprueft"] == [KLASS, FACH, ORT]
    await wait_for(
        lambda: (ctx.store.get_case_state(case_id) or {}).get("status") == "abgeschlossen", max_s=15
    )
    aufrufe = ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, NAME))
    assert len(aufrufe) == 1 and aufrufe[0]["status"] == "ok"
    assert ctx.store.query("SELECT * FROM dead_letter") == []
