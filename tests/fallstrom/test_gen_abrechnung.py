"""gen-abrechnung: Reproduzierbarkeit, Gold, Fehlerarten und unabhängige Nachrechnung des Solls."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from src.agents.fallstrom import gen_abrechnung as ga
from src.agents.fallstrom.basis import counter_key, read_gold
from src.agents.fallstrom.gen_abrechnung import (
    ARTEN,
    VORLAEUFIG_WISSEN,
    GenAbrechnung,
    Notiz,
    notiz_aus_bausteinen,
    notiz_fakten,
    notiz_geeignet,
    pruefe_fall,
    quartal_tage,
    wissen,
)
from src.core.clock import SimClock
from src.core.limits import RateLimited
from src.core.llm import LLMOutputError, load_prompt
from tests.conftest import make_ctx

ANZAHL = 600
ZEITFELDER = ("eingang_sim",)

# Spalten laut docs/vertraege-phase2.md, Abschnitt 1.1
SPALTEN = {
    "fachrichtung": {"code", "name", "beschreibung"},
    "standort": {"code", "name", "ort", "region"},
    "standort_fachrichtung": {"standort_code", "fachrichtung_code"},
    "ebm": {
        "code",
        "bezeichnung",
        "fachrichtung_code",
        "punkte",
        "min_alter",
        "max_alter",
        "geschlecht",
        "diagnose_pflicht",
        "max_pro_quartal",
    },
    "ebm_ausschluss": {"code_a", "code_b", "grund"},
    "ebm_diagnose": {"ebm_code", "icd_praefix"},
    "icd": {"code", "bezeichnung", "kapitel", "geschlecht", "min_alter", "max_alter"},
}


async def _schnelles_modell(ctx) -> None:
    """Der Token-Bucket (5 Aufrufe/s) würde 600 Mock-Aufrufe bremsen; hier geht es nicht um ihn."""
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


@pytest.fixture
async def gen(ctx):
    await _schnelles_modell(ctx)
    return GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))


async def _baue_viele(gen, anzahl: int = ANZAHL):
    return [await gen.build(index, gen.rng_for(index)) for index in range(1, anzahl + 1)]


def _ohne_zeit(payload: dict) -> dict:
    return {key: value for key, value in payload.items() if key not in ZEITFELDER}


def _nachrechnen(payload: dict) -> list[tuple[str, tuple[str, ...]]]:
    """Zweite, eigene Umsetzung der Regeln im Test, bewusst anders geschrieben als `pruefe_fall`:
    Zeile für Zeile über die Tabellen, Alter aus dem Geburtsjahr."""
    w = wissen()
    alter = int(payload["quartal"][:4]) - payload["geburtsjahr"]
    funde = []
    ziffern = sorted({zeile["ziffer"] for zeile in payload["leistungen"]})
    for code_a, code_b in sorted(w.ausschluss):
        tage_a = {z["datum"] for z in payload["leistungen"] if z["ziffer"] == code_a}
        tage_b = {z["datum"] for z in payload["leistungen"] if z["ziffer"] == code_b}
        if tage_a & tage_b:
            funde.append(("ausschluss", (code_a, code_b)))
    for ziffer in ziffern:
        zeilen = [z for z in payload["leistungen"] if z["ziffer"] == ziffer]
        if ziffer not in w.ebm:
            funde.append(("unbekannte_ziffer", (ziffer,)))
            continue
        regel = w.ebm[ziffer]
        gesamt = sum(z["anzahl"] for z in zeilen)
        tage = [z["datum"] for z in zeilen]
        if (regel["max_pro_quartal"] is not None and gesamt > regel["max_pro_quartal"]) or len(tage) != len(
            set(tage)
        ):
            funde.append(("doppelabrechnung", (ziffer,)))
        if (
            not (regel["min_alter"] or 0)
            <= alter
            <= (regel["max_alter"] if regel["max_alter"] is not None else 200)
        ):
            funde.append(("alter", (ziffer,)))
        if regel["geschlecht"] and regel["geschlecht"] != payload["geschlecht"]:
            funde.append(("geschlecht", (ziffer,)))
        if regel["diagnose_pflicht"] == 1:
            praefixe = w.praefixe.get(ziffer, ())
            if not [d for d in payload["diagnosen"] if d.startswith(tuple(praefixe))]:
                funde.append(("diagnose_fehlt", (ziffer,)))
    return sorted(funde, key=lambda fund: (ARTEN.index(fund[0]), fund[1]))


def _soll_als_funde(soll: dict) -> list[tuple[str, tuple[str, ...]]]:
    return [(eintrag["art"], tuple(eintrag["ziffern"])) for eintrag in soll["fehler"]]


# -- Arbeitsdaten ----------------------------------------------------------------------------
def test_vorlaeufiges_wissen_hat_vertragsspalten_und_ist_als_beispiel_erkennbar():
    assert set(VORLAEUFIG_WISSEN) == set(SPALTEN)
    for tabelle, spalten in SPALTEN.items():
        for zeile in VORLAEUFIG_WISSEN[tabelle]:
            assert set(zeile) == spalten, tabelle
    ebm = {zeile["code"] for zeile in VORLAEUFIG_WISSEN["ebm"]}
    fach = {zeile["code"] for zeile in VORLAEUFIG_WISSEN["fachrichtung"]}
    for zeile in VORLAEUFIG_WISSEN["ebm"]:
        assert re.fullmatch(r"\d{5}", zeile["code"])
        assert zeile["bezeichnung"].startswith("Beispiel:")
        assert zeile["fachrichtung_code"] is None or zeile["fachrichtung_code"] in fach
        assert zeile["geschlecht"] in (None, "w", "m")
    for zeile in VORLAEUFIG_WISSEN["icd"]:
        assert zeile["bezeichnung"].startswith("Beispiel:")
    for zeile in VORLAEUFIG_WISSEN["ebm_ausschluss"]:
        assert zeile["code_a"] < zeile["code_b"] and {zeile["code_a"], zeile["code_b"]} <= ebm
    pflicht = {zeile["code"] for zeile in VORLAEUFIG_WISSEN["ebm"] if zeile["diagnose_pflicht"]}
    assert pflicht == {zeile["ebm_code"] for zeile in VORLAEUFIG_WISSEN["ebm_diagnose"]}
    icd = [zeile["code"] for zeile in VORLAEUFIG_WISSEN["icd"]]
    for zeile in VORLAEUFIG_WISSEN["ebm_diagnose"]:
        assert any(code.startswith(zeile["icd_praefix"]) for code in icd)


def test_generator_greift_nur_ueber_wissen_auf_die_arbeitsdaten_zu():
    quelle = open(ga.__file__, encoding="utf-8").read()
    assert quelle.count("VORLAEUFIG_WISSEN") == quelle.count("VORLAEUFIG_WISSEN:") + 3
    # eine Definition, eine Nutzung in wissen(), zwei Erwähnungen in Kommentar und Docstring
    assert "return wissen_aus_tabellen(VORLAEUFIG_WISSEN)" in quelle


# -- Prüffunktion an Handbeispielen (ohne Generator) ---------------------------------------------
def _fall(leistungen, diagnosen=(), alter=50, geschlecht="m"):
    return {
        "quartal": "2026-Q1",
        "geburtsjahr": 2026 - alter,
        "alter": alter,
        "geschlecht": geschlecht,
        "leistungen": [{"ziffer": z, "datum": d, "anzahl": n} for z, d, n in leistungen],
        "diagnosen": list(diagnosen),
    }


@pytest.mark.parametrize(
    ("fall", "erwartet"),
    [
        (_fall([("90001", "2026-01-05", 1), ("90002", "2026-01-05", 1)]), []),
        (
            _fall([("90002", "2026-01-05", 1), ("90003", "2026-01-05", 1)]),
            [("ausschluss", ("90002", "90003"))],
        ),
        (_fall([("90002", "2026-01-05", 1), ("90003", "2026-01-06", 1)]), []),
        (_fall([("90001", "2026-01-05", 2)]), [("doppelabrechnung", ("90001",))]),
        (
            _fall([("90001", "2026-01-05", 1), ("90001", "2026-02-05", 1)]),
            [("doppelabrechnung", ("90001",))],
        ),
        (
            _fall([("90002", "2026-01-05", 1), ("90002", "2026-01-05", 1)]),
            [("doppelabrechnung", ("90002",))],
        ),
        (_fall([("90002", "2026-01-05", 1), ("90002", "2026-01-06", 2)]), []),
        (_fall([("90010", "2026-01-05", 1)], alter=17), []),
        (_fall([("90010", "2026-01-05", 1)], alter=18), [("alter", ("90010",))]),
        (_fall([("90011", "2026-01-05", 1)], alter=35), []),
        (_fall([("90011", "2026-01-05", 1)], alter=34), [("alter", ("90011",))]),
        (_fall([("90401", "2026-01-05", 1)], geschlecht="w"), []),
        (_fall([("90401", "2026-01-05", 1)], geschlecht="m"), [("geschlecht", ("90401",))]),
        (_fall([("90102", "2026-01-05", 1)], diagnosen=["I10.9"]), []),
        (_fall([("90102", "2026-01-05", 1)], diagnosen=["J45.9"]), [("diagnose_fehlt", ("90102",))]),
        (_fall([("90102", "2026-01-05", 1)]), [("diagnose_fehlt", ("90102",))]),
        (_fall([("99123", "2026-01-05", 3)]), [("unbekannte_ziffer", ("99123",))]),
        (
            _fall([("90501", "2026-01-05", 1), ("90502", "2026-01-05", 1)], geschlecht="w", alter=30),
            [
                ("ausschluss", ("90501", "90502")),
                ("alter", ("90501",)),
                ("geschlecht", ("90501",)),
                ("geschlecht", ("90502",)),
                ("diagnose_fehlt", ("90502",)),
            ],
        ),
    ],
)
def test_pruefe_fall_an_handbeispielen(fall, erwartet):
    assert [(f["art"], tuple(f["ziffern"])) for f in pruefe_fall(fall)] == erwartet
    assert _nachrechnen(fall) == erwartet


# -- Reproduzierbarkeit, Neustart, Gold ------------------------------------------------------------
async def test_fall_n_ist_bei_zwei_laeufen_identisch(ctx, redis, settings, tmp_path):
    await _schnelles_modell(ctx)
    erster = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    ids = [await erster.generate_one() for _ in range(8)]
    assert ids == [f"ABR-{n:06d}" for n in range(1, 9)]
    faelle_1 = {cid: ctx.store.get_case(cid) for cid in ids}
    gold_1 = read_gold(settings.gold_path)

    await redis.flushdb()  # zweiter Lauf: leeres Redis, neue Datenbank, neue Gold-Datei
    neu = replace(settings, db_path=str(tmp_path / "lauf2.db"), gold_path=str(tmp_path / "gold2.jsonl"))
    ctx2 = make_ctx(neu, redis)
    try:
        await _schnelles_modell(ctx2)
        zweiter = GenAbrechnung(ctx2, ctx2.registry.get("gen-abrechnung"))
        assert [await zweiter.generate_one() for _ in range(8)] == ids
        gold_2 = read_gold(neu.gold_path)
        for cid in ids:
            fall_2 = ctx2.store.get_case(cid)
            assert fall_2["type"] == faelle_1[cid]["type"] == "abrechnung"
            assert _ohne_zeit(fall_2["payload"]) == _ohne_zeit(faelle_1[cid]["payload"])
            assert gold_2[cid]["soll"] == gold_1[cid]["soll"]
            assert gold_2[cid]["marker"] == gold_1[cid]["marker"]
    finally:
        ctx2.store.close()
    assert len({json.dumps(_ohne_zeit(f["payload"]), sort_keys=True) for f in faelle_1.values()}) == 8


async def test_fortsetzen_nach_neustart(ctx, gen):
    assert [await gen.generate_one() for _ in range(3)] == ["ABR-000001", "ABR-000002", "ABR-000003"]
    neu = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))  # Neustart: neue Instanz, gleicher Zähler
    assert [await neu.generate_one() for _ in range(2)] == ["ABR-000004", "ABR-000005"]
    assert int(await ctx.redis.get(counter_key("gen-abrechnung"))) == 5
    assert len(ctx.store.query("SELECT case_id FROM cases")) == 5
    for index in (4, 5):  # Fall n hängt nur an (Seed, Generator, n), nicht an der Vorgeschichte
        frisch = await neu.build(index, neu.rng_for(index))
        gespeichert = ctx.store.get_case(f"ABR-{index:06d}")["payload"]
        assert _ohne_zeit(gespeichert) == _ohne_zeit(frisch.payload)


async def test_gold_ist_lesbar_und_vollstaendig(ctx, gen, settings):
    ids = [await gen.generate_one() for _ in range(40)]
    gold = read_gold(settings.gold_path)
    assert sorted(gold) == ids
    for index, cid in enumerate(ids, start=1):
        zeile = gold[cid]
        assert (zeile["type"], zeile["generator"], zeile["index"], zeile["synthetisch"]) == (
            "abrechnung",
            "gen-abrechnung",
            index,
            True,
        )
        soll = zeile["soll"]
        assert set(soll) == {"falltyp", "quartal", "fehler", "korrekt_abrechenbar"}
        assert soll["falltyp"] == "abrechnung" and soll["quartal"] == ctx.clock.quarter()
        erwartete_marker = [f"fehler:{f['art']}" for f in soll["fehler"]] or ["ohne_besonderheit"]
        assert zeile["marker"] == erwartete_marker
        payload = ctx.store.get_case(cid)["payload"]
        assert _nachrechnen(payload) == _soll_als_funde(soll)  # Gold passt zum gespeicherten Fall


# -- 600 Fälle über build ----------------------------------------------------------------------
async def test_600_faelle_fehlerarten_anteile_und_soll(gen):
    entwuerfe = await _baue_viele(gen)
    arten: Counter[str] = Counter()
    je_anzahl: Counter[int] = Counter()
    for index, entwurf in enumerate(entwuerfe, start=1):
        soll, payload = entwurf.soll, entwurf.payload
        # Soll gegen zwei getrennte Nachrechnungen: genau die markierten Fehler, keine weiteren.
        assert _nachrechnen(payload) == _soll_als_funde(soll), index
        assert pruefe_fall(payload) == soll["fehler"], index
        alle = {zeile["ziffer"] for zeile in payload["leistungen"]}
        beanstandet = {ziffer for fehler in soll["fehler"] for ziffer in fehler["ziffern"]}
        assert beanstandet <= alle, index
        assert soll["korrekt_abrechenbar"] == sorted(alle - beanstandet), index
        assert entwurf.marker == ([f"fehler:{f['art']}" for f in soll["fehler"]] or ["ohne_besonderheit"])
        assert entwurf.case_type == "abrechnung"
        for fehler in soll["fehler"]:
            arten[fehler["art"]] += 1
        je_anzahl[len(soll["fehler"])] += 1

    assert set(arten) == set(ARTEN), arten  # jede Fehlerart kommt vor
    assert min(arten.values()) >= 10, arten
    anteil_fehlerfrei = je_anzahl[0] / ANZAHL
    assert 0.52 <= anteil_fehlerfrei <= 0.68, je_anzahl
    assert 5 <= je_anzahl[2] <= 90, je_anzahl  # einzelne Fälle mit zwei Fehlerarten
    assert set(je_anzahl) == {0, 1, 2}
    for entwurf in entwuerfe:  # zwei Fehler heißt zwei verschiedene Arten auf getrennten Ziffern
        if len(entwurf.soll["fehler"]) == 2:
            erster, zweiter = entwurf.soll["fehler"]
            assert erster["art"] != zweiter["art"]
            assert not set(erster["ziffern"]) & set(zweiter["ziffern"])


async def test_600_faelle_schon_der_erste_entwurf_stimmt(gen):
    """Das Sicherheitsnetz in `erzeuge_fakten` (verwerfen und neu würfeln) greift mit den
    vorläufigen Daten nie: Der erste Entwurf je Nummer besteht die Nachrechnung."""
    quartal = gen.ctx.clock.quarter()
    for index in range(1, ANZAHL + 1):
        fakten = ga._baue(gen.rng_for(index), quartal, wissen())
        assert _nachrechnen(fakten.payload) == _soll_als_funde(fakten.soll), index
        gebaut = ga.erzeuge_fakten(gen.rng_for(index), quartal)
        assert gebaut.payload == fakten.payload and gebaut.soll == fakten.soll


async def test_600_faelle_felder_quartal_und_synthetik(gen):
    w = wissen()
    quartal = gen.ctx.clock.quarter()
    start, tage = quartal_tage(quartal)
    pseudonyme = set()
    for index, entwurf in enumerate(await _baue_viele(gen), start=1):
        p = entwurf.payload
        assert p["synthetisch"] is True
        assert re.fullmatch(r"SYN-P-ABR-\d{6}", p["pseudonym"])
        pseudonyme.add(p["pseudonym"])
        assert p["geschlecht"] in ("w", "m")
        assert p["quartal"] == quartal == entwurf.soll["quartal"]
        assert 0 <= p["alter"] <= 110 and p["geburtsjahr"] == start.year - p["alter"]
        assert datetime.fromisoformat(p["eingang_sim"]).tzinfo is not None
        assert p["fachrichtung_code"] in w.fachrichtung
        assert p["standort_code"] in w.standorte_je_fach[p["fachrichtung_code"]]
        assert p["leistungen"], index
        for zeile in p["leistungen"]:
            assert set(zeile) == {"ziffer", "datum", "anzahl"}
            assert 0 <= (date.fromisoformat(zeile["datum"]) - start).days < tage, index
            assert isinstance(zeile["anzahl"], int) and zeile["anzahl"] >= 1
        unbekannt = {
            z for f in entwurf.soll["fehler"] if f["art"] == "unbekannte_ziffer" for z in f["ziffern"]
        }
        assert {zeile["ziffer"] for zeile in p["leistungen"]} - unbekannt <= set(w.ebm), index
        for code in p["diagnosen"]:  # nur bekannte Diagnosen, die zur Person passen
            zeile = w.icd[code]
            assert zeile["geschlecht"] in (None, p["geschlecht"]), index
            assert (zeile["min_alter"] or 0) <= p["alter"], index
        # Das Soll steht nicht im Fall, auch nicht im Freitext.
        assert not {"soll", "fehler", "marker", "korrekt_abrechenbar"} & set(p)
        assert notiz_geeignet(p["dokumentation"], p), index
        assert "freitext:ersatz" not in entwurf.marker
        if not entwurf.soll["fehler"]:  # fehlerfrei: kein Ausschlusspaar, auch nicht an getrennten Tagen
            ziffern = {zeile["ziffer"] for zeile in p["leistungen"]}
            assert not [paar for paar in w.ausschluss if set(paar) <= ziffern], index
    assert len(pseudonyme) == ANZAHL


async def test_quartal_und_leistungsdaten_folgen_der_simulierten_uhr(settings, redis):
    uhr = SimClock(factor=1.0, sim_anchor=datetime(2027, 11, 20, 9, 0, tzinfo=UTC).timestamp())
    ctx = make_ctx(settings, redis, clock=uhr)
    try:
        await _schnelles_modell(ctx)
        gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
        for index in range(1, 41):
            entwurf = await gen.build(index, gen.rng_for(index))
            assert entwurf.payload["quartal"] == entwurf.soll["quartal"] == "2027-Q4"
            assert all("2027-10-01" <= z["datum"] <= "2027-12-31" for z in entwurf.payload["leistungen"])
            assert _nachrechnen(entwurf.payload) == _soll_als_funde(entwurf.soll)
    finally:
        ctx.store.close()


# -- Dokumentationsnotiz und Modell -------------------------------------------------------------
def test_prompt_laedt_und_enthaelt_pflichtsatz():
    text, version = load_prompt("gen-abrechnung")
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text


async def test_modell_bekommt_fakten_als_datenblock_und_kein_soll(gen, monkeypatch):
    aufrufe = []
    echt = gen.ctx.llm.call

    async def mitschnitt(**kwargs):
        aufrufe.append(kwargs)
        return await echt(**kwargs)

    monkeypatch.setattr(gen.ctx.llm, "call", mitschnitt)
    for index in range(1, 31):
        entwurf = await gen.build(index, gen.rng_for(index))
        kw = aufrufe[-1]
        assert kw["agent"] == "gen-abrechnung" and kw["output_model"] is Notiz and kw["tier"] == "worker"
        assert kw["case_id"] == f"ABR-{index:06d}" and kw["prompt_version"] == "v1"
        assert not {"temperature", "top_p", "top_k"} & set(kw)
        daten = json.loads(kw["case_data"]["abrechnungsfakten"])
        assert daten == notiz_fakten(entwurf.payload)
        assert not {"fehler", "soll", "marker", "korrekt_abrechenbar", "pseudonym"} & set(daten)
        for zeile in entwurf.payload["leistungen"]:  # Fallinhalt steht nur im Datenblock
            assert zeile["ziffer"] not in kw["system"] and zeile["ziffer"] not in kw["instruction"]
        assert entwurf.payload["dokumentation"] == notiz_aus_bausteinen(daten)
    protokoll = gen.ctx.store.query("SELECT agent, mode, status, case_id FROM llm_calls")
    assert len(protokoll) == 30 and {(r["agent"], r["mode"], r["status"]) for r in protokoll} == {
        ("gen-abrechnung", "mock", "ok")
    }


@pytest.mark.parametrize(
    "text",
    [
        "Die Ziffer wurde falsch abgerechnet, bitte korrigieren und erneut einreichen.",
        "Behandlungsfall mit Leistung 90001. Die Abrechnung enthält einen Fehler bei der Ziffer.",
        "Behandlungsfall dokumentiert, zusätzlich wurde die Ziffer 91234 am selben Tag erbracht.",
        "Behandlungsfall dokumentiert. Diagnose E11.9 wurde ergänzend in der Akte festgehalten.",
        "Behandlungsfall dokumentiert. Bekannt ist außerdem Asthma seit der Kindheit laut Akte.",
        "Frau Beispiel stellte sich im Quartal mehrfach zur Kontrolle in der Praxis vor.",
        "Die Leistung ist für dieses Alter unzulässig und wurde trotzdem doppelt erfasst.",
        "Zu kurz.",
        "Behandlungsfall dokumentiert. " + "Sehr lang. " * 80,
    ],
)
def test_ungeeignete_notiz_wird_erkannt(text):
    fall = _fall([("90001", "2026-01-05", 1)], diagnosen=["I10.9"])
    assert notiz_geeignet("Behandlungsfall im Quartal dokumentiert, Ziffer 90001, Diagnose I10.9.", fall)
    assert not notiz_geeignet(text, fall)


@pytest.mark.parametrize("stoerung", ["verraet_fehler", "fremde_ziffer", "ausgabe_ungueltig"])
async def test_ungeeigneter_freitext_wird_ersetzt_und_markiert(gen, monkeypatch, stoerung):
    async def kaputt(**kwargs):
        if stoerung == "ausgabe_ungueltig":
            raise LLMOutputError("Modell hat ergebnis_melden nicht aufgerufen")
        if stoerung == "verraet_fehler":
            return Notiz(text="Achtung, hier wurde eine Ziffer doppelt abgerechnet, das ist ein Fehler.")
        return Notiz(text="Behandlungsfall dokumentiert, zusätzlich Ziffer 12345 erbracht und erfasst.")

    normal = [await gen.build(index, gen.rng_for(index)) for index in range(1, 11)]
    monkeypatch.setattr(gen.ctx.llm, "call", kaputt)
    for index, erwartet in enumerate(normal, start=1):
        entwurf = await gen.build(index, gen.rng_for(index))
        assert entwurf.marker == [*erwartet.marker, "freitext:ersatz"]
        assert entwurf.soll == erwartet.soll  # das Soll hängt nicht am Modell
        assert entwurf.payload["dokumentation"] == erwartet.payload["dokumentation"]  # Bausteintext
        assert notiz_geeignet(entwurf.payload["dokumentation"], entwurf.payload)


async def test_geeigneter_modelltext_wird_uebernommen(gen, monkeypatch):
    async def modell(**kwargs):
        return Notiz(text="  Die Patientin kam im Quartal zur Behandlung.\nDie Leistungen sind erfasst.  ")

    monkeypatch.setattr(gen.ctx.llm, "call", modell)
    entwurf = await gen.build(1, gen.rng_for(1))
    assert entwurf.payload["dokumentation"] == (
        "Die Patientin kam im Quartal zur Behandlung. Die Leistungen sind erfasst."
    )
    assert "freitext:ersatz" not in entwurf.marker


async def test_modell_nicht_verfuegbar_kein_fall_kein_gold_spaeter_dieselbe_nummer(
    gen, settings, monkeypatch
):
    echt = gen.ctx.llm.call

    async def gedrosselt(**kwargs):
        raise RateLimited("Aufrufrate ausgeschöpft", retry_after=1.0)

    monkeypatch.setattr(gen.ctx.llm, "call", gedrosselt)
    assert await gen.generate_one() is None
    assert gen.ctx.store.query("SELECT case_id FROM cases") == []
    assert read_gold(settings.gold_path) == {}
    assert await gen.ctx.redis.get(counter_key("gen-abrechnung")) is None
    monkeypatch.setattr(gen.ctx.llm, "call", echt)
    assert await gen.generate_one() == "ABR-000001"
    assert list(read_gold(settings.gold_path)) == ["ABR-000001"]
