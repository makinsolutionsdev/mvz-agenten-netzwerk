"""Nachprüfung: positive Fassungen der behobenen Befunde B47-2 bis B47-7.

Die Rümpfe stammen unverändert aus den xfail-Tests der ersten Runde (dort `xfail(strict=True)`, jetzt XPASS).
Sie werden über den Dateipfad geladen und unter einem Namen ohne `test_` gebunden, damit pytest sie hier nicht
noch einmal mit ihrer xfail-Marke einsammelt.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

HIER = Path(__file__).parent


def _laden(datei: str):
    spec = importlib.util.spec_from_file_location(f"b47_alt_{datei[:-3]}", HIER / datei)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


_eval = _laden("test_b47_nenner_und_runner.py")
_chaos = _laden("test_b47_chaos.py")


def test_b47_2_stub_im_routing_nicht_gemessen():
    _eval.test_stub_eines_fachagenten_ist_im_routing_nicht_null_prozent()


def test_b47_2_eval_runner_schweigt_bei_stub():
    _eval.test_eval_runner_schweigt_bei_stub()


def test_b47_3_fail_der_belegtreue_ist_nicht_bestanden():
    _eval.test_belegtreue_zaehlt_fail_nicht_als_bestanden()


async def test_b47_4_ueberfaelliger_auftrag_wird_erkannt(ctx):
    await _chaos.test_ueberfaelliger_zurueckgestellter_auftrag_ist_kein_warten(ctx)


async def test_b47_5_haengen_in_angelegt_wird_erkannt(ctx):
    await _chaos.test_fall_der_nach_dem_stoerungsende_in_angelegt_haengen_bleibt(ctx)


async def test_b47_6_neue_faelle_eines_typs_stehen_wird_erkannt(ctx):
    """Gilt mit den Fällen aus der ersten Runde: neue Fälle seit 119 s unverändert (über der Grenze von 60 s)."""
    await _chaos.test_neue_faelle_eines_typs_stehen_alle(ctx)


def test_b47_7_beginn_ist_der_beginn_des_laufs():
    _chaos.test_bericht_beginn_ist_der_beginn_des_laufs()
