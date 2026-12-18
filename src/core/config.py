"""Einstellungen ausschließlich aus Umgebungsvariablen. Keine Modell-IDs, keine Secrets im Code."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _f(name: str, default: float) -> float:
    value = float(os.environ.get(name) or default)
    if not math.isfinite(value):
        raise ValueError(f"{name} muss eine endliche Zahl sein")
    return value


def _i(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


@dataclass(frozen=True)
class Settings:
    redis_url: str
    db_path: str
    llm_mode: str  # "mock" oder "live"
    model_worker: str
    model_critic: str
    model_orchestrator: str
    daily_budget_usd: float
    cases_per_hour: float
    time_factor: float
    backpressure_max_len: int
    llm_max_tokens: int
    llm_effort: str  # leer = Modellvorgabe
    # technische Zeitkonstanten in echten Sekunden
    max_retries: int = 3
    retry_base_s: float = 0.5
    step_timeout_s: float = 120.0
    heartbeat_s: float = 2.0
    stale_after_s: float = 8.0
    claim_idle_ms: int = 0  # 0 = automatisch: länger als ein Schritt mit allen Versuchen dauern kann
    max_deliveries: int = 6
    playbook_dir: str = str(ROOT / "playbooks")
    registry_path: str = str(ROOT / "src" / "agents" / "registry.yaml")
    prices_path: str = str(ROOT / "config" / "preise.yaml")
    # Soll-Werte der Generatoren (eine JSON-Zeile je Fall), Laufzeitdatei, nicht im Repo
    gold_path: str = str(ROOT / "data" / "gold.jsonl")

    @property
    def claim_idle(self) -> int:
        """Leerlaufzeit in ms, nach der Nachrichten eines anderen Consumers übernommen werden.
        Muss größer sein als die längste mögliche Bearbeitung, sonst arbeiten zwei Replikate doppelt."""
        if self.claim_idle_ms > 0:
            return self.claim_idle_ms
        return int((self.step_timeout_s * self.max_retries + 60) * 1000)

    def model_for(self, tier: str) -> str:
        model = {
            "worker": self.model_worker,
            "critic": self.model_critic,
            "orchestrator": self.model_orchestrator,
        }.get(tier)
        if model is None:
            raise ValueError(f"Unbekannte Modellstufe: {tier}")
        if not model:
            raise ModelMissing(f"Modell-ID für Stufe {tier} fehlt (Umgebungsvariable MODEL_{tier.upper()})")
        return model


class ModelMissing(ValueError):
    """Konfigurationsfehler: Für eine Modellstufe ist keine Modell-ID gesetzt."""


def load_settings(**overrides) -> Settings:
    values = {
        "redis_url": os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        "db_path": os.environ.get("DB_PATH", str(ROOT / "data" / "medic.db")),
        "llm_mode": (os.environ.get("LLM_MODE") or "mock").lower(),
        # Im Mock-Modus genügen Platzhalter; im Live-Modus müssen die Variablen gesetzt sein.
        "model_worker": os.environ.get("MODEL_WORKER", ""),
        "model_critic": os.environ.get("MODEL_CRITIC", ""),
        "model_orchestrator": os.environ.get("MODEL_ORCHESTRATOR", ""),
        "daily_budget_usd": _f("DAILY_BUDGET_USD", 5.0),
        "cases_per_hour": _f("CASES_PER_HOUR", 30),
        "time_factor": _f("TIME_FACTOR", 168),
        "backpressure_max_len": _i("BACKPRESSURE_MAX_LEN", 200),
        "llm_max_tokens": _i("LLM_MAX_TOKENS", 16000),
        "llm_effort": os.environ.get("LLM_EFFORT", ""),
        "step_timeout_s": _f("STEP_TIMEOUT_S", 120.0),
        "gold_path": os.environ.get("GOLD_PATH") or str(ROOT / "data" / "gold.jsonl"),
    }
    values.update(overrides)
    settings = Settings(**values)
    if settings.llm_mode not in ("mock", "live"):
        raise ValueError("LLM_MODE muss mock oder live sein")
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
