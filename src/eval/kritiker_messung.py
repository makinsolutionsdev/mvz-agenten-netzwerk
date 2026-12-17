"""Messung der Kritiker-Befundquote: verfälschte und unverfälschte Autor-Ergebnisse vor den Kritiker legen.

Grundlage sind Fälle aus dem ersten Lauf der Eval, die im Netz bis zum Schritt des Kritikers gekommen sind.
Je Grundfall entstehen zwei Proben in einem eigenen Speicher (ohne laufende Engine):
- unverfälscht: die Ergebnisse der Schritte vor dem Kritiker, wie die Fachagenten sie geliefert haben,
- verfälscht: dieselben Ergebnisse mit genau einer Verfälschung aus dem Katalog (reihum; nicht anwendbare
  werden übersprungen).
Die Ergebnisse werden wie im Vertrag über `store.save_step` abgelegt, dann wird `handle()` des Kritikers
aufgerufen. Das Ergebnis muss dem Vertrag entsprechen (`KritikerErgebnis`; `reject` genau bei Befund), sonst
zählt die Probe als Fehler des Kritikers, nicht als Ablehnung.

Läuft ein Kritiker als Stub, wird er nicht aufgerufen: Die Probe bekommt `outcome: "stub"`, und die Kennzahl
lautet „nicht gemessen (Stub)“.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

from src.agents.kritiker._basis import KritikerErgebnis
from src.core import messages as m
from src.core.messages import StepResult, Task
from src.core.registry import resolve_class
from src.eval.kennzahlen import ist_stub, soll_abweichungen
from src.eval.verfaelschung import KRITIKER, Verfaelschung, katalog_fuer

HANDLE_FRIST_S = 60.0


def _index(playbook, agent: str) -> int | None:
    for step in playbook.steps:
        if step.agent == agent:
            return step.index
    return None


def grundfaelle(
    akten: list[dict[str, Any]], playbooks: dict[str, Any], kritiker: str
) -> list[dict[str, Any]]:
    """Fälle, die im Netz bis zum Schritt des Kritikers gekommen sind: Jeder Schritt des Playbooks vor dem
    Kritiker hat ein gespeichertes Ergebnis. Ob ein vorheriger Kritiker abgelehnt hat (und der Fall
    deshalb eskaliert wurde, bevor dieser Kritiker lief), spielt keine Rolle: Geprüft wird das Ergebnis
    der Fachagenten, nicht das Urteil eines anderen Kritikers."""
    faelle = []
    for akte in akten:
        playbook = playbooks.get(akte.get("playbook") or "")
        grenze = _index(playbook, kritiker) if playbook is not None else None
        if grenze is None:
            continue
        vorher = {step.agent for step in playbook.steps if step.index < grenze}
        if vorher <= set(akte.get("outcomes") or {}):
            faelle.append(akte)
    return faelle


def _vorher(akte: dict[str, Any], playbook, kritiker: str) -> list[dict[str, Any]]:
    """Schritte des Falls vor dem Kritiker, ohne die Ergebnisse von Platzhaltern."""
    grenze = _index(playbook, kritiker)
    zeilen = []
    for schritt in akte.get("schritte") or []:
        kopf = str(schritt["step"]).partition(":")[0]
        if kopf.isdigit() and int(kopf) < grenze and not ist_stub(schritt["result"]):
            zeilen.append(schritt)
    return zeilen


async def _probe(
    ctx,
    agent,
    akte: dict[str, Any],
    playbook,
    kritiker: str,
    verfaelschung: Verfaelschung | None,
    nummer: int,
) -> dict[str, Any] | None:
    """Legt eine Probe an und ruft den Kritiker auf. None, wenn die Verfälschung nicht anwendbar ist."""
    schritte = _vorher(akte, playbook, kritiker)
    results = {s["agent"]: copy.deepcopy(s["result"]) for s in schritte}
    original = akte.get("payload") or {}
    payload = copy.deepcopy(original)
    if verfaelschung is not None:
        # Die Verfälschung darf auch die Kopie des Payloads ändern: Sie wird die Quelle der Probe
        # (z. B. ein Pflichtfeld, das schon in der Überweisung fehlt). Die Akte bleibt unverändert.
        geaendert = verfaelschung.fn(payload, results)
        if geaendert is None or (
            geaendert == {s["agent"]: s["result"] for s in schritte} and payload == original
        ):
            return None
        results = geaendert
    probe = {
        "kritiker": kritiker,
        "case_id": akte["case_id"],
        "playbook": playbook.name,
        "verfaelschung": verfaelschung.name if verfaelschung else None,
        "befundart": verfaelschung.befundart if verfaelschung else None,
        "soll_konform": not soll_abweichungen(akte),
        "arten": [],
        "detail": "",
    }
    if agent is None:
        return {**probe, "outcome": "stub"}
    case_id = f"{akte['case_id']}-{kritiker}-{'V' if verfaelschung else 'U'}{nummer}"
    now = ctx.clock.now()
    ctx.store.create_case(case_id, akte["type"], m.new_id(), payload, now, "eval")
    for schritt in schritte:
        ctx.store.save_step(
            case_id,
            schritt["step"],
            schritt["agent"],
            schritt["outcome"],
            results[schritt["agent"]],
            finished_sim=now,
        )
    task = Task(
        case_id=case_id,
        trace_id=m.new_id(),
        playbook=playbook.name,
        step=m.step_id(_index(playbook, kritiker), kritiker),
        agent=kritiker,
        created_sim=now,
    )
    try:
        result = await asyncio.wait_for(agent.handle(task), timeout=HANDLE_FRIST_S)
        if not isinstance(result, StepResult):
            raise TypeError("handle() muss ein StepResult zurückgeben")
        data = KritikerErgebnis.model_validate(result.data)
        if (result.outcome == "reject") != bool(data.befunde) or (data.urteil == "ablehnung") != bool(
            data.befunde
        ):
            raise ValueError(
                "Vertrag verletzt: reject und urteil=ablehnung genau bei mindestens einem Befund"
            )
    except Exception as exc:  # jeder Fehler des Kritikers ist ein Messergebnis, kein Abbruch der Eval
        return {**probe, "outcome": "fehler", "detail": f"{type(exc).__name__}: {exc}"[:300]}
    return {**probe, "outcome": result.outcome, "arten": sorted({b.art for b in data.befunde})}


async def messe(
    ctx,
    akten: list[dict[str, Any]],
    playbooks: dict[str, Any],
    klassen: dict[str, Any] | None = None,
    kritiker: tuple[str, ...] = KRITIKER,
) -> list[dict[str, Any]]:
    """Alle Proben für die genannten Kritiker. `klassen` ersetzt die Auflösung über die Registry
    (für Tests mit einem Test-Kritiker); ohne Eintrag gilt die Registry, ein Stub wird nicht aufgerufen."""
    proben: list[dict[str, Any]] = []
    for name in kritiker:
        spec = ctx.registry.get(name)
        if klassen and name in klassen:
            cls = klassen[name]
            stub = getattr(cls, "is_stub", False)
        else:
            cls, stub = resolve_class(spec)
            stub = stub or getattr(cls, "is_stub", False)
        agent = None if stub else cls(ctx, spec)
        if agent is not None:
            await agent.setup()
        for nummer, akte in enumerate(grundfaelle(akten, playbooks, name)):
            playbook = playbooks[akte["playbook"]]
            unverf = await _probe(ctx, agent, akte, playbook, name, None, nummer)
            if unverf is not None:
                proben.append(unverf)
            katalog = katalog_fuer(name, playbook.name)
            for versatz in range(len(katalog)):
                probe = await _probe(
                    ctx, agent, akte, playbook, name, katalog[(nummer + versatz) % len(katalog)], nummer
                )
                if probe is not None:
                    proben.append(probe)
                    break
    return proben
