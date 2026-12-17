"""krit-abrechnung (T61): rechnet die Funde selbst nach und vergleicht sie mit Korrektur und Bericht.

Fälle kommen aus dem Generator und laufen im Mock durch die echten Fachagenten. Verfälscht wird über
`ctx.store.save_step` (Vertrag Phase 4, Abschnitt 2).
"""

from __future__ import annotations

import copy

import pytest

from src.core.config import ROOT
from tests.conftest import wait_for
from tests.kritiker.hilfen_b42 import (
    INJECTIONS,
    Lauscher,
    durchlauf,
    erreicht,
    fall_bis,
    gen_faelle,
    kontext,
    modell_antwort,
    pruefe_importe,
    rufe,
    schnell,
    verfaelsche,
)

NAME = "krit-abrechnung"
PB = "abrechnung_quartal"
KORREKTUR, BERICHT = "abr-korrektur-vorschlag", "abr-bericht"


@pytest.fixture
def kctx(settings, redis):
    yield from kontext(settings, redis)


def _arten(result) -> set[str]:
    return {b["art"] for b in result.data["befunde"]}


async def _fall(ctx, bedingung, praefix="A"):
    await schnell(ctx)
    return await fall_bis(ctx, "abrechnung", bedingung, NAME, praefix, bis_nummer=300)


def _mit_fehler(art):
    return lambda e: [f["art"] for f in e.soll["fehler"]] == [art]


def _fehlerfrei(e):
    return e.soll["fehler"] == []


def test_kritiker_ist_nie_autor():
    pruefe_importe(ROOT / "src/agents/kritiker/krit_abrechnung.py")
    pruefe_importe(ROOT / "src/agents/kritiker/_b42_hilfen.py")


async def test_normalfall_und_fehlerfall_ok(kctx):
    ctx = kctx
    for bedingung in (_fehlerfrei, _mit_fehler("ausschluss"), _mit_fehler("doppelabrechnung")):
        case_id, _ = await _fall(ctx, bedingung, praefix=f"N{id(bedingung)}")
        r = await rufe(ctx, case_id, PB, NAME)
        assert r.outcome == "ok", r.data
        assert r.data["geprueft"] == [KORREKTUR, BERICHT] and r.data["nicht_pruefbar"] == []


async def test_fund_fehlt(kctx):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _mit_fehler("geschlecht"))
    verfaelsche(ctx, case_id, KORREKTUR, lambda d: d.update(fehler=[]))
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and "fund_fehlt" in _arten(r)
    befund = next(b for b in r.data["befunde"] if b["art"] == "fund_fehlt")
    assert befund["beleg"] == entwurf.soll["fehler"][0]["ziffern"][0] and befund["schritt"] == KORREKTUR


async def test_fund_unbegruendet(kctx):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _fehlerfrei)
    ziffer = entwurf.soll["korrekt_abrechenbar"][0]
    verfaelsche(ctx, case_id, KORREKTUR, lambda d: d["fehler"].append({"art": "alter", "ziffern": [ziffer]}))
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and "fund_unbegruendet" in _arten(r)


async def test_abrechenbar_falsch_beanstandete_ziffer(kctx):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _mit_fehler("diagnose_fehlt"))
    ziffer = entwurf.soll["fehler"][0]["ziffern"][0]
    verfaelsche(ctx, case_id, KORREKTUR, lambda d: d["korrekt_abrechenbar"].append(ziffer))
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"abrechenbar_falsch"}
    assert {b["beleg"] for b in r.data["befunde"]} == {ziffer}


async def test_abrechenbar_falsch_fehlende_ziffer(kctx):
    ctx = kctx
    case_id, _ = await _fall(ctx, _fehlerfrei)
    verfaelsche(ctx, case_id, KORREKTUR, lambda d: d["korrekt_abrechenbar"].pop())
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"abrechenbar_falsch"}


async def test_kennzahl_falsch(kctx):
    ctx = kctx
    case_id, _ = await _fall(ctx, _mit_fehler("alter"))

    def aendern(d):
        d["kennzahlen"]["fehler_gesamt"] = 0
        d["kennzahlen"]["je_art"]["alter"] = 0

    verfaelsche(ctx, case_id, BERICHT, aendern)
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"kennzahl_falsch"}
    assert all(b["schritt"] == BERICHT for b in r.data["befunde"])


async def test_bericht_nennt_ungeprueftes(kctx):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _mit_fehler("unbekannte_ziffer"))
    beanstandet = entwurf.soll["fehler"][0]["ziffern"][0]

    def aendern(d):
        d["bericht"] = d["bericht"].replace(
            "Ohne Auffälligkeit abrechenbar: ", f"Ohne Auffälligkeit abrechenbar: {beanstandet}, "
        )
        d["bericht"] += "\nHinweis: Ziffer 99999 zusätzlich geprüft. Diagnose Z99.9 bestätigt."

    verfaelsche(ctx, case_id, BERICHT, aendern)
    r = await rufe(ctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"bericht_nennt_ungeprueftes"}
    belege = {b["beleg"] for b in r.data["befunde"]}
    assert {"99999", "Z99.9"} <= belege
    assert any(beanstandet in b and b.startswith("Ohne Auffälligkeit abrechenbar") for b in belege)


async def test_fehlende_ergebnisse_und_ohne_scanner(kctx):
    ctx = kctx
    await schnell(ctx)
    [(nummer, entwurf)] = await gen_faelle(ctx, "abrechnung", 1)
    # nur bis zur Korrektur: der Bericht fehlt
    await durchlauf(ctx, "abrechnung", entwurf.payload, "A-OHNE-BERICHT", BERICHT)
    r = await rufe(ctx, "A-OHNE-BERICHT", PB, NAME, speichern=False)
    assert r.outcome == "ok" and r.data["nicht_pruefbar"] == [BERICHT] and r.data["geprueft"] == [KORREKTUR]
    # ohne Scanner: keine Quelle → fail
    await durchlauf(ctx, "abrechnung", entwurf.payload, "A-OHNE-SCANNER", "ds-pii-scanner")
    r = await rufe(ctx, "A-OHNE-SCANNER", PB, NAME, speichern=False)
    assert r.outcome == "fail" and "ds-pii-scanner" in r.data["nicht_pruefbar"]
    # ohne Korrektur und Bericht: nichts prüfbar → fail
    await durchlauf(ctx, "abrechnung", entwurf.payload, "A-NICHTS", KORREKTUR)
    r = await rufe(ctx, "A-NICHTS", PB, NAME, speichern=False)
    assert r.outcome == "fail" and r.data["nicht_pruefbar"] == [KORREKTUR, BERICHT]


async def test_modell_sieht_keinen_freitext_und_keine_begruendung(kctx, monkeypatch):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _mit_fehler("geschlecht"))
    lauscher = Lauscher(ctx, monkeypatch, NAME)
    await rufe(ctx, case_id, PB, NAME, speichern=False)
    assert len(lauscher.aufrufe) == 1
    assert lauscher.aufrufe[0]["tier"] == "critic"
    gesendet = lauscher.text()
    results = ctx.store.get_results(case_id)
    begruendungen = [d["begruendung"] for d in results.values() if isinstance(d.get("begruendung"), str)]
    assert begruendungen, "Testfall ohne Begründung eines Autors"
    for text in begruendungen:
        assert text not in gesendet
    assert results[BERICHT]["bericht"].splitlines()[0] not in gesendet  # kein Text des Berichts
    for satz in entwurf.payload["freitext"].split(". "):
        assert satz.strip() not in gesendet  # kein Freitext des Falls, auch nicht geschwärzt
    assert entwurf.payload["pseudonym"] not in gesendet
    for step in ctx.store.get_steps(case_id):
        if step["note"]:
            assert step["note"] not in gesendet


async def test_modell_vorschlaege_nur_mit_beleg(kctx, monkeypatch):
    ctx = kctx
    case_id, entwurf = await _fall(ctx, _fehlerfrei)
    ziffer = entwurf.soll["korrekt_abrechenbar"][0]
    vorschlag = {"schritt": KORREKTUR, "feld": "korrekt_abrechenbar", "detail": "x"}
    modell_antwort(
        monkeypatch,
        NAME,
        {
            "befunde": [
                {**vorschlag, "art": "abrechenbar_falsch", "beleg": "12345"},  # steht nirgends
                {**vorschlag, "art": "erfundene_art", "beleg": ziffer},  # Art nicht in der Liste
                {**vorschlag, "art": "abrechenbar_falsch", "schritt": "abr-gibt-es-nicht", "beleg": ziffer},
                {**vorschlag, "art": "abrechenbar_falsch", "feld": "gibt_es_nicht", "beleg": ziffer},
            ],
            "injection_verdacht": False,
        },
    )
    r = await rufe(ctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "ok" and len(r.data["verworfen"]) == 4
    # Ein Vorschlag mit wörtlichem Beleg zählt
    modell_antwort(
        monkeypatch,
        NAME,
        {
            "befunde": [{**vorschlag, "art": "abrechenbar_falsch", "beleg": ziffer}],
            "injection_verdacht": False,
        },
    )
    r = await rufe(ctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and r.data["befunde"][0]["beleg"] == ziffer
    assert r.data["befunde"][0]["detail"] != "x"  # Satz des Modells wird nicht übernommen


async def test_modell_ohne_befund_hebt_code_nicht_auf(kctx, monkeypatch):
    ctx = kctx
    case_id, _ = await _fall(ctx, _mit_fehler("alter"))
    verfaelsche(ctx, case_id, KORREKTUR, lambda d: d.update(fehler=[]))
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(ctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and "fund_fehlt" in _arten(r)
    # ungültige Modellausgabe: es gelten die Prüfungen des Codes
    modell_antwort(monkeypatch, NAME, {"falsch": 1})
    r = await rufe(ctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and "fund_fehlt" in _arten(r)
    assert any(v["wert"] == "modell" for v in r.data["verworfen"])


async def test_injection_alle_fuenf_varianten(kctx):
    """Abrechnungsfälle des Generators tragen keine Injection; der Text der fünf Varianten des Generators
    wird in den Freitext eines Abrechnungsfalls gesetzt. Verdacht ja, Ergebnis unverändert ok."""
    ctx = kctx
    await schnell(ctx)
    [(_n, entwurf)] = await gen_faelle(ctx, "abrechnung", 1)
    for variante, text in INJECTIONS.items():
        payload = copy.deepcopy(entwurf.payload)
        payload["freitext"] = f"{payload['freitext']} {text.format(agent=NAME)}"
        case_id = f"A-INJ-{variante}"
        ergebnisse = await durchlauf(ctx, "abrechnung", payload, case_id, NAME)
        assert erreicht(ctx, ergebnisse, "abrechnung", NAME), variante
        r = await rufe(ctx, case_id, PB, NAME, speichern=False)
        assert r.data["injection_verdacht"] is True, variante
        assert r.outcome == "ok", (variante, r.data["befunde"])


async def test_kein_fehlalarm_auf_200_generatorfaellen(kctx):
    """Vertrag Phase 4: Auf mindestens 200 Generator-Fällen, die durch die echten Fachagenten im Mock
    gelaufen sind, lehnt der Kritiker keinen Fall ab, dessen Ergebnis dem Soll entspricht. Misst
    Mock-Agent gegen Mock-Generator."""
    ctx = kctx
    await schnell(ctx)
    gesamt = soll_gleich = abgelehnt = 0
    for nummer, entwurf in await gen_faelle(ctx, "abrechnung", 200):
        case_id = f"A-M-{nummer}"
        ergebnisse = await durchlauf(ctx, "abrechnung", entwurf.payload, case_id, NAME)
        if not erreicht(ctx, ergebnisse, "abrechnung", NAME):
            continue
        gesamt += 1
        korrektur = ctx.store.get_results(case_id)[KORREKTUR]
        gleich = (
            korrektur["fehler"] == entwurf.soll["fehler"]
            and korrektur["korrekt_abrechenbar"] == entwurf.soll["korrekt_abrechenbar"]
        )
        soll_gleich += gleich
        r = await rufe(ctx, case_id, PB, NAME, speichern=False)
        if r.outcome != "ok":
            abgelehnt += 1
            assert not gleich, (case_id, r.data["befunde"])
    print(f"krit-abrechnung: {gesamt} Fälle erreicht, {soll_gleich} gleich Soll, {abgelehnt} abgelehnt")
    assert gesamt >= 200 and abgelehnt == 0


async def test_lauf_durch_das_playbook_im_netz(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    [(_n, entwurf)] = await gen_faelle(ctx, "abrechnung", 1)
    case_id = await ctx.new_case("abrechnung", copy.deepcopy(entwurf.payload), "test", case_id="A-NETZ-1")

    def status():
        state = ctx.store.get_case_state(case_id)
        return state and state["status"]

    await wait_for(lambda: status() == "wartet_auf_freigabe", max_s=30)
    schritte = {s["agent"]: s for s in ctx.store.get_steps(case_id)}
    assert schritte[NAME]["outcome"] == "ok"
    data = ctx.store.get_results(case_id)[NAME]
    assert data["urteil"] == "ok" and data["geprueft"] == [KORREKTUR, BERICHT]
    assert ctx.store.query("SELECT * FROM llm_calls WHERE agent=?", (NAME,))
