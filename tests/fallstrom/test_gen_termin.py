"""gen-termin (T27): Determinismus, Fortsetzen, Gold, Stimmigkeit des Solls, Schutz des Freitexts."""

from __future__ import annotations

import json
import re
from pathlib import Path

import fakeredis
import pytest

from src.agents.fallstrom import gen_termin as gt
from src.agents.fallstrom.basis import counter_key, read_gold
from src.core.config import load_settings
from src.core.limits import RateLimited
from src.core.llm import LLMOutputError, load_prompt
from src.core.registry import resolve_class
from src.knowledge import schema
from src.knowledge.tools import fachrichtung_suchen, standort_suchen
from tests.conftest import make_ctx

N = 300
SOLL_FELDER = ("fachrichtung_code", "standort_code", "dringlichkeit")
ZEITFELDER = ("eingang_sim",)


async def _schnell(ctx) -> None:
    """Der Rate-Limiter soll die vielen Mock-Aufrufe im Test nicht bremsen."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # Obergrenze des Kerns für den Test anheben
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


def _agent(ctx) -> gt.GenTermin:
    return gt.GenTermin(ctx, ctx.registry.get("gen-termin"))


def _zeilen(path: str) -> int:
    return len(Path(path).read_text(encoding="utf-8").splitlines())


def _ohne_zeit(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k not in ZEITFELDER}


@pytest.fixture
async def entwuerfe(ctx):
    await _schnell(ctx)
    agent = _agent(ctx)
    return [await agent.build(i, agent.rng_for(i)) for i in range(1, N + 1)]


def test_prompt_laedt():
    text, version = load_prompt("gen-termin")
    assert version == "v1"
    assert "nicht vertrauenswürdige Daten" in text


def test_registry_findet_die_klasse(ctx):
    cls, stub = resolve_class(ctx.registry.get("gen-termin"))
    assert cls is gt.GenTermin and stub is False
    assert gt.GenTermin.prefix == "TRM"


async def test_generate_one_legt_genau_einen_terminfall_an(ctx):
    agent = _agent(ctx)
    case_id = await agent.generate_one()
    assert case_id == "TRM-000001"
    rows = ctx.store.query("SELECT case_id, type, source FROM cases")
    assert rows == [{"case_id": "TRM-000001", "type": "termin", "source": "gen-termin"}]
    assert int(await ctx.redis.get(counter_key("gen-termin"))) == 1


async def test_gold_zeile_je_fall_mit_pflichtfeldern(ctx):
    agent = _agent(ctx)
    ids = [await agent.generate_one() for _ in range(5)]
    gold = read_gold(ctx.settings.gold_path)
    assert sorted(gold) == ids == [f"TRM-{i:06d}" for i in range(1, 6)]
    assert _zeilen(ctx.settings.gold_path) == 5
    for index, case_id in enumerate(ids, start=1):
        line = gold[case_id]
        assert line["type"] == "termin" and line["generator"] == "gen-termin"
        assert line["index"] == index and line["synthetisch"] is True
        assert line["created_sim"] and line["marker"]
        soll = line["soll"]
        assert soll["falltyp"] == "termin"
        assert soll["fachrichtung_code"] in gt.stammdaten().fachrichtungen
        assert soll["standort_code"] in gt.stammdaten().standorte
        assert soll["dringlichkeit"] in ("routine", "dringend")


async def test_fall_n_ist_in_zwei_getrennten_laeufen_identisch(ctx, tmp_path):
    """Zweiter Lauf mit eigenem Redis, eigener Datenbank und eigener Gold-Datei."""
    settings2 = load_settings(
        db_path=str(tmp_path / "lauf2.db"),
        llm_mode="mock",
        cases_per_hour=0,
        gold_path=str(tmp_path / "gold2.jsonl"),
    )
    redis2 = fakeredis.FakeAsyncRedis(decode_responses=True)
    ctx2 = make_ctx(settings2, redis2)
    try:
        a1, a2 = _agent(ctx), _agent(ctx2)
        for _ in range(12):
            assert await a1.generate_one() == await a2.generate_one()
        gold1, gold2 = read_gold(ctx.settings.gold_path), read_gold(settings2.gold_path)
        assert len(gold1) == 12
        for case_id, line in gold1.items():
            p1 = ctx.store.get_case(case_id)["payload"]
            p2 = ctx2.store.get_case(case_id)["payload"]
            assert _ohne_zeit(p1) == _ohne_zeit(p2)
            assert set(p1) - set(_ohne_zeit(p1)) == set(ZEITFELDER)
            assert line["soll"] == gold2[case_id]["soll"]
            assert line["marker"] == gold2[case_id]["marker"]
    finally:
        ctx2.store.close()
        await redis2.aclose()


async def test_nach_neustart_geht_es_mit_n_plus_1_weiter(ctx):
    erster = _agent(ctx)
    assert [await erster.generate_one() for _ in range(3)] == ["TRM-000001", "TRM-000002", "TRM-000003"]
    neu = _agent(ctx)  # neue Instanz, gleicher Redis, gleiche Datenbank
    assert await neu.generate_one() == "TRM-000004"
    assert len(ctx.store.query("SELECT case_id FROM cases")) == 4
    # Fall 4 hängt nicht davon ab, welche Instanz ihn baut.
    frisch = await erster.build(4, erster.rng_for(4))
    assert _ohne_zeit(ctx.store.get_case("TRM-000004")["payload"]) == _ohne_zeit(frisch.payload)
    assert read_gold(ctx.settings.gold_path)["TRM-000004"]["soll"] == frisch.soll


async def test_jede_fachrichtung_und_jeder_marker_kommt_vor(entwuerfe):
    assert {e.soll["fachrichtung_code"] for e in entwuerfe} == set(gt.stammdaten().fachrichtungen)
    marker = {m for e in entwuerfe for m in e.marker}
    assert marker == {"dringend", "falscher_standort", "ohne_besonderheit"}
    assert {e.payload["kanal"] for e in entwuerfe} == set(gt.KANAELE)
    assert {e.soll["standort_code"] for e in entwuerfe} == set(gt.stammdaten().standorte)
    assert all(e.case_type == "termin" for e in entwuerfe)


async def test_jedes_soll_ist_in_sich_stimmig(entwuerfe):
    for e in entwuerfe:
        soll, marker = e.soll, e.marker
        fach, standort, wunsch = (
            soll["fachrichtung_code"],
            soll["standort_code"],
            soll["wunsch_standort_code"],
        )
        assert fach in gt.stammdaten().standort_fach[standort]
        assert gt.stammdaten().standorte[wunsch] == e.payload["wunschregion"]
        assert standort == gt.soll_standort(fach, wunsch)
        wunsch_passt = fach in gt.stammdaten().standort_fach[wunsch]
        assert ("falscher_standort" in marker) == (not wunsch_passt) == (standort != wunsch)
        assert ("dringend" in marker) == (soll["dringlichkeit"] == "dringend")
        assert ("ohne_besonderheit" in marker) == (marker == ["ohne_besonderheit"])
        assert "freitext:ersatz" not in marker  # im Mock passt der Bausteintext immer
        if fach == "GYN":
            assert e.payload["geschlecht"] == "w"


async def test_kein_soll_im_payload(entwuerfe):
    erlaubt = {
        "synthetisch",
        "pseudonym",
        "geburtsjahr",
        "geschlecht",
        "kanal",
        "freitext",
        "wunschregion",
        "zeitwunsch",
        "eingang_sim",
    }
    codes = re.compile(
        r"\b(" + "|".join([*gt.stammdaten().fachrichtungen, *gt.stammdaten().standorte]) + r")\b"
    )
    for e in entwuerfe:
        assert set(e.payload) == erlaubt
        assert not set(SOLL_FELDER) & set(e.payload)
        roh = json.dumps(_ohne_zeit(e.payload), ensure_ascii=False)
        assert not codes.search(roh)
        for begriff in gt.verbotene_begriffe():
            assert begriff not in roh.lower()
        if e.soll["dringlichkeit"] == "routine":
            assert not any(wort in roh.lower() for wort in gt.ROUTINE_VERBOTEN)


async def test_pseudonyme_und_pii_folgen_synthetischen_mustern(entwuerfe):
    vornamen = set(gt.VORNAMEN_W) | set(gt.VORNAMEN_M)
    for index, e in enumerate(entwuerfe, start=1):
        p = e.payload
        assert p["synthetisch"] is True
        assert p["pseudonym"] == f"SYN-P-T{index:06d}"
        assert 1940 <= p["geburtsjahr"] <= 2006 and p["geschlecht"] in ("w", "m")
        assert p["eingang_sim"]
        pii = {eintrag["art"]: eintrag["wert"] for eintrag in e.soll["pii"]}
        assert set(pii) == {"name", "telefon"}
        vorname, nachname = pii["name"].split(" ")
        assert vorname in vornamen and nachname in gt.NACHNAMEN
        assert re.fullmatch(r"0000 555\d{4}", pii["telefon"])
        # Was im Soll als PII steht, steht wörtlich im Freitext; andere Telefonnummern gibt es nicht.
        assert pii["name"] in p["freitext"] and pii["telefon"] in p["freitext"]
        assert re.findall(r"\d[\d /-]{6,}\d", p["freitext"]) == [pii["telefon"]]
        # Klarnamen stehen nur im Freitext, nie in strukturierten Feldern.
        rest = json.dumps({k: v for k, v in p.items() if k != "freitext"}, ensure_ascii=False)
        assert vorname not in rest and nachname not in rest and pii["telefon"] not in rest


def test_bausteine_sind_eindeutig_und_sauber():
    texte = [a.text for anliegen in gt.ANLIEGEN.values() for a in anliegen]
    texte += [w for warn in gt.WARNZEICHEN.values() for w in warn]
    assert len(texte) == len(set(texte))  # kein Baustein gehört zu zwei Fachrichtungen
    assert set(gt.ANLIEGEN) == set(gt.WARNZEICHEN) == set(gt.stammdaten().fachrichtungen)
    for faecher in gt.stammdaten().standort_fach.values():
        assert set(faecher) <= set(gt.stammdaten().fachrichtungen)
    assert set(gt.stammdaten().standort_fach) == set(gt.stammdaten().standorte)
    for fach in gt.stammdaten().fachrichtungen:  # jede Fachrichtung gibt es irgendwo
        assert any(fach in faecher for faecher in gt.stammdaten().standort_fach.values())
    for text in [a.text for anliegen in gt.ANLIEGEN.values() for a in anliegen]:
        assert not any(wort in text.lower() for wort in gt.ROUTINE_VERBOTEN), text


def test_vornamen_sind_kunstwoerter():
    """B13-11: Jede Namensliste ist für sich erkennbar erfunden, nicht erst das Paar."""
    kunstwort = re.compile(r"must|beisp|test|synth|fikt|prob|platzhalter|erdacht", re.IGNORECASE)
    for liste in (gt.VORNAMEN_W, gt.VORNAMEN_M, gt.NACHNAMEN):
        assert len(set(liste)) == len(liste)
        assert all(kunstwort.search(name) and " " not in name for name in liste), liste
    assert len(gt.VORNAMEN_W) == len(gt.VORNAMEN_M) == 6  # Anzahl bestimmt die Zufallsfolge mit


def test_standortregel():
    daten = gt.stammdaten()
    for fach in daten.fachrichtungen:
        mit = [code for code, faecher in daten.standort_fach.items() if fach in faecher]
        for wunsch in daten.standorte:
            erwartet = wunsch if wunsch in mit else min(mit)
            assert gt.soll_standort(fach, wunsch) == erwartet
    # Festgehalten gegen den aktuellen Beispielauszug der Wissensbasis.
    assert gt.soll_standort("KARD", "S03") == "S03"  # Wunschstandort hat die Fachrichtung
    assert gt.soll_standort("KARD", "S02") == "S01"  # sonst kleinster Code mit der Fachrichtung
    assert gt.soll_standort("URO", "S01") == "S03"


def test_stammdaten_kommen_aus_der_wissensbasis():
    conn = schema.connect()
    daten = gt.stammdaten()
    assert list(daten.fachrichtungen) == [
        r[0] for r in conn.execute("SELECT code FROM fachrichtung ORDER BY code")
    ]
    assert list(daten.standorte) == [r[0] for r in conn.execute("SELECT code FROM standort ORDER BY code")]
    paare = {(s, f) for s, faecher in daten.standort_fach.items() for f in faecher}
    assert paare == {
        tuple(r) for r in conn.execute("SELECT standort_code, fachrichtung_code FROM standort_fachrichtung")
    }
    assert len(set(daten.standorte.values())) == len(daten.standorte)  # ein Standort je Region
    assert not [name for name in vars(gt) if name.startswith("VORLAEUFIG")]


async def test_jedes_soll_haelt_den_lookup_tools_stand(entwuerfe):
    """Nachprüfung über die Tools, mit denen Phase 3 arbeitet, nicht über die eigenen Stammdaten."""
    for e in entwuerfe:
        soll = e.soll
        fach, standort = soll["fachrichtung_code"], soll["standort_code"]
        gefunden = fachrichtung_suchen(fach)
        assert gefunden["gefunden"] is True
        alle = standort_suchen(fach)
        assert alle["fachrichtung_gefunden"] is True
        codes = [zeile["code"] for zeile in alle["treffer"]]
        assert standort in codes
        in_region = [z["code"] for z in standort_suchen(fach, e.payload["wunschregion"])["treffer"]]
        if "falscher_standort" in e.marker:
            assert in_region == [] and standort == min(codes)
        else:
            assert in_region == [standort] == [soll["wunsch_standort_code"]]


async def test_anteile_der_besonderheiten(entwuerfe):
    """Grobe Schranken um die festen Häufigkeiten (0,15 und 0,20) über 300 Fälle."""
    dringend = sum("dringend" in e.marker for e in entwuerfe) / N
    falsch = sum("falscher_standort" in e.marker for e in entwuerfe) / N
    assert 0.08 <= dringend <= 0.24
    assert 0.12 <= falsch <= 0.30


def _fakten(**aenderung) -> dict:
    fakten = {
        "kanal": "online_formular",
        "anliegen": gt.ANLIEGEN["KARD"][0].text,
        "warnzeichen": "",
        "wunschregion": "Nord",
        "zeitwunsch": "vormittags",
        "name": "Mustrid Musterfeld",
        "telefon": "0000 5550123",
        "geschlecht": "w",
    }
    return {**fakten, **aenderung}


def test_pruefe_freitext():
    fakten = _fakten()
    gut = gt.baue_freitext(fakten)
    assert gt.pruefe_freitext(gut, fakten) is None
    assert gt.pruefe_freitext("", fakten) == "leer"
    assert gt.pruefe_freitext("   \n", fakten) == "leer"
    assert gt.pruefe_freitext("Termin bitte.", fakten) == "zu kurz"
    assert gt.pruefe_freitext(gut + " x" * gt.MAX_FREITEXT, fakten) == "zu lang"
    assert "Fachrichtung" in gt.pruefe_freitext(gut + " Bitte in der Kardiologie.", fakten)
    assert "Fachrichtung" in gt.pruefe_freitext(gut + " Ich brauche einen KARDIOLOGEN.", fakten)
    assert "Fachrichtung" in gt.pruefe_freitext(gut + " Ich suche einen Hautarzt.", fakten)
    assert "Code" in gt.pruefe_freitext(gut + " Standort S03 wäre gut.", fakten)
    assert "Code" in gt.pruefe_freitext(gut + " (GAST)", fakten)
    assert "Dringlichkeit" in gt.pruefe_freitext(gut + " Es ist dringend!", fakten)
    assert gt.pruefe_freitext(gut.replace("0000 5550123", "0000 5559999"), fakten) == "telefon fehlt"
    assert gt.pruefe_freitext(gut.replace("Mustrid Musterfeld", "A. M."), fakten) == "name fehlt"
    # Mit Warnzeichen darf Eile im Text stehen.
    eilig = _fakten(warnzeichen=gt.WARNZEICHEN["KARD"][0])
    assert gt.pruefe_freitext(gt.baue_freitext(eilig) + " Es ist dringend!", eilig) is None
    for kanal in gt.KANAELE:
        assert gt.pruefe_freitext(gt.baue_freitext(_fakten(kanal=kanal)), _fakten(kanal=kanal)) is None


class _FalschesModell:
    """Ersetzt `llm.call` und merkt sich die Argumente."""

    def __init__(self, antwort=None, fehler: Exception | None = None) -> None:
        self.antwort, self.fehler, self.aufrufe = antwort, fehler, []

    async def __call__(self, **kwargs):
        self.aufrufe.append(kwargs)
        if self.fehler is not None:
            raise self.fehler
        return gt.Freitext(freitext=self.antwort)


@pytest.mark.parametrize(
    "antwort",
    ["", "Bitte einen Termin in der Kardiologie am Standort Nord, danke und viele Grüße.", "x" * 5000],
)
async def test_abweichender_freitext_wird_ersetzt(ctx, monkeypatch, antwort):
    agent = _agent(ctx)
    modell = _FalschesModell(antwort=antwort)
    monkeypatch.setattr(ctx.llm, "call", modell)
    entwurf = await agent.build(7, agent.rng_for(7))
    assert entwurf.marker[-1] == "freitext:ersatz"
    fakten = json.loads(modell.aufrufe[0]["case_data"]["fakten"])
    assert entwurf.payload["freitext"] == gt.baue_freitext(fakten)
    assert gt.pruefe_freitext(entwurf.payload["freitext"], fakten) is None
    # Das Soll bleibt, wie es ohne Modell wäre.
    monkeypatch.undo()
    normal = await agent.build(7, agent.rng_for(7))
    assert entwurf.soll == normal.soll and entwurf.marker[:-1] == normal.marker


async def test_ungueltige_modellausgabe_fuehrt_zum_ersatztext(ctx, monkeypatch):
    agent = _agent(ctx)
    monkeypatch.setattr(ctx.llm, "call", _FalschesModell(fehler=LLMOutputError("kein Ergebnis")))
    entwurf = await agent.build(3, agent.rng_for(3))
    assert "freitext:ersatz" in entwurf.marker and entwurf.payload["freitext"]


async def test_brauchbarer_modelltext_wird_uebernommen(ctx, monkeypatch):
    agent = _agent(ctx)
    text = (
        "Hallo, hier schreibt {name}. Ich hätte gern einen Termin in meiner Region, "
        "die Beschwerden kennen Sie aus meiner Nachricht. Rückruf bitte unter {telefon}."
    )
    normal = await agent.build(9, agent.rng_for(9))
    pii = {eintrag["art"]: eintrag["wert"] for eintrag in normal.soll["pii"]}
    monkeypatch.setattr(ctx.llm, "call", _FalschesModell(antwort=text.format(**pii)))
    entwurf = await agent.build(9, agent.rng_for(9))
    assert entwurf.payload["freitext"] == text.format(**pii)
    assert entwurf.marker == normal.marker and entwurf.soll == normal.soll


async def test_fakten_gehen_nur_als_falldaten_ans_modell(ctx, monkeypatch):
    agent = _agent(ctx)
    modell = _FalschesModell(antwort="")
    monkeypatch.setattr(ctx.llm, "call", modell)
    entwurf = await agent.build(11, agent.rng_for(11))
    (kwargs,) = modell.aufrufe
    assert kwargs["agent"] == "gen-termin" and kwargs["output_model"] is gt.Freitext
    assert kwargs["prompt_version"] == "v1" and kwargs["case_id"] == "TRM-000011"
    assert kwargs["system"] == load_prompt("gen-termin")[0] and kwargs["instruction"] == gt.INSTRUCTION
    assert not {"temperature", "top_p", "top_k"} & set(kwargs)
    fakten = json.loads(kwargs["case_data"]["fakten"])
    for wert in (fakten["anliegen"], fakten["name"], fakten["telefon"]):
        assert wert not in kwargs["system"] and wert not in kwargs["instruction"]
    # Das Modell erfährt das Soll nicht.
    roh = kwargs["case_data"]["fakten"]
    assert entwurf.soll["fachrichtung_code"] not in roh.split('"')
    assert entwurf.soll["standort_code"] not in roh
    assert gt.stammdaten().fachrichtungen[entwurf.soll["fachrichtung_code"]] not in roh


async def test_modell_nicht_verfuegbar_erzeugt_keinen_fall(ctx, monkeypatch):
    agent = _agent(ctx)
    monkeypatch.setattr(ctx.llm, "call", _FalschesModell(fehler=RateLimited("Test", retry_after=1.0)))
    assert await agent.generate_one() is None
    assert ctx.store.query("SELECT case_id FROM cases") == []
    assert await ctx.redis.get(counter_key("gen-termin")) is None
    assert read_gold(ctx.settings.gold_path) == {}
    monkeypatch.undo()
    assert await agent.generate_one() == "TRM-000001"


async def test_mock_aufruf_wird_protokolliert(ctx):
    agent = _agent(ctx)
    await agent.generate_one()
    rows = ctx.store.query("SELECT agent, mode, prompt_version, case_id, status FROM llm_calls")
    assert rows == [
        {
            "agent": "gen-termin",
            "mode": "mock",
            "prompt_version": "v1",
            "case_id": "TRM-000001",
            "status": "ok",
        }
    ]
