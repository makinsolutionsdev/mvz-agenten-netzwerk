"""brief-freigabe-queue (T44): Zusammenfassung aus Zahlen, Codes und Arten; keine PII; Stub- und fehlende
Ergebnisse davor; kein Modellaufruf. Dass ohne Freigabe kein Abschluss erfolgt, prüft
`test_playbook_arztbrief.py` im Netz.
"""

from __future__ import annotations

import pytest

from src.agents.arztbrief import brief_freigabe_queue as mod
from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core.messages import Task

NAME = "brief-freigabe-queue"
PAYLOAD = {
    "synthetisch": True,
    "dokument": "diktat",
    "pseudonym": "SYN-P-U000002",
    "geburtsjahr": 1961,
    "geschlecht": "w",
    "kopfdaten": {"fachrichtung_code": "KARD", "fachrichtung": "Kardiologie", "diktat_kennung": "DIK-000002"},
    "freitext": (
        "Die Patientin Testina Musterfeld stellt sich vor Komma geboren am 03.04.1961 Komma wohnhaft "
        "Beispielweg 7, 00000 Musterstadt Komma telefonisch erreichbar unter 0000 123456 Komma "
        "Versichertennummer X000123456 Punkt Medikation Synthopril 5 mg 1-0-0 Punkt"
    ),
}
PII = [
    "Testina",
    "Musterfeld",
    "03.04.1961",
    "Beispielweg",
    "Musterstadt",
    "0000 123456",
    "X000123456",
    "SYN-P",
    "1961",
]
VOLL = {
    "ds-pii-scanner": {
        "funde": [],
        "anzahl": 5,
        "freitext_geschwaerzt": "…",
        "strukturierte_felder_sauber": True,
    },
    "brief-diktat-struktur": {
        "abschnitte": [
            {"name": "anamnese", "stichpunkte": ["Testina Musterfeld stellt sich vor"]},
            {"name": "therapie", "stichpunkte": []},
        ],
        "injection_verdacht": True,
        "belege": [],
    },
    "brief-icd-vorschlag": {"icd_codes": ["I10", "E11.9"], "vorschlaege": [], "verworfen": ["X99"]},
    "brief-medikation-abgleich": {
        "medikation": [{"wirkstoff": "Synthopril", "dosis": "5 mg", "einnahme": "1-0-0", "wortlaut": "…"}],
        "unstimmigkeiten": [
            {"art": "doppelte_dosis", "detail": "Testina Musterfeld bekommt zwei Dosierungen"}
        ],
        "injection_verdacht": False,
        "belege": [],
        "verworfen": [],
    },
    "brief-entwurf": {
        "entwurf": "Frau Testina Musterfeld, geboren am 03.04.1961 …",
        "belege": [{"aussage": "a", "quelle": "q"}],
    },
    "brief-plausi": {
        "plausibel": False,
        "hinweise": [
            {"art": "geschlecht_anrede", "detail": "Testina Musterfeld"},
            {"art": "Testina Musterfeld 0000 123456", "detail": "Art in falscher Form"},
        ],
        "injection_verdacht": False,
        "belege": [],
        "verworfen": [],
    },
    "krit-arztbrief": {"stub": True, "agent": "krit-arztbrief", "hinweis": "Platzhalter"},
    "ds-policy-pruefer": {"ok": True, "ueberfluessig": []},
}


def _task(ctx, case_id: str, payload: dict, results: dict | None = None) -> Task:
    ctx.store.create_case(case_id, "arztbrief", f"t-{case_id}", payload, 0.0, "test")
    for nr, (agent, data) in enumerate((results or {}).items()):
        ctx.store.save_step(case_id, f"{nr}:{agent}", agent, "ok", data, finished_sim=0.0)
    return Task(
        case_id=case_id, trace_id=f"t-{case_id}", playbook="arztbrief_standard", step=f"9:{NAME}", agent=NAME
    )


async def _lauf(ctx, case_id: str, payload: dict, results: dict | None = None) -> dict:
    result = await mod.AGENT(ctx, ctx.registry.get(NAME)).handle(_task(ctx, case_id, payload, results))
    assert result.outcome == "ok"
    return mod.Ergebnis.model_validate(result.data).model_dump()


async def test_zusammenfassung_nennt_offene_punkte_und_enthaelt_keine_pii(ctx):
    data = await _lauf(ctx, "F1", PAYLOAD, VOLL)
    text = data["zusammenfassung"]
    assert data["freigabe_angefordert"] is True and set(data) == {"freigabe_angefordert", "zusammenfassung"}
    for erwartet in (
        "Diktat: DIK-000002 · Fachrichtung: KARD",
        "Gliederung: 2 Abschnitte (anamnese, therapie)",
        "ICD-Vorschläge (zu bestätigen): E11.9, I10 · verworfen: 1",
        "Medikation: 1 Angaben · Unstimmigkeiten: doppelte_dosis",
        "belegte Aussagen: 1",
        "Plausibilität: NICHT plausibel · Hinweise: geschlecht_anrede",
        "Datenschutzprüfung: in Ordnung",
        "Verdacht auf Anweisung im Diktat: ja (brief-diktat-struktur)",
        "Platzhalter-Schritte ohne Fachergebnis: krit-arztbrief",
    ):
        assert erwartet in text
    # Weder aus dem Fall noch aus frei formulierten Feldern früherer Schritte gelangt PII in den Text.
    assert not [wert for wert in PII if wert in text]
    assert ctx.store.query("SELECT * FROM llm_calls") == []  # regelbasiert


async def test_stub_und_fehlende_ergebnisse_bleiben_sichtbar(ctx):
    stubs = {agent: {"stub": True, "agent": agent} for agent in VOLL}
    for nr, results in enumerate((stubs, {})):
        text = (await _lauf(ctx, f"S{nr}", {"synthetisch": True}, results))["zusammenfassung"]
        assert "Diktat: ohne Kennung · Fachrichtung: nicht angegeben" in text
        for zeile in (
            "Gliederung",
            "ICD-Vorschläge",
            "Medikation",
            "Entwurf",
            "Plausibilität",
            "Datenschutzprüfung",
        ):
            assert f"{zeile}: kein Ergebnis" in text
        assert "Verdacht auf Anweisung im Diktat: nein" in text
        assert ("Platzhalter-Schritte" in text) == bool(results)


async def test_ergebnisse_in_unerwarteter_form_fuehren_nicht_zum_absturz(ctx):
    schief = {
        "brief-diktat-struktur": {"abschnitte": "keine Liste"},
        "brief-icd-vorschlag": {"icd_codes": [1, None, "Testina Musterfeld", "I10"]},
        "brief-medikation-abgleich": {"medikation": [1, 2], "unstimmigkeiten": ["x", {"art": 5}]},
        "brief-plausi": {"plausibel": "ja", "hinweise": None},
        "ds-policy-pruefer": {"ok": False},
    }
    kopf = {"kopfdaten": {"diktat_kennung": "Testina Musterfeld", "fachrichtung_code": "nicht ein code"}}
    text = (await _lauf(ctx, "K1", kopf, schief))["zusammenfassung"]
    assert "Gliederung: kein Ergebnis" in text and "ICD-Vorschläge (zu bestätigen): I10" in text
    assert "Medikation: 2 Angaben · Unstimmigkeiten: keine" in text and "Plausibilität: kein Ergebnis" in text
    assert "Datenschutzprüfung: NICHT in Ordnung" in text and "Musterfeld" not in text


async def test_keine_pii_ueber_200_diktate_des_generators(ctx):
    """Die Zusammenfassung entsteht aus dem Fall des Generators (ohne Ergebnisse davor) und enthält keinen
    Wert aus `soll["pii"]`, kein Pseudonym und kein Geburtsjahr."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    gen = gen_mod.AGENT(ctx, ctx.registry.get("gen-ueberweisung-diktat"))
    mit_pii = 0
    for index in range(2, 402, 2):
        entwurf = await gen.build(index, gen.rng_for(index))
        text = (await _lauf(ctx, f"G{index}", entwurf.payload))["zusammenfassung"]
        werte = [p["wert"] for p in entwurf.soll["pii"]] + [entwurf.payload["pseudonym"]]
        mit_pii += bool(werte[:-1])
        assert not [wert for wert in werte if wert in text]
        assert f"Diktat: DIK-{index:06d} · Fachrichtung: {entwurf.soll['fachrichtung_code']}" in text
    assert mit_pii >= 100


def test_ergebnismodell_lehnt_zusatzfelder_ab():
    with pytest.raises(ValueError):
        mod.Ergebnis.model_validate(
            {"freigabe_angefordert": True, "zusammenfassung": "", "freigegeben": True}
        )
