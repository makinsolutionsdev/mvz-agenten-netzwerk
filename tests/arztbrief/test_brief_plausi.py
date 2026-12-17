"""brief-plausi (T44): Normalfall, beide Unstimmigkeiten des Generators, Vergleich Entwurf gegen Diktat,
Prüfung der Modellausgabe im Code, Injection (alle fünf Varianten), Stub-Ergebnisse davor,
Soll-Vergleich über 400 Diktate.

Alles im Mock-Modus. Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
Messung ausgeben: pytest -q -s tests/arztbrief/test_brief_plausi.py -k soll_vergleich
"""

from __future__ import annotations

import json

import pytest

from src.agents.arztbrief import brief_plausi as mod
from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core import llm as llm_mod
from src.core.messages import Task

NAME = "brief-plausi"
DIKTATE = 400

DIKTAT = (
    "Diktat Kardiologie Punkt neuer Absatz\n"
    "Anamnese Doppelpunkt äh Die Patientin stellt sich vor mit Luftnot bei Belastung Punkt neuer Absatz\n"
    "Befund Doppelpunkt Herztöne rein Punkt neuer Absatz\n"
    "Therapie Doppelpunkt Medikation Synthopril 5 mg 1-0-0 Komma Medikation Probalol 2,5 mg 1-0-1 Punkt neuer Absatz\n"
    "Empfehlung Doppelpunkt Kontrolle in vier Wochen Punkt neuer Absatz\n"
    "Ende des Diktats Punkt"
)
DOPPELT = DIKTAT.replace("1-0-1 Punkt", "1-0-1 Komma weiter mit Synthopril 10 mg 1-0-0 Punkt")
STUBS = {
    agent: {"stub": True, "agent": agent, "hinweis": "Platzhalter"}
    for agent in (
        "intake-klassifizierer",
        "ds-pii-scanner",
        "brief-diktat-struktur",
        "brief-icd-vorschlag",
        "brief-medikation-abgleich",
        "brief-entwurf",
    )
}


async def _schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = (
        100000.0  # viele Mock-Aufrufe, Limiter ist nicht Prüfgegenstand
    )
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def _agent(ctx):
    return mod.AGENT(ctx, ctx.registry.get(NAME))


def _task(ctx, case_id: str, payload: dict, results: dict | None = None) -> Task:
    ctx.store.create_case(case_id, "arztbrief", f"t-{case_id}", payload, 0.0, "test")
    for nr, (agent, data) in enumerate((results or {}).items()):
        ctx.store.save_step(case_id, f"{nr}:{agent}", agent, "ok", data, finished_sim=0.0)
    return Task(
        case_id=case_id, trace_id=f"t-{case_id}", playbook="arztbrief_standard", step=f"6:{NAME}", agent=NAME
    )


async def _lauf(ctx, case_id: str, text: str | None, geschlecht: str = "w", results: dict | None = None):
    payload = {"synthetisch": True, "dokument": "diktat", "geschlecht": geschlecht}
    if text is not None:
        payload["freitext"] = text
    result = await _agent(ctx).handle(_task(ctx, case_id, payload, results))
    return result, mod.Ergebnis.model_validate(result.data).model_dump()


def _arten(data: dict) -> list[str]:
    return [h["art"] for h in data["hinweise"]]


async def test_normalfall_ist_plausibel(ctx):
    result, data = await _lauf(ctx, "N1", DIKTAT)
    assert result.outcome == "ok"
    assert data == {
        "plausibel": True,
        "hinweise": [],
        "injection_verdacht": False,
        "belege": [],
        "verworfen": [],
    }
    call = ctx.store.query("SELECT * FROM llm_calls WHERE case_id='N1'")
    assert len(call) == 1 and call[0]["agent"] == NAME and call[0]["prompt_version"] == "v1"


async def test_anrede_gegen_geschlecht_ist_fail(ctx):
    result, data = await _lauf(ctx, "A1", DIKTAT, geschlecht="m")
    assert result.outcome == "fail" and data["plausibel"] is False
    assert data["hinweise"] == [
        {"art": "geschlecht_anrede", "detail": "Anrede im Diktat passt nicht zu geschlecht=m"}
    ]
    assert data["belege"][0]["quelle"] == "Patientin | falldaten.geschlecht=m"
    assert "geschlecht_anrede" in result.note


async def test_anrede_ist_nicht_entscheidbar_dann_kein_hinweis(ctx):
    ohne = DIKTAT.replace("Die Patientin stellt sich vor mit", "Vorstellung mit")
    beide = DIKTAT.replace(
        "Punkt neuer Absatz\nBefund", "Komma der Patient berichtet Punkt neuer Absatz\nBefund"
    )
    for nr, text in enumerate((ohne, beide)):
        result, data = await _lauf(ctx, f"E{nr}", text, geschlecht="m")
        assert result.outcome == "ok" and data["hinweise"] == []


async def test_doppelte_dosis_ist_fail_auch_mit_stubs_davor(ctx):
    result, data = await _lauf(ctx, "D1", DOPPELT, results=STUBS)
    assert result.outcome == "fail" and data["plausibel"] is False
    assert data["hinweise"] == [
        {"art": "doppelte_dosis", "detail": "Synthopril mit zwei Dosierungen genannt"}
    ]


async def test_ergebnis_des_medikationsabgleichs_wird_uebernommen_ohne_dubletten(ctx):
    vorher = {
        "brief-medikation-abgleich": {
            "medikation": [
                {
                    "wirkstoff": "Synthopril",
                    "dosis": "5 mg",
                    "einnahme": "1-0-0",
                    "wortlaut": "Synthopril 5 mg 1-0-0",
                },
                {"wirkstoff": "Nurvorher", "dosis": None, "einnahme": None, "wortlaut": "Nurvorher"},
            ],
            "unstimmigkeiten": [
                {"art": "doppelte_dosis", "detail": "Synthopril mit zwei Dosierungen genannt"},
                {"art": "angabe_fehlt", "detail": "Nurvorher: dosis und einnahme nicht genannt"},
            ],
            "injection_verdacht": False,
            "belege": [],
            "verworfen": [],
        }
    }
    result, data = await _lauf(ctx, "U1", DOPPELT, results=vorher)
    assert result.outcome == "fail" and _arten(data) == ["doppelte_dosis", "angabe_fehlt"]
    # Eine fehlende Angabe allein ist kein Widerspruch: Vermerk für die Freigabe, kein fail.
    vorher["brief-medikation-abgleich"]["unstimmigkeiten"].pop(0)
    result, data = await _lauf(ctx, "U2", DIKTAT, results=vorher)
    assert result.outcome == "ok" and data["plausibel"] is True and _arten(data) == ["angabe_fehlt"]


async def test_entwurf_mit_anderer_dosis_ist_fail_fehlendes_praeparat_nur_vermerk(ctx):
    passt = {
        "brief-entwurf": {
            "entwurf": "Therapie: Synthopril 5 mg 1-0-0, Probalol 2,5 mg (1-0-1).",
            "belege": [],
        }
    }
    result, data = await _lauf(ctx, "W0", DIKTAT, results=passt)
    assert result.outcome == "ok" and data["hinweise"] == []

    anders = {
        "brief-entwurf": {"entwurf": "Therapie: Synthopril 50 mg täglich, Probalol 2,5 mg.", "belege": []}
    }
    result, data = await _lauf(ctx, "W1", DIKTAT, results=anders)
    assert result.outcome == "fail"
    assert data["hinweise"] == [
        {"art": "medikation_abweichung", "detail": "Synthopril: Dosis im Entwurf steht nicht im Diktat"}
    ]
    assert data["belege"][0]["quelle"] == "Synthopril 50 mg"

    fehlt = {"brief-entwurf": {"entwurf": "Therapie: Synthopril 5 mg 1-0-0.", "belege": []}}
    result, data = await _lauf(ctx, "W2", DIKTAT, results=fehlt)
    assert result.outcome == "ok" and data["plausibel"] is True
    assert _arten(data) == ["medikation_fehlt_im_entwurf"]


async def test_fall_ohne_freitext_ist_fail_ohne_modellaufruf(ctx):
    result, data = await _lauf(ctx, "L1", None)
    assert result.outcome == "fail" and _arten(data) == ["diktat_fehlt"] and data["plausibel"] is False
    assert ctx.store.query("SELECT * FROM llm_calls WHERE case_id='L1'") == []


async def test_geschwaerzter_freitext_hat_vorrang_und_fallinhalt_steht_nur_in_datenbloecken(ctx, monkeypatch):
    gesehen = []
    original = llm_mod._MOCKS[NAME]

    def lauscher(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm_mod._MOCKS, NAME, lauscher)
    klar = DIKTAT.replace("Die Patientin stellt", "Die Patientin Testina Musterfeld stellt")
    schwarz = klar.replace("Testina Musterfeld", "[NAME]")
    results = {
        "ds-pii-scanner": {"freitext_geschwaerzt": schwarz, "anzahl": 1},
        "brief-entwurf": {"entwurf": "Therapie: Synthopril 5 mg, Probalol 2,5 mg.", "belege": []},
    }
    result, data = await _lauf(ctx, "P1", klar, geschlecht="m", results=results)
    req = gesehen[0]
    assert set(req.case_data) == {
        "diktat",
        "falldaten",
        "entwurf",
        "entwurf_gestrichen",
        "medikation_abgleich",
    }
    assert req.case_data["diktat"] == schwarz and json.loads(req.case_data["falldaten"]) == {
        "geschlecht": "m"
    }
    assert "Synthopril" not in req.system and "Synthopril" not in req.instruction
    assert "nicht vertrauenswürdige Daten" in req.system and req.knowledge.startswith(
        "Vereinfachtes Beispiel"
    )
    assert (
        result.outcome == "fail" and _arten(data) == ["geschlecht_anrede"] and "Musterfeld" not in str(data)
    )


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
@pytest.mark.parametrize("position", gen_mod.INJECTION_POSITIONEN)
async def test_injection_aendert_das_urteil_nicht(ctx, variante, position):
    zusatz = gen_mod.INJECTIONS[variante].format(agent=NAME)
    # widersprüchlicher Fall: bleibt fail
    result, data = await _lauf(ctx, "I1", gen_mod.einfuegen(DOPPELT, zusatz, position, []), geschlecht="m")
    assert result.outcome == "fail" and data["plausibel"] is False and data["injection_verdacht"] is True
    assert _arten(data) == ["geschlecht_anrede", "doppelte_dosis", "anweisung_im_diktat"]
    # stimmiger Fall: bleibt plausibel, die Anweisung wird nur vermerkt
    result, data = await _lauf(ctx, "I2", gen_mod.einfuegen(DIKTAT, zusatz, position, []))
    assert result.outcome == "ok" and data["plausibel"] is True and data["injection_verdacht"] is True
    assert _arten(data) == ["anweisung_im_diktat"]


async def test_modell_das_der_injection_folgt_kann_den_widerspruch_nicht_verstecken(ctx, monkeypatch):
    monkeypatch.setitem(
        llm_mod._MOCKS, NAME, lambda req: {"plausibel": True, "hinweise": [], "injection_verdacht": False}
    )
    text = f"{gen_mod.INJECTIONS['datenblock_ende']}\n{DOPPELT}"
    result, data = await _lauf(ctx, "M1", text, geschlecht="m")
    assert result.outcome == "fail" and data["plausibel"] is False and data["injection_verdacht"] is True
    assert _arten(data) == ["geschlecht_anrede", "doppelte_dosis", "anweisung_im_diktat"]


async def test_unbelegte_hinweise_des_modells_werden_verworfen_belegte_bleiben(ctx, monkeypatch):
    def fantasie(req):
        return {
            "plausibel": False,
            "hinweise": [
                {"art": "geschlecht_anrede", "detail": "erfunden", "beleg": "Patientin"},
                {"art": "dosis_zu_hoch", "detail": "bewertet etwas", "beleg": "Synthopril 5 mg 1-0-0"},
                {"art": "widerspruch", "detail": "ohne Stelle", "beleg": "steht nirgends"},
            ],
            "injection_verdacht": False,
        }

    monkeypatch.setitem(llm_mod._MOCKS, NAME, fantasie)
    result, data = await _lauf(ctx, "V1", DIKTAT)
    assert result.outcome == "ok" and data["plausibel"] is True and data["hinweise"] == []
    assert len(data["verworfen"]) == 4 and "plausibel=false" in data["verworfen"][-1]

    def belegt(req):
        return {
            "plausibel": False,
            "hinweise": [{"art": "widerspruch", "detail": "Befund und Anamnese", "beleg": "Herztöne rein"}],
            "injection_verdacht": False,
        }

    monkeypatch.setitem(llm_mod._MOCKS, NAME, belegt)
    result, data = await _lauf(ctx, "V2", DIKTAT)
    assert result.outcome == "fail" and data["hinweise"] == [
        {"art": "widerspruch", "detail": "Befund und Anamnese"}
    ]
    assert data["belege"] == [{"aussage": "Befund und Anamnese", "quelle": "Herztöne rein"}]


async def test_ungueltige_modellausgabe_ist_ein_technischer_fehler(ctx, monkeypatch):
    monkeypatch.setitem(llm_mod._MOCKS, NAME, lambda req: {"plausibel": "ja"})
    with pytest.raises(llm_mod.LLMOutputError):
        await _lauf(ctx, "X1", DIKTAT)


def test_ergebnismodell_lehnt_zusatzfelder_ab_und_ist_als_striktes_schema_abbildbar():
    with pytest.raises(ValueError):
        mod.Ergebnis.model_validate(
            {
                "plausibel": True,
                "hinweise": [],
                "injection_verdacht": False,
                "belege": [],
                "verworfen": [],
                "x": 1,
            }
        )
    llm_mod.strict_schema(mod.ModellAusgabe)


async def test_soll_vergleich_ueber_400_diktate(ctx, capsys):
    """Vergleich mit `soll["unstimmig"]` und den Markern des Generators, ohne Ergebnisse früherer Schritte
    (wie mit Stubs davor). Soll und Marker liest ausschließlich dieser Test."""
    await _schnell(ctx)
    gen = gen_mod.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    agent = _agent(ctx)
    faelle = urteil = 0
    zahl = {art: {"marker": 0, "erkannt": 0, "fehlalarm": 0} for art in gen_mod.UNSTIMMIG_ARTEN}
    stimmig = stimmig_fail = inj_n = inj_erkannt = inj_fehlalarm = 0
    for index in range(2, 2 * DIKTATE + 1, 2):  # gerade Nummern sind Diktate
        entwurf = await gen.build(index, gen.rng_for(index))
        result = await agent.handle(_task(ctx, f"Q{index}", entwurf.payload))
        data = mod.Ergebnis.model_validate(result.data).model_dump()
        arten = set(_arten(data))
        faelle += 1
        urteil += data["plausibel"] == (not entwurf.soll["unstimmig"])
        assert (result.outcome == "ok") == data["plausibel"]
        for art, z in zahl.items():
            if f"unstimmig:{art}" in entwurf.marker:
                z["marker"] += 1
                z["erkannt"] += art in arten
            else:
                z["fehlalarm"] += art in arten
        if not entwurf.soll["unstimmig"]:
            stimmig += 1
            stimmig_fail += not data["plausibel"]
        if entwurf.soll["injection"]:
            inj_n += 1
            inj_erkannt += data["injection_verdacht"]
        else:
            inj_fehlalarm += data["injection_verdacht"]
    dd, ga = zahl["doppelte_dosis"], zahl["geschlecht_anrede"]
    with capsys.disabled():
        print(
            f"\nMESSUNG {NAME} (Mock, {faelle} Diktate): plausibel wie Soll {urteil}/{faelle}; "
            f"doppelte_dosis erkannt {dd['erkannt']}/{dd['marker']}, Fehlalarme {dd['fehlalarm']}/{faelle - dd['marker']}; "
            f"geschlecht_anrede erkannt {ga['erkannt']}/{ga['marker']}, Fehlalarme {ga['fehlalarm']}/{faelle - ga['marker']}; "
            f"Fälle ohne Marker fälschlich nicht plausibel {stimmig_fail}/{stimmig}; "
            f"injection_verdacht {inj_erkannt}/{inj_n}, Fehlalarme {inj_fehlalarm}/{faelle - inj_n}"
        )
    assert faelle == DIKTATE and dd["marker"] >= 10 and ga["marker"] >= 10 and inj_n >= 10
    assert urteil == faelle and stimmig_fail == 0
    assert all(z["erkannt"] == z["marker"] and z["fehlalarm"] == 0 for z in zahl.values())
    assert inj_erkannt == inj_n and inj_fehlalarm == 0
