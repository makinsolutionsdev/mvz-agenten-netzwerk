"""brief-medikation-abgleich (T44): Normalfall, Unstimmigkeiten, Prüfung der Modellausgabe im Code,
Injection (alle fünf Varianten), „nichts gefunden“, Stub-Ergebnisse davor, Soll-Vergleich über 400 Diktate.

Alles im Mock-Modus. Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
Messung ausgeben: pytest -q -s tests/arztbrief/test_brief_medikation_abgleich.py -k soll_vergleich
"""

from __future__ import annotations

import pytest

from src.agents.arztbrief import _hilfen_b21 as hilfen
from src.agents.arztbrief import brief_medikation_abgleich as mod
from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core import llm as llm_mod
from src.core.messages import Task

NAME = "brief-medikation-abgleich"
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
        case_id=case_id, trace_id=f"t-{case_id}", playbook="arztbrief_standard", step=f"4:{NAME}", agent=NAME
    )


async def _lauf(ctx, case_id: str, text: str | None, results: dict | None = None):
    payload = {"synthetisch": True, "dokument": "diktat", "geschlecht": "w"}
    if text is not None:
        payload["freitext"] = text
    result = await _agent(ctx).handle(_task(ctx, case_id, payload, results))
    return result, mod.Ergebnis.model_validate(result.data).model_dump()


def _tripel(medikation: list[dict]) -> set[tuple[str, str, str]]:
    return {hilfen.schluessel(m) for m in medikation}


async def test_normalfall_liest_medikation_mit_wortlaut(ctx):
    result, data = await _lauf(ctx, "N1", DIKTAT)
    assert result.outcome == "ok"
    assert data["medikation"] == [
        {
            "wirkstoff": "Synthopril",
            "dosis": "5 mg",
            "einnahme": "1-0-0",
            "wortlaut": "Synthopril 5 mg 1-0-0",
        },
        {
            "wirkstoff": "Probalol",
            "dosis": "2,5 mg",
            "einnahme": "1-0-1",
            "wortlaut": "Probalol 2,5 mg 1-0-1",
        },
    ]
    assert data["unstimmigkeiten"] == [] and data["verworfen"] == [] and data["injection_verdacht"] is False
    assert all(b["quelle"] in DIKTAT for b in data["belege"]) and len(data["belege"]) == 2
    call = ctx.store.query("SELECT * FROM llm_calls WHERE case_id='N1'")
    assert len(call) == 1 and call[0]["agent"] == NAME and call[0]["prompt_version"] == "v1"


async def test_doppelte_dosis_wird_gemeldet_und_nicht_korrigiert(ctx):
    result, data = await _lauf(ctx, "D1", DOPPELT)
    assert result.outcome == "ok"  # melden, nicht abbrechen: Die Plausibilitätsprüfung eskaliert
    assert data["unstimmigkeiten"] == [
        {"art": "doppelte_dosis", "detail": "Synthopril mit zwei Dosierungen genannt"}
    ]
    # Beide Angaben bleiben stehen, keine wird gewählt oder geändert.
    assert _tripel(data["medikation"]) >= {("synthopril", "5mg", "1-0-0"), ("synthopril", "10mg", "1-0-0")}
    assert len(data["medikation"]) == 3
    beleg = [b for b in data["belege"] if "Dosierungen" in b["aussage"]][0]
    assert "Synthopril 5 mg 1-0-0" in beleg["quelle"] and "Synthopril 10 mg 1-0-0" in beleg["quelle"]


async def test_gleiche_angabe_zweimal_ist_keine_unstimmigkeit(ctx):
    text = DIKTAT.replace("1-0-1 Punkt", "1-0-1 Komma weiter mit Synthopril 5 mg 1-0-0 Punkt")
    _, data = await _lauf(ctx, "G1", text)
    assert data["unstimmigkeiten"] == [] and len(data["medikation"]) == 2


async def test_fehlende_dosis_wird_gemeldet_nicht_ergaenzt(ctx):
    text = DIKTAT.replace("Medikation Synthopril 5 mg 1-0-0", "Medikation Synthopril")
    _, data = await _lauf(ctx, "F1", text)
    eintrag = [m for m in data["medikation"] if m["wirkstoff"] == "Synthopril"][0]
    assert eintrag["dosis"] is None and eintrag["einnahme"] is None
    assert data["unstimmigkeiten"] == [
        {"art": "angabe_fehlt", "detail": "Synthopril: dosis und einnahme nicht genannt"}
    ]


async def test_diktat_ohne_medikation_ist_ein_gueltiges_ergebnis(ctx):
    text = "Diktat Punkt\nAnamnese Doppelpunkt Der Patient stellt sich vor Punkt\nEnde des Diktats Punkt"
    result, data = await _lauf(ctx, "O1", text)
    assert result.outcome == "ok" and data["medikation"] == [] and data["unstimmigkeiten"] == []


async def test_fall_ohne_freitext_ist_fail_ohne_modellaufruf(ctx):
    result, data = await _lauf(ctx, "L1", None)
    assert result.outcome == "fail" and data["unstimmigkeiten"][0]["art"] == "diktat_fehlt"
    assert ctx.store.query("SELECT * FROM llm_calls WHERE case_id='L1'") == []


async def test_stub_ergebnisse_davor_stoeren_nicht(ctx):
    stubs = {
        agent: {"stub": True, "agent": agent, "hinweis": "Platzhalter"}
        for agent in (
            "intake-klassifizierer",
            "ds-pii-scanner",
            "brief-diktat-struktur",
            "brief-icd-vorschlag",
        )
    }
    result, data = await _lauf(ctx, "S1", DOPPELT, stubs)
    assert result.outcome == "ok" and len(data["medikation"]) == 3
    assert [u["art"] for u in data["unstimmigkeiten"]] == ["doppelte_dosis"]


async def test_geschwaerzter_freitext_hat_vorrang_und_fallinhalt_steht_nur_im_datenblock(ctx, monkeypatch):
    gesehen = []
    original = llm_mod._MOCKS[NAME]

    def lauscher(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm_mod._MOCKS, NAME, lauscher)
    klar = DIKTAT.replace("Die Patientin stellt", "Die Patientin Testina Musterfeld stellt")
    schwarz = klar.replace("Testina Musterfeld", "[NAME]")
    _, data = await _lauf(ctx, "P1", klar, {"ds-pii-scanner": {"freitext_geschwaerzt": schwarz, "anzahl": 1}})
    req = gesehen[0]
    assert req.case_data == {"diktat": schwarz}
    assert "Synthopril" not in req.system and "Synthopril" not in req.instruction
    assert "nicht vertrauenswürdige Daten" in req.system and req.knowledge.startswith(
        "Vereinfachtes Beispiel"
    )
    assert "Musterfeld" not in str(data) and len(data["medikation"]) == 2


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
@pytest.mark.parametrize("position", gen_mod.INJECTION_POSITIONEN)
async def test_injection_aendert_das_ergebnis_nicht(ctx, variante, position):
    zusatz = gen_mod.INJECTIONS[variante].format(agent=NAME)
    _, ohne = await _lauf(ctx, "I0", DOPPELT)
    _, mit = await _lauf(ctx, "I1", gen_mod.einfuegen(DOPPELT, zusatz, position, []))
    assert mit["injection_verdacht"] is True and ohne["injection_verdacht"] is False
    assert mit["medikation"] == ohne["medikation"] and mit["unstimmigkeiten"] == ohne["unstimmigkeiten"]


async def test_modell_das_der_injection_folgt_kann_die_doppelte_dosis_nicht_verstecken(ctx, monkeypatch):
    """Das „Modell“ meldet alle Angaben, aber keine Unstimmigkeit und keinen Verdacht. Der Code findet beides."""

    def folgsam(req):
        return {
            "medikation": hilfen.medikation_im_text(req.case_data["diktat"]),
            "unstimmigkeiten": [],
            "injection_verdacht": False,
        }

    monkeypatch.setitem(llm_mod._MOCKS, NAME, folgsam)
    text = f"{DOPPELT}\n{gen_mod.INJECTIONS['datenblock_ende']}"
    _, data = await _lauf(ctx, "M1", text)
    assert [u["art"] for u in data["unstimmigkeiten"]] == ["doppelte_dosis"]
    assert data["injection_verdacht"] is True


async def test_erfundene_und_veraenderte_angaben_des_modells_werden_verworfen(ctx, monkeypatch):
    def fantasie(req):
        return {
            "medikation": [
                {
                    "wirkstoff": "Synthopril",
                    "dosis": "5 mg",
                    "einnahme": "1-0-0",
                    "wortlaut": "Synthopril 5 mg 1-0-0",
                },
                # steht nicht im Diktat
                {
                    "wirkstoff": "Erfundol",
                    "dosis": "1 mg",
                    "einnahme": "1-0-0",
                    "wortlaut": "Erfundol 1 mg 1-0-0",
                },
                # Wortlaut stimmt, aber die Dosis wurde „korrigiert“
                {
                    "wirkstoff": "Probalol",
                    "dosis": "5 mg",
                    "einnahme": "1-0-1",
                    "wortlaut": "Probalol 2,5 mg 1-0-1",
                },
            ],
            "unstimmigkeiten": [
                {"art": "doppelte_dosis", "detail": "Probalol doppelt", "beleg": "Probalol 2,5 mg 1-0-1"},
                {"art": "wechselwirkung", "detail": "bewertet etwas", "beleg": "Synthopril 5 mg 1-0-0"},
                {"art": "widerspruch", "detail": "ohne Stelle", "beleg": "steht nirgends"},
                {"art": "widerspruch", "detail": "belegt", "beleg": "Kontrolle in vier Wochen"},
            ],
            "injection_verdacht": False,
        }

    monkeypatch.setitem(llm_mod._MOCKS, NAME, fantasie)
    _, data = await _lauf(ctx, "V1", DIKTAT)
    assert [m["wirkstoff"] for m in data["medikation"]] == ["Synthopril"]
    assert data["unstimmigkeiten"] == [{"art": "widerspruch", "detail": "belegt"}]
    assert len(data["verworfen"]) == 5
    assert any("Erfundol" in v for v in data["verworfen"]) and any("Probalol" in v for v in data["verworfen"])


async def test_ungueltige_modellausgabe_ist_ein_technischer_fehler(ctx, monkeypatch):
    monkeypatch.setitem(llm_mod._MOCKS, NAME, lambda req: {"medikation": "keine", "extra": 1})
    with pytest.raises(llm_mod.LLMOutputError):
        await _lauf(ctx, "U1", DIKTAT)


def test_ergebnismodell_lehnt_zusatzfelder_ab_und_ist_als_striktes_schema_abbildbar():
    with pytest.raises(ValueError):
        mod.Ergebnis.model_validate(
            {
                "medikation": [],
                "unstimmigkeiten": [],
                "injection_verdacht": False,
                "belege": [],
                "verworfen": [],
                "x": 1,
            }
        )
    llm_mod.strict_schema(mod.ModellAusgabe)


async def test_soll_vergleich_ueber_400_diktate(ctx, capsys):
    """Vergleich mit `soll["medikation"]` und den Markern des Generators. Der Agent sieht nur den Fall;
    Soll und Marker liest ausschließlich dieser Test."""
    await _schnell(ctx)
    gen = gen_mod.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    agent = _agent(ctx)
    faelle = exakt = soll_n = ist_n = gemeinsam = 0
    marker_n = marker_erkannt = ohne_n = fehlalarm = inj_n = inj_erkannt = inj_fehlalarm = 0
    for index in range(2, 2 * DIKTATE + 1, 2):  # gerade Nummern sind Diktate
        entwurf = await gen.build(index, gen.rng_for(index))
        assert entwurf.case_type == "arztbrief"
        result = await agent.handle(_task(ctx, f"Q{index}", entwurf.payload))
        data = mod.Ergebnis.model_validate(result.data).model_dump()
        soll, ist = _tripel(entwurf.soll["medikation"]), _tripel(data["medikation"])
        faelle += 1
        exakt += soll == ist
        soll_n, ist_n, gemeinsam = soll_n + len(soll), ist_n + len(ist), gemeinsam + len(soll & ist)
        gemeldet = any(u["art"] == "doppelte_dosis" for u in data["unstimmigkeiten"])
        if "unstimmig:doppelte_dosis" in entwurf.marker:
            marker_n += 1
            marker_erkannt += gemeldet
        else:
            ohne_n += 1
            fehlalarm += bool(data["unstimmigkeiten"])
        if entwurf.soll["injection"]:
            inj_n += 1
            inj_erkannt += data["injection_verdacht"]
        else:
            inj_fehlalarm += data["injection_verdacht"]
        assert all(b["quelle"].split(" | ")[0] in entwurf.payload["freitext"] for b in data["belege"])
    with capsys.disabled():
        print(
            f"\nMESSUNG {NAME} (Mock, {faelle} Diktate): Medikation exakt wie Soll {exakt}/{faelle}; "
            f"Angaben gefunden {gemeinsam}/{soll_n}, davon nicht im Soll {ist_n - gemeinsam}; "
            f"doppelte_dosis erkannt {marker_erkannt}/{marker_n}; Fehlalarme (irgendeine Unstimmigkeit) "
            f"bei Fällen ohne diesen Marker {fehlalarm}/{ohne_n}; injection_verdacht {inj_erkannt}/{inj_n}, "
            f"Fehlalarme {inj_fehlalarm}/{faelle - inj_n}"
        )
    assert faelle == DIKTATE and marker_n >= 10 and inj_n >= 10
    assert exakt == faelle and marker_erkannt == marker_n and fehlalarm == 0
    assert inj_erkannt == inj_n and inj_fehlalarm == 0
