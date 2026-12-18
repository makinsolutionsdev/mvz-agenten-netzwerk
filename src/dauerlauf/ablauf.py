"""Dauerlauf: ein laufendes Mock-Netz eine einstellbare Zeit lang beobachten, ohne einzugreifen.

Der Lauf liest nur. Er schreibt nichts in Redis (keine Streams, keine Steuerlisten `control:`, kein
`review.decided`, keine Uhr) und nichts in die Datenbank. `tests/dauerlauf/test_kein_eingriff.py` belegt das
zweifach: statisch über den Quelltext dieses Pakets und im Lauf über Stellvertreter für Redis und Store, die
jeden Aufruf außerhalb einer Liste reiner Lesebefehle melden.

Ablauf:
1. Stichproben im Abstand `intervall_s` über `dauer_s` (Agenten, Queues, Fälle je Playbook und Zustand,
   Dead Letter, Neustarts, Einspeisepause und Rückstau, Kosten).
2. Am Ende dieselbe Beruhigung wie im Chaos-Test (`src/chaos/ablauf.py`): Die Prüfungen laufen wiederholt,
   bis sie bestehen oder `settle_s` vorbei ist; Verlust und Stillstand zählen erst in zwei Beobachtungen.
3. Sieben Prüfungen. 1–4 sind die Prüfungen des Chaos-Tests (`src/chaos/pruefungen.py`), mit dem Beginn
   des Fensters als Bezugspunkt („Ende der Störungen“ dort = Beginn des Dauerlaufs hier). 5–7 kommen dazu:
   jedes der vier Playbooks erreicht sein Ende, kein Dead Letter, nur Mock und kein menschlicher Eingriff.
   Kosten werden berichtet, nicht bewertet: Auch der Mock bucht simulierte Kosten (`src/core/llm.py`).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from src.chaos.ablauf import UEBERFAELLIG_ECHT_S, _ereignisse, _watchdog_neustarts
from src.chaos.pruefungen import (
    MINDEST_NEU_BEENDET,
    STILLSTAND_S,
    VERSAND_AGENT,
    Pruefung,
    _json,
    einspeisepause_bis,
    pruefe_agenten,
    pruefe_dubletten,
    pruefe_fortschritt,
    pruefe_verlust,
    zustandsmarken,
)
from src.chaos.vorbedingung import mock_urteil
from src.core.bus import DELAYED, EVENTS, agent_stream, group_name

# Erwartetes Ende je Playbook (Namen aus playbooks/*.yaml, Zustände aus src/core/engine.py):
# - termin_standard und ueberweisung_standard haben `human_review: false` → `abgeschlossen`.
# - arztbrief_standard und abrechnung_quartal haben `human_review: true` → `wartet_auf_freigabe`; abschließen
#   kann nur ein Mensch (`review.decided`), das wäre ein Eingriff.
# - ueberweisung_standard wartet nach dem (Mock-)Versand im Schritt `ueb-befund-ruecklauf` simulierte Tage auf
#   den Befund (Timeout 14 d); bei TIME_FACTOR 168 sind das rund 2 h echter Zeit. Gültiger Wartezustand ist
#   daher auch: Zustand `laeuft` mit gespeichertem Versandergebnis `versendet: true`.
PLAYBOOKS = ("termin_standard", "ueberweisung_standard", "arztbrief_standard", "abrechnung_quartal")
ERWARTETES_ENDE = {
    "termin_standard": ("abgeschlossen",),
    "ueberweisung_standard": ("abgeschlossen", "wartet_nach_versand"),
    "arztbrief_standard": ("wartet_auf_freigabe",),
    "abrechnung_quartal": ("wartet_auf_freigabe",),
}
OFFEN = ("angelegt", "laeuft")
ANZAHL_PRUEFUNGEN = 7


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


@dataclass
class Lauf:
    """Ergebnis eines Dauerlaufs, so wie es in den Bericht geht."""

    beginn: float
    dauer_s: float
    intervall_s: float
    ende_fenster: float = 0.0
    ende: float = 0.0
    stichproben: list[dict[str, Any]] = field(default_factory=list)
    pruefungen: list[Pruefung] = field(default_factory=list)
    beruhigung: dict[str, Any] = field(default_factory=dict)
    betrieb: dict[str, Any] = field(default_factory=dict)
    faelle: dict[str, Any] = field(default_factory=dict)
    playbooks: dict[str, Any] = field(default_factory=dict)
    einspeisepausen: list[dict[str, Any]] = field(default_factory=list)

    @property
    def bestanden(self) -> bool:
        return len(self.pruefungen) == ANZAHL_PRUEFUNGEN and all(p.bestanden for p in self.pruefungen)


# -- Stichproben -----------------------------------------------------------------------------------
async def _queues(ctx) -> dict[str, Any]:
    """Rückstau je Agent (noch nicht zugestellt plus unbestätigt), Ereignisse der Engine, zurückgestellte Aufträge.
    Dieselbe Zählung wie die Backpressure der Generatoren (`Context.max_backlog`)."""
    je_agent: dict[str, int] = {}
    for spec in ctx.registry.agents:
        n = await ctx.bus.backlog(agent_stream(spec.name), group_name(spec.name))
        if n:
            je_agent[spec.name] = n
    engine = await ctx.bus.backlog(EVENTS, group_name("engine"))
    groesster = max(je_agent.items(), key=lambda kv: kv[1], default=("", 0))
    return {
        "summe_agenten": sum(je_agent.values()),
        "groesster_agent": groesster[0],
        "groesster_rueckstau": groesster[1],
        "ereignisse_engine": engine,
        "zurueckgestellt": int(await ctx.redis.zcard(DELAYED)),
        "je_agent": dict(sorted(je_agent.items())),
    }


def _faelle_je_playbook(store, seit: float) -> dict[str, dict[str, int]]:
    """Seit `seit` angelegte Fälle je Playbook und Zustand; ohne Zustand unter `ohne_zustand`."""
    rows = store.query(
        "SELECT COALESCE(s.playbook, '?') AS playbook, COALESCE(s.status, 'ohne_zustand') AS status,"
        " COUNT(*) AS n FROM cases c LEFT JOIN case_state s ON s.case_id=c.case_id"
        " WHERE c.created_real>=? GROUP BY 1, 2 ORDER BY 1, 2",
        (seit,),
    )
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        out.setdefault(r["playbook"], {})[r["status"]] = r["n"]
    return out


async def stichprobe(ctx, t0: float, basis: dict[str, Any]) -> dict[str, Any]:
    """Eine Stichprobe. Liest nur."""
    store, redis = ctx.store, ctx.redis
    now = time.time()
    agenten = await pruefe_agenten(store, redis, ctx.registry, ctx.settings.stale_after_s, now=now)
    queues = await _queues(ctx)
    groesster = max(queues["groesster_rueckstau"], queues["ereignisse_engine"])
    pause = await einspeisepause_bis(redis, now)
    aufrufe = store.query(
        "SELECT mode, COUNT(*) AS n, COALESCE(SUM(cost_usd), 0) AS kosten FROM llm_calls"
        " WHERE ts_real>=? GROUP BY mode",
        (t0,),
    )
    offen = store.one(
        "SELECT COUNT(*) AS n FROM case_state WHERE status IN ('angelegt', 'laeuft')",
    )["n"]
    return {
        "t": round(now - t0, 1),
        "zeit": _iso(now),
        "agenten_frisch": agenten.zahlen["frisch_und_laufend"],
        "agenten_erwartet": agenten.zahlen["erwartet"],
        "agenten_befunde": agenten.befunde[:3],
        "queues": queues,
        "faelle_neu_je_playbook": _faelle_je_playbook(store, t0),
        "faelle_offen_gesamt": offen,
        "dead_letter": store.one("SELECT COUNT(*) AS n FROM dead_letter WHERE ts_real>=?", (t0,))["n"],
        "eskalationen": store.one(
            "SELECT COUNT(*) AS n FROM human_review WHERE created_real>=? AND reason LIKE 'Eskalation%'",
            (t0,),
        )["n"],
        "neustarts_watchdog": await _watchdog_neustarts(redis) - basis["watchdog_neustarts"],
        "einspeisepause_bis": _iso(pause) if pause else None,
        "rueckstau": groesster >= ctx.settings.backpressure_max_len,
        "modellaufrufe": {r["mode"]: r["n"] for r in aufrufe},
        "simulierte_kosten_usd": round(sum(float(r["kosten"]) for r in aufrufe), 6),
    }


# -- Zusätzliche Prüfungen 5 bis 7 -----------------------------------------------------------------
def _versendet(store, seit: float) -> set[str]:
    """Seit `seit` angelegte Fälle mit gespeichertem Versandergebnis `versendet: true`."""
    rows = store.query(
        "SELECT t.case_id, t.result FROM steps t JOIN cases c ON c.case_id=t.case_id"
        " WHERE t.agent=? AND c.created_real>=?",
        (VERSAND_AGENT, seit),
    )
    out = set()
    for r in rows:
        result = _json(r["result"])
        if isinstance(result, dict) and result.get("versendet") is True:
            out.add(r["case_id"])
    return out


def pruefe_playbooks(store, seit: float) -> tuple[Pruefung, dict[str, dict[str, Any]]]:
    """Jedes der vier Playbooks hat seit `seit` neue Fälle, und mindestens einer davon hat sein erwartetes
    Ende oder einen gültigen Wartezustand erreicht (siehe ERWARTETES_ENDE). Eskalationen werden gezählt,
    sind aber kein Fehler. Gibt die Prüfung und die Zahlen je Playbook (mit Zuständen) zurück."""
    rows = store.query(
        "SELECT c.case_id, s.playbook, s.status FROM cases c LEFT JOIN case_state s ON s.case_id=c.case_id"
        " WHERE c.created_real>=?",
        (seit,),
    )
    versendet = _versendet(store, seit)
    je: dict[str, dict[str, Any]] = {
        pb: {"neu": 0, "erreicht": 0, "erwartet": " oder ".join(ERWARTETES_ENDE[pb]), "zustaende": {}}
        for pb in PLAYBOOKS
    }
    ohne_playbook = 0
    for r in rows:
        pb, status = r["playbook"], r["status"] or "ohne_zustand"
        if pb not in je:
            ohne_playbook += 1
            continue
        if pb == "ueberweisung_standard" and status == "laeuft" and r["case_id"] in versendet:
            status = "wartet_nach_versand"
        eintrag = je[pb]
        eintrag["neu"] += 1
        eintrag["zustaende"][status] = eintrag["zustaende"].get(status, 0) + 1
        eintrag["erreicht"] += 1 if status in ERWARTETES_ENDE[pb] else 0
    befunde: list[str] = []
    for pb, eintrag in je.items():
        eintrag["zustaende"] = dict(sorted(eintrag["zustaende"].items()))
        if eintrag["neu"] == 0:
            befunde.append(f"{pb}: kein neuer Fall im Lauf")
        elif eintrag["erreicht"] == 0:
            befunde.append(
                f"{pb}: {eintrag['neu']} neue Fälle, keiner hat {eintrag['erwartet']} erreicht "
                f"(Zustände: {eintrag['zustaende']})"
            )
    zahlen = {
        "je_playbook": {pb: f"{e['erreicht']} von {e['neu']} erreicht" for pb, e in je.items()},
        "eskaliert": sum(e["zustaende"].get("eskaliert", 0) for e in je.values()),
        "neue_faelle_ohne_bekanntes_playbook": ohne_playbook,
    }
    return Pruefung(5, "Jedes Playbook erreicht sein Ende", not befunde, zahlen, befunde), je


def pruefe_dead_letter(store, seit: float) -> Pruefung:
    rows = store.query(
        "SELECT agent, case_id, step, reason FROM dead_letter WHERE ts_real>=? ORDER BY id", (seit,)
    )
    befunde = [
        f"{r['case_id'] or '–'}: Schritt {r['step'] or '–'} (Agent {r['agent']}): {r['reason']}" for r in rows
    ]
    je_agent: dict[str, int] = {}
    for r in rows:
        je_agent[r["agent"]] = je_agent.get(r["agent"], 0) + 1
    return Pruefung(
        6, "Kein Dead Letter im Lauf", not rows, {"dead_letter": len(rows), "je_agent": je_agent}, befunde
    )


def pruefe_ohne_eingriff(store, seit: float, llm_mode: str) -> Pruefung:
    """Nur Mock-Aufrufe, keine Entscheidung eines Menschen über eine Freigabe im Lauf.
    Kosten sind kein Kriterium: Der Mock bucht simulierte Kosten nach `config/preise.yaml` (Modelle `mock-*`,
    `src/core/llm.py`), es fließt kein Geld. Sie stehen als `simulierte_kosten_usd` im Bericht.
    Steuerbefehle (`control:`) sind nach dem Abholen nicht mehr zu sehen; die prüft der Lauf nicht."""
    aufrufe = {
        r["mode"]: (r["n"], float(r["kosten"]))
        for r in store.query(
            "SELECT mode, COUNT(*) AS n, COALESCE(SUM(cost_usd), 0) AS kosten FROM llm_calls"
            " WHERE ts_real>=? GROUP BY mode",
            (seit,),
        )
    }
    mock_ok, grund = mock_urteil(llm_mode, {mode: n for mode, (n, _k) in aufrufe.items()})
    kosten = round(sum(k for _n, k in aufrufe.values()), 6)
    entschieden = store.query(
        "SELECT case_id, decided_by, status FROM human_review WHERE decided_real>=? ORDER BY id", (seit,)
    )
    befunde: list[str] = []
    if not mock_ok:
        befunde.append(grund)
    befunde += [
        f"{r['case_id']}: Freigabe im Lauf entschieden ({r['status']}, durch {r['decided_by'] or '?'})"
        for r in entschieden
    ]
    zahlen = {
        "modellaufrufe_nach_modus": {mode: n for mode, (n, _k) in aufrufe.items()},
        "simulierte_kosten_usd": kosten,
        "freigaben_im_lauf_entschieden": len(entschieden),
        "modus": grund,
    }
    return Pruefung(7, "Nur Mock, kein Eingriff eines Menschen", not befunde, zahlen, befunde)


# -- Ablauf ----------------------------------------------------------------------------------------
async def _schlafe_bis(ziel: float) -> None:
    rest = ziel - time.time()
    if rest > 0:
        await asyncio.sleep(rest)


async def beobachte(
    ctx,
    dauer_s: float,
    intervall_s: float,
    settle_s: float = 180.0,
    schonfrist_s: float = 45.0,
    log=print,
) -> Lauf:
    """Beobachtet `dauer_s` Sekunden, nimmt alle `intervall_s` Sekunden eine Stichprobe und prüft am Ende.
    Liest ausschließlich."""
    store, redis, registry = ctx.store, ctx.redis, ctx.registry
    # Wie im Chaos-Test: Stillstand ab 60 s, in kurzen Läufen ein Drittel der Beruhigungszeit.
    stillstand_s = min(STILLSTAND_S, max(2.0, settle_s / 3))
    ueberfaellig_ab_s = UEBERFAELLIG_ECHT_S * ctx.clock.factor
    t0 = time.time()
    lauf = Lauf(beginn=t0, dauer_s=dauer_s, intervall_s=intervall_s)
    basis = {
        "faelle": store.one("SELECT COUNT(*) AS n FROM cases")["n"],
        "watchdog_neustarts": await _watchdog_neustarts(redis),
    }
    vorher = zustandsmarken(store)  # Zustandsmarken am Beginn: Bezugspunkt der Prüfung 4
    pausen: dict[str, Any] = {"letzte": None}

    async def nimm() -> None:
        probe = await stichprobe(ctx, t0, basis)
        lauf.stichproben.append(probe)
        if probe["einspeisepause_bis"] and probe["einspeisepause_bis"] != pausen["letzte"]:
            pausen["letzte"] = probe["einspeisepause_bis"]
            lauf.einspeisepausen.append({"gesehen": probe["zeit"], "bis": probe["einspeisepause_bis"]})
        log(
            f"[{probe['t']:7.1f} s] Agenten {probe['agenten_frisch']}/{probe['agenten_erwartet']}, "
            f"Rückstau {probe['queues']['summe_agenten']}, offen {probe['faelle_offen_gesamt']}, "
            f"Dead Letter {probe['dead_letter']}"
        )

    ende = t0 + dauer_s
    naechste = t0
    while True:
        if time.time() >= naechste:
            await nimm()
            naechste += intervall_s
            while naechste <= time.time():  # eine lange Stichprobe holt nicht nach
                naechste += intervall_s
        if time.time() >= ende:
            break
        await _schlafe_bis(min(naechste, ende))
    if not lauf.stichproben or lauf.stichproben[-1]["t"] < dauer_s:
        await nimm()  # Stichprobe am Ende des Fensters
    lauf.ende_fenster = t_fenster = time.time()
    log(f"[{t_fenster - t0:7.1f} s] Ende des Fensters, Endprüfung mit Beruhigung höchstens {settle_s:g} s")

    abstand = max(0.05, min(5.0, settle_s / 6))
    frueher_verlust = None
    frueher_stehend = None
    runden = 0
    while True:
        await asyncio.sleep(abstand)
        p1 = await pruefe_agenten(store, redis, registry, ctx.settings.stale_after_s)
        now_sim = ctx.clock.now()
        p2 = await pruefe_verlust(
            store,
            redis,
            registry,
            frueher=frueher_verlust,
            schonfrist_s=schonfrist_s,
            now_sim=now_sim,
            ueberfaellig_ab_s=ueberfaellig_ab_s,
        )
        p4 = await pruefe_fortschritt(
            store,
            redis,
            registry,
            vorher,
            t0,
            frueher=frueher_stehend,
            now_sim=now_sim,
            ueberfaellig_ab_s=ueberfaellig_ab_s,
            stillstand_s=stillstand_s,
            mindest_neu_beendet=MINDEST_NEU_BEENDET,
            je_typ=True,
        )
        p5, je_playbook = pruefe_playbooks(store, t0)
        frueher_verlust, frueher_stehend = p2.merkmale, set(p4.merkmale)
        runden += 1
        fertig = p1.bestanden and p2.bestanden and p4.bestanden and p5.bestanden
        if runden >= 2 and (fertig or time.time() - t_fenster >= settle_s):
            break
    p3 = await pruefe_dubletten(store, redis)
    p6 = pruefe_dead_letter(store, t0)
    p7 = pruefe_ohne_eingriff(store, t0, ctx.settings.llm_mode)
    lauf.ende = time.time()
    lauf.pruefungen = [p1, p2, p3, p4, p5, p6, p7]
    lauf.playbooks = je_playbook
    lauf.beruhigung = {
        "hoechstens_s": settle_s,
        "gebraucht_s": round(lauf.ende - t_fenster, 1),
        "beobachtungen": runden,
        "abstand_s": abstand,
        "vorzeitig_beendet": fertig,
        "stillstand_ab_s": stillstand_s,
        "ueberfaellig_ab_simulierte_s": ueberfaellig_ab_s,
        "mindestens_neu_regulaer_beendet": MINDEST_NEU_BEENDET,
    }
    lauf.betrieb = await _betrieb(ctx, t0, basis)
    lauf.faelle = _fallzahlen(store, t0, t_fenster, basis)
    return lauf


async def _betrieb(ctx, t0: float, basis: dict[str, Any]) -> dict[str, Any]:
    store, redis = ctx.store, ctx.redis
    ereignisse = await _ereignisse(ctx, t0)
    aufrufe = store.query(
        "SELECT status, COUNT(*) AS n FROM llm_calls WHERE ts_real>=? GROUP BY status ORDER BY status", (t0,)
    )
    entscheidungen = store.query(
        "SELECT decision, COUNT(*) AS n FROM orchestrator_decisions WHERE ts_real>=? GROUP BY decision"
        " ORDER BY decision",
        (t0,),
    )
    return {
        "dead_letter": store.one("SELECT COUNT(*) AS n FROM dead_letter WHERE ts_real>=?", (t0,))["n"],
        "eskalationen": store.one(
            "SELECT COUNT(*) AS n FROM human_review WHERE created_real>=? AND reason LIKE 'Eskalation%'",
            (t0,),
        )["n"],
        "neustarts_vom_watchdog_angeordnet": await _watchdog_neustarts(redis) - basis["watchdog_neustarts"],
        "neustarts_ereignis_agent_restarted": ereignisse["agent_restarted_gesamt"],
        "davon_selbstheilung_des_watchdogs_durch_den_supervisor": ereignisse[
            "agent_restarted_selbstheilung_watchdog"
        ],
        "modellaufrufe_nach_status": {r["status"]: r["n"] for r in aufrufe},
        "entscheidungen_des_orchestrators": {r["decision"]: r["n"] for r in entscheidungen},
        "ereignisse": ereignisse["je_typ"],
        "ereignisse_quelle": "Tabelle audit (ts_real ab Beginn des Laufs)",
        "audit_bei_zaehlung_eingeholt": ereignisse["audit_eingeholt"],
        "luecken_im_audit": ereignisse["luecken_im_audit"],
    }


def _fallzahlen(store, t0: float, t_fenster: float, basis: dict[str, Any]) -> dict[str, Any]:
    nach_typ = store.query(
        "SELECT type, COUNT(*) AS n FROM cases WHERE created_real>=? GROUP BY type ORDER BY type", (t0,)
    )
    nach_status = store.query(
        "SELECT COALESCE(s.status, 'ohne_zustand') AS status, COUNT(*) AS n FROM cases c"
        " LEFT JOIN case_state s ON s.case_id=c.case_id WHERE c.created_real>=? GROUP BY 1 ORDER BY 1",
        (t0,),
    )
    im_fenster = store.one(
        "SELECT COUNT(*) AS n FROM cases WHERE created_real>=? AND created_real<?", (t0, t_fenster)
    )["n"]
    return {
        "vor_dem_lauf_vorhanden": basis["faelle"],
        "im_lauf_angelegt": sum(r["n"] for r in nach_typ),
        "davon_im_fenster": im_fenster,
        "gemessene_einspeisung_je_stunde_im_fenster": round(im_fenster / max(1.0, t_fenster - t0) * 3600),
        "im_lauf_angelegt_nach_typ": {r["type"]: r["n"] for r in nach_typ},
        "im_lauf_angelegt_nach_status_am_ende": {r["status"]: r["n"] for r in nach_status},
    }
