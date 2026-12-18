"""Dauerlauf ohne Netz: Parameter, erwartete Enden je Playbook gegen Playbooks und Engine, die Prüfungen 5 bis 7
gegen gebaute Zustände, Verdichtung der Stichproben."""

from __future__ import annotations

import time

import pytest

from src.core.engine import DONE, WAITING
from src.core.playbook import load_playbooks
from src.dauerlauf import bericht
from src.dauerlauf.__main__ import main, parameter_aus_umgebung
from src.dauerlauf.ablauf import (
    ERWARTETES_ENDE,
    PLAYBOOKS,
    VERSAND_AGENT,
    pruefe_dead_letter,
    pruefe_ohne_eingriff,
    pruefe_playbooks,
)

TYP = {
    "termin_standard": "termin",
    "ueberweisung_standard": "ueberweisung",
    "arztbrief_standard": "arztbrief",
    "abrechnung_quartal": "abrechnung",
}


# -- Parameter -------------------------------------------------------------------------------------
def test_parameter_standard_und_grenzen():
    p = parameter_aus_umgebung({})
    assert p == {
        "dauerlauf_minutes": 60.0,
        "dauerlauf_intervall_s": 60.0,
        "dauerlauf_settle_s": 180.0,
        "commit": "",
    }
    p = parameter_aus_umgebung(
        {"DAUERLAUF_MINUTES": "1440", "DAUERLAUF_INTERVALL_S": "0.5", "DAUERLAUF_COMMIT": " abc1234-dirty "}
    )
    assert p["dauerlauf_minutes"] == 1440 and p["dauerlauf_intervall_s"] == 0.5
    assert p["commit"] == "abc1234-dirty"


@pytest.mark.parametrize(
    "env",
    [
        {"DAUERLAUF_MINUTES": "0"},
        {"DAUERLAUF_MINUTES": "-5"},
        {"DAUERLAUF_MINUTES": "1441"},
        {"DAUERLAUF_MINUTES": "eine Stunde"},
        {"DAUERLAUF_MINUTES": "nan"},
        {"DAUERLAUF_MINUTES": "inf"},
        {"DAUERLAUF_INTERVALL_S": "0"},
        {"DAUERLAUF_INTERVALL_S": "3601"},
        {"DAUERLAUF_SETTLE_S": "0"},
        {"DAUERLAUF_SETTLE_S": "x"},
    ],
)
def test_ungueltige_parameter_werden_abgelehnt(env):
    with pytest.raises(ValueError):
        parameter_aus_umgebung(env)


async def test_main_bricht_bei_ungueltigen_parametern_mit_1_ab(monkeypatch, capsys):
    monkeypatch.setenv("DAUERLAUF_MINUTES", "0")
    assert await main() == 1
    assert "ABBRUCH" in capsys.readouterr().err


# -- Erwartete Enden: aus Playbooks und Engine, nicht geraten --------------------------------------
def test_erwartete_enden_passen_zu_playbooks_und_engine(ctx):
    playbooks = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())
    assert set(PLAYBOOKS) == set(playbooks) == set(ERWARTETES_ENDE)
    for name, pb in playbooks.items():
        erwartet = ERWARTETES_ENDE[name]
        if pb.human_review:
            assert erwartet == ("wartet_auf_freigabe",) and "wartet_auf_freigabe" in WAITING
        else:
            assert erwartet[0] == "abgeschlossen" and "abgeschlossen" in DONE
    # Überweisung: Nach dem (Mock-)Versand bleibt nur der Befundrücklauf, der auf simulierte Zeit wartet.
    schritte = [s.agent for s in playbooks["ueberweisung_standard"].steps]
    assert schritte[-2:] == [VERSAND_AGENT, "ueb-befund-ruecklauf"]
    assert playbooks["ueberweisung_standard"].steps[-1].timeout_s is not None


# -- Prüfung 5: jedes Playbook erreicht sein Ende --------------------------------------------------
def _fall(ctx, case_id: str, playbook: str, status: str, versendet: bool | None = None) -> None:
    ctx.store.create_case(case_id, TYP[playbook], f"trace-{case_id}", {"synthetisch": True}, 0.0, "test")
    ctx.store.set_case_state(case_id, now_sim=0.0, playbook=playbook, status=status, step_index=0)
    if versendet is not None:
        ctx.store.save_step(
            case_id, f"8:{VERSAND_AGENT}", VERSAND_AGENT, "ok", {"versendet": versendet}, finished_sim=0.0
        )


def _alle_erreicht(ctx, praefix: str = "N") -> None:
    _fall(ctx, f"{praefix}-T", "termin_standard", "abgeschlossen")
    _fall(ctx, f"{praefix}-U", "ueberweisung_standard", "laeuft", versendet=True)
    _fall(ctx, f"{praefix}-A", "arztbrief_standard", "wartet_auf_freigabe")
    _fall(ctx, f"{praefix}-R", "abrechnung_quartal", "wartet_auf_freigabe")


def test_pruefung_5_besteht_wenn_jedes_playbook_sein_ende_erreicht(ctx):
    seit = time.time() - 1
    _alle_erreicht(ctx)
    _fall(ctx, "N-A2", "arztbrief_standard", "eskaliert")
    p, je = pruefe_playbooks(ctx.store, seit)
    assert p.bestanden, p.befunde
    assert je["ueberweisung_standard"]["zustaende"] == {"wartet_nach_versand": 1}
    assert je["arztbrief_standard"] == {
        "neu": 2,
        "erreicht": 1,
        "erwartet": "wartet_auf_freigabe",
        "zustaende": {"eskaliert": 1, "wartet_auf_freigabe": 1},
    }
    assert p.zahlen["eskaliert"] == 1  # gezählt, kein Fehler


def test_pruefung_5_scheitert_ohne_erreichtes_ende_eines_playbooks(ctx):
    seit = time.time() - 1
    _fall(ctx, "N-T", "termin_standard", "abgeschlossen")
    _fall(ctx, "N-U", "ueberweisung_standard", "laeuft")  # noch vor dem Versand
    _fall(ctx, "N-U2", "ueberweisung_standard", "laeuft", versendet=False)
    _fall(ctx, "N-A", "arztbrief_standard", "eskaliert")
    _fall(ctx, "N-A2", "arztbrief_standard", "abgeschlossen")  # nur durch einen Menschen möglich
    p, je = pruefe_playbooks(ctx.store, seit)
    assert not p.bestanden
    assert [b.split(":")[0] for b in p.befunde] == [
        "ueberweisung_standard",
        "arztbrief_standard",
        "abrechnung_quartal",
    ]
    assert "kein neuer Fall" in p.befunde[-1]
    assert je["ueberweisung_standard"]["erreicht"] == 0 and je["arztbrief_standard"]["erreicht"] == 0


def test_pruefung_5_zaehlt_nur_faelle_aus_dem_lauf(ctx):
    _alle_erreicht(ctx, "ALT")
    seit = time.time() + 0.01
    while time.time() <= seit:  # created_real der neuen Fälle liegt sicher hinter `seit`
        pass
    _fall(ctx, "N-T", "termin_standard", "abgeschlossen")
    p, je = pruefe_playbooks(ctx.store, seit)
    assert not p.bestanden and je["termin_standard"]["neu"] == 1
    assert sum(e["neu"] for e in je.values()) == 1


# -- Prüfung 6 und 7 -------------------------------------------------------------------------------
def test_pruefung_6_scheitert_mit_dead_letter_im_lauf(ctx):
    vorher = time.time() - 1
    ctx.store.add_dead_letter("stream:agent:x", "1-0", "ueb-parser", "Test", "{}", "N-1", "2:ueb-parser")
    p = pruefe_dead_letter(ctx.store, vorher)
    assert not p.bestanden and p.zahlen["dead_letter"] == 1 and "N-1" in p.befunde[0]
    assert pruefe_dead_letter(ctx.store, time.time() + 1).bestanden  # vor dem Lauf: zählt nicht


def _aufruf(ctx, mode: str = "mock", kosten: float = 0.0) -> None:
    ctx.store.log_llm_call(
        agent="ueb-parser",
        model="m",
        tier="worker",
        mode=mode,
        prompt_version="v1",
        status="ok",
        cost_usd=kosten,
    )


def test_pruefung_7_nur_mock_ohne_kosten_ohne_menschen(ctx):
    seit = time.time() - 1
    _aufruf(ctx)
    assert pruefe_ohne_eingriff(ctx.store, seit, "mock").bestanden
    assert not pruefe_ohne_eingriff(ctx.store, seit, "live").bestanden
    assert not pruefe_ohne_eingriff(ctx.store, time.time() + 1, "mock").bestanden  # Mock nicht belegt


def test_pruefung_7_scheitert_bei_live_oder_freigabe_nicht_bei_simulierten_kosten(ctx):
    seit = time.time() - 1
    _aufruf(ctx, kosten=0.01)  # der Mock bucht simulierte Kosten (src/core/llm.py)
    p = pruefe_ohne_eingriff(ctx.store, seit, "mock")
    assert p.bestanden and p.zahlen["simulierte_kosten_usd"] == 0.01

    seit = time.time()
    _aufruf(ctx)
    _aufruf(ctx, mode="live")
    assert not pruefe_ohne_eingriff(ctx.store, seit, "mock").bestanden

    seit = time.time()
    _aufruf(ctx)
    _fall(ctx, "N-A", "arztbrief_standard", "wartet_auf_freigabe")
    ctx.store.add_human_review("N-A", reason="Freigabe laut Playbook", created_sim=0.0)
    ctx.store.decide_review("N-A", "freigegeben", "mensch")
    p = pruefe_ohne_eingriff(ctx.store, seit, "mock")
    assert not p.bestanden and p.zahlen["freigaben_im_lauf_entschieden"] == 1


# -- Bericht ---------------------------------------------------------------------------------------
def test_verdichtung_zeigt_hoechstens_13_mit_erster_und_letzter():
    proben = [{"t": float(i)} for i in range(61)]
    gezeigt = bericht.verdichte(proben)
    assert len(gezeigt) == 13 and gezeigt[0]["t"] == 0 and gezeigt[-1]["t"] == 60
    assert [p["t"] for p in gezeigt] == sorted({p["t"] for p in gezeigt})
    assert bericht.verdichte(proben[:5]) == proben[:5]


def test_commit_hinweis():
    assert bericht.commit_hinweis("").startswith("unbekannt")
    assert "keinem Commit" in bericht.commit_hinweis("abc1234-dirty")
    assert bericht.commit_hinweis("abc1234") == "eingecheckter Stand"
