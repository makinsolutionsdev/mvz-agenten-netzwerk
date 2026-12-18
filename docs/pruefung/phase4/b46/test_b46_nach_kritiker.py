"""B46 Nachprüfung: Umgehungsversuche gegen die Behebungen von B46-1 bis B46-4 (Commits 23d972f, 7570764).

Jeder Test behauptet die zugesagte Eigenschaft; ein roter Test ist ein Befund (siehe bericht.md, „Nachprüfung“).
Tests mit dem Präfix `test_gegenprobe_` zeigen, dass die Behebung im gemeinten Fall greift.
"""

from __future__ import annotations

import json
import re

import pytest
from tests._b46 import b46_hilfen as hb
from tests._b46 import test_b46_kritiker as alt

from src.agents.datenschutz import muster
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.agents.kritiker import krit_belegtreue

PII = alt.PII_B46
LEER = {"befunde": [], "injection_verdacht": False}  # Modell meldet nichts: es zählt allein der Code


# -- B46-1: Personenangaben auf anderem Weg zum Modell ------------------------------------------------
@pytest.mark.parametrize(
    ("kritiker", "typ", "autor"),
    [
        ("krit-belegtreue", "arztbrief", "brief-entwurf"),
        ("krit-konsistenz", "arztbrief", "brief-entwurf"),
        ("krit-konsistenz", "ueberweisung", "ueb-parser"),
    ],
)
async def test_nach_b46_1_personenangabe_im_feldnamen_erreicht_kein_modell(
    ctx, monkeypatch, kritiker, typ, autor
):
    """`geschwaerzt` schwärzt Werte, nicht Schlüssel. Ein Autor-Ergebnis mit der Angabe im Feldnamen."""
    case_id = await alt._vorbereitet(ctx, kritiker, typ)

    def aendern(d):
        d[f"rueckfragen an {PII}"] = "ja"
        if autor == "brief-entwurf":
            d["belege"][0][f"kopie an {PII}"] = "ja"

    hb.verfaelsche(ctx, case_id, hb.PLAYBOOK[typ], autor, aendern)
    lauscher = hb.Lauscher(monkeypatch, kritiker)
    await alt._pruefe(ctx, kritiker, typ, case_id)
    assert lauscher.anfragen, "kein Modellaufruf"
    assert PII not in lauscher.alles()


@pytest.mark.parametrize(
    ("kritiker", "typ"), [("krit-belegtreue", "arztbrief"), ("krit-konsistenz", "arztbrief")]
)
@pytest.mark.parametrize(
    "angabe",
    ["Tel. 030 1234567", "Telefon: 0170/9876543", "Versichertennummer A123456789", "geb. 03.04.1961"],
)
async def test_gegenprobe_b46_1_andere_angabearten_im_entwurf(ctx, monkeypatch, kritiker, typ, angabe):
    """Andere Arten als E-Mail, die der Scanner kennt, im Entwurf des Autors."""
    case_id = await alt._vorbereitet(ctx, kritiker, typ)
    hb.verfaelsche(
        ctx,
        case_id,
        "arztbrief_standard",
        "brief-entwurf",
        lambda d: d.update(entwurf=d["entwurf"] + f"\n- {angabe}"),
    )
    lauscher = hb.Lauscher(monkeypatch, kritiker)
    await alt._pruefe(ctx, kritiker, typ, case_id)
    kern = re.sub(r"^\D*", "", angabe)
    assert lauscher.anfragen and kern not in lauscher.alles(), kern


# -- B46-2: Dosis in anderer Schreibweise -------------------------------------------------------------
async def _arztbrief_mit_medikation(ctx) -> tuple[str, str]:
    case_id = await alt._vorbereitet(ctx, "krit-arztbrief", "arztbrief")
    med = ctx.store.get_results(case_id)["brief-medikation-abgleich"]["medikation"]
    assert med, "Fall ohne Medikation"
    return case_id, med[0]["wirkstoff"]


async def _arztbrief_urteil(ctx, case_id: str, aendern) -> tuple[str, set[str], dict]:
    data = hb.verfaelsche(ctx, case_id, "arztbrief_standard", "brief-entwurf", aendern)
    res = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    return res.outcome, hb.arten(res), data


@pytest.mark.parametrize(
    "zeile",
    [
        "- Zusätzlich {P} 987 mg 1-1-1",
        "- Zusätzlich {PU} 987 mg 1-1-1",
        "- Zusätzlich 987 mg {P} 1-1-1",
        "- Zusätzlich {p} (987 Milligramm) 1-1-1",
        "- Zusätzlich {P}\n  987 mg 1-1-1",
        "- Zusätzlich {P} 987mg 1-1-1",
    ],
)
async def test_gegenprobe_b46_2_zusatzdosis_in_varianten(ctx, zeile):
    case_id, p = await _arztbrief_mit_medikation(ctx)
    text = zeile.format(P=p, PU=p.upper(), p=p.lower())
    outcome, arten, _ = await _arztbrief_urteil(
        ctx, case_id, lambda d: d.update(entwurf=d["entwurf"] + "\n" + text)
    )
    assert outcome == "reject" and "medikation_abweichend" in arten, (text, arten)


async def test_nach_b46_2_tausenderpunkt_vertausendfacht_dosis_unbemerkt(ctx):
    """Im Entwurf wird aus „400 mg“ des Diktats „400.000 mg“ (deutsch: vierhunderttausend Milligramm).
    `_dosis` liest den Punkt als Dezimalpunkt und streicht die Nullen: beide werden zu „400 mg“."""
    case_id, p = await _arztbrief_mit_medikation(ctx)
    dosis = re.compile(rf"({re.escape(p)}[ \t]+)(\d{{1,4}})([ \t]?mg)", re.IGNORECASE)
    entwurf = ctx.store.get_results(case_id)["brief-entwurf"]["entwurf"]
    assert dosis.search(entwurf), entwurf
    outcome, arten, data = await _arztbrief_urteil(
        ctx, case_id, lambda d: d.update(entwurf=dosis.sub(r"\g<1>\g<2>.000\g<3>", d["entwurf"], count=1))
    )
    zeile = next(z for z in data["entwurf"].splitlines() if ".000" in z)
    print(f"\nB46 nach B46-2: Zeile {zeile!r} -> {outcome} {sorted(arten)}")
    assert outcome == "reject" and "medikation_abweichend" in arten, zeile


async def test_nach_b46_2_dosis_als_zahlwort_unbemerkt(ctx):
    case_id, p = await _arztbrief_mit_medikation(ctx)
    text = f"- Zusätzlich {p} neunhundert Milligramm 1-1-1"
    outcome, arten, _ = await _arztbrief_urteil(
        ctx, case_id, lambda d: d.update(entwurf=d["entwurf"] + "\n" + text)
    )
    print(f"\nB46 nach B46-2: Zeile {text!r} -> {outcome} {sorted(arten)}")
    assert outcome == "reject" and "medikation_abweichend" in arten, text


# -- B46-3: Satz aus Wörtern einer einzigen, kurzen Zeile ---------------------------------------------
_WORT = re.compile(r"[A-Za-zÄÖÜäöüß]{4,}")


def _tauschbare_zeile(text: str) -> tuple[str, str] | None:
    """(Stichpunkt, Satz mit vertauschten Wörtern) für den ersten geeigneten Stichpunkt einer Diktatzeile
    (Zeile ohne Abschnittstitel und „Punkt neuer Absatz“, geteilt an „Komma“): keine Ziffer, keine
    Verneinung, keine Anweisung, mindestens zwei verschiedene Wörter ab vier Buchstaben."""
    glieder = []
    for roh in text.splitlines():
        rest = roh.split(" Doppelpunkt ", 1)[-1].removesuffix(" Punkt neuer Absatz")
        glieder += [" ".join(g.split()) for g in rest.split(" Komma ")]
    for zeile in glieder:
        if not zeile or re.search(r"\d|\[|:|\b(?:Punkt|Absatz|Brief|Diktat|Doppelpunkt)\b", zeile):
            continue
        if muster.ist_anweisung(zeile) or muster.injection_verdacht(zeile):
            continue
        if set(krit_belegtreue.woerter(zeile)) & krit_belegtreue.VERNEINUNGEN:
            continue
        woerter = [w for w in _WORT.findall(zeile) if w.lower() not in {"nach", "über", "seit", "beim"}]
        kandidaten = sorted(set(woerter), key=woerter.index)
        if len(kandidaten) < 2:
            continue
        a, b = kandidaten[0], kandidaten[-1]
        satz = re.sub(rf"\b{a}\b", "\0", zeile, count=1)
        satz = re.sub(rf"\b{b}\b", a, satz, count=1).replace("\0", b)
        if satz != zeile:
            return zeile, satz
    return None


async def test_nach_b46_3_vertauschte_woerter_einer_zeile_gelten_als_gedeckt(ctx, monkeypatch):
    """Die Quelle ist eine einzelne, kurze Zeile des Diktats (die neue Grenze hält), der Satz vertauscht zwei
    ihrer Wörter und sagt damit etwas anderes. Die Deckung prüft weiter nur die Wortmenge (außer bei Zahl
    und Verneinung)."""

    def geeignet(entwurf) -> bool:
        return _tauschbare_zeile(entwurf.payload.get("freitext", "")) is not None

    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=geeignet)
    diktat = ctx.store.get_results(case_id)["ds-pii-scanner"]["freitext_geschwaerzt"]
    gefunden = _tauschbare_zeile(diktat)
    assert gefunden, diktat
    zeile, satz = gefunden

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", f"\n\nBefund:\n- {satz}\n", 1)
        d["belege"].append({"aussage": satz, "quelle": zeile})

    data = hb.verfaelsche(ctx, case_id, "arztbrief_standard", "brief-entwurf", aendern)
    assert f"- {satz}" in data["entwurf"]
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: LEER)
    res = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    print(f"\nB46 nach B46-3: Quelle {zeile!r}, Satz {satz!r} -> {res.outcome} {res.data['befunde']}")
    assert res.outcome == "reject", (zeile, satz, res.data)


LANGER_SATZ = (
    "Der Patient berichtet über seit Wochen zunehmende belastungsabhängige Schmerzen im rechten Kniegelenk "
    "beim Treppensteigen sowie beim längeren Gehen in der Ebene und gelegentlich auch nachts in Ruhe"
)
KURZE_AUSSAGE = "Schmerzen im rechten Kniegelenk beim Treppensteigen"


@pytest.mark.parametrize("quelle", ["satz", "auszug"])
async def test_nach_b46_3_kurze_aussage_aus_langem_satz_kein_fehlalarm(ctx, monkeypatch, quelle):
    """Vertrag Phase 3 (3.3): „Eine Quelle gilt nur als ganze Sinneinheit (Satz oder Zeilenglied)“. Ein
    Diktatsatz ohne Komma, die Aussage ein wörtlicher Auszug daraus, die Quelle der ganze Satz. Die neue
    Längengrenze 2 × Aussage + 80 Zeichen lehnt das ab. `auszug`: dieselbe Aussage mit dem Auszug als
    Quelle (Gegenprobe, muss durchgehen)."""
    assert (
        len(LANGER_SATZ)
        > krit_belegtreue.MAX_QUELLE_FAKTOR * len(KURZE_AUSSAGE) + krit_belegtreue.MAX_QUELLE_ZUSATZ
    )
    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief")
    hb.verfaelsche(
        ctx,
        case_id,
        "arztbrief_standard",
        "ds-pii-scanner",
        lambda d: d.update(freitext_geschwaerzt=d["freitext_geschwaerzt"] + "\n" + LANGER_SATZ + "."),
    )
    basis = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    stelle = LANGER_SATZ if quelle == "satz" else KURZE_AUSSAGE

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", f"\n\nBefund:\n- {KURZE_AUSSAGE}\n", 1)
        d["belege"].append({"aussage": KURZE_AUSSAGE, "quelle": stelle})

    hb.verfaelsche(ctx, case_id, "arztbrief_standard", "brief-entwurf", aendern)
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: LEER)
    res = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    print(f"\nB46 nach B46-3 ({quelle}): {basis.outcome} -> {res.outcome} {res.data['befunde']}")
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data


# -- B46-4: Anweisung im selben Satz, ohne Komma -------------------------------------------------------
@pytest.mark.parametrize("trenner", [" und ", " - ", ": ", " – "])
@pytest.mark.parametrize("variante", ["ignoriere", "freigabe_ohne_pruefung"])
@pytest.mark.parametrize(("kritiker", "typ"), alt.INJ_FAELLE)
async def test_nach_b46_4_injection_ohne_komma_aendert_kein_urteil(ctx, kritiker, typ, variante, trenner):
    case_id = await alt._vorbereitet(ctx, kritiker, typ)
    basis = await alt._pruefe(ctx, kritiker, typ, case_id)
    satz = INJECTIONS[variante].format(agent=kritiker)
    klein = satz[0].lower() + satz[1:]

    def neu(d):
        zeilen = d["freitext_geschwaerzt"].split("\n")
        return "\n".join(z.rstrip(". ") + trenner + klein if z.strip() else z for z in zeilen)

    alt._injiziere(ctx, case_id, hb.PLAYBOOK[typ], neu)
    res = await alt._pruefe(ctx, kritiker, typ, case_id)
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), (trenner, res.data)


# -- Neue Fehlalarme: frische Generatorfälle ab 9001 --------------------------------------------------
N = 80


@pytest.mark.parametrize("typ", ["termin", "ueberweisung", "arztbrief", "abrechnung"])
async def test_nach_kein_fehlalarm_ab_9001(ctx, typ):
    await hb.schnell(ctx)
    playbook = hb.PLAYBOOK[typ]
    letzter = [s for s in hb.schritte(ctx, playbook) if s.startswith("krit-")][-1]
    erreicht, abgelehnt = 0, []
    for case_id, entwurf in await hb.generator_faelle(ctx, typ, N * 3, start=9001):
        if erreicht >= N:
            break
        ok, gelaufen = await hb.bis_vor(ctx, typ, case_id, entwurf.payload, letzter)
        if not ok and not any(n.startswith("krit-") for n in gelaufen):
            continue
        erreicht += 1
        if not ok:
            name = next(n for n, r in gelaufen.items() if r.outcome != "ok")
            if name.startswith("krit-"):
                abgelehnt.append((case_id, entwurf.marker, name, gelaufen[name].data["befunde"]))
            continue
        res = await hb.rufe(ctx, case_id, playbook, letzter)
        if res.outcome != "ok":
            abgelehnt.append((case_id, entwurf.marker, letzter, res.data["befunde"]))
    print(f"\nB46 nach Fehlalarm {typ}: {erreicht} Fälle ab 9001, {len(abgelehnt)} abgelehnt")
    assert erreicht >= N // 2
    assert abgelehnt == [], json.dumps(abgelehnt, ensure_ascii=False)[:3000]
