"""B26, Schwerpunkt 2: Befundrücklauf und Frist im Netz mit allen echten Agenten.

Die Uhr wird von Hand gestellt. Jeder Test behauptet die zugesagte Eigenschaft; ein roter Test ist ein Befund.
"""

from __future__ import annotations

import pytest

from src.agents.ueberweisung import _hilfen_b19 as h19
from src.core import messages as m
from tests.conftest import Net, wait_for

from . import b26_hilfen as b

WARTEN = "ueb-befund-ruecklauf"
WAECHTER = "ueb-fristen-waechter"
VERSAND = "ueb-versand-kim-mock"
SCHRITT = b.UEB_SCHRITTE[8]


def fall_mit_plan(art: str, vorsatz: str, tage: int | None = None) -> str:
    for n in range(1, 100000):
        case_id = f"B26-{vorsatz}-{n:05d}"
        plan = h19.ruecklauf_plan(case_id)
        if plan.art == art and (tage is None or plan.tage == tage):
            return case_id
    raise AssertionError("keine passende Fallkennung")


async def bis_zum_warten(ctx, art: str, vorsatz: str, tage: int | None = None, **felder) -> str:
    """Eigene vollständige Überweisung durch alle echten Agenten, bis der Rücklauf zurückgestellt ist."""
    case_id = fall_mit_plan(art, vorsatz, tage)
    await ctx.new_case("ueberweisung", b.ueberweisung(**felder), "b26", case_id=case_id)

    async def wartet() -> bool:
        return b.schritt(ctx, case_id) == SCHRITT and len(await b.zurueckgestellt(ctx, case_id)) == 1

    await wait_for(wartet, max_s=20)
    assert b.status(ctx, case_id) == "laeuft"
    versand = ctx.store.get_results(case_id)[VERSAND]
    assert versand["versendet"] is True and versand["mock"] is True
    return case_id


def schritte(ctx, case_id: str) -> list[str]:
    return [s["step"] for s in ctx.store.get_steps(case_id)]


async def typen(ctx, case_id: str) -> list[str]:
    return [e.type for e in await b.events(ctx, case_id)]


# -- Normalfälle mit den echten Vorstufen (B19 hat sie nur mit Ersatz-Ergebnissen geprüft) -------
async def test_befund_kommt_mit_echten_vorstufen(net, ctx):
    case_id = await bis_zum_warten(ctx, "kommt", "K", tage=4)
    b.vor(ctx, 3.5)
    await b.engine_takte(ctx)
    assert b.status(ctx, case_id) == "laeuft"
    b.vor(ctx, 0.6)
    await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
    assert schritte(ctx, case_id) == b.UEB_SCHRITTE
    befund = ctx.store.get_results(case_id)[WARTEN]
    assert (befund["befund_eingegangen"], befund["tage"], befund["zuordnung_eindeutig"]) == (True, 4, True)
    assert WAECHTER not in ctx.store.get_results(case_id)
    assert m.STEP_TIMEOUT not in await typen(ctx, case_id)
    # Ergebnis ohne Pseudonym
    assert "SYN-P-900001" not in b.ergebnisse_als_text(ctx, case_id)


async def test_befund_kommt_nie_frist_dann_waechter_mit_echten_vorstufen(net, ctx):
    case_id = await bis_zum_warten(ctx, "nie", "N")
    b.vor(ctx, 13.9)
    await b.engine_takte(ctx)
    assert b.status(ctx, case_id) == "laeuft" and WAECHTER not in ctx.store.get_results(case_id)
    b.vor(ctx, 0.2)
    await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
    assert schritte(ctx, case_id) == [*b.UEB_SCHRITTE[:-1], f"{SCHRITT}~{WAECHTER}"]
    waechter = ctx.store.get_results(case_id)[WAECHTER]
    assert waechter["frist_ueberschritten"] is True and waechter["erinnerung_mock"] is True
    assert waechter["tage_seit_versand"] == 14
    assert waechter["frist_tage"] == 10  # Kardiologie laut ueberweisungsregel; die 14 Tage stehen im Playbook
    assert (await typen(ctx, case_id)).count(m.STEP_TIMEOUT) == 1


# -- Befund fällig UND Frist abgelaufen im selben Takt -----------------------------------------
@pytest.mark.parametrize("neustart", [False, True])
async def test_befund_von_tag_3_gewinnt_gegen_die_frist_auch_nach_pause(net, ctx, neustart):
    """Der Befund ist laut Plan an Tag 3 eingegangen. Steht das Netz bis Tag 14,5 (oder springt die Uhr),
    darf der Fall danach nicht als Fristüberschreitung enden und keine Erinnerung auslösen."""
    case_id = await bis_zum_warten(ctx, "kommt", "P", tage=3)
    netz = net
    if neustart:
        await net.stop()
    b.vor(ctx, 14.5)
    if neustart:
        netz = Net(ctx)
        await netz.start()
    try:
        await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
        await b.ruhig(ctx, 2)
    finally:
        if neustart:
            await netz.stop()
    res = ctx.store.get_results(case_id)
    print(
        "B26-MESSUNG Pause über Eingang und Frist:",
        schritte(ctx, case_id)[-2:],
        res.get(WAECHTER),
        res.get(WARTEN),
    )
    assert WAECHTER not in res, "Fristenwächter lief, obwohl der Befund seit Tag 3 vorlag"
    assert res[WARTEN]["befund_eingegangen"] is True


# -- Irrläufer -----------------------------------------------------------------------------------
async def test_irrlaeufer_mit_neustart_eine_meldung_dann_frist(net, ctx):
    case_id = await bis_zum_warten(ctx, "irrlaeufer", "I")
    tage = h19.ruecklauf_plan(case_id).tage
    b.vor(ctx, tage + 0.1)

    async def gemeldet():
        return [e for e in await b.events(ctx, case_id) if e.type == m.OPS_ALERT]

    await wait_for(gemeldet)
    await wait_for(lambda: _einer(ctx, case_id))
    assert b.status(ctx, case_id) == "laeuft" and ctx.store.get_step(case_id, SCHRITT) is None
    await net.stop()
    b.vor(ctx, 14.0)
    neu = Net(ctx)
    await neu.start()
    try:
        await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
        await b.ruhig(ctx, 2)
    finally:
        await neu.stop()
    assert f"{SCHRITT}~{WAECHTER}" in schritte(ctx, case_id)
    alerts = await gemeldet()
    assert [a.data["art"] for a in alerts] == ["befund-nicht-zuordenbar"]
    # Die Meldung nennt keine Kennung des fremden Befunds und kein Pseudonym.
    assert "SYN-P" not in str(alerts[0].data) and "FREMD" not in str(alerts[0].data)
    assert ctx.store.get_results(case_id).get(WARTEN) is None  # kein Befund zugeordnet


async def _einer(ctx, case_id) -> bool:
    return len(await b.zurueckgestellt(ctx, case_id)) == 1


# -- Doppelte Zustellung -------------------------------------------------------------------------
async def test_doppelte_zustellung_waehrend_des_wartens_und_bei_eingang(net, ctx):
    case_id = await bis_zum_warten(ctx, "kommt", "D", tage=2)
    auftrag = (await b.zurueckgestellt(ctx, case_id))[0]
    # Derselbe Auftrag kommt noch zweimal (Dubletten des Busses).
    await ctx.bus.send_task(auftrag)
    await ctx.bus.send_task(auftrag)
    await b.ruhig(ctx, 2)
    assert b.status(ctx, case_id) == "laeuft" and ctx.store.get_step(case_id, SCHRITT) is None
    assert ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, WARTEN)) == []
    b.vor(ctx, 2.1)
    await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
    await b.ruhig(ctx, 2)
    assert schritte(ctx, case_id) == b.UEB_SCHRITTE
    assert len(ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, WARTEN))) == 1
    assert (await typen(ctx, case_id)).count(m.CASE_COMPLETED) == 1
    assert await b.zurueckgestellt(ctx, case_id) == []
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_doppelte_zustellung_beim_irrlaeufer_meldet_einmal(net, ctx):
    case_id = await bis_zum_warten(ctx, "irrlaeufer", "E")
    auftrag = (await b.zurueckgestellt(ctx, case_id))[0]
    b.vor(ctx, h19.ruecklauf_plan(case_id).tage + 0.1)
    await ctx.bus.send_task(auftrag)
    await ctx.bus.send_task(auftrag)
    await b.ruhig(ctx, 3)
    alerts = [e for e in await b.events(ctx, case_id) if e.type == m.OPS_ALERT]
    assert len(alerts) == 1
    assert b.status(ctx, case_id) == "laeuft"


# -- „wiederholen“ -------------------------------------------------------------------------------
async def test_wiederholen_waehrend_des_wartens_verschiebt_die_14_tage_frist_nicht(net, ctx):
    """Die Frist von 14 Tagen zählt ab dem Versand. Ein „wiederholen“ an Tag 10 darf sie nicht neu starten."""
    case_id = await bis_zum_warten(ctx, "nie", "W")
    b.vor(ctx, 10.0)
    await b.engine_takte(ctx)
    await b.kommando(ctx, case_id, "wiederholen")
    await wait_for(lambda: b.schritt(ctx, case_id).startswith(f"{SCHRITT}#"))
    await b.ruhig(ctx, 2)
    b.vor(ctx, 4.6)  # Tag 14,6 nach dem Versand
    await b.ruhig(ctx, 3)
    state = ctx.store.get_case_state(case_id)
    versand_sim = h19.versand_zeit(ctx.store, case_id)
    print(
        "B26-MESSUNG wiederholen an Tag 10:",
        state["status"],
        state["step_id"],
        "Frist an Tag",
        round((state["deadline_sim"] - versand_sim) / b.TAG_S, 1) if state["deadline_sim"] else None,
    )
    assert WAECHTER in ctx.store.get_results(case_id), "an Tag 14,6 nach dem Versand lief kein Fristenwächter"


async def test_wiederholen_beim_irrlaeufer_meldet_nicht_doppelt(net, ctx):
    case_id = await bis_zum_warten(ctx, "irrlaeufer", "X")
    b.vor(ctx, h19.ruecklauf_plan(case_id).tage + 0.1)

    async def gemeldet():
        return [e for e in await b.events(ctx, case_id) if e.type == m.OPS_ALERT]

    await wait_for(gemeldet)
    await b.kommando(ctx, case_id, "wiederholen")
    await wait_for(lambda: b.schritt(ctx, case_id).startswith(f"{SCHRITT}#"))
    await b.ruhig(ctx, 3)
    alerts = await gemeldet()
    print("B26-MESSUNG Meldungen nach wiederholen beim Irrläufer:", len(alerts))
    assert len(alerts) == 1, "derselbe Irrläufer wurde mehrfach gemeldet"


async def test_wiederholen_nach_eskalation_am_policy_pruefer(net, ctx):
    """Eskalation vor dem Versand (Datenschutzbefund). „wiederholen“ prüft erneut und versendet nichts."""
    case_id = fall_mit_plan("kommt", "Y", tage=2)
    payload = b.ueberweisung(
        vorbefunde="Labor vom Vormonat ohne Auffälligkeiten, Arbeitgeber wurde informiert"
    )
    await ctx.new_case("ueberweisung", payload, "b26", case_id=case_id)
    await wait_for(lambda: b.status(ctx, case_id) == "eskaliert")
    assert b.schritt(ctx, case_id) == b.UEB_SCHRITTE[6]
    assert VERSAND not in ctx.store.get_results(case_id)
    await b.kommando(ctx, case_id, "wiederholen")
    await wait_for(lambda: f"{b.UEB_SCHRITTE[6]}#2" in schritte(ctx, case_id))
    await wait_for(lambda: b.status(ctx, case_id) == "eskaliert")
    await b.ruhig(ctx, 2)
    assert VERSAND not in ctx.store.get_results(case_id)
    assert len(b.offen(ctx, case_id)) == 1
    # Ein Mensch lehnt ab: Abbruch, kein Versand.
    await b.entscheide(ctx, case_id, "abgelehnt")
    await wait_for(lambda: b.status(ctx, case_id) == "abgebrochen")
    assert VERSAND not in ctx.store.get_results(case_id)


# -- Tag 60 --------------------------------------------------------------------------------------
async def test_tag_60_eskalierter_fall_spaetes_ergebnis_aendert_nichts(net, ctx):
    """Fall wartet (Befund kommt nie) und wird an Tag 5 von Hand eskaliert. An Tag 60 läuft die technische
    Obergrenze ab: Der Schritt endet mit `fail`, der Fall bleibt bei dem Menschen."""
    case_id = await bis_zum_warten(ctx, "nie", "T")
    b.vor(ctx, 5.0)
    await b.kommando(ctx, case_id, "eskalieren")
    await wait_for(lambda: b.status(ctx, case_id) == "eskaliert")
    b.vor(ctx, 20.0)  # Tag 25: keine Frist mehr, kein Wächter
    await b.ruhig(ctx, 3)
    assert b.status(ctx, case_id) == "eskaliert" and WAECHTER not in ctx.store.get_results(case_id)
    b.vor(ctx, 35.5)  # Tag 60,5
    await wait_for(lambda: ctx.store.get_step(case_id, SCHRITT) is not None, max_s=20)
    await b.ruhig(ctx, 2)
    spaet = ctx.store.get_step(case_id, SCHRITT)
    assert spaet["outcome"] == "fail" and spaet["result"]["befund_eingegangen"] is False
    assert spaet["result"]["tage"] == 60
    assert b.status(ctx, case_id) == "eskaliert" and len(b.offen(ctx, case_id)) == 1
    assert await b.zurueckgestellt(ctx, case_id) == []
    assert ctx.store.query("SELECT * FROM dead_letter") == []


async def test_tag_60_kommt_plan_nach_langer_pause(net, ctx):
    """Netz steht 61 Tage. Danach ist der Fall beendet (Frist), nichts bleibt zurückgestellt, kein Dead Letter."""
    case_id = await bis_zum_warten(ctx, "nie", "U")
    await net.stop()
    b.vor(ctx, 61.0)
    neu = Net(ctx)
    await neu.start()
    try:
        await wait_for(lambda: b.status(ctx, case_id) == "abgeschlossen")
        await b.ruhig(ctx, 3)
    finally:
        await neu.stop()
    res = ctx.store.get_results(case_id)
    print("B26-MESSUNG 61 Tage Pause, Plan nie:", schritte(ctx, case_id)[-2:], res.get(WAECHTER))
    assert WAECHTER in res and res[WAECHTER]["frist_ueberschritten"] is True
    assert await b.zurueckgestellt(ctx, case_id) == []
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    # Die Zahl der Tage seit dem Versand stimmt mit der Uhr überein.
    assert res[WAECHTER]["tage_seit_versand"] == 61


# -- Befund für eine Überweisung, die nie versendet wurde ---------------------------------------
async def test_kein_befund_fuer_eine_nie_versendete_ueberweisung(net, ctx):
    """Fachrichtung unbekannt: Rückfrage, nach „freigegeben“ scheitert der Matcher, nach „freigegeben“ der
    Versand (kein Empfänger). Gibt ein Mensch auch das frei, darf der Rücklauf keinen Befund zuordnen:
    Es wurde nie etwas versendet."""
    case_id = fall_mit_plan("kommt", "V", tage=1)
    await ctx.new_case(
        "ueberweisung", b.ueberweisung(ziel_fachrichtung="Zahnmedizin"), "b26", case_id=case_id
    )
    await wait_for(lambda: b.status(ctx, case_id) == "wartet_auf_rueckfrage")
    verlauf = []
    for _ in range(6):
        verlauf.append(f"{b.status(ctx, case_id)}@{b.schritt(ctx, case_id)}")
        if b.status(ctx, case_id) in ("abgeschlossen", "abgebrochen"):
            break
        if b.status(ctx, case_id) == "laeuft":
            b.vor(ctx, 1.5)
            await b.ruhig(ctx, 3)
            continue
        vorher = (b.status(ctx, case_id), b.schritt(ctx, case_id))
        await b.entscheide(ctx, case_id, "freigegeben")
        await wait_for(lambda vorher=vorher: (b.status(ctx, case_id), b.schritt(ctx, case_id)) != vorher)
        await b.ruhig(ctx, 2)
    verlauf.append(f"{b.status(ctx, case_id)}@{b.schritt(ctx, case_id)}")
    res = ctx.store.get_results(case_id)
    print(
        "B26-MESSUNG nie versendet, dreimal freigegeben:",
        verlauf,
        res.get(VERSAND, {}).get("versendet"),
        res.get(WARTEN),
    )
    assert res[VERSAND]["versendet"] is False
    assert not (res.get(WARTEN) or {}).get("befund_eingegangen"), (
        "Befund zugeordnet, obwohl nie versendet wurde"
    )


# -- Rückfrage ----------------------------------------------------------------------------------
async def test_freigabe_nach_rueckfrage_versendet_keine_unvollstaendige_ueberweisung(net, ctx):
    """Unvollständig → Rückfrage. Die Antwort kann nirgends eingetragen werden. Gibt ein Mensch frei,
    darf der Mock-Versand nicht `versendet: true` melden, solange die Pflichtangabe fehlt."""
    case_id = fall_mit_plan("kommt", "Z", tage=1)
    await ctx.new_case("ueberweisung", b.ueberweisung(diagnose=None), "b26", case_id=case_id)
    await wait_for(lambda: b.status(ctx, case_id) == "wartet_auf_rueckfrage")
    assert ctx.store.get_results(case_id)["ueb-vollstaendigkeit"]["fehlende_felder"] == ["diagnose"]
    await b.entscheide(ctx, case_id, "freigegeben")
    await wait_for(lambda: b.status(ctx, case_id) != "wartet_auf_rueckfrage")
    await b.ruhig(ctx, 3)
    res = ctx.store.get_results(case_id)
    print(
        "B26-MESSUNG Freigabe nach Rückfrage:",
        b.status(ctx, case_id),
        b.schritt(ctx, case_id),
        res.get(VERSAND),
    )
    assert not (res.get(VERSAND) or {}).get("versendet"), (
        "unvollständige Überweisung wurde als versendet gemeldet"
    )
