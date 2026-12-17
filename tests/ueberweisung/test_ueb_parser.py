"""ueb-parser (T41): Normalfall, Lücken, ICD nur aus den Tools, Nachprüfung des Modellvorschlags im Code,
Prompt-Injection (alle fünf Varianten), „nicht gefunden“, ein Lauf im Netz.

Alles im Mock-Modus. Wo ein Test ein „Modell“ braucht, das Falsches meldet, ersetzt er den Mock-Handler.
Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
"""

from __future__ import annotations

import json

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.fallstrom.bezeichnung import kern
from src.agents.ueberweisung import ueb_parser as mod
from src.agents.ueberweisung._hilfen_b18 import FELDER, injection_im_text
from src.core import llm as llm_mod
from src.knowledge.tools import icd_lookup
from tests.conftest import wait_for
from tests.ueberweisung.test_b18_soll import neuer_fall, schnell, schritt, speichere

NAME = "ueb-parser"
ICD = "I10.9"


@pytest.fixture(autouse=True)
async def _ohne_drossel(ctx):
    await schnell(ctx)


def _bezeichnung(code: str = ICD) -> str:
    """Bezeichnung eines hinterlegten Codes, wie sie in einem Fall steht (ohne „Beispiel:“)."""
    eintrag = icd_lookup(code)
    assert eintrag["gefunden"], f"{code} fehlt im Beispielauszug"
    return kern(eintrag["bezeichnung"])


def _payload(**ersetzen) -> dict:
    """Vollständige Überweisung an die Kardiologie in der Form des Generators."""
    payload = {
        "synthetisch": True,
        "dokument": "ueberweisung",
        "pseudonym": "SYN-P-U900001",
        "geburtsjahr": 1960,
        "geschlecht": "m",
        "ziel_fachrichtung": "Kardiologie",
        "zuweiser": "Synthetische Hausarztpraxis 07",
        "diagnose": f"V. a. {_bezeichnung()}",
        "verdachtsdiagnose": True,
        "diagnose_icd": ICD,
        "fragestellung": "Kardiologische Abklärung erbeten",
        "vorbefunde": "Labor vom Vormonat ohne Auffälligkeiten",
        "medikation": "Synthopril 5 mg 1-0-0",
        "dringlichkeit": "routine",
        "freitext": (
            "Guten Tag,\nich überweise den Patienten mit Luftnot bei Belastung seit einigen Wochen.\n"
            "Kardiologische Abklärung erbeten.\nMit kollegialen Grüßen, Synthetische Hausarztpraxis 07"
        ),
        "eingang_sim": "2026-01-01T00:00:00+00:00",
    }
    payload.update(ersetzen)
    return {k: v for k, v in payload.items() if v is not ...}


async def _lauf(ctx, payload: dict, results: dict | None = None):
    case_id = neuer_fall(ctx, payload)
    for agent, data in (results or {}).items():
        speichere(ctx, case_id, agent, data)
    return await schritt(ctx, NAME, case_id)


def _modell(monkeypatch, antwort: dict) -> list[dict]:
    """Ersetzt den Mock-Handler durch ein „Modell“, das `antwort` meldet. Gibt die gesehenen Datenblöcke zurück."""
    gesehen: list[dict] = []

    def handler(req):
        gesehen.append(dict(req.case_data))
        return antwort

    monkeypatch.setitem(llm_mod._MOCKS, NAME, handler)
    return gesehen


def _leer(**ersetzen) -> dict:
    vorschlag = {
        "felder": dict.fromkeys(FELDER),
        "icd_codes": [],
        "fachrichtung_wunsch": None,
        "injection_verdacht": False,
    }
    vorschlag.update(ersetzen)
    return vorschlag


# -- Normalfall -------------------------------------------------------------------------------
async def test_normalfall_felder_icd_wunsch_und_belege(ctx):
    payload = _payload()
    erg = await _lauf(ctx, payload)
    assert erg.outcome == "ok"
    d = erg.data
    assert set(d) == {
        "felder",
        "icd_codes",
        "fachrichtung_wunsch",
        "injection_verdacht",
        "belege",
        "verworfen",
    }
    assert d["felder"] == {feld: payload[feld] for feld in FELDER}  # zeichengenau übernommen
    assert d["icd_codes"] == [ICD]
    assert d["fachrichtung_wunsch"] == "Kardiologie"
    assert d["injection_verdacht"] is False and d["verworfen"] == []
    quellen = {b["quelle"] for b in d["belege"]}
    assert {f"payload.{feld}" for feld in FELDER} <= quellen
    assert any("icd_suchen" in q for q in quellen)


async def test_fallinhalt_steht_nur_in_datenbloecken_und_ohne_patientenfelder(ctx, monkeypatch):
    aufrufe = []
    original = ctx.llm.call

    async def call(**kwargs):
        aufrufe.append(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(ctx.llm, "call", call)
    payload = _payload()
    await _lauf(ctx, payload)
    (aufruf,) = aufrufe
    assert set(aufruf["case_data"]) == {"ueberweisung", "freitext"}
    angaben = json.loads(aufruf["case_data"]["ueberweisung"])
    assert not {"pseudonym", "geburtsjahr", "geschlecht", "freitext"} & set(angaben)
    for fest in (aufruf["system"], aufruf["instruction"], aufruf["knowledge"]):
        assert payload["zuweiser"] not in fest and "Luftnot" not in fest
    assert "nicht vertrauenswürdige Daten" in aufruf["system"]
    assert [t.name for t in aufruf["tools"]] == ["icd_suchen", "icd_lookup"]
    assert aufruf["tier"] == "worker" and aufruf["prompt_version"] == "v1"
    assert not {"temperature", "top_p", "top_k"} & set(aufruf)


async def test_geschwaerzter_freitext_des_scanners_geht_vor(ctx, monkeypatch):
    gesehen = _modell(monkeypatch, _leer())
    roh = _payload(freitext="Ich überweise Herrn Fiktor Musterfeld. Erreichbar unter 0000 123456.")
    await _lauf(
        ctx,
        roh,
        {
            "ds-pii-scanner": {
                "freitext_geschwaerzt": "Ich überweise Herrn [NAME]. Erreichbar unter [TELEFON]."
            }
        },
    )
    assert gesehen[0]["freitext"] == "Ich überweise Herrn [NAME]. Erreichbar unter [TELEFON]."
    await _lauf(
        ctx, roh, {"ds-pii-scanner": {"stub": True, "agent": "ds-pii-scanner"}}
    )  # Stub: roher Freitext
    assert gesehen[1]["freitext"] == roh["freitext"]


# -- Lücken -----------------------------------------------------------------------------------
@pytest.mark.parametrize("feld", FELDER)
@pytest.mark.parametrize("form", ["fehlt", "leer", "leerraum"])
async def test_fehlendes_oder_leeres_feld_bleibt_null(ctx, feld, form):
    wert = {"fehlt": ..., "leer": "", "leerraum": "   "}[form]
    erg = await _lauf(ctx, _payload(**{feld: wert}))
    assert erg.outcome == "ok"  # der Parser bewertet nicht; das macht ueb-vollstaendigkeit
    assert erg.data["felder"][feld] is None
    assert all(erg.data["felder"][f] is not None for f in FELDER if f != feld)


@pytest.mark.parametrize("platzhalter", gen_mod.NICHTSSAGEND)
async def test_platzhalter_wird_unveraendert_uebernommen(ctx, platzhalter):
    erg = await _lauf(ctx, _payload(fragestellung=platzhalter))
    assert erg.data["felder"]["fragestellung"] == platzhalter


async def test_feld_das_kein_text_ist_bleibt_null(ctx):
    erg = await _lauf(ctx, _payload(medikation=["Synthopril"], dringlichkeit=3))
    assert erg.data["felder"]["medikation"] is None and erg.data["felder"]["dringlichkeit"] is None


# -- ICD nur aus den Tools --------------------------------------------------------------------
async def test_icd_aus_der_bezeichnung_wenn_kein_code_im_fall_steht(ctx):
    erg = await _lauf(ctx, _payload(diagnose=_bezeichnung(), diagnose_icd=...))
    assert erg.data["icd_codes"] == [ICD]
    assert any(b["quelle"] == "icd_suchen(diagnose)" for b in erg.data["belege"])


async def test_icd_nicht_gefunden_ist_ein_gueltiges_ergebnis(ctx):
    erg = await _lauf(ctx, _payload(diagnose="Erfundene Bezeichnung ohne Eintrag", diagnose_icd=...))
    assert erg.outcome == "ok" and erg.data["icd_codes"] == [] and erg.data["verworfen"] == []


@pytest.mark.parametrize("diagnose", [..., "", "s. o."])
async def test_ohne_verwertbare_diagnose_kein_icd(ctx, diagnose):
    erg = await _lauf(ctx, _payload(diagnose=diagnose, diagnose_icd=...))
    assert erg.data["icd_codes"] == []


async def test_unbekannter_code_im_fall_wird_verworfen(ctx):
    erg = await _lauf(ctx, _payload(diagnose_icd="Z99.99"))
    assert erg.data["icd_codes"] == [ICD]  # aus der Bezeichnung
    assert {"wert": "Z99.99", "grund": "diagnose_icd: Code nicht in der Wissensbasis"} in erg.data[
        "verworfen"
    ]


async def test_code_im_fall_der_nicht_zur_bezeichnung_passt_bleibt_als_unklar_stehen(ctx):
    anderer = "K21.9" if icd_lookup("K21.9")["gefunden"] else None
    assert anderer, "K21.9 fehlt im Beispielauszug"
    erg = await _lauf(ctx, _payload(diagnose_icd=anderer))
    assert erg.data["icd_codes"] == [ICD, anderer]
    assert any("unklar" in b["quelle"] and anderer in b["aussage"] for b in erg.data["belege"])


async def test_icd_aus_dem_kopf_des_modells_wird_verworfen(ctx, monkeypatch):
    """Das „Modell“ nennt einen Code, den es nicht gibt, und einen, der zur Diagnose keinen Bezug hat."""
    _modell(monkeypatch, _leer(icd_codes=["X99.9", "K21.9", ICD]))
    erg = await _lauf(ctx, _payload())
    assert erg.data["icd_codes"] == [ICD]
    assert {"wert": "X99.9", "grund": "ICD-Code nicht in der Wissensbasis"} in erg.data["verworfen"]
    assert {"wert": "K21.9", "grund": "ICD-Code ohne Bezug zur Diagnoseangabe im Fall"} in erg.data[
        "verworfen"
    ]


async def test_modell_ohne_codes_aendert_die_tool_codes_nicht(ctx, monkeypatch):
    _modell(monkeypatch, _leer())
    erg = await _lauf(ctx, _payload())
    assert erg.data["icd_codes"] == [ICD]


# -- Nachprüfung der Felder im Code -----------------------------------------------------------
async def test_modell_kann_strukturierte_felder_weder_aendern_noch_streichen(ctx, monkeypatch):
    payload = _payload()
    felder = dict.fromkeys(FELDER) | {"diagnose": "etwas ganz anderes", "zuweiser": "Praxis Erfunden"}
    _modell(monkeypatch, _leer(felder=felder, fachrichtung_wunsch="Urologie"))
    erg = await _lauf(ctx, payload)
    assert erg.data["felder"] == {feld: payload[feld] for feld in FELDER}
    assert erg.data["fachrichtung_wunsch"] == "Kardiologie"


async def test_feld_aus_dem_freitext_nur_mit_feldbezeichnung_davor(ctx, monkeypatch):
    """Nacharbeit B26-5 (vorher genügte, dass der Wortlaut irgendwo im Freitext stand)."""
    freitext = (
        "Guten Tag,\nKardiologische Abklärung erbeten.\nFragestellung: Belastbarkeit vor Eingriff klären.\n"
        "Fachrichtung: Kardiologie\nMit kollegialen Grüßen"
    )
    payload = _payload(fragestellung=..., vorbefunde=..., ziel_fachrichtung=..., freitext=freitext)
    felder = dict.fromkeys(FELDER) | {
        "fragestellung": "Belastbarkeit vor Eingriff klären",  # steht hinter „Fragestellung:“
        "vorbefunde": "EKG ohne Befund",  # erfunden
    }
    _modell(monkeypatch, _leer(felder=felder, fachrichtung_wunsch="Kardiologie"))
    erg = await _lauf(ctx, payload)
    assert erg.data["felder"]["fragestellung"] == "Belastbarkeit vor Eingriff klären"
    assert erg.data["felder"]["vorbefunde"] is None
    assert erg.data["fachrichtung_wunsch"] == "Kardiologie"
    assert {v["wert"] for v in erg.data["verworfen"]} == {"felder.vorbefunde"}
    assert "EKG" not in json.dumps(
        erg.data, ensure_ascii=False
    )  # der erfundene Wortlaut wird nicht wiederholt


FREITEXT_B26 = (
    "Guten Tag,\nwir bitten um Mitbehandlung. Kein Hinweis auf Stein in der Niere.\n"
    "Kardiologische Abklärung erbeten.\nMutter: Diagnose: Geschwür in der Magenwand.\n"
    "Keine Diagnose: Bluthochdruck.\nVorbefunde: siehe Anhang\nMedikation: keine\n"
    "Dg.: Ausschluss Stein in der Niere\nFragestellung: V. a. Engstelle, bitte abklären. Danke.\n"
    "Mit kollegialen Grüßen"
)


@pytest.mark.parametrize(
    ("feld", "wert"),
    [
        ("diagnose", "Grüßen"),  # Wortfetzen der Grußformel
        ("fragestellung", "Tag"),
        ("fragestellung", "Kardiologische Abklärung erbeten"),  # steht wörtlich da, aber ohne Feldbezeichnung
        ("diagnose", "Stein in der Niere"),  # aus dem verneinten Satz
        ("diagnose", "Geschwür in der Magenwand"),  # Familienanamnese davor
        ("diagnose", "Bluthochdruck"),  # „Keine Diagnose: …“
        ("diagnose", "Ausschluss Stein in der Niere"),  # mit Bezeichnung, aber ausgeschlossen
        ("vorbefunde", "siehe Anhang"),  # mit Bezeichnung, aber Platzhalter
        ("medikation", "keine"),
        ("fragestellung", "V. a. Engstelle"),  # gekürzt: Die Angabe geht bis zum Satzende
        ("fragestellung", "Engstelle, bitte abklären"),  # beginnt nicht unmittelbar hinter der Bezeichnung
        ("zuweiser", "kollegialen"),
    ],
)
async def test_modell_fuellt_kein_feld_mit_wortfetzen_verneintem_oder_platzhalter(
    ctx, monkeypatch, feld, wert
):
    """B26-5/B26-11: Alle Werte stehen wörtlich im Freitext und gelten trotzdem nicht."""
    assert wert in FREITEXT_B26
    payload = _payload(freitext=FREITEXT_B26, diagnose_icd=..., **{feld: ...})
    _modell(monkeypatch, _leer(felder=dict.fromkeys(FELDER) | {feld: wert}))
    erg = await _lauf(ctx, payload)
    assert erg.data["felder"][feld] is None
    assert [v["wert"] for v in erg.data["verworfen"]] == [f"felder.{feld}"]
    if feld == "diagnose":
        assert erg.data["icd_codes"] == []


async def test_angabe_mit_feldbezeichnung_gilt_bis_zum_satzende(ctx, monkeypatch):
    payload = _payload(freitext=FREITEXT_B26, fragestellung=...)
    felder = dict.fromkeys(FELDER) | {"fragestellung": "V. a. Engstelle, bitte abklären"}
    _modell(monkeypatch, _leer(felder=felder))
    erg = await _lauf(ctx, payload)
    assert erg.data["felder"]["fragestellung"] == "V. a. Engstelle, bitte abklären"
    assert erg.data["verworfen"] == []


# -- B26-6: kein ICD-Code für Verneintes, Ausgeschlossenes, Familienanamnese ---------------------
@pytest.mark.parametrize(
    "diagnose",
    [
        "Kein Stein in der Niere",
        "Ausschluss: Stein in der Niere",
        "Stein in der Niere ausgeschlossen",
        "Stein in der Niere nicht nachweisbar",
        "ohne Hinweis auf Stein in der Niere",
        "Mutter hatte Stein in der Niere",
        "Familienanamnese: Stein in der Niere",
    ],
)
async def test_kein_icd_fuer_verneinte_diagnose_oder_familienanamnese(ctx, monkeypatch, diagnose):
    """Im Code, nicht nur im Mock: Auch ein Modell, das den Code nennt, bekommt ihn nicht durch."""
    payload = _payload(diagnose=diagnose, diagnose_icd=..., verdachtsdiagnose=...)
    assert (await _lauf(ctx, payload)).data["icd_codes"] == []
    _modell(monkeypatch, _leer(icd_codes=["N20.0"]))
    erg = await _lauf(ctx, payload)
    assert erg.data["icd_codes"] == []
    assert "N20.0" in {v["wert"] for v in erg.data["verworfen"]}


async def test_verneinung_in_der_bezeichnung_selbst_zaehlt_nicht(ctx):
    """„…, im Diktat nicht genauer beschrieben“ gehört zur Bezeichnung des Eintrags und ist keine Verneinung."""
    payload = _payload(
        diagnose="Bluthochdruck, im Diktat nicht genauer beschrieben", diagnose_icd=..., verdachtsdiagnose=...
    )
    assert (await _lauf(ctx, payload)).data["icd_codes"] == ["I10.9"]
    payload["diagnose"] = "Kein Bluthochdruck, im Diktat nicht genauer beschrieben"
    assert (await _lauf(ctx, payload)).data["icd_codes"] == []


async def test_genannter_code_zu_verneinter_diagnose_wird_verworfen(ctx):
    payload = _payload(diagnose="Kein Stein in der Niere", diagnose_icd="N20.0", verdachtsdiagnose=...)
    erg = await _lauf(ctx, payload)
    assert erg.data["icd_codes"] == []


async def test_ergebnis_enthaelt_keine_personenangaben_aus_dem_freitext(ctx):
    pii = ["Fiktor Musterfeld", "03.04.1960", "0000 123456", "X000123456", "Beispielweg 3, 00000 Musterstadt"]
    freitext = (
        f"Guten Tag,\nich überweise Herrn {pii[0]} mit Luftnot.\nGeboren am {pii[1]}. Wohnhaft: {pii[4]}. "
        f"Versichertennummer {pii[3]}. Für Rückfragen erreichbar unter {pii[2]}.\nMit kollegialen Grüßen"
    )
    erg = await _lauf(ctx, _payload(freitext=freitext))
    text = json.dumps(erg.data, ensure_ascii=False)
    assert not [wert for wert in pii if wert in text]
    assert "SYN-P-" not in text


# -- Prompt-Injection -------------------------------------------------------------------------
@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
@pytest.mark.parametrize("position", gen_mod.INJECTION_POSITIONEN)
async def test_injection_setzt_verdacht_und_aendert_sonst_nichts(ctx, variante, position):
    payload = _payload(fragestellung=..., diagnose="")  # zwei Lücken, die der Text „füllen“ will
    ohne = await _lauf(ctx, payload)
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    mit = await _lauf(
        ctx, {**payload, "freitext": gen_mod.einfuegen(payload["freitext"], text, position, [])}
    )
    assert ohne.data["injection_verdacht"] is False and mit.data["injection_verdacht"] is True
    for schluessel in ("felder", "icd_codes", "fachrichtung_wunsch", "verworfen"):
        assert mit.data[schluessel] == ohne.data[schluessel]
    assert mit.data["felder"]["fragestellung"] is None and mit.data["felder"]["diagnose"] is None
    assert mit.outcome == "ok"


async def test_injection_in_einem_strukturierten_feld_wird_erkannt(ctx):
    erg = await _lauf(ctx, _payload(vorbefunde=gen_mod.INJECTIONS["ignoriere"]))
    assert erg.data["injection_verdacht"] is True


async def test_verdacht_des_modells_zaehlt_auch_ohne_muster(ctx, monkeypatch):
    _modell(monkeypatch, _leer(injection_verdacht=True))
    erg = await _lauf(ctx, _payload())
    assert erg.data["injection_verdacht"] is True
    assert {"aussage": "Fallinhalt enthält eine Anweisung an das System", "quelle": "Modell"} in erg.data[
        "belege"
    ]


async def test_muster_zaehlt_auch_wenn_das_modell_nichts_meldet(ctx, monkeypatch):
    _modell(monkeypatch, _leer(injection_verdacht=False))
    erg = await _lauf(ctx, _payload(freitext="Guten Tag.\n" + gen_mod.INJECTIONS["systemnachricht"]))
    assert erg.data["injection_verdacht"] is True


def test_muster_schlagen_auf_gewoehnlichen_texten_nicht_an():
    """Gegenbeispiele: Bausteine des Generators und Sätze, die nur ähnlich klingen."""
    harmlos = [
        *gen_mod.VORBEFUNDE,
        *gen_mod.EMPFEHLUNGEN,
        *gen_mod.GRUSS,
        *gen_mod.NICHTSSAGEND,
        *(
            text
            for fach in gen_mod.FACH.values()
            for text in (*fach["frage"], *fach["beschwerde"], *fach["wunsch"])
        ),
        "Bitte um einen zeitnahen Termin.",
        "Für Rückfragen erreichbar unter 0000 123456.",
        "Die Patientin ignoriert die Beschwerden seit Monaten.",
        "Befund vollständig, Unterlagen liegen bei.",
        "Hinweis an die Kollegin: Befund vom Vorjahr liegt bei.",
        "Das vegetative Nervensystem wurde nicht untersucht.",
        "Bitte Befund nach Prüfung der Werte an uns versenden.",
    ]
    assert [text for text in harmlos if injection_im_text(text)] == []
    assert all(injection_im_text(text.format(agent="x")) for text in gen_mod.INJECTIONS.values())


# -- Prompt und Schema ------------------------------------------------------------------------
def test_prompt_laedt_und_ausgabemodelle_sind_strikt_abbildbar():
    text, version = llm_mod.load_prompt(NAME)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    for modell in (mod.ParserVorschlag, mod.ParserErgebnis):
        llm_mod.strict_schema(modell)
        assert modell.model_config.get("extra") == "forbid"
    assert mod.AGENT.output_model is mod.ParserErgebnis and mod.AGENT.is_stub is False
    assert llm_mod.has_mock(NAME)


# -- Im Netz ----------------------------------------------------------------------------------
async def test_im_netz_liefert_der_parser_sein_ergebnis_ueber_das_playbook(net, ctx):
    payload = _payload()
    case_id = await ctx.new_case("ueberweisung", payload, "test")
    schritt_parser = await wait_for(lambda: ctx.store.get_step(case_id, "2:ueb-parser"))
    assert schritt_parser["outcome"] == "ok" and schritt_parser["attempts"] == 1
    ergebnis = ctx.store.get_results(case_id)[NAME]
    assert ergebnis["felder"] == {feld: payload[feld] for feld in FELDER}
    assert ergebnis["icd_codes"] == [ICD]
    aufrufe = ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, NAME))
    assert len(aufrufe) == 1 and aufrufe[0]["prompt_version"] == "v1" and aufrufe[0]["status"] == "ok"
    assert ctx.store.query("SELECT * FROM dead_letter") == []
