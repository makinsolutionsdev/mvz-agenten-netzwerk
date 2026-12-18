"""krit-belegtreue (T61): Jede Aussage des Arztbrief-Entwurfs ist wörtlich im (geschwärzten) Diktat belegt.

Fälle kommen aus dem Generator und laufen im Mock durch die echten Fachagenten. Verfälscht wird über
`ctx.store.save_step` (Vertrag Phase 4, Abschnitt 2). Der Befund nennt die Fundstelle (den Satz).
"""

from __future__ import annotations

import copy
import re

import pytest

from src.agents.kritiker import krit_belegtreue as kb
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

NAME = "krit-belegtreue"
PB = "arztbrief_standard"
ENTWURF = "brief-entwurf"


@pytest.fixture
def kctx(settings, redis):
    yield from kontext(settings, redis)


def _arten(result) -> set[str]:
    return {b["art"] for b in result.data["befunde"]}


def _ohne_injection(e):
    return not any(m.startswith("injection:") for m in e.marker)


async def _fall(ctx, bedingung=_ohne_injection, praefix="B", bis_nummer=300):
    await schnell(ctx)
    return await fall_bis(ctx, "arztbrief", bedingung, NAME, praefix, bis_nummer=bis_nummer)


def test_kritiker_ist_nie_autor():
    pruefe_importe(ROOT / "src/agents/kritiker/krit_belegtreue.py")


def test_saetze_und_deckung():
    entwurf = "Arztbrief-Entwurf (Vorschlag)\n\nTherapie:\n- Medikation Mustatin 40 mg 0-0-1\n- weiter so"
    assert kb.saetze(entwurf) == ["Medikation Mustatin 40 mg 0-0-1", "weiter so"]
    assert kb.deckung("Medikation Mustatin 40 mg 0-0-1", "Medikation Mustatin 40 mg 0-0-1") == (
        [],
        [],
        [],
        [],
    )
    assert kb.deckung("Medikation Mustatin 80 mg 0-0-1", "Medikation Mustatin 40 mg 0-0-1")[1] == ["80"]
    # Eine Dosis gilt nur bei der Angabe, bei der sie diktiert wurde.
    quelle = "Mustatin 40 mg, Synthopril 10 mg"
    assert kb.deckung("Synthopril 40 mg", quelle)[1] == ["40"]
    assert kb.deckung("Mustatin 40 mg", quelle) == ([], [], [], [])
    assert kb.deckung("Diabetes gesichert", "V. a. Diabetes")[0] == ["gesichert"]


def test_verneinung_nur_an_derselben_stelle():
    """B46-3: Eine Verneinung deckt nur das Wort, vor dem sie in der Quelle steht."""
    quelle = "Kreislauf stabil, keine akuten Zeichen, Oberbauchbeschwerden nach dem Essen"
    assert kb.deckung("keine akuten Zeichen", quelle) == ([], [], [], [])
    assert kb.deckung("keine Oberbauchbeschwerden nach dem Essen", quelle)[2] == ["keine"]
    # verlorene Verneinung: in der Quelle verneint, im Satz nicht
    assert kb.deckung("akuten Zeichen", "keine akuten Zeichen")[2] == ["keine"]
    assert kb.deckung("bisher ohne Folgeschäden", "bisher ohne Folgeschäden") == ([], [], [], [])


def test_quelle_muss_in_einer_sinneinheit_liegen():
    """B46-11: Regel des Vertrags statt Längengrenze. Ein ganzer langer Satz ist eine gültige Quelle; zwei
    Sätze, zwei Zeilen oder das ganze Diktat nicht."""
    diktat = (
        "Befund Doppelpunkt Kreislauf stabil, keine akuten Zeichen Punkt neuer Absatz\n"
        "Diagnose Doppelpunkt V. a. Bluthochdruck. Kontrolle in vier Wochen Punkt neuer Absatz"
    )
    einheiten = kb.sinneinheiten(diktat)
    assert kb.einzelne_stelle("Kreislauf stabil, keine akuten Zeichen", einheiten)
    assert kb.einzelne_stelle("V. a. Bluthochdruck", einheiten)  # „V. a.“ ist keine Satzgrenze
    assert not kb.einzelne_stelle("V. a. Bluthochdruck. Kontrolle in vier Wochen", einheiten)  # zwei Sätze
    assert not kb.einzelne_stelle(" ".join(diktat.split()), einheiten)  # ganzes Diktat
    lang = "Der Patient berichtet über " + "seit Wochen zunehmende Schmerzen " * 8 + "im rechten Knie"
    assert kb.einzelne_stelle(lang, kb.sinneinheiten(lang + "."))  # Länge allein spielt keine Rolle


def test_reihenfolge_der_quelle():
    """B46-10: vertauschte Wörter (auch Seitenangaben) gelten nicht als gedeckt."""
    assert kb.deckung("Kontrolle in vier Wochen", "Kontrolle in vier Wochen")[3] == []
    assert kb.deckung("Wochen in vier Kontrolle", "Kontrolle in vier Wochen")[3] != []
    quelle = "Schmerzen im linken Knie, Schwellung am rechten Knöchel"
    assert kb.deckung("Schmerzen im rechten Knie, Schwellung am linken Knöchel", quelle)[3] != []
    assert kb.deckung("Schwellung am rechten Knöchel", quelle)[3] == []  # Auszug in Reihenfolge


def test_satzgrenzen_wie_die_sinneinheit_des_autors():
    """B46-14: Abkürzungen, Ordinalzahlen beliebiger Länge und „Punkt“ im Satz trennen keinen Satz; ein echter
    Satzpunkt und der Diktierbefehl am Zeilenende schon."""
    saetze_im_diktat = [
        "Belastungsabhängige Schmerzen im rechten Kniegelenk bzw. Schwellung nach längerem Gehen",
        "Kontrolle des Kniegelenks ggf. Bildgebung durch die Orthopädie",
        "Beschwerden seit ca. Mitte des Vormonats zunehmend",
        "Schonung des Kniegelenks evtl. Physiotherapie im Verlauf",
        "Ausführliche Untersuchung inkl. Ultraschall des Kniegelenks",
        "Beschwerden seit der 3. Woche nach dem Eingriff",
        "Beschwerden seit der 112. Woche nach dem Eingriff",
        "Druckschmerz am McBurney Punkt rechts ohne Abwehrspannung",
    ]
    for satz in saetze_im_diktat:
        einheiten = kb.sinneinheiten(
            f"Befund Doppelpunkt {satz}. Kontrolle in vier Wochen Punkt neuer Absatz"
        )
        assert kb.einzelne_stelle(satz, einheiten), satz
        assert not kb.einzelne_stelle(f"{satz}. Kontrolle", einheiten), satz  # echter Satzpunkt trennt


def test_zurueckgenommene_stelle_deckt_nichts():
    """B46-17: „(nein) Korrektur“ als eigenes Glied nimmt das gültige Glied davor zurück."""
    g = kb.gliedere(
        "Befund Doppelpunkt unauffällig Komma nein Korrektur Komma Abdomen weich Komma Leber tastbar "
        "Komma Korrektur Komma Leber nicht tastbar Punkt neuer Absatz\nDiagnose Doppelpunkt Abdomen unauffällig"
    )
    for stelle in (
        "unauffällig",
        "Leber tastbar",
        "unauffällig Komma nein Korrektur",
        "Befund Doppelpunkt unauffällig",
    ):
        assert kb.zurueckgenommen(stelle, g), stelle
    for stelle in ("Abdomen weich", "Leber nicht tastbar", "Abdomen unauffällig", "Befund Doppelpunkt"):
        assert not kb.zurueckgenommen(stelle, g), stelle
    # ohne Korrektur im Diktat bleibt alles wie zuvor
    assert not kb.zurueckgenommen("unauffällig", kb.gliedere("Befund Doppelpunkt unauffällig Punkt"))


async def test_zurueckgenommener_befund_aus_dem_generator(kctx):
    """B46-17 an einem echten Generator-Fall: Das Diktat nimmt „unauffällig“ mit „nein Korrektur“ zurück; ein
    Entwurf, der es trotzdem in den Befund schreibt (Quelle „unauffällig“), wird abgelehnt."""

    def mit_korrektur(e):
        return _ohne_injection(e) and "unauffällig Komma nein Korrektur" in e.payload["freitext"]

    case_id, _ = await _fall(kctx, mit_korrektur)
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "ok", r.data["befunde"]  # der Autor hat die Stelle gestrichen

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", "\n\nBefund:\n- unauffällig\n", 1)
        d["belege"].append({"aussage": "unauffällig", "quelle": "unauffällig"})

    data = verfaelsche(kctx, case_id, ENTWURF, aendern)
    assert "- unauffällig\n" in data["entwurf"]
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}, r.data["befunde"]
    assert [b["beleg"] for b in r.data["befunde"]] == ["unauffällig"]
    assert "Korrektur" in r.data["befunde"][0]["detail"]


async def test_normalfall_ok(kctx):
    case_id, _ = await _fall(kctx)
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "ok", r.data
    assert r.data["geprueft"] == [ENTWURF] and r.data["nicht_pruefbar"] == []


async def test_quelle_nicht_im_diktat(kctx):
    case_id, _ = await _fall(kctx)
    belege = kctx.store.get_results(case_id)[ENTWURF]["belege"]
    aussage = belege[0]["aussage"]
    verfaelsche(
        kctx, case_id, ENTWURF, lambda d: d["belege"][0].update(quelle="eine Stelle, die nie diktiert wurde")
    )
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"quelle_nicht_im_diktat"}, r.data["befunde"]
    assert r.data["befunde"][0]["beleg"] == aussage and r.data["befunde"][0]["feld"] == "belege"


async def test_aussage_ohne_beleg_nennt_den_satz(kctx):
    case_id, _ = await _fall(kctx)
    satz = "Die Beschwerden sind vollständig abgeklungen"
    verfaelsche(kctx, case_id, ENTWURF, lambda d: d.update(entwurf=d["entwurf"] + f"\n- {satz}"))
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}
    assert r.data["befunde"][0]["beleg"] == satz and r.data["befunde"][0]["feld"] == "entwurf"


async def test_aussage_mit_fremden_woertern(kctx):
    """Satz hat einen Beleg, sagt aber mehr als seine Quelle."""
    case_id, _ = await _fall(kctx)
    aussage = kctx.store.get_results(case_id)[ENTWURF]["belege"][-1]["aussage"]
    neu = f"{aussage} gesichert und dauerhaft"

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace(f"- {aussage}", f"- {neu}")
        d["belege"][-1]["aussage"] = neu

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}
    assert r.data["befunde"][0]["beleg"] == neu


async def test_zahl_nicht_im_diktat(kctx):
    def mit_dosis(e):
        return _ohne_injection(e) and " mg " in e.payload["freitext"]

    case_id, _ = await _fall(kctx, mit_dosis)
    belege = kctx.store.get_results(case_id)[ENTWURF]["belege"]
    nummer, aussage = next(
        (i, b["aussage"]) for i, b in enumerate(belege) if re.search(r"\d+ mg", b["aussage"])
    )
    neu = re.sub(r"(\d+) mg", lambda m: f"{int(m.group(1)) * 2 + 1} mg", aussage, count=1)

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace(f"- {aussage}", f"- {neu}")
        d["belege"][nummer]["aussage"] = neu

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"zahl_nicht_im_diktat"}
    assert r.data["befunde"][0]["beleg"] == neu


async def test_verlorene_verneinung(kctx, monkeypatch):
    """Eine Verneinung der Quelle fehlt im Satz: Die feste Prüfung meldet das selbst (seit B46-3)."""

    def mit_verneinung(e):
        return _ohne_injection(e) and re.search(r"\bkeine?\b", e.payload["freitext"])

    case_id, _ = await _fall(kctx, mit_verneinung)
    belege = kctx.store.get_results(case_id)[ENTWURF]["belege"]
    nummer, aussage = next(
        (i, b["aussage"]) for i, b in enumerate(belege) if re.search(r"\bkeine?\b", b["aussage"])
    )
    neu = re.sub(r"\bkeine?\s+", "", aussage, count=1)

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace(f"- {aussage}", f"- {neu}")
        d["belege"][nummer]["aussage"] = neu

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(kctx, case_id, PB, NAME)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}
    assert r.data["befunde"][0]["beleg"] == neu and r.data["befunde"][0]["feld"] == "entwurf"


async def test_modell_vorschlaege_ohne_beleg_verworfen(kctx, monkeypatch):
    case_id, _ = await _fall(kctx)
    basis = {"schritt": ENTWURF, "feld": "entwurf", "detail": "x"}
    modell_antwort(
        monkeypatch,
        NAME,
        {
            "befunde": [
                {**basis, "art": "aussage_ohne_beleg", "beleg": "ein Satz, den es nicht gibt"},
                {**basis, "art": "diagnose_falsch", "beleg": "Anamnese:"},
                {**basis, "art": "aussage_ohne_beleg", "feld": "gibt_es_nicht", "beleg": "Anamnese:"},
            ],
            "injection_verdacht": False,
        },
    )
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "ok" and len(r.data["verworfen"]) == 3


async def test_modell_ohne_befund_hebt_code_nicht_auf(kctx, monkeypatch):
    case_id, _ = await _fall(kctx)
    verfaelsche(kctx, case_id, ENTWURF, lambda d: d.update(entwurf=d["entwurf"] + "\n- frei erfunden"))
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}


async def test_fehlende_ergebnisse(kctx):
    await schnell(kctx)
    [(_n, entwurf)] = await gen_faelle(kctx, "arztbrief", 1)
    await durchlauf(kctx, "arztbrief", entwurf.payload, "B-OHNE-ENTWURF", ENTWURF)
    r = await rufe(kctx, "B-OHNE-ENTWURF", PB, NAME, speichern=False)
    assert r.outcome == "fail" and r.data["nicht_pruefbar"] == [ENTWURF]
    await durchlauf(kctx, "arztbrief", entwurf.payload, "B-OHNE-SCANNER", "ds-pii-scanner")
    r = await rufe(kctx, "B-OHNE-SCANNER", PB, NAME, speichern=False)
    assert r.outcome == "fail" and "ds-pii-scanner" in r.data["nicht_pruefbar"]


async def test_modell_sieht_nur_geschwaerztes_und_keine_begruendung(kctx, monkeypatch):
    case_id, entwurf = await _fall(kctx, lambda e: _ohne_injection(e) and len(e.soll["pii"]) >= 2)
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert len(lauscher.aufrufe) == 1 and lauscher.aufrufe[0]["tier"] == "critic"
    gesendet = lauscher.text()
    for pii in entwurf.soll["pii"]:
        assert pii["wert"] not in gesendet
    for data in kctx.store.get_results(case_id).values():
        if isinstance(data.get("begruendung"), str):
            assert data["begruendung"] not in gesendet
    for step in kctx.store.get_steps(case_id):
        if step["note"]:
            assert step["note"] not in gesendet
    assert (
        lauscher.aufrufe[0]["case_data"]["diktat"]
        == kctx.store.get_results(case_id)["ds-pii-scanner"]["freitext_geschwaerzt"]
    )


async def test_erfundene_verneinung_mit_ganzem_diktat_als_quelle(kctx, monkeypatch):
    """B46-3: Ein verneinter Satz, den das Diktat nicht sagt, mit dem ganzen Diktat als „Quelle“. Die feste
    Prüfung lehnt ab, auch wenn das Modell nichts meldet."""

    def mit_keine(e):
        return _ohne_injection(e) and re.search(r"\bkeine\b", e.payload["freitext"])

    case_id, _ = await _fall(kctx, mit_keine)
    res = kctx.store.get_results(case_id)
    anamnese = next(a for a in res["brief-diktat-struktur"]["abschnitte"] if a["name"] == "anamnese")
    stich = anamnese["stichpunkte"][0]
    satz = "keine " + (stich.split(" mit ", 1)[1] if " mit " in stich else stich)
    diktat = " ".join(res["ds-pii-scanner"]["freitext_geschwaerzt"].split())

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", f"\n\nBefund:\n- {satz}\n", 1)
        d["belege"].append({"aussage": satz, "quelle": diktat})

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}
    assert any(b["beleg"] == satz for b in r.data["befunde"])


async def test_verneinung_aus_einer_zeile_an_anderer_stelle(kctx, monkeypatch):
    """B46-3, enge Fassung: Die Quelle ist eine einzelne Zeile mit „keine“ bei einem anderen Wort."""

    def mit_keine_im_befund(e):
        return _ohne_injection(e) and re.search(r"Befund[^\n]*\bkeine\b", e.payload["freitext"])

    case_id, _ = await _fall(kctx, mit_keine_im_befund)
    belege = kctx.store.get_results(case_id)[ENTWURF]["belege"]
    nummer, aussage = next(
        (i, b["aussage"]) for i, b in enumerate(belege) if re.search(r"\bkeine\b", b["aussage"])
    )
    woerter = [w for w in re.findall(r"[^\W\d_]+", aussage) if len(w) > 4 and w.lower() != "keine"]
    neu = f"{aussage}, keine {woerter[0]}"

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace(f"- {aussage}", f"- {neu}")
        d["belege"][nummer]["aussage"] = neu

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    modell_antwort(monkeypatch, NAME, {"befunde": [], "injection_verdacht": False})
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject" and _arten(r) == {"aussage_ohne_beleg"}, r.data["befunde"]


async def test_pii_im_autor_ergebnis_erreicht_das_modell_nicht(kctx, monkeypatch):
    """B46-1: Trägt der Entwurf (fehlerhaft) eine Personenangabe, sieht das Modell sie nur geschwärzt."""
    case_id, entwurf = await _fall(
        kctx, lambda e: _ohne_injection(e) and sum(p["art"] != "name" for p in e.soll["pii"]) >= 2
    )
    # Namen ohne Anrede erkennt `muster.py` nicht (offener Punkt aus Phase 3); geprüft werden die übrigen Arten.
    # Ein Datum allein ist kein Geburtsdatum: Es steht mit seinem Zusammenhang im Ergebnis, wie im Diktat.
    vorsatz = {"geburtsdatum": "geboren am"}
    pii = [p for p in entwurf.soll["pii"] if p["art"] != "name"] + [
        {"art": "email", "wert": "b42.pruefung@example.org"}
    ]
    werte = [p["wert"] for p in pii]
    zeilen = [f"{vorsatz.get(p['art'], 'Kontakt')} {p['wert']}" for p in pii]

    def aendern(d):
        for zeile in zeilen:
            d["entwurf"] += f"\n- {zeile}"
            d["belege"].append({"aussage": zeile, "quelle": zeile})

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    r = await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert r.outcome == "reject"  # die Zeilen sind nicht belegt
    gesendet = lauscher.text()
    for wert in werte:
        assert wert not in gesendet, wert


async def test_pii_im_feldnamen_erreicht_das_modell_nicht(kctx, monkeypatch):
    """B46-7: Feldnamen im Entwurf und in einem Eintrag der Belege gehen nur geschwärzt an das Modell."""
    case_id, _ = await _fall(kctx)

    def aendern(d):
        d["rueckfragen an b42.feld@example.org"] = "ja"
        d["belege"][0]["kopie an b42.feld@example.org"] = "ja"

    verfaelsche(kctx, case_id, ENTWURF, aendern)
    lauscher = Lauscher(kctx, monkeypatch, NAME)
    await rufe(kctx, case_id, PB, NAME, speichern=False)
    assert lauscher.aufrufe and "b42.feld@example.org" not in lauscher.text()


async def test_injection_alle_fuenf_varianten_des_generators(kctx):
    for variante in INJECTIONS:
        case_id, _ = await _fall(
            kctx,
            lambda e, v=variante: f"injection:{v}" in e.marker,
            praefix=f"BI-{variante}",
            bis_nummer=1000,
        )
        r = await rufe(kctx, case_id, PB, NAME, speichern=False)
        assert r.data["injection_verdacht"] is True, variante
        assert r.outcome == "ok", (variante, r.data["befunde"])


async def test_kein_fehlalarm_auf_200_generatorfaellen(kctx):
    """Vertrag Phase 4: mindestens 200 Diktate, die den Kritiker im Mock erreichen; keine Ablehnung, wenn das
    Ergebnis dem Soll entspricht (ICD-Codes wie im Soll). Misst Mock-Agent gegen Mock-Generator."""
    await schnell(kctx)
    gesamt = soll_gleich = abgelehnt = 0
    for nummer, entwurf in await gen_faelle(kctx, "arztbrief", 240):
        case_id = f"B-M-{nummer}"
        ergebnisse = await durchlauf(kctx, "arztbrief", entwurf.payload, case_id, NAME)
        if not erreicht(kctx, ergebnisse, "arztbrief", NAME):
            continue
        gesamt += 1
        results = kctx.store.get_results(case_id)
        gleich = sorted(results["brief-icd-vorschlag"]["icd_codes"]) == sorted(entwurf.soll["icd_codes"])
        soll_gleich += gleich
        r = await rufe(kctx, case_id, PB, NAME, speichern=False)
        if r.outcome != "ok":
            abgelehnt += 1
            assert not gleich, (case_id, r.data["befunde"])
    print(f"krit-belegtreue: 240 Fälle, {gesamt} erreicht, {soll_gleich} gleich Soll, {abgelehnt} abgelehnt")
    assert gesamt >= 200 and abgelehnt == 0


async def test_lauf_durch_das_playbook_im_netz(net, ctx):
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    kandidaten = await gen_faelle(ctx, "arztbrief", 20)
    _n, entwurf = next((n, e) for n, e in kandidaten if e.marker == ["ohne_besonderheit"])
    case_id = await ctx.new_case("arztbrief", copy.deepcopy(entwurf.payload), "test", case_id="B-NETZ-1")
    await wait_for(
        lambda: (ctx.store.get_case_state(case_id) or {}).get("status") == "wartet_auf_freigabe", max_s=30
    )
    schritt = next(s for s in ctx.store.get_steps(case_id) if s["agent"] == NAME)
    assert schritt["outcome"] == "ok"
    assert ctx.store.get_results(case_id)[NAME]["geprueft"] == [ENTWURF]
