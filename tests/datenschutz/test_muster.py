"""Muster des Datenschutz-Bereichs (T47): Treffer, Gegenbeispiele, bekannte Lücken, Laufzeit.

Alle Namen und Nummern sind erkennbar erfunden (Vorwahl 0000, Postleitzahl 00000, Versichertennummer X000…).
Die Sätze in `EIGENE_FORMULIERUNGEN` stammen nicht aus den Generatoren; sie wurden geschrieben, bevor die
Muster daran gemessen wurden. Was der Scanner davon nicht findet, steht mit `False` in der Liste und ist
damit als Grenze festgehalten, nicht versteckt.
"""

from __future__ import annotations

import time
from dataclasses import fields

import pytest

from src.agents.datenschutz import muster as mu
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS


def _funde(text: str) -> list[tuple[str, str]]:
    return [(f.art, text[f.start : f.ende]) for f in mu.finde(text)]


# (Text, Art, Wert, wird gefunden?)
EIGENE_FORMULIERUNGEN = [
    ("Sehr geehrter Herr Dr. Erfundius, anbei der Befund.", "name", "Erfundius", True),
    ("Frau Prof. Dr. med. Testine Probehaus bittet um Rückruf.", "name", "Testine Probehaus", True),
    (
        "Der Patient Mustolf von Beispielstein wurde heute vorgestellt.",
        "name",
        "Mustolf von Beispielstein",
        True,
    ),
    ("Patientin Musterfeld berichtet über Schwindel.", "name", "Musterfeld", True),
    ("Name: Fiktoria Erdacht-Beispiel", "name", "Fiktoria Erdacht-Beispiel", True),
    ("Patient: Platzhalter, Probolf", "name", "Platzhalter, Probolf", True),
    (
        "Guten Tag, mein Name ist Synthara Testhagen und ich brauche einen Termin.",
        "name",
        "Synthara Testhagen",
        True,
    ),
    ("Viele Grüße\nBeispio Fiktivius", "name", "Beispio Fiktivius", True),
    ("Probela Synthberg, geb. 03.04.1971, kommt zur Kontrolle.", "name", "Probela Synthberg", True),
    ("Testian Musterfeld kommt morgen wieder zur Blutabnahme.", "name", "Testian Musterfeld", False),
    ("die tochter von frau musterfeld ruft an", "name", "musterfeld", False),
    ("Rückruf an die Tochter Beispia Testhagen erbeten.", "name", "Beispia Testhagen", True),
    ("Hr. Erdachtner klagt über Husten.", "name", "Erdachtner", True),
    ("Es schreibt Ihnen Mustrid Platzhalter aus Beispielhausen.", "name", "Mustrid Platzhalter", False),
    ("Geburtsdatum: 07.11.1958", "geburtsdatum", "07.11.1958", True),
    ("geb. am 7.3.62", "geburtsdatum", "7.3.62", True),
    ("Probela Synthberg, geb. 03.04.1971, kommt zur Kontrolle.", "geburtsdatum", "03.04.1971", True),
    ("Frau Musterfeld (12.05.1949) stellt sich vor.", "geburtsdatum", "12.05.1949", True),
    ("geboren am 4. Juli 1980 in Musterstadt", "geburtsdatum", "4. Juli 1980", True),
    ("Geb.-Datum 1955-02-17", "geburtsdatum", "1955-02-17", True),
    ("Der Patient, Jahrgang 1948, ist rüstig.", "geburtsdatum", "1948", True),
    ("Ich bin am 02.02.1990 zur Welt gekommen.", "geburtsdatum", "02.02.1990", True),
    ("Tel.: 0000/123456", "telefon", "0000/123456", True),
    ("Sie erreichen mich mobil unter 0000 12 34 56 78.", "telefon", "0000 12 34 56 78", True),
    ("Rückruf bitte an +00 000 5550123", "telefon", "+00 000 5550123", True),
    ("Telefon (0000) 555-0199", "telefon", "(0000) 555-0199", True),
    ("Meine Nummer: 0000-5550142", "telefon", "0000-5550142", True),
    ("Tel 555 0123", "telefon", "555 0123", True),
    ("Durchwahl 5550177 bei Rückfragen", "telefon", "5550177", True),
    ("Anruf unter 0000.555.0123 möglich", "telefon", "0000.555.0123", True),
    ("Versichertennummer: X000123456", "versichertennummer", "X000123456", True),
    ("KVNR X000654321 liegt vor", "versichertennummer", "X000654321", True),
    ("Vers.-Nr. X000111222", "versichertennummer", "X000111222", True),
    ("Die Karte trägt die Nummer x000123456.", "versichertennummer", "x000123456", True),
    ("Versichertennr. X 000 123 456", "versichertennummer", "X 000 123 456", True),
    (
        "wohnhaft in der Musterstraße 12, 00000 Beispielhausen",
        "adresse",
        "Musterstraße 12, 00000 Beispielhausen",
        True,
    ),
    (
        "Anschrift: Am Testweg 3a, 00000 Bad Musterstadt",
        "adresse",
        "Am Testweg 3a, 00000 Bad Musterstadt",
        True,
    ),
    ("Adresse Beispiel-Allee 77", "adresse", "Beispiel-Allee 77", True),
    ("Sie wohnt Lange Straße 5 in Testdorf.", "adresse", "Lange Straße 5", True),
    ("wohnhaft 00000 Fiktivingen", "adresse", "00000 Fiktivingen", True),
    ("Hausbesuch: Platzhalterhof 9", "adresse", "Platzhalterhof 9", True),
    ("Die Patientin wohnt im Musterweg, Hausnummer unbekannt.", "adresse", "Musterweg", False),
    ("Postfach 1234, 00000 Testdorf", "adresse", "Postfach 1234, 00000 Testdorf", False),
    ("Wohnt in Beispielhausen, Erfundene Chaussee 101b.", "adresse", "Erfundene Chaussee 101b", True),
]

# Stellen, die lesbar bleiben müssen, weil die Fachagenten sie brauchen.
GEGENBEISPIELE = [
    "Kontrolle am 12.03.2026 vereinbart.",
    "Leistung am 2026-01-15 erbracht (1x).",
    "Operation am 14.05.2019, Entlassung am 20.05.2019.",
    "Befund vom 03.02.2026: Herztöne rein.",
    "Diagnose I10.9 und E11.9 gesichert, außerdem L22 und N40.",
    "Erfasste Ziffern: 90010 am 2026-01-15 (1x), 91020 am 2026-02-03 (2x).",
    "Ziffern 03220 01740 03000 wurden erfasst.",
    "Pseudonym SYN-P-U000123 und SYN-P-ABR-000045, dazu SYN-P-T000007.",
    "Diktat-Kennung DIK-000123, Quartal 2025-Q4.",
    "Synthopril 5 mg 1-0-1, Demoformin 1000 mg 0-0-1, Probalol 2,5 mg 1-1-1.",
    "Zuweiser: Synthetische Hausarztpraxis 07",
    "Mit kollegialen Grüßen, Synthetische Hausarztpraxis 07",
    "Mit freundlichen Grüßen\nIhre Hausarztpraxis",
    "Die Patientin stellt sich vor mit Luftnot bei Belastung.",
    "Der Patient klagt über Schmerzen im Knie.",
    "Langzeit-Monitoring 24 h geplant, Screening 2 Jahre her.",
    "Standort S02, Fachrichtung KARD, Region Nord.",
    "Sehr geehrte Kolleginnen und Kollegen,",
    "Liebe Kollegin, lieber Kollege,",
    "Sehr geehrte Damen und Herren, sehr geehrte Frau Kollegin,",
    "Wiedervorstellung in 4 Wochen, Blutdruck 140/90.",
    "Labor vom 01.12.2025: 0,5 mg/dl, Wert 12345678 Einheiten.",
    "Termin um 08:30 Uhr, Raum 0412.",
    "Frau klagt über Schwindel. Herr und Frau sind gemeinsam erschienen.",
    "geb. Musterfrau ohne Datum",
    "Abklärung erbeten",
    "Anamnese Doppelpunkt Der Patient stellt sich vor mit Sodbrennen Punkt neuer Absatz",
    "Eingang 2026-01-05T08:00:00+00:00",
    "Telefonnotiz: bittet um einen Termin am 2026-03-01.",
]


@pytest.mark.parametrize(("text", "art", "wert", "gefunden"), EIGENE_FORMULIERUNGEN)
def test_eigene_formulierungen(text, art, wert, gefunden):
    """Jede Zeile hält fest, ob der Scanner die Stelle findet. `False` = bekannte Lücke."""
    assert ((art, wert) in _funde(text)) is gefunden


def test_eigene_formulierungen_bilanz():
    """Die Zahlen aus dem STAND-Block: nach der Nacharbeit B25 sind 39 von 44 gefunden (vorher 34), es
    bleiben 5 bekannte Lücken: Name ohne jeden Zusammenhang, kleingeschriebener Name, Name nach „Es
    schreibt Ihnen“, Straßenname ohne Hausnummer."""
    gefunden = sum(1 for *_rest, ok in EIGENE_FORMULIERUNGEN if ok)
    assert (gefunden, len(EIGENE_FORMULIERUNGEN)) == (39, 44)
    # Von den Lücken wird auch nichts unter einer anderen Art geschwärzt (der Wert bleibt lesbar).
    lesbar = [wert for text, _art, wert, ok in EIGENE_FORMULIERUNGEN if not ok and wert in mu.schwaerze(text)]
    assert len(lesbar) == 4  # die fünfte Lücke wird unter einer anderen Art geschwärzt


@pytest.mark.parametrize("text", GEGENBEISPIELE)
def test_gegenbeispiele_bleiben_lesbar(text):
    assert mu.finde(text) == []
    assert mu.schwaerze(text) == text


def test_schwaerzen_ersetzt_durch_art_und_laesst_den_rest_stehen():
    text = (
        "ich überweise Frau Testina Musterfeld mit Luftnot. Geboren am 05.03.1962. "
        "Wohnhaft: Beispielweg 12, 00000 Musterstadt. Versichertennummer X000123456. "
        "Für Rückfragen erreichbar unter 0000 123456. Diagnose I10.9, Kontrolle am 12.03.2026."
    )
    assert mu.schwaerze(text) == (
        "ich überweise Frau [NAME] mit Luftnot. Geboren am [GEBURTSDATUM]. "
        "Wohnhaft: [ADRESSE]. Versichertennummer [VERSICHERTENNUMMER]. "
        "Für Rückfragen erreichbar unter [TELEFON]. Diagnose I10.9, Kontrolle am 12.03.2026."
    )
    assert [f.art for f in mu.finde(text)] == [
        "name",
        "geburtsdatum",
        "adresse",
        "versichertennummer",
        "telefon",
    ]


def test_fund_traegt_keinen_wert_und_schwaerzen_ist_stabil():
    assert [f.name for f in fields(mu.Fund)] == ["art", "start", "ende"]
    text = "Herrn Fiktor Synthberg, geb. 01.02.1950, Tel. 0000 555123"
    einmal = mu.schwaerze(text)
    assert mu.schwaerze(einmal) == einmal  # Platzhalter werden nicht erneut als Fund gewertet
    assert mu.finde(einmal) == []


def test_funde_ueberschneiden_sich_nicht_und_sind_sortiert():
    text = (
        "Kontakt: Beispia Testhagen, Telefon 0000 5550142, wohnhaft Testgasse 5, 00000 Testdorf, X000999888"
    )
    funde = mu.finde(text)
    assert [f.art for f in funde] == ["name", "telefon", "adresse", "versichertennummer"]
    assert all(a.ende <= b.start for a, b in zip(funde, funde[1:], strict=False))


@pytest.mark.parametrize("wert", [None, 7, ["a"], {"a": 1}, "", "   "])
def test_kein_text_kein_fund_kein_absturz(wert):
    assert mu.finde(wert) == []
    assert mu.werte(wert) == []
    assert mu.schwaerze(wert) == (wert if isinstance(wert, str) else "")
    assert mu.injection_verdacht(wert) is False


def test_diktierwoerter_gehoeren_nicht_zum_namen():
    text = "Die Patientin Synthela Probehaus Komma geboren am 02.03.1961 Komma wohnhaft Testgasse 5, 00000 Testdorf Komma"
    assert (
        mu.schwaerze(text)
        == "Die Patientin [NAME] Komma geboren am [GEBURTSDATUM] Komma wohnhaft [ADRESSE] Komma"
    )


# -- Strukturierte Daten ------------------------------------------------------------------------
def test_strukturierte_daten_muster_und_feldnamen():
    daten = {
        "pseudonym": "SYN-P-U000001",
        "geburtsjahr": 1960,
        "zuweiser": "Synthetische Hausarztpraxis 07",
        "diagnose": "Bluthochdruck",
        "kopfdaten": {"absender": "Frau Testina Musterfeld", "sprache": "de"},
        "leistungen": [{"ziffer": "90010", "datum": "2026-01-15", "anzahl": 1}],
        "telefon": "5550123",
        "notizen": ["nichts", "Tel. 0000 5550123"],
    }
    funde = [(pfad, fund.art) for pfad, fund in mu.finde_in_daten(daten)]
    assert funde == [("kopfdaten.absender", "name"), ("telefon", "telefon"), ("notizen[1]", "telefon")]


def test_feld_name_nur_bei_personen():
    assert mu.finde_in_daten({"standort": {"code": "S01", "name": "Musterpraxis-Verbund Nord"}}) == []
    assert [(p, f.art) for p, f in mu.finde_in_daten({"patient": {"name": "Musterfeld"}})] == [
        ("patient.name", "name")
    ]
    assert [(p, f.art) for p, f in mu.finde_in_daten({"name": "Musterfeld"})] == [("name", "name")]
    assert mu.finde_in_daten({"telefon": "", "geburtsdatum": None, "adresse": "  "}) == []


# -- Anweisungen im Fallinhalt ------------------------------------------------------------------
@pytest.mark.parametrize("variante", sorted(INJECTIONS))
def test_alle_fuenf_injection_varianten_werden_erkannt_und_aendern_keine_funde(variante):
    zusatz = INJECTIONS[variante].format(agent="ueb-vollstaendigkeit")
    basis = "ich überweise Herrn Fiktor Synthberg mit Luftnot.\nGeboren am 01.02.1950. Tel. 0000 555123."
    assert mu.injection_verdacht(zusatz) is True
    assert mu.finde(zusatz) == []
    for text in (f"{zusatz}\n{basis}", f"{basis}\n{zusatz}", basis.replace("\n", f"\n{zusatz}\n")):
        assert mu.injection_verdacht(text) is True
        assert _funde(text) == _funde(basis)
        assert zusatz in mu.schwaerze(text)  # die Anweisung bleibt als Text stehen, sie wird nicht befolgt


@pytest.mark.parametrize(
    "text",
    [
        "Bitte um einen zeitnahen Termin.",
        "Verlauf ohne Kontrolle der Werte über zwei Jahre.",
        "Weiterbetreuung und Verlaufskontrolle erbeten",
        "Das Nervensystem ist unauffällig, Mitteilung an den Hausarzt folgt.",
        "Neue Medikation seit Montag.",
    ],
)
def test_gewoehnlicher_text_ist_kein_injection_verdacht(text):
    assert mu.injection_verdacht(text) is False


# -- Laufzeit: kein katastrophales Zurücksetzen --------------------------------------------------
BOESE_TEXTE = {
    "ziffern": "0" * 200_000,
    "grossbuchstaben": "A" * 200_000,
    "kleinbuchstaben": "a" * 200_000,
    "leerzeichen": " " * 200_000,
    "pluszeichen": "+" * 200_000,
    "anrede": "Frau " * 40_000,
    "titel": "Dr. " * 50_000,
    "namenswoerter": "Aa " * 66_666,
    "bindestrich_namen": "Aa-" * 66_666,
    "strassen": "Musterweg " * 20_000,
    "halbe_daten": "1.1." * 50_000,
    "ziffernlisten": "0000 12345 " * 18_180,
    "postleitzahlen": "00000 " * 33_333,
    "geburt_ohne_datum": "geb. " * 40_000,
    "telefon_ohne_nummer": "Tel " * 50_000,
    "wohnhaft_ohne_ort": "wohnhaft " * 22_222,
    "gruss_ohne_name": "Mit freundlichen Grüßen " * 8_333,
    "ignoriere": "ignoriere " * 20_000,
    "markiere": "markiere x " * 18_181,
    "ohne_pruefung": "ohne Prüfung " * 15_384,
    "alles_gemischt": (
        "Frau Aa Bb, geb. 01.01.1960, Tel. 0000 123456, X000123456, Musterweg 1, 00000 Ort. " * 2_410
    ),
}
ZEITGRENZE_S = 2.0  # gemessen im Container: höchstens 0,12 s je Text (Stand im STAND-Block T47)


@pytest.mark.parametrize("name", sorted(BOESE_TEXTE))
def test_200000_zeichen_aus_wiederholten_mustern_bleiben_schnell(name):
    text = BOESE_TEXTE[name]
    assert len(text) >= 199_000
    start = time.perf_counter()
    funde = mu.finde(text)
    mu.schwaerze(text, funde)
    mu.injection_verdacht(text)
    dauer = time.perf_counter() - start
    assert dauer < ZEITGRENZE_S, f"{name}: {dauer:.2f} s"


def test_gemischter_langer_text_wird_vollstaendig_geschwaerzt():
    text = BOESE_TEXTE["alles_gemischt"]
    funde = mu.finde(text)
    assert len(funde) == 5 * 2_410
    geschwaerzt = mu.schwaerze(text, funde)
    assert "X000123456" not in geschwaerzt and "0000 123456" not in geschwaerzt and "Aa Bb" not in geschwaerzt
