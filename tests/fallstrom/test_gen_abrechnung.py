"""gen-abrechnung: Reproduzierbarkeit, Gold, Fehlerarten und unabhängige Nachrechnung des Solls.

Das Soll wird auf drei getrennten Wegen nachgerechnet: `pruefe_fall` (im Modul), `_nachrechnen`
(eigene Umsetzung in diesem Test) und `_nachrechnen_mit_tools` (über die Lookup-Tools der
Wissensbasis, die auch die Agenten der Phase 3 benutzen).
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from src.agents.fallstrom import gen_abrechnung as ga
from src.agents.fallstrom.basis import counter_key, read_gold
from src.agents.fallstrom.gen_abrechnung import (
    ARTEN,
    UNBEKANNTE_ZIFFERN,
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
from src.knowledge.schema import connect
from src.knowledge.tools import (
    alter_geschlecht_pruefen,
    ausschluss_pruefen,
    diagnose_pruefen,
    ebm_lookup,
    icd_lookup,
)
from tests.conftest import make_ctx

ANZAHL = 600
ZEITFELDER = ("eingang_sim",)
Funde = list[tuple[str, tuple[str, ...]]]


async def _schnelles_modell(ctx) -> None:
    """Der Token-Bucket (5 Aufrufe/s) würde 600 Mock-Aufrufe bremsen; hier geht es nicht um ihn."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # Obergrenze des Kerns für den Test anheben
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


@pytest.fixture
async def gen(ctx):
    await _schnelles_modell(ctx)
    return GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))


async def _baue_viele(gen, anzahl: int = ANZAHL):
    return [await gen.build(index, gen.rng_for(index)) for index in range(1, anzahl + 1)]


def _ohne_zeit(payload: dict) -> dict:
    return {key: value for key, value in payload.items() if key not in ZEITFELDER}


def _sortiert(funde: Funde) -> Funde:
    return sorted(funde, key=lambda fund: (ARTEN.index(fund[0]), fund[1]))


def _nachrechnen(payload: dict) -> Funde:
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
        ueber_grenze = regel["max_pro_quartal"] is not None and gesamt > regel["max_pro_quartal"]
        if ueber_grenze or len(tage) != len(set(tage)):
            funde.append(("doppelabrechnung", (ziffer,)))
        obergrenze = regel["max_alter"] if regel["max_alter"] is not None else 200
        if not (regel["min_alter"] or 0) <= alter <= obergrenze:
            funde.append(("alter", (ziffer,)))
        if regel["geschlecht"] and regel["geschlecht"] != payload["geschlecht"]:
            funde.append(("geschlecht", (ziffer,)))
        if regel["diagnose_pflicht"] == 1:
            praefixe = w.praefixe.get(ziffer, ())
            if not [d for d in payload["diagnosen"] if d.startswith(tuple(praefixe))]:
                funde.append(("diagnose_fehlt", (ziffer,)))
    return _sortiert(funde)


def _nachrechnen_mit_tools(payload: dict) -> Funde:
    """Dritter Weg: nur über die Lookup-Tools (Vertrag 1.3), ohne `wissen()`.
    Ausschluss je Behandlungstag, Alter/Geschlecht und Diagnosepflicht je Ziffer, unbekannte Ziffer
    und Mengengrenze über `ebm_lookup`. Die Tools trennen Alter und Geschlecht nur im Text der
    Gründe; daran wird die Fehlerart abgelesen."""
    funde: set[tuple[str, tuple[str, ...]]] = set()
    je_tag: dict[str, list[str]] = defaultdict(list)
    for zeile in payload["leistungen"]:
        je_tag[zeile["datum"]].append(zeile["ziffer"])
    for ziffern in je_tag.values():
        ergebnis = ausschluss_pruefen(ziffern)
        assert "fehler" not in ergebnis, ergebnis
        for konflikt in ergebnis["konflikte"]:
            funde.add(("ausschluss", (konflikt["code_a"], konflikt["code_b"])))
    for ziffer in sorted({zeile["ziffer"] for zeile in payload["leistungen"]}):
        regel = ebm_lookup(ziffer)
        if not regel["gefunden"]:
            funde.add(("unbekannte_ziffer", (ziffer,)))
            continue
        gesamt = sum(z["anzahl"] for z in payload["leistungen"] if z["ziffer"] == ziffer)
        zweimal_am_tag = any(ziffern.count(ziffer) > 1 for ziffern in je_tag.values())
        if (regel["max_pro_quartal"] is not None and gesamt > regel["max_pro_quartal"]) or zweimal_am_tag:
            funde.add(("doppelabrechnung", (ziffer,)))
        person = alter_geschlecht_pruefen(ziffer, payload["alter"], payload["geschlecht"])
        assert person["gefunden"] and person["art"] == "ebm", person
        assert person["zulaessig"] == (not person["gruende"])
        for grund in person["gruende"]:
            assert grund.startswith(("Alter ", "Geschlecht ")), grund
            funde.add(("alter" if grund.startswith("Alter ") else "geschlecht", (ziffer,)))
        diagnose = diagnose_pruefen(ziffer, payload["diagnosen"])
        assert diagnose["gefunden"] and diagnose["unbekannt"] == [], diagnose
        if diagnose["pflicht"] and not diagnose["erfuellt"]:
            funde.add(("diagnose_fehlt", (ziffer,)))
    return _sortiert(list(funde))


def _soll_als_funde(soll: dict) -> Funde:
    return [(eintrag["art"], tuple(eintrag["ziffern"])) for eintrag in soll["fehler"]]


# -- Regeldaten ------------------------------------------------------------------------------
def test_wissen_stammt_vollstaendig_aus_der_wissensbasis():
    conn, w = connect(), wissen()

    def zeilen(sql: str) -> list[dict]:
        return [dict(zeile) for zeile in conn.execute(sql)]

    assert w.ebm == {z["code"]: z for z in zeilen("SELECT * FROM ebm")}
    assert w.icd == {z["code"]: z for z in zeilen("SELECT * FROM icd")}
    assert w.fachrichtung == {z["code"]: z for z in zeilen("SELECT * FROM fachrichtung")}
    assert w.standort == {z["code"]: z for z in zeilen("SELECT * FROM standort")}
    assert w.ausschluss == {(z["code_a"], z["code_b"]) for z in zeilen("SELECT * FROM ebm_ausschluss")}
    praefixe = defaultdict(set)
    for zeile in zeilen("SELECT * FROM ebm_diagnose"):
        praefixe[zeile["ebm_code"]].add(zeile["icd_praefix"])
    assert {code: set(werte) for code, werte in w.praefixe.items()} == dict(praefixe)
    je_fach = defaultdict(set)
    for zeile in zeilen("SELECT * FROM standort_fachrichtung"):
        je_fach[zeile["fachrichtung_code"]].add(zeile["standort_code"])
    assert {code: set(werte) for code, werte in w.standorte_je_fach.items()} == dict(je_fach)
    # sortiert gelesen: Die Zufallsfolge hängt nicht an der Reihenfolge der Quelldateien.
    for tabelle in (w.ebm, w.icd, w.fachrichtung, w.standort):
        assert list(tabelle) == sorted(tabelle)
    assert wissen() is w  # einmal je Prozess


def test_modul_enthaelt_keine_eigenen_regeldaten():
    quelle = Path(ga.__file__).read_text(encoding="utf-8")
    assert "VORLAEUFIG" not in quelle
    w = wissen()
    for code in list(w.ebm) + list(w.icd):  # kein Code der Wissensbasis steht als Zeichenkette im Modul
        assert f'"{code}"' not in quelle, code


def test_absichtlich_unbekannte_ziffern_stehen_nicht_in_der_wissensbasis():
    assert len(set(UNBEKANNTE_ZIFFERN)) == len(UNBEKANNTE_ZIFFERN) >= 10
    for code in UNBEKANNTE_ZIFFERN:
        assert re.fullmatch(r"\d{5}", code)
        assert code not in wissen().ebm
        assert ebm_lookup(code) == {"gefunden": False, "code": code}
        assert ausschluss_pruefen([code]) == {"konflikte": [], "unbekannt": [code]}


def test_praefixregel_ist_im_datenbestand_eindeutig():
    """`pruefe_fall` vergleicht wie der Vertrag: Code beginnt mit Präfix. Eine strengere Lesart
    (gleich dem Präfix oder Präfix plus Punkt) käme im heutigen Datenbestand zum selben Ergebnis."""
    w = wissen()
    for praefixe in w.praefixe.values():
        for praefix in praefixe:
            for code in w.icd:
                streng = code == praefix or code.startswith(praefix + ".")
                assert code.startswith(praefix) == streng, (praefix, code)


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


HANDBEISPIELE = [
    (_fall([("90010", "2026-01-05", 1), ("90020", "2026-01-05", 1)]), []),
    # Ausschluss je Behandlungstag
    (_fall([("90010", "2026-01-05", 1), ("90011", "2026-01-05", 1)]), [("ausschluss", ("90010", "90011"))]),
    (_fall([("90010", "2026-01-05", 1), ("90011", "2026-01-06", 1)]), []),
    # Doppelabrechnung: über max_pro_quartal oder zweimal am selben Tag
    (_fall([("90020", "2026-01-05", 2)]), [("doppelabrechnung", ("90020",))]),
    (_fall([("90020", "2026-01-05", 1), ("90020", "2026-02-05", 1)]), [("doppelabrechnung", ("90020",))]),
    (_fall([("90010", "2026-01-05", 1), ("90010", "2026-01-05", 1)]), [("doppelabrechnung", ("90010",))]),
    (_fall([("90011", "2026-01-05", 1), ("90011", "2026-01-06", 1)]), []),
    (_fall([("90011", "2026-01-05", 1), ("90011", "2026-01-06", 2)]), [("doppelabrechnung", ("90011",))]),
    (_fall([("90010", "2026-01-05", 5), ("90010", "2026-01-06", 1)]), []),  # ohne Mengengrenze
    # Alter, Grenzen einschließlich
    (_fall([("90100", "2026-01-05", 1)], alter=17), []),
    (_fall([("90100", "2026-01-05", 1)], alter=18), [("alter", ("90100",))]),
    (_fall([("90120", "2026-01-05", 1)], alter=35), []),
    (_fall([("90120", "2026-01-05", 1)], alter=34), [("alter", ("90120",))]),
    # Geschlecht
    (_fall([("96000", "2026-01-05", 1)], geschlecht="w"), []),
    (_fall([("96000", "2026-01-05", 1)], geschlecht="m"), [("geschlecht", ("96000",))]),
    # Diagnosepflicht
    (_fall([("91011", "2026-01-05", 1)], diagnosen=["I25.9"]), []),
    (_fall([("91011", "2026-01-05", 1)], diagnosen=["J45.9"]), [("diagnose_fehlt", ("91011",))]),
    (_fall([("91011", "2026-01-05", 1)]), [("diagnose_fehlt", ("91011",))]),
    # unbekannte Ziffer: nur als unbekannt gemeldet
    (_fall([("99001", "2026-01-05", 3)]), [("unbekannte_ziffer", ("99001",))]),
    (
        _fall([("99001", "2026-01-05", 1), ("99001", "2026-01-05", 1)]),
        [("unbekannte_ziffer", ("99001",))],
    ),
    # mehrere Regeln zugleich
    (
        _fall([("97010", "2026-01-05", 1), ("97020", "2026-01-05", 1)], geschlecht="w", alter=30),
        [
            ("ausschluss", ("97010", "97020")),
            ("alter", ("97010",)),
            ("geschlecht", ("97010",)),
            ("geschlecht", ("97020",)),
            ("diagnose_fehlt", ("97020",)),
        ],
    ),
]


@pytest.mark.parametrize(("fall", "erwartet"), HANDBEISPIELE)
def test_pruefe_fall_an_handbeispielen(fall, erwartet):
    assert [(f["art"], tuple(f["ziffern"])) for f in pruefe_fall(fall)] == erwartet
    assert _nachrechnen(fall) == erwartet
    assert _nachrechnen_mit_tools(fall) == erwartet  # die Tools urteilen gleich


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
        assert set(soll) == {"falltyp", "quartal", "fehler", "korrekt_abrechenbar", "pii"}
        assert soll["pii"] == []  # Vertrag, Nachtrag nach Prüfung B13
        assert soll["falltyp"] == "abrechnung" and soll["quartal"] == ga.vorquartal(ctx.clock.quarter())
        erwartete_marker = [f"fehler:{f['art']}" for f in soll["fehler"]] or ["ohne_besonderheit"]
        assert zeile["marker"] == erwartete_marker
        payload = ctx.store.get_case(cid)["payload"]
        assert _nachrechnen(payload) == _soll_als_funde(soll)  # Gold passt zum gespeicherten Fall
        assert _nachrechnen_mit_tools(payload) == _soll_als_funde(soll)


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
    # dieselbe Auszählung wie `python -m src.agents.fallstrom.gen_abrechnung 600`
    zaehlung = ga.verteilung(ANZAHL, gen.ctx.clock.quarter())
    assert zaehlung["je_art"] == {art: arten[art] for art in ARTEN}
    assert (zaehlung["fehlerfrei"], zaehlung["ein_fehler"], zaehlung["zwei_fehler"]) == (
        je_anzahl[0],
        je_anzahl[1],
        je_anzahl[2],
    )


async def test_600_faelle_lookup_tools_finden_genau_die_markierten_fehler(gen):
    """Unabhängiger Nachweis über die Lookup-Tools: je Fall genau die Fehler des Solls. Zusätzlich
    gilt für jeden Fall, auch für fehlerhafte: Jede bekannte Ziffer gehört zur Fachrichtung des
    Falls oder ist fachübergreifend, jede Diagnose ist bekannt und passt zu Alter und Geschlecht."""
    abweichungen = []
    for index, entwurf in enumerate(await _baue_viele(gen), start=1):
        payload = entwurf.payload
        mit_tools = _nachrechnen_mit_tools(payload)
        assert mit_tools == _soll_als_funde(entwurf.soll), index
        eigene = [(f["art"], tuple(f["ziffern"])) for f in pruefe_fall(payload)]
        if mit_tools != eigene:  # Tools und Prüffunktion urteilen verschieden: Befund, nicht angleichen
            abweichungen.append((index, mit_tools, eigene))
        for ziffer in {zeile["ziffer"] for zeile in payload["leistungen"]}:
            regel = ebm_lookup(ziffer)
            if regel["gefunden"]:
                assert regel["fachrichtung_code"] in (None, payload["fachrichtung_code"]), (index, ziffer)
        for code in payload["diagnosen"]:
            assert icd_lookup(code)["gefunden"], (index, code)
            person = alter_geschlecht_pruefen(code, payload["alter"], payload["geschlecht"])
            assert person["art"] == "icd" and person["zulaessig"], (index, code, person)
    assert abweichungen == []


async def test_600_faelle_schon_der_erste_entwurf_stimmt(gen):
    """Das Sicherheitsnetz in `erzeuge_fakten` (verwerfen und neu würfeln) greift mit dem heutigen
    Stand der Wissensbasis nie: Der erste Entwurf je Nummer besteht die Nachrechnung."""
    quartal = gen.ctx.clock.quarter()
    for index in range(1, ANZAHL + 1):
        fakten = ga._baue(gen.rng_for(index), quartal, wissen())
        assert _nachrechnen(fakten.payload) == _soll_als_funde(fakten.soll), index
        assert _nachrechnen_mit_tools(fakten.payload) == _soll_als_funde(fakten.soll), index
        gebaut = ga.erzeuge_fakten(gen.rng_for(index), quartal)
        assert gebaut.payload == fakten.payload and gebaut.soll == fakten.soll


async def test_600_faelle_felder_quartal_und_synthetik(gen):
    w = wissen()
    quartal = ga.vorquartal(gen.ctx.clock.quarter())  # abgerechnet wird das abgeschlossene Vorquartal
    start, tage = quartal_tage(quartal)[0], ga.FENSTER_TAGE
    pseudonyme = set()
    for index, entwurf in enumerate(await _baue_viele(gen), start=1):
        p = entwurf.payload
        assert set(p) == {
            "synthetisch",
            "pseudonym",
            "geburtsjahr",
            "geschlecht",
            "alter",
            "quartal",
            "fachrichtung_code",
            "standort_code",
            "leistungen",
            "diagnosen",
            "freitext",
            "eingang_sim",
        }
        assert p["synthetisch"] is True
        assert re.fullmatch(r"SYN-P-ABR-\d{6}", p["pseudonym"])
        pseudonyme.add(p["pseudonym"])
        assert p["geschlecht"] in ("w", "m")
        assert p["quartal"] == quartal == entwurf.soll["quartal"]
        assert 0 <= p["alter"] <= 110 and p["geburtsjahr"] == start.year - p["alter"]
        assert datetime.fromisoformat(p["eingang_sim"]).tzinfo is not None
        assert max(zeile["datum"] for zeile in p["leistungen"]) < p["eingang_sim"][:10], index  # B13-3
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
        assert unbekannt <= set(UNBEKANNTE_ZIFFERN)
        bekannte = {zeile["ziffer"] for zeile in p["leistungen"]} - unbekannt
        assert bekannte <= set(w.ebm), index
        for ziffer in bekannte:  # Fachrichtung des Falls oder fachübergreifend, auch bei Fehlern
            assert w.ebm[ziffer]["fachrichtung_code"] in (None, p["fachrichtung_code"]), (index, ziffer)
        for code in p["diagnosen"]:  # nur bekannte Diagnosen, die zur Person passen
            zeile = w.icd[code]
            assert zeile["geschlecht"] in (None, p["geschlecht"]), index
            assert (zeile["min_alter"] or 0) <= p["alter"], index
            assert zeile["max_alter"] is None or p["alter"] <= zeile["max_alter"], index
        # Das Soll steht nicht im Fall, auch nicht im Freitext.
        assert notiz_geeignet(p["freitext"], p), index
        assert "freitext:ersatz" not in entwurf.marker
        if not entwurf.soll["fehler"]:  # der Generator setzt ein Ausschlusspaar nur als Fehler ein
            ziffern = {zeile["ziffer"] for zeile in p["leistungen"]}
            assert not [paar for paar in w.ausschluss if set(paar) <= ziffern], index
    assert len(pseudonyme) == ANZAHL


@pytest.mark.parametrize(
    ("jetzt", "quartal", "erster", "letzter"),
    [
        (datetime(2027, 11, 20, 9, 0, tzinfo=UTC), "2027-Q3", "2027-07-01", "2027-09-28"),
        # erster Augenblick eines Quartals: Auch dann liegt jede Leistung vor dem Eingang.
        (datetime(2028, 1, 1, 0, 0, tzinfo=UTC), "2027-Q4", "2027-10-01", "2027-12-29"),
        (datetime(2028, 4, 1, 0, 0, tzinfo=UTC), "2028-Q1", "2028-01-01", "2028-03-30"),  # Schaltjahr
    ],
)
async def test_abgerechnet_wird_das_vorquartal_der_uhr_nie_nach_dem_eingang(
    settings, redis, jetzt, quartal, erster, letzter
):
    """B13-3: Ein Fall, der am Tag X eingeht, enthält keine Leistung nach X. Der Generator rechnet
    deshalb das abgeschlossene Vorquartal der simulierten Uhr ab (erste 90 Tage)."""
    uhr = SimClock(factor=1.0, sim_anchor=jetzt.timestamp())
    ctx = make_ctx(settings, redis, clock=uhr)
    try:
        await _schnelles_modell(ctx)
        gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
        for index in range(1, 41):
            entwurf = await gen.build(index, gen.rng_for(index))
            p = entwurf.payload
            assert p["quartal"] == entwurf.soll["quartal"] == quartal
            assert all(erster <= z["datum"] <= letzter for z in p["leistungen"])
            assert max(z["datum"] for z in p["leistungen"]) < p["eingang_sim"][:10]
            assert _nachrechnen(p) == _soll_als_funde(entwurf.soll)
            assert _nachrechnen_mit_tools(p) == _soll_als_funde(entwurf.soll)
    finally:
        ctx.store.close()


def test_vorquartal():
    assert [ga.vorquartal(q) for q in ("2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4")] == [
        "2025-Q4",
        "2026-Q1",
        "2026-Q2",
        "2026-Q3",
    ]


def test_fall_n_haengt_nur_in_den_zeitfeldern_am_quartal(gen):
    """B13-7: Über acht Quartale (verschieden lang, mit Schaltjahr) ist Fall n derselbe bis auf
    Quartal, Geburtsjahr und die Daten; auch der Abstand jedes Leistungstags zum Quartalsbeginn."""
    quartale = [f"{jahr}-Q{nummer}" for jahr in (2026, 2028) for nummer in (1, 2, 3, 4)]
    for index in range(1, ANZAHL + 1):
        bilder = set()
        for quartal in quartale:
            fakten = ga.erzeuge_fakten(gen.rng_for(index), quartal)
            start = quartal_tage(quartal)[0]
            p = dict(fakten.payload)
            assert p.pop("quartal") == quartal and p.pop("geburtsjahr") == start.year - p["alter"]
            p["leistungen"] = [
                (z["ziffer"], (date.fromisoformat(z["datum"]) - start).days, z["anzahl"])
                for z in p["leistungen"]
            ]
            soll = {key: value for key, value in fakten.soll.items() if key != "quartal"}
            bilder.add(json.dumps([p, soll, fakten.marker], sort_keys=True))
        assert len(bilder) == 1, index


# -- Sicherheitsnetz in erzeuge_fakten (B13-12, Mutation A5) -------------------------------------
def test_sicherheitsnetz_verwirft_entwurf_dessen_soll_nicht_zur_nachrechnung_passt(monkeypatch):
    """Weicht die unabhängige Prüfung vom gewollten Soll ab, wird der Entwurf verworfen und neu gebaut.
    Mit dem heutigen Datenstand kommt das nicht vor; deshalb liefert hier ein gestellter `_baue`
    zuerst zwei Entwürfe mit falschem Soll."""
    echt = ga._baue
    aufrufe = []

    def gestellt(rng, quartal, w):
        fakten = echt(rng, quartal, w)
        aufrufe.append(fakten)
        if len(aufrufe) <= 2:  # Soll behauptet einen Fehler mehr, als im Fall steckt
            falsch = [*fakten.soll["fehler"], {"art": "unbekannte_ziffer", "ziffern": ["99001"]}]
            return replace(fakten, soll={**fakten.soll, "fehler": falsch})
        return fakten

    monkeypatch.setattr(ga, "_baue", gestellt)
    ergebnis = ga.erzeuge_fakten(ga.random.Random("netz"), "2026-Q1")
    assert len(aufrufe) == 3 and ergebnis is aufrufe[2]
    assert _nachrechnen(ergebnis.payload) == _soll_als_funde(ergebnis.soll)


def test_sicherheitsnetz_gibt_nach_allen_versuchen_auf_statt_falsches_soll_zu_liefern(monkeypatch):
    echt = ga._baue
    aufrufe = []

    def immer_falsch(rng, quartal, w):
        fakten = echt(rng, quartal, w)
        aufrufe.append(1)
        return replace(fakten, soll={**fakten.soll, "fehler": [{"art": "alter", "ziffern": ["00000"]}]})

    monkeypatch.setattr(ga, "_baue", immer_falsch)
    with pytest.raises(RuntimeError, match="7 Versuchen"):
        ga.erzeuge_fakten(ga.random.Random("netz"), "2026-Q1", versuche=7)
    assert len(aufrufe) == 7


# -- korrekt_abrechenbar laut Vertrag (Nachtrag nach Prüfung B13) --------------------------------
async def test_korrekt_abrechenbar_ohne_beide_ziffern_des_paars_und_ohne_die_doppelte_ziffer(gen):
    gesehen = Counter()
    for entwurf in await _baue_viele(gen):
        ziffern = {zeile["ziffer"] for zeile in entwurf.payload["leistungen"]}
        gut = entwurf.soll["korrekt_abrechenbar"]
        assert gut == sorted(set(gut)) and set(gut) <= ziffern
        for fehler in entwurf.soll["fehler"]:
            gesehen[fehler["art"]] += 1
            if fehler["art"] == "ausschluss":
                assert len(fehler["ziffern"]) == 2
            if fehler["art"] == "doppelabrechnung":
                assert len(fehler["ziffern"]) == 1
            assert not set(fehler["ziffern"]) & set(gut), fehler  # keine beanstandete Ziffer bleibt stehen
        beanstandet = {z for fehler in entwurf.soll["fehler"] for z in fehler["ziffern"]}
        assert set(gut) == ziffern - beanstandet  # und nichts Unbeanstandetes fehlt
    assert gesehen["ausschluss"] >= 10 and gesehen["doppelabrechnung"] >= 10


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
        assert entwurf.payload["freitext"] == notiz_aus_bausteinen(daten)
    protokoll = gen.ctx.store.query("SELECT agent, mode, status, case_id FROM llm_calls")
    assert len(protokoll) == 30 and {(r["agent"], r["mode"], r["status"]) for r in protokoll} == {
        ("gen-abrechnung", "mock", "ok")
    }


@pytest.mark.parametrize(
    "text",
    [
        "Die Ziffer wurde falsch abgerechnet, bitte korrigieren und erneut einreichen.",
        "Behandlungsfall mit Leistung 90010. Die Abrechnung enthält einen Fehler bei der Ziffer.",
        "Behandlungsfall dokumentiert, zusätzlich wurde die Ziffer 91010 am selben Tag erbracht.",
        "Behandlungsfall dokumentiert. Diagnose E11.9 wurde ergänzend in der Akte festgehalten.",
        "Frau Beispiel stellte sich im Quartal mehrfach zur Kontrolle in der Praxis vor.",
        "Die Leistung ist für dieses Alter unzulässig und wurde trotzdem doppelt erfasst.",
        "Zu kurz.",
        "Behandlungsfall dokumentiert. " + "Sehr lang. " * 80,
    ],
)
def test_ungeeignete_notiz_wird_erkannt(text):
    fall = _fall([("90010", "2026-01-05", 1)], diagnosen=["I10.9"])
    assert notiz_geeignet("Behandlungsfall im Quartal dokumentiert, Ziffer 90010, Diagnose I10.9.", fall)
    assert not notiz_geeignet(text, fall)


# Die folgenden Tests nennen keine Bezeichnung wörtlich: Sie lesen sie aus der Wissensbasis.
RAHMEN = "Behandlungsfall im Quartal dokumentiert. In der Akte steht dazu: {}."


def test_eigene_diagnose_darf_mit_ihrer_bezeichnung_im_freitext_stehen():
    w = wissen()
    for code, zeile in w.icd.items():
        fall = _fall([("90010", "2026-01-05", 1)], diagnosen=[code])
        kern = ga._kern(zeile["bezeichnung"])
        assert not kern.startswith("Beispiel"), code  # die Kennzeichnung gehört nicht in den Freitext
        assert notiz_geeignet(RAHMEN.format(f"{code}, {kern}"), fall), code
        for wort in ga.kennwoerter()[code]:
            assert notiz_geeignet(RAHMEN.format(wort), fall), (code, wort)


def test_fremde_diagnose_wird_an_bezeichnung_oder_kennwort_erkannt():
    """Für jedes Paar (Diagnose des Falls, fremde Diagnose): Die ganze fremde Bezeichnung und jedes
    ihrer kennzeichnenden Wörter machen den Text ungeeignet, sofern das Wort nicht auch zur eigenen
    Diagnose gehört. Die Vorsilbe „Beispiel:“ spielt keine Rolle."""
    w, kenn = wissen(), ga.kennwoerter()
    assert set(kenn) == set(w.icd)
    assert all("beispiel" not in woerter for woerter in kenn.values())
    geprueft = 0
    for eigener in w.icd:
        fall = _fall([("90010", "2026-01-05", 1)], diagnosen=[eigener])
        eigene_woerter = ga._woerter(ga._kern(w.icd[eigener]["bezeichnung"]), ga._MIN_KURZ)
        for fremder, zeile in w.icd.items():
            if fremder == eigener:
                continue
            assert not notiz_geeignet(RAHMEN.format(ga._kern(zeile["bezeichnung"])), fall), (eigener, fremder)
            assert not notiz_geeignet(RAHMEN.format(zeile["bezeichnung"]), fall), (eigener, fremder)
            for wort in kenn[fremder]:
                if not any(ga._wie(wort, eigenes) for eigenes in eigene_woerter):
                    assert not notiz_geeignet(RAHMEN.format(wort.capitalize() + "en"), fall), (eigener, wort)
                    geprueft += 1
    assert geprueft > 1000
    # Jede Diagnose der Wissensbasis hat mindestens ein kennzeichnendes Wort.
    assert [code for code, woerter in kenn.items() if not woerter] == []


def test_grenze_krankheitswort_ausserhalb_der_wissensbasis_wird_nicht_erkannt():
    """Offene Grenze, hier festgehalten statt verschwiegen: Die Prüfung kennt nur die Wörter der
    Wissensbasis. Ein geläufiger Krankheitsname, der in keiner Bezeichnung steht, fällt nicht auf."""
    wort = "Heuschnupfen"
    if any(wort.lower() in zeile["bezeichnung"].lower() for zeile in wissen().icd.values()):
        pytest.skip("Das Wort steht inzwischen in der Wissensbasis")
    fall = _fall([("90010", "2026-01-05", 1)], diagnosen=["I10.9"])
    assert notiz_geeignet(RAHMEN.format(wort), fall)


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
        assert entwurf.payload["freitext"] == erwartet.payload["freitext"]  # Bausteintext
        assert notiz_geeignet(entwurf.payload["freitext"], entwurf.payload)


async def test_geeigneter_modelltext_wird_uebernommen(gen, monkeypatch):
    async def modell(**kwargs):
        return Notiz(text="  Die Patientin kam im Quartal zur Behandlung.\nDie Leistungen sind erfasst.  ")

    monkeypatch.setattr(gen.ctx.llm, "call", modell)
    entwurf = await gen.build(1, gen.rng_for(1))
    assert entwurf.payload["freitext"] == (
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
