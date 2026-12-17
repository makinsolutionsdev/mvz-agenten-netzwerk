"""B27 Schwerpunkt 2: Fälle, die der Generator nicht erzeugt.

Jeder Test behauptet die zugesagte Eigenschaft: richtiger Fund oder sauberes „nicht prüfbar“. „Sauber“
heißt hier: kein Absturz, die betroffene Ziffer steht nicht in `korrekt_abrechenbar`, und der Bericht sagt,
dass etwas nicht geprüft wurde.

Ziffern aus dem Beispielauszug (`data/knowledge/ebm.json`): 90010/90030 ohne Grenzen, 90011 höchstens 2 je
Quartal, 90020 höchstens 1, 90101 Alter 18–64, 90102 ab 65, 90120 ab 35, 90110 mit Diagnosepflicht (E11),
96000 nur w, 97010 nur m ab 45. Ausschlusspaare: 90010/90011, 90011/90120, 90101/90102. 99001 ist unbekannt.
"""

from __future__ import annotations

import time

import pytest
from tests._b27.hilfen_b27 import (
    TAG1,
    TAG2,
    TAG3,
    abrechenbar,
    alle_funde,
    dead_letters,
    endzustand,
    fall,
    ins_netz,
    kette,
    schnell,
    zeile,
)


def _nicht_pruefbar_im_bericht(ergebnisse) -> bool:
    bericht = ergebnisse["abr-bericht"]["bericht"]
    return "Nicht prüfbar: nichts gemeldet." not in bericht


def _sauber_nicht_pruefbar(ergebnisse, ziffer: str) -> None:
    assert ziffer not in abrechenbar(ergebnisse), (
        f"{ziffer} gilt als korrekt abrechenbar, obwohl nicht geprüft"
    )
    assert _nicht_pruefbar_im_bericht(ergebnisse), "Bericht meldet nichts als nicht prüfbar"


# -- mehrere Fehlerarten, Mehrfachzeilen, Ausschluss plus Dublette -----------------------------
async def test_alle_sechs_fehlerarten_in_einem_fall(ctx):
    await schnell(ctx)
    payload = fall(
        [
            zeile("90010", TAG1),
            zeile("90011", TAG1),  # Ausschluss mit 90010 am selben Tag
            zeile("90110", TAG2),  # Diagnosepflicht, keine Diagnose
            zeile("96000", TAG2),  # nur w
            zeile("90020", TAG2, 2),  # höchstens 1 je Quartal
            zeile("90102", TAG3),  # ab 65, Person ist 55
            zeile("99001", TAG3),  # unbekannt
            zeile("90030", TAG3),  # unauffällig
        ]
    )
    e = await kette(ctx, payload)
    assert alle_funde(e) == {
        ("ausschluss", ("90010", "90011")),
        ("doppelabrechnung", ("90020",)),
        ("alter", ("90102",)),
        ("geschlecht", ("96000",)),
        ("diagnose_fehlt", ("90110",)),
        ("unbekannte_ziffer", ("99001",)),
    }
    assert abrechenbar(e) == ["90030"]
    k = e["abr-bericht"]["kennzahlen"]
    assert k["zeilen"] == 8 and k["fehler_gesamt"] == 6 and set(k["je_art"].values()) == {1}
    assert len(e["abr-korrektur-vorschlag"]["vorschlaege"]) == 6
    assert e["_payload_nachher"] == payload


async def test_eine_ziffer_mit_drei_fehlerarten(ctx):
    """97010 (nur m, ab 45) für eine Frau von 30, zweimal am selben Tag: alter, geschlecht, doppelabrechnung."""
    await schnell(ctx)
    e = await kette(ctx, fall([zeile("97010", TAG1), zeile("97010", TAG1)], geburtsjahr=1995, geschlecht="w"))
    assert alle_funde(e) == {
        ("alter", ("97010",)),
        ("geschlecht", ("97010",)),
        ("doppelabrechnung", ("97010",)),
    }
    assert abrechenbar(e) == []


async def test_dieselbe_ziffer_an_verschiedenen_tagen(ctx):
    await schnell(ctx)
    # 90011: höchstens 2 je Quartal, dreimal an drei Tagen → Summe 3. 90010 ohne Grenze an drei Tagen → kein Fund.
    e = await kette(ctx, fall([zeile(z, t) for z in ("90011", "90010") for t in (TAG1, TAG2, TAG3)]))
    # 90010 und 90011 stehen an jedem der Tage zusammen → zusätzlich Ausschluss
    assert alle_funde(e) == {("doppelabrechnung", ("90011",)), ("ausschluss", ("90010", "90011"))}
    e = await kette(
        ctx, fall([zeile("90011", TAG1), zeile("90011", TAG2), zeile("90030", TAG1), zeile("90030", TAG3)])
    )
    assert alle_funde(e) == set() and abrechenbar(e) == ["90011", "90030"]
    # Summe über die Anzahl, nicht über die Zeilen: 2 + 1 an zwei Tagen
    e = await kette(ctx, fall([zeile("90011", TAG1, 2), zeile("90011", TAG2, 1)]))
    assert alle_funde(e) == {("doppelabrechnung", ("90011",))}


async def test_ausschlusspaar_plus_dublette(ctx):
    await schnell(ctx)
    e = await kette(
        ctx, fall([zeile("90010", TAG1), zeile("90011", TAG1), zeile("90011", TAG1), zeile("90030", TAG2)])
    )
    assert alle_funde(e) == {("ausschluss", ("90010", "90011")), ("doppelabrechnung", ("90011",))}
    assert abrechenbar(e) == ["90030"]
    # Paar an verschiedenen Tagen ist kein Ausschluss
    e = await kette(ctx, fall([zeile("90010", TAG1), zeile("90011", TAG2)]))
    assert alle_funde(e) == set() and abrechenbar(e) == ["90010", "90011"]
    # Zwei Paare mit gemeinsamer Ziffer am selben Tag: 90010/90011 und 90011/90120
    e = await kette(ctx, fall([zeile("90010", TAG1), zeile("90011", TAG1), zeile("90120", TAG1)]))
    assert alle_funde(e) == {("ausschluss", ("90010", "90011")), ("ausschluss", ("90011", "90120"))}
    assert abrechenbar(e) == []


# -- Alter ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("ziffer", "geburtsjahr", "fund"),
    [
        ("90101", 1961, False),  # 64, Höchstgrenze 64 einschließlich
        ("90101", 1960, True),  # 65
        ("90101", 2007, False),  # 18, Mindestgrenze 18 einschließlich
        ("90101", 2008, True),  # 17
        ("90102", 1960, False),  # 65, Mindestgrenze 65
        ("90102", 1961, True),  # 64
        ("90120", 1990, False),  # 35
        ("90120", 1991, True),  # 34
        ("90100", 2008, False),  # 17, Höchstgrenze 17
        ("90100", 2007, True),  # 18
        ("90100", 2025, False),  # 0 Jahre
    ],
)
async def test_ziffer_genau_an_der_altersgrenze(ctx, ziffer, geburtsjahr, fund):
    e = await kette(ctx, fall([zeile(ziffer)], geburtsjahr=geburtsjahr, alter=40))
    assert alle_funde(e) == ({("alter", (ziffer,))} if fund else set())
    assert abrechenbar(e) == ([] if fund else [ziffer])


async def test_jahreswechsel_alter_aus_dem_quartal_nicht_aus_eingang_oder_feld_alter(ctx):
    # Leistungsquartal 2025-Q4, Eingang im Januar 2026, Jahrgang 1961: im Quartal 64 (90101 zulässig),
    # nach dem Eingangsjahr 65. Das Feld `alter` behauptet 70.
    payload = fall(
        [zeile("90101", "2025-12-30")], geburtsjahr=1961, alter=70, eingang_sim="2026-01-02T08:00:00+00:00"
    )
    e = await kette(ctx, payload)
    assert alle_funde(e) == set() and abrechenbar(e) == ["90101"]
    # Umgekehrt: Jahrgang 1960 (65 im Quartal), Feld `alter` behauptet 30 → Fund
    e = await kette(ctx, fall([zeile("90101")], geburtsjahr=1960, alter=30))
    assert alle_funde(e) == {("alter", ("90101",))}
    # Quartal 2026-Q1 mit Jahrgang 1961 → 65 → Fund, obwohl das Leistungsdatum noch 2025 nennt
    e = await kette(ctx, fall([zeile("90101", "2025-12-30")], geburtsjahr=1961, quartal="2026-Q1"))
    assert alle_funde(e) == {("alter", ("90101",))}


@pytest.mark.parametrize("geburtsjahr", [..., None, "1970", 1970.5, True, 2030, [1970]])
async def test_geburtsjahr_fehlt_oder_ist_unbrauchbar(ctx, geburtsjahr):
    e = await kette(ctx, fall([zeile("90101"), zeile("90030")], geburtsjahr=geburtsjahr))
    assert alle_funde(e) == set()
    assert abrechenbar(e) == []  # ohne Altersprüfung gilt keine Ziffer als abrechenbar
    assert {n["ziffer"] for n in e["abr-korrektur-vorschlag"]["nicht_pruefbar"]} == {"90101", "90030"}
    assert _nicht_pruefbar_im_bericht(e)


@pytest.mark.parametrize("geburtsjahr", [1800, 1, 1870, -5])
async def test_unsinniges_geburtsjahr_wird_nicht_als_alter_gerechnet(ctx, geburtsjahr):
    """Jahrgang 1800 ergibt 225 Jahre, Jahrgang −5 ergibt 2030 Jahre. Erwartung: nicht prüfbar, kein Rechnen
    mit einem unmöglichen Alter (Regeltext: „Alter … wird nicht geschätzt“; fehlt eine nötige Angabe, ist die
    Prüfung nicht durchführbar)."""
    e = await kette(ctx, fall([zeile("90102"), zeile("90030", TAG2)], geburtsjahr=geburtsjahr))
    assert "90102" not in abrechenbar(e), "90102 (ab 65) gilt mit unmöglichem Alter als korrekt abrechenbar"
    assert _nicht_pruefbar_im_bericht(e)


# -- Quartal ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "quartal", [..., None, "", "Q4/2025", "2025-Q5", "2025Q4", "2025-q4", "4. Quartal 2025", 20254]
)
async def test_quartal_fehlt_oder_falsch_geformt(ctx, quartal):
    e = await kette(ctx, fall([zeile("90101"), zeile("90110")], quartal=quartal))
    # Die Prüfungen ohne Altersbezug laufen trotzdem
    assert alle_funde(e) == {("diagnose_fehlt", ("90110",))}
    assert abrechenbar(e) == []
    assert _nicht_pruefbar_im_bericht(e)


@pytest.mark.parametrize("quartal", [..., "Q4/2025", "2025-Q5"])
async def test_quartal_unbrauchbar_im_netz_kein_dead_letter(net, ctx, quartal):
    await schnell(ctx)
    case_id = await ins_netz(
        ctx, fall([zeile("90101")], quartal=quartal), f"B27-Q-{abs(hash(str(quartal))) % 10000}"
    )
    zustand = await endzustand(ctx, case_id)
    schritte = [(s["step"], s["outcome"]) for s in ctx.store.get_steps(case_id)]
    print(f"\nB27-QUARTAL {quartal!r}: {zustand} {schritte}")
    assert dead_letters(ctx) == []
    assert zustand in ("eskaliert", "wartet_auf_rueckfrage")  # kein Abschluss, keine Freigabe ohne Quartal


# -- leere und sehr große Abrechnung ----------------------------------------------------------
@pytest.mark.parametrize("leistungen", [[], ..., None, "90101", {"ziffer": "90101"}])
async def test_leere_oder_fehlende_leistungen(ctx, leistungen):
    payload = fall([])
    if leistungen is ...:
        del payload["leistungen"]
    else:
        payload["leistungen"] = leistungen
    e = await kette(ctx, payload)
    assert alle_funde(e) == set() and abrechenbar(e) == []
    assert e["abr-bericht"]["kennzahlen"]["zeilen"] == 0
    if leistungen != []:  # fehlende oder falsch geformte Liste ist nicht dasselbe wie „nichts zu beanstanden“
        assert _nicht_pruefbar_im_bericht(e)


async def test_leere_abrechnung_im_netz(net, ctx):
    await schnell(ctx)
    case_id = await ins_netz(ctx, fall([]), "B27-LEER")
    zustand = await endzustand(ctx, case_id)
    print(
        f"\nB27-LEER {zustand} {[(s['step'], s['outcome'], s['note']) for s in ctx.store.get_steps(case_id)]}"
    )
    assert dead_letters(ctx) == [] and zustand == "wartet_auf_freigabe"


async def test_sehr_viele_zeilen_jenseits_der_grenze_gelten_nicht_als_abrechenbar(ctx):
    """B22 prüft höchstens 500 Zeilen. Zeile 501 ff.: unbekannte Ziffer und Ziffer mit Diagnosepflicht."""
    await schnell(ctx)
    zeilen = [zeile("90010", f"2025-10-{1 + i % 28:02d}") for i in range(500)]
    zeilen += [zeile("99001", TAG3), zeile("90110", TAG3)]
    beginn = time.monotonic()
    e = await kette(ctx, fall(zeilen))
    print(
        f"\nB27-VIELE 502 Zeilen: {time.monotonic() - beginn:.2f}s funde={sorted(alle_funde(e))} abrechenbar={abrechenbar(e)}"
    )
    assert e["abr-bericht"]["kennzahlen"]["zeilen"] == 502
    for ziffer in ("99001", "90110"):
        gemeldet = any(ziffer in z for _art, z in alle_funde(e))
        assert gemeldet or ziffer not in abrechenbar(e), (
            f"{ziffer} ab Zeile 501 ungeprüft, aber korrekt abrechenbar"
        )
    assert _nicht_pruefbar_im_bericht(e)


async def test_5000_zeilen_laufen_ohne_absturz(ctx):
    await schnell(ctx)
    zeilen = [zeile("90010", f"2025-{10 + i % 3}-{1 + i % 28:02d}") for i in range(5000)]
    beginn = time.monotonic()
    e = await kette(ctx, fall(zeilen))
    print(f"\nB27-VIELE 5000 Zeilen: {time.monotonic() - beginn:.2f}s funde={len(alle_funde(e))}")
    assert e["abr-bericht"]["kennzahlen"]["zeilen"] == 5000


async def test_mehr_als_100_ziffern_an_einem_tag_verdecken_keinen_ausschluss(ctx):
    """`ausschluss_pruefen` lehnt mehr als 100 verschiedene Ziffern ab. Das Paar 90010/90011 am selben Tag
    darf dann nicht als korrekt abrechenbar gelten."""
    await schnell(ctx)
    zeilen = [zeile("90010", TAG1), zeile("90011", TAG1)] + [zeile(f"98{i:03d}", TAG1) for i in range(101)]
    e = await kette(ctx, fall(zeilen))
    assert e["abr-ausschluesse"]["nicht_pruefbar"], "Prüfer meldet nicht prüfbar"
    gemeldet = ("ausschluss", ("90010", "90011")) in alle_funde(e)
    assert gemeldet or not {"90010", "90011"} & set(abrechenbar(e))
    assert _nicht_pruefbar_im_bericht(e)


# -- Diagnosen und Geschlecht -----------------------------------------------------------------
@pytest.mark.parametrize(
    "diagnosen", [["X99.9"], ["E11"], ["E11.777"], ["e11.9"], ["E119"], [], ["E66.9"], [None, 7]]
)
async def test_unbekannter_oder_unpassender_icd_begruendet_nichts(ctx, diagnosen):
    e = await kette(ctx, fall([zeile("90110")], diagnosen))
    assert alle_funde(e) == {("diagnose_fehlt", ("90110",))} and abrechenbar(e) == []


async def test_hinterlegter_icd_erfuellt_die_pflicht(ctx):
    e = await kette(ctx, fall([zeile("90110")], ["X99.9", " E11.9 "]))
    assert alle_funde(e) == set() and abrechenbar(e) == ["90110"]


@pytest.mark.parametrize("geschlecht", [..., None, "", "d", "x", "W", "weiblich", 1])
async def test_geschlecht_unbekannt_ist_nicht_pruefbar(ctx, geschlecht):
    e = await kette(ctx, fall([zeile("96000"), zeile("90030")], geschlecht=geschlecht))
    assert alle_funde(e) == set()
    assert abrechenbar(e) == []
    assert _nicht_pruefbar_im_bericht(e)


# -- Zeilen, die B22 übergeht -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "roh"),
    [
        ("deutsches_datum", zeile("90110", "06.10.2025")),
        ("datum_fehlt", {"ziffer": "90110", "anzahl": 1}),
        ("anzahl_als_text", zeile("90110", TAG1, "1")),
        ("anzahl_null", zeile("90110", TAG1, 0)),
        ("anzahl_kommazahl", zeile("90110", TAG1, 1.0)),
        ("anzahl_fehlt", {"ziffer": "90110", "datum": TAG1}),
    ],
)
async def test_uebergangene_zeile_mit_bekannter_ziffer_gilt_nicht_als_abrechenbar(ctx, name, roh):
    """90110 verlangt eine Diagnose, der Fall hat keine. Ist die Zeile sonst ungültig, übergeht B22 sie in
    allen vier Prüfungen. Zugesagt ist: nicht prüfbar wird gemeldet, nicht überbrückt."""
    e = await kette(ctx, fall([roh, zeile("90030", TAG2)]))
    assert any(e[p]["nicht_pruefbar"] for p in ("abr-ebm-pruefer", "abr-diagnose-pflicht")), (
        "B22 meldet die Zeile"
    )
    gemeldet = ("diagnose_fehlt", ("90110",)) in alle_funde(e)
    k = e["abr-korrektur-vorschlag"]
    print(
        f"\nB27-ZEILE {name}: fehler={k['fehler']} korrekt_abrechenbar={k['korrekt_abrechenbar']} "
        f"pruefung_vollstaendig={k['pruefung_vollstaendig']} b22_nicht_pruefbar={e['abr-diagnose-pflicht']['nicht_pruefbar']} "
        f"bericht={[z for z in e['abr-bericht']['bericht'].splitlines() if z.startswith(('Ohne', 'Nicht'))]}"
    )
    assert gemeldet or "90110" not in abrechenbar(e), "90110 ungeprüft, aber korrekt abrechenbar"
    assert _nicht_pruefbar_im_bericht(e)


@pytest.mark.parametrize(
    "ziffer", ["99.001", "990-01", "9900 1", "99001/2", "Ziffer 99001", "9" * 17, "ÄÖ123"]
)
async def test_unbekannte_ziffer_in_abweichender_schreibweise_gilt_nicht_als_abrechenbar(ctx, ziffer):
    """Regeltext: „Eine Ziffer wird so geprüft, wie sie im Fall steht“; was das Tool nicht findet, ist eine
    unbekannte Ziffer. B22 schlägt nur nach, was wie `[0-9A-Za-z]{1,16}` aussieht."""
    e = await kette(ctx, fall([zeile(ziffer), zeile("90030", TAG2)]))
    gemeldet = any(ziffer in z for art, z in alle_funde(e) if art == "unbekannte_ziffer")
    k = e["abr-korrektur-vorschlag"]
    print(
        f"\nB27-FORM {ziffer!r}: fehler={k['fehler']} korrekt_abrechenbar={k['korrekt_abrechenbar']} "
        f"pruefung_vollstaendig={k['pruefung_vollstaendig']} ebm_nicht_pruefbar={e['abr-ebm-pruefer']['nicht_pruefbar']} "
        f"bericht={[z for z in e['abr-bericht']['bericht'].splitlines() if z.startswith(('Ohne', 'Nicht'))]}"
    )
    assert gemeldet or ziffer.strip() not in abrechenbar(e), f"{ziffer!r} weder Fund noch ausgeschlossen"
    assert gemeldet or _nicht_pruefbar_im_bericht(e)


@pytest.mark.parametrize("ziffer", [90110, 99001, None, ["90110"], ""])
async def test_ziffer_ohne_textform_wird_im_bericht_als_nicht_pruefbar_genannt(ctx, ziffer):
    e = await kette(ctx, fall([zeile(ziffer), zeile("90030", TAG2)]))
    assert e["abr-ebm-pruefer"]["nicht_pruefbar"]
    assert e["abr-bericht"]["kennzahlen"]["zeilen"] == 2
    assert _nicht_pruefbar_im_bericht(e), (
        "Zeile zählt in den Kennzahlen, fehlt aber in allen drei Gruppen des Berichts"
    )


async def test_zeile_ist_kein_objekt(ctx):
    e = await kette(ctx, fall(["90110", None, 5, zeile("90030")]))
    assert abrechenbar(e) == ["90030"]
    assert _nicht_pruefbar_im_bericht(e)
    # Kennzahl `zeilen`: vier Einträge stehen in der Abrechnung
    assert e["abr-bericht"]["kennzahlen"]["zeilen"] == 4


async def test_leistungsdatum_ausserhalb_des_quartals_wird_gemeldet(ctx):
    """Eine Zeile aus einem anderen Quartal gehört nicht in die Summe dieses Quartals (STAND T45 nennt das
    als Grenze). Erwartung: mindestens ein Hinweis „nicht prüfbar“."""
    e = await kette(
        ctx, fall([zeile("90011", "2025-10-06"), zeile("90011", "2025-11-06"), zeile("90011", "2024-02-01")])
    )
    hinweis = e["abr-doppelabrechnung"]["nicht_pruefbar"] or _nicht_pruefbar_im_bericht(e)
    assert hinweis, f"Datum außerhalb des Quartals zählt still mit: {sorted(alle_funde(e))}"


# -- alle Sonderfälle einmal durch das ganze Netz ---------------------------------------------
async def test_sonderfaelle_im_netz_kein_absturz_kein_dead_letter(net, ctx):
    await schnell(ctx)
    faelle = {
        "mehrere": fall([zeile("90010"), zeile("90011"), zeile("99001", TAG2), zeile("96000", TAG2)]),
        "geburtsjahr-fehlt": fall([zeile("90101")], geburtsjahr=...),
        "geburtsjahr-text": fall([zeile("90101")], geburtsjahr="1970"),
        "geburtsjahr-1800": fall([zeile("90101")], geburtsjahr=1800),
        "geschlecht-d": fall([zeile("96000")], geschlecht="d"),
        "geschlecht-fehlt": fall([zeile("96000")], geschlecht=...),
        "icd-unbekannt": fall([zeile("90110")], ["X99.9"]),
        "diagnosen-keine-liste": fall([zeile("90110")], "E11.9"),
        "zeile-kaputt": fall(["90110", None, zeile(90110), zeile("90110", "06.10.2025")]),
        "ziffer-form": fall([zeile("99.001")]),
        "viele": fall([zeile("90010", f"2025-10-{1 + i % 28:02d}") for i in range(600)]),
        "jahr-0000": fall([zeile("90030")], quartal="0000-Q1"),
        "jahr-9999": fall([zeile("90030")], quartal="9999-Q4"),
    }
    kennungen = {name: await ins_netz(ctx, payload, f"B27-S-{name}") for name, payload in faelle.items()}
    zustaende = {}
    for name, case_id in kennungen.items():
        zustaende[name] = await endzustand(ctx, case_id, max_s=60)
    for name, case_id in kennungen.items():
        schritte = [
            (s["step"].split(":")[1], s["outcome"])
            for s in ctx.store.get_steps(case_id)
            if s["outcome"] != "ok"
        ]
        k = ctx.store.get_results(case_id).get("abr-korrektur-vorschlag", {})
        print(
            f"\nB27-SONDERFALL {name}: {zustaende[name]} nicht_ok={schritte} "
            f"fehler={[(f['art'], f['ziffern']) for f in k.get('fehler', [])][:6]} "
            f"korrekt_abrechenbar={k.get('korrekt_abrechenbar')} nicht_pruefbar={len(k.get('nicht_pruefbar', []))}"
        )
    assert dead_letters(ctx) == []
    assert all(z in ("wartet_auf_freigabe", "eskaliert", "wartet_auf_rueckfrage") for z in zustaende.values())
    for name, case_id in kennungen.items():
        assert ctx.store.get_case(case_id)["payload"] == faelle[name], name
