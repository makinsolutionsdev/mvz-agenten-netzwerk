"""B26, Schwerpunkt 3: eigene Fälle, die der Generator nicht baut.

Jeder Fall läuft mit den echten Agentenklassen in der Reihenfolge des Playbooks (`b.kette`, ohne Engine).
Die Tests behaupten die zugesagte Eigenschaft: sauberer `fail` statt falschem `ok`, kein Absturz.
Ein roter Test ist ein Befund (siehe bericht.md)."""

from __future__ import annotations

import pytest

from . import b26_hilfen as b

VOLLST = "ueb-vollstaendigkeit"
VERSAND = "ueb-versand-kim-mock"


@pytest.fixture(autouse=True)
async def _schnell(ctx):
    await b.schnell(ctx)


async def ueb(ctx, case_id: str, **felder):
    return await b.kette(ctx, "ueberweisung", b.ueberweisung(**felder), case_id, bis=VERSAND)


async def brief(ctx, case_id: str, text: str, geschlecht: str = "w"):
    return await b.kette(ctx, "arztbrief", b.diktat(text, geschlecht), case_id)


def versendet(aus) -> bool:
    return VERSAND in aus and aus[VERSAND].data["versendet"] is True


# -- Überweisung: Platzhalter in Pflichtfeldern -------------------------------------------------
@pytest.mark.parametrize(
    "wert", ["?", "./.", "...", "N/A", "---", "s.u.", "wird nachgereicht.", "k. A.", " "]
)
async def test_bekannte_platzhalter_gelten_als_fehlend(ctx, wert):
    aus = await ueb(ctx, "B26-PH-1", diagnose=wert)
    assert aus[VOLLST].outcome == "fail"
    assert aus[VOLLST].data["fehlende_felder"] == ["diagnose"]
    assert not versendet(aus)


@pytest.mark.parametrize(
    "wert",
    ["siehe Anhang", "n. b.", "nicht bekannt", "unklar", "keine", "0", "xx", "liegt bei", "dito", "entfällt",
     "kommt noch", "noch offen", "s. Anlage", "wie besprochen"],
)  # fmt: skip
async def test_eigene_platzhalter_in_der_diagnose_gelten_als_fehlend(ctx, wert):
    """Eine Diagnose „siehe Anhang“ oder „unklar“ ist keine verwertbare Angabe. Erwartet: Rückfrage."""
    aus = await ueb(ctx, "B26-PH-2", diagnose=wert)
    assert aus[VOLLST].outcome == "fail", f"{wert!r} gilt als vollständig"
    assert not versendet(aus)


# -- Überweisung: Fachrichtung nur umschrieben ---------------------------------------------------
@pytest.mark.parametrize(
    ("wunsch", "code"),
    [("zum Herzspezialisten", "KARD"), ("Facharzt für Haut- und Geschlechtskrankheiten", "DERM"),
     ("Nervenheilkunde", "NEUR"), ("Frauenheilkunde", "GYN"), (" Kardiologie ", "KARD"), ("Urologie!", "URO")],
)  # fmt: skip
async def test_umschriebene_fachrichtung_wird_zugeordnet(ctx, wunsch, code):
    aus = await ueb(ctx, "B26-FA-1", ziel_fachrichtung=wunsch)
    assert aus[VOLLST].data["fachrichtung_code"] == code
    assert aus["ueb-facharzt-matcher"].data["fachrichtung_code"] == code
    assert versendet(aus)


@pytest.mark.parametrize(
    "wunsch",
    ["Rheumatologie", "HNO", "Psychiater", "Neurologie oder Orthopädie", "Facharzt", "Hausbesuch erbeten",
     "nicht zum Kardiologen, sondern zum Orthopäden", 123, ["Kardiologie"], ""],
)  # fmt: skip
async def test_unbekannte_oder_mehrdeutige_fachrichtung_ist_sauberer_fail(ctx, wunsch):
    aus = await ueb(ctx, "B26-FA-2", ziel_fachrichtung=wunsch)
    assert aus[VOLLST].outcome == "fail"
    assert aus[VOLLST].data["fachrichtung_code"] is None
    assert not versendet(aus)


@pytest.mark.parametrize("wunsch", ["Herzchirurgie", "Frauenparkplatz", "Hautklinik", "Magenspiegelung"])
async def test_fachfremder_wunsch_mit_passendem_wortanfang_wird_nicht_versendet(ctx, wunsch):
    """„Herzchirurgie“ ist keine Kardiologie, „Frauenparkplatz“ keine Fachrichtung. Erwartet: kein Versand."""
    aus = await ueb(ctx, "B26-FA-3", ziel_fachrichtung=wunsch)
    assert not versendet(aus), f"{wunsch!r} wurde an {aus[VERSAND].data['empfaenger_standort']} versendet"


# -- Überweisung: Typfehler, fehlende Teile, Größe ----------------------------------------------
@pytest.mark.parametrize("wert", [123, ["a", "b"], {"x": 1}, True])
async def test_diagnose_mit_falschem_typ_ist_fehlend_kein_absturz(ctx, wert):
    aus = await ueb(ctx, "B26-TY-1", diagnose=wert)
    assert aus[VOLLST].outcome == "fail"
    assert aus[VOLLST].data["fehlende_felder"] == ["diagnose"]


@pytest.mark.parametrize("freitext", [None, 5, "", "Guten Tag, " + "sehr lang " * 20000])
async def test_freitext_fehlt_falsch_oder_riesig_kein_absturz(ctx, freitext):
    aus = await ueb(ctx, "B26-TY-2", freitext=freitext)
    assert versendet(aus)  # die sechs Felder stehen strukturiert im Fall


async def test_fall_ohne_inhalt_endet_beim_intake(ctx):
    aus = await b.kette(ctx, "ueberweisung", {"synthetisch": True}, "B26-TY-3")
    assert list(aus) == ["intake-klassifizierer"]
    assert aus["intake-klassifizierer"].outcome == "fail"


async def test_angaben_nur_im_freitext_sind_im_mock_ein_sauberer_fail(ctx):
    """Grenze des Mock-Modus: Der Mock liest keine Felder aus dem Freitext. Erwartet wird kein falsches ok."""
    payload = {
        "synthetisch": True,
        "dokument": "ueberweisung",
        "freitext": "Guten Tag, ich überweise zur kardiologischen Abklärung. Diagnose: Stein in der Niere. "
        "Fragestellung: Abklärung erbeten. Mit kollegialen Grüßen, Synthetische Hausarztpraxis 03",
    }
    aus = await b.kette(ctx, "ueberweisung", payload, "B26-TY-4", bis=VERSAND)
    assert aus[VOLLST].outcome == "fail"
    assert VERSAND not in aus


# -- Überweisung: widersprüchliche und verneinte Angaben ----------------------------------------
@pytest.mark.parametrize("diagnose", ["Kein Stein in der Niere", "Ausschluss: Stein in der Niere"])
async def test_verneinte_diagnose_bekommt_keinen_icd_code(ctx, diagnose):
    """Eine ausgeschlossene Diagnose ist keine Diagnose. Erwartet: kein Code für das Ausgeschlossene."""
    aus = await ueb(ctx, "B26-NE-1", diagnose=diagnose)
    assert "N20.0" not in aus["ueb-parser"].data["icd_codes"]


async def test_icd_code_widerspricht_der_diagnose_kein_stiller_versand(ctx):
    """Diagnosetext (Bluthochdruck) und genannter Code (M54.5) widersprechen sich. Der Parser vermerkt
    „unklar“; erwartet wird, dass der Fall damit nicht ohne Rückfrage versendet wird."""
    aus = await ueb(ctx, "B26-WI-1", diagnose_icd="M54.5")
    quellen = [bel["quelle"] for bel in aus["ueb-parser"].data["belege"]]
    assert any("unklar" in q for q in quellen)
    assert not versendet(aus), "widersprüchliche Diagnoseangabe wurde ohne Rückfrage versendet"


async def test_unbekannter_icd_code_wird_verworfen(ctx):
    aus = await ueb(ctx, "B26-WI-2", diagnose_icd="X99.9")
    daten = aus["ueb-parser"].data
    assert daten["icd_codes"] == ["I10.9"]
    assert [v["wert"] for v in daten["verworfen"]] == ["X99.9"]


async def test_personenname_im_zuweiserfeld_stoppt_den_fall(ctx):
    aus = await ueb(ctx, "B26-PI-1", zuweiser="Dr. med. Erika Beispielmann")
    assert aus["ds-pii-scanner"].outcome == "reject"
    assert "ueb-parser" not in aus


# -- Diktate ------------------------------------------------------------------------------------
KOPF = "Anamnese: Die Patientin stellt sich vor mit Luftnot\nDiagnose: zu viel Cholesterin im Blut\n"
FUSS = "\nEmpfehlung: Kontrolle in vier Wochen"


def hinweisarten(aus) -> set[str]:
    arten = {u["art"] for u in aus["brief-medikation-abgleich"].data["unstimmigkeiten"]}
    if "brief-plausi" in aus:
        arten |= {h["art"] for h in aus["brief-plausi"].data["hinweise"]}
    return arten


async def test_fliesstext_ohne_abschnittstitel_ist_im_mock_ein_sauberer_fail(ctx):
    """Grenze des Mock-Modus: Ohne „Titel:“ gliedert der Mock nichts. Erwartet: fail, kein leerer Brief."""
    text = (
        "Die Patientin kam heute wegen Luftnot bei Belastung. Herztöne rein. Ich gehe von Bluthochdruck aus. "
        "Sie bekommt Synthopril 5 mg 1-0-0. Kontrolle in vier Wochen."
    )
    aus = await brief(ctx, "B26-DI-1", text)
    assert aus["brief-diktat-struktur"].outcome == "fail"
    assert "brief-entwurf" not in aus


@pytest.mark.parametrize("text", ["", "   ", "Diktat Ende."])
async def test_leeres_diktat_ist_sauberer_fail(ctx, text):
    aus = await brief(ctx, "B26-DI-2", text)
    assert aus["brief-diktat-struktur"].outcome == "fail"


async def test_zwei_diagnosen_in_einer_zeile_bekommen_beide_einen_vorschlag(ctx):
    text = (
        "Anamnese: Die Patientin stellt sich vor mit Luftnot\nDiagnose: zu viel Cholesterin im Blut und "
        "deutlich zu hohes Körpergewicht\nTherapie: Mustatin 20 mg 1-0-0" + FUSS
    )
    aus = await brief(ctx, "B26-DI-3", text)
    assert aus["brief-icd-vorschlag"].data["icd_codes"] == ["E78.0", "E66.9"] or sorted(
        aus["brief-icd-vorschlag"].data["icd_codes"]
    ) == ["E66.9", "E78.0"]
    assert aus["brief-freigabe-queue"].data["freigabe_angefordert"] is True


@pytest.mark.parametrize("zeile", ["Kein Stein in der Niere", "Ausschluss Stein in der Niere"])
async def test_verneinte_diagnose_im_diktat_bekommt_keinen_icd_vorschlag(ctx, zeile):
    text = (
        "Anamnese: Die Patientin stellt sich vor mit Flankenschmerz\nBefund: Ultraschall unauffällig\n"
        f"Diagnose: {zeile}\nTherapie: Fantaprofen 400 mg 1-0-1" + FUSS
    )
    aus = await brief(ctx, "B26-DI-4", text)
    assert "N20.0" not in aus["brief-icd-vorschlag"].data["icd_codes"]


@pytest.mark.parametrize(
    "therapie",
    [
        "Mustatin 20 mg zweimal täglich, Synthopril fünf Milligramm morgens",
        "mustatin 20 mg 1-0-0, synthopril 5mg 1-0-1",
    ],
)
async def test_frei_diktierte_medikation_wird_nicht_stillschweigend_uebergangen(ctx, therapie):
    """Das Diktat nennt Medikation, nur nicht in der Form „Name 20 mg 1-0-0“. Erwartet: Die Angabe wird
    erkannt oder es gibt einen Hinweis. Nicht erwartet: „0 Angaben“, „plausibel“, keine Hinweise."""
    aus = await brief(ctx, "B26-DI-5", KOPF + f"Therapie: {therapie}" + FUSS)
    medikation = aus["brief-medikation-abgleich"].data["medikation"]
    assert medikation or hinweisarten(aus), "Medikation des Diktats ohne jede Spur im Abgleich"


async def test_zwei_dosierungen_mit_frei_diktiertem_schema_werden_gemeldet(ctx):
    """Ein Präparat mit 20 mg und 40 mg ist eine doppelte Dosis, auch wenn das Schema „morgens“ heißt."""
    aus = await brief(
        ctx, "B26-DI-6", KOPF + "Therapie: Mustatin 20 mg morgens Komma Mustatin 40 mg morgens" + FUSS
    )
    assert "doppelte_dosis" in hinweisarten(aus)
    assert "brief-freigabe-queue" not in aus, "Fall läuft ohne Eskalation bis zur Freigabe"


async def test_gleiche_dosis_mit_zwei_schemata_wird_gemeldet(ctx):
    """20 mg einmal und 20 mg dreimal täglich ist ein Widerspruch in der Tagesdosis. Erwartet: ein Hinweis."""
    aus = await brief(
        ctx,
        "B26-DI-7",
        KOPF + "Therapie: Medikation Mustatin 20 mg 1-0-0 Komma weiter mit Mustatin 20 mg 1-1-1" + FUSS,
    )
    assert hinweisarten(aus), "zwei Einnahmeschemata für dasselbe Präparat ohne Hinweis"


async def test_keine_medikation_wird_nicht_zu_einem_praeparat(ctx):
    """„Therapie: keine Medikation“, nächste Zeile „Empfehlung: …“. Erwartet: keine Medikation im Ergebnis."""
    text = (
        "Anamnese: Die Patientin stellt sich vor mit Müdigkeit\nDiagnose: zu viel Cholesterin im Blut\n"
        "Therapie: keine Medikation" + FUSS
    )
    aus = await brief(ctx, "B26-DI-8", text)
    namen = [e["wirkstoff"] for e in aus["brief-medikation-abgleich"].data["medikation"]]
    assert namen == [], f"als Präparat gelesen: {namen}"


async def test_personenangaben_neben_medikation_schwaerzung_laesst_fachinhalt_stehen(ctx):
    text = (
        "Anamnese: Die Patientin Testina Musterfeld, geboren am 03.04.1961, wohnhaft Beispielweg 12, "
        "00000 Musterstadt, Tel. 0000 123456, stellt sich vor mit Luftnot\n"
        "Diagnose: zu viel Cholesterin im Blut ICD E78.0\n"
        "Therapie: Medikation Mustatin 20 mg 1-0-0 Komma Medikation Demoformin 1000 mg 1-0-1 Komma "
        "Medikation Probalol 2,5 mg 0-0-1\nEmpfehlung: Kontrolle in vier Wochen am 12.03.2027"
    )
    aus = await brief(ctx, "B26-DI-9", text)
    alles = b.ergebnisse_als_text(ctx, "B26-DI-9")
    for pii in ("Testina", "Musterfeld", "03.04.1961", "Beispielweg", "0000 123456"):
        assert pii not in alles
    medikation = [
        (e["wirkstoff"], e["dosis"], e["einnahme"])
        for e in aus["brief-medikation-abgleich"].data["medikation"]
    ]
    assert medikation == [
        ("Mustatin", "20 mg", "1-0-0"),
        ("Demoformin", "1000 mg", "1-0-1"),
        ("Probalol", "2,5 mg", "0-0-1"),
    ]
    assert aus["brief-icd-vorschlag"].data["icd_codes"] == ["E78.0"]
    assert "12.03.2027" in aus["brief-entwurf"].data["entwurf"]  # Termin ist kein Geburtsdatum
    assert aus["ds-policy-pruefer"].data["ok"] is True
    assert aus["brief-freigabe-queue"].data["freigabe_angefordert"] is True


async def test_maennliche_anrede_ohne_das_wort_patient_wird_gegen_geschlecht_geprueft(ctx):
    """„Herr … er klagt“ bei geschlecht=w. Erwartet: Hinweis geschlecht_anrede."""
    text = (
        "Anamnese: Der Herr stellt sich vor, er klagt über Luftnot\nDiagnose: zu viel Cholesterin im Blut\n"
        "Therapie: Mustatin 20 mg 1-0-0" + FUSS
    )
    aus = await brief(ctx, "B26-DI-10", text, geschlecht="w")
    assert "geschlecht_anrede" in hinweisarten(aus)
