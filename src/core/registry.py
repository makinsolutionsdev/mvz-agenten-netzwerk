"""Registry der Laufzeit-Agenten: Name, Gruppe, Art, Modellstufe, Replikate.

Die Implementierung eines Agenten wird per Konvention gefunden:
    src/agents/<gruppe>/<name_mit_unterstrichen>.py  mit der Modulvariablen AGENT = <Klasse>
Fehlt das Modul, läuft ein lauffähiger Stub (im Status als Stub sichtbar). So können
Build-Agenten ihre Agenten ergänzen, ohne die Registry anzufassen.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

GROUPS = (
    "fallstrom",
    "eingang",
    "ueberweisung",
    "arztbrief",
    "abrechnung",
    "kritiker",
    "betrieb",
    "datenschutz",
)


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    group: Literal[GROUPS]  # type: ignore[valid-type]
    kind: Literal["llm", "rule"]
    tier: Literal["worker", "critic", "orchestrator"] | None = None
    replicas: int = 1
    description: str

    @model_validator(mode="after")
    def _check(self) -> AgentSpec:
        if self.kind == "llm" and self.tier is None:
            raise ValueError(f"{self.name}: LLM-Agent braucht eine Modellstufe (tier)")
        if self.kind == "rule" and self.tier is not None:
            raise ValueError(f"{self.name}: regelbasierter Agent hat keine Modellstufe")
        if self.replicas < 1:
            raise ValueError(f"{self.name}: replicas muss mindestens 1 sein")
        return self

    @property
    def module(self) -> str:
        return f"src.agents.{self.group}.{self.name.replace('-', '_')}"


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int
    agents: list[AgentSpec]

    @model_validator(mode="after")
    def _unique(self) -> Registry:
        names = [a.name for a in self.agents]
        dupes = {n for n in names if names.count(n) > 1}
        if dupes:
            raise ValueError(f"Doppelte Agentennamen: {sorted(dupes)}")
        return self

    def names(self) -> set[str]:
        return {a.name for a in self.agents}

    def get(self, name: str) -> AgentSpec:
        for agent in self.agents:
            if agent.name == name:
                return agent
        raise KeyError(name)

    def group(self, group: str) -> list[AgentSpec]:
        return [a for a in self.agents if a.group == group]


def load_registry(path: str) -> Registry:
    return Registry.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def resolve_class(spec: AgentSpec):
    """Gibt (Klasse, ist_stub) zurück."""
    try:
        module = importlib.import_module(spec.module)
    except ModuleNotFoundError as exc:
        # Nur das Fehlen genau dieses Moduls (oder seines Gruppenordners) führt zum Stub.
        if exc.name and spec.module.startswith(exc.name):
            from src.agents.stub import StubAgent

            return StubAgent, True
        raise
    cls = getattr(module, "AGENT", None)
    if cls is None:
        raise ImportError(f"{spec.module} definiert keine Modulvariable AGENT")
    return cls, False
