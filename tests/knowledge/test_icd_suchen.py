"""`icd_suchen(text)`: neuntes Lookup-Tool (Nachtrag zu Vertrag 1.3 nach B13-1, Entscheidung E17).

Drei Teile:
1. Verhalten gegen die echten Beispieldaten (`schema.connect()`): jede der 55 Bezeichnungen findet genau
   ihren Code, in allen verlangten Schreibweisen.
2. Verhalten gegen die Test-Datenbank aus `conftest.py` und gegen eigens ergänzte Zeilen (Grenze 10,
   Verwechslungszeichen, zerlegte Umlaute).
3. Messung über den Generator `gen-ueberweisung-diktat` im Mock: 300 Diktate, 300 Überweisungen.
   Zahlen ausgeben: `pytest -q -s tests/knowledge/test_icd_suchen.py -k messung`.
"""

from __future__ import annotations

import json
import unicodedata

import pytest

from src.knowledge import schema
from src.knowledge.tools import icd_suchen, lookups
from tests.knowledge.conftest import baue_testdb

VORSATZ = "Beispiel:"
KEIN_TREFFER = {"gefunden": False, "treffer": [], "abgeschnitten": False}


def _eintraege() -> list[tuple[str, str]]:
    return [
        (z["code"], z["bezeichnung"])
        for z in schema.connect().execute("SELECT code, bezeichnung FROM icd ORDER BY code").fetchall()
    ]


def _kern(bezeichnung: str) -> str:
    assert bezeichnung.startswith(VORSATZ), bezeichnung
    return bezeichnung[len(VORSATZ) :].strip()


def _gross(text: str) -> str:
    """Großschreibung nur für gewöhnliche Paare: `ß` bleibt `ß` (`str.upper` machte daraus `SS`)."""
    return "".join(z.upper() if len(z.upper()) == 1 and z.upper().lower() == z else z for z in text)


def _codes(ergebnis: dict) -> list[str]:
    assert "fehler" not in ergebnis, ergebnis
    assert set(ergebnis) == {"gefunden", "treffer", "abgeschnitten"}
    assert ergebnis["gefunden"] is bool(ergebnis["treffer"])
    return [t["code"] for t in ergebnis["treffer"]]


def _mit_icd(*zeilen: tuple[str, str]):
    """Test-Datenbank mit zusätzlichen ICD-Zeilen (Code, Bezeichnung)."""
    conn = baue_testdb(nur_lesen=False)
    conn.executemany("INSERT INTO icd VALUES (?, ?, 'Testkapitel', NULL, NULL, NULL)", zeilen)
    conn.commit()
    return conn


# -- 1. Echte Beispieldaten -------------------------------------------------------------------
def test_wissensbasis_hat_55_bezeichnungen_alle_mit_vorsatz():
    eintraege = _eintraege()
    assert len(eintraege) == 55
    assert all(bezeichnung.startswith(VORSATZ + " ") for _code, bezeichnung in eintraege)


def test_jede_der_55_bezeichnungen_findet_genau_ihren_code():
    for code, bezeichnung in _eintraege():
        kern = _kern(bezeichnung)
        schreibweisen = {
            "wie hinterlegt, mit Beispiel:": bezeichnung,
            "ohne Beispiel:": kern,
            "V. a. davor": f"V. a. {kern}",
            "V.a. davor": f"V.a. {kern}",
            "V. a. und Beispiel:": f"V. a. {bezeichnung}",
            "im längeren Satz": f"Vorstellung zur Kontrolle am Vormittag. Wir sehen: {kern}! Wiedervorstellung offen.",
            "über Zeilen verteilt": f"Diagnose\n\t{kern}\nTherapie folgt",
            "groß": _gross(kern),
            "klein": kern.lower(),
            "groß mit Vorsatz": _gross(bezeichnung),
            "Wörter in umgekehrter Reihenfolge": " ".join(reversed(kern.split())),
        }
        for art, text in schreibweisen.items():
            ergebnis = icd_suchen(text)
            assert _codes(ergebnis) == [code], (code, art, text, ergebnis)
            assert ergebnis["treffer"] == [{"code": code, "bezeichnung": bezeichnung}]
            assert ergebnis["abgeschnitten"] is False
            assert json.loads(json.dumps(ergebnis, ensure_ascii=False)) == ergebnis


def test_keine_wortmenge_ist_leer_oder_teilmenge_einer_anderen():
    """Voraussetzung dafür, dass eine Bezeichnung genau einen Code liefert (Messung der Nachprüfung zu B13-1)."""
    mengen = {code: lookups._bezeichnung_wortmenge(bezeichnung) for code, bezeichnung in _eintraege()}
    assert all(mengen.values())
    assert "beispiel" not in set().union(*mengen.values())
    teilmengen = [(a, b) for a in mengen for b in mengen if a != b and mengen[a] <= mengen[b]]
    assert teilmengen == []


def test_text_mit_zwei_bezeichnungen_liefert_beide_nach_code_sortiert():
    eintraege = _eintraege()
    for (code_a, bez_a), (code_b, bez_b) in zip(eintraege, eintraege[1:] + eintraege[:1], strict=True):
        text = f"Erstens {_kern(bez_b)}. Außerdem V. a. {_kern(bez_a)}; sonst nichts."
        assert _codes(icd_suchen(text)) == sorted([code_a, code_b]), text


def test_fehlt_ein_wort_wird_der_code_nicht_geliefert():
    geprueft = 0
    for code, bezeichnung in _eintraege():
        woerter = sorted(lookups._bezeichnung_wortmenge(bezeichnung))
        for fehlend in woerter:
            rest = " ".join(w for w in woerter if w != fehlend)
            if not rest:
                continue
            assert code not in _codes(icd_suchen(f"Befund: {rest}.")), (code, fehlend)
            geprueft += 1
    assert geprueft >= 55


def test_teilwort_trifft_nicht():
    for code, bezeichnung in _eintraege():
        woerter = sorted(lookups._bezeichnung_wortmenge(bezeichnung))
        for index, wort in enumerate(woerter):
            for ersatz in (wort + "x", "x" + wort, wort[:-1]):
                # Das Wort steht nur verlängert da oder nur als Anfangsstück.
                text = " ".join([*woerter[:index], ersatz, *woerter[index + 1 :]])
                if lookups._bezeichnung_wortmenge(bezeichnung) <= lookups._wortmenge(text):
                    continue  # das gekürzte Wort ist zufällig selbst ein anderes Wort der Bezeichnung
                assert code not in _codes(icd_suchen(text)), (code, wort, ersatz)
    # Zusammengeschriebene Wörter sind ein anderes Wort.
    code, bezeichnung = _eintraege()[0]
    assert _codes(icd_suchen("".join(_kern(bezeichnung).split()))) == []


def test_text_ohne_bezeichnung_ist_ein_gueltiges_nicht_gefunden():
    for text in ("Kein passender Wortlaut in diesem Satz.", "Beispiel:", "V. a.", ".,;:!?", "I10.9", "12345"):
        assert icd_suchen(text) == KEIN_TREFFER, text


# -- 2. Eingabeprüfung ------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_leerer_text_ist_ein_fehler(kb, text):
    assert icd_suchen(text, conn=kb) == {"fehler": "text darf nicht leer sein"}


@pytest.mark.parametrize("text", [None, 5, 1.5, True, b"Testdiagnose B", ["Testdiagnose B"], {"text": "x"}])
def test_nicht_text_ist_ein_fehler(kb, text):
    ergebnis = icd_suchen(text, conn=kb)
    assert set(ergebnis) == {"fehler"}
    assert "muss ein Text sein" in ergebnis["fehler"]


def test_zu_langer_text_ist_ein_fehler_und_die_grenze_selbst_ist_erlaubt(kb):
    assert lookups.MAX_SUCHTEXT_LAENGE == 20_000
    genau = "Testdiagnose B " + "x" * (20_000 - len("Testdiagnose B "))
    assert len(genau) == 20_000
    assert _codes(icd_suchen(genau, conn=kb)) == ["E11.9"]
    zu_lang = icd_suchen(genau + "x", conn=kb)
    assert zu_lang == {"fehler": "text ist zu lang (höchstens 20000 Zeichen)"}
    # Leerraum am Rand zählt mit: Es wird nicht erst gekürzt und dann gemessen.
    assert set(icd_suchen(" " + genau, conn=kb)) == {"fehler"}


# -- 3. Test-Datenbank ------------------------------------------------------------------------
def test_treffer_gegen_die_testdatenbank_mit_und_ohne_row_factory(kb, kb_roh):
    for conn in (kb, kb_roh):
        assert icd_suchen("heute: TESTDIAGNOSE (kurz)", conn=conn) == {
            "gefunden": True,
            "treffer": [{"code": "I1", "bezeichnung": "Testdiagnose kurz"}],
            "abgeschnitten": False,
        }
        assert icd_suchen("Testdiagnose", conn=conn) == KEIN_TREFFER


def test_wortmenge_als_teilmenge_liefert_beide_eintraege(kb):
    """Bekannte Folge der Regel: „Testdiagnose A“ steckt als Wortmenge in „Testdiagnose A, Unterform“."""
    assert _codes(icd_suchen("Testdiagnose A", conn=kb)) == ["I10"]
    assert _codes(icd_suchen("Testdiagnose A, Unterform", conn=kb)) == ["I10", "I10.9"]


def test_woerter_duerfen_verstreut_stehen_aber_nicht_fehlen(kb):
    assert _codes(
        icd_suchen("Im ersten Satz steht Lebensjahr. Später: nur ersten, im; Testdiagnose.", conn=kb)
    ) == ["P00.1"]
    assert _codes(icd_suchen("Testdiagnose nur im Lebensjahr", conn=kb)) == []


def test_grenze_zehn_treffer_und_abgeschnitten():
    zeilen = [(f"T{n:02d}.0", f"Beispiel: Grenzwort{n:02d} Sammeltext") for n in range(12, 0, -1)]
    conn = _mit_icd(*zeilen)
    try:

        def text(anzahl: int) -> str:
            return "Sammeltext " + " ".join(f"grenzwort{n:02d}" for n in range(anzahl, 0, -1))

        neun = icd_suchen(text(9), conn=conn)
        assert _codes(neun) == [f"T{n:02d}.0" for n in range(1, 10)] and neun["abgeschnitten"] is False
        zehn = icd_suchen(text(10), conn=conn)
        assert _codes(zehn) == [f"T{n:02d}.0" for n in range(1, 11)] and zehn["abgeschnitten"] is False
        for anzahl in (11, 12):
            mehr = icd_suchen(text(anzahl), conn=conn)
            assert _codes(mehr) == [f"T{n:02d}.0" for n in range(1, 11)], anzahl
            assert mehr["abgeschnitten"] is True and mehr["gefunden"] is True
    finally:
        conn.close()


def test_verwechslungszeichen_treffen_nicht():
    conn = _mit_icd(("T50.0", "Beispiel: Kniefall Fuß"), ("T51.0", "Beispiel: Ångström Strasse"))
    try:
        assert _codes(icd_suchen("kniefall FUß", conn=conn)) == ["T50.0"]
        assert _codes(icd_suchen("ÅNGSTRÖM strasse", conn=conn)) == ["T51.0"]
        fremd = {
            "Kelvin-Zeichen statt K": "Kniefall Fuß",
            "langes s statt s": "Kniefall Fuſſ",
            "ss statt ß": "Kniefall Fuss",
            "SS statt ß": "KNIEFALL FUSS",
            "großes ẞ statt ß": "KNIEFALL FUẞ",
            "kyrillisches а": "Kniefаll Fuß",
            "Vollbreite": "Ｋniefall Fuß",
            "weiches Trennzeichen im Wort": "Knie­fall Fuß",
            "ß statt ss": "Ångström Straße",
            "Ångström-Zeichen statt Å": "Ångström Strasse",
            "A ohne Ring": "Angström Strasse",
            "türkisches İ": "Knİefall Fuß",
        }
        for art, text in fremd.items():
            assert icd_suchen(text, conn=conn) == KEIN_TREFFER, art
    finally:
        conn.close()


def test_zerlegter_umlaut_ist_derselbe_buchstabe():
    """NFC: `a` + Kombinationszeichen ist `ä`. Das ist kein Verwechslungszeichen, sondern dieselbe Schreibung."""
    conn = _mit_icd(
        ("T60.0", "Beispiel: Prüfwort Ärmel"), ("T61.0", unicodedata.normalize("NFD", "Beispiel: Zähler"))
    )
    try:
        zerlegt = unicodedata.normalize("NFD", "prüfwort ÄRMEL")
        assert zerlegt != "prüfwort ÄRMEL"
        assert _codes(icd_suchen(zerlegt, conn=conn)) == ["T60.0"]
        assert _codes(icd_suchen("Zähler", conn=conn)) == ["T61.0"]
        assert _codes(icd_suchen("Zahler Pruefwort Armel", conn=conn)) == []
    finally:
        conn.close()


def test_bezeichnung_ohne_woerter_trifft_nie():
    conn = _mit_icd(("T70.0", "Beispiel:"), ("T71.0", " ,;. "))
    try:
        assert icd_suchen("Beispiel: irgendein Text , ; .", conn=conn) == KEIN_TREFFER
    finally:
        conn.close()


def test_va_wird_nur_als_eigenes_kuerzel_entfernt():
    conn = _mit_icd(("T80.0", "Beispiel: Merkwort v a"))
    try:
        assert _codes(icd_suchen("Merkwort v a", conn=conn)) == ["T80.0"]
        # „V. a.“ im Text zählt nicht, liefert also weder `v` noch `a`.
        assert _codes(icd_suchen("V. a. Merkwort", conn=conn)) == []
        assert _codes(icd_suchen("v.a. Merkwort", conn=conn)) == []
        assert _codes(icd_suchen("V. a. Merkwort, v und a einzeln", conn=conn)) == ["T80.0"]
    finally:
        conn.close()


@pytest.mark.parametrize(
    "zusatz",
    [
        "'; DROP TABLE icd; --",
        '" OR 1=1 --',
        "%",
        "_",
        "' UNION SELECT code, bezeichnung FROM icd --",
        "\\",
        "?1 :text @text $text",
        "\x00",
        "/* */ ;",
    ],
)
def test_sql_sonderzeichen_sind_harmlos(kb_roh, zusatz):
    vorher = kb_roh.execute("SELECT count(*) FROM icd").fetchone()[0]
    assert icd_suchen(zusatz, conn=kb_roh) == KEIN_TREFFER
    assert _codes(icd_suchen(f"{zusatz} Testdiagnose {zusatz} B {zusatz}", conn=kb_roh)) == ["E11.9"]
    assert kb_roh.execute("SELECT count(*) FROM icd").fetchone()[0] == vorher


def test_abfrage_laeuft_ueber_die_gemeinsame_sperre(kb, monkeypatch):
    """Derselbe Weg wie die anderen Lookups: `_zeilen` unter `ABFRAGE_SPERRE`, nur lesend, ohne Eingabe im SQL."""
    aufrufe: list[tuple[str, tuple]] = []
    echt = lookups._zeilen

    def mitschnitt(conn, sql, params=()):
        aufrufe.append((sql, params))
        return echt(conn, sql, params)

    monkeypatch.setattr(lookups, "_zeilen", mitschnitt)
    assert _codes(icd_suchen("Geheimwort Testdiagnose B", conn=kb)) == ["E11.9"]
    assert len(aufrufe) == 1
    sql, params = aufrufe[0]
    assert sql.lstrip().upper().startswith("SELECT") and "Geheimwort" not in sql and params == ()


# -- 4. Messung über den Generator (Mock) -----------------------------------------------------
GENERATOR = "gen-ueberweisung-diktat"
FAELLE = 600  # ungerade Nummern Überweisung, gerade Nummern Diktat: je 300


@pytest.fixture
async def entwuerfe(ctx):
    from src.agents.fallstrom import gen_ueberweisung_diktat as mod

    # Viele Mock-Aufrufe hintereinander; der Rate-Limiter ist hier nicht der Prüfgegenstand.
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    gen = mod.AGENT(ctx, ctx.registry.get(GENERATOR))
    return [await gen.build(i, gen.rng_for(i)) for i in range(1, FAELLE + 1)]


async def test_messung_diktat_freitext_liefert_genau_die_soll_codes(entwuerfe):
    diktate = [e for e in entwuerfe if e.soll["falltyp"] == "arztbrief"]
    assert len(diktate) == 300
    abweichend = []
    soll_codes = nur_text = 0
    for e in diktate:
        text = e.payload["freitext"]
        soll = e.soll["icd_codes"]
        soll_codes += len(soll)
        nur_text += sum(1 for d in e.soll["diagnosen"] if not d["code_genannt"])
        ergebnis = icd_suchen(text)
        if _codes(ergebnis) != sorted(soll) or ergebnis["abgeschnitten"]:
            abweichend.append({"soll": sorted(soll), "ist": ergebnis, "marker": e.marker, "text": text})
    print(
        f"\nMESSUNG Diktat: {len(diktate)} Diktate, {soll_codes} Soll-Codes, davon {nur_text} nur als Text; "
        f"icd_suchen(freitext) == Soll in {len(diktate) - len(abweichend)} von {len(diktate)}"
    )
    assert soll_codes >= 300 and nur_text > 0
    assert abweichend == []


async def test_messung_ueberweisung_diagnosefeld_enthaelt_den_soll_code(entwuerfe):
    ueberweisungen = [e for e in entwuerfe if e.soll["falltyp"] == "ueberweisung"]
    assert len(ueberweisungen) == 300
    mit_soll = [e for e in ueberweisungen if e.soll["icd_code"] is not None]
    ohne_soll = [e for e in ueberweisungen if e.soll["icd_code"] is None]
    fehlt, mehr = [], []
    nur_text = verdacht = 0
    for e in mit_soll:
        diagnose = e.payload["diagnose"]  # Soll nennt nur dann einen Code, wenn das Feld sichtbar gefüllt ist
        nur_text += "diagnose_icd" not in e.payload
        verdacht += diagnose.startswith("V. a. ")
        codes = _codes(icd_suchen(diagnose))
        if e.soll["icd_code"] not in codes:
            fehlt.append({"soll": e.soll["icd_code"], "ist": codes, "diagnose": diagnose})
        elif codes != [e.soll["icd_code"]]:
            mehr.append({"soll": e.soll["icd_code"], "ist": codes, "diagnose": diagnose})

    # Ohne Soll-Code: Feld fehlt, ist leer oder nichtssagend (Lücke). Dort darf das Tool nichts finden.
    feld_fehlt = sum(1 for e in ohne_soll if "diagnose" not in e.payload)
    feld_leer = sum(1 for e in ohne_soll if e.payload.get("diagnose") == "")
    fremd = []
    for e in ohne_soll:
        diagnose = e.payload.get("diagnose")
        if diagnose:
            codes = _codes(icd_suchen(diagnose))
            if codes:
                fremd.append({"ist": codes, "diagnose": diagnose})
    # Der Freitext der Überweisung nennt die Diagnose nicht (`nicht_erwaehnen` bzw. kein Faktum).
    im_freitext = sum(1 for e in ueberweisungen if _codes(icd_suchen(e.payload["freitext"])))
    print(
        f"\nMESSUNG Überweisung: {len(ueberweisungen)} Überweisungen, {len(mit_soll)} mit soll.icd_code "
        f"(davon {nur_text} ohne diagnose_icd im Fall, {verdacht} mit „V. a.“); "
        f"Soll-Code in icd_suchen(diagnose) enthalten: {len(mit_soll) - len(fehlt)} von {len(mit_soll)}; "
        f"genau nur der Soll-Code: {len(mit_soll) - len(fehlt) - len(mehr)} von {len(mit_soll)}. "
        f"{len(ohne_soll)} ohne soll.icd_code (Feld fehlt {feld_fehlt}, leer {feld_leer}, "
        f"Ersatztext {len(ohne_soll) - feld_fehlt - feld_leer}), Treffer dort: {len(fremd)}. "
        f"Treffer im Freitext der Überweisung: {im_freitext} von {len(ueberweisungen)}"
    )
    assert mit_soll and nur_text > 0 and verdacht > 0
    assert fehlt == []
    assert mehr == []
    assert fremd == []
