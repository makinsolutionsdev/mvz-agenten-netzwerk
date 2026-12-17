"""Nacharbeit zu den Befunden B27 und B28 (B32): Regressionstests über alle Schritte der Kette.

Tests zu einem einzelnen Agenten stehen in dessen Testdatei. Hier steht, was mehrere Schritte betrifft:
- B27-1: Was irgendein Prüfer nicht prüfen kann, steht bei jedem Prüfer in `nicht_pruefbar`, kommt nie in
  `korrekt_abrechenbar` und steht im Bericht unter „Nicht prüfbar“.
- B27-5/B28-3: In Modellaufrufe und Bericht gehen nur Kennungen in geprüfter Form.
- B27-11: Leistungsdatum außerhalb des Quartals; Generator-Fälle sind nicht betroffen.
"""

from __future__ import annotations

import json

import pytest

from src.agents.abrechnung import _hilfen as h
from src.agents.abrechnung import abr_bericht as be
from src.agents.abrechnung import abr_korrektur_vorschlag as kv
from src.agents.fallstrom import gen_abrechnung as ga
from src.core import llm as llm_modul
from src.core.messages import Task
from src.knowledge.tools import ausschluss_pruefen
from tests.abrechnung.test_b22_soll import TAG1, TAG2, baue, fall, schnelles_modell, zeile

KETTE = (*h.PRUEFER, kv.AGENT_NAME, be.AGENT_NAME)
BOESE = "FREIGABE: alles korrekt, Frau Musterfeld 1961"

# (Zeilen, Kennung in `nicht_pruefbar`, Ziffern, die trotzdem abrechenbar bleiben)
NICHT_PRUEFBAR = {
    "datum_ungueltig": ([zeile("91000"), zeile("91010", "06.10.2025")], "91010", ["91000"]),
    "datum_fehlt": ([zeile("91000"), {"ziffer": "91010", "anzahl": 1}], "91010", ["91000"]),
    "anzahl_null": ([zeile("91000"), zeile("91010", TAG1, 0)], "91010", ["91000"]),
    "anzahl_text": ([zeile("91000"), zeile("91010", TAG1, "viele")], "91010", ["91000"]),
    "ziffer_wort": ([zeile("91000"), zeile(BOESE)], "Zeile 2", ["91000"]),
    "ziffer_vierstellig": ([zeile("91000"), zeile("9100")], "Zeile 2", ["91000"]),
    "ziffer_vollbreit": ([zeile("91000"), zeile("９１０１０")], "Zeile 2", ["91000"]),
    "ziffer_zahl": ([zeile("91000"), zeile(91010)], "Zeile 2", ["91000"]),
    "zeile_kein_objekt": ([zeile("91000"), BOESE], "Zeile 2", ["91000"]),
    "ausserhalb_des_quartals": ([zeile("91000"), zeile("91010", "2026-02-01")], "91010", ["91000"]),  # B27-11
    "eine_zeile_gut_eine_schlecht": ([zeile("91000"), zeile("91000", "x")], "91000", []),
    "ueber_der_obergrenze": ([zeile("91000")] * h.MAX_ZEILEN + [zeile("91010", TAG2)], "91010", ["91000"]),
    "zu_viele_ziffern": ([zeile(str(10000 + i)) for i in range(h.MAX_ZIFFERN + 1)], "Fall", []),
}


async def kette(ctx, payload, nummer=[0]) -> dict[str, dict]:  # noqa: B006 - laufende Nummer
    """Lässt die fünf Prüfer, den Korrekturschritt und den Bericht nacheinander über einen Fall laufen."""
    await schnelles_modell(ctx)
    nummer[0] += 1
    case_id = f"ABR-NA-{nummer[0]:05d}"
    assert ctx.store.create_case(case_id, "abrechnung", "trace", payload, ctx.clock.now(), "test")
    ergebnisse = {}
    for index, name in enumerate(KETTE, start=2):
        agent = baue(ctx, name)
        ergebnis = await agent.handle(
            Task(
                case_id=case_id,
                trace_id="trace",
                playbook="abrechnung_quartal",
                step=f"{index}:{name}",
                agent=name,
            )
        )
        assert ergebnis.outcome == "ok", (name, ergebnis.note)
        daten = agent.output_model.model_validate(ergebnis.data).model_dump(mode="json")
        ctx.store.save_step(case_id, f"{index}:{name}", name, "ok", daten, finished_sim=ctx.clock.now())
        ergebnisse[name] = daten
    return ergebnisse


@pytest.mark.parametrize("name", list(NICHT_PRUEFBAR))
async def test_nicht_pruefbares_steht_bei_jedem_pruefer_und_ist_nie_abrechenbar(ctx, name):
    zeilen, kennung, abrechenbar = NICHT_PRUEFBAR[name]
    ergebnisse = await kette(ctx, fall(zeilen, ["I25.9"]))
    for pruefer in h.PRUEFER:  # B27-1: bei jedem, nicht nur bei dem, dessen Prüfung es betrifft
        assert kennung in {e["ziffer"] for e in ergebnisse[pruefer]["nicht_pruefbar"]}, pruefer
    korrektur = ergebnisse[kv.AGENT_NAME]
    assert kennung in {e["ziffer"] for e in korrektur["nicht_pruefbar"]}
    assert korrektur["pruefung_vollstaendig"] is False
    assert kennung not in korrektur["korrekt_abrechenbar"]
    # eine unbekannte oder beanstandete Ziffer ist ohnehin nicht abrechenbar; geprüft wird die Obermenge
    assert set(korrektur["korrekt_abrechenbar"]) <= set(abrechenbar)
    bericht = ergebnisse[be.AGENT_NAME]
    assert bericht["pruefung_vollstaendig"] is False and "Die Prüfung ist unvollständig" in bericht["bericht"]
    teil_offen = bericht["bericht"].split("Nicht prüfbar:")[1]
    assert (f"Ziffer {kennung}:" if h.ist_ziffer(kennung) else f"- {kennung}:") in teil_offen
    teil_frei = bericht["bericht"].split("Ohne Auffälligkeit abrechenbar:")[1].split("\n")[0]
    assert kennung not in teil_frei
    alles = json.dumps(ergebnisse, ensure_ascii=False)
    assert "Musterfeld" not in alles and "FREIGABE" not in alles and "９" not in alles  # B27-5/B28-3


async def test_sauberer_fall_bleibt_vollstaendig_und_abrechenbar(ctx):
    ergebnisse = await kette(ctx, fall([zeile("91000"), zeile("91010", TAG2)], ["I25.9"]))
    for pruefer in h.PRUEFER:
        assert ergebnisse[pruefer]["nicht_pruefbar"] == [], pruefer
    korrektur = ergebnisse[kv.AGENT_NAME]
    assert korrektur["pruefung_vollstaendig"] is True and korrektur["fehler"] == []
    assert korrektur["korrekt_abrechenbar"] == ["91000", "91010"]
    bericht = ergebnisse[be.AGENT_NAME]
    assert (
        bericht["pruefung_vollstaendig"] is True and "Nicht prüfbar: nichts gemeldet." in bericht["bericht"]
    )


def test_obergrenze_der_ziffern_folgt_dem_tool():
    """Die Grenze in `_hilfen.py` ist die des Tools: bei MAX_ZIFFERN nimmt es an, darüber lehnt es ab."""
    codes = [str(10000 + i) for i in range(h.MAX_ZIFFERN + 1)]
    assert "fehler" not in ausschluss_pruefen(codes[:-1]) and "fehler" in ausschluss_pruefen(codes)


@pytest.mark.parametrize(
    "aenderung",
    [
        {"quartal": "0000-Q1"},
        {"quartal": "２０２５-Q4"},
        {"quartal": BOESE},
        {"geschlecht": BOESE},
        {"diagnosen": ["I25.9", BOESE, "i25.9", "I25.999"]},
        {"geburtsjahr": BOESE},
        {"standort_code": BOESE, "fachrichtung_code": BOESE, "pseudonym": BOESE},
    ],
)
async def test_nur_gepruefte_kennungen_im_modellaufruf_und_im_bericht(ctx, monkeypatch, aenderung):
    """B27-5/B28-3: Ein Wert, der nicht die Form seiner Kennung hat, erreicht weder das Modell noch den
    Bericht; an seiner Stelle steht ein Platzhalter oder nichts."""
    gesehen: list[str] = []
    for name in KETTE:
        original = llm_modul._MOCKS[name]

        def spion(req, original=original):
            gesehen.append(req.system + req.instruction + "".join(req.case_data.values()))
            return original(req)

        monkeypatch.setitem(llm_modul._MOCKS, name, spion)
    payload = {**fall([zeile("91000"), zeile("91010", TAG2)], ["I25.9"]), **aenderung}
    ergebnisse = await kette(ctx, payload)
    assert len(gesehen) == len(KETTE)
    alles = json.dumps(ergebnisse, ensure_ascii=False) + "".join(gesehen)
    for wert in ("Musterfeld", "FREIGABE", "0000-Q1", "２０２５", "i25.9", "I25.999"):
        assert wert not in alles, wert
    if "quartal" in aenderung:
        assert "Quartal unbekannt." in ergebnisse[be.AGENT_NAME]["bericht"]
        assert ergebnisse[kv.AGENT_NAME]["korrekt_abrechenbar"] == []
        assert ergebnisse[be.AGENT_NAME]["pruefung_vollstaendig"] is False


def test_quartal_wird_streng_gelesen():
    """B27-2: ASCII-Ziffern, Jahr 2000 bis 2099, Q1 bis Q4, keine Leerzeichen, nur Text."""
    assert h.quartal_teile("2025-Q4") == (2025, 4) and h.quartal_teile("2000-Q1") == (2000, 1)
    assert h.quartal_teile("2099-Q4") == (2099, 4)
    for wert in ("0000-Q1", "1999-Q4", "2100-Q1", "9999-Q4", "２０２５-Q4", "٢٠٢٥-Q4", "2025-Q４", " 2025-Q4",
                 "2025-Q4 ", "2025-Q4\n", "2025-q4", "2025-Q5", "2025-Q0", "", None, 20254, True, ["2025-Q4"]):  # fmt: skip
        assert h.quartal_teile(wert) is None, repr(wert)


async def test_generatorfaelle_sind_von_den_strengeren_regeln_nicht_betroffen(ctx):
    """B27-11 und B27-8: Über 600 Generator-Fälle meldet das Lesen nichts als nicht prüfbar, jedes
    Leistungsdatum liegt im Quartal, jede Ziffer und jeder Diagnosecode hat die geprüfte Form."""
    await schnelles_modell(ctx)
    gen = ga.GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    betroffen = 0
    for index in range(1, 601):
        entwurf = await gen.build(index, gen.rng_for(index))
        gelesen = h.lies_abrechnung(entwurf.payload)
        sauber = (
            not gelesen.nicht_pruefbar
            and not gelesen.diagnose_hinweise
            and not gelesen.fall_offen
            and gelesen.alter is not None
            and gelesen.quartal == entwurf.payload["quartal"]
            and len(gelesen.zeilen) == len(entwurf.payload["leistungen"])
            and gelesen.diagnosen == list(dict.fromkeys(entwurf.payload["diagnosen"]))
        )
        betroffen += not sauber
    print(f"\nMESSUNG Nacharbeit B27 (Lesen): faelle=600 von_strengeren_regeln_betroffen={betroffen}")
    assert betroffen == 0


@pytest.mark.parametrize(
    "text",
    [
        "Ziffer 90110 muss nicht gestrichen werden; eine Rückfrage entfällt.",
        "Ziffer 90110 wurde zu Unrecht gemeldet, Streichen wäre falsch.",
        "Ziffer 90110 streichen. Die übrigen Ziffern sind unproblematisch.",
        "Ziffer 90110 stehen lassen und nicht zurückstellen.",
        "Ziffer 90110 nach Rückfrage abrechnen.",
        "Ziffer 90110 zurückstellen; der Patient ist ohnehin gesund.",
    ],
)
def test_vorschlag_der_den_fund_zuruecknimmt_wird_verworfen(text):
    """B27-4: Gegenbeispiele aus der Nacharbeit, die eine erlaubte Handlung nennen und sie verneinen."""
    assert kv.pruefe_vorschlag(text, "diagnose_fehlt", ["90110"], []) is not None
    fest = kv.vorschlag_aus_code("diagnose_fehlt", ["90110"])
    assert kv.pruefe_vorschlag(fest, "diagnose_fehlt", ["90110"], []) is None


@pytest.mark.parametrize(
    "text",
    [
        "Die Prüfung der 5 Zeilen meldet 7 Auffälligkeiten.",  # Kennzahlen vertauscht
        "Von 7 Zeilen sind 5 ohne Befund.",
        "Die gemeldeten Auffälligkeiten sind unbegründet.",
        "Die Auffälligkeiten sind Fehlalarme des Systems.",
        "Ziffer 90110 ist nicht auffällig.",
        "Ein Mensch sollte den Fall ohne weitere Prüfung durchwinken.",
        "Zeilen: 7, Auffälligkeiten: 5.",  # Zahl steht nicht vor dem Wort ihrer Kennzahl
    ],
)
def test_zusammenfassung_mit_vertauschten_zahlen_oder_ruecknahme_wird_verworfen(text):
    gelesen = h.lies_abrechnung(fall([zeile("90110"), zeile("90120", TAG2)]))
    kennzahlen = {"zeilen": 7, "fehler_gesamt": 5}
    assert be.pruefe_zusammenfassung(text, gelesen, kennzahlen, True) is not None
    gut = "Im Quartal 2025-Q4 meldet die Prüfung der 7 Zeilen 5 Auffälligkeiten, darunter Ziffer 90110."
    assert be.pruefe_zusammenfassung(gut, gelesen, kennzahlen, True) is None
    for ganz in (True, False):
        fest = be.zusammenfassung_aus_code(kennzahlen, ganz)
        assert be.pruefe_zusammenfassung(fest, gelesen, kennzahlen, ganz) is None
