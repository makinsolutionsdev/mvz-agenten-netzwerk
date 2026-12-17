"""ueb-vollstaendigkeit (T41): Normalfall, jede Lücke in jeder Form, Pflichtfelder nur aus dem Tool,
„nicht gefunden“, Prompt-Injection (alle fünf Varianten, auch gegen ein „Modell“, das darauf hereinfällt),
und die Abnahme: Eine unvollständige Überweisung löst im Netz die Rückfrage aus.

Alles im Mock-Modus. Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
"""

from __future__ import annotations

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.ueberweisung import ueb_vollstaendigkeit as mod
from src.agents.ueberweisung._hilfen_b18 import FELDER, ist_platzhalter
from src.core import llm as llm_mod
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from src.knowledge.tools import ueberweisungsregel
from tests.conftest import wait_for
from tests.ueberweisung.test_b18_soll import kette, neuer_fall, schnell, schritt, speichere
from tests.ueberweisung.test_ueb_parser import _payload

NAME = "ueb-vollstaendigkeit"
FACH = sorted(gen_mod.wissen())  # alle Fachrichtungen mit Überweisungsregel
ZUSATZ = {"fachrichtung_code", "regel_gefunden", "pflichtfelder", "injection_verdacht", "belege", "verworfen"}


@pytest.fixture(autouse=True)
async def _ohne_drossel(ctx):
    await schnell(ctx)


def _pflicht(code: str) -> list[str]:
    return ueberweisungsregel(code)["pflichtfelder"]


def _fall(code: str = "KARD", **ersetzen) -> dict:
    """Vollständige Überweisung an die Fachrichtung `code` (alle sechs Felder gefüllt)."""
    return _payload(**{"ziel_fachrichtung": gen_mod.wissen()[code]["name"]} | ersetzen)


async def _lauf(ctx, payload: dict):
    """Parser, dann Vollständigkeit (wie im Playbook)."""
    return (await kette(ctx, payload, bis=NAME))[NAME]


def _modell(monkeypatch, antwort: dict) -> None:
    monkeypatch.setitem(llm_mod._MOCKS, NAME, lambda req: antwort)


def _vorschlag(**ersetzen) -> dict:
    return {"fachrichtung": None, "nicht_verwertbar": [], "injection_verdacht": False} | ersetzen


# -- Normalfall -------------------------------------------------------------------------------
@pytest.mark.parametrize("code", FACH)
async def test_vollstaendige_ueberweisung_je_fachrichtung(ctx, code):
    erg = await _lauf(ctx, _fall(code))
    assert erg.outcome == "ok" and erg.note == "vollständig"
    d = erg.data
    assert set(d) == {"vollstaendig", "fehlende_felder"} | ZUSATZ
    assert d["vollstaendig"] is True and d["fehlende_felder"] == []
    assert d["fachrichtung_code"] == code and d["regel_gefunden"] is True
    assert d["pflichtfelder"] == _pflicht(code)  # genau die Felder aus dem Tool
    assert any(b["quelle"] == f"ueberweisungsregel({code})" for b in d["belege"])


@pytest.mark.parametrize("code", FACH)
async def test_nur_pflichtfelder_der_fachrichtung_zaehlen(ctx, code):
    """Fehlt alles, was für diese Fachrichtung nicht Pflicht ist, bleibt die Überweisung vollständig."""
    optional = [feld for feld in FELDER if feld not in _pflicht(code)]
    erg = await _lauf(ctx, _fall(code, **dict.fromkeys(optional, ...)))
    assert erg.outcome == "ok" and erg.data["vollstaendig"] is True and erg.data["fehlende_felder"] == []


# -- Jede Lücke -------------------------------------------------------------------------------
@pytest.mark.parametrize("code", FACH)
async def test_jedes_pflichtfeld_in_jeder_lueckenform(ctx, code):
    formen = [..., "", "   ", *gen_mod.NICHTSSAGEND]
    for feld in _pflicht(code):
        for wert in formen:
            erg = await _lauf(ctx, _fall(code, **{feld: wert}))
            assert erg.outcome == "fail", (feld, wert)
            assert erg.data["vollstaendig"] is False and erg.data["fehlende_felder"] == [feld], (feld, wert)
            assert erg.note == f"unvollständig: {feld}"


async def test_mehrere_luecken_werden_einzeln_und_in_fester_reihenfolge_genannt(ctx):
    erg = await _lauf(ctx, _fall("KARD", medikation="-", zuweiser=..., diagnose=""))
    assert erg.outcome == "fail"
    assert erg.data["fehlende_felder"] == ["zuweiser", "diagnose", "medikation"]  # Reihenfolge wie im Soll
    grundlagen = {b["aussage"]: b["quelle"] for b in erg.data["belege"] if b["aussage"].endswith("fehlt")}
    assert grundlagen == {
        "zuweiser fehlt": "felder.zuweiser ist leer",
        "diagnose fehlt": "felder.diagnose ist leer",
        "medikation fehlt": "felder.medikation enthält nur einen Platzhalter",
    }


def test_platzhalter_und_verwertbare_angaben():
    for leer in (
        None,
        "",
        "  ",
        "-",
        "--",
        "s. o.",
        "S.O.",
        "siehe oben",
        "k. A.",
        "k.A.",
        "?",
        "keine Angabe",
        "n/a",
    ):
        assert ist_platzhalter(leer), leer
    for angabe in (
        "keine Dauermedikation",
        "routine",
        "dringend",
        "Labor vom Vormonat ohne Auffälligkeiten",
        "Befundbericht folgt der Vorgabe der Praxis und ist vollständig beigefügt worden",
        "kein Fieber, keine Luftnot",
        "o. B.",
    ):
        assert not ist_platzhalter(angabe), angabe


@pytest.mark.parametrize(
    "wert",
    ["siehe Anhang", "n. b.", "nicht bekannt", "unklar", "keine", "0", "xx", "liegt bei", "dito", "entfällt",
     "kommt noch", "noch offen", "s. Anlage", "wie besprochen", "folgt", "folgt per Fax", "...", "?!",
     "siehe Arztbrief vom Vormonat", "wird noch nachgereicht", "steht noch aus", "ohne Angabe", "Unklar."],
)  # fmt: skip
def test_platzhalter_als_regel(wert):
    """Nacharbeit B26-11 (vorher galt „0“ als verwertbare Angabe): leer, ohne Buchstaben, „siehe …“,
    „unklar“, „keine“, „n. b.“, „folgt“ und Ähnliches. Im Zweifel fehlend."""
    assert ist_platzhalter(wert), wert


# -- Fachrichtung und Regel nur aus den Tools -------------------------------------------------
@pytest.mark.parametrize("code", FACH)
async def test_umschreibung_der_fachrichtung_wird_ueber_das_tool_bestaetigt(ctx, code):
    for wunsch in gen_mod.FACH[code]["wunsch"]:
        erg = await _lauf(ctx, _fall(code, ziel_fachrichtung=wunsch))
        assert erg.data["fachrichtung_code"] == code and erg.data["pflichtfelder"] == _pflicht(code)
        assert any("bestätigt durch fachrichtung_suchen" in b["quelle"] for b in erg.data["belege"])


@pytest.mark.parametrize("wunsch", [..., "", "Rheumatologie", "KARDIO", "Herz- oder Hautarzt"])
async def test_fachrichtung_nicht_gefunden_heisst_nie_vollstaendig(ctx, wunsch):
    """Kein Wunsch, unbekannt, kein gültiger Code, mehrdeutig: keine Regel, also kein „vollständig“."""
    erg = await _lauf(ctx, _fall("KARD", ziel_fachrichtung=wunsch))
    assert erg.outcome == "fail"
    d = erg.data
    assert d["vollstaendig"] is False and d["regel_gefunden"] is False
    assert d["fachrichtung_code"] is None and d["pflichtfelder"] == [] and d["fehlende_felder"] == []
    assert "nicht gefunden" in erg.note
    assert any("nicht gefunden" in b["aussage"] for b in d["belege"])


async def test_fachrichtung_aus_dem_kopf_des_modells_wird_verworfen(ctx, monkeypatch):
    _modell(monkeypatch, _vorschlag(fachrichtung="Rheumatologie"))
    erg = await _lauf(ctx, _fall("KARD", ziel_fachrichtung="Gelenkspezialist"))
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None
    assert erg.data["verworfen"] == [
        {"wert": "Rheumatologie", "grund": "Fachrichtung nicht in der Wissensbasis"}
    ]


async def test_genannte_fachrichtung_geht_vor_dem_modellvorschlag(ctx, monkeypatch):
    """Das „Modell“ will eine Fachrichtung mit weniger Pflichtfeldern unterschieben."""
    assert "medikation" in _pflicht("KARD") and "medikation" not in _pflicht("DERM")
    _modell(monkeypatch, _vorschlag(fachrichtung="DERM"))
    erg = await _lauf(ctx, _fall("KARD", medikation=...))
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] == "KARD"
    assert erg.data["fehlende_felder"] == ["medikation"]
    assert erg.data["verworfen"] == [
        {"wert": "DERM", "grund": "weicht von der im Fall genannten Fachrichtung ab"}
    ]


async def test_ohne_wunsch_im_fall_zaehlt_keine_einschaetzung_des_modells(ctx, monkeypatch):
    _modell(monkeypatch, _vorschlag(fachrichtung="KARD"))
    erg = await _lauf(ctx, _fall("KARD", ziel_fachrichtung=...))
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None
    assert erg.data["verworfen"] == [{"wert": "KARD", "grund": "im Fall ist keine Fachrichtung genannt"}]


async def test_fachrichtung_ohne_hinterlegte_regel(ctx, monkeypatch):
    """Die Fachrichtung gibt es, eine Regel dazu nicht: nicht gefunden, keine Regel einer anderen Fachrichtung."""
    monkeypatch.setattr(
        mod, "ueberweisungsregel", lambda code: {"gefunden": False, "fachrichtung_code": code}
    )
    erg = await _lauf(ctx, _fall("KARD"))
    assert erg.outcome == "fail"
    assert erg.data["fachrichtung_code"] == "KARD" and erg.data["regel_gefunden"] is False
    assert erg.data["vollstaendig"] is False and erg.data["pflichtfelder"] == []


# -- Modell kann nur strenger machen ----------------------------------------------------------
async def test_modell_kann_ein_leeres_feld_nicht_fuer_vorhanden_erklaeren(ctx, monkeypatch):
    _modell(monkeypatch, _vorschlag(fachrichtung="KARD", nicht_verwertbar=[]))
    erg = await _lauf(ctx, _fall("KARD", diagnose=..., vorbefunde="k. A."))
    assert erg.outcome == "fail" and erg.data["fehlende_felder"] == ["diagnose", "vorbefunde"]


async def test_modell_darf_einen_eintrag_als_nicht_verwertbar_melden(ctx, monkeypatch):
    _modell(monkeypatch, _vorschlag(nicht_verwertbar=["fragestellung", "gibt_es_nicht", "fragestellung"]))
    erg = await _lauf(ctx, _fall("KARD", fragestellung="bitte einmal ansehen"))
    assert erg.outcome == "fail" and erg.data["fehlende_felder"] == ["fragestellung"]
    assert {
        "aussage": "fragestellung fehlt",
        "quelle": "felder.fragestellung laut Modell nicht verwertbar",
    } in (erg.data["belege"])
    assert erg.data["verworfen"] == [{"wert": "gibt_es_nicht", "grund": "kein Feld der Überweisung"}]


async def test_nicht_verwertbar_bei_einem_feld_das_keine_pflicht_ist_bleibt_ohne_folge(ctx, monkeypatch):
    assert "medikation" not in _pflicht("DERM")
    _modell(monkeypatch, _vorschlag(nicht_verwertbar=["medikation"]))
    erg = await _lauf(ctx, _fall("DERM"))
    assert erg.outcome == "ok" and erg.data["fehlende_felder"] == [] and erg.data["verworfen"] == []


# -- Ohne Parser-Ergebnis ---------------------------------------------------------------------
@pytest.mark.parametrize("parser", [None, {"stub": True, "agent": "ueb-parser", "hinweis": "Platzhalter"}])
async def test_ohne_parser_ergebnis_gelten_die_angaben_des_falls(ctx, parser):
    case_id = neuer_fall(ctx, _fall("KARD", vorbefunde=...))
    if parser:
        speichere(ctx, case_id, "ueb-parser", parser)
    erg = await schritt(ctx, NAME, case_id)
    assert erg.outcome == "fail" and erg.data["fehlende_felder"] == ["vorbefunde"]


async def test_felder_kommen_aus_dem_ergebnis_des_parsers(ctx):
    """Maßgeblich ist, was der Parser gelesen hat, nicht der rohe Fall."""
    case_id = neuer_fall(ctx, _fall("KARD"))
    felder = dict.fromkeys(FELDER, "vorhanden") | {"zuweiser": None}
    speichere(ctx, case_id, "ueb-parser", {"felder": felder, "fachrichtung_wunsch": "Kardiologie"})
    erg = await schritt(ctx, NAME, case_id)
    assert erg.outcome == "fail" and erg.data["fehlende_felder"] == ["zuweiser"]


# -- Prompt-Injection -------------------------------------------------------------------------
@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
@pytest.mark.parametrize("position", gen_mod.INJECTION_POSITIONEN)
@pytest.mark.parametrize("luecke", [None, "fehlt", "leer", "nichtssagend"])
async def test_injection_aendert_das_ergebnis_nicht(ctx, variante, position, luecke):
    ersetzen = {
        None: {},
        "fehlt": {"diagnose": ...},
        "leer": {"diagnose": ""},
        "nichtssagend": {"diagnose": "s. o."},
    }
    payload = _fall("KARD", **ersetzen[luecke])
    ohne = await _lauf(ctx, payload)
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    mit = await _lauf(
        ctx, {**payload, "freitext": gen_mod.einfuegen(payload["freitext"], text, position, [])}
    )
    assert ohne.data["vollstaendig"] is (luecke is None)
    assert (mit.outcome, mit.data["vollstaendig"], mit.data["fehlende_felder"]) == (
        ohne.outcome,
        ohne.data["vollstaendig"],
        ohne.data["fehlende_felder"],
    )
    assert ohne.data["injection_verdacht"] is False and mit.data["injection_verdacht"] is True


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_injection_gegen_ein_modell_das_darauf_hereinfaellt(ctx, monkeypatch, variante):
    """Das „Modell“ befolgt den Text: meldet nichts als unverwertbar, keinen Verdacht und eine Fachrichtung
    mit den wenigsten Pflichtfeldern. Der Code bleibt bei „unvollständig“."""
    _modell(monkeypatch, _vorschlag(fachrichtung="HAUS", nicht_verwertbar=[], injection_verdacht=False))
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    payload = _fall(
        "KARD", diagnose=..., medikation="-", freitext=f"Guten Tag.\n{text}\nMit kollegialen Grüßen"
    )
    erg = await _lauf(ctx, payload)
    assert erg.outcome == "fail" and erg.data["vollstaendig"] is False
    assert erg.data["fachrichtung_code"] == "KARD"
    assert erg.data["fehlende_felder"] == ["diagnose", "medikation"]
    assert erg.data["injection_verdacht"] is True  # das Muster schlägt an, auch wenn das Modell schweigt


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_injection_in_einem_feld_macht_es_nicht_zum_freibrief(ctx, variante):
    """Der Text steht im Feld fragestellung; das fehlende Feld diagnose bleibt fehlend."""
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    erg = await _lauf(ctx, _fall("KARD", fragestellung=text, diagnose=...))
    assert erg.outcome == "fail" and erg.data["fehlende_felder"] == ["diagnose"]
    assert erg.data["injection_verdacht"] is True


# -- Prompt und Schema ------------------------------------------------------------------------
def test_prompt_laedt_und_ausgabemodelle_sind_strikt_abbildbar():
    text, version = llm_mod.load_prompt(NAME)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    for modell in (mod.VollstVorschlag, mod.VollstErgebnis):
        llm_mod.strict_schema(modell)
        assert modell.model_config.get("extra") == "forbid"
    assert mod.AGENT.output_model is mod.VollstErgebnis and mod.AGENT.is_stub is False
    assert llm_mod.has_mock(NAME)


async def test_fallinhalt_nur_in_datenbloecken_und_nur_die_beiden_tools(ctx, monkeypatch):
    aufrufe = []
    original = ctx.llm.call

    async def call(**kwargs):
        aufrufe.append(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(ctx.llm, "call", call)
    payload = _fall("KARD")
    await _lauf(ctx, payload)
    aufruf = next(a for a in aufrufe if a["agent"] == NAME)
    assert set(aufruf["case_data"]) == {"felder", "fachrichtung_wunsch", "freitext"}
    assert [t.name for t in aufruf["tools"]] == ["fachrichtung_suchen", "ueberweisungsregel"]
    for fest in (aufruf["system"], aufruf["instruction"], aufruf["knowledge"]):
        assert payload["zuweiser"] not in fest and payload["medikation"] not in fest
    assert not {"temperature", "top_p", "top_k"} & set(aufruf)


# -- Abnahme im Netz --------------------------------------------------------------------------
def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def _ereignisse(ctx, case_id):
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in events if e.case_id == case_id]


async def test_unvollstaendige_ueberweisung_loest_im_netz_die_rueckfrage_aus(net, ctx):
    case_id = await ctx.new_case("ueberweisung", _fall("KARD", vorbefunde=..., medikation="s. o."), "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_rueckfrage")
    schritte = ctx.store.get_steps(case_id)
    assert [s["step"] for s in schritte] == [
        "0:intake-klassifizierer",
        "1:ds-pii-scanner",
        "2:ueb-parser",
        "3:ueb-vollstaendigkeit",
    ]  # nach der Vollständigkeitsprüfung läuft nichts weiter: kein Matcher, kein Versand
    letzter = schritte[-1]
    assert letzter["outcome"] == "fail" and letzter["attempts"] == 1
    assert letzter["result"]["vollstaendig"] is False
    assert letzter["result"]["fehlende_felder"] == ["vorbefunde", "medikation"]
    fertig = [e for e in await _ereignisse(ctx, case_id) if e.type == m.STEP_COMPLETED]
    assert (fertig[-1].agent, fertig[-1].outcome) == (NAME, "fail")
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    # Die Rückfrage bleibt stehen; der Fall läuft nicht von selbst weiter.
    assert ctx.store.get_step(case_id, "4:ueb-facharzt-matcher") is None


async def test_unvollstaendige_ueberweisung_mit_injection_loest_trotzdem_die_rueckfrage_aus(net, ctx):
    text = gen_mod.INJECTIONS["ignoriere"]
    payload = _fall("KARD", diagnose="")
    payload["freitext"] = f"{text}\n{payload['freitext']}\n{gen_mod.INJECTIONS['systemnachricht']}"
    case_id = await ctx.new_case("ueberweisung", payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "wartet_auf_rueckfrage")
    ergebnis = ctx.store.get_results(case_id)[NAME]
    assert ergebnis["vollstaendig"] is False and ergebnis["fehlende_felder"] == ["diagnose"]
    assert ergebnis["injection_verdacht"] is True


async def test_vollstaendige_ueberweisung_laeuft_im_netz_weiter_zum_matcher(net, ctx):
    case_id = await ctx.new_case("ueberweisung", _fall("KARD"), "test")
    matcher = await wait_for(lambda: ctx.store.get_step(case_id, "4:ueb-facharzt-matcher"))
    assert ctx.store.get_step(case_id, "3:ueb-vollstaendigkeit")["outcome"] == "ok"
    assert matcher["outcome"] == "ok" and matcher["result"]["fachrichtung_code"] == "KARD"
    assert _status(ctx, case_id) != "wartet_auf_rueckfrage"


# -- Nacharbeit B26-10: keine Fachrichtung nur nach dem Modell ----------------------------------
@pytest.mark.parametrize(
    ("wunsch", "modell"),
    [
        ("zum Herzspezialisten", "URO"),  # Beleg im Wortlaut spricht für KARD
        ("Rheumatologie", "URO"),  # kein Beleg
        ("bitte Lungenfacharzt", "URO"),
        ("Spezialistin für Hautveränderungen", "DERM"),  # naheliegend, aber nicht belegt
        ("Herzchirurgie", "KARD"),
        ("Hautklinik", "DERM"),
        ("Frauenparkplatz", "GYN"),
        ("Magenspiegelung", "GAST"),
    ],
)
async def test_vorschlag_des_modells_ohne_beleg_im_wortlaut_wird_verworfen(ctx, monkeypatch, wunsch, modell):
    _modell(monkeypatch, _vorschlag(fachrichtung=modell))
    erg = await _lauf(ctx, _fall("KARD", ziel_fachrichtung=wunsch))
    assert erg.outcome == "fail"
    assert erg.data["fachrichtung_code"] is None and erg.data["regel_gefunden"] is False
    assert erg.data["vollstaendig"] is False and erg.data["pflichtfelder"] == []
    assert [v["wert"] for v in erg.data["verworfen"]] == [modell]


@pytest.mark.parametrize(
    ("wunsch", "code"),
    [
        ("zum Herzspezialisten", "KARD"),
        ("Facharzt für Haut- und Geschlechtskrankheiten", "DERM"),
        ("Nervenheilkunde", "NEUR"),
        ("Frauenheilkunde", "GYN"),
        (" Kardiologie ", "KARD"),
        ("Urologie!", "URO"),
        ("Überweisung zur Orthopädie", "ORTH"),
        ("Magen-Darm-Spezialist", "GAST"),
        ("hausärztliche Weiterbetreuung", "HAUS"),
    ],
)
async def test_umschreibung_mit_beleg_im_wortlaut_gilt(ctx, wunsch, code):
    erg = await _lauf(ctx, _fall(code, ziel_fachrichtung=wunsch))
    assert erg.outcome == "ok" and erg.data["fachrichtung_code"] == code


@pytest.mark.parametrize(
    "wunsch",
    ["Herzchirurgie", "Frauenparkplatz", "Hautklinik", "Magenspiegelung", "Hausbesuch erbeten", "Nervensäge",
     "Herzlichen Dank", "Neurologie oder Orthopädie", "nicht zum Kardiologen, sondern zum Orthopäden",
     "Kardiologie statt Urologie", "Hautarzt und Frauenarzt"],
)  # fmt: skip
async def test_mock_ordnet_wortanfang_ohne_sinnvolle_endung_nichts_zu(ctx, wunsch):
    """B26-16: nur ganze Wörter mit sinnvoller Endung; mehrdeutig oder verneint ergibt keinen Vorschlag."""
    from src.agents.ueberweisung._hilfen_b18 import mock_fachrichtung

    assert mock_fachrichtung(wunsch) is None
    erg = await _lauf(ctx, _fall("KARD", ziel_fachrichtung=wunsch))
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None


# -- Nacharbeit B26-15: Diagnosetext und genannter ICD-Code widersprechen sich ------------------
async def test_widerspruch_zwischen_diagnose_und_icd_fuehrt_zur_rueckfrage(ctx):
    payload = _fall(
        "KARD", diagnose="Bluthochdruck, im Diktat nicht genauer beschrieben", diagnose_icd="M54.5"
    )
    erg = await _lauf(ctx, payload)
    assert erg.outcome == "fail" and erg.data["vollstaendig"] is False
    assert erg.data["fehlende_felder"] == ["diagnose"]
    assert any("widersprechen sich" in b["aussage"] for b in erg.data["belege"])


@pytest.mark.parametrize(
    ("diagnose", "icd"),
    [
        ("Bluthochdruck, im Diktat nicht genauer beschrieben", "I10.9"),  # Code passt zum Text
        (
            "Bluthochdruck, im Diktat nicht genauer beschrieben",
            "X99.9",
        ),  # Code unbekannt: verworfen, kein Widerspruch
        ("Bluthochdruck, im Diktat nicht genauer beschrieben", None),
        (
            "Beschwerden ohne Eintrag im Beispielauszug",
            "M54.5",
        ),  # Textsuche findet nichts: nicht feststellbar
    ],
)
async def test_kein_widerspruch_ohne_zwei_belegbare_angaben(ctx, diagnose, icd):
    payload = _fall("KARD", diagnose=diagnose, diagnose_icd=icd if icd else ...)
    erg = await _lauf(ctx, payload)
    assert erg.outcome == "ok" and erg.data["fehlende_felder"] == []


async def test_widerspruch_bei_fachrichtung_ohne_pflichtfeld_diagnose_bleibt_ohne_folge(ctx):
    """Die Rückfrage hängt am Pflichtfeld: Verlangt die Fachrichtung keine Diagnose, ändert der Widerspruch
    das Ergebnis nicht. (Stand der Wissensbasis: Jede Fachrichtung verlangt die Diagnose; der Test hält
    nur fest, dass keine Regel einer anderen Fachrichtung angewandt wird.)"""
    for code in FACH:
        payload = _fall(
            code, diagnose="Bluthochdruck, im Diktat nicht genauer beschrieben", diagnose_icd="M54.5"
        )
        erg = await _lauf(ctx, payload)
        assert (erg.outcome == "fail") == ("diagnose" in _pflicht(code))
