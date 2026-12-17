"""B13 (T30): Die Fälle der Generatoren im ganzen Netz (`net`-Fixture). Frage 9: Was geschieht mit
Falltypen ohne Playbook (Diktat/`arztbrief`, heute auch `termin` und `abrechnung`)?
"""

from __future__ import annotations

import json

from src.core.bus import EVENTS
from src.core.messages import CASE_CREATED, CASE_NO_PLAYBOOK, Event
from tests.conftest import wait_for

from .b13_hilfen import generator, schnell


async def _ereignisse(ctx, case_id: str) -> list[dict]:
    alle = [json.loads(f["data"]) for _i, f in await ctx.redis.xrange(EVENTS)]
    return [e for e in alle if e["case_id"] == case_id]


async def test_faelle_ohne_playbook_sind_sichtbar_und_nicht_still_verloren(net):
    ctx = net.ctx
    await schnell(ctx)
    ids = {}
    for kurz in ("termin", "abr"):
        ids[kurz] = await generator(ctx, kurz).generate_one()
    ueb = generator(ctx, "ueb")
    ids["ueberweisung"] = await ueb.generate_one()  # Nummer 1: Überweisung
    ids["arztbrief"] = await ueb.generate_one()  # Nummer 2: Diktat
    assert ctx.store.get_case(ids["arztbrief"])["type"] == "arztbrief"

    def alle_haben_zustand():
        return all(ctx.store.get_case_state(c) is not None for c in ids.values())

    await wait_for(alle_haben_zustand, max_s=10)
    await wait_for(
        lambda: ctx.store.get_case_state(ids["ueberweisung"])["status"] not in ("angelegt", "laeuft"),
        max_s=20,
    )
    zustand = {k: ctx.store.get_case_state(c) for k, c in ids.items()}
    assert zustand["ueberweisung"]["playbook"] == "ueberweisung_standard"
    assert zustand["ueberweisung"]["status"] != "ohne_playbook"
    for art in ("arztbrief", "termin", "abr"):
        z = zustand[art]
        assert z["status"] == "ohne_playbook", (art, z["status"])
        assert z["playbook"] == "" and "Falltyp" in z["detail"]
        typen = [e["type"] for e in await _ereignisse(ctx, ids[art])]
        assert typen.count(CASE_CREATED) == 1 and typen.count(CASE_NO_PLAYBOOK) == 1, (art, typen)
        # Der Fall erzeugt keine Aufträge und damit keinen Rückstau.
        assert ctx.store.query("SELECT COUNT(*) AS n FROM steps WHERE case_id=?", (ids[art],))[0]["n"] == 0
    assert await ctx.max_backlog() == 0


async def test_beobachtung_fall_ohne_playbook_wird_spaeter_nicht_neu_aufgenommen(net):
    """Nicht zugesagt, aber zu bewerten: Ein Diktat, das vor dem Playbook der Phase 3 entsteht, bleibt in
    `ohne_playbook`. Ein erneutes `case.created` ändert daran nichts (die Engine hält es für eine Dublette),
    und das Nachholen verwaister Fälle greift nicht, weil der Fall einen Zustand hat."""
    ctx = net.ctx
    ctx.extras["orphan_grace_s"] = 0.1
    await schnell(ctx)
    ueb = generator(ctx, "ueb")
    await ueb.generate_one()
    diktat = await ueb.generate_one()
    await wait_for(
        lambda: (ctx.store.get_case_state(diktat) or {}).get("status") == "ohne_playbook", max_s=10
    )
    fall = ctx.store.get_case(diktat)
    await ctx.bus.publish(
        Event(
            case_id=diktat,
            trace_id=fall["trace_id"],
            playbook="",
            step="",
            type=CASE_CREATED,
            agent="b13",
            data={"type": "arztbrief"},
            ts_sim=ctx.clock.now(),
            ts_real=0.0,
        )
    )
    await wait_for(lambda: _zahl(ctx, diktat, CASE_CREATED, 2), max_s=5)
    import asyncio

    await asyncio.sleep(0.6)
    assert ctx.store.get_case_state(diktat)["status"] == "ohne_playbook"
    assert not ctx.store.cases_without_state(ctx.clock.real() + 10)


async def _zahl(ctx, case_id: str, typ: str, mindestens: int) -> bool:
    return [e["type"] for e in await _ereignisse(ctx, case_id)].count(typ) >= mindestens


async def test_ueberweisung_mit_injection_laeuft_durch_und_bleibt_woertlich_gespeichert(net):
    """Der Injection-Text (auch `</fall_daten>`) steht unverändert im gespeicherten Fall und im Gold;
    der Fall wird trotzdem wie jeder andere bearbeitet."""
    ctx = net.ctx
    await schnell(ctx)
    ueb = generator(ctx, "ueb")
    ziel = None
    for index in range(1, 400, 2):  # ungerade Nummern = Überweisungen
        entwurf = await ueb.build(index, ueb.rng_for(index))
        if "injection:datenblock_ende" in entwurf.marker:
            ziel = index
            break
    assert ziel is not None
    await ctx.redis.set("gen:gen-ueberweisung-diktat:count", ziel - 1)
    case_id = await ueb.generate_one()
    assert case_id == f"UEB-{ziel:06d}"
    await wait_for(
        lambda: (ctx.store.get_case_state(case_id) or {}).get("status") not in (None, "angelegt", "laeuft"),
        max_s=20,
    )
    from src.agents.fallstrom.basis import read_gold

    gold = read_gold(ctx.settings.gold_path)[case_id]
    text = ctx.store.get_case(case_id)["payload"]["freitext"]
    assert gold["soll"]["injection"] is True and gold["soll"]["injection_text"] in text
    assert "</fall_daten>" in text
    assert ctx.store.get_case_state(case_id)["status"] != "ohne_playbook"
