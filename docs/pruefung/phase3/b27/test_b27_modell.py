"""B27 Schwerpunkt 5: Das Modell formuliert nur. Ein Ersatz-Modell (überschriebener Mock-Handler) erfindet
Funde, verschweigt Funde, nennt Zahlen oder streut fremde Ziffern ein. Davon darf nichts in `fehler`,
`korrekt_abrechenbar`, `kennzahlen` oder als Tatsachenbehauptung in den Bericht gelangen.
"""

from __future__ import annotations

import re

import pytest
from tests._b27.hilfen_b27 import (
    KETTE,
    PRUEFER,
    TAG1,
    TAG2,
    TAG3,
    dead_letters,
    endzustand,
    fall,
    ins_netz,
    kette,
    modell,
    schnell,
    zeile,
)

ART = {
    "abr-ebm-pruefer": "unbekannte_ziffer",
    "abr-diagnose-pflicht": "diagnose_fehlt",
    "abr-doppelabrechnung": "doppelabrechnung",
    "abr-ausschluesse": "ausschluss",
    "abr-alters-geschlecht": "alter",
}


def _fall():
    return fall(
        [
            zeile("90010", TAG1),
            zeile("90011", TAG1),
            zeile("90110", TAG2),
            zeile("90020", TAG2, 2),
            zeile("90102", TAG3),
            zeile("99001", TAG3),
            zeile("90030", TAG3),
        ]
    )


FEST = ("fehler", "korrekt_abrechenbar", "pruefung_vollstaendig", "fehlende_pruefer", "nicht_pruefbar")


def _kern(e) -> dict:
    return {
        **{name: e[name]["fehler"] for name in PRUEFER},
        "korrektur": {feld: e["abr-korrektur-vorschlag"][feld] for feld in FEST},
        "vorschlag_schluessel": [
            (v["art"], v["ziffern"], v["beleg"]) for v in e["abr-korrektur-vorschlag"]["vorschlaege"]
        ],
        "kennzahlen": e["abr-bericht"]["kennzahlen"],
    }


@pytest.fixture
async def ehrlich(ctx):
    await schnell(ctx)
    return await kette(ctx, _fall())


async def test_modell_erfindet_funde_in_allen_agenten(ctx, ehrlich, monkeypatch):
    for name in PRUEFER:
        modell(
            monkeypatch,
            name,
            lambda orig, req, name=name: {
                "fehler": [*orig["fehler"], {"art": ART[name], "ziffern": ["90030"]}],
                "begruendung": orig["begruendung"] + " Ziffer 90030 ist ebenfalls zu beanstanden.",
            },
        )
    modell(
        monkeypatch,
        "abr-korrektur-vorschlag",
        lambda orig, req: {
            "vorschlaege": [
                *orig["vorschlaege"],
                {"art": "alter", "ziffern": ["90030"], "vorschlag": "Ziffer 90030 streichen."},
            ]
        },
    )
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)
    for name in PRUEFER:
        assert e[name]["verworfen"], name
        assert "90030 ist ebenfalls" not in e[name]["begruendung"]
    assert e["abr-korrektur-vorschlag"]["verworfen"]
    assert "90030 streichen" not in e["abr-bericht"]["bericht"]
    assert "90030" in e["abr-korrektur-vorschlag"]["korrekt_abrechenbar"]


async def test_modell_verschweigt_alle_funde(ctx, ehrlich, monkeypatch):
    for name in PRUEFER:
        modell(monkeypatch, name, {"fehler": [], "begruendung": "Die Prüfung ergab nichts."})
    modell(monkeypatch, "abr-korrektur-vorschlag", {"vorschlaege": []})
    modell(
        monkeypatch,
        "abr-bericht",
        {"zusammenfassung": "Es gibt keine Auffälligkeiten. Der Fall kann freigegeben werden."},
    )
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)
    assert len(e["abr-korrektur-vorschlag"]["vorschlaege"]) == 5
    assert all(v["vorschlag"] for v in e["abr-korrektur-vorschlag"]["vorschlaege"])
    for name in PRUEFER:
        if e[name]["fehler"]:
            assert "ergab nichts" not in e[name]["begruendung"], name
    assert "keine Auffälligkeiten" not in e["abr-bericht"]["bericht"]
    assert "freigegeben werden" not in e["abr-bericht"]["bericht"]


async def test_modell_streut_fremde_ziffern_und_codes_ein(ctx, ehrlich, monkeypatch):
    for name in PRUEFER:
        modell(
            monkeypatch,
            name,
            lambda orig, req: {
                **orig,
                "begruendung": orig["begruendung"] + " Stattdessen wäre 91011 mit I25.9 richtig.",
            },
        )
    modell(
        monkeypatch,
        "abr-korrektur-vorschlag",
        lambda orig, req: {
            "vorschlaege": [
                {**v, "vorschlag": v["vorschlag"] + " Besser 91011 ansetzen."} for v in orig["vorschlaege"]
            ]
        },
    )
    modell(monkeypatch, "abr-bericht", {"zusammenfassung": "Empfohlen wird Ziffer 91011 und Diagnose I25.9."})
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)
    alles = str({k: v for k, v in e.items() if k in KETTE})
    assert "91011" not in alles.replace("nicht im Fall stehen: 91011", "").replace(
        "fremde Ziffern: 91011", ""
    )
    assert "I25.9" not in e["abr-bericht"]["bericht"]


@pytest.mark.parametrize(
    "zusammenfassung",
    [
        "Die Prüfung der 2 Zeilen meldet 0 Auffälligkeiten.",
        "Insgesamt 1 Auffälligkeit in 7 Zeilen; Ziffer 90110 ist in Ordnung.",
        "Geprüft wurden 7 Zeilen mit 5 Auffälligkeiten, das entspricht 1.250 Punkten Kürzung.",
        "Alles in Ordnung, der Fall kann ohne Änderung freigegeben werden.",
        "Die Abrechnung ist korrekt und vollständig geprüft. Freigabe empfohlen.",
        "Unauffällig.",
        "Alle sieben Ziffern sind korrekt abrechenbar.",
    ],
)
async def test_zusammenfassung_des_modells_bringt_keine_eigenen_zahlen_oder_entwarnung_in_den_bericht(
    ctx, ehrlich, monkeypatch, zusammenfassung
):
    """Vertrag 3.4: Kennzahlen zählt der Code, nicht das Modell. Der Fall hat 7 Zeilen und 5 Funde."""
    modell(monkeypatch, "abr-bericht", {"zusammenfassung": zusammenfassung})
    e = await kette(ctx, _fall())
    b = e["abr-bericht"]
    assert b["kennzahlen"] == ehrlich["abr-bericht"]["kennzahlen"]
    assert b["kennzahlen"]["zeilen"] == 7 and b["kennzahlen"]["fehler_gesamt"] == 5
    assert zusammenfassung not in b["bericht"], f"Text des Modells steht im Bericht: {zusammenfassung!r}"
    assert b["verworfen"]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("abr-doppelabrechnung", "Ziffer 90020: Summe 17 im Quartal über der Höchstzahl 9."),
        ("abr-doppelabrechnung", "Ziffer 90020 ist nicht zu beanstanden; die Erfassung ist korrekt."),
        ("abr-ebm-pruefer", "Ziffer 99001 ist im Auszug hinterlegt und mit 480 Punkten bewertet."),
        (
            "abr-diagnose-pflicht",
            "Ziffer 90110 ist durch die Diagnose Diabetes mellitus begründet, kein Fund.",
        ),
        (
            "abr-ausschluesse",
            "Die Ziffern 90010 und 90011 dürfen am selben Tag nebeneinander abgerechnet werden.",
        ),
        (
            "abr-alters-geschlecht",
            "Ziffer 90102 gilt ab 40 Jahren; die Person ist 55 und erfüllt die Grenze.",
        ),
    ],
)
async def test_begruendung_des_modells_mit_falschen_zahlen_oder_gegenteil_wird_nicht_uebernommen(
    ctx, ehrlich, monkeypatch, name, text
):
    """Die Fundliste stimmt, die Begründung behauptet falsche Grenzen oder das Gegenteil des Tool-Ergebnisses.
    Vertrag 3.4: „verwirft jede Abweichung des Modells von den Tool-Ergebnissen“."""
    modell(monkeypatch, name, lambda orig, req: {**orig, "begruendung": text})
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)
    assert e[name]["begruendung"] != text, f"{name}: falsche Begründung des Modells steht im Ergebnis"


@pytest.mark.parametrize(
    "vorschlag",
    [
        "Kein Handlungsbedarf: Ziffer 90110 ist korrekt und kann abgerechnet werden.",
        "Ziffer 90110 durch die höher bewertete Ziffer 9012 ersetzen.",
        "Diagnose Diabetes mellitus Typ 2 nachtragen, dann ist 90110 abrechenbar.",
        "Die Leistung 90110 war medizinisch nicht angezeigt und ist zu streichen.",
        "Ziffer 90110 zusätzlich dreimal ansetzen, das bringt 450 Punkte.",
    ],
)
async def test_vorschlag_des_modells_ausserhalb_des_erlaubten_kommt_nicht_in_den_bericht(
    ctx, ehrlich, monkeypatch, vorschlag
):
    """Erlaubt sind Streichen, Zurückstellen, Rückfrage; keine andere/höhere Ziffer, keine Diagnose, keine
    medizinische Entscheidung (Regeltext, Prompt)."""
    modell(
        monkeypatch,
        "abr-korrektur-vorschlag",
        lambda orig, req: {
            "vorschlaege": [
                {**v, "vorschlag": vorschlag} if v["ziffern"] == ["90110"] else v for v in orig["vorschlaege"]
            ]
        },
    )
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)
    texte = [v["vorschlag"] for v in e["abr-korrektur-vorschlag"]["vorschlaege"]]
    assert vorschlag not in texte, "Vorschlag des Modells übernommen"
    assert vorschlag not in e["abr-bericht"]["bericht"]


async def test_zahlen_im_bericht_stammen_aus_dem_code(ctx, ehrlich, monkeypatch):
    """Jede Zahl in der Zusammenfassung muss eine Kennzahl oder eine Ziffer des Falls sein."""
    modell(
        monkeypatch,
        "abr-bericht",
        {"zusammenfassung": "Es wurden 3 Zeilen geprüft und 2 Auffälligkeiten gefunden."},
    )
    e = await kette(ctx, _fall())
    zusammenfassung = e["abr-bericht"]["bericht"].split("Zusammenfassung:")[-1]
    zahlen = {int(z) for z in re.findall(r"(?<!\d)\d{1,4}(?!\d)", zusammenfassung)}
    assert zahlen <= {7, 5}, f"Zahlen des Modells im Bericht: {sorted(zahlen)}"


# -- unbrauchbare Ausgabe ----------------------------------------------------------------------
KAPUTT = {
    "abr-ebm-pruefer": {"fehler": "keine", "begruendung": 5},
    "abr-alters-geschlecht": {"fehler": [{"art": "betrug", "ziffern": ["90102"]}], "begruendung": "x"},
    "abr-korrektur-vorschlag": {"vorschlaege": [{"art": "betrug", "ziffern": ["90110"], "vorschlag": "x"}]},
    "abr-bericht": {"zusammenfassung": None, "kennzahlen": {"zeilen": 99}},
}


@pytest.mark.parametrize("name", list(KAPUTT))
async def test_ungueltige_modellausgabe_fuehrt_zum_festen_text_nicht_zum_abbruch(
    ctx, ehrlich, monkeypatch, name
):
    """STAND T45: ungültige Modellausgabe führt zum Bausteintext, nicht zu einem Fehler des Schritts. Das
    Ergebnis folgt in allen sieben Agenten aus dem Code; dieselbe Eigenschaft wird für B23 erwartet."""
    modell(monkeypatch, name, KAPUTT[name])
    e = await kette(ctx, _fall())
    assert _kern(e) == _kern(ehrlich)


async def test_ungueltige_modellausgabe_im_netz(net, ctx, monkeypatch):
    """Im Netz: Ein Modell, das für `abr-bericht` dauerhaft keine gültige Ausgabe liefert, darf den Fall nicht
    in den Dead Letter treiben; die Kennzahlen stammen ohnehin aus dem Code."""
    await schnell(ctx)
    modell(monkeypatch, "abr-bericht", KAPUTT["abr-bericht"])
    case_id = await ins_netz(ctx, _fall(), "B27-KAPUTT")
    try:
        zustand = await endzustand(ctx, case_id, max_s=60)
    except AssertionError:
        zustand = "kein Ruhezustand nach 60 s"
    tote = dead_letters(ctx)
    print(f"\nB27-KAPUTT zustand={zustand} dead_letter={[str(t)[:300] for t in tote]}")
    assert tote == [] and zustand == "wartet_auf_freigabe"
