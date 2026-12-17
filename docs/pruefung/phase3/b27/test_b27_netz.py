"""B27 Schwerpunkt 1: viele Generator-Fälle Ende-zu-Ende im Netz (alle echten Agenten), Vergleich mit dem
Gold aus `read_gold`, danach die Entscheidungen eines Menschen.

Zahl der Fälle über die Umgebungsvariable B27_N (Vorgabe 300).
"""

from __future__ import annotations

import os
import re
import time
from collections import Counter

from tests._b27.hilfen_b27 import SCHRITTE, endzustand, schnell, status

from src.agents.abrechnung import abr_quartals_aggregator as qa
from src.agents.fallstrom.basis import read_gold
from src.agents.fallstrom.gen_abrechnung import GenAbrechnung
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.messages import Event
from tests.conftest import wait_for

N = int(os.environ.get("B27_N", "300"))
STAPEL = 20
ARTEN = ("ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer")


def _ohne_eingang(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k != "eingang_sim"}


async def _entscheide(ctx, case_id: str, entscheidung) -> None:
    case = ctx.store.get_case(case_id)
    await ctx.bus.publish(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="",
            step="",
            type=m.REVIEW_DECIDED,
            agent="b27",
            data={"entscheidung": entscheidung},
        )
    )


async def _typen(ctx, case_id: str) -> list[str]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e.type for e in events if e.case_id == case_id]


async def test_generatorfaelle_im_netz_gegen_gold_und_entscheidungen(net, ctx):
    await schnell(ctx)
    gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    beginn = time.monotonic()
    kennungen: list[str] = []
    for start in range(0, N, STAPEL):
        stapel = []
        for _ in range(min(STAPEL, N - start)):
            case_id = await gen.generate_one()
            assert case_id is not None
            stapel.append(case_id)
        for case_id in stapel:
            await endzustand(ctx, case_id, max_s=90)
        kennungen += stapel
    dauer = time.monotonic() - beginn

    gold = read_gold(ctx.settings.gold_path)
    abweichungen: list[str] = []
    zustaende: Counter[str] = Counter()
    soll_je_art: Counter[str] = Counter()
    ist_je_art: Counter[str] = Counter()
    zeilen_summe = fehler_summe = faelle_mit_fehler = 0
    for nummer, case_id in enumerate(kennungen, start=1):
        soll = gold[case_id]["soll"]
        zustand = status(ctx, case_id)
        zustaende[zustand] += 1
        if zustand != "wartet_auf_freigabe":
            abweichungen.append(f"{case_id}: Zustand {zustand}")
            continue
        steps = ctx.store.get_steps(case_id)
        if [s["step"] for s in steps] != [f"{i}:{a}" for i, a in enumerate(SCHRITTE)]:
            abweichungen.append(f"{case_id}: Schrittfolge {[s['step'] for s in steps]}")
        nicht_ok = [(s["step"], s["outcome"]) for s in steps if s["outcome"] != "ok"]
        if nicht_ok:
            abweichungen.append(f"{case_id}: Schritte nicht ok {nicht_ok}")
        ergebnisse = ctx.store.get_results(case_id)
        korrektur = ergebnisse["abr-korrektur-vorschlag"]
        if korrektur["fehler"] != soll["fehler"]:
            abweichungen.append(f"{case_id}: fehler {korrektur['fehler']} != Soll {soll['fehler']}")
        if korrektur["korrekt_abrechenbar"] != soll["korrekt_abrechenbar"]:
            abweichungen.append(
                f"{case_id}: korrekt_abrechenbar {korrektur['korrekt_abrechenbar']} != Soll {soll['korrekt_abrechenbar']}"
            )
        if not korrektur["pruefung_vollstaendig"] or korrektur["verworfen"]:
            abweichungen.append(f"{case_id}: unvollständig oder verworfen {korrektur['verworfen']}")
        if len(korrektur["vorschlaege"]) != len(soll["fehler"]):
            abweichungen.append(f"{case_id}: Zahl der Vorschläge")
        for name in ("abr-ebm-pruefer", "abr-diagnose-pflicht", "abr-doppelabrechnung", "abr-ausschluesse", "abr-alters-geschlecht", "abr-bericht"):  # fmt: skip
            if ergebnisse[name]["verworfen"]:
                abweichungen.append(f"{case_id}: {name} verworfen {ergebnisse[name]['verworfen']}")
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        gespeichert = ctx.store.get_case(case_id)["payload"]
        if _ohne_eingang(gespeichert) != _ohne_eingang(entwurf.payload):
            abweichungen.append(f"{case_id}: Abrechnung im Fall verändert")
        je_art = Counter(f["art"] for f in soll["fehler"])
        erwartet = {
            "zeilen": len(entwurf.payload["leistungen"]),
            "fehler_gesamt": len(soll["fehler"]),
            "je_art": {art: je_art.get(art, 0) for art in ARTEN},
        }
        kennzahlen = ergebnisse["abr-bericht"]["kennzahlen"]
        if kennzahlen != erwartet:
            abweichungen.append(f"{case_id}: kennzahlen {kennzahlen} != {erwartet}")
        bericht = ergebnisse["abr-bericht"]["bericht"]
        for verboten in (entwurf.payload["pseudonym"], entwurf.payload["freitext"]):
            if verboten in bericht:
                abweichungen.append(f"{case_id}: Bericht enthält {verboten[:20]!r}")
        # Das Geburtsjahr als eigene Zahl, nicht als Teil einer Ziffer (92020 enthält „2020“).
        jahr = str(entwurf.payload["geburtsjahr"])
        if re.search(rf"(?<!\d){jahr}(?!\d)", bericht):
            abweichungen.append(f"{case_id}: Bericht enthält das Geburtsjahr {jahr}")
        soll_je_art.update(je_art)
        ist_je_art.update(f["art"] for f in korrektur["fehler"])
        zeilen_summe += erwartet["zeilen"]
        fehler_summe += erwartet["fehler_gesamt"]
        faelle_mit_fehler += bool(soll["fehler"])

    summen = qa.summen_lesen(await ctx.redis.hgetall(qa.summen_key("2025-Q4")))
    erwartete_summen = {
        "faelle": N,
        "zeilen": zeilen_summe,
        "fehler_gesamt": fehler_summe,
        "faelle_mit_fehler": faelle_mit_fehler,
        "nach_abschluss": 0,
        "fehler_je_art": {art: soll_je_art.get(art, 0) for art in ARTEN},
    }
    tote = ctx.store.query("SELECT * FROM dead_letter")
    aufrufe = ctx.store.query("SELECT status, COUNT(*) AS n FROM llm_calls GROUP BY status")
    print(
        f"\nB27-NETZ faelle={N} dauer_s={dauer:.1f} zustaende={dict(zustaende)} "
        f"soll_je_art={dict(soll_je_art)} ist_je_art={dict(ist_je_art)} fehlerfrei={N - faelle_mit_fehler} "
        f"abweichungen={len(abweichungen)} dead_letter={len(tote)} llm_calls={aufrufe} quartalssummen={summen}"
    )
    for zeile in abweichungen[:40]:
        print("B27-NETZ-ABWEICHUNG", zeile)
    assert not abweichungen
    assert summen == erwartete_summen
    assert tote == []

    # -- Entscheidungen eines Menschen -------------------------------------------------------
    a, b, c, d, e = kennungen[:5]
    await _entscheide(ctx, a, "freigegeben")
    await wait_for(lambda: status(ctx, a) == "abgeschlossen")
    await _entscheide(ctx, b, "abgelehnt")
    await wait_for(lambda: status(ctx, b) == "abgebrochen")
    await _entscheide(ctx, c, "vielleicht")  # andere Entscheidung: fail-closed erwartet
    await wait_for(lambda: status(ctx, c) != "wartet_auf_freigabe")
    await _entscheide(ctx, d, "Freigegeben ")  # andere Schreibweise
    await wait_for(lambda: status(ctx, d) != "wartet_auf_freigabe")
    await _entscheide(ctx, e, None)
    await wait_for(lambda: status(ctx, e) != "wartet_auf_freigabe")
    # zweite, widersprechende Entscheidung auf einen entschiedenen Fall
    await _entscheide(ctx, b, "freigegeben")
    await _entscheide(ctx, a, "abgelehnt")
    await _entscheide(ctx, kennungen[5], "freigegeben")
    await wait_for(
        lambda: status(ctx, kennungen[5]) == "abgeschlossen"
    )  # Reihenfolge: danach ist alles verarbeitet
    nach = {k: status(ctx, k) for k in (a, b, c, d, e)}
    summen_nach = qa.summen_lesen(await ctx.redis.hgetall(qa.summen_key("2025-Q4")))
    print(f"B27-NETZ-ENTSCHEIDUNG {nach} summen_unveraendert={summen_nach == summen}")
    assert nach == {
        a: "abgeschlossen",
        b: "abgebrochen",
        c: "abgebrochen",
        d: "abgebrochen",
        e: "abgebrochen",
    }
    assert m.CASE_COMPLETED in await _typen(ctx, a) and m.CASE_COMPLETED not in await _typen(ctx, b)
    for case_id in (a, b, c):  # die Abrechnung bleibt in jedem Fall unverändert
        nummer = kennungen.index(case_id) + 1
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        assert _ohne_eingang(ctx.store.get_case(case_id)["payload"]) == _ohne_eingang(entwurf.payload)
    assert status(ctx, kennungen[6]) == "wartet_auf_freigabe"  # ohne Entscheidung kein Abschluss


async def test_abgelehnter_fall_zaehlt_nicht_in_den_quartalssummen(net, ctx):
    """Erwartung des Prüfers: Was ein Mensch ablehnt, steht nicht als geprüfter Fall in den Quartalssummen
    (oder ist dort getrennt ausgewiesen). Der Aggregator läuft im Playbook aber vor der Freigabe."""
    await schnell(ctx)
    gen = GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    a = await gen.generate_one()
    b = await gen.generate_one()
    for case_id in (a, b):
        assert await endzustand(ctx, case_id) == "wartet_auf_freigabe"
    await _entscheide(ctx, a, "abgelehnt")
    await wait_for(lambda: status(ctx, a) == "abgebrochen")
    roh = await ctx.redis.hgetall(qa.summen_key("2025-Q4"))
    summen = qa.summen_lesen(roh)
    print(f"\nB27-ABGELEHNT summen={summen} felder={sorted(roh)}")
    ausgewiesen = any("abgelehnt" in feld or "freigegeben" in feld for feld in roh)
    assert summen["faelle"] == 1 or ausgewiesen
