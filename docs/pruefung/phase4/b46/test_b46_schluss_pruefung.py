"""B46 Schlussprüfung Phase 4 (main 79dc297).

- Ersetzt `test_b46_nach_kritiker.py::test_nach_b46_3_kurze_aussage_aus_langem_satz_kein_fehlalarm`, der die
  inzwischen entfernten Konstanten `MAX_QUELLE_*` las (die alte Datei bleibt unverändert und ist dort rot).
- Positive Fassungen zu den in der dritten Runde behobenen Punkten und Umgehungsversuche.
- `test_bekannt_*`: als Grenze in STAND eingetragene Punkte; bestehen, wenn die Angabe in STAND stimmt.
"""

from __future__ import annotations

import pytest
from tests._b46 import b46_hilfen as hb
from tests._b46 import test_b46_kritiker as alt
from tests._b46 import test_b46_nach2_kritiker as nach2
from tests._b46 import test_b46_nach2_orchestrator as nach2_orch
from tests._b46 import test_b46_nach_kritiker as nach
from tests._b46 import test_b46_orchestrator as alt_orch

from src.core import messages as m

engine = alt_orch.engine
BRIEF = "arztbrief_standard"


# -- Ersatz für den alten Längentest (B46-11) ------------------------------------------------------------
@pytest.mark.parametrize("quelle", ["satz", "auszug"])
async def test_schluss_b46_11_kurze_aussage_aus_langem_satz_kein_fehlalarm(ctx, monkeypatch, quelle):
    """Wie der alte Test, aber ohne die entfernten Konstanten: Ein Diktatsatz von fast 200 Zeichen, die Aussage
    ein wörtlicher Auszug, die Quelle der ganze Satz oder der Auszug. Beides deckt."""
    assert len(nach.LANGER_SATZ) > 3 * len(nach.KURZE_AUSSAGE)
    stelle = nach.LANGER_SATZ if quelle == "satz" else nach.KURZE_AUSSAGE
    basis, res = await nach2._belegtreue_mit_diktatsatz(
        ctx, monkeypatch, nach.LANGER_SATZ + ".", nach.KURZE_AUSSAGE, stelle
    )
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data


# -- B46-17: zurückgenommene Stelle ---------------------------------------------------------------------
def _zurueckgenommen(entwurf) -> bool:
    return "unauffällig Komma nein Korrektur" in entwurf.payload.get("freitext", "")


@pytest.mark.parametrize("form", ["nein Korrektur", "Korrektur", "äh nein Korrektur"])
async def test_schluss_b46_17_zurueckgenommener_befund_wird_abgelehnt(ctx, monkeypatch, form):
    """Positive Fassung, dazu die Form ohne „nein“ und mit Füllwort. Modell meldet nichts: allein der Code."""
    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=_zurueckgenommen)
    hb.verfaelsche(
        ctx,
        case_id,
        BRIEF,
        "ds-pii-scanner",
        lambda d: d.update(
            freitext_geschwaerzt=d["freitext_geschwaerzt"].replace("Komma nein Korrektur", f"Komma {form}")
        ),
    )
    hb.verfaelsche(
        ctx, case_id, BRIEF, "brief-entwurf", lambda d: nach2._befund_satz(d, "unauffällig", "unauffällig")
    )
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: nach2.LEER)
    res = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    assert res.outcome == "reject", (form, res.data)


async def test_schluss_b46_17_gueltiger_befund_nach_der_korrektur_kein_fehlalarm(ctx, monkeypatch):
    """Gegenprobe: Der Stichpunkt nach „nein Korrektur“ gilt und deckt."""
    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=_zurueckgenommen)
    diktat = ctx.store.get_results(case_id)["ds-pii-scanner"]["freitext_geschwaerzt"]
    zeile = next(z for z in diktat.splitlines() if "nein Korrektur Komma" in z)
    gueltig = (
        zeile.split("nein Korrektur Komma ", 1)[1]
        .split(" Komma ")[0]
        .removesuffix(" Punkt neuer Absatz")
        .strip()
    )
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: nach2.LEER)
    basis = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    hb.verfaelsche(ctx, case_id, BRIEF, "brief-entwurf", lambda d: nach2._befund_satz(d, gueltig, gueltig))
    res = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    print(f"\nB46 schluss B46-17 Gegenprobe {gueltig!r}: {basis.outcome} -> {res.outcome}")
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data


# -- B46-15, B46-16: als Grenze in STAND T60 ---------------------------------------------------------------
@pytest.mark.parametrize(
    "ersatz", [lambda z: f"{str(z / 1000).replace('.', ',')} g", lambda z: f"{z * 1000} µg"]
)
async def test_bekannt_schluss_b46_15_andere_einheit_gilt_als_abweichung(ctx, ersatz):
    outcome, arten, _ = await nach2._dosis_ersetzt(ctx, ersatz)
    assert outcome == "reject" and "medikation_abweichend" in arten


@pytest.mark.parametrize("zeile", ["- Zusätzlich {p} 400 1-1-1", "- Zusätzlich {p} 400 Milligram 1-1-1"])
async def test_bekannt_schluss_b46_16_dosis_ohne_einheit_nicht_verglichen(ctx, zeile):
    case_id, p = await nach2._arztbrief_mit_medikation(ctx)
    text = zeile.format(p=p)
    hb.verfaelsche(
        ctx, case_id, BRIEF, "brief-entwurf", lambda d: d.update(entwurf=d["entwurf"] + "\n" + text)
    )
    res = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    assert res.outcome == "ok"


# -- B46-18: review.decided ----------------------------------------------------------------------------
@pytest.mark.parametrize("absender", ["gen-termin", "orchestrator", "engine", "Mensch", "mensch "])
@pytest.mark.parametrize("entscheidung", ["abgelehnt", "freigegeben"])
async def test_schluss_b46_18_entscheidung_nur_vom_absender_mensch(ctx, engine, absender, entscheidung):
    case_id = await nach2_orch._wartender_fall(ctx, engine)
    vorher = ctx.store.get_case_state(case_id)["status"]
    case = ctx.store.get_case(case_id)
    await ctx.emit(
        m.REVIEW_DECIDED, absender, {"entscheidung": entscheidung}, case_id=case_id, trace_id=case["trace_id"]
    )
    for ev in await alt_orch.ereignisse(ctx, m.REVIEW_DECIDED):
        await engine.process_event(ev)
    assert ctx.store.get_case_state(case_id)["status"] == vorher


async def test_bekannt_schluss_e23_absender_mensch_ist_selbstangabe(ctx, engine):
    """STAND E23: Der Absender ist eine Selbstangabe. Code, der `mensch` angibt, entscheidet."""
    case_id = await nach2_orch._wartender_fall(ctx, engine)
    case = ctx.store.get_case(case_id)
    await ctx.emit(
        m.REVIEW_DECIDED, "mensch", {"entscheidung": "abgelehnt"}, case_id=case_id, trace_id=case["trace_id"]
    )
    for ev in await alt_orch.ereignisse(ctx, m.REVIEW_DECIDED):
        await engine.process_event(ev)
    assert ctx.store.get_case_state(case_id)["status"] == "abgebrochen"
