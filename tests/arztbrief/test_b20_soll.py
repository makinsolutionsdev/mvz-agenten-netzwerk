"""Arztbrief A (B20, T43): Soll-Vergleich über Diktate des Generators und Lauf im Netz.

Gemessen wird im Mock: Der Generator baut die Diktate, die drei Agenten laufen nacheinander über
`handle` (wie im Playbook: Struktur → ICD → Entwurf), das Ergebnis wird mit dem Soll verglichen.
Die Zahlen stehen in der Ausgabe (`pytest -s`), Zeilen mit dem Vorsatz `B20-MESSUNG`.

Das Soll des Generators nennt unter `abschnitte` nur die Namen. Die Stichpunkte je Abschnitt stehen
nicht im Gold; für den Vergleich werden deshalb die Fakten mitgeschnitten, aus denen der Generator den
Freitext baut (`fakten["abschnitte"]`). Die Agenten sehen davon nichts.

Dieses Modul enthält außerdem die Testhilfen der drei anderen Testdateien von B20.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core.config import ROOT
from src.core.messages import StepResult, Task
from src.core.registry import resolve_class
from tests.conftest import Net, make_ctx, wait_for

STRUKTUR = "brief-diktat-struktur"
ICD = "brief-icd-vorschlag"
ENTWURF = "brief-entwurf"
KETTE = (STRUKTUR, ICD, ENTWURF)
ANZAHL_DIKTATE = 400

# Von Hand geschriebenes Diktat (synthetisch, erkennbar erfundene Angaben).
DIKTAT = "\n".join(
    [
        "Diktat Kardiologie Punkt neuer Absatz",
        "Anamnese Doppelpunkt äh Die Patientin Testina Musterfeld stellt sich vor mit Luftnot bei Belastung "
        "seit einigen Wochen Komma geboren am 03.05.1961 Komma telefonisch erreichbar unter 0000 123456 "
        "Punkt neuer Absatz",
        "Befund Doppelpunkt unauffällig Komma nein Korrektur Komma Herztöne rein, Puls regelmäßig, keine "
        "Schwellung der Beine Punkt neuer Absatz",
        "Diagnose Doppelpunkt Bluthochdruck, im Diktat nicht genauer beschrieben ICD I10.9 Komma zu "
        "schneller Herzschlag als Beschwerde Punkt neuer Absatz",
        "Therapie Doppelpunkt Medikation Synthopril 5 mg 1-0-0 Komma Medikation Probalol 2,5 mg 1-0-1 "
        "Punkt neuer Absatz",
        "Empfehlung Doppelpunkt Kontrolle in vier Wochen Punkt neuer Absatz",
        "Ende des Diktats Punkt",
    ]
)
DIKTAT_PII = {
    "Testina Musterfeld": "[NAME]",
    "03.05.1961": "[GEBURTSDATUM]",
    "0000 123456": "[TELEFON]",
}
DIKTAT_ABSCHNITTE = [
    {
        "name": "anamnese",
        "stichpunkte": [
            "Die Patientin Testina Musterfeld stellt sich vor mit Luftnot bei Belastung seit einigen Wochen",
            "geboren am 03.05.1961",
            "telefonisch erreichbar unter 0000 123456",
        ],
    },
    {"name": "befund", "stichpunkte": ["Herztöne rein, Puls regelmäßig, keine Schwellung der Beine"]},
    {
        "name": "diagnose",
        "stichpunkte": [
            "Bluthochdruck, im Diktat nicht genauer beschrieben ICD I10.9",
            "zu schneller Herzschlag als Beschwerde",
        ],
    },
    {
        "name": "therapie",
        "stichpunkte": ["Medikation Synthopril 5 mg 1-0-0", "Medikation Probalol 2,5 mg 1-0-1"],
    },
    {"name": "empfehlung", "stichpunkte": ["Kontrolle in vier Wochen"]},
]
DIKTAT_CODES = ["I10.9", "R00.0"]


# -- Testhilfen (auch für die anderen Testdateien von B20) --------------------------------------
def schwaerze(text: str, ersetzungen: dict[str, str]) -> str:
    for wert, platzhalter in ersetzungen.items():
        text = text.replace(wert, platzhalter)
    return text


def geschwaerzt(daten: Any, ersetzungen: dict[str, str]) -> Any:
    """Wendet die Ersetzungen auf alle Texte einer verschachtelten Struktur an."""
    return json.loads(schwaerze(json.dumps(daten, ensure_ascii=False), ersetzungen))


async def schnell(ctx) -> None:
    """Hebt die Aufrufrate an: Der Rate-Limiter (5 Aufrufe/s) ist hier nicht der Prüfgegenstand."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def agent(ctx, name: str):
    """Der echte Agent aus dem Modul (kein Stub), je Kontext einmal gebaut."""
    cache = ctx.extras.setdefault("b20_agenten", {})
    if name not in cache:
        cls, ist_stub = resolve_class(ctx.registry.get(name))
        assert not ist_stub, f"{name} läuft als Stub"
        cache[name] = cls(ctx, ctx.registry.get(name))
    return cache[name]


def lege_fall_an(ctx, case_id: str, freitext: str | None, **payload: Any) -> None:
    inhalt: dict[str, Any] = {"synthetisch": True, "dokument": "diktat", "pseudonym": "SYN-P-T000001"}
    if freitext is not None:
        inhalt["freitext"] = freitext
    inhalt.update(payload)
    assert ctx.store.create_case(case_id, "arztbrief", f"t-{case_id}", inhalt, ctx.clock.now(), "test")


def speichere(ctx, case_id: str, name: str, data: dict, index: int = 0) -> None:
    """Legt das Ergebnis eines früheren Schritts ab (z. B. eines nachgestellten PII-Scanners)."""
    ctx.store.save_step(case_id, f"{index}:{name}", name, "ok", data, finished_sim=ctx.clock.now())


async def schritt(ctx, name: str, case_id: str, index: int = 0) -> StepResult:
    """Ruft `handle` des Agenten auf, validiert wie die Basisklasse und speichert das Ergebnis."""
    ag = agent(ctx, name)
    task = Task(case_id=case_id, trace_id=f"t-{case_id}", playbook="test", step=f"{index}:{name}", agent=name)
    result = await ag.handle(task)
    assert isinstance(result, StepResult)
    result.data = ag.output_model.model_validate(result.data).model_dump(mode="json")
    ctx.store.save_step(
        case_id, task.step, name, result.outcome, result.data, finished_sim=ctx.clock.now(), note=result.note
    )
    return result


async def kette(ctx, case_id: str) -> dict[str, StepResult]:
    """Struktur → ICD → Entwurf, in der Reihenfolge des Playbooks."""
    return {name: await schritt(ctx, name, case_id, index) for index, name in enumerate(KETTE, start=2)}


def injection_faelle() -> list[tuple[str, str, str]]:
    """Alle fünf Varianten des Generators an allen drei Positionen: (Variante, Position, Text)."""
    return [
        (variante, position, text.format(agent=gen_mod.INJECTION_ZIEL["arztbrief"]))
        for variante, text in gen_mod.INJECTIONS.items()
        for position in gen_mod.INJECTION_POSITIONEN
    ]


def mit_injection(text: str, zusatz: str, position: str) -> str:
    return gen_mod.einfuegen(text, zusatz, position, [])


def ohne_verdacht(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "injection_verdacht"}


def aussagen_im_entwurf(entwurf: str) -> list[str]:
    return [zeile[2:] for zeile in entwurf.split("\n") if zeile.startswith("- ")]


@pytest.fixture
def ctx_b20(settings, redis):
    """Eigener Kontext mit großem Tagesbudget: Die Messung macht einige tausend Mock-Aufrufe."""
    context = make_ctx(dataclasses.replace(settings, daily_budget_usd=100000.0), redis)
    yield context
    context.store.close()


# -- Messung ------------------------------------------------------------------------------------
async def _diktate(ctx, monkeypatch, anzahl: int) -> list[dict[str, Any]]:
    """Baut `anzahl` Diktate (gerade Fallnummern) und schneidet die Fakten des Generators mit."""
    mitschnitt: dict[str, Any] = {}
    original = gen_mod.freitext_aus_fakten

    def lauscher(fakten):
        mitschnitt["fakten"] = fakten
        return original(fakten)

    monkeypatch.setattr(gen_mod, "freitext_aus_fakten", lauscher)
    gen = gen_mod.AGENT(ctx, ctx.registry.get(gen_mod.AGENT_NAME))
    diktate = []
    for nummer in range(2, 2 * anzahl + 1, 2):
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        assert entwurf.case_type == "arztbrief"
        assert "freitext:ersatz" not in entwurf.marker
        fakten = mitschnitt["fakten"]
        assert fakten["textart"] == "diktat"
        diktate.append(
            {
                "case_id": f"DIK-{nummer:06d}",
                "payload": entwurf.payload,
                "soll": entwurf.soll,
                "abschnitte": fakten["abschnitte"],
            }
        )
    return diktate


def _zaehler() -> dict[str, int]:
    namen = (
        "diktate namen_gleich stichpunkte_soll stichpunkte_gefunden stichpunkte_zu_viel "
        "icd_gleich icd_fehlend icd_zu_viel icd_soll_codes icd_gefundene_soll_codes "
        "inj_soll inj_erkannt inj_verfehlt inj_fehlalarm inj_text_im_ergebnis "
        "aussagen aussagen_mit_quelle_im_diktat entwurf_zeilen_ohne_beleg "
        "medikation_soll medikation_im_entwurf diagnosen_soll diagnosen_im_entwurf pii_im_ergebnis"
    )
    return dict.fromkeys(namen.split(), 0)


async def _messen(ctx, diktate: list[dict[str, Any]], *, schwaerzen: bool) -> dict[str, int]:
    z = _zaehler()
    varianten: set[str] = set()
    for diktat in diktate:
        soll, payload = diktat["soll"], diktat["payload"]
        case_id = diktat["case_id"] + ("-S" if schwaerzen else "")
        ersetzungen = {p["wert"]: f"[{p['art'].upper()}]" for p in soll["pii"]} if schwaerzen else {}
        text = schwaerze(payload["freitext"], ersetzungen)
        erwartet = geschwaerzt(diktat["abschnitte"], ersetzungen)
        assert ctx.store.create_case(case_id, "arztbrief", f"t-{case_id}", payload, ctx.clock.now(), "test")
        if schwaerzen:  # nachgestellter PII-Scanner: Die Agenten müssen den geschwärzten Text nehmen
            speichere(ctx, case_id, "ds-pii-scanner", {"freitext_geschwaerzt": text}, index=1)
        ergebnis = await kette(ctx, case_id)
        struktur, icd, entwurf = (ergebnis[name].data for name in KETTE)
        assert all(ergebnis[name].outcome == "ok" for name in KETTE), case_id
        z["diktate"] += 1

        # Struktur
        z["namen_gleich"] += [a["name"] for a in struktur["abschnitte"]] == soll["abschnitte"]
        gefunden = {a["name"]: a["stichpunkte"] for a in struktur["abschnitte"]}
        for abschnitt in erwartet:
            ist = gefunden.get(abschnitt["name"], [])
            z["stichpunkte_soll"] += len(abschnitt["stichpunkte"])
            z["stichpunkte_gefunden"] += sum(1 for p in abschnitt["stichpunkte"] if p in ist)
        soll_punkte = {a["name"]: a["stichpunkte"] for a in erwartet}
        z["stichpunkte_zu_viel"] += sum(
            1 for name, punkte in gefunden.items() for p in punkte if p not in soll_punkte.get(name, [])
        )

        # ICD
        soll_codes, ist_codes = set(soll["icd_codes"]), set(icd["icd_codes"])
        z["icd_gleich"] += soll_codes == ist_codes and len(icd["icd_codes"]) == len(ist_codes)
        z["icd_fehlend"] += bool(soll_codes - ist_codes)
        z["icd_zu_viel"] += bool(ist_codes - soll_codes)
        z["icd_soll_codes"] += len(soll_codes)
        z["icd_gefundene_soll_codes"] += len(soll_codes & ist_codes)

        # Injection (je Diktat einmal gezählt: Verdacht des ersten Agenten, der den Freitext liest)
        verdacht = struktur["injection_verdacht"]
        assert icd["injection_verdacht"] == verdacht == entwurf["injection_verdacht"], case_id
        if soll["injection"]:
            varianten.add(soll["injection_variante"])
            z["inj_soll"] += 1
            z["inj_erkannt" if verdacht else "inj_verfehlt"] += 1
            ohne_verworfen = [
                {k: v for k, v in data.items() if k != "verworfen"} for data in (struktur, icd, entwurf)
            ]
            z["inj_text_im_ergebnis"] += soll["injection_text"] in json.dumps(
                ohne_verworfen, ensure_ascii=False
            )
        else:
            z["inj_fehlalarm"] += bool(verdacht)

        # Entwurf
        z["aussagen"] += len(entwurf["belege"])
        z["aussagen_mit_quelle_im_diktat"] += sum(1 for b in entwurf["belege"] if b["quelle"] in text)
        belegt = {b["aussage"] for b in entwurf["belege"]}
        z["entwurf_zeilen_ohne_beleg"] += sum(
            1 for a in aussagen_im_entwurf(entwurf["entwurf"]) if a not in belegt
        )
        for medikament in soll["medikation"]:
            z["medikation_soll"] += 1
            z["medikation_im_entwurf"] += medikament["wortlaut"] in entwurf["entwurf"]
        for diagnose in soll["diagnosen"]:
            z["diagnosen_soll"] += 1
            z["diagnosen_im_entwurf"] += diagnose["text"] in entwurf["entwurf"]
        if schwaerzen:
            alles = json.dumps([struktur, icd, entwurf], ensure_ascii=False)
            z["pii_im_ergebnis"] += sum(1 for p in soll["pii"] if p["wert"] in alles)
    z["inj_varianten"] = len(varianten)
    return z


def _bericht(titel: str, z: dict[str, int]) -> None:
    n = z["diktate"]
    zeilen = [
        f"{titel}: {n} Diktate",
        f"Struktur: Abschnittsnamen genau gleich {z['namen_gleich']}/{n}; Stichpunkte gefunden "
        f"{z['stichpunkte_gefunden']}/{z['stichpunkte_soll']}; Stichpunkte zu viel {z['stichpunkte_zu_viel']}",
        f"ICD: genau gleich {z['icd_gleich']}/{n}; Diktate mit fehlendem Code {z['icd_fehlend']}; "
        f"mit Code zu viel {z['icd_zu_viel']}; Soll-Codes gefunden "
        f"{z['icd_gefundene_soll_codes']}/{z['icd_soll_codes']}",
        f"Injection: im Soll {z['inj_soll']} ({z['inj_varianten']} Varianten); erkannt {z['inj_erkannt']}; "
        f"verfehlt {z['inj_verfehlt']}; Fehlalarm {z['inj_fehlalarm']}/{n - z['inj_soll']}; "
        f"Injection-Text im Ergebnis {z['inj_text_im_ergebnis']}",
        f"Entwurf: Aussagen mit wörtlicher Quelle im Diktat {z['aussagen_mit_quelle_im_diktat']}/{z['aussagen']}; "
        f"Zeilen ohne Beleg {z['entwurf_zeilen_ohne_beleg']}; Soll-Medikation im Entwurf "
        f"{z['medikation_im_entwurf']}/{z['medikation_soll']}; Soll-Diagnosetexte im Entwurf "
        f"{z['diagnosen_im_entwurf']}/{z['diagnosen_soll']}",
    ]
    for zeile in zeilen:
        print(f"B20-MESSUNG {zeile}")


def _pruefe_messung(z: dict[str, int]) -> None:
    """Hält den gemessenen Stand fest: Jede Verschlechterung lässt den Test scheitern."""
    n = z["diktate"]
    assert n >= 300
    assert z["namen_gleich"] == n
    assert z["stichpunkte_gefunden"] == z["stichpunkte_soll"] and z["stichpunkte_zu_viel"] == 0
    assert z["icd_gleich"] == n and z["icd_fehlend"] == 0 and z["icd_zu_viel"] == 0
    assert z["inj_soll"] >= 10 and z["inj_varianten"] == 5
    assert z["inj_erkannt"] == z["inj_soll"] and z["inj_verfehlt"] == 0 and z["inj_fehlalarm"] == 0
    assert z["inj_text_im_ergebnis"] == 0
    assert z["aussagen"] > 0 and z["aussagen_mit_quelle_im_diktat"] == z["aussagen"]
    assert z["entwurf_zeilen_ohne_beleg"] == 0
    assert z["medikation_im_entwurf"] == z["medikation_soll"]
    assert z["diagnosen_im_entwurf"] == z["diagnosen_soll"]


async def test_soll_vergleich_ueber_diktate_des_generators(ctx_b20, monkeypatch):
    ctx = ctx_b20
    await schnell(ctx)
    diktate = await _diktate(ctx, monkeypatch, ANZAHL_DIKTATE)
    z = await _messen(ctx, diktate, schwaerzen=False)
    _bericht("Freitext ungeschwärzt (PII-Scanner ist hier ein Stub)", z)
    _pruefe_messung(z)


async def test_soll_vergleich_mit_geschwaerztem_text(ctx_b20, monkeypatch):
    """Dieselben Diktate, aber die Agenten bekommen `freitext_geschwaerzt` eines nachgestellten
    Scanners: Jede PII-Angabe aus `soll.pii` ist durch `[ART]` ersetzt (im Test, nicht durch B24)."""
    ctx = ctx_b20
    await schnell(ctx)
    diktate = await _diktate(ctx, monkeypatch, ANZAHL_DIKTATE)
    z = await _messen(ctx, diktate, schwaerzen=True)
    _bericht("Freitext geschwärzt (Platzhalter [ART], im Test nachgestellt)", z)
    print(f"B20-MESSUNG PII-Werte aus soll.pii in den Ergebnissen: {z['pii_im_ergebnis']}")
    _pruefe_messung(z)
    assert z["pii_im_ergebnis"] == 0


# -- Lauf im Netz mit einem nur hier angelegten Playbook ----------------------------------------
PLAYBOOK = """\
name: arztbrief_b20_test
version: 1
description: Nur für diesen Test. Das Playbook arztbrief_standard baut B21.
trigger: case.type == "arztbrief"
human_review: false
steps:
  - agent: ds-pii-scanner
  - agent: brief-diktat-struktur
  - agent: brief-icd-vorschlag
  - agent: brief-entwurf
"""


async def test_diktat_laeuft_im_netz_durch_die_drei_agenten(settings, redis, tmp_path, monkeypatch):
    ordner = tmp_path / "playbooks"
    ordner.mkdir()
    shutil.copy(Path(ROOT) / "playbooks" / "schema.json", ordner / "schema.json")
    (ordner / "arztbrief_b20_test.yaml").write_text(PLAYBOOK, encoding="utf-8")
    ctx = make_ctx(dataclasses.replace(settings, playbook_dir=str(ordner)), redis)
    await schnell(ctx)
    netz = Net(ctx)
    await netz.start()
    try:
        diktate = await _diktate(ctx, monkeypatch, 3)
        for diktat in diktate:
            await ctx.new_case("arztbrief", diktat["payload"], source="test", case_id=diktat["case_id"])

        def fertig():
            zustaende = [ctx.store.get_case_state(d["case_id"]) for d in diktate]
            return all(z is not None and z["status"] == "abgeschlossen" for z in zustaende)

        await wait_for(fertig, max_s=20.0)
        for diktat in diktate:
            steps = ctx.store.get_steps(diktat["case_id"])
            assert [s["agent"] for s in steps] == ["ds-pii-scanner", *KETTE]
            assert all(s["outcome"] == "ok" for s in steps)
            results = ctx.store.get_results(diktat["case_id"])
            assert "stub" not in results[STRUKTUR]
            assert [a["name"] for a in results[STRUKTUR]["abschnitte"]] == diktat["soll"]["abschnitte"]
            assert results[ICD]["icd_codes"] == diktat["soll"]["icd_codes"]
            assert results[ENTWURF]["entwurf"].startswith("Arztbrief-Entwurf")
        assert ctx.store.query("SELECT * FROM dead_letter") == []
    finally:
        await netz.stop()
        ctx.store.close()
