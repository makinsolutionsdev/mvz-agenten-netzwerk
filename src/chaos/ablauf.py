"""Ablaufsteuerung des Chaos-Tests: Plan aus dem Seed, Störungen, Beruhigungszeit, Prüfungen.

Gestört wird ausschließlich über das, was der Kern dafür vorsieht:
- `{"cmd": "kill", "agent": ...}` in `control:<gruppe>`: Der Supervisor beendet den Agenten, den
  Neustart ordnet der Watchdog an.
- `{"cmd": "crash"}` in `control:<gruppe>`: Der Gruppenprozess beendet sich hart, Docker startet ihn neu.
- `chaos:llm429_until`: Im Mock-Modus antwortet `llm.call` bis dahin mit 429.

Einzige Ausnahme ist die Sabotage (`CHAOS_SABOTAGE=verlust`): Sie löscht absichtlich einen Auftrag
aus einem Stream, damit der Test nachweislich scheitert.

Dieselbe Steuerung läuft in `tests/chaos/` gegen das Netz in einem Prozess, mit Sekunden statt Minuten.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from src.chaos.pruefungen import (
    MINDEST_NEU_BEENDET,
    STILLSTAND_S,
    Pruefung,
    einspeisepause_bis,
    pruefe_agenten,
    pruefe_dubletten,
    pruefe_fortschritt,
    pruefe_verlust,
    zustandsmarken,
)
from src.core import messages as m
from src.core.agent import INTAKE_PAUSE_MAX_S, hb_key
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.registry import GROUPS
from src.core.runner import SELF_HEALING, control_key, proc_key

CHAOS_429_KEY = "chaos:llm429_until"
ANZAHL_KILLS = 10
DAUER_429_S = 120.0  # zwei Minuten bei einem Lauf von mindestens zehn Minuten
STANDARD_DAUER_S = 600.0
# Ab dieser Lücke im Lebenszeichen des Gruppenprozesses gilt der Ausfall als beobachtet. Der Supervisor
# schreibt `hb:proc:<gruppe>` nach jedem Warten auf die Steuerliste (höchstens 1 s); im Normalbetrieb ist
# das Lebenszeichen deshalb kaum älter als 1 s. Das gemessene Höchstalter der nicht gestörten Gruppen steht
# als Vergleich im Bericht. Ein neuer Prozess schreibt sein erstes Lebenszeichen erst nach Start und
# einem ersten Warten von 1 s.
PROC_LUECKE_S = 1.5
UEBERFAELLIG_ECHT_S = 60.0  # echte Sekunden; die Engine gibt fällige Aufträge alle 0,5 s frei
CRASH_TAKT_S = 0.1  # so dicht wird beobachtet, solange der Gruppenprozess noch nicht zurück ist
VERSCHIEBEN_MAX_S = 60.0  # so lange wartet ein kill höchstens auf eine laufende Gruppe


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def _rund(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


def _s(value: Any) -> Any:
    return value.decode() if isinstance(value, bytes) else value


def _json(raw: Any) -> Any:
    try:
        return json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except (TypeError, ValueError, AttributeError):
        return None


@dataclass
class Plan:
    seed: int
    dauer_s: float
    kills: list[tuple[float, str]]  # (Sekunden nach Beginn, Agent)
    crash: tuple[float, str]  # (Sekunden nach Beginn, Gruppe)
    rate_429: tuple[float, float]  # (Sekunden nach Beginn, Dauer)

    def as_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "dauer_s": self.dauer_s,
            "kills": [{"t": round(t, 1), "agent": a} for t, a in self.kills],
            "crash": {"t": round(self.crash[0], 1), "gruppe": self.crash[1]},
            "rate_429": {"t": round(self.rate_429[0], 1), "dauer_s": round(self.rate_429[1], 1)},
        }


def plane(seed: int, dauer_s: float, registry) -> Plan:
    """Verteilt die Störungen zufällig über die Dauer. Derselbe Seed ergibt denselben Plan.
    Die 429-Phase dauert zwei Minuten; ist der Lauf kürzer als zehn Minuten, entsprechend anteilig
    (ein Fünftel der Dauer), damit ein Kurzlauf nicht nur aus 429 besteht."""
    rng = random.Random(seed)  # noqa: S311 - Testplan, keine Kryptografie
    namen = sorted(a.name for a in registry.agents)
    opfer = rng.sample(namen, min(ANZAHL_KILLS, len(namen)))
    kills = sorted((rng.uniform(0.02, 0.98) * dauer_s, agent) for agent in opfer)
    crash = (rng.uniform(0.1, 0.9) * dauer_s, rng.choice(list(GROUPS)))
    dauer_429 = DAUER_429_S * min(1.0, dauer_s / STANDARD_DAUER_S)
    return Plan(seed, dauer_s, kills, crash, (rng.uniform(0.0, dauer_s - dauer_429), dauer_429))


class Stoerer:
    """Die drei Störungen, über Steuerliste und Chaos-Schlüssel. Tests ersetzen `crash`."""

    def __init__(self, redis) -> None:
        self.redis = redis

    async def kill(self, gruppe: str, agent: str) -> None:
        await self.redis.rpush(control_key(gruppe), json.dumps({"cmd": "kill", "agent": agent}))

    async def crash(self, gruppe: str) -> None:
        await self.redis.rpush(control_key(gruppe), json.dumps({"cmd": "crash"}))

    async def rate_429(self, dauer_s: float) -> None:
        await self.redis.set(CHAOS_429_KEY, time.time() + dauer_s, ex=int(dauer_s) + 60)


@dataclass
class Lauf:
    """Ergebnis eines Laufs, so wie es in den Bericht geht."""

    plan: Plan
    beginn: float
    ende_stoerungen: float = 0.0
    ende: float = 0.0
    zeitleiste: list[dict[str, Any]] = field(default_factory=list)
    pruefungen: list[Pruefung] = field(default_factory=list)
    betrieb: dict[str, Any] = field(default_factory=dict)
    faelle: dict[str, Any] = field(default_factory=dict)
    beruhigung: dict[str, Any] = field(default_factory=dict)
    sabotage: dict[str, Any] | None = None
    einspeisepause: dict[str, Any] = field(default_factory=dict)

    @property
    def bestanden(self) -> bool:
        ok = len(self.pruefungen) == 4 and all(p.bestanden for p in self.pruefungen)
        # Eine angeforderte Sabotage, die nicht ausgeführt werden konnte, ist kein bestandener Lauf.
        return ok and (self.sabotage is None or bool(self.sabotage.get("ausgefuehrt")))

    def eintrag(self, art: str, ziel: str, detail: str = "", ts: float | None = None) -> None:
        ts = time.time() if ts is None else ts
        self.zeitleiste.append(
            {"t": round(ts - self.beginn, 1), "zeit": _iso(ts), "art": art, "ziel": ziel, "detail": detail}
        )


async def _beat(redis, agent: str) -> dict[str, Any]:
    beat = _json(await redis.get(hb_key(agent)))
    return beat if isinstance(beat, dict) else {}


async def _proc_alter(redis, gruppe: str) -> float | None:
    proc = _json(await redis.get(proc_key(gruppe)))
    return time.time() - float(proc["ts"]) if isinstance(proc, dict) and "ts" in proc else None


AUDIT_GRUPPE = group_name("audit-logger")


async def _audit_eingeholt(redis, max_s: float = 15.0) -> bool:
    """Wartet, bis der Audit-Logger `stream:events` vollständig gelesen und bestätigt hat (höchstens `max_s`)."""
    ende = time.time() + max_s
    while True:
        try:
            gruppen = {_s(g.get("name")): g for g in await redis.xinfo_groups(EVENTS)}
        except Exception:
            return False
        g = gruppen.get(AUDIT_GRUPPE)
        if g is not None and int(g.get("pending") or 0) == 0 and int(g.get("lag") or 0) == 0:
            return True
        if time.time() >= ende:
            return False
        await asyncio.sleep(0.5)


async def _ereignisse(ctx, seit: float) -> dict[str, Any]:
    """Zählt Ereignisse seit `seit` aus der Tabelle `audit` (vollständig), nicht aus `stream:events`: Den Stream
    kürzt der Audit-Logger auf die neuesten Einträge (B47-12). Meldungen zusätzlich nach Art. Neustarts getrennt:
    die Selbstheilung des Watchdogs durch den Supervisor (ohne Anordnung des Watchdogs) und alle übrigen."""
    eingeholt = await _audit_eingeholt(ctx.redis)
    zahl: dict[str, int] = {}
    selbstheilung = 0
    for r in ctx.store.query("SELECT action, detail FROM audit WHERE ts_real>=?", (seit,)):
        typ = str(r["action"])
        zahl[typ] = zahl.get(typ, 0) + 1
        if typ in (m.OPS_ALERT, m.AGENT_RESTARTED):
            detail = _json(r["detail"]) or {}
            if typ == m.OPS_ALERT:
                art = f"{typ}:{detail.get('art', '?')}"
                zahl[art] = zahl.get(art, 0) + 1
            elif detail.get("betrifft") == SELF_HEALING:
                selbstheilung += 1
    return {
        "je_typ": dict(sorted(zahl.items())),
        "agent_restarted_gesamt": zahl.get(m.AGENT_RESTARTED, 0),
        "agent_restarted_selbstheilung_watchdog": selbstheilung,
        "audit_eingeholt": eingeholt,
        "luecken_im_audit": zahl.get("audit.luecke", 0) + zahl.get("ereignis.verloren", 0),
    }


async def sabotiere_verlust(ctx, stoerer: Stoerer, lauf: Lauf, max_s: float = 90.0) -> dict[str, Any]:
    """Löscht den Auftrag eines laufenden Falls aus dem Stream, sodass er nie bearbeitet wird.

    Ein Auftrag, den ein Agent schon in Arbeit hat, wird trotz Löschen fertig. Deshalb wird der Agent
    des ersten Playbook-Schritts zuerst über die Steuerliste beendet; der nächste Auftrag, der danach
    in seinem Stream ankommt, ist noch niemandem zugestellt und wird gelöscht. Der Watchdog startet den
    Agenten wie bei jedem kill neu. Gelingt es nicht (der Agent war schneller zurück), wird es erneut
    versucht. Am Ende wird geprüft, dass der Fall wirklich ohne Ergebnis auf dem Schritt steht."""
    redis, store = ctx.redis, ctx.store
    row = store.one(
        "SELECT agent FROM steps WHERE step LIKE '0:%' GROUP BY agent ORDER BY COUNT(*) DESC LIMIT 1"
    )
    agent = row["agent"] if row else "intake-klassifizierer"
    spec = ctx.registry.get(agent)
    stream, gruppe = agent_stream(agent), group_name(agent)
    info: dict[str, Any] = {"art": "verlust", "ausgefuehrt": False, "agent": agent, "versuche": 0}
    frist = time.monotonic() + max_s
    pause = max(0.01, min(0.2, ctx.settings.heartbeat_s / 4))
    while time.monotonic() < frist and not info["ausgefuehrt"]:
        info["versuche"] += 1
        vorher = int((await _beat(redis, agent)).get("restarts") or 0)
        await stoerer.kill(spec.group, agent)
        lauf.eintrag("sabotage-kill", agent, f"Versuch {info['versuche']}")
        while time.monotonic() < frist:
            await asyncio.sleep(pause)
            if int((await _beat(redis, agent)).get("restarts") or 0) > vorher:
                break  # Agent ist zurück, ohne dass ein Auftrag kam: neuer Versuch
            letzte = next(
                (
                    g.get("last-delivered-id")
                    for g in await redis.xinfo_groups(stream)
                    if g.get("name") == gruppe
                ),
                None,
            )
            if letzte is None:
                continue
            for msg_id, fields in await redis.xrange(stream, min=f"({letzte}", max="+", count=5):
                task = _json((fields or {}).get("data")) or {}
                case_id, step = task.get("case_id"), task.get("step")
                state = store.get_case_state(case_id) if case_id else None
                if not state or state["status"] != "laeuft" or state["step_id"] != step:
                    continue
                if int(await redis.xdel(stream, msg_id)) == 1:
                    info.update(case_id=case_id, step=step, msg_id=msg_id, geloescht_um=_iso(time.time()))
                    break
            if "case_id" not in info:
                continue
            # Wirksam nur, wenn der Auftrag wirklich niemanden erreicht hat: Agent zurück, Fall unverändert.
            while time.monotonic() < frist:
                await asyncio.sleep(pause)
                if int((await _beat(redis, agent)).get("restarts") or 0) > vorher:
                    break
            await asyncio.sleep(max(4 * pause, 4 * ctx.settings.heartbeat_s))
            state = store.get_case_state(info["case_id"])
            if (
                state
                and state["status"] == "laeuft"
                and state["step_id"] == info["step"]
                and store.get_step(info["case_id"], info["step"]) is None
            ):
                info["ausgefuehrt"] = True
                lauf.eintrag(
                    "sabotage-verlust",
                    info["case_id"],
                    f"Auftrag {info['step']} aus {stream} gelöscht (Nachricht {info['msg_id']})",
                )
            else:
                for key in ("case_id", "step", "msg_id", "geloescht_um"):
                    info.pop(key, None)
            break
    if not info["ausgefuehrt"]:
        lauf.eintrag("sabotage-gescheitert", agent, "kein unzugestellter Auftrag löschbar")
    return info


async def fuehre_aus(
    ctx,
    plan: Plan,
    stoerer: Stoerer | None = None,
    settle_max_s: float = 180.0,
    sabotage: str = "",
    proc_luecke_s: float = PROC_LUECKE_S,
    schonfrist_s: float = 45.0,
    log=print,
    sabotage_max_s: float = 120.0,
    stillstand_s: float | None = None,
    mindest_neu_beendet: int | None = None,
) -> Lauf:
    """Führt den Plan aus, wartet die Beruhigungszeit ab und prüft. Ändert außer den Störungen nichts."""
    redis, store, registry = ctx.redis, ctx.store, ctx.registry
    stoerer = stoerer or Stoerer(redis)
    # Ein offener Fall, der so lange (echte Sekunden) unverändert steht, gilt als stehend. Im 10-Minuten-Lauf
    # 60 s; in kurzen Läufen ein Drittel der Beruhigungszeit, damit sie nicht allein am Warten scheitern.
    if stillstand_s is None:
        stillstand_s = min(STILLSTAND_S, max(2.0, settle_max_s / 3))
    # Mindestens 3 neue, regulär beendete Fälle; Kurzläufe unter einer Minute Beruhigung (nur Tests) verlangen
    # einen, weil das gedrosselte Netz in 20 s oft nicht mehr schafft. Der Wert steht im Bericht.
    if mindest_neu_beendet is None:
        mindest_neu_beendet = MINDEST_NEU_BEENDET if settle_max_s >= 60 else 1
    # Je Falltyp ein beendeter (oder erklärt wartender) neuer Fall; in Kurzläufen unter einer Minute nicht.
    je_typ = settle_max_s >= 60
    # Ein zurückgestellter Auftrag, der seit mehr als einer Minute echter Zeit fällig ist, gilt als überfällig.
    ueberfaellig_ab_s = UEBERFAELLIG_ECHT_S * ctx.clock.factor
    stale = ctx.settings.stale_after_s
    t0 = time.time()
    lauf = Lauf(plan=plan, beginn=t0)
    takt = max(0.02, min(0.5, plan.dauer_s / 200))
    basis = {
        "faelle": store.one("SELECT COUNT(*) AS n FROM cases")["n"],
        "watchdog_neustarts": await _watchdog_neustarts(redis),
    }

    offen: list[tuple[float, str, str]] = [(t, "kill", agent) for t, agent in plan.kills]
    offen += [(plan.crash[0], "crash", plan.crash[1]), (plan.rate_429[0], "429", "")]
    offen.sort()
    kills: list[dict[str, Any]] = []  # laufende Beobachtung je kill
    crash: dict[str, Any] | None = None
    ende_429 = 0.0
    normal = {"max_alter_s": 0.0}  # Höchstalter des Prozess-Lebenszeichens der nicht gestörten Gruppen
    pausen: dict[str, Any] = {
        "ende_max": None,
        "gesehen": [],
    }  # Einspeisepause des Orchestrators (nur gelesen)

    while offen or time.time() - t0 < plan.dauer_s or time.time() < ende_429:
        now = time.time()
        rel = now - t0
        bleibt: list[tuple[float, str, str]] = []
        for t, art, ziel in offen:
            if t > rel:
                bleibt.append((t, art, ziel))
                continue
            if art == "kill":
                spec = registry.get(ziel)
                beat = await _beat(redis, ziel)
                alter = await _proc_alter(redis, spec.group)
                bereit = (
                    alter is not None and alter <= stale / 2 and now - float(beat.get("ts") or 0) <= stale
                )
                if not bereit and rel - t < max(
                    2.0, VERSCHIEBEN_MAX_S * min(1.0, plan.dauer_s / STANDARD_DAUER_S)
                ):
                    bleibt.append((t, art, ziel))  # Gruppe oder Agent gerade nicht da: später
                    continue
                await stoerer.kill(spec.group, ziel)
                kills.append(
                    {
                        "agent": ziel,
                        "ts": now,
                        "restarts_vorher": int(beat.get("restarts") or 0),
                        "neustart_nach_s": None,
                    }
                )
                verspaetet = f", {rel - t:.0f} s später als geplant" if rel - t > 2 * takt + 1 else ""
                lauf.eintrag(
                    "kill",
                    ziel,
                    f"Gruppe {spec.group}, Zustand davor: {beat.get('status', 'unbekannt')}{verspaetet}",
                    now,
                )
                log(f"[{rel:6.1f} s] kill {ziel}")
            elif art == "crash":
                await stoerer.crash(ziel)
                crash = {
                    "gruppe": ziel,
                    "ts": now,
                    "max_luecke_s": 0.0,
                    "zurueck_nach_s": None,
                    "aus": False,
                    "befehl_abgeholt_nach_s": None,
                }
                lauf.eintrag("crash", ziel, "Gruppenprozess hart beendet", now)
                log(f"[{rel:6.1f} s] crash {ziel}")
            else:
                await stoerer.rate_429(plan.rate_429[1])
                ende_429 = now + plan.rate_429[1]
                lauf.eintrag("429-beginn", "llm.call", f"für {plan.rate_429[1]:.0f} s", now)
                lauf.eintrag("429-ende", "llm.call", "geplantes Ende", ende_429)
                log(f"[{rel:6.1f} s] 429 für {plan.rate_429[1]:.0f} s")
        offen = bleibt
        await _beobachte(redis, lauf, kills, crash, proc_luecke_s, normal)
        await _beobachte_pause(redis, lauf, pausen)
        beobachtet_crash = crash is not None and crash["zurueck_nach_s"] is None
        await asyncio.sleep(min(takt, CRASH_TAKT_S) if beobachtet_crash else takt)

    if sabotage == "verlust":
        lauf.sabotage = await sabotiere_verlust(ctx, stoerer, lauf, max_s=sabotage_max_s)
        log(f"Sabotage: {lauf.sabotage}")

    # -- Ende der Störungen: Zustand festhalten, dann Beruhigungszeit --------------------------
    lauf.ende_stoerungen = t_ende = time.time()
    vorher = zustandsmarken(store)
    lauf.eintrag("ende-der-stoerungen", "", f"{len(vorher)} Fälle im Speicher", t_ende)
    log(f"[{t_ende - t0:6.1f} s] Ende der Störungen, Beruhigungszeit höchstens {settle_max_s:g} s")
    intervall = max(0.05, min(5.0, settle_max_s / 6))
    frueher_verlust = None
    frueher_stehend = None
    runden = 0
    while True:
        await asyncio.sleep(intervall)
        await _beobachte(redis, lauf, kills, crash, proc_luecke_s, normal)
        await _beobachte_pause(redis, lauf, pausen)
        # Wirkt eine Einspeisepause über das Ende der Störungen hinaus, entstehen bis zu ihrem Ende keine
        # Fälle. Die Frist für „neuer Fall regulär beendet“ beginnt dann erst am Ende der Pause und wächst
        # dadurch um höchstens INTAKE_PAUSE_MAX_S. Die Pause selbst wird nie verändert.
        pause_ende = pausen["ende_max"] if pausen["ende_max"] and pausen["ende_max"] > t_ende else None
        verlaengerung = min(pause_ende - t_ende, INTAKE_PAUSE_MAX_S) if pause_ende else 0.0
        p1 = await pruefe_agenten(store, redis, registry, stale)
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
            t_ende,
            frueher=frueher_stehend,
            pause_ende=pause_ende,
            now_sim=now_sim,
            ueberfaellig_ab_s=ueberfaellig_ab_s,
            stillstand_s=stillstand_s,
            mindest_neu_beendet=mindest_neu_beendet,
            je_typ=je_typ,
        )
        frueher_verlust, frueher_stehend = p2.merkmale, set(p4.merkmale)
        runden += 1
        fertig = p1.bestanden and p2.bestanden and p4.bestanden
        if runden >= 2 and (fertig or time.time() - t_ende >= settle_max_s + verlaengerung):
            break
    p3 = await pruefe_dubletten(store, redis)
    lauf.ende = time.time()
    lauf.pruefungen = [p1, p2, p3, p4]
    lauf.beruhigung = {
        "hoechstens_s": settle_max_s,
        "gebraucht_s": round(lauf.ende - t_ende, 1),
        "beobachtungen": runden,
        "abstand_s": intervall,
        "vorzeitig_beendet": fertig,
        "verlaengert_um_s_wegen_einspeisepause": round(verlaengerung, 1),
        "stillstand_ab_s": stillstand_s,
        "ueberfaellig_ab_simulierte_s": ueberfaellig_ab_s,
        "mindestens_neu_regulaer_beendet": mindest_neu_beendet,
        "je_falltyp_ein_beendeter_neuer_fall": je_typ,
        "beobachtung_nach_dem_ende_mindestens_s": stillstand_s,
    }
    for kill in kills:
        nach = kill["neustart_nach_s"]
        lauf.eintrag(
            "neustart" if nach is not None else "kein-neustart-beobachtet",
            kill["agent"],
            f"{nach:.1f} s nach dem kill" if nach is not None else "Neustart-Zähler unverändert",
            kill["ts"] + (nach or 0.0),
        )
    if crash is not None:
        if crash["zurueck_nach_s"] is not None:
            detail = (
                f"Lebenszeichen des Prozesses wieder frisch nach {crash['zurueck_nach_s']:.1f} s, "
                f"größte Lücke {crash['max_luecke_s']:.1f} s (Schwelle {proc_luecke_s:g} s)"
            )
            lauf.eintrag("prozess-zurueck", crash["gruppe"], detail, crash["ts"] + crash["zurueck_nach_s"])
        else:
            lauf.eintrag(
                "prozess-ausfall-nicht-beobachtet",
                crash["gruppe"],
                f"größte Lücke im Lebenszeichen {crash['max_luecke_s']:.1f} s (Schwelle {proc_luecke_s:g} s)",
                crash["ts"],
            )
    lauf.zeitleiste.sort(key=lambda e: e["t"])
    lauf.betrieb = await _betriebszahlen(ctx, t0, lauf.ende, basis, kills)
    lauf.betrieb["crash"] = (
        {
            "gruppe": crash["gruppe"],
            "befehl_abgeholt_nach_s": _rund(crash["befehl_abgeholt_nach_s"]),
            "ausfall_beobachtet": crash["aus"],
            "groesste_luecke_proc_lebenszeichen_s": _rund(crash["max_luecke_s"]),
            "schwelle_s": proc_luecke_s,
            "zurueck_nach_s": _rund(crash["zurueck_nach_s"]),
        }
        if crash is not None
        else None
    )
    lauf.betrieb["hoechstalter_proc_lebenszeichen_ungestoerter_gruppen_s"] = _rund(normal["max_alter_s"])
    lauf.faelle = _fallzahlen(store, t0, t_ende, lauf.ende, basis)
    lauf.einspeisepause = _pausenbericht(store, pausen, t0, t_ende)
    return lauf


async def _beobachte(
    redis, lauf: Lauf, kills: list[dict], crash: dict | None, proc_luecke_s: float, normal: dict
) -> None:
    now = time.time()
    for gruppe in GROUPS:
        if crash is not None and gruppe == crash["gruppe"]:
            continue
        alter = await _proc_alter(redis, gruppe)
        if alter is not None:
            normal["max_alter_s"] = max(normal["max_alter_s"], alter)
    for kill in kills:
        if kill["neustart_nach_s"] is None:
            beat = await _beat(redis, kill["agent"])
            if (
                int(beat.get("restarts") or 0) > kill["restarts_vorher"]
                and float(beat.get("ts") or 0) > kill["ts"]
            ):
                kill["neustart_nach_s"] = now - kill["ts"]
    if crash is not None and crash["befehl_abgeholt_nach_s"] is None:
        # Der Supervisor nimmt den Befehl aus der Liste und beendet sich unmittelbar danach.
        if int(await redis.llen(control_key(crash["gruppe"]))) == 0:
            crash["befehl_abgeholt_nach_s"] = now - crash["ts"]
    if crash is not None and crash["zurueck_nach_s"] is None:
        alter = await _proc_alter(redis, crash["gruppe"])
        luecke = alter if alter is not None else now - crash["ts"]
        crash["max_luecke_s"] = max(crash["max_luecke_s"], luecke)
        if luecke >= proc_luecke_s:
            crash["aus"] = True
        elif crash["aus"]:
            crash["zurueck_nach_s"] = now - crash["ts"]


async def _beobachte_pause(redis, lauf: Lauf, pausen: dict[str, Any]) -> None:
    """Liest die Einspeisepause des Orchestrators; jedes neue Ende kommt in die Zeitleiste."""
    now = time.time()
    bis = await einspeisepause_bis(redis, now)
    if bis is None or (pausen["ende_max"] is not None and abs(bis - pausen["ende_max"]) < 0.5):
        return
    pausen["gesehen"].append({"gesehen": _iso(now), "bis": _iso(bis), "bis_ts": round(bis, 1)})
    pausen["ende_max"] = max(bis, pausen["ende_max"] or 0.0)
    lauf.eintrag(
        "einspeisepause", "Generatoren", f"vom Orchestrator angeordnet, wirkt bis {_iso(bis)[11:19]}", now
    )


def _pausenbericht(store, pausen: dict[str, Any], t0: float, t_ende: float) -> dict[str, Any]:
    """Einspeisepausen im Lauf: was der Test gesehen hat und die Entscheidungen des Orchestrators dazu."""
    rows = store.query(
        "SELECT ts_real, trigger, runbook, decision, actions, human_informed FROM orchestrator_decisions"
        " WHERE ts_real>=? ORDER BY id",
        (t0,),
    )
    entscheidungen = []
    for r in rows:
        if r["decision"] != "einspeisung_pausieren":
            continue
        sekunden = next(
            (a.get("sekunden") for a in (_json(r["actions"]) or []) if a.get("art") == "einspeisung_pause"),
            None,
        )
        entscheidungen.append(
            {
                "zeit": _iso(r["ts_real"]),
                "t": round(r["ts_real"] - t0, 1),
                "ausloeser": r["trigger"],
                "runbook": r["runbook"],
                "massnahme": r["decision"],
                "sekunden": sekunden,
                "bis": _iso(r["ts_real"] + float(sekunden)) if sekunden is not None else None,
                "mensch_informiert": bool(r["human_informed"]),
            }
        )
    ende = pausen["ende_max"]
    return {
        "entscheidungen_des_orchestrators_im_lauf": len(rows),
        "pausen_entscheidungen": entscheidungen,
        "gesehen": pausen["gesehen"],
        "letztes_ende": _iso(ende) if ende else None,
        "wirkte_ueber_ende_der_stoerungen": bool(ende and ende > t_ende),
    }


async def _watchdog_neustarts(redis) -> int:
    summe = 0
    for raw in (await redis.hgetall("ops:watchdog")).values():
        summe += int((_json(raw) or {}).get("restarts_gesamt") or 0)
    return summe


async def _betriebszahlen(ctx, t0: float, ende: float, basis: dict, kills: list[dict]) -> dict[str, Any]:
    store, redis = ctx.store, ctx.redis
    ereignisse = await _ereignisse(ctx, t0)
    aufrufe = store.query(
        "SELECT status, COUNT(*) AS n FROM llm_calls WHERE ts_real>=? GROUP BY status ORDER BY status", (t0,)
    )
    treffer = [h for h in (_json(r) for r in await redis.lrange("rl:hits", 0, -1)) if isinstance(h, dict)]
    neustart_zeiten = [k["neustart_nach_s"] for k in kills if k["neustart_nach_s"] is not None]
    return {
        "dead_letter": store.one("SELECT COUNT(*) AS n FROM dead_letter WHERE ts_real>=?", (t0,))["n"],
        "eskalationen": store.one(
            "SELECT COUNT(*) AS n FROM human_review WHERE created_real>=? AND reason LIKE 'Eskalation%'",
            (t0,),
        )["n"],
        # Aus dem Audit-Trail (vollständig); `stream:events` ist gekürzt (B47-12).
        "neustarts_ereignis_agent_restarted": ereignisse["agent_restarted_gesamt"],
        "davon_selbstheilung_des_watchdogs_durch_den_supervisor": ereignisse[
            "agent_restarted_selbstheilung_watchdog"
        ],
        "davon_ohne_selbstheilung": ereignisse["agent_restarted_gesamt"]
        - ereignisse["agent_restarted_selbstheilung_watchdog"],
        "neustarts_vom_watchdog_angeordnet": await _watchdog_neustarts(redis) - basis["watchdog_neustarts"],
        "kills_gesendet": len(kills),
        "kills_mit_beobachtetem_neustart": len(neustart_zeiten),
        "neustart_nach_kill_s_min": round(min(neustart_zeiten), 1) if neustart_zeiten else None,
        "neustart_nach_kill_s_max": round(max(neustart_zeiten), 1) if neustart_zeiten else None,
        "treffer_429_in_rl_hits": sum(1 for h in treffer if t0 <= float(h.get("ts") or 0) <= ende),
        "rl_hits_ist_auf_200_begrenzt": True,
        "modellaufrufe_nach_status": {r["status"]: r["n"] for r in aufrufe},
        "ereignisse": ereignisse["je_typ"],
        "ereignisse_quelle": "Tabelle audit (ts_real ab Beginn des Laufs)",
        "audit_bei_zaehlung_eingeholt": ereignisse["audit_eingeholt"],
        "luecken_im_audit": ereignisse["luecken_im_audit"],
    }


def _fallzahlen(store, t0: float, t_ende: float, ende: float, basis: dict) -> dict[str, Any]:
    nach_status = store.query(
        "SELECT COALESCE(s.status, 'ohne_zustand') AS status, COUNT(*) AS n FROM cases c"
        " LEFT JOIN case_state s ON s.case_id=c.case_id WHERE c.created_real>=? GROUP BY 1 ORDER BY 1",
        (t0,),
    )
    nach_typ = store.query(
        "SELECT type, COUNT(*) AS n FROM cases WHERE created_real>=? GROUP BY type ORDER BY type", (t0,)
    )
    neu = sum(r["n"] for r in nach_typ)
    in_stoerung = store.one(
        "SELECT COUNT(*) AS n FROM cases WHERE created_real>=? AND created_real<?", (t0, t_ende)
    )["n"]
    return {
        "vor_dem_test_vorhanden": basis["faelle"],
        "im_test_angelegt": neu,
        "davon_waehrend_der_stoerungen": in_stoerung,
        "gemessene_einspeisung_je_stunde_waehrend_der_stoerungen": round(
            in_stoerung / max(1.0, t_ende - t0) * 3600
        ),
        "im_test_angelegt_nach_typ": {r["type"]: r["n"] for r in nach_typ},
        "im_test_angelegt_nach_status_am_ende": {r["status"]: r["n"] for r in nach_status},
    }
