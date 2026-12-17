"""B27 Schwerpunkt 7: harte Regeln für `src/agents/abrechnung/`.

Fallinhalt nur über `case_data`; kein `temperature`/`top_p`/`top_k`; kein SDK-Import; Mock-Handler lesen weder
Gold noch Soll noch Marker; Zeit nur über die simulierte Uhr; keine PII in Modellaufrufen (wie zugesagt).
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from tests._b27.hilfen_b27 import KETTE, TAG1, TAG2, anfrage_text, fall, kette, modell, schnell, zeile

from src.agents.fallstrom.gen_abrechnung import GenAbrechnung
from src.core import llm as llm_modul
from src.core.config import ROOT

ORDNER = Path(ROOT) / "src" / "agents" / "abrechnung"
PROMPTS = Path(ROOT) / "src" / "agents" / "prompts"
MODULE = sorted(p for p in ORDNER.glob("*.py") if p.name != "__init__.py")


def test_es_gibt_die_erwarteten_module():
    assert len(MODULE) == 10, [p.name for p in MODULE]


@pytest.mark.parametrize("pfad", MODULE, ids=lambda p: p.name)
def test_keine_sampling_parameter_kein_sdk_keine_nebenlaeufe(pfad):
    quelle = pfad.read_text(encoding="utf-8")
    baum = ast.parse(quelle)
    importe = set()
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Import):
            importe |= {alias.name.split(".")[0] for alias in knoten.names}
        elif isinstance(knoten, ast.ImportFrom) and knoten.module:
            importe.add(knoten.module.split(".")[0])
    assert not importe & {"anthropic", "openai", "httpx", "requests", "urllib", "socket", "aiohttp"}, importe
    assert not importe & {"threading", "multiprocessing", "subprocess", "concurrent", "os", "random"}, importe
    for wort in ("temperature", "top_p", "top_k"):
        assert wort not in quelle
    # Schlüsselwörter jedes Aufrufs: nichts, was nach Sampling aussieht
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Call):
            assert not {kw.arg for kw in knoten.keywords} & {"temperature", "top_p", "top_k", "seed"}
    assert "create_task" not in quelle and "asyncio" not in importe


@pytest.mark.parametrize("pfad", MODULE, ids=lambda p: p.name)
def test_mock_und_agent_lesen_weder_gold_noch_soll_noch_marker(pfad):
    quelle = pfad.read_text(encoding="utf-8")
    ohne_kommentare = "\n".join(
        zeile_.split("#")[0] for zeile_ in ast.unparse(ast.parse(quelle)).splitlines()
    )  # ast.unparse entfernt Kommentare; Docstrings bleiben
    ohne_docstrings = re.sub(r'""".*?"""|\'\'\'.*?\'\'\'', "", ohne_kommentare, flags=re.S)
    for wort in ("read_gold", "gold_path", "append_gold", "marker", "fallstrom", '"soll"', "'soll'", ".soll"):
        assert wort not in ohne_docstrings, f"{pfad.name}: {wort}"


@pytest.mark.parametrize("pfad", MODULE, ids=lambda p: p.name)
def test_zeit_nur_ueber_die_simulierte_uhr(pfad):
    """Fachliche Zeit kommt aus `self.ctx.clock`. Erlaubt bleibt `time.time()` als echter Zeitstempel eines
    Ereignisses (`ts_real`), wie es der Bus selbst setzt."""
    baum = ast.parse(pfad.read_text(encoding="utf-8"))
    verstoesse = []
    for knoten in ast.walk(baum):
        if not isinstance(knoten, ast.Call):
            continue
        text = ast.unparse(knoten.func)
        if text in (
            "datetime.now",
            "datetime.utcnow",
            "date.today",
            "datetime.today",
            "time.monotonic",
            "time.sleep",
        ):
            verstoesse.append((text, knoten.lineno))
        if text == "time.time":
            verstoesse.append((text, knoten.lineno))
    erlaubt = [v for v in verstoesse if v[0] == "time.time" and pfad.name == "abr_quartals_aggregator.py"]
    assert [v for v in verstoesse if v not in erlaubt] == []
    if erlaubt:  # genau die eine Stelle: ts_real des Ereignisses
        zeilen = pfad.read_text(encoding="utf-8").splitlines()
        assert all("ts_real" in zeilen[nr - 1] for _t, nr in erlaubt)


def test_ereignis_des_aggregators_geht_ueber_den_bus(ctx):
    """CLAUDE.md: Verteilung nur über den Bus. Der Abschluss schreibt mit `xadd` direkt in den Ereignisstrom
    (in der Transaktion mit der Marke). Erwartung: kein direkter Zugriff auf den Strom außerhalb des Kerns."""
    quelle = (ORDNER / "abr_quartals_aggregator.py").read_text(encoding="utf-8")
    assert ".xadd(" not in quelle, "direktes xadd auf den Ereignisstrom, am Bus vorbei"


@pytest.mark.parametrize("name", KETTE)
def test_prompt_hat_pflichtsatz_und_keinen_fallinhalt(name):
    text, version = llm_modul.load_prompt(name)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    assert "{" not in text.replace("{ziffer, grund}", ""), (
        "Platzhalter im Prompt deuten auf eingesetzten Fallinhalt"
    )
    for wort in ("temperature", "top_p", "top_k"):
        assert wort not in text
    assert "medizinisch" in text  # keine medizinische Entscheidung
    assert not re.search(r"SYN-P-|\b9[0-9]{4}\b", text), (
        "Prompt nennt Kennungen aus der Wissensbasis oder ein Pseudonym"
    )


async def test_fallinhalt_nur_ueber_case_data(ctx, monkeypatch):
    """`system` ist der Prompt aus der Datei, `instruction` ein fester Text: beides gleich für zwei völlig
    verschiedene Fälle. Unterschiede stehen nur in `case_data`."""
    await schnell(ctx)
    anfragen = {name: modell(monkeypatch, name, None) for name in KETTE}
    await kette(ctx, fall([zeile("90010"), zeile("90011"), zeile("99001", TAG2)], ["E11.9"]))
    await kette(
        ctx,
        fall(
            [zeile("96000"), zeile("90110", TAG2, 3)],
            ["X99.9"],
            geburtsjahr=2010,
            geschlecht="w",
            quartal="2026-Q1",
        ),
    )
    for name, liste in anfragen.items():
        assert len(liste) == 2, name
        a, b = liste
        assert a.system == b.system == llm_modul.load_prompt(name)[0]
        assert a.instruction == b.instruction
        assert a.knowledge == b.knowledge and a.knowledge
        assert a.case_data != b.case_data
        for wert in ("90010", "96000", "99001", "E11.9", "X99.9", "2026-Q1", "2025-Q4", "SYN-P"):
            assert wert not in a.system + a.instruction + b.instruction, (name, wert)
        assert a.tier == ctx.registry.get(name).tier or a.tier == "worker"
        for req in liste:
            for wert in req.case_data.values():
                json.loads(wert)  # jeder Datenblock ist JSON, kein freier Text


async def test_keine_pii_in_modellaufrufen_ueber_200_generatorfaelle(ctx, monkeypatch):
    """Zugesagt (STAND T45/T46): Modellaufrufe bekommen weder Freitext noch Pseudonym noch Geburtsjahr."""
    await schnell(ctx)
    anfragen = {name: modell(monkeypatch, name, None) for name in KETTE}
    gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    faelle = []
    for index in range(1, 201):
        entwurf = await gen.build(index, gen.rng_for(index))
        faelle.append(entwurf.payload)
        await kette(ctx, entwurf.payload)
    verstoesse = []
    for name, liste in anfragen.items():
        assert len(liste) == 200, name
        for payload, req in zip(faelle, liste, strict=True):
            text = anfrage_text(req)
            if payload["pseudonym"] in text or "SYN-P-" in text:
                verstoesse.append((name, "pseudonym"))
            if payload["freitext"][:40] in text:
                verstoesse.append((name, "freitext"))
            # Ein Geburtsjahr, das zugleich das Jahr des Quartals ist, steht zwangsläufig im Datenblock.
            im_quartal = str(payload["geburtsjahr"]) == payload["quartal"][:4]
            if not im_quartal and re.search(rf"(?<!\d){payload['geburtsjahr']}(?!\d)", text):
                verstoesse.append((name, "geburtsjahr"))
            if "eingang_sim" in text or payload["eingang_sim"] in text:
                verstoesse.append((name, "eingang"))
    print(
        f"\nB27-PII aufrufe={sum(len(v) for v in anfragen.values())} verstoesse={len(verstoesse)} {sorted(set(verstoesse))}"
    )
    assert verstoesse == []


async def test_alter_und_quartal_zusammen_ergeben_das_geburtsjahr(ctx, monkeypatch):
    """Beobachtung zur Zusage „kein Geburtsjahr im Modellaufruf“: `abr-alters-geschlecht` schickt Alter und
    Quartal. Daraus folgt das Geburtsjahr. Erwartung im strengen Sinn: Das Modell bekommt das Alter nicht
    zusammen mit dem Jahr (es formuliert nur; die Gründe des Tools nennen das Alter ohnehin)."""
    anfragen = modell(monkeypatch, "abr-alters-geschlecht", None)
    await kette(ctx, fall([zeile("90102")], geburtsjahr=1958), agenten=("abr-alters-geschlecht",))
    fakten = json.loads(anfragen[0].case_data["abrechnung"])
    berechenbar = fakten.get("alter") is not None and fakten.get("quartal")
    assert not berechenbar, f"Geburtsjahr folgt aus quartal={fakten['quartal']} und alter={fakten['alter']}"


async def test_ergebnisse_enthalten_keine_pii(ctx):
    await schnell(ctx)
    payload = fall(
        [zeile("90110", TAG1), zeile("96000", TAG2)],
        pseudonym="SYN-P-ABR-424242",
        geburtsjahr=1957,
        freitext="Abrechnung Quartal 2025-Q4. Rückruf erbeten unter 0000 5550142, Erika Beispielfrau, geb. 03.04.1957.",
    )
    e = await kette(ctx, payload)
    alles = json.dumps({k: e[k] for k in KETTE}, ensure_ascii=False)
    for wert in ("SYN-P-ABR-424242", "1957", "5550142", "Beispielfrau", "Rückruf"):
        assert wert not in alles, wert


def test_registry_fuehrt_die_agenten_wie_im_vertrag(ctx):
    for name in KETTE:
        spec = ctx.registry.get(name)
        assert spec.kind == "llm" and spec.tier == "worker", name
        assert llm_modul.has_mock(name), name
    assert not llm_modul.has_mock("abr-quartals-aggregator")


def test_modell_ids_nur_ueber_umgebungsvariablen():
    for pfad in MODULE:
        quelle = pfad.read_text(encoding="utf-8")
        assert not re.search(r"claude-|MODEL_WORKER|MODEL_CRITIC|MODEL_ORCHESTRATOR|gpt-", quelle), pfad.name
