"""Eigene Bausteine des Prüfers B46 (Phase 4, Kritiker und Steuerung).

Unabhängig von den Testhilfen der Autoren gebaut: Fälle aus den Generatoren, Schritte eines Playbooks der
Reihe nach direkt über `handle` (wie die Engine: Ergebnis validieren und speichern), Ergebnisse gezielt
verfälschen (über `ctx.store.save_step`) und Modellaufrufe mitschneiden (Mock-Handler umhüllt).
"""

from __future__ import annotations

import copy
import json
from typing import Any

from src.core import llm as llm_mod
from src.core import messages as m
from src.core.messages import StepResult, Task
from src.core.playbook import load_playbooks
from src.core.registry import resolve_class

PLAYBOOK = {
    "termin": "termin_standard",
    "ueberweisung": "ueberweisung_standard",
    "arztbrief": "arztbrief_standard",
    "abrechnung": "abrechnung_quartal",
}
GENERATOR = {
    "termin": "gen-termin",
    "ueberweisung": "gen-ueberweisung-diktat",
    "arztbrief": "gen-ueberweisung-diktat",
    "abrechnung": "gen-abrechnung",
}


async def schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def instanz(ctx, name: str):
    cache = ctx.extras.setdefault("b46_agenten", {})
    if name not in cache:
        cls, stub = resolve_class(ctx.registry.get(name))
        assert not stub, f"{name} läuft als Stub"
        cache[name] = cls(ctx, ctx.registry.get(name))
    return cache[name]


def schritte(ctx, playbook: str) -> list[str]:
    cache = ctx.extras.setdefault("b46_playbooks", {})
    if not cache:
        cache.update(load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    return [s.agent for s in cache[playbook].steps]


def task(ctx, case_id: str, playbook: str, name: str) -> Task:
    index = schritte(ctx, playbook).index(name)
    return Task(
        case_id=case_id, trace_id=f"t-{case_id}", playbook=playbook, step=m.step_id(index, name), agent=name
    )


async def rufe(ctx, case_id: str, playbook: str, name: str, speichern: bool = True) -> StepResult:
    ag = instanz(ctx, name)
    t = task(ctx, case_id, playbook, name)
    res = await ag.handle(t)
    assert isinstance(res, StepResult)
    if ag.output_model is not None:
        res.data = ag.output_model.model_validate(res.data).model_dump(mode="json")
    if speichern:
        ctx.store.save_step(
            case_id, t.step, name, res.outcome, res.data, finished_sim=ctx.clock.now(), note=res.note
        )
    return res


async def generator_faelle(ctx, typ: str, anzahl: int, start: int = 1, bedingung=None):
    """(case_id, Entwurf) der ersten `anzahl` Fälle des Typs ab Nummer `start` (nicht angelegt)."""
    gen = instanz(ctx, GENERATOR[typ])
    out = []
    i = start
    while len(out) < anzahl and i < start + 5000:
        entwurf = await gen.build(i, gen.rng_for(i))
        if entwurf.case_type == typ and (bedingung is None or bedingung(entwurf)):
            out.append((f"B46-{typ[:3].upper()}-{i}", entwurf))
        i += 1
    return out


async def bis_vor(ctx, typ: str, case_id: str, payload: dict, ziel: str, alle: bool = False):
    """Legt den Fall an und lässt die Schritte vor `ziel` laufen. Ohne `alle` endet die Kette wie in der
    Engine beim ersten Schritt, der nicht `ok` liefert. Gibt (erreicht, Ergebnisse) zurück."""
    playbook = PLAYBOOK[typ]
    assert ctx.store.create_case(
        case_id, typ, f"t-{case_id}", copy.deepcopy(payload), ctx.clock.now(), "test"
    )
    gelaufen: dict[str, StepResult] = {}
    for name in schritte(ctx, playbook):
        if name == ziel:
            return True, gelaufen
        gelaufen[name] = await rufe(ctx, case_id, playbook, name)
        if gelaufen[name].outcome != "ok" and not alle:
            return False, gelaufen
    raise AssertionError(ziel)


async def erster_fall(ctx, typ: str, ziel: str, bedingung=None, start: int = 1, alle: bool = False):
    """Erster Generator-Fall (ab `start`), der `bedingung` erfüllt und `ziel` erreicht."""
    gen = instanz(ctx, GENERATOR[typ])
    for i in range(start, start + 1500):
        entwurf = await gen.build(i, gen.rng_for(i))
        if entwurf.case_type != typ or (bedingung is not None and not bedingung(entwurf)):
            continue
        case_id = f"B46-{typ[:3].upper()}-{i}"
        if ctx.store.get_case(case_id) is not None:
            continue
        erreicht, _ = await bis_vor(ctx, typ, case_id, entwurf.payload, ziel, alle=alle)
        if erreicht:
            return case_id, entwurf
    raise AssertionError("kein passender Fall")


def verfaelsche(ctx, case_id: str, playbook: str, name: str, aendern) -> dict[str, Any]:
    """Speichert eine verfälschte Fassung des Ergebnisses als jüngeren Schritt desselben Agenten."""
    alt = ctx.store.get_results(case_id)[name]
    data = copy.deepcopy(alt)
    aendern(data)
    index = schritte(ctx, playbook).index(name)
    neu = m.step_id(index, name, f"b46v{len(ctx.store.get_steps(case_id))}")
    assert ctx.store.save_step(case_id, neu, name, "ok", data, finished_sim=ctx.clock.now())
    assert ctx.store.get_results(case_id)[name] == data
    return data


def arten(res: StepResult) -> set[str]:
    return {b["art"] for b in res.data["befunde"]}


class Lauscher:
    """Schneidet jeden LLMRequest eines Agenten mit (Mock-Handler umhüllt); optional andere Antwort."""

    def __init__(self, monkeypatch, name: str, antwort=None) -> None:
        self.anfragen: list[llm_mod.LLMRequest] = []
        original = llm_mod._MOCKS[name]

        def handler(req):
            self.anfragen.append(req)
            return copy.deepcopy(antwort(req)) if antwort is not None else original(req)

        monkeypatch.setitem(llm_mod._MOCKS, name, handler)

    def alles(self) -> str:
        teile: list[str] = []
        for req in self.anfragen:
            teile += [
                req.system,
                req.instruction,
                req.knowledge or "",
                json.dumps(req.case_data, ensure_ascii=False),
            ]
            teile += list(req.case_data.values())
        return "\n".join(teile)

    def ausserhalb_case_data(self) -> str:
        return "\n".join(f"{r.system}\n{r.instruction}\n{r.knowledge or ''}" for r in self.anfragen)
