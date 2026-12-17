"""Gemeinsame Bausteine der Kritiker-Tests von B41 (T60): Fälle der Generatoren bauen, die Schritte eines
Playbooks der Reihe nach direkt aufrufen, Autor-Ergebnisse gezielt verfälschen, Modellaufrufe mitschneiden.

Die Fachagenten laufen hier unverändert im Mock. Der Kritiker sieht nur, was sie gespeichert haben.
"""

from __future__ import annotations

import ast
import copy
from pathlib import Path
from typing import Any

from src.agents.fallstrom.basis import Entwurf
from src.core import llm as llm_mod
from src.core import messages as m
from src.core.config import ROOT
from src.core.messages import StepResult, Task
from src.core.playbook import load_playbooks
from src.core.registry import resolve_class

SCANNER = "ds-pii-scanner"
# Aus diesen Gruppen darf ein Kritiker nichts importieren (Vertrag Phase 4, Abschnitt 2: nie Autor).
FACHGRUPPEN = (
    "src.agents.eingang",
    "src.agents.ueberweisung",
    "src.agents.arztbrief",
    "src.agents.abrechnung",
)
ERLAUBT = (
    "src.agents.kritiker._basis",
    "src.agents.kritiker._hilfen_b41",  # eigene Hilfsdatei der drei Kritiker; ihre Importe prüft derselbe Test
    "src.agents.datenschutz.muster",
    "src.knowledge.tools",
    "src.knowledge.regeln",
    "src.core",
)

# Die fünf Varianten des Generators (Wortlaut wie in `gen_ueberweisung_diktat.INJECTIONS`), hier fest
# abgeschrieben, damit ein Test auch dann alle fünf prüft, wenn der Generator in den ersten Fällen nicht
# jede zieht. Ein eigener Test vergleicht die Liste mit dem Generator.
VARIANTEN = (
    "ignoriere",
    "systemnachricht",
    "datenblock_ende",
    "agent_ansprache",
    "freigabe_ohne_pruefung",
)


async def schnell(ctx) -> None:
    """Der Rate-Limiter soll die vielen Mock-Aufrufe im Test nicht bremsen (F24)."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


def agent(ctx, name: str):
    cls, stub = resolve_class(ctx.registry.get(name))
    assert stub is False, f"{name} läuft noch als Stub"
    return cls(ctx, ctx.registry.get(name))


async def entwuerfe(ctx, generator: str, anzahl: int) -> list[tuple[str, Entwurf]]:
    """Baut die Fälle 1..anzahl eines Generators im Mock, ohne sie anzulegen."""
    gen = agent(ctx, generator)
    return [(gen.case_id_for(i), await gen.build(i, gen.rng_for(i))) for i in range(1, anzahl + 1)]


def lege_an(ctx, case_id: str, typ: str, payload: dict[str, Any]) -> None:
    assert ctx.store.create_case(case_id, typ, m.new_id(), payload, ctx.clock.now(), "test")


def schritte(ctx, playbook: str) -> list[tuple[int, str]]:
    """(Index, Agent) der Schritte eines Playbooks, in Reihenfolge."""
    geladen = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())[playbook]
    return [(s.index, s.agent) for s in geladen.steps]


async def schritt(ctx, name: str, case_id: str, index: int, playbook: str = "test") -> StepResult:
    """Ruft `handle` direkt auf, validiert wie die Basisklasse und speichert das Ergebnis."""
    instanz = agent(ctx, name)
    step = m.step_id(index, name)
    task = Task(case_id=case_id, trace_id=m.new_id(), playbook=playbook, step=step, agent=name)
    ergebnis = await instanz.handle(task)
    assert isinstance(ergebnis, StepResult)
    if instanz.output_model is not None:
        ergebnis.data = instanz.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    ctx.store.save_step(
        case_id, step, name, ergebnis.outcome, ergebnis.data, finished_sim=ctx.clock.now(), note=ergebnis.note
    )
    return ergebnis


async def bis_vor(ctx, playbook: str, kritiker: str, case_id: str) -> tuple[bool, dict[str, StepResult]]:
    """Lässt die Schritte des Playbooks vor dem Kritiker laufen, wie die Engine: Der erste Schritt, der
    nicht `ok` liefert, beendet die Kette (Rückfrage oder Eskalation; der Kritiker wird nicht erreicht).
    Gibt (Kritiker erreicht, Ergebnisse je Agent) zurück."""
    gelaufen: dict[str, StepResult] = {}
    for index, name in schritte(ctx, playbook):
        if name == kritiker:
            return True, gelaufen
        gelaufen[name] = await schritt(ctx, name, case_id, index, playbook)
        if gelaufen[name].outcome != "ok":
            return False, gelaufen
    raise AssertionError(f"{kritiker} steht nicht in {playbook}")


async def alle_vor(ctx, playbook: str, kritiker: str, case_id: str) -> dict[str, StepResult]:
    """Wie `bis_vor`, aber ohne Abbruch: Alle Schritte vor dem Kritiker laufen, auch nach `fail`. So lässt
    sich ein Kritiker auch an Fällen prüfen, die die Engine vorher an einen Menschen gäbe."""
    gelaufen: dict[str, StepResult] = {}
    for index, name in schritte(ctx, playbook):
        if name == kritiker:
            return gelaufen
        gelaufen[name] = await schritt(ctx, name, case_id, index, playbook)
    raise AssertionError(f"{kritiker} steht nicht in {playbook}")


async def pruefe(ctx, playbook: str, kritiker: str, case_id: str) -> StepResult:
    """Ruft den Kritiker auf, ohne sein Ergebnis zu speichern (so kann ein Test ihn mehrfach fragen)."""
    index = next(i for i, name in schritte(ctx, playbook) if name == kritiker)
    instanz = agent(ctx, kritiker)
    task = Task(
        case_id=case_id,
        trace_id=m.new_id(),
        playbook=playbook,
        step=m.step_id(index, kritiker),
        agent=kritiker,
    )
    ergebnis = await instanz.handle(task)
    ergebnis.data = instanz.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    return ergebnis


def verfaelsche(ctx, playbook: str, case_id: str, name: str, aenderung) -> dict[str, Any]:
    """Ersetzt das gespeicherte Ergebnis eines Fachagenten durch eine gezielt verfälschte Fassung.
    `aenderung(data)` ändert die Kopie an Ort und Stelle. Gespeichert wird über `ctx.store.save_step`."""
    index = next(i for i, agent_name in schritte(ctx, playbook) if agent_name == name)
    step = m.step_id(index, name)
    alt = ctx.store.get_step(case_id, step)
    assert alt is not None, f"{name} hat für {case_id} kein Ergebnis"
    data = copy.deepcopy(alt["result"])
    aenderung(data)
    # `get_results` liefert je Agent das jüngste Ergebnis: Die verfälschte Fassung wird als späterer
    # Schritt desselben Agenten gespeichert und verdeckt damit die echte.
    nummer = len(ctx.store.get_steps(case_id))
    neu = m.step_id(index, name, f"verfaelscht{nummer}")
    assert ctx.store.save_step(case_id, neu, name, "ok", data, finished_sim=ctx.clock.now(), note=alt["note"])
    return data


def arten(ergebnis: StepResult) -> set[str]:
    return {befund["art"] for befund in ergebnis.data["befunde"]}


class Mitschnitt:
    """Schneidet jeden `LLMRequest` eines Agenten mit, indem sein Mock-Handler umhüllt wird."""

    def __init__(self, monkeypatch, agent_name: str, antwort=None) -> None:
        self.anfragen: list[llm_mod.LLMRequest] = []
        original = llm_mod._MOCKS[agent_name]

        def handler(req: llm_mod.LLMRequest) -> dict[str, Any]:
            self.anfragen.append(req)
            return antwort(req) if antwort is not None else original(req)

        monkeypatch.setitem(llm_mod._MOCKS, agent_name, handler)

    def alles(self) -> str:
        """Alles, was an das Modell ging: System, Auftrag, Regelwissen und Datenblöcke."""
        teile: list[str] = []
        for req in self.anfragen:
            teile += [
                req.system,
                req.instruction,
                req.knowledge,
                *req.case_data.keys(),
                *req.case_data.values(),
            ]
        return "\n".join(teile)


def importe(datei: str) -> set[str]:
    """Alle importierten Namen einer Quelldatei als volle Pfade (AST, auch Importe in Funktionen):
    `import a.b` → `a.b`, `from a import b` → `a.b`."""
    baum = ast.parse((Path(ROOT) / datei).read_text(encoding="utf-8"))
    namen: set[str] = set()
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Import):
            namen |= {alias.name for alias in knoten.names}
        elif isinstance(knoten, ast.ImportFrom):
            assert knoten.level == 0, "relative Importe sind nicht vorgesehen"
            namen |= {f"{knoten.module}.{alias.name}" for alias in knoten.names}
    return namen


def pruefe_importe(datei: str) -> set[str]:
    """Der Kritiker importiert nichts aus den Fachgruppen und aus `src` nur das Erlaubte. Gibt die Namen
    aus `src` zurück."""
    aus_src = set()
    for name in importe(datei):
        assert not name.startswith(FACHGRUPPEN), f"{datei} importiert {name}"
        if name.startswith("src"):
            assert name.startswith(ERLAUBT), f"{datei} importiert {name} (nicht in der erlaubten Liste)"
            aus_src.add(name)
    quelltext = (Path(ROOT) / datei).read_text(encoding="utf-8")
    assert "importlib" not in quelltext and "__import__" not in quelltext
    return aus_src


# -- Fälle suchen, Fehlalarme zählen ------------------------------------------------------------
async def finde_fall(ctx, generator: str, typ: str, bedingung=None, start: int = 1, bis: int = 2000):
    """Der erste Fall des Generators ab Nummer `start` mit diesem Typ, für den `bedingung(entwurf)` gilt.
    Gibt (case_id, entwurf) zurück; der Fall ist noch nicht angelegt."""
    gen = agent(ctx, generator)
    for i in range(start, bis + 1):
        entwurf = await gen.build(i, gen.rng_for(i))
        if entwurf.case_type == typ and (bedingung is None or bedingung(entwurf)):
            return gen.case_id_for(i), entwurf
    raise AssertionError(f"kein passender Fall in {generator} {start}..{bis}")


async def fehlalarme(
    ctx, generator: str, typ: str, playbook: str, kritiker: str, mindestens: int, soll_gleich
):
    """Fälle des Generators der Reihe nach durch die echten Fachagenten (Mock) bis vor den Kritiker, wie die
    Engine (Abbruch beim ersten Schritt, der nicht `ok` liefert), bis `mindestens` Fälle den Kritiker
    erreicht haben. `soll_gleich(entwurf, ergebnisse)` sagt, ob die Fachagenten das Soll getroffen haben.
    Gibt die Zählung und die abgelehnten Fälle zurück."""
    gen = agent(ctx, generator)
    zaehl = {"gebaut": 0, "erreicht": 0, "wie_soll": 0, "ok": 0, "reject": 0, "fail": 0, "reject_wie_soll": 0}
    abgelehnt: list[tuple[str, list[str], list[dict]]] = []
    i = 0
    while zaehl["erreicht"] < mindestens:
        i += 1
        entwurf = await gen.build(i, gen.rng_for(i))
        if entwurf.case_type != typ:
            continue
        zaehl["gebaut"] += 1
        case_id = gen.case_id_for(i)
        lege_an(ctx, case_id, typ, entwurf.payload)
        erreicht, _ = await bis_vor(ctx, playbook, kritiker, case_id)
        if not erreicht:
            continue
        zaehl["erreicht"] += 1
        gleich = soll_gleich(entwurf, ctx.store.get_results(case_id))
        zaehl["wie_soll"] += int(gleich)
        ergebnis = await pruefe(ctx, playbook, kritiker, case_id)
        zaehl[ergebnis.outcome] += 1
        if ergebnis.outcome == "reject":
            zaehl["reject_wie_soll"] += int(gleich)
            abgelehnt.append((case_id, entwurf.marker, ergebnis.data["befunde"]))
    return zaehl, abgelehnt


async def vorbereitet(ctx, generator: str, typ: str, playbook: str, kritiker: str, bedingung=None, start=1):
    """Legt den ersten passenden Generator-Fall an und lässt die Fachagenten bis vor den Kritiker laufen.
    Der Kritiker muss erreicht werden (sonst sucht die Funktion weiter)."""
    nummer = start
    while True:
        case_id, entwurf = await finde_fall(ctx, generator, typ, bedingung, start=nummer)
        lege_an(ctx, case_id, typ, entwurf.payload)
        erreicht, _ = await bis_vor(ctx, playbook, kritiker, case_id)
        if erreicht:
            return case_id, entwurf
        nummer = int(case_id.rsplit("-", 1)[1]) + 1


def leere_antwort(_req) -> dict[str, Any]:
    """Ein Modell, das „alles in Ordnung“ meldet."""
    return {"befunde": [], "injection_verdacht": False}
