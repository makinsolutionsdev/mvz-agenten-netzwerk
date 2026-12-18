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


async def test_ereignisse_kommen_aus_dem_audit_und_trennen_die_selbstheilung(ctx):
    """B47-12: gezählt wird aus der Tabelle audit, nicht aus dem gekürzten stream:events."""
    import time

    from src.chaos.ablauf import _ereignisse
    from src.core import messages as m

    seit = time.time() - 1
    ctx.store._exec(
        "INSERT INTO audit(ts_real,ts_sim,actor,action) VALUES(?,?,?,?)",
        (seit - 100, 0.0, "x", m.AGENT_RESTARTED),
    )  # vor dem Lauf: zählt nicht
    for i, betrifft in enumerate(["intake-klassifizierer", "watchdog", "ds-pii-scanner"]):
        ctx.store.audit(
            "supervisor", m.AGENT_RESTARTED, ts_sim=0.0, detail={"betrifft": betrifft}, dedup_key=f"r{i}"
        )
    ctx.store.audit("watchdog", m.OPS_ALERT, ts_sim=0.0, detail={"art": "rate-backoff"}, dedup_key="a1")
    z = await _ereignisse(ctx, seit)
    assert z["agent_restarted_gesamt"] == 3 and z["agent_restarted_selbstheilung_watchdog"] == 1
    assert z["je_typ"] == {m.AGENT_RESTARTED: 3, m.OPS_ALERT: 1, f"{m.OPS_ALERT}:rate-backoff": 1}
    assert z["luecken_im_audit"] == 0
