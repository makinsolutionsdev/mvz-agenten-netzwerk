"""Testhilfen der drei Kritiker von B42 (T61).

`durchlauf` lässt einen Fall in der Reihenfolge des Playbooks durch die echten Fachagenten laufen (Mock),
direkt über `handle`, ohne Bus. Fremde Kritiker (`krit-*` außer den genannten) werden übersprungen: Sie
sind nicht Gegenstand der Messung und in diesem Worktree Stubs. Der Lauf endet wie im Netz beim ersten
Schritt, der nicht `ok` liefert (Rückfrage oder Eskalation: Der Kritiker sieht den Fall dann nicht).
"""

from __future__ import annotations

import ast
import copy
import dataclasses
from pathlib import Path
from typing import Any

from src.agents.fallstrom import gen_abrechnung, gen_ueberweisung_diktat
from src.core.config import ROOT
from src.core.messages import StepResult, Task
from src.core.playbook import load_playbooks
from src.core.registry import resolve_class
from tests.conftest import make_ctx

PLAYBOOK = {
    "ueberweisung": "ueberweisung_standard",
    "arztbrief": "arztbrief_standard",
    "abrechnung": "abrechnung_quartal",
}
VERBOTENE_IMPORTE = (
    "src.agents.eingang",
    "src.agents.ueberweisung",
    "src.agents.arztbrief",
    "src.agents.abrechnung",
    "src.agents.fallstrom",
)
INJECTIONS = gen_ueberweisung_diktat.INJECTIONS


def kontext(settings, redis):
    """Eigener Kontext mit großem Tagesbudget: Die Messungen machen einige tausend Mock-Aufrufe.
    Jede Testdatei bindet das als Fixture `kctx` ein (`yield from kontext(settings, redis)`)."""
    context = make_ctx(dataclasses.replace(settings, daily_budget_usd=100000.0), redis)
    yield context
    context.store.close()


async def schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def agent(ctx, name: str):
    cache = ctx.extras.setdefault("b42_agenten", {})
    if name not in cache:
        cls, ist_stub = resolve_class(ctx.registry.get(name))
        assert not ist_stub, f"{name} läuft als Stub"
        cache[name] = cls(ctx, ctx.registry.get(name))
    return cache[name]


def schritte(ctx, playbook: str) -> list[str]:
    cache = ctx.extras.setdefault("b42_playbooks", {})
    if not cache:
        cache.update(load_playbooks(str(ROOT / "playbooks"), ctx.registry.names()))
    return [step.agent for step in cache[playbook].steps]


def task_fuer(ctx, case_id: str, playbook: str, name: str) -> Task:
    index = schritte(ctx, playbook).index(name)
    return Task(
        case_id=case_id, trace_id=f"t-{case_id}", playbook=playbook, step=f"{index}:{name}", agent=name
    )


async def rufe(ctx, case_id: str, playbook: str, name: str, speichern: bool = True) -> StepResult:
    """Ruft `handle` des echten Agenten, validiert wie die Basisklasse und speichert das Ergebnis."""
    ag = agent(ctx, name)
    task = task_fuer(ctx, case_id, playbook, name)
    result = await ag.handle(task)
    assert isinstance(result, StepResult)
    if ag.output_model is not None:
        result.data = ag.output_model.model_validate(result.data).model_dump(mode="json")
    if speichern:
        ctx.store.save_step(
            case_id,
            task.step,
            name,
            result.outcome,
            result.data,
            finished_sim=ctx.clock.now(),
            note=result.note,
        )
    return result


async def durchlauf(
    ctx, case_type: str, payload: dict[str, Any], case_id: str, bis: str, kritiker: tuple[str, ...] = ()
) -> dict[str, StepResult]:
    """Legt den Fall an und lässt die Schritte des Playbooks vor `bis` laufen (ohne `bis` selbst)."""
    playbook = PLAYBOOK[case_type]
    assert ctx.store.create_case(
        case_id, case_type, f"t-{case_id}", copy.deepcopy(payload), ctx.clock.now(), "test"
    )
    ergebnisse: dict[str, StepResult] = {}
    for name in schritte(ctx, playbook):
        if name == bis:
            break
        if name.startswith("krit-") and name not in kritiker:
            continue
        ergebnisse[name] = await rufe(ctx, case_id, playbook, name)
        if ergebnisse[name].outcome != "ok":
            break
    return ergebnisse


def erreicht(ctx, ergebnisse: dict[str, StepResult], case_type: str, bis: str) -> bool:
    """Kam der Fall bis zum Schritt `bis` (alle Schritte davor `ok`)?"""
    davor = [
        name
        for name in schritte(ctx, PLAYBOOK[case_type])[: schritte(ctx, PLAYBOOK[case_type]).index(bis)]
        if not name.startswith("krit-") or name in ergebnisse
    ]
    return all(name in ergebnisse and ergebnisse[name].outcome == "ok" for name in davor)


def verfaelsche(ctx, case_id: str, name: str, aendern) -> dict[str, Any]:
    """Ersetzt das gespeicherte Ergebnis eines Fachagenten durch eine gezielt verfälschte Fassung
    (über `ctx.store.save_step`, wie im Vertrag verlangt). `aendern(data)` verändert die Kopie."""
    zeile = next(s for s in ctx.store.get_steps(case_id) if s["agent"] == name)
    data = copy.deepcopy(ctx.store.get_results(case_id)[name])
    aendern(data)
    ctx.store._exec("DELETE FROM steps WHERE case_id=? AND step=?", (case_id, zeile["step"]))
    assert ctx.store.save_step(case_id, zeile["step"], name, "ok", data, finished_sim=ctx.clock.now())
    return data


async def gen_faelle(ctx, case_type: str, anzahl: int, start: int = 1) -> list[tuple[int, Any]]:
    """Die ersten `anzahl` Generator-Fälle des Typs ab Fallnummer `start`: (Nummer, Entwurf)."""
    if case_type == "abrechnung":
        gen = gen_abrechnung.AGENT(ctx, ctx.registry.get(gen_abrechnung.AGENT_NAME))
    else:
        gen = gen_ueberweisung_diktat.AGENT(ctx, ctx.registry.get(gen_ueberweisung_diktat.AGENT_NAME))
    faelle = []
    nummer = start
    while len(faelle) < anzahl:
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        if entwurf.case_type == case_type:
            faelle.append((nummer, entwurf))
        nummer += 1
    return faelle


async def fall_bis(ctx, case_type: str, bedingung, bis: str, praefix: str, bis_nummer: int = 600):
    """Erster Generator-Fall des Typs, dessen Entwurf `bedingung` erfüllt und der im Mock bis zum Schritt
    `bis` kommt. Gibt (case_id, Entwurf) zurück; die Schritte davor sind gespeichert."""
    for nummer, entwurf in await gen_faelle(ctx, case_type, bis_nummer):
        if not bedingung(entwurf):
            continue
        case_id = f"{praefix}-{nummer}"
        ergebnisse = await durchlauf(ctx, case_type, entwurf.payload, case_id, bis)
        if erreicht(ctx, ergebnisse, case_type, bis):
            return case_id, entwurf
    raise AssertionError("kein passender Generatorfall")


def modell_antwort(monkeypatch, agent_name: str, antwort: dict[str, Any]) -> None:
    """Ersetzt den Mock-Handler eines Kritikers für einen Test (simuliert ein anderes Modellverhalten)."""
    import importlib

    from src.core import llm

    # Erst das Modul laden: Sein `register_mock` beim Import würde den Ersatz sonst überschreiben.
    importlib.import_module(f"src.agents.kritiker.{agent_name.replace('-', '_')}")
    monkeypatch.setitem(llm._MOCKS, agent_name, lambda req: copy.deepcopy(antwort))


def importe(datei: Path) -> set[str]:
    """Alle importierten Namen einer Datei (AST); `from x import y` zählt als `x.y`."""
    baum = ast.parse(datei.read_text(encoding="utf-8"))
    namen: set[str] = set()
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Import):
            namen.update(alias.name for alias in knoten.names)
        elif isinstance(knoten, ast.ImportFrom):
            assert knoten.level == 0, "relative Importe sind nicht erlaubt"
            namen.update(f"{knoten.module}.{alias.name}" for alias in knoten.names)
    return namen


def pruefe_importe(datei: Path) -> None:
    """Der Kritiker ist nie Autor: nichts aus den Fachgruppen, auch keine Hilfsdateien."""
    for name in importe(datei):
        assert not name.startswith(VERBOTENE_IMPORTE), f"{datei.name} importiert {name}"
        if name.startswith("src."):
            assert name.startswith(
                (
                    "src.agents.kritiker._basis",
                    "src.agents.kritiker._b42",
                    "src.agents.datenschutz.muster",
                    "src.knowledge.tools",
                    "src.knowledge.regeln",
                    "src.knowledge",
                    "src.core",
                )
            ), f"{datei.name} importiert {name}"


class Lauscher:
    """Schneidet die Modellaufrufe eines Agenten mit (alles, was an das Modell geht)."""

    def __init__(self, ctx, monkeypatch, agent_name: str) -> None:
        self.aufrufe: list[dict[str, Any]] = []
        original = ctx.llm.call

        async def call(**kwargs):
            if kwargs.get("agent") == agent_name:
                self.aufrufe.append(kwargs)
            return await original(**kwargs)

        monkeypatch.setattr(ctx.llm, "call", call)

    def text(self) -> str:
        import json

        return json.dumps(
            [
                {k: v for k, v in aufruf.items() if k in ("system", "instruction", "case_data", "knowledge")}
                for aufruf in self.aufrufe
            ],
            ensure_ascii=False,
        )
