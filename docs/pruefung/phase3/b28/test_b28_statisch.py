"""B28 (T51) – statische Regelprüfung je Agent (Syntaxbaum, Importe, Registry, Playbooks).

Regeln 1, 2, 3, 4 (statischer Teil), 6 (statischer Teil), 7 (statischer Teil), 8 und 11.
Ein roter Test ist ein Befund; die Fundstelle steht in der Meldung.
"""

from __future__ import annotations

import re
import subprocess
import sys

import pytest
import yaml

from src.core.config import ROOT

from . import b28_hilfen as h
from . import b28_regeln as r

SPECS = h.specs()
IDS = [s.name for s in SPECS]
GEBAUT = h.gebaute()
GEBAUT_IDS = [s.name for s in GEBAUT]


def _erfuellt(urteil: r.Urteil) -> None:
    assert urteil.status != r.VERL, urteil.fund


# -- Bestand ----------------------------------------------------------------------------------
def test_bestand_registry():
    """40 Agenten in der Registry; ohne Modul sind genau die Kritiker, der Orchestrator und eval-runner."""
    assert len(SPECS) == 40
    erwartet = {s.name for s in SPECS if s.group == "kritiker"} | {"orchestrator", "eval-runner"}
    assert {s.name for s in h.stubs()} == erwartet


# -- Regel 1 ----------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r1_keine_sampling_parameter(spec):
    _erfuellt(r.r1(spec))


def test_r1_nirgends_im_projekt():
    """Kein `temperature`, `top_p`, `top_k` als Bezeichner oder Zeichenkette in irgendeiner Python-Datei
    unter src/, in Konfiguration, Playbooks, Registry oder Prompts. Docstrings und Kommentare zählen nicht."""
    funde: list[str] = []
    for pfad in sorted((ROOT / "src").rglob("*.py")):
        funde += r.sampling_in_datei(pfad)
    for muster in (
        "config/*",
        "playbooks/*",
        "src/agents/registry.yaml",
        "src/agents/prompts/*",
        "docker-compose.yml",
    ):
        for pfad in sorted(ROOT.glob(muster)):
            if pfad.is_file():
                for nr, zeile in enumerate(pfad.read_text(encoding="utf-8").splitlines(), 1):
                    if r._SAMPLING_WORT.search(zeile) and not zeile.lstrip().startswith("#"):
                        funde.append(f"{h.rel(pfad)}:{nr} {zeile.strip()[:60]}")
    assert not funde, funde


def test_r1_llm_call_nimmt_keine_freien_argumente():
    """Die Signatur von `llm.call` hat kein `**kwargs`: Ein Sampling-Parameter wäre ein TypeError."""
    import inspect

    from src.core.llm import LLM

    arten = {p.kind for p in inspect.signature(LLM.call).parameters.values()}
    assert inspect.Parameter.VAR_KEYWORD not in arten
    assert inspect.Parameter.VAR_POSITIONAL not in arten
    assert not set(inspect.signature(LLM.call).parameters) & set(r.SAMPLING)


# -- Regel 2 ----------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r2_kein_weg_am_llm_call_vorbei(spec):
    _erfuellt(r.r2(spec))


def test_r2_sdk_und_http_nur_im_kern_llm():
    """SDK- oder HTTP-Importe außerhalb von src/core/llm.py, in allen Python-Dateien unter src/."""
    funde: list[str] = []
    for pfad in sorted((ROOT / "src").rglob("*.py")):
        if h.rel(pfad) == "src/core/llm.py":
            continue
        funde += r.netz_importe(pfad)
    # Das Dashboard ist ein HTTP-Server (fastapi/uvicorn), kein Client; `http`-Importe dort wären Clients.
    assert not funde, funde


def test_r2_jede_agenten_datei_gehoert_zu_einem_agenten():
    """Keine Python-Datei unter src/agents bleibt ungeprüft (verwaiste Hilfsdatei oder Nebenweg)."""
    geprueft = {p for spec in SPECS for p in h.quelldateien(spec)}
    rest = [h.rel(p) for p in h.alle_agenten_dateien() if p not in geprueft and p.name != "__init__.py"]
    assert not rest, rest
    for pfad in h.alle_agenten_dateien():
        if pfad.name == "__init__.py":
            assert not r.netz_importe(pfad) and not r.sampling_in_datei(pfad), h.rel(pfad)


# -- Regel 3 ----------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r3_keine_feste_modell_id(spec):
    _erfuellt(r.r3(spec))


def test_r3_stufe_kommt_aus_der_registry():
    """Jeder LLM-Agent hat in der Registry eine der drei Stufen; die Stufe wählt die Umgebungsvariable."""
    for spec in SPECS:
        if spec.kind == "llm":
            assert spec.tier in ("worker", "critic", "orchestrator"), (spec.name, spec.tier)
        else:
            assert spec.tier in (None, ""), (spec.name, spec.tier)


def test_r3_keine_modell_id_in_konfiguration():
    """Registry, Playbooks, Compose und Konfiguration nennen keine Modell-ID. Ausgenommen ist nur die
    Preistabelle `config/preise.yaml`: Sie ordnet IDs Preise zu und wählt kein Modell."""
    funde: list[str] = []
    for muster in ("playbooks/*", "src/agents/registry.yaml", "docker-compose.yml", "Makefile", "config/*"):
        for pfad in sorted(ROOT.glob(muster)):
            if pfad.is_file() and h.rel(pfad) != "config/preise.yaml":
                for treffer in r.modell_ids_in_text(pfad.read_text(encoding="utf-8")):
                    funde.append(f"{h.rel(pfad)} {treffer}")
    for pfad in sorted((ROOT / "src").rglob("*.py")):
        if h.rel(pfad).startswith("src/agents/"):
            continue  # je Agent geprüft
        for zeile, text in r.zeichenketten(pfad):
            for treffer in r.modell_ids_in_text(text):
                if not treffer.startswith("mock-"):
                    funde.append(f"{h.rel(pfad)}:{zeile} {treffer}")
    assert not funde, funde


def test_r3_preistabelle_waehlt_kein_modell():
    """`config/preise.yaml` enthält Modell-IDs nur als Schlüssel einer Preistabelle."""
    pfad = ROOT / "config" / "preise.yaml"
    daten = yaml.safe_load(pfad.read_text(encoding="utf-8"))
    text = pfad.read_text(encoding="utf-8")
    assert isinstance(daten, dict)
    assert not re.search(r"(?im)^\s*(model|modell|default|worker|critic|orchestrator)\s*:\s*\S*claude", text)


# -- Regel 4 (statisch) -----------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r4_system_und_instruction_sind_feste_texte(spec):
    _erfuellt(r.r4_statisch(spec))


# -- Regel 6 (statisch) -----------------------------------------------------------------------
@pytest.mark.parametrize("spec", GEBAUT, ids=GEBAUT_IDS)
def test_r6_mock_handler_und_ausgabemodell(spec):
    _erfuellt(r.r6_statisch(spec))


# -- Regel 7 (statisch) -----------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r7_wissen_nur_ueber_lookup_tools(spec):
    _erfuellt(r.r7_statisch(spec))


# -- Regel 8 ----------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", SPECS, ids=IDS)
def test_r8_keine_threads_prozesse_echtzeit_zufall(spec):
    _erfuellt(r.r8(spec))


# -- Regel 11 ---------------------------------------------------------------------------------
@pytest.mark.parametrize("spec", GEBAUT, ids=GEBAUT_IDS)
def test_r11_registry_und_modul_passen(spec):
    _erfuellt(r.r11(spec))


def test_r11_runner_check():
    """`python -m src.core.runner --check` endet mit 0."""
    lauf = subprocess.run(  # noqa: S603 - fester Befehl, Prüfwerkzeug
        [sys.executable, "-m", "src.core.runner", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert lauf.returncode == 0, (lauf.stdout + lauf.stderr)[-800:]


def test_r11_playbooks_nennen_nur_agenten_der_registry_und_jeder_fachagent_wird_gebraucht():
    namen = {s.name for s in SPECS}
    benutzt: set[str] = set()
    for pfad in sorted(h.PLAYBOOK_DIR.glob("*.yaml")):
        daten = yaml.safe_load(pfad.read_text(encoding="utf-8"))
        for schritt in daten.get("steps", []):
            benutzt.add(schritt["agent"])
            for wert in schritt.values():
                if isinstance(wert, dict) and wert.get("agent"):
                    benutzt.add(wert["agent"])
    assert benutzt <= namen, sorted(benutzt - namen)
    # Gebaute Fachagenten. Die Kritiker sind Stubs bis Phase 4 (T60/T61); zwei von ihnen, krit-konsistenz
    # und krit-belegtreue, stehen noch in keinem Playbook (Hinweis im Bericht).
    fach = {
        s.name
        for s in GEBAUT
        if s.group in ("eingang", "ueberweisung", "arztbrief", "abrechnung", "datenschutz")
    }
    assert not fach - benutzt, f"in keinem Playbook: {sorted(fach - benutzt)}"


def test_r11_keine_verwaisten_prompts_und_module():
    namen = {s.name for s in SPECS}
    prompts = {p.name.split(".v")[0] for p in h.PROMPT_DIR.glob("*.md")}
    assert prompts <= namen, sorted(prompts - namen)
    module = {
        p.stem.replace("_", "-")
        for gruppe in h.AGENTEN_DIR.iterdir()
        if gruppe.is_dir() and gruppe.name not in ("prompts", "__pycache__")
        for p in gruppe.glob("*.py")
        if hasattr(__import__("importlib").import_module(f"src.agents.{gruppe.name}.{p.stem}"), "AGENT")
    }
    assert module <= namen, sorted(module - namen)


def test_r11_ein_prompt_je_llm_agent_und_version_passt():
    """Genau eine Prompt-Datei je gebautem LLM-Agenten (keine liegengebliebene Altversion)."""
    for spec in GEBAUT:
        dateien = sorted(h.PROMPT_DIR.glob(f"{spec.name}.v*.md"))
        if spec.kind == "llm":
            assert len(dateien) == 1, (spec.name, [d.name for d in dateien])
        else:
            assert not dateien, (spec.name, [d.name for d in dateien])
