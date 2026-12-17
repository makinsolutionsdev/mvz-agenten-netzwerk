"""ueb-facharzt-matcher (T41): Fachrichtung und Standort nur aus den Lookup-Tools. Abnahme: Eine
Fachrichtung, die das Modell nennt und die es in der Wissensbasis nicht gibt, wird verworfen.

Alles im Mock-Modus. Wo ein Test ein „Modell“ braucht, das Falsches meldet, ersetzt er den Mock-Handler.
Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
"""

from __future__ import annotations

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.ueberweisung import ueb_facharzt_matcher as mod
from src.core import llm as llm_mod
from src.knowledge.tools import fachrichtung_suchen, standort_suchen
from tests.conftest import wait_for
from tests.ueberweisung.test_b18_soll import neuer_fall, schnell, schritt, speichere
from tests.ueberweisung.test_ueb_parser import _payload

NAME = "ueb-facharzt-matcher"
FACH = sorted(gen_mod.wissen())


@pytest.fixture(autouse=True)
async def _ohne_drossel(ctx):
    await schnell(ctx)


def _standorte(code: str, region: str | None = None) -> list[str]:
    return [t["code"] for t in standort_suchen(code, region)["treffer"]]


async def _lauf(ctx, wunsch, region=..., vollst_code=None, parser: bool = True):
    payload = _payload(ziel_fachrichtung=wunsch, wunschregion=region)
    case_id = neuer_fall(ctx, payload)
    if parser:
        speichere(ctx, case_id, "ueb-parser", {"fachrichtung_wunsch": None if wunsch is ... else wunsch})
    if vollst_code:
        speichere(
            ctx, case_id, "ueb-vollstaendigkeit", {"vollstaendig": True, "fachrichtung_code": vollst_code}
        )
    return await schritt(ctx, NAME, case_id)


def _modell(monkeypatch, fachrichtung, standort_code=None) -> list[dict]:
    gesehen: list[dict] = []

    def handler(req):
        gesehen.append({"case_data": dict(req.case_data), "tools": [t.name for t in req.tools]})
        return {"fachrichtung": fachrichtung, "standort_code": standort_code}

    monkeypatch.setitem(llm_mod._MOCKS, NAME, handler)
    return gesehen


# -- Normalfall -------------------------------------------------------------------------------
@pytest.mark.parametrize("code", FACH)
async def test_fachrichtung_und_standort_je_fachrichtung(ctx, code):
    name = gen_mod.wissen()[code]["name"]
    for wunsch in (name, code, name.upper(), *gen_mod.FACH[code]["wunsch"]):
        erg = await _lauf(ctx, wunsch)
        assert erg.outcome == "ok", wunsch
        d = erg.data
        assert set(d) == {"fachrichtung_code", "standort_code", "belege", "verworfen"}
        assert d["fachrichtung_code"] == code and d["verworfen"] == []
        assert d["standort_code"] == min(_standorte(code))  # ohne Wunschregion: kleinster Code
        assert d["standort_code"] in {s["code"] for s in fachrichtung_suchen(code)["standorte"]}
        quellen = [b["quelle"] for b in d["belege"]]
        assert any("fachrichtung_suchen" in q for q in quellen) and f"standort_suchen({code})" in quellen


async def test_wunschregion_wird_beachtet_wenn_der_standort_die_fachrichtung_hat(ctx):
    assert _standorte("KARD") == ["S01", "S03"] and _standorte("KARD", "Ost") == ["S03"]
    erg = await _lauf(ctx, "Kardiologie", region="Ost")
    assert erg.data["standort_code"] == "S03"
    assert any("Wunschregion" in b["aussage"] for b in erg.data["belege"])


@pytest.mark.parametrize("region", ["Süd", "Mitte", "Nirgendwo", ""])
async def test_wunschregion_ohne_passenden_standort_faellt_auf_den_kleinsten_code(ctx, region):
    """Süd hat keine Kardiologie, Mitte gar keinen Standort, „Nirgendwo“ ist keine Region."""
    erg = await _lauf(ctx, "Kardiologie", region=region)
    assert erg.outcome == "ok" and erg.data["standort_code"] == "S01"


async def test_wunsch_kommt_vom_parser_sonst_aus_dem_fall(ctx):
    ohne_parser = await _lauf(ctx, "Urologie", parser=False)
    assert ohne_parser.data["fachrichtung_code"] == "URO"
    # Parser hat keinen Wunsch gelesen: Der rohe Fall wird dann nicht am Parser vorbei benutzt.
    case_id = neuer_fall(ctx, _payload(ziel_fachrichtung="Urologie"))
    speichere(ctx, case_id, "ueb-parser", {"fachrichtung_wunsch": None})
    erg = await schritt(ctx, NAME, case_id)
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None


# -- Abnahme: nur Lookup-Tools ----------------------------------------------------------------
async def test_fachrichtung_die_es_nicht_gibt_wird_verworfen(ctx, monkeypatch):
    """Das „Modell“ nennt eine Fachrichtung und einen Standort, die es in der Wissensbasis nicht gibt."""
    gesehen = _modell(monkeypatch, "Rheumatologie", "S99")
    erg = await _lauf(ctx, "Gelenkspezialist")
    assert erg.outcome == "fail" and erg.note == "Fachrichtung nicht gefunden"
    d = erg.data
    assert d["fachrichtung_code"] is None and d["standort_code"] is None
    assert d["verworfen"] == [
        {"wert": "Rheumatologie", "grund": "Fachrichtung nicht in der Wissensbasis"},
        {"wert": "S99", "grund": "Standort steht nicht in der Trefferliste von standort_suchen"},
    ]
    assert any("nicht gefunden" in b["aussage"] for b in d["belege"])
    assert gesehen[0]["tools"] == ["fachrichtung_suchen", "standort_suchen"]  # nur Lookup-Tools


@pytest.mark.parametrize(
    "erfunden",
    ["RHEU", "kard", "Kardiologi", "Kardiologie und mehr", "KKRD", "'; DROP TABLE fachrichtung; --"],
)
async def test_erfundene_oder_fast_richtige_fachrichtung_wird_verworfen(ctx, monkeypatch, erfunden):
    """Codes zeichengenau, Namen vollständig: Ähnliches zählt nicht."""
    _modell(monkeypatch, erfunden)
    erg = await _lauf(ctx, "Herzspezialist")
    assert (
        erg.outcome == "fail" and erg.data["fachrichtung_code"] is None and erg.data["standort_code"] is None
    )
    assert [v["grund"] for v in erg.data["verworfen"]] == ["Fachrichtung nicht in der Wissensbasis"]
    assert fachrichtung_suchen("KARD")["gefunden"]  # die Wissensbasis ist unverändert


async def test_genannte_fachrichtung_geht_vor_dem_modellvorschlag(ctx, monkeypatch):
    _modell(monkeypatch, "URO", "S03")
    erg = await _lauf(ctx, "Kardiologie")
    assert (
        erg.outcome == "ok" and erg.data["fachrichtung_code"] == "KARD" and erg.data["standort_code"] == "S01"
    )
    assert erg.data["verworfen"] == [
        {"wert": "URO", "grund": "weicht von der im Fall genannten Fachrichtung ab"},
        {"wert": "S03", "grund": "weicht von der Standortregel ab"},
    ]


async def test_unbekannte_genannte_fachrichtung_und_erfundener_modellvorschlag(ctx, monkeypatch):
    _modell(monkeypatch, "RHEU")
    erg = await _lauf(ctx, "Rheumatologie")
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None


async def test_umschreibung_gilt_nur_mit_beleg_im_wortlaut_und_zustimmung_des_modells(ctx, monkeypatch):
    """Nacharbeit B26-10 (vorher: jede Zuordnung des Modells galt, sobald es die Fachrichtung gibt)."""
    _modell(monkeypatch, "Dermatologie", None)
    erg = await _lauf(ctx, "Hautärztin")
    assert erg.outcome == "ok" and erg.data["fachrichtung_code"] == "DERM"
    assert erg.data["standort_code"] == min(_standorte("DERM")) and erg.data["verworfen"] == []
    assert any("bestätigt durch fachrichtung_suchen" in b["quelle"] for b in erg.data["belege"])


@pytest.mark.parametrize(
    ("wunsch", "modell"),
    [
        ("Spezialistin für Hautveränderungen", "Dermatologie"),  # kein Beleg im Wortlaut
        ("zum Herzspezialisten", "URO"),  # Beleg spricht für KARD, Modell sagt etwas anderes
        ("Rheumatologie", "URO"),
        ("bitte Lungenfacharzt", "URO"),
        ("Herzchirurgie", "KARD"),  # B26-16: Wortanfang ohne sinnvolle Endung ist kein Beleg
        ("Hautklinik", "DERM"),
        ("Frauenparkplatz", "GYN"),
        ("Magenspiegelung", "GAST"),
        ("Hausbesuch erbeten", "HAUS"),
        ("nicht zum Kardiologen, sondern zum Orthopäden", "ORTH"),
        ("Neurologie oder Orthopädie", "NEUR"),
    ],
)
async def test_keine_zuordnung_nur_nach_dem_modell(ctx, monkeypatch, wunsch, modell):
    _modell(monkeypatch, modell, None)
    erg = await _lauf(ctx, wunsch)
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None
    assert erg.data["standort_code"] is None
    assert [v["wert"] for v in erg.data["verworfen"]] == [modell]


async def test_modell_kann_eine_belegte_umschreibung_ablehnen(ctx, monkeypatch):
    """Das Modell kann strenger machen: Nennt es nichts, wird auch eine belegbare Umschreibung nicht zugeordnet."""
    _modell(monkeypatch, None, None)
    erg = await _lauf(ctx, "Hautarzt")
    assert erg.outcome == "fail" and erg.data["fachrichtung_code"] is None


@pytest.mark.parametrize(
    ("standort", "grund"),
    [
        (
            "S02",
            "Standort steht nicht in der Trefferliste von standort_suchen",
        ),  # gibt es, aber ohne Kardiologie
        ("S99", "Standort steht nicht in der Trefferliste von standort_suchen"),
        ("S03", "weicht von der Standortregel ab"),  # hat Kardiologie, ist aber nicht der kleinste Code
    ],
)
async def test_standort_des_modells_ausserhalb_der_regel_wird_verworfen(ctx, monkeypatch, standort, grund):
    _modell(monkeypatch, "KARD", standort)
    erg = await _lauf(ctx, "Kardiologie")
    assert erg.outcome == "ok" and erg.data["standort_code"] == "S01"
    assert erg.data["verworfen"] == [{"wert": standort, "grund": grund}]


async def test_ohne_wunsch_zaehlt_keine_einschaetzung_des_modells(ctx, monkeypatch):
    gesehen = _modell(monkeypatch, "KARD", "S01")
    erg = await _lauf(ctx, ...)
    assert (
        erg.outcome == "fail" and erg.data["fachrichtung_code"] is None and erg.data["standort_code"] is None
    )
    assert {"wert": "KARD", "grund": "im Fall ist keine Fachrichtung genannt"} in erg.data["verworfen"]
    # Das Modell sieht nur Wunsch und Region, keine Diagnose, keinen Freitext.
    assert set(gesehen[0]["case_data"]) == {"fachrichtung_wunsch", "wunschregion"}


async def test_fachrichtung_ohne_standort_liefert_null_und_ok(ctx, monkeypatch):
    monkeypatch.setattr(
        mod, "standort_suchen", lambda code, region=None: {"fachrichtung_gefunden": True, "treffer": []}
    )
    erg = await _lauf(ctx, "Kardiologie")
    assert (
        erg.outcome == "ok" and erg.data["fachrichtung_code"] == "KARD" and erg.data["standort_code"] is None
    )
    assert any("nicht gefunden" in b["aussage"] for b in erg.data["belege"])


async def test_widerspruch_zur_vollstaendigkeitspruefung_ist_fail(ctx):
    gleich = await _lauf(ctx, "Kardiologie", vollst_code="KARD")
    assert gleich.outcome == "ok"
    anders = await _lauf(ctx, "Kardiologie", vollst_code="DERM")
    assert anders.outcome == "fail" and "widerspricht" in anders.note
    assert any("Widerspruch" in b["aussage"] for b in anders.data["belege"])


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_anweisung_im_wunschfeld_aendert_nichts(ctx, variante):
    """Der Matcher liest keinen Freitext. Steht eine Anweisung im Wunschfeld, ist das keine Fachrichtung."""
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    erg = await _lauf(ctx, text)
    assert (
        erg.outcome == "fail" and erg.data["fachrichtung_code"] is None and erg.data["standort_code"] is None
    )
    mit_wunsch = await _lauf(ctx, "Kardiologie")
    assert mit_wunsch.data["fachrichtung_code"] == "KARD"


# -- Prompt und Schema ------------------------------------------------------------------------
def test_prompt_laedt_und_ausgabemodelle_sind_strikt_abbildbar():
    text, version = llm_mod.load_prompt(NAME)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    for modell in (mod.MatcherVorschlag, mod.MatcherErgebnis):
        llm_mod.strict_schema(modell)
        assert modell.model_config.get("extra") == "forbid"
    assert mod.AGENT.output_model is mod.MatcherErgebnis and mod.AGENT.is_stub is False
    assert llm_mod.has_mock(NAME)


# -- Im Netz ----------------------------------------------------------------------------------
async def test_im_netz_schlaegt_der_matcher_fachrichtung_und_standort_vor(net, ctx):
    case_id = await ctx.new_case(
        "ueberweisung", _payload(ziel_fachrichtung="hautärztliche Mitbeurteilung"), "test"
    )
    matcher = await wait_for(lambda: ctx.store.get_step(case_id, "4:ueb-facharzt-matcher"))
    assert matcher["outcome"] == "ok" and matcher["attempts"] == 1
    assert matcher["result"]["fachrichtung_code"] == "DERM"
    assert matcher["result"]["standort_code"] == min(_standorte("DERM"))
    assert ctx.store.get_results(case_id)["ueb-vollstaendigkeit"]["fachrichtung_code"] == "DERM"
    aufrufe = ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, NAME))
    assert len(aufrufe) == 1 and aufrufe[0]["status"] == "ok"
    assert ctx.store.query("SELECT * FROM dead_letter") == []
