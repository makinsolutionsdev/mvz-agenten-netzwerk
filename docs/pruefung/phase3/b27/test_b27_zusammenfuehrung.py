"""B27 Schwerpunkt 3: Zusammenführung in `abr-korrektur-vorschlag`.

Liefern die vier Prüfer von B22 die Form, die B23 erwartet (auch `nicht_pruefbar`)? Was passiert, wenn ein
Prüfer fehlt, doppelt liefert oder eine fremde Fehlerart meldet? Kann eine beanstandete oder ungeprüfte
Ziffer in `korrekt_abrechenbar` landen?
"""

from __future__ import annotations

import pytest
from tests._b27.hilfen_b27 import PRUEFER, TAG1, TAG2, abrechenbar, alle_funde, fall, kette, schnell, zeile

from src.agents.abrechnung._hilfen_b23 import Fehler

B22 = PRUEFER[:4]
LEER = {"fehler": [], "begruendung": "x", "belege": [], "verworfen": [], "nicht_pruefbar": []}


def _b22(fehler: list, **mehr) -> dict:
    return {**LEER, "fehler": fehler, **mehr}


async def test_form_der_echten_pruefer_passt_zur_zusammenfuehrung(ctx):
    await schnell(ctx)
    payload = fall(
        [
            zeile("90010"),
            zeile("90011"),
            zeile("90110", TAG2),
            zeile("90020", TAG2, 2),
            zeile("99001", TAG2),
            zeile("96000", TAG2),
        ]
    )
    e = await kette(ctx, payload)
    for name in PRUEFER:
        for eintrag in e[name]["fehler"]:
            Fehler.model_validate(eintrag)  # Form des Solls
            assert set(eintrag) == {"art", "ziffern"}
    k = e["abr-korrektur-vorschlag"]
    assert k["fehlende_pruefer"] == [] and k["pruefung_vollstaendig"] and k["verworfen"] == []
    gemeldet = {(f["art"], tuple(sorted(f["ziffern"]))) for name in PRUEFER for f in e[name]["fehler"]}
    assert alle_funde(e) == gemeldet and len(gemeldet) == 5
    # Jeder Vorschlag nennt als Beleg den Prüfschritt, der den Fund gemeldet hat
    for v in k["vorschlaege"]:
        assert any(name in v["beleg"] for name in PRUEFER)


async def test_nicht_pruefbar_der_b22_pruefer_kommt_in_der_zusammenfuehrung_an(ctx):
    """B22 meldet `nicht_pruefbar` als Liste von Texten, `abr-alters-geschlecht` als Liste von
    `{ziffer, grund}`. Zugesagt (Nachtrag, Regeltext): nicht prüfbar wird gemeldet, nicht überbrückt."""
    await schnell(ctx)
    e = await kette(ctx, fall([zeile("90110", "06.10.2025"), zeile("90030", TAG2)]))
    hinweise = [h for name in B22 for h in e[name]["nicht_pruefbar"]]
    assert hinweise, "B22 meldet die übergangene Zeile"
    k = e["abr-korrektur-vorschlag"]
    assert k["nicht_pruefbar"] or not k["pruefung_vollstaendig"], (
        f"B22 meldet {len(hinweise)} Hinweis(e) nicht prüfbar, die Zusammenführung kennt keinen: "
        f"pruefung_vollstaendig={k['pruefung_vollstaendig']}, korrekt_abrechenbar={k['korrekt_abrechenbar']}"
    )


@pytest.mark.parametrize("fehlt", PRUEFER)
async def test_fehlender_pruefer_macht_die_pruefung_unvollstaendig(ctx, fehlt):
    await schnell(ctx)
    e = await kette(ctx, fall([zeile("90030"), zeile("90010", TAG2)]), ohne=(fehlt,))
    k = e["abr-korrektur-vorschlag"]
    assert k["fehlende_pruefer"] == [fehlt] and k["pruefung_vollstaendig"] is False
    assert k["korrekt_abrechenbar"] == []
    b = e["abr-bericht"]
    assert b["grundlage_vollstaendig"] is False and fehlt in b["bericht"]
    assert "unvollständig" in b["bericht"]


@pytest.mark.parametrize(
    "kaputt",
    [
        {},
        {"fehler": None},
        {"fehler": "keine"},
        {"fehler": {"art": "alter"}},
        {"hinweis": "Stub"},
        {"fehler": 0},
    ],
)
async def test_pruefer_mit_falscher_form_gilt_als_fehlend(ctx, kaputt):
    e = await kette(ctx, fall([zeile("90030")]), ersetze={"abr-doppelabrechnung": kaputt})
    k = e["abr-korrektur-vorschlag"]
    assert k["fehlende_pruefer"] == ["abr-doppelabrechnung"] and k["korrekt_abrechenbar"] == []


async def test_doppelt_gelieferte_funde_zaehlen_einmal(ctx):
    doppelt = {"art": "doppelabrechnung", "ziffern": ["90011"]}
    e = await kette(
        ctx,
        fall([zeile("90011", TAG1, 3), zeile("90030", TAG2)]),
        ersetze={
            "abr-doppelabrechnung": _b22([doppelt, dict(doppelt), dict(doppelt)]),
            "abr-ausschluesse": _b22([dict(doppelt)]),  # derselbe Fund von einem zweiten Prüfer
        },
    )
    assert e["abr-korrektur-vorschlag"]["fehler"] == [doppelt]
    assert len(e["abr-korrektur-vorschlag"]["vorschlaege"]) == 1
    assert e["abr-bericht"]["kennzahlen"]["fehler_gesamt"] == 1
    assert abrechenbar(e) == ["90030"]


async def test_ausschluss_in_umgekehrter_reihenfolge_ist_derselbe_fund(ctx):
    e = await kette(
        ctx,
        fall([zeile("90010"), zeile("90011")]),
        ersetze={
            "abr-ausschluesse": _b22(
                [
                    {"art": "ausschluss", "ziffern": ["90011", "90010"]},
                    {"art": "ausschluss", "ziffern": ["90010", "90011"]},
                ]
            )
        },
    )
    assert e["abr-korrektur-vorschlag"]["fehler"] == [{"art": "ausschluss", "ziffern": ["90010", "90011"]}]


@pytest.mark.parametrize(
    ("name", "fund"),
    [
        ("fremde_fehlerart", {"art": "betrug", "ziffern": ["90010"]}),
        ("art_fehlt", {"ziffern": ["90010"]}),
        ("gross_geschrieben", {"art": "Doppelabrechnung", "ziffern": ["90010"]}),
        ("ausschluss_mit_drei_ziffern", {"art": "ausschluss", "ziffern": ["90010", "90030", "90020"]}),
        ("ausschluss_mit_einer_ziffer", {"art": "ausschluss", "ziffern": ["90010"]}),
        ("ziffer_mit_leerzeichen", {"art": "doppelabrechnung", "ziffern": [" 90010 "]}),
        ("ziffer_und_fremde_ziffer", {"art": "doppelabrechnung", "ziffern": ["90010", "12345"]}),
        ("ziffern_als_text", {"art": "doppelabrechnung", "ziffern": "90010"}),
        ("zusatzfeld", {"art": "doppelabrechnung", "ziffern": ["90010"], "schwere": "hoch"}),
    ],
)
async def test_verworfener_fund_macht_die_ziffer_nicht_abrechenbar(ctx, name, fund):
    """Ein Prüfer beanstandet 90010 in einer Form, die die Zusammenführung nicht annimmt. Erwartung des
    Prüfers: Die Ziffer gilt dann nicht als geprüft und unauffällig (im Zweifel nicht abrechenbar)."""
    e = await kette(
        ctx,
        fall([zeile("90010"), zeile("90030", TAG2), zeile("90020", TAG2)]),
        ersetze={"abr-doppelabrechnung": _b22([fund])},
    )
    k = e["abr-korrektur-vorschlag"]
    uebernommen = any("90010" in f["ziffern"] for f in k["fehler"])
    assert uebernommen or k["verworfen"], "Fund weder übernommen noch als verworfen genannt"
    assert "90010" not in k["korrekt_abrechenbar"], (
        f"{name}: Prüfer beanstandet 90010, Fund verworfen ({k['verworfen']}), "
        f"trotzdem korrekt_abrechenbar={k['korrekt_abrechenbar']}, pruefung_vollstaendig={k['pruefung_vollstaendig']}"
    )


async def test_fund_mit_ziffer_ausserhalb_des_falls_wird_verworfen(ctx):
    e = await kette(
        ctx,
        fall([zeile("90030")]),
        ersetze={
            "abr-ebm-pruefer": {
                **_b22([{"art": "unbekannte_ziffer", "ziffern": ["77777"]}]),
                "bekannte_ziffern": [],
            }
        },
    )
    k = e["abr-korrektur-vorschlag"]
    assert k["fehler"] == [] and len(k["verworfen"]) == 1
    assert "77777" not in e["abr-bericht"]["bericht"]


async def test_fremder_pruefer_kann_keine_funde_einschleusen(ctx):
    """Nur die fünf Prüfschritte zählen; ein Ergebnis unter anderem Namen (z. B. Kritiker-Stub) nicht."""
    fremd = {"fehler": [{"art": "alter", "ziffern": ["90030"]}], "nicht_pruefbar": [{"ziffer": "90030", "grund": "x"}]}
    e = await kette(
        ctx,
        fall([zeile("90030")]),
        ersetze={"intake-klassifizierer": fremd},
        agenten=("intake-klassifizierer", *PRUEFER, "abr-korrektur-vorschlag", "abr-bericht"),
    )
    assert alle_funde(e) == set() and abrechenbar(e) == ["90030"]


async def test_pruefer_darf_fremde_fehlerart_eines_anderen_melden(ctx):
    """STAND T46, Annahme: Funde werden von jedem der fünf Prüfer angenommen, auch wenn die Art nicht seine ist."""
    e = await kette(
        ctx,
        fall([zeile("90030"), zeile("90010", TAG2)]),
        ersetze={"abr-ausschluesse": _b22([{"art": "alter", "ziffern": ["90030"]}])},
    )
    assert ("alter", ("90030",)) in alle_funde(e) and abrechenbar(e) == ["90010"]


async def test_gruppierter_fund_wird_je_ziffer_aufgeteilt(ctx):
    e = await kette(
        ctx,
        fall([zeile("99001"), zeile("99007"), zeile("90030")]),
        ersetze={
            "abr-ebm-pruefer": {
                **_b22([{"art": "unbekannte_ziffer", "ziffern": ["99007", "99001"]}]),
                "bekannte_ziffern": ["90030"],
            }
        },
    )
    assert e["abr-korrektur-vorschlag"]["fehler"] == [
        {"art": "unbekannte_ziffer", "ziffern": ["99001"]},
        {"art": "unbekannte_ziffer", "ziffern": ["99007"]},
    ]
    assert abrechenbar(e) == ["90030"]


async def test_bericht_ohne_korrektur_ergebnis_zaehlt_nichts_als_geprueft(ctx):
    e = await kette(ctx, fall([zeile("90030"), zeile("99001")]), ohne=("abr-korrektur-vorschlag",))
    b = e["abr-bericht"]
    assert b["grundlage_vollstaendig"] is False and "nicht geprüft" in b["bericht"]
    assert "Ohne Auffälligkeit abrechenbar: keine Ziffer." in b["bericht"]


async def test_unvollstaendig_gepruefter_fall_geht_nicht_als_fehlerfrei_in_die_quartalssummen(ctx):
    """Fehlt ein Prüfer, sind die Kennzahlen des Falls unvollständig. Erwartung: Der Aggregator zählt den Fall
    nicht wie einen vollständig geprüften (oder weist ihn getrennt aus)."""
    from src.agents.abrechnung import abr_quartals_aggregator as qa

    e = await kette(
        ctx,
        fall([zeile("99001")]),
        ohne=("abr-ebm-pruefer",),
        agenten=(*PRUEFER, "abr-korrektur-vorschlag", "abr-bericht", "abr-quartals-aggregator"),
    )
    assert e["abr-bericht"]["grundlage_vollstaendig"] is False
    roh = await ctx.redis.hgetall(qa.summen_key("2025-Q4"))
    summen = qa.summen_lesen(roh)
    getrennt = any("unvollst" in feld for feld in roh)
    assert summen["faelle"] == 0 or getrennt, (
        f"unvollständig geprüfter Fall zählt als Fall ohne Fehler: {summen}"
    )
