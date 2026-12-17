"""Ablauf der Eval: Läufe im eigenen Netz, Kritiker-Messung, Kennzahlen.

Ein Lauf = ein frisches Netz (`src/eval/netz.py`) mit denselben Fällen. Gemessen wird so:
- Fachliche Kennzahlen (Routing, Abrechnung, Belegtreue, Injection) und die Kritiker-Befundquote aus Lauf 1.
  Die weiteren Läufe dienen der Wiederholbarkeit; ihre Ergebnisse gingen in die Fachkennzahlen nur als
  Kopien ein, wenn sie identisch sind, und verzerrten sie, wenn nicht.
- Wiederholbarkeit, Kosten, Latenz, Schrittdauer, Neustarts und Dead Letter über alle Läufe.
"""

from __future__ import annotations

import time
from typing import Any

from src.agents.fallstrom.basis import read_gold
from src.eval import kennzahlen as k
from src.eval.akten import lade_akten
from src.eval.kritiker_messung import messe
from src.eval.netz import baue_netz, baue_pruefkontext, schliesse

MAX_S_JE_LAUF = 420.0
PARALLEL = 24


async def ein_lauf(
    ordner: str,
    nummer: int,
    je_typ: int,
    llm_mode: str = "mock",
    redis_url: str | None = None,
    parallel: int = PARALLEL,
    max_s: float = MAX_S_JE_LAUF,
) -> dict[str, Any]:
    """Ein vollständiger Lauf. Gibt Akten und Rohzahlen zurück; der Speicher wird danach geschlossen."""
    beginn = time.monotonic()
    netz = await baue_netz(ordner, nummer, llm_mode, redis_url)
    try:
        await netz.start()
        faelle = await netz.baue_faelle(je_typ)
        info = await netz.lauf(faelle, parallel, max_s)
        store = netz.ctx.store
        gold = read_gold(netz.ctx.settings.gold_path)
        ids = [fall.case_id for fall in faelle]
        akten = lade_akten(store, gold, ids, info["ende_real"])
        aufrufe = [
            {**zeile, "lauf": nummer}
            for zeile in store.query("SELECT agent, case_id, cost_usd, mode FROM llm_calls")
        ]
        schritte = store.query("SELECT agent, duration_ms FROM steps")
        dead = store.one("SELECT COUNT(*) AS n FROM dead_letter")
        stubs = netz.stubs()
        neustarts = netz.neustarts()
        gesendet = netz.bus.gesendet
        playbooks = netz.engine.playbooks
    finally:
        await schliesse(netz, eigenes_redis_leeren=bool(redis_url))
    status: dict[str, dict[str, int]] = {}
    for akte in akten:
        zeile = status.setdefault(akte["type"], {})
        zeile[str(akte["status"])] = zeile.get(str(akte["status"]), 0) + 1
    return {
        "nummer": nummer,
        "akten": akten,
        "aufrufe": aufrufe,
        "schritte": schritte,
        "dead_letter": int(dead["n"]) if dead else 0,
        "gesendet": gesendet,
        "neustarts": [{"agent": a, "restarts": n} for a, n in sorted(neustarts.items())],
        "stubs": stubs,
        "playbooks": playbooks,
        "faelle": len(ids),
        "nicht_angelegt": info["nicht_angelegt"],
        "nicht_am_ende": info["nicht_am_ende"],
        "uhr_spruenge_tage": list(netz.spruenge),
        "status_je_typ": status,
        "dauer_s": round(time.monotonic() - beginn, 1),
    }


async def kritiker_proben(ordner: str, lauf: dict[str, Any], llm_mode: str = "mock") -> list[dict[str, Any]]:
    ctx = await baue_pruefkontext(ordner, llm_mode)
    try:
        return await messe(ctx, lauf["akten"], lauf["playbooks"])
    finally:
        ctx.store.close()
        await ctx.redis.aclose()


def kennzahlen_berechnen(laeufe: list[dict[str, Any]], proben: list[dict[str, Any]]) -> dict[str, Any]:
    """Alle zehn Kennzahlen aus den Rohdaten der Läufe (reine Rechnung)."""
    erster = laeufe[0]["akten"] if laeufe else []
    alle_akten = [a for lauf in laeufe for a in lauf["akten"]]
    playbook_je_fall = {
        f"{lauf['nummer']}|{a['case_id']}": a["playbook"] for lauf in laeufe for a in lauf["akten"]
    }
    faelle_je_playbook: dict[str, int] = {}
    for akte in alle_akten:
        faelle_je_playbook[akte["playbook"]] = faelle_je_playbook.get(akte["playbook"], 0) + 1
    dead = sum(lauf["dead_letter"] for lauf in laeufe)
    gesendet = sum(lauf["gesendet"] for lauf in laeufe)
    return {
        "routing": k.routing(erster),
        "abrechnung": k.abrechnung_fehler(erster),
        "belegtreue": k.belegtreue(erster),
        "kritiker": k.kritiker_befundquote(proben),
        "injection": k.injection(erster),
        "wiederholbarkeit": k.wiederholbarkeit([lauf["akten"] for lauf in laeufe]),
        "kosten": k.kosten_pro_fall(
            [a for lauf in laeufe for a in lauf["aufrufe"]], playbook_je_fall, faelle_je_playbook
        ),
        "latenz": k.latenz(alle_akten),
        "schrittdauer": k.schrittdauer([s for lauf in laeufe for s in lauf["schritte"]]),
        "neustarts": k.neustarts([z for lauf in laeufe for z in lauf["neustarts"]]),
        "dead_letter": {**k.dead_letter_quote(dead, gesendet), "zeilen": dead, "gesendet": gesendet},
    }


def vollstaendig(laeufe: list[dict[str, Any]], erwartet: int) -> tuple[bool, list[str]]:
    """Vollständig: erwartete Zahl an Läufen, jeder Fall angelegt und in einem Endzustand."""
    gruende = []
    if len(laeufe) < erwartet:
        gruende.append(f"nur {len(laeufe)} von {erwartet} Läufen")
    for lauf in laeufe:
        if lauf["nicht_angelegt"]:
            gruende.append(f"Lauf {lauf['nummer']}: {len(lauf['nicht_angelegt'])} Fälle nicht angelegt")
        if lauf["nicht_am_ende"]:
            gruende.append(
                f"Lauf {lauf['nummer']}: {len(lauf['nicht_am_ende'])} Fälle nicht in einem Endzustand "
                f"(z. B. {', '.join(lauf['nicht_am_ende'][:5])})"
            )
    return not gruende, gruende
