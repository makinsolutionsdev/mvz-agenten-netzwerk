"""Schlussprüfung: positive Fassungen der behobenen Befunde B47-10 bis B47-13.

Die Rümpfe stammen unverändert aus den xfail-Tests der Nachprüfung (dort `xfail(strict=True)`, jetzt XPASS). Sie
werden über den Dateipfad geladen und unter Namen ohne `test_` gebunden, damit pytest sie hier nicht noch einmal
mit ihrer xfail-Marke einsammelt. B47-9 (Commit-Kennung) braucht Git und ist im Bericht mit dem Ablauf im
Wegwerf-Klon belegt.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import re
import shutil
from pathlib import Path

import pytest

from src.agents.betrieb.orchestrator_runbooks import RUNBOOK_DIR

HIER = Path(__file__).parent


def _laden(datei: str):
    spec = importlib.util.spec_from_file_location(f"b47_schluss_{datei[:-3]}", HIER / datei)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


_umgehungen = _laden("test_b47_nach_umgehungen.py")
_neustarts = _laden("test_b47_nach_neustarts.py")


@pytest.fixture
def settings(settings):
    return dataclasses.replace(settings, cases_per_hour=5400.0)


@pytest.fixture
def ctx(ctx, tmp_path):
    """Wie in test_b47_nach_neustarts.py: kurze Runbook-Pausen, Stream wird früh gekürzt."""
    kopie = tmp_path / "runbooks"
    shutil.copytree(RUNBOOK_DIR, kopie)
    for datei in kopie.glob("*.md"):
        text = re.sub(r"(pause_sekunden(?:_max)?): \d+", r"\1: 4", datei.read_text(encoding="utf-8"))
        datei.write_text(text, encoding="utf-8")
    ctx.extras["runbook_dir"] = str(kopie)
    ctx.extras["audit_keep_newest"] = 40
    ctx.extras["audit_trim_interval_s"] = 0.5
    return ctx


async def test_b47_10_neue_faelle_nach_10_s_nicht_bestanden(ctx):
    await _umgehungen.test_neue_faelle_stehen_seit_dem_ende_der_stoerungen_beruhigung_10_s(ctx)


async def test_b47_11_haengende_zustellung_erkannt(ctx):
    await _umgehungen.test_haengender_auftrag_bei_taetigem_agenten(ctx)


async def test_b47_12_bericht_zaehlt_alle_neustarts(net, ctx):
    await _neustarts.test_bericht_zaehlt_alle_neustart_ereignisse_des_laufs(net, ctx)


def test_b47_13_vorgelagerter_stub_nicht_gemessen():
    _umgehungen.test_stub_eines_vorgelagerten_abrechnungspruefers()
