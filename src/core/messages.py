"""Nachrichten auf dem Bus. Alles, was über Redis läuft, ist eines dieser Pydantic-Modelle."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1

Outcome = Literal["ok", "fail", "reject", "timeout"]

# Ereignistypen auf stream:events
CASE_CREATED = "case.created"
CASE_COMPLETED = "case.completed"
CASE_REVIEW_PENDING = "case.review_pending"
CASE_ESCALATED = "case.escalated"
CASE_RUECKFRAGE = "case.rueckfrage"
CASE_ABORTED = "case.aborted"
CASE_NO_PLAYBOOK = "case.no_playbook"
STEP_DISPATCHED = "step.dispatched"
STEP_COMPLETED = "step.completed"
STEP_DEAD_LETTER = "step.dead_letter"
STEP_TIMEOUT = "step.timeout"
AGENT_RESTARTED = "agent.restarted"
AGENT_STALE = "agent.stale"
ORCHESTRATOR_COMMAND = "orchestrator.command"
# Beobachter-Ereignis; die Entscheidung selbst steht in orchestrator_decisions
ORCHESTRATOR_DECISION = "orchestrator.decision"
REVIEW_DECIDED = "review.decided"
OPS_ALERT = "ops.alert"


def new_id() -> str:
    return uuid.uuid4().hex


class Envelope(BaseModel):
    """Gemeinsame Pflichtfelder jeder Nachricht."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = SCHEMA_VERSION
    msg_id: str = Field(default_factory=new_id)
    case_id: str
    trace_id: str
    playbook: str
    step: str


class Task(Envelope):
    """Auftrag an genau einen Agenten für genau einen Schritt eines Falls."""

    agent: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_sim: float = 0.0


class Event(Envelope):
    """Ereignis auf stream:events. Jeder abgeschlossene Schritt ist ein Ereignis."""

    type: str
    agent: str = ""
    outcome: Outcome | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    ts_sim: float = 0.0
    ts_real: float = 0.0


class StepResult(BaseModel):
    """Ergebnis eines Schritts, wie es ein Agent zurückgibt."""

    outcome: Literal["ok", "fail", "reject"] = "ok"
    data: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


def step_id(index: int, agent: str, handler: str | None = None) -> str:
    """Eindeutige Schritt-Kennung innerhalb eines Falls, z. B. '3:krit-ueberweisung'."""
    base = f"{index}:{agent}"
    return f"{base}~{handler}" if handler else base
