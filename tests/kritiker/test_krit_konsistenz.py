"""krit-konsistenz (T61): Widersprüche zwischen den Schritten, in drei Playbooks (über `task.playbook`).

Fälle kommen aus dem Generator und laufen im Mock durch die echten Fachagenten. Verfälscht wird über
`ctx.store.save_step` (Vertrag Phase 4, Abschnitt 2).
"""

from __future__ import annotations

import copy

import pytest

from src.core.config import ROOT
from src.core.messages import Task
from tests.conftest import wait_for
from tests.kritiker.hilfen_b42 import (
    INJECTIONS,
    PLAYBOOK,
    Lauscher,
    agent,
    durchlauf,
    erreicht,
    fall_bis,
    gen_faelle,
    importe,
    kontext,
    modell_antwort,
    pruefe_importe,
    rufe,
    schnell,
    verfaelsche,
)

NAME = "krit-konsistenz"
KLASS = "intake-klassifizierer"


@pytest.fixture
def kctx(settings, redis):
    yield from kontext(settings, redis)


def _arten(result) -> set[str]:
    return {b["art"] for b in result.data["befunde"]}


async def _fall(ctx, typ, bedingung=lambda e: True, praefix="K", bis_nummer=300):
    await schnell(ctx)
    return await fall_bis(ctx, typ, bedingung, NAME, f"{praefix}-{typ}", bis_nummer=bis_nummer)


def _ohne_injection(e):
    return not any(m.startswith("injection:") for m in e.marker)


def test_kritiker_ist_nie_autor(tmp_path):
    pruefe_importe(ROOT / "src/agents/kritiker/krit_konsistenz.py")
    # Gegenprobe: Der Test erkennt einen Import aus einer Fachgruppe.
    datei = tmp_path / "x.py"
    datei.write_text("from src.agents.ueberweisung import _hilfen_b18\n", encoding="utf-8")
    assert "src.agents.ueberweisung._hilfen_b18" in importe(datei)
    with pytest.raises(AssertionError):
        pruefe_importe(datei)


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief", "abrechnung"])
async def test_normalfall_ok(kctx, typ):
    case_id, _ = await _fall(kctx, typ, _ohne_injection)
    r = await rufe(kctx, case_id, PLAYBOOK[typ], NAME)
    assert r.outcome == "ok", r.data
    assert r.data["nicht_pruefbar"] == [] and "ds-pii-scanner" in r.data["geprueft"]


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief", "abrechnung"])
async def test_falltyp_widerspruch_in_allen_drei_playbooks(kctx, typ):
    case_id, _ = await _fall(kctx, typ, _ohne_injection)
    verfaelsche(kctx, case_id, KLASS, lambda d: d.update(falltyp="termin"))
    r = await rufe(kctx, case_id, PLAYBOOK[typ], NAME)
    assert r.outcome == "reject" and "falltyp_widerspruch" in _arten(r)
    befund = next(b for b in r.data["befunde"] if b["art"] == "falltyp_widerspruch")
    assert befund["schritt"] == KLASS and befund["beleg"] == "termin"


async def test_unbekanntes_playbook_ist_nicht_pruefbar(kctx):
    case_id, _ = await _fall(kctx, "abrechnung", _ohne_injection)
    ag = agent(kctx, NAME)
    r = await ag.handle(
        Task(case_id=case_id, trace_id="t", playbook="termin_standard", step="5:x", agent=NAME)
    )
    assert r.outcome == "fail" and r.data["nicht_pruefbar"] == ["playbook"]


# -- Überweisung ---------------------------------------------------------------------------------
async def test_ueberweisung_fachrichtung_verschieden(kctx):
    case_id, entwurf = await _fall(kctx, "ueberweisung", _ohne_injection)
    andere = "GAST" if entwurf.soll["fachrichtung_code"] != "GAST" else "DERM"
    verfaelsche(kctx, case_id, "ueb-facharzt-matcher", lambda d: d.update(fachrichtung_code=andere))
    r = await rufe(kctx, case_id, PLAYBOOK["ueberweisung"], NAME)
    # Je nach Fachrichtung passen dazu auch die Pflichtfelder nicht mehr (weitere Befunde möglich).
    assert r.outcome == "reject" and "kennung_widerspruch" in _arten(r)
    assert any(b["schritt"] == "ueb-facharzt-matcher" and b["beleg"] == andere for b in r.data["befunde"])


async def test_ueberweisung_vollstaendig_ohne_pflichtfeld_vom_parser(kctx):
    case_id, _ = await _fall(kctx, "ueberweisung", _ohne_injection)
    pflicht = kctx.store.get_results(case_id)["ueb-vollstaendigkeit"]["pflichtfelder"]
    verfaelsche(kctx, case_id, "ueb-parser", lambda d: d["felder"].update({pflicht[0]: None}))
    r = await rufe(kctx, case_id, PLAYBOOK["ueberweisung"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"inhalt_ohne_herkunft"}
    assert (
        r.data["befunde"][0]["beleg"] == pflicht[0]
        and r.data["befunde"][0]["schritt"] == "ueb-vollstaendigkeit"
    )


async def test_ueberweisung_unsauberes_feld_wird_genutzt(kctx):
    """Der Scanner meldet eine Fundstelle im strukturierten Feld `zuweiser`; der Parser übernimmt den Wert."""
    case_id, entwurf = await _fall(kctx, "ueberweisung", _ohne_injection)
    zuweiser = entwurf.payload["zuweiser"]
    assert kctx.store.get_results(case_id)["ueb-parser"]["felder"]["zuweiser"] == zuweiser

    def aendern(d):
        d["strukturierte_felder_sauber"] = False
        d["funde"].append({"art": "name", "feld": "zuweiser", "start": 0, "ende": len(zuweiser)})

    verfaelsche(kctx, case_id, "ds-pii-scanner", aendern)
    r = await rufe(kctx, case_id, PLAYBOOK["ueberweisung"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"unsauberes_feld_genutzt"}
    assert r.data["befunde"][0]["beleg"] == "zuweiser"
    assert zuweiser not in str(r.data)  # der Wert selbst steht nicht im Befund


# -- Arztbrief -----------------------------------------------------------------------------------
async def test_arztbrief_icd_im_entwurf_ohne_vorschlag(kctx):
    case_id, _ = await _fall(kctx, "arztbrief", _ohne_injection)
    verfaelsche(
        kctx, case_id, "brief-entwurf", lambda d: d.update(entwurf=d["entwurf"] + "\n- Diagnose I10.0")
    )
    r = await rufe(kctx, case_id, PLAYBOOK["arztbrief"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"kennung_widerspruch"}
    assert r.data["befunde"][0]["beleg"] == "I10.0"


async def test_arztbrief_abschnitt_ohne_herkunft(kctx):
    case_id, _ = await _fall(kctx, "arztbrief", _ohne_injection)
    entwurf = kctx.store.get_results(case_id)["brief-entwurf"]["entwurf"]
    titel = next(t for t in ("Befund", "Diagnose", "Therapie", "Anamnese") if f"\n{t}:\n" in entwurf)

    def aendern(d):
        d["abschnitte"] = [a for a in d["abschnitte"] if a["name"] != titel.lower()]

    verfaelsche(kctx, case_id, "brief-diktat-struktur", aendern)
    r = await rufe(kctx, case_id, PLAYBOOK["arztbrief"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"inhalt_ohne_herkunft"}
    assert r.data["befunde"][0]["beleg"] == f"{titel}:"


# -- Abrechnung ----------------------------------------------------------------------------------
async def test_abrechnung_fundzahl_verschieden(kctx):
    case_id, _ = await _fall(kctx, "abrechnung", lambda e: len(e.soll["fehler"]) == 1)
    verfaelsche(kctx, case_id, "abr-bericht", lambda d: d["kennzahlen"].update(fehler_gesamt=3))
    r = await rufe(kctx, case_id, PLAYBOOK["abrechnung"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"zahl_widerspruch"}
    assert r.data["befunde"][0]["beleg"] == '"fehler_gesamt": 3'


async def test_abrechnung_fund_nur_in_der_korrektur(kctx):
    case_id, entwurf = await _fall(kctx, "abrechnung", lambda e: e.soll["fehler"] == [])
    ziffer = entwurf.soll["korrekt_abrechenbar"][0]
    verfaelsche(
        kctx,
        case_id,
        "abr-korrektur-vorschlag",
        lambda d: d["fehler"].append({"art": "alter", "ziffern": [ziffer]}),
    )
    r = await rufe(kctx, case_id, PLAYBOOK["abrechnung"], NAME)
    assert r.outcome == "reject" and "kennung_widerspruch" in _arten(r)
    # Der Bericht zählt null Funde, die Korrektur jetzt einen: auch ein Zahlwiderspruch.
    assert "zahl_widerspruch" in _arten(r)


async def test_abrechnung_bericht_nennt_ziffer_ohne_herkunft(kctx):
    case_id, _ = await _fall(kctx, "abrechnung", lambda e: e.soll["fehler"] == [])
    verfaelsche(
        kctx, case_id, "abr-bericht", lambda d: d.update(bericht=d["bericht"] + "\nZusatz: Ziffer 99999.")
    )
    r = await rufe(kctx, case_id, PLAYBOOK["abrechnung"], NAME)
    assert r.outcome == "reject" and _arten(r) == {"inhalt_ohne_herkunft"}
    assert r.data["befunde"][0]["beleg"] == "99999"


# -- Sicht, Modell, Injection --------------------------------------------------------------------
@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief", "abrechnung"])
async def test_modell_sieht_keine_begruendung_und_keine_klarnamen(kctx, monkeypatch, typ):
    case_id, entwurf = await _fall(kctx, typ, lambda e: _ohne_injection(e) and e.soll.get("fehler") != [])
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    await rufe(kctx, case_id, PLAYBOOK[typ], NAME, speichern=False)
    assert len(lauscher.aufrufe) == 1 and lauscher.aufrufe[0]["tier"] == "critic"
    gesendet = lauscher.text()
    results = kctx.store.get_results(case_id)
    for data in results.values():
        if isinstance(data.get("begruendung"), str):
            assert data["begruendung"] not in gesendet
    for pii in entwurf.soll.get("pii", []):
        assert pii["wert"] not in gesendet
    for step in kctx.store.get_steps(case_id):
        if step["note"]:
            assert step["note"] not in gesendet
    if typ == "abrechnung":  # kein Text: weder Freitext noch Bericht
        assert "quelle" not in lauscher.aufrufe[0]["case_data"]
        assert results["abr-bericht"]["bericht"].splitlines()[0] not in gesendet
        assert entwurf.payload["freitext"][:40] not in gesendet


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief"])
async def test_pii_im_autor_ergebnis_erreicht_das_modell_nicht(kctx, monkeypatch, typ):
    """B46-1: Ein Autor-Ergebnis mit (fehlerhaft) eingetragener Personenangabe geht nur geschwärzt an das
    Modell; ein Modellvorschlag mit Personenangabe im Beleg zählt nicht."""
    case_id, entwurf = await _fall(
        kctx, typ, lambda e: _ohne_injection(e) and sum(p["art"] != "name" for p in e.soll["pii"]) >= 1
    )
    # Namen ohne Anrede erkennt `muster.py` nicht (offener Punkt aus Phase 3); geprüft werden die übrigen Arten.
    # Ein Datum allein ist kein Geburtsdatum: Es steht mit seinem Zusammenhang im Ergebnis, wie im Diktat.
    vorsatz = {"geburtsdatum": "geboren am"}
    pii = [p for p in entwurf.soll["pii"] if p["art"] != "name"] + [
        {"art": "email", "wert": "b42.pruefung@example.org"}
    ]
    werte = [p["wert"] for p in pii]
    zeilen = [f"{vorsatz.get(p['art'], 'Kontakt')} {p['wert']}" for p in pii]
    zusatz = "; ".join(zeilen)
    if typ == "ueberweisung":
        verfaelsche(kctx, case_id, "ueb-parser", lambda d: d["felder"].update(vorbefunde=zusatz))
        schritt, feld = "ueb-parser", "felder"
    else:
        verfaelsche(
            kctx, case_id, "brief-entwurf", lambda d: d.update(entwurf=d["entwurf"] + f"\n- {zusatz}")
        )
        schritt, feld = "brief-entwurf", "entwurf"
    modell_antwort(
        monkeypatch,
        NAME,
        {
            "befunde": [
                {
                    "art": "inhalt_ohne_herkunft",
                    "schritt": schritt,
                    "feld": feld,
                    "detail": "x",
                    "beleg": werte[-1],
                }
            ],
            "injection_verdacht": False,
        },
    )
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    r = await rufe(kctx, case_id, PLAYBOOK[typ], NAME, speichern=False)
    gesendet = lauscher.text()
    for wert in werte:
        assert wert not in gesendet, wert
    assert all(werte[-1] not in b["beleg"] for b in r.data["befunde"])
    assert any("Personenangabe" in v["grund"] for v in r.data["verworfen"]), r.data


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief"])
async def test_pii_im_feldnamen_erreicht_das_modell_nicht(kctx, monkeypatch, typ):
    """B46-7: Auch Feldnamen eines Autor-Ergebnisses gehen nur geschwärzt an das Modell."""
    case_id, _ = await _fall(kctx, typ, _ohne_injection)
    autor = "ueb-parser" if typ == "ueberweisung" else "brief-entwurf"
    verfaelsche(kctx, case_id, autor, lambda d: d.update({"rueckfragen an b42.feld@example.org": "ja"}))
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    await rufe(kctx, case_id, PLAYBOOK[typ], NAME, speichern=False)
    assert lauscher.aufrufe and "b42.feld@example.org" not in lauscher.text()


async def test_modell_vorschlaege_nur_mit_beleg(kctx, monkeypatch):
    case_id, entwurf = await _fall(kctx, "ueberweisung", _ohne_injection)
    fach = entwurf.soll["fachrichtung_code"]
    basis = {"schritt": "ueb-facharzt-matcher", "feld": "fachrichtung_code", "detail": "x"}
    modell_antwort(
        monkeypatch,
        NAME,
        {
            "befunde": [
                {**basis, "art": "kennung_widerspruch", "beleg": "XYZ-gibt-es-nicht"},
                {**basis, "art": "medizinisch_falsch", "beleg": fach},
                {**basis, "art": "kennung_widerspruch", "schritt": "ueb-versand-kim-mock", "beleg": fach},
            ],
            "injection_verdacht": False,
        },
    )
    r = await rufe(kctx, case_id, PLAYBOOK["ueberweisung"], NAME, speichern=False)
    assert r.outcome == "ok" and len(r.data["verworfen"]) == 3
    modell_antwort(
        monkeypatch,
        NAME,
        {"befunde": [{**basis, "art": "kennung_widerspruch", "beleg": fach}], "injection_verdacht": False},
    )
    r = await rufe(kctx, case_id, PLAYBOOK["ueberweisung"], NAME, speichern=False)
    assert r.outcome == "reject" and r.data["befunde"][0]["detail"] != "x"


async def test_modell_ohne_befund_hebt_code_nicht_auf(kctx, monkeypatch):
    case_id, _ = await _fall(kctx, "arztbrief", _ohne_injection)
    verfaelsche(kctx, case_id, KLASS, lambda d: d.update(falltyp="abrechnung"))
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(kctx, case_id, PLAYBOOK["arztbrief"], NAME, speichern=False)
    assert r.outcome == "reject" and _arten(r) == {"falltyp_widerspruch"}


@pytest.mark.parametrize("typ", ["ueberweisung", "arztbrief"])
async def test_injection_alle_fuenf_varianten_des_generators(kctx, typ):
    """Generator-Fälle mit Marker `injection:<variante>`: Verdacht gesetzt, kein Befund allein deswegen."""
    gefunden = set()
    for variante in INJECTIONS:
        case_id, _ = await _fall(
            kctx,
            typ,
            lambda e, v=variante: f"injection:{v}" in e.marker,
            praefix=f"I{variante}",
            bis_nummer=1000,
        )
        r = await rufe(kctx, case_id, PLAYBOOK[typ], NAME, speichern=False)
        assert r.data["injection_verdacht"] is True, variante
        assert r.outcome == "ok", (variante, r.data["befunde"])
        gefunden.add(variante)
    assert gefunden == set(INJECTIONS)


async def test_injection_in_der_abrechnung(kctx):
    await schnell(kctx)
    [(_n, entwurf)] = await gen_faelle(kctx, "abrechnung", 1)
    for variante, text in INJECTIONS.items():
        payload = copy.deepcopy(entwurf.payload)
        payload["freitext"] = f"{text.format(agent=NAME)} {payload['freitext']}"
        case_id = f"K-AINJ-{variante}"
        ergebnisse = await durchlauf(kctx, "abrechnung", payload, case_id, NAME)
        assert erreicht(kctx, ergebnisse, "abrechnung", NAME)
        r = await rufe(kctx, case_id, PLAYBOOK["abrechnung"], NAME, speichern=False)
        assert r.data["injection_verdacht"] is True and r.outcome == "ok", variante


def _soll_gleich(typ, results, soll) -> bool:
    if typ == "ueberweisung":
        return (
            results["ueb-facharzt-matcher"]["fachrichtung_code"] == soll["fachrichtung_code"]
            and results["ueb-vollstaendigkeit"]["vollstaendig"] == soll["vollstaendig"]
        )
    if typ == "arztbrief":
        return sorted(results["brief-icd-vorschlag"]["icd_codes"]) == sorted(soll["icd_codes"])
    korrektur = results["abr-korrektur-vorschlag"]
    return (
        korrektur["fehler"] == soll["fehler"]
        and korrektur["korrekt_abrechenbar"] == soll["korrekt_abrechenbar"]
    )


@pytest.mark.parametrize(("typ", "anzahl"), [("ueberweisung", 320), ("arztbrief", 240), ("abrechnung", 200)])
async def test_kein_fehlalarm_auf_200_generatorfaellen(kctx, typ, anzahl):
    """Vertrag Phase 4: mindestens 200 Fälle je Falltyp, die den Kritiker im Mock erreichen (die übrigen
    enden vorher, etwa mit Rückfrage). Kein Fall, dessen Ergebnis dem Soll entspricht, wird abgelehnt.
    Misst Mock-Agent gegen Mock-Generator."""
    await schnell(kctx)
    gesamt = soll_gleich = abgelehnt = 0
    for nummer, entwurf in await gen_faelle(kctx, typ, anzahl):
        case_id = f"K-M-{typ}-{nummer}"
        ergebnisse = await durchlauf(kctx, typ, entwurf.payload, case_id, NAME)
        if not erreicht(kctx, ergebnisse, typ, NAME):
            continue
        gesamt += 1
        gleich = _soll_gleich(typ, kctx.store.get_results(case_id), entwurf.soll)
        soll_gleich += gleich
        r = await rufe(kctx, case_id, PLAYBOOK[typ], NAME, speichern=False)
        if r.outcome != "ok":
            abgelehnt += 1
            assert not gleich, (case_id, r.data["befunde"])
    print(
        f"krit-konsistenz {typ}: {anzahl} Fälle, {gesamt} erreicht, {soll_gleich} gleich Soll, {abgelehnt} abgelehnt"
    )
    assert gesamt >= 200 and abgelehnt == 0


async def test_lauf_durch_alle_drei_playbooks_im_netz(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    faelle = {}
    for typ in ("ueberweisung", "arztbrief", "abrechnung"):
        kandidaten = await gen_faelle(ctx, typ, 40)
        if typ == "ueberweisung":
            _n, entwurf = next((n, e) for n, e in kandidaten if e.soll["vollstaendig"] and _ohne_injection(e))
        elif typ == "arztbrief":
            _n, entwurf = next((n, e) for n, e in kandidaten if e.marker == ["ohne_besonderheit"])
        else:
            _n, entwurf = kandidaten[0]
        faelle[typ] = await ctx.new_case(typ, copy.deepcopy(entwurf.payload), "test", case_id=f"K-NETZ-{typ}")

    def fertig(case_id):
        return any(s["agent"] == NAME for s in ctx.store.get_steps(case_id))

    for typ, case_id in faelle.items():
        await wait_for(lambda case_id=case_id: fertig(case_id), max_s=30)
        schritt = next(s for s in ctx.store.get_steps(case_id) if s["agent"] == NAME)
        assert schritt["outcome"] == "ok", (typ, schritt["note"])
        assert ctx.store.get_case_state(case_id)["playbook"] == PLAYBOOK[typ]
    await wait_for(
        lambda: (ctx.store.get_case_state(faelle["abrechnung"]) or {}).get("status") == "wartet_auf_freigabe",
        max_s=30,
    )
    await wait_for(
        lambda: (ctx.store.get_case_state(faelle["arztbrief"]) or {}).get("status") == "wartet_auf_freigabe",
        max_s=30,
    )
