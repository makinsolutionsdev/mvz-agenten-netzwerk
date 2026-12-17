"""B22 (T45): Soll-Vergleich der vier Abrechnungsprüfer, Lauf im Netz, gemeinsame Testhilfen.

Messung (Mock): Der Generator `gen-abrechnung` baut die Fälle 1 bis ANZAHL mit derselben Zufallsfolge wie
im Betrieb. Jeder der vier Agenten bearbeitet jeden Fall über `handle`. Verglichen wird je Fehlerart mit
`soll["fehler"]` (Art und Ziffern). Zahlen ausgeben:

    docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung/test_b22_soll.py

Das Playbook `abrechnung_quartal` baut B23; hier läuft im Netz ein nur im Test angelegtes Playbook mit
den vier Schritten von B22.
"""

from __future__ import annotations

import itertools
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.agents.abrechnung._hilfen import lies_abrechnung
from src.agents.fallstrom.gen_abrechnung import GenAbrechnung
from src.core import llm as llm_modul
from src.core.messages import StepResult, Task
from src.core.runner import resolve_class
from tests.conftest import Net, make_ctx, wait_for

ANZAHL = 1000
ART = {
    "abr-ebm-pruefer": "unbekannte_ziffer",
    "abr-diagnose-pflicht": "diagnose_fehlt",
    "abr-doppelabrechnung": "doppelabrechnung",
    "abr-ausschluesse": "ausschluss",
}
NAMEN = tuple(ART)
TAG1, TAG2, TAG3 = "2025-10-06", "2025-10-20", "2025-11-03"
_laufend = itertools.count(1)


# -- Hilfen (auch für die vier Testdateien der Agenten) --------------------------------------
async def schnelles_modell(ctx) -> None:
    """Der Token-Bucket (5 Aufrufe/s) würde viele Mock-Aufrufe bremsen; hier geht es nicht um ihn."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # Obergrenze des Kerns für den Test anheben
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def zeile(ziffer: Any, datum: Any = TAG1, anzahl: Any = 1) -> dict[str, Any]:
    return {"ziffer": ziffer, "datum": datum, "anzahl": anzahl}


def fall(leistungen: list[Any], diagnosen: Any = (), **weitere: Any) -> dict[str, Any]:
    """Synthetischer Abrechnungsfall in der Form des Generators."""
    return {
        "synthetisch": True,
        "quartal": "2025-Q4",
        "fachrichtung_code": "KARD",
        "standort_code": "S01",
        "geburtsjahr": 1970,
        "alter": 55,
        "geschlecht": "m",
        "leistungen": list(leistungen),
        "diagnosen": list(diagnosen) if isinstance(diagnosen, list | tuple) else diagnosen,
        "pseudonym": "SYN-P-ABR-999999",
        "freitext": "Kardiologie, Quartal 2025-Q4. Patient, 55 Jahre. Kontakte an zwei Tagen.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
        **weitere,
    }


def baue(ctx, name: str):
    cls, ist_stub = resolve_class(ctx.registry.get(name))
    assert not ist_stub
    return cls(ctx, ctx.registry.get(name))


async def laufe(ctx, name: str, payload: Any, agent=None) -> StepResult:
    """Legt den Fall an, ruft `handle` und validiert wie die Basisklasse gegen das Ausgabemodell."""
    case_id = f"ABR-T{next(_laufend):05d}"
    assert ctx.store.create_case(case_id, "abrechnung", "trace", payload, ctx.clock.now(), "test")
    agent = agent or baue(ctx, name)
    ergebnis = await agent.handle(
        Task(case_id=case_id, trace_id="trace", playbook="test", step=f"0:{name}", agent=name)
    )
    ergebnis.data = agent.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    return ergebnis


def funde(ergebnis: StepResult) -> list[tuple[str, tuple[str, ...]]]:
    return [(f["art"], tuple(f["ziffern"])) for f in ergebnis.data["fehler"]]


def modell_sagt(monkeypatch, name: str, antwort: Any) -> list[llm_modul.LLMRequest]:
    """Ersetzt den Mock des Agenten durch eine feste (abweichende) Antwort. Gibt die Liste zurück, in der
    die Anfragen ans Modell landen."""
    anfragen: list[llm_modul.LLMRequest] = []
    original = llm_modul._MOCKS[name]

    def handler(req: llm_modul.LLMRequest) -> Any:
        anfragen.append(req)
        if antwort is None:
            return original(req)
        return antwort(original(req)) if callable(antwort) else antwort

    monkeypatch.setitem(llm_modul._MOCKS, name, handler)
    return anfragen


# -- Fall lesen ------------------------------------------------------------------------------
def test_lies_abrechnung_meldet_ungueltiges_ohne_rohwerte():
    geheim = "Mustrid Musterfeld 0000 5551234"
    gelesen = lies_abrechnung(
        fall(
            [
                zeile("91000"),
                zeile(geheim),
                zeile(91010),
                zeile("91010", "06.10.2025"),
                zeile("91010", TAG1, 0),
                zeile("91010", TAG1, True),
                "keine Zeile",
                zeile(" 91011 ", TAG2, 2),
            ],
            ["I25.9", geheim, 7, "I25.9"],
        )
    )
    assert [(z.ziffer, z.datum, z.anzahl) for z in gelesen.zeilen] == [("91000", TAG1, 1), ("91011", TAG2, 2)]
    assert gelesen.diagnosen == ["I25.9"] and gelesen.zeilen_gesamt == 8
    # Je Kennung und Art des Grunds ein Eintrag: Zeile 2, Zeile 3, 91010 (Datum), 91010 (Anzahl), Zeile 7
    assert [e["ziffer"] for e in gelesen.nicht_pruefbar] == [
        "Zeile 2",
        "Zeile 3",
        "91010",
        "91010",
        "Zeile 7",
    ]
    assert gelesen.offen == ["91010"] and gelesen.alle_ziffern() == ["91000", "91010", "91011"]
    assert [e["ziffer"] for e in gelesen.diagnose_hinweise] == ["Diagnose 2", "Diagnose 3"]
    assert not gelesen.fall_offen
    assert geheim not in json.dumps([gelesen.nicht_pruefbar, gelesen.diagnose_hinweise], ensure_ascii=False)
    assert geheim not in gelesen.als_block(mit_diagnosen=True)


@pytest.mark.parametrize("payload", [None, [], "text", {}, {"leistungen": "x", "diagnosen": 3}])
def test_lies_abrechnung_wirft_nie(payload):
    gelesen = lies_abrechnung(payload)
    assert gelesen.zeilen == [] and gelesen.nicht_pruefbar and gelesen.fall_offen


# -- Soll-Vergleich über Generator-Fälle -----------------------------------------------------
async def messung(ctx, anzahl: int) -> dict[str, Any]:
    await schnelles_modell(ctx)
    gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    agenten = {name: baue(ctx, name) for name in NAMEN}
    je_art = {art: Counter(soll=0, erkannt=0, verfehlt=0, fehlalarm=0) for art in ART.values()}
    gesamt = Counter()
    for index in range(1, anzahl + 1):
        entwurf = await gen.build(index, gen.rng_for(index))
        case_id = gen.case_id_for(index)
        ctx.store.create_case(case_id, "abrechnung", "trace", entwurf.payload, ctx.clock.now(), "test")
        fund_im_fall = False
        for name, agent in agenten.items():
            art = ART[name]
            ergebnis = await agent.handle(
                Task(case_id=case_id, trace_id="trace", playbook="test", step=f"0:{name}", agent=name)
            )
            data = agent.output_model.model_validate(ergebnis.data).model_dump(mode="json")
            ist = {(f["art"], tuple(f["ziffern"])) for f in data["fehler"]}
            soll = {(e["art"], tuple(e["ziffern"])) for e in entwurf.soll["fehler"] if e["art"] == art}
            zahlen = je_art[art]
            zahlen["soll"] += len(soll)
            zahlen["erkannt"] += len(ist & soll)
            zahlen["verfehlt"] += len(soll - ist)
            zahlen["fehlalarm"] += len(ist - soll)
            gesamt["verworfen"] += len(data["verworfen"])
            gesamt["outcome_nicht_ok"] += ergebnis.outcome != "ok"
            fund_im_fall = fund_im_fall or bool(ist)
        fehlerfrei = not entwurf.soll["fehler"]
        gesamt["fehlerfrei"] += fehlerfrei
        gesamt["fehlerfrei_mit_fund"] += fehlerfrei and fund_im_fall
        # Fälle, deren Soll nur Fehlerarten von B23 enthält (alter, geschlecht), bleiben bei B22 ohne Fund
        nur_b23 = bool(entwurf.soll["fehler"]) and all(e["art"] not in je_art for e in entwurf.soll["fehler"])
        gesamt["nur_alter_geschlecht"] += nur_b23
        gesamt["nur_alter_geschlecht_mit_fund"] += nur_b23 and fund_im_fall
    return {"faelle": anzahl, **dict(gesamt), "je_art": {art: dict(z) for art, z in je_art.items()}}


async def test_soll_vergleich_ueber_generator_faelle(ctx):
    zahlen = await messung(ctx, ANZAHL)
    print("\nB22-MESSUNG " + json.dumps(zahlen, ensure_ascii=False, sort_keys=True))
    assert zahlen["faelle"] >= 500
    for art, z in zahlen["je_art"].items():
        assert z["soll"] >= 1, f"{art}: kein Gold-Fall in der Stichprobe"
        assert z["erkannt"] == z["soll"] and z["verfehlt"] == 0, f"{art}: {z}"
        assert z["fehlalarm"] == 0, f"{art}: {z}"
    assert zahlen["fehlerfrei"] > 0 and zahlen["fehlerfrei_mit_fund"] == 0
    assert zahlen["nur_alter_geschlecht_mit_fund"] == 0
    assert zahlen["verworfen"] == 0 and zahlen["outcome_nicht_ok"] == 0


# -- Lauf im Netz mit einem nur im Test angelegten Playbook ----------------------------------
PLAYBOOK = """\
name: b22_abrechnung_test
version: 1
description: Nur für den Test von B22. Die vier Prüfschritte aus abrechnung_quartal, ohne die Schritte anderer.
trigger: case.type == "abrechnung"
human_review: false
steps:
  - agent: abr-ebm-pruefer
  - agent: abr-diagnose-pflicht
  - agent: abr-doppelabrechnung
  - agent: abr-ausschluesse
"""


@pytest.fixture
async def netz(settings, redis, tmp_path):
    ordner = tmp_path / "playbooks"
    ordner.mkdir()
    shutil.copy(Path(settings.playbook_dir) / "schema.json", ordner / "schema.json")
    (ordner / "b22_abrechnung_test.yaml").write_text(PLAYBOOK, encoding="utf-8")
    eigene = type(settings)(**{**settings.__dict__, "playbook_dir": str(ordner)})
    ctx = make_ctx(eigene, redis)
    await schnelles_modell(ctx)
    netz = Net(ctx)
    await netz.start()
    yield netz
    await netz.stop()
    ctx.store.close()


def _status(ctx, case_id: str) -> str | None:
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def test_lauf_im_netz_mit_testplaybook(netz):
    ctx = netz.ctx
    # Vier Fehlerarten in einem Fall, dazu eine unbekannte Ziffer, die keine Prüfung abbricht.
    payload = fall(
        [
            zeile("91000", TAG1),
            zeile("91000", TAG2),  # Höchstzahl 1 je Quartal
            zeile("91010", TAG1),
            zeile("91011", TAG1),  # Ausschluss mit 91010 am selben Tag
            zeile("91020", TAG2),  # Diagnosepflicht, keine passende Diagnose
            zeile("99001", TAG2),  # unbekannt
        ],
        ["I20.9"],
    )
    case_id = await ctx.new_case("abrechnung", payload, "test")
    await wait_for(lambda: _status(ctx, case_id) == "abgeschlossen")
    schritte = ctx.store.get_steps(case_id)
    assert [s["step"] for s in schritte] == [f"{i}:{name}" for i, name in enumerate(NAMEN)]
    assert all(s["outcome"] == "ok" and s["attempts"] == 1 for s in schritte)
    ergebnisse = ctx.store.get_results(case_id)
    assert ergebnisse["abr-ebm-pruefer"]["fehler"] == [{"art": "unbekannte_ziffer", "ziffern": ["99001"]}]
    assert ergebnisse["abr-ebm-pruefer"]["bekannte_ziffern"] == ["91000", "91010", "91011", "91020"]
    assert ergebnisse["abr-diagnose-pflicht"]["fehler"] == [{"art": "diagnose_fehlt", "ziffern": ["91020"]}]
    assert ergebnisse["abr-doppelabrechnung"]["fehler"] == [{"art": "doppelabrechnung", "ziffern": ["91000"]}]
    assert ergebnisse["abr-ausschluesse"]["fehler"] == [{"art": "ausschluss", "ziffern": ["91010", "91011"]}]
    aufrufe = ctx.store.query("SELECT agent, status FROM llm_calls WHERE case_id=?", (case_id,))
    assert sorted(a["agent"] for a in aufrufe) == sorted(NAMEN)
    assert {a["status"] for a in aufrufe} == {"ok"}
    assert ctx.store.query("SELECT * FROM dead_letter") == []
