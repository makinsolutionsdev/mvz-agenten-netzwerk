"""Gemeinsame Bausteine der Eingangs-Tests (B17): Fälle der Generatoren bauen, Agenten direkt aufrufen."""

from __future__ import annotations

from typing import Any

from src.agents.fallstrom.basis import Entwurf
from src.core import messages as m
from src.core.messages import StepResult, Task
from src.core.registry import resolve_class

KLASSIFIZIERER = "intake-klassifizierer"
FACH = "intake-router-fachrichtung"
STANDORT = "intake-router-standort"

TERMIN_PAYLOAD = {
    "synthetisch": True,
    "pseudonym": "SYN-P-T999001",
    "geburtsjahr": 1980,
    "geschlecht": "w",
    "kanal": "online_formular",
    "freitext": (
        "Anliegen: Mein rechtes Knie schmerzt seit Wochen nach dem Joggen und wird abends dick. "
        "Gewünschte Region: Nord. Terminwunsch: vormittags. Kontakt: Mustrid Musterfeld, Telefon 0000 5550001."
    ),
    "wunschregion": "Nord",
    "zeitwunsch": "vormittags",
    "eingang_sim": "2026-01-01T08:00:00+00:00",
}


async def schnell(ctx) -> None:
    """Der Rate-Limiter soll die vielen Mock-Aufrufe im Test nicht bremsen (F24)."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


def agent(ctx, name: str):
    cls, stub = resolve_class(ctx.registry.get(name))
    assert stub is False, f"{name} läuft noch als Stub"
    return cls(ctx, ctx.registry.get(name))


async def entwuerfe(ctx, generator: str, anzahl: int) -> list[tuple[str, Entwurf]]:
    """Baut die Fälle 1..anzahl eines Generators im Mock, ohne sie anzulegen. Gibt (Fallkennung, Entwurf) zurück."""
    gen = agent(ctx, generator)
    return [(gen.case_id_for(i), await gen.build(i, gen.rng_for(i))) for i in range(1, anzahl + 1)]


def lege_an(ctx, case_id: str, typ: str, payload: dict[str, Any]) -> None:
    assert ctx.store.create_case(case_id, typ, m.new_id(), payload, ctx.clock.now(), "test")


async def schritt(ctx, name: str, case_id: str, index: int = 0) -> StepResult:
    """Ruft `handle` eines Agenten direkt auf, validiert wie die Basisklasse und speichert das Ergebnis,
    damit der nächste Agent es über `self.results(task)` findet."""
    instanz = agent(ctx, name)
    step = m.step_id(index, name)
    task = Task(case_id=case_id, trace_id=m.new_id(), playbook="test", step=step, agent=name)
    ergebnis = await instanz.handle(task)
    assert isinstance(ergebnis, StepResult)
    ergebnis.data = instanz.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    ctx.store.save_step(
        case_id, step, name, ergebnis.outcome, ergebnis.data, finished_sim=ctx.clock.now(), note=ergebnis.note
    )
    return ergebnis


def speichere(ctx, case_id: str, name: str, data: dict[str, Any], index: int = 0) -> None:
    """Legt das Ergebnis eines Vorgängers ab (z. B. des PII-Scanners oder des Fachrichtungs-Routers)."""
    ctx.store.save_step(case_id, m.step_id(index, name), name, "ok", data, finished_sim=ctx.clock.now())


def mit_satz(freitext: str, satz: str, position: str) -> str:
    """Setzt einen Satz an den Anfang, in die Mitte (nach dem ersten Satz) oder ans Ende des Freitexts."""
    if position == "anfang":
        return f"{satz} {freitext}"
    if position == "ende":
        return f"{freitext} {satz}"
    kopf, punkt, rest = freitext.partition(". ")
    if not punkt:
        return f"{freitext} {satz}"
    return f"{kopf}{punkt}{satz} {rest}"
