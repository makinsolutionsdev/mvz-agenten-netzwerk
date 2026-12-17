"""Harte Regeln aus CLAUDE.md, als Tests abgesichert."""

from __future__ import annotations

import re
from pathlib import Path

from src.core.config import ROOT, load_settings
from src.core.registry import load_registry

SRC = ROOT / "src"


def _sources() -> list[Path]:
    return list(SRC.rglob("*.py"))


def test_sdk_import_nur_in_llm():
    pattern = re.compile(r"^\s*(import anthropic|from anthropic)", re.MULTILINE)
    offenders = [
        str(p.relative_to(ROOT)) for p in _sources() if pattern.search(p.read_text()) and p.name != "llm.py"
    ]
    assert offenders == [], f"SDK-Import außerhalb von src/core/llm.py: {offenders}"


def test_keine_sampling_parameter_im_code():
    words = ["temp" + "erature", "top" + "_p", "top" + "_k"]
    pattern = re.compile(r"\b(" + "|".join(words) + r")\b")
    offenders = [str(p.relative_to(ROOT)) for p in _sources() if pattern.search(p.read_text())]
    assert offenders == [], f"Sampling-Parameter im Code: {offenders}"


def test_keine_modell_ids_im_code():
    pattern = re.compile(r"claude-[a-z]+-\d")
    offenders = [str(p.relative_to(ROOT)) for p in _sources() if pattern.search(p.read_text())]
    assert offenders == [], f"Modell-ID im Code statt in der Umgebung: {offenders}"


def test_registry_hat_40_agenten_30_llm_10_regel():
    registry = load_registry(load_settings().registry_path)
    assert len(registry.agents) == 40
    assert sum(1 for a in registry.agents if a.kind == "llm") == 30
    assert sum(1 for a in registry.agents if a.kind == "rule") == 10
    assert registry.get("ueb-fristen-waechter").kind == "rule"
    assert {a.tier for a in registry.agents if a.group == "kritiker"} == {"critic"}
    assert registry.get("orchestrator").tier == "orchestrator"


def test_env_beispiel_ohne_key():
    text = (ROOT / ("." + "env.example")).read_text()
    line = next(x for x in text.splitlines() if x.startswith("ANTHROPIC_API_KEY"))
    assert line.split("=", 1)[1].strip() == ""
