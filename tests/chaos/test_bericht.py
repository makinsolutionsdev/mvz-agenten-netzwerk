"""Kopf des Chaos-Berichts: Commit (B47-1) und Beginn des Laufs (B47-7). Die Markdown-Zeilen prüft der
Kurzlauf in test_kurzlauf.py."""

from __future__ import annotations

from src.chaos import bericht
from src.chaos.__main__ import parameter_aus_umgebung
from src.chaos.ablauf import Lauf, Plan

T0 = 1_800_000_000.0  # 2027-01-15T08:00:00Z


def _lauf() -> Lauf:
    plan = Plan(seed=1, dauer_s=60.0, kills=[], crash=(30.0, "betrieb"), rate_429=(0.0, 1.0))
    lauf = Lauf(plan=plan, beginn=T0, ende_stoerungen=T0 + 60, ende=T0 + 70)
    lauf.eintrag("kill", "x", ts=T0 + 36.7)
    return lauf


def _parameter(**extra) -> dict:
    return {
        "chaos_minutes": 1,
        "chaos_seed": 1,
        "seed_aus_uhrzeit": False,
        "chaos_settle_s": 10,
        "chaos_sabotage": "",
        **extra,
    }


def test_commit_kommt_aus_der_umgebung():
    assert parameter_aus_umgebung({"CHAOS_COMMIT": " abc1234-dirty\n"})["commit"] == "abc1234-dirty"
    assert parameter_aus_umgebung({})["commit"] == ""


def test_bericht_nennt_commit_und_kennzeichnet_dirty():
    sauber = bericht.als_dict(_lauf(), _parameter(commit="abc1234"), "x")
    assert sauber["commit"] == "abc1234" and sauber["commit_hinweis"] == "eingecheckter Stand"
    dirty = bericht.als_dict(_lauf(), _parameter(commit="abc1234-dirty"), "x")
    assert "nicht eingecheckten Änderungen" in dirty["commit_hinweis"]
    ohne = bericht.als_dict(_lauf(), _parameter(), "x")
    assert ohne["commit"] == "" and ohne["commit_hinweis"].startswith("unbekannt")


def test_beginn_ist_der_beginn_des_laufs_und_das_erste_ereignis_steht_daneben():
    d = bericht.als_dict(_lauf(), _parameter(), "x")
    assert d["beginn"] == "2027-01-15T08:00:00+00:00"
    assert d["erstes_ereignis"] == "2027-01-15T08:00:36+00:00"
