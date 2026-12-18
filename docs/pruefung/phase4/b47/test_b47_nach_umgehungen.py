"""Nachprüfung: Umgehungsversuche gegen die Behebungen. `xfail(strict=True)` führt einen neuen Befund vor.

Parameter wie im 10-Minuten-Lauf (`fuehre_aus` mit `settle_max_s=180`): Stillstand ab 60 s, mindestens 3 neue
Fälle regulär beendet, Warteschlange eines tätigen Agenten bis 300 s. Gegenproben zeigen, dass die Prüfungen
den jeweils ähnlichen, behobenen Zustand erkennen.
"""

from __future__ import annotations

import json
import time

import pytest

from src.chaos.pruefungen import pruefe_fortschritt, pruefe_verlust, zustandsmarken
from src.core.agent import hb_key
from src.core.bus import agent_stream, group_name
from src.core.messages import Task
from src.eval import kennzahlen as k

ORT = "intake-router-standort"
SCHRITT_ORT = f"2:{ORT}"
STILLSTAND_S, MINDEST = 60.0, 3  # wie im 10-Minuten-Lauf


def _fall(ctx, case_id, status="laeuft", step=SCHRITT_ORT, agent=ORT, typ="termin", pb="termin_standard"):
    ctx.store.create_case(case_id, typ, f"t-{case_id}", {"synthetisch": True}, 0.0, "b47")
    if status is not None:
        ctx.store.set_case_state(
            case_id, now_sim=0.0, playbook=pb, status=status, step_index=2, step_id=step, agent=agent
        )


def _zeit(ctx, case_id, created=None, updated=None):
    if created is not None:
        ctx.store._exec("UPDATE cases SET created_real=? WHERE case_id=?", (created, case_id))
    if updated is not None:
        ctx.store._exec("UPDATE case_state SET updated_real=? WHERE case_id=?", (updated, case_id))


async def _auftrag(ctx, case_id):
    task = Task(case_id=case_id, trace_id="t", playbook="termin_standard", step=SCHRITT_ORT, agent=ORT)
    await ctx.bus.send_task(task)


def _neue_beendete(ctx, t_ende, n=MINDEST):
    for i in range(n):
        cid = f"B47-ABR-{i}"
        _fall(
            ctx,
            cid,
            status="wartet_auf_freigabe",
            step="",
            agent="",
            typ="abrechnung",
            pb="abrechnung_quartal",
        )
        _zeit(ctx, cid, created=t_ende + 1, updated=t_ende + 3)


async def _beide(ctx, vorher, t_ende, now):
    kw = dict(now=now, stillstand_s=STILLSTAND_S, mindest_neu_beendet=MINDEST)
    erste = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    p4 = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende, frueher=set(erste.merkmale), **kw
    )
    p2 = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, now=now)
    return p2, p4


# -- B47-10: die Beruhigung endet, bevor ein neuer Fall als stehend gelten kann ---------------------
@pytest.mark.xfail(
    strict=True, reason="B47-10: neue Fälle sind beim vorzeitigen Ende der Beruhigung jünger als 60 s"
)
async def test_neue_faelle_stehen_seit_dem_ende_der_stoerungen_beruhigung_10_s(ctx):
    """Wie im 10-Minuten-Bericht: Die Beruhigung endete nach 10,1 s (zwei bestandene Beobachtungen). Neun neue
    Terminfälle stehen seit ihrer Anlage (Agent untätig), drei neue Abrechnungsfälle sind in der Freigabe."""
    now = time.time()
    t_ende = now - 10.1
    vorher = zustandsmarken(ctx.store)
    for i in range(9):
        cid = f"B47-TRM-{i}"
        _fall(ctx, cid)
        await _auftrag(ctx, cid)
        _zeit(ctx, cid, created=t_ende + 0.5, updated=t_ende + 0.6)
    _neue_beendete(ctx, t_ende)
    p2, p4 = await _beide(ctx, vorher, t_ende, now)
    print("B47-NACH b47_10:", p4.zahlen, p2.zahlen)
    assert not (p2.bestanden and p4.bestanden), "9 von 12 neuen Fällen stehen, Beruhigung endet bestanden"


async def test_gegenprobe_b47_10_dieselben_faelle_nach_70_s_werden_erkannt(ctx):
    now = time.time()
    t_ende = now - 70
    vorher = zustandsmarken(ctx.store)
    for i in range(9):
        cid = f"B47-TRM-{i}"
        _fall(ctx, cid)
        await _auftrag(ctx, cid)
        _zeit(ctx, cid, created=t_ende + 0.5, updated=t_ende + 0.6)
    _neue_beendete(ctx, t_ende)
    _p2, p4 = await _beide(ctx, vorher, t_ende, now)
    assert not p4.bestanden and p4.zahlen["davon_neue_faelle"] == 9


# -- B47-11: Warteschlangen-Ausnahme verdeckt einen in der Zustellung hängenden Auftrag --------------
async def _haengender_auftrag(ctx, alter_s):
    """Fall von vor dem Ende der Störungen; sein Auftrag wurde einem Verbraucher zugestellt, der danach
    verschwand (kill mitten im Schritt), und wird von niemandem zurückgeholt. Der Agent selbst arbeitet."""
    now = time.time()
    t_ende = now - 30
    _fall(ctx, "B47-PEL")
    _zeit(ctx, "B47-PEL", created=now - alter_s - 1, updated=now - alter_s)
    stream, gruppe = agent_stream(ORT), group_name(ORT)
    await ctx.bus.ensure_group(stream, gruppe)
    await _auftrag(ctx, "B47-PEL")
    await ctx.redis.xreadgroup(gruppe, "b47-tot", {stream: ">"}, count=1)
    await ctx.redis.set(hb_key(ORT, 0), json.dumps({"ts": now, "status": "arbeitet", "busy_since": now - 1}))
    vorher = zustandsmarken(ctx.store)
    _neue_beendete(ctx, t_ende)
    return vorher, t_ende, now


@pytest.mark.xfail(
    strict=True, reason="B47-11: hängende Zustellung bei tätigem Agenten gilt bis 300 s als Warten"
)
async def test_haengender_auftrag_bei_taetigem_agenten(ctx):
    vorher, t_ende, now = await _haengender_auftrag(ctx, alter_s=200)
    pending = await ctx.redis.xpending(agent_stream(ORT), group_name(ORT))
    p2, p4 = await _beide(ctx, vorher, t_ende, now)
    print("B47-NACH b47_11:", pending, p4.zahlen, p2.zahlen)
    assert not (p2.bestanden and p4.bestanden), (
        "Auftrag seit 200 s zugestellt und unbestätigt, trotzdem bestanden"
    )


async def test_gegenprobe_b47_11_nach_300_s_erkannt(ctx):
    vorher, t_ende, now = await _haengender_auftrag(ctx, alter_s=310)
    _p2, p4 = await _beide(ctx, vorher, t_ende, now)
    assert not p4.bestanden and any(b.startswith("B47-PEL") for b in p4.befunde)


# -- B47-13: Stub eines vorgelagerten Prüfers der Abrechnung -----------------------------------------
@pytest.mark.xfail(
    strict=True, reason="B47-13: Stub eines Abrechnungsprüfers ergibt Recall 0 % statt nicht gemessen"
)
def test_stub_eines_vorgelagerten_abrechnungspruefers():
    """`abr-korrektur-vorschlag` führt die Funde der fünf Prüfer zusammen. Läuft `abr-doppelabrechnung` als Stub,
    kann die Korrektur keine Doppelabrechnung melden; der Recall dieser Art hängt am Stub."""
    soll = {"falltyp": "abrechnung", "fehler": [{"art": "doppelabrechnung", "ziffern": ["03000"]}]}
    akten = [
        {
            "case_id": f"A{i}",
            "type": "abrechnung",
            "playbook": "abrechnung_quartal",
            "payload": {},
            "soll": soll,
            "marker": [],
            "results": {
                "intake-klassifizierer": {"falltyp": "abrechnung"},
                "abr-doppelabrechnung": {"stub": True, "hinweis": "Platzhalter"},
                "abr-korrektur-vorschlag": {"fehler": [], "fehler_gesamt": 0},
            },
            "outcomes": {},
            "schritte": [],
            "latenz_s": None,
        }
        for i in range(5)
    ]
    r = k.abrechnung_fehler(akten)["je_art"]["doppelabrechnung"]["recall"]
    print("B47-NACH b47_13:", r, k.quote_text(r))
    assert r["wert"] is None, k.quote_text(r)
