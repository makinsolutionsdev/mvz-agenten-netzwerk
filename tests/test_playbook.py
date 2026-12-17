"""Playbooks: Prüfung beim Start und Ausdrücke."""

from __future__ import annotations

import shutil

import pytest

from src.core.config import ROOT, load_settings
from src.core.playbook import PlaybookError, evaluate, load_playbooks, parse_expr
from src.core.registry import load_registry

AGENTS = load_registry(load_settings().registry_path).names()
SCHEMA = str(ROOT / "playbooks" / "schema.json")


def _write(tmp_path, name, body):
    (tmp_path / f"{name}.yaml").write_text(body)
    return load_playbooks(str(tmp_path), AGENTS, SCHEMA)


def test_alle_playbooks_im_repo_sind_gueltig():
    playbooks = load_playbooks(str(ROOT / "playbooks"), AGENTS)
    assert "ueberweisung_standard" in playbooks
    pb = playbooks["ueberweisung_standard"]
    assert pb.matches({"type": "ueberweisung"}) and not pb.matches({"type": "termin"})
    assert pb.steps[-1].timeout_s == 14 * 86400


def test_unbekannter_agent_verhindert_start(tmp_path):
    with pytest.raises(PlaybookError, match="nicht in der Registry"):
        _write(
            tmp_path,
            "x",
            'name: x\nversion: 1\ntrigger: case.type == "x"\nsteps:\n  - agent: gibt-es-nicht\n',
        )


def test_unbekannter_agent_in_behandlung_verhindert_start(tmp_path):
    body = 'name: x\nversion: 1\ntrigger: case.type == "x"\nsteps:\n  - agent: ueb-parser\n    on_fail: {agent: phantom}\n'
    with pytest.raises(PlaybookError, match="unbekannten Agenten"):
        _write(tmp_path, "x", body)


def test_schemaverletzung_verhindert_start(tmp_path):
    with pytest.raises(PlaybookError, match="Schema verletzt"):
        _write(
            tmp_path,
            "x",
            'name: x\nversion: 1\ntrigger: case.type == "x"\nsteps:\n  - agent: ueb-parser\n    unbekannt: 1\n',
        )
    with pytest.raises(PlaybookError, match="Schema verletzt"):
        _write(tmp_path, "y", "name: y\nversion: 1\nsteps: []\n")


def test_gefaehrlicher_ausdruck_verhindert_start(tmp_path):
    body = "name: x\nversion: 1\ntrigger: __import__('os').system('true')\nsteps:\n  - agent: ueb-parser\n"
    with pytest.raises(PlaybookError, match="trigger"):
        _write(tmp_path, "x", body)


def test_on_timeout_ohne_timeout_verhindert_start(tmp_path):
    body = 'name: x\nversion: 1\ntrigger: case.type == "x"\nsteps:\n  - agent: ueb-parser\n    on_timeout: {action: abbruch}\n'
    with pytest.raises(PlaybookError, match="ohne timeout"):
        _write(tmp_path, "x", body)


def test_ein_fehlerhaftes_playbook_blockiert_auch_gueltige(tmp_path):
    shutil.copy(ROOT / "playbooks" / "ueberweisung_standard.yaml", tmp_path)
    with pytest.raises(PlaybookError):
        _write(tmp_path, "kaputt", "name: kaputt\n")


def test_ausdruecke():
    case = {"type": "termin", "dringlich": True, "patient": {"alter": 71}}
    results = {"ueb-parser": {"vollstaendig": False, "fehlend": ["diagnose"]}}
    assert evaluate('case.type == "termin" and case.dringlich', case)
    assert evaluate("case.patient.alter >= 65", case)
    assert evaluate('case.type in ["termin", "ueberweisung"]', case)
    assert evaluate('not results["ueb-parser"].vollstaendig', case, results)
    assert evaluate('"diagnose" in results["ueb-parser"].fehlend', case, results)
    assert not evaluate("case.gibt_es_nicht.tiefer == 1", case)
    assert not evaluate("case.gibt_es_nicht > 3", case)
    for bad in ["case.__class__", "open('x')", "case.type == x", "[c for c in case]", "1 + 1"]:
        with pytest.raises(PlaybookError):
            parse_expr(bad)
