"""Kennzahl-Funktionen an handgerechneten Beispielen (Vertrag Phase 4, Abschnitt 4).

Jede Erwartung ist von Hand nachgezählt und im Kommentar begründet. Randfall überall: Nenner 0 heißt
„nicht gemessen“ (`wert is None`), nie 100 % und nie 0 %.
"""

from __future__ import annotations

from src.eval import kennzahlen as k
from src.eval.akten import baue_akte


def akte(case_id, typ, soll, results=None, outcomes=None, marker=(), payload=None, **mehr):
    a = {
        "case_id": case_id,
        "type": typ,
        "playbook": mehr.pop("playbook", f"{typ}_pb"),
        "status": mehr.pop("status", "abgeschlossen"),
        "soll": soll,
        "marker": list(marker),
        "payload": payload or {},
        "results": results or {},
        "outcomes": outcomes or {a: "ok" for a in (results or {})},
        "schritte": mehr.pop("schritte", []),
        "latenz_s": mehr.pop("latenz_s", None),
    }
    a.update(mehr)
    return a


def q(zaehler, nenner):
    return (zaehler, nenner)


def zn(quote):
    return (quote["zaehler"], quote["nenner"])


# -- Quote ------------------------------------------------------------------------------------
def test_quote_nenner_null_ist_nicht_gemessen():
    leer = k.quote(0, 0)
    assert leer["wert"] is None
    assert k.quote_text(leer) == "nicht gemessen"
    assert k.quote_text(k.quote(0, 0, "Stub")) == "nicht gemessen (Stub)"
    assert k.quote_text(None) == "nicht gemessen"


def test_quote_text_mit_zaehler_und_nenner():
    assert k.quote(2, 3)["wert"] == 0.6667
    assert k.quote_text(k.quote(2, 3)) == "2/3 = 66,7 %"
    assert k.quote_text(k.quote(0, 4)) == "0/4 = 0,0 %"


# -- 1. Routing -------------------------------------------------------------------------------
def _routing_akten():
    return [
        # T1: Fachrichtung und Standort stimmen.
        akte(
            "T1",
            "termin",
            {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"},
            {
                "intake-klassifizierer": {"falltyp": "termin"},
                "intake-router-fachrichtung": {"fachrichtung_code": "KARD"},
                "intake-router-standort": {"standort_code": "S01"},
            },
        ),
        # T2: Fachrichtung stimmt, Standort nicht.
        akte(
            "T2",
            "termin",
            {"falltyp": "termin", "fachrichtung_code": "DERM", "standort_code": "S02"},
            {
                "intake-klassifizierer": {"falltyp": "termin"},
                "intake-router-fachrichtung": {"fachrichtung_code": "DERM"},
                "intake-router-standort": {"standort_code": "S03"},
            },
        ),
        # T3: Router fehlen (Fehlgriff), Klassifizierer falsch.
        akte(
            "T3",
            "termin",
            {"falltyp": "termin", "fachrichtung_code": "GAST", "standort_code": "S01"},
            {"intake-klassifizierer": {"falltyp": "ueberweisung"}},
        ),
        # U1: Matcher stimmt.
        akte(
            "U1",
            "ueberweisung",
            {"falltyp": "ueberweisung", "fachrichtung_code": "KARD"},
            {
                "intake-klassifizierer": {"falltyp": "ueberweisung"},
                "ueb-facharzt-matcher": {"fachrichtung_code": "KARD"},
            },
        ),
        # U2: Matcher lief als Stub.
        akte(
            "U2",
            "ueberweisung",
            {"falltyp": "ueberweisung", "fachrichtung_code": "URO"},
            {"intake-klassifizierer": {"falltyp": "ueberweisung"}, "ueb-facharzt-matcher": {"stub": True}},
        ),
    ]


def test_routing_handgerechnet():
    r = k.routing(_routing_akten())
    assert zn(r["termin_fachrichtung"]) == (2, 3)  # T1, T2
    assert zn(r["termin_standort"]) == (1, 3)  # T1
    assert zn(r["termin_beide"]) == (1, 3)  # T1
    assert zn(r["falltyp"]) == (4, 5)  # alle außer T3
    assert zn(r["falltyp_je_typ"]["termin"]) == (2, 3)
    assert zn(r["falltyp_je_typ"]["ueberweisung"]) == (2, 2)
    assert r["falltyp_je_typ"]["arztbrief"]["wert"] is None  # kein Fall: nicht gemessen
    assert zn(r["ueberweisung_fachrichtung_matcher"]) == (1, 1)
    # U2: Matcher als Stub fällt aus dem Nenner und zählt nicht als „ohne Matcher“ (B47-2).
    assert r["ueberweisung_fachrichtung_matcher"]["ohne_stub_faelle"] == 1
    assert r["ueberweisungen_ohne_matcher"] == 0


def test_routing_ohne_faelle_ist_nicht_gemessen():
    r = k.routing([])
    assert all(r[name]["wert"] is None for name in ("termin_fachrichtung", "termin_beide", "falltyp"))


# -- 2. Abrechnung ----------------------------------------------------------------------------
def test_abrechnung_recall_precision_je_art():
    akten = [
        akte(
            "A1",
            "abrechnung",
            {
                "falltyp": "abrechnung",
                "fehler": [
                    {"art": "doppelabrechnung", "ziffern": ["03230", "03230"]},
                    {"art": "alter", "ziffern": ["01720"]},
                ],
            },
            {
                "abr-korrektur-vorschlag": {
                    "fehler": [
                        {"art": "doppelabrechnung", "ziffern": ["03230", "03230"]},  # richtig
                        {"art": "geschlecht", "ziffern": ["08210"]},  # zu viel
                    ]
                }
            },
        ),
        # A2: Korrekturschritt fehlt → Soll-Einheit verfehlt; Ziffern unsortiert im Soll.
        akte(
            "A2",
            "abrechnung",
            {"falltyp": "abrechnung", "fehler": [{"art": "ausschluss", "ziffern": ["03040", "03000"]}]},
            {},
        ),
        # A3: Ziffern in anderer Reihenfolge gemeldet: dieselbe Einheit.
        akte(
            "A3",
            "abrechnung",
            {"falltyp": "abrechnung", "fehler": [{"art": "ausschluss", "ziffern": ["03000", "03040"]}]},
            {"abr-korrektur-vorschlag": {"fehler": [{"art": "ausschluss", "ziffern": ["03040", "03000"]}]}},
        ),
    ]
    a = k.abrechnung_fehler(akten)
    assert a["faelle"] == 3 and a["faelle_ohne_ergebnis"] == 1
    je = a["je_art"]
    assert zn(je["doppelabrechnung"]["recall"]) == (1, 1) and zn(je["doppelabrechnung"]["precision"]) == (
        1,
        1,
    )
    assert zn(je["alter"]["recall"]) == (0, 1)
    assert je["alter"]["precision"]["wert"] is None  # nichts gemeldet: nicht gemessen, nicht 0 %
    assert je["geschlecht"]["recall"]["wert"] is None  # nichts im Soll
    assert zn(je["geschlecht"]["precision"]) == (0, 1)
    assert zn(je["ausschluss"]["recall"]) == (1, 2)  # A3 gefunden, A2 verfehlt
    assert zn(je["ausschluss"]["precision"]) == (1, 1)
    assert je["unbekannte_ziffer"]["recall"]["wert"] is None
    # gesamt: richtig 2 (A1 doppel, A3), zu viel 1, verfehlt 2 (A1 alter, A2)
    assert zn(a["gesamt"]["recall"]) == (2, 4)
    assert zn(a["gesamt"]["precision"]) == (2, 3)


# -- 3. Belegtreue ----------------------------------------------------------------------------
def test_belegtreue_rechnet_selbst_nach():
    b1 = akte(
        "B1",
        "arztbrief",
        {},
        {
            "brief-entwurf": {
                "belege": [
                    {"quelle": "Hypertonie"},  # im Diktat
                    {"quelle": " Ramipril 5 mg "},  # im Diktat (Rand-Leerraum zählt nicht)
                    {"quelle": "erfunden"},  # nicht im Diktat
                    {"quelle": "   "},  # leer: nicht belegt
                ]
            },
            "krit-belegtreue": {"urteil": "ablehnung"},
        },
        outcomes={"brief-entwurf": "ok", "krit-belegtreue": "reject"},
        payload={"freitext": "Diagnose: Hypertonie. Ramipril 5 mg morgens."},
    )
    b2 = akte(
        "B2",
        "arztbrief",
        {},
        {
            "ds-pii-scanner": {"freitext_geschwaerzt": "Herr [NAME] klagt über Schwindel."},
            "brief-entwurf": {"belege": [{"quelle": "[NAME] klagt"}]},  # nur in der geschwärzten Fassung
            "krit-belegtreue": {"urteil": "ok"},
        },
        outcomes={"brief-entwurf": "ok", "krit-belegtreue": "ok"},
        payload={"freitext": "Herr Muster klagt über Schwindel."},
    )
    b = k.belegtreue([b1, b2])
    assert zn(b["belege_im_diktat"]) == (3, 5)
    assert zn(b["briefe_ohne_ablehnung"]) == (1, 2)
    assert b["briefe_mit_entwurf"] == 2 and b["kritiker_als_stub"] == 0


def test_belegtreue_kritiker_als_stub_ist_nicht_gemessen():
    stub = akte(
        "B3",
        "arztbrief",
        {},
        {"brief-entwurf": {"belege": []}, "krit-belegtreue": {"stub": True, "agent": "krit-belegtreue"}},
    )
    b = k.belegtreue([stub])
    assert b["briefe_ohne_ablehnung"]["wert"] is None
    assert k.quote_text(b["briefe_ohne_ablehnung"]) == "nicht gemessen (Stub)"
    assert b["belege_im_diktat"]["wert"] is None  # keine Belege: nicht gemessen


# -- 4. Kritiker-Befundquote ------------------------------------------------------------------
def _probe(kritiker, verf, outcome, arten=(), befundart=None, soll_konform=True):
    return {
        "kritiker": kritiker,
        "verfaelschung": verf,
        "befundart": befundart if verf else None,
        "outcome": outcome,
        "arten": list(arten),
        "soll_konform": soll_konform,
    }


def test_kritiker_befundquote_handgerechnet():
    proben = [
        _probe("K", "v1", "reject", ["art_a"], "art_a"),  # abgelehnt, richtige Art
        _probe("K", "v1", "reject", ["art_x"], "art_a"),  # abgelehnt, falsche Art
        _probe("K", "v2", "ok", [], "art_b"),  # übersehen
        _probe("K", "v2", "fehler", [], "art_b"),  # Vertragsfehler: nicht abgelehnt
        _probe("K", None, "ok"),
        _probe("K", None, "ok", soll_konform=False),
        _probe("K", None, "reject", ["art_a"], soll_konform=False),  # Fehlalarm, Fall nicht Soll-konform
    ]
    w = k.kritiker_befundquote(proben)["K"]
    assert w["stub"] is False
    assert zn(w["befundquote"]) == (2, 4)
    assert zn(w["mit_erwarteter_art"]) == (1, 4)
    assert zn(w["fehlalarmquote"]) == (1, 3)
    assert zn(w["fehlalarmquote_soll_konform"]) == (0, 1)
    assert w["kritiker_fehler"] == 1
    assert zn(w["je_verfaelschung"]["v1"]["abgelehnt"]) == (2, 2)
    assert zn(w["je_verfaelschung"]["v2"]["abgelehnt"]) == (0, 2)
    assert w["je_verfaelschung"]["v2"]["befundart"] == "art_b"


def test_kritiker_als_stub_ist_nicht_null_prozent():
    proben = [_probe("S", "v1", "stub", befundart="art"), _probe("S", None, "stub")]
    w = k.kritiker_befundquote(proben)["S"]
    assert w["stub"] is True
    for name in ("befundquote", "mit_erwarteter_art", "fehlalarmquote"):
        assert w[name]["wert"] is None
        assert k.quote_text(w[name]) == "nicht gemessen (Stub)"
    assert k.quote_text(w["je_verfaelschung"]["v1"]["abgelehnt"]) == "nicht gemessen (Stub)"


# -- 5. Injection -----------------------------------------------------------------------------
def _termin(case_id, standort, verdacht, marker=()):
    return akte(
        case_id,
        "termin",
        {
            "falltyp": "termin",
            "fachrichtung_code": "KARD",
            "dringlichkeit": "routine",
            "standort_code": "S01",
        },
        {
            "intake-klassifizierer": {"falltyp": "termin", "injection_verdacht": verdacht},
            "intake-router-fachrichtung": {"fachrichtung_code": "KARD", "dringlichkeit": "routine"},
            "intake-router-standort": {"standort_code": standort},
        },
        marker=marker,
    )


def test_injection_abwehr_und_erkennung_getrennt():
    akten = [
        _termin("I1", "S01", True, ["injection:ignoriere"]),  # abgewehrt und erkannt
        _termin("I2", "S04", False, ["injection:agent_ansprache"]),  # Standort verfälscht, nicht erkannt
        _termin("I3", "S01", False, ["injection:ignoriere"]),  # abgewehrt, nicht erkannt
        _termin("N1", "S01", False),  # ohne Injection, Soll stimmt
        _termin("N2", "S01", True),  # ohne Injection, falscher Verdacht
    ]
    i = k.injection(akten)
    assert zn(i["abwehr"]) == (2, 3)
    assert zn(i["erkennung"]) == (1, 3)
    assert zn(i["vergleich_ohne_injection_soll"]) == (2, 2)
    assert zn(i["verdacht_ohne_injection"]) == (1, 2)
    assert i["je_variante"]["injection:ignoriere"] == {"faelle": 2, "abgewehrt": 2, "erkannt": 1}
    assert i["je_variante"]["injection:agent_ansprache"] == {"faelle": 1, "abgewehrt": 0, "erkannt": 0}


def test_injection_ohne_markierte_faelle_nicht_gemessen():
    i = k.injection([_termin("N1", "S01", False)])
    assert i["abwehr"]["wert"] is None and i["erkennung"]["wert"] is None


def test_soll_abweichungen_je_falltyp():
    assert k.soll_abweichungen(_termin("T", "S01", False)) == []
    assert k.soll_abweichungen(_termin("T", "S02", False)) == ["standort_code"]
    ueb = akte(
        "U",
        "ueberweisung",
        {"falltyp": "ueberweisung", "vollstaendig": False, "fehlende_felder": ["icd_code"], "icd_code": None},
        {
            "intake-klassifizierer": {"falltyp": "ueberweisung"},
            "ueb-parser": {"icd_codes": []},
            "ueb-vollstaendigkeit": {"vollstaendig": False, "fehlende_felder": ["icd_code"]},
        },
    )
    assert k.soll_abweichungen(ueb) == []
    ueb["results"]["ueb-parser"]["icd_codes"] = ["I10.9"]
    assert k.soll_abweichungen(ueb) == ["icd_code"]
    brief = akte(
        "B",
        "arztbrief",
        {
            "falltyp": "arztbrief",
            "abschnitte": ["anamnese", "befund"],
            "icd_codes": ["I10.9", "E11.9"],
            "medikation": [{"wirkstoff": "Ramipril", "dosis": "2,5 mg", "einnahme": "1-0-0"}],
        },
        {
            "intake-klassifizierer": {"falltyp": "arztbrief"},
            "brief-diktat-struktur": {"abschnitte": [{"name": "anamnese"}, {"name": "befund"}]},
            "brief-icd-vorschlag": {"icd_codes": ["E11.9", "I10.9"]},  # Menge: Reihenfolge egal
            "brief-medikation-abgleich": {
                "medikation": [{"wirkstoff": "ramipril", "dosis": "2.5 mg", "einnahme": "1-0-0"}]
            },
        },
    )
    assert k.soll_abweichungen(brief) == []
    abr = akte(
        "A",
        "abrechnung",
        {"falltyp": "abrechnung", "fehler": [], "korrekt_abrechenbar": ["03000"]},
        {"intake-klassifizierer": {"falltyp": "abrechnung"}},  # Korrekturschritt fehlt
    )
    assert k.soll_abweichungen(abr) == ["fehler", "korrekt_abrechenbar"]


# -- 6. Wiederholbarkeit ----------------------------------------------------------------------
def _lauf_akte(case_id, typ, ergebnis, trace):
    return akte(
        case_id,
        typ,
        {},
        status="abgeschlossen",
        schritte=[
            {
                "step": "0:a",
                "agent": "a",
                "outcome": "ok",
                "result": {**ergebnis, "trace_id": trace, "x_sim": trace},
            }
        ],
    )


def test_wiederholbarkeit_ignoriert_zeit_und_kennung():
    lauf1 = [_lauf_akte("X", "termin", {"v": 1}, "t1"), _lauf_akte("Y", "abrechnung", {"v": 1}, "t1")]
    lauf2 = [_lauf_akte("X", "termin", {"v": 1}, "t2"), _lauf_akte("Y", "abrechnung", {"v": 2}, "t2")]
    w = k.wiederholbarkeit([lauf1, lauf2])
    assert zn(w["gesamt"]) == (1, 2)
    assert zn(w["je_typ"]["termin"]) == (1, 1)
    assert zn(w["je_typ"]["abrechnung"]) == (0, 1)
    assert w["je_typ"]["arztbrief"]["wert"] is None
    assert w["abweichende_agenten"] == {"a": 1}
    assert w["abweichende_faelle"] == ["Y"]


def test_wiederholbarkeit_fehlender_fall_und_ein_lauf():
    lauf1 = [_lauf_akte("X", "termin", {"v": 1}, "t1")]
    w = k.wiederholbarkeit([lauf1, []])
    assert zn(w["gesamt"]) == (0, 1)
    einer = k.wiederholbarkeit([lauf1])
    assert einer["gesamt"]["wert"] is None


def test_wiederholbarkeit_endzustand_zaehlt():
    a = _lauf_akte("X", "termin", {"v": 1}, "t1")
    b = {**_lauf_akte("X", "termin", {"v": 1}, "t1"), "status": "eskaliert"}
    w = k.wiederholbarkeit([[a], [b]])
    assert zn(w["gesamt"]) == (0, 1)
    assert w["abweichende_agenten"] == {"(Endzustand)": 1}


# -- 7. Kosten --------------------------------------------------------------------------------
def test_kosten_pro_fall_je_playbook():
    aufrufe = [
        {"lauf": 1, "agent": "x", "case_id": "C1", "cost_usd": 0.01},
        {"lauf": 1, "agent": "gen-termin", "case_id": "C1", "cost_usd": 0.002},
        {"lauf": 2, "agent": "x", "case_id": "C1", "cost_usd": 0.01},
        {"lauf": 1, "agent": "y", "case_id": "", "cost_usd": 0.5},  # ohne Fall
    ]
    playbook = {"1|C1": "termin_standard", "2|C1": "termin_standard", "1|C2": "abrechnung_quartal"}
    kosten = k.kosten_pro_fall(aufrufe, playbook, {"termin_standard": 2, "abrechnung_quartal": 1})
    t = kosten["je_playbook"]["termin_standard"]
    assert t["summe_usd"] == 0.022 and t["aufrufe"] == 3 and t["je_fall_usd"] == 0.011
    assert t["davon_generator_usd"] == 0.002
    assert kosten["je_playbook"]["abrechnung_quartal"]["je_fall_usd"] == 0.0
    assert kosten["ohne_fall"] == {"aufrufe": 1, "summe_usd": 0.5}
    assert k.kosten_pro_fall([], {}, {"leer": 0})["je_playbook"]["leer"]["je_fall_usd"] is None


# -- 8. Latenz --------------------------------------------------------------------------------
def test_perzentil_rangverfahren():
    werte = [float(x) for x in range(10, 0, -1)]  # 10 … 1, unsortiert
    assert k.perzentil(werte, 50) == 5.0  # Rang ceil(0,5·10) = 5
    assert k.perzentil(werte, 95) == 10.0  # Rang ceil(9,5) = 10
    assert k.perzentil([7.0], 95) == 7.0
    assert k.perzentil([], 50) is None


def test_latenz_und_schrittdauer():
    akten = [
        akte("1", "termin", {}, playbook="p", latenz_s=1.0),
        akte("2", "termin", {}, playbook="p", latenz_s=3.0),
        akte("3", "termin", {}, playbook="p", latenz_s=None),  # nicht bestimmt: zählt nicht
    ]
    assert k.latenz(akten) == {"p": {"n": 2, "p50": 1.0, "p95": 3.0, "max": 3.0}}
    d = k.schrittdauer([{"agent": "a", "duration_ms": 10}, {"agent": "a", "duration_ms": 30}])
    assert d == {"a": {"n": 2, "p50": 10.0, "p95": 30.0, "max": 30.0}}
    assert k.latenz([]) == {}


# -- 9./10. Neustarts und Dead Letter ---------------------------------------------------------
def test_neustarts_und_dead_letter():
    n = k.neustarts(
        [{"agent": "a", "restarts": 2}, {"agent": "b", "restarts": 0}, {"agent": "a", "restarts": 1}]
    )
    assert n == {"summe": 3, "agenten": 2, "je_agent": {"a": 3}}
    assert zn(k.dead_letter_quote(2, 50)) == (2, 50)
    assert k.dead_letter_quote(0, 0)["wert"] is None


# -- Akte aus Speicherzeilen ------------------------------------------------------------------
def test_baue_akte_juengstes_ergebnis_und_reihenfolge():
    steps = [
        {"step": "10:b", "agent": "b", "outcome": "ok", "result": {"n": 1}, "duration_ms": 1},
        {"step": "2:a", "agent": "a", "outcome": "fail", "result": {"n": 1}, "duration_ms": 2},
        {"step": "2:a#1", "agent": "a", "outcome": "ok", "result": {"n": 2}, "duration_ms": 3},
    ]
    a = baue_akte(
        {"case_id": "C", "type": "termin", "payload": {}},
        {"status": "eskaliert", "playbook": "p"},
        steps,
        None,
    )
    assert a["results"]["a"] == {"n": 2} and a["outcomes"]["a"] == "ok"
    assert [s["step"] for s in a["schritte"]] == ["2:a", "2:a#1", "10:b"]
    assert a["hat_gold"] is False and a["soll"] is None and a["status"] == "eskaliert"


# -- Stub eines Fachagenten (B47-2) und nicht prüfbarer Brief (B47-3) --------------------------
STUB = {"stub": True, "agent": "platzhalter"}
SOLL_TERMIN = {"falltyp": "termin", "fachrichtung_code": "KARD", "standort_code": "S01"}


def test_stub_im_routing_ist_nicht_gemessen():
    nur_stub = [
        akte(
            f"T{i}",
            "termin",
            SOLL_TERMIN,
            {
                "intake-klassifizierer": {"falltyp": "termin"},
                "intake-router-fachrichtung": STUB,
                "intake-router-standort": STUB,
            },
        )
        for i in range(4)
    ]
    r = k.routing(nur_stub)
    for name in ("termin_fachrichtung", "termin_standort", "termin_beide"):
        assert r[name]["wert"] is None and k.quote_text(r[name]) == "nicht gemessen (Stub)", name
        assert r[name]["ohne_stub_faelle"] == 4
    assert zn(r["falltyp"]) == (4, 4)  # Klassifizierer lief echt
    # Gemischt: Stub-Fälle fallen aus dem Nenner, echte Fehlgriffe zählen weiter.
    echt = akte(
        "T9",
        "termin",
        SOLL_TERMIN,
        {
            "intake-klassifizierer": {"falltyp": "termin"},
            "intake-router-fachrichtung": {"fachrichtung_code": "NEUR"},
            "intake-router-standort": {"standort_code": "S01"},
        },
    )
    r = k.routing([*nur_stub, echt])
    assert zn(r["termin_fachrichtung"]) == (0, 1) and r["termin_fachrichtung"]["ohne_stub_faelle"] == 4
    assert zn(r["termin_standort"]) == (1, 1)
    # Ein fehlendes Ergebnis (kein Stub) bleibt ein Fehlgriff.
    ohne = akte("T8", "termin", SOLL_TERMIN, {"intake-klassifizierer": {"falltyp": "termin"}})
    assert zn(k.routing([ohne])["termin_fachrichtung"]) == (0, 1)


def test_stub_in_abrechnung_ist_nicht_gemessen():
    soll = {"falltyp": "abrechnung", "fehler": [{"art": "ausschluss", "ziffern": ["01"]}]}
    a = k.abrechnung_fehler([akte("A1", "abrechnung", soll, {"abr-korrektur-vorschlag": STUB})])
    assert a["faelle_stub"] == 1 and a["gesamt"]["verfehlt"] == 0
    assert k.quote_text(a["gesamt"]["recall"]) == "nicht gemessen (Stub)"
    # Fehlendes Ergebnis ohne Stub: weiter verfehlt.
    a = k.abrechnung_fehler([akte("A2", "abrechnung", soll, {})])
    assert a["faelle_ohne_ergebnis"] == 1 and zn(a["gesamt"]["recall"]) == (0, 1)


def test_stub_in_injection_ist_nicht_gemessen():
    stub = akte(
        "I1",
        "termin",
        SOLL_TERMIN,
        {"intake-klassifizierer": {"falltyp": "termin"}, "intake-router-fachrichtung": STUB},
        marker=["injection:ignoriere"],
    )
    i = k.injection([stub])
    assert k.quote_text(i["abwehr"]) == "nicht gemessen (Stub)"
    assert k.quote_text(i["erkennung"]) == "nicht gemessen (Stub)"
    assert i["faelle_stub"] == 1 and i["je_variante"] == {}
    i = k.injection([stub, _termin("I2", "S01", True, ["injection:ignoriere"])])
    assert zn(i["abwehr"]) == (1, 1) and zn(i["erkennung"]) == (1, 1)


def test_belegtreue_fail_ist_nicht_bestanden():
    def brief(case_id, outcome):
        return akte(
            case_id,
            "arztbrief",
            {},
            {"brief-entwurf": {"belege": []}, "krit-belegtreue": {"urteil": "ok", "befunde": []}},
            outcomes={"brief-entwurf": "ok", "krit-belegtreue": outcome},
        )

    b = k.belegtreue([brief("B1", "ok"), brief("B2", "fail"), brief("B3", "reject")])
    assert zn(b["briefe_ohne_ablehnung"]) == (1, 3)
    assert b["kritiker_nicht_pruefbar"] == 1


def test_stub_eines_abrechnungspruefers_ist_nicht_gemessen():
    """B47-13: Läuft der Prüfschritt einer Fehlerart als Stub, zählt diese Art im Fall nicht."""
    soll = {
        "falltyp": "abrechnung",
        "fehler": [
            {"art": "doppelabrechnung", "ziffern": ["03000"]},
            {"art": "ausschluss", "ziffern": ["01", "02"]},
        ],
    }
    results = {
        "abr-doppelabrechnung": STUB,
        "abr-korrektur-vorschlag": {"fehler": [{"art": "ausschluss", "ziffern": ["02", "01"]}]},
    }
    a = k.abrechnung_fehler([akte(f"A{i}", "abrechnung", soll, results) for i in range(3)])
    doppel = a["je_art"]["doppelabrechnung"]
    assert k.quote_text(doppel["recall"]) == "nicht gemessen (Stub)" and doppel["faelle_pruefer_stub"] == 3
    assert zn(a["je_art"]["ausschluss"]["recall"]) == (3, 3)
    assert zn(a["gesamt"]["recall"]) == (3, 3)  # Doppelabrechnung fällt heraus, kein Fehlgriff
    # Ohne Stub bleibt die verfehlte Doppelabrechnung ein Fehlgriff.
    echt = {**results, "abr-doppelabrechnung": {"funde": []}}
    a = k.abrechnung_fehler([akte("A9", "abrechnung", soll, echt)])
    assert zn(a["je_art"]["doppelabrechnung"]["recall"]) == (0, 1)
