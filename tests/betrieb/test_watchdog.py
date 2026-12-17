"""Watchdog (T25): Neustart-Abstand, Fehlerhäufung, Zustand in Redis, Prozessausfall.

Die Zeit des Watchdogs wird gestellt (`wd.now`), die Lebenszeichen schreibt der Test selbst.
So sind die Abstände exakt prüfbar, ohne zu warten. Den Weg über Supervisor und echten Agenten
prüft `test_watchdog_e2e.py`.
"""

from __future__ import annotations

import json

import pytest

from src.agents.betrieb.watchdog import (
    ALERT_AFTER,
    FRESH_S,
    HANG_GRACE_S,
    MAX_COOLDOWN_S,
    OPS_WATCHDOG,
    OPS_WATCHDOG_HISTORY,
    WINDOW_S,
    Watchdog,
    cooldown_s,
    history_cap,
)
from src.core import messages as m
from src.core.agent import hb_key
from src.core.registry import GROUPS
from src.core.runner import control_key, proc_key
from tests.conftest import make_ctx
from tests.test_netzwerk import _events

OPFER = "ueb-parser"
GRUPPE = "ueberweisung"


class Zeit:
    def __init__(self) -> None:
        self.t = 50_000.0


def _wd(ctx, zeit: Zeit) -> Watchdog:
    wd = Watchdog(ctx, ctx.registry.get("watchdog"))
    wd.now = lambda: zeit.t
    wd.started = zeit.t - 1000  # Anlaufzeit ist vorbei
    return wd


async def _lage(ctx, now: float, tot=(), haengt: dict | None = None, gruppen_aus=(), gestoppt=()) -> None:
    """Schreibt die Lebenszeichen aller Agenten und Prozesse zum Zeitpunkt `now`."""
    haengt = haengt or {}
    for spec in ctx.registry.agents:
        if spec.name in tot:
            await ctx.redis.delete(hb_key(spec.name))
            continue
        busy = now - haengt[spec.name] if spec.name in haengt else None
        status = "gestoppt" if spec.name in gestoppt else ("arbeitet" if busy else "bereit")
        await ctx.redis.set(hb_key(spec.name), json.dumps({"ts": now, "status": status, "busy_since": busy}))
    for group in GROUPS:
        if group in gruppen_aus:
            await ctx.redis.delete(proc_key(group))
        else:
            await ctx.redis.set(proc_key(group), json.dumps({"ts": now}))


async def _befehle(ctx, group: str = GRUPPE) -> list[dict]:
    return [json.loads(raw) for raw in await ctx.redis.lrange(control_key(group), 0, -1)]


async def _stand(ctx, agent: str = OPFER) -> dict:
    return json.loads(await ctx.redis.hget(OPS_WATCHDOG, agent))


async def _alerts(ctx, art: str) -> list:
    return [e for e in await _events(ctx) if e.type == m.OPS_ALERT and e.data.get("art") == art]


def test_abstand_verdoppelt_sich_bis_zur_obergrenze():
    assert [cooldown_s(n, 8.0) for n in (0, 1, 2, 3, 4)] == [16.0, 16.0, 32.0, 64.0, 128.0]
    assert cooldown_s(20, 8.0) == MAX_COOLDOWN_S


async def test_b01_8_neustart_abstand_waechst_und_haeufung_wird_einmal_gemeldet(ctx):
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    stale = ctx.settings.stale_after_s

    async def runde(dt: float) -> int:
        zeit.t += dt
        await _lage(ctx, zeit.t, tot={OPFER})
        await wd.tick()
        return len(await _befehle(ctx))

    assert await runde(0) == 1  # erster Ausfall: sofort
    for n in (1, 2, 3):  # Abstand nach dem n-ten Neustart: 2·stale, 4·stale, 8·stale
        abstand = cooldown_s(n, stale)
        assert abstand == 2 * stale * 2 ** (n - 1)
        assert await runde(abstand - 0.05) == n  # kurz vor Ablauf: kein weiterer Befehl
        assert await runde(0.1) == n + 1  # kurz danach: genau einer
        assert len(await _alerts(ctx, "agent-fehlerhaeufung")) == (1 if n + 1 >= ALERT_AFTER else 0)

    alert = (await _alerts(ctx, "agent-fehlerhaeufung"))[0]
    assert alert.data["agent"] == OPFER and alert.data["neustarts_im_fenster"] == ALERT_AFTER
    befehle = await _befehle(ctx)
    assert all(
        b == {"cmd": "restart", "agent": OPFER, "replica": 0, "grund": "kein Lebenszeichen"} for b in befehle
    )
    stale_events = [e for e in await _events(ctx) if e.type == m.AGENT_STALE]
    assert len(stale_events) == 4 and {e.data["agent"] for e in stale_events} == {OPFER}
    stand = await _stand(ctx)
    assert stand == {
        "restarts_gesamt": 4,
        "letzter_neustart_ts": zeit.t,
        "letzter_grund": "kein Lebenszeichen",
        "zustand": "ausgefallen",
    }
    # Gesunde Agenten: Zustand ok, kein Befehl in anderen Gruppen.
    assert (await _stand(ctx, "intake-klassifizierer"))["zustand"] == "ok"
    for group in GROUPS:
        if group != GRUPPE:
            assert await _befehle(ctx, group) == []
    # agent_status gehört dem Supervisor: Der Watchdog schreibt dort nichts.
    assert ctx.store.query("SELECT * FROM agent_status") == []


async def test_zaehler_und_abstand_ueberleben_neustart_des_watchdogs(ctx):
    zeit = Zeit()
    stale = ctx.settings.stale_after_s
    erster = _wd(ctx, zeit)
    await _lage(ctx, zeit.t, tot={OPFER})
    await erster.tick()
    zeit.t += cooldown_s(1, stale) + 0.05
    await _lage(ctx, zeit.t, tot={OPFER})
    await erster.tick()
    assert len(await _befehle(ctx)) == 2 and (await _stand(ctx))["restarts_gesamt"] == 2

    zweiter = _wd(ctx, zeit)  # neuer Watchdog, leerer Speicher, gleicher Redis
    zeit.t += 0.1
    await _lage(ctx, zeit.t, tot={OPFER})
    await zweiter.tick()
    assert len(await _befehle(ctx)) == 2  # Abstand gilt weiter, kein sofortiger dritter Neustart
    zeit.t += cooldown_s(2, stale)
    await _lage(ctx, zeit.t, tot={OPFER})
    await zweiter.tick()
    assert len(await _befehle(ctx)) == 3
    assert (await _stand(ctx))["restarts_gesamt"] == 3  # zählt weiter statt bei 1 zu beginnen
    assert len(await _alerts(ctx, "agent-fehlerhaeufung")) == 1  # Häufung über beide Leben erkannt


async def test_anlaufzeit_ordnet_keinen_neustart_an(ctx):
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    wd.started = zeit.t
    await _lage(ctx, zeit.t, tot={OPFER})
    await wd.tick()
    assert await _befehle(ctx) == [] and await ctx.redis.hlen(OPS_WATCHDOG) == 0
    zeit.t += ctx.settings.stale_after_s
    await _lage(ctx, zeit.t, tot={OPFER})
    await wd.tick()
    assert len(await _befehle(ctx)) == 1


async def test_b01_3_prozess_ausgefallen_stapelt_keine_befehle(ctx):
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    for _ in range(12):  # 60 s lang alle 5 s
        await _lage(ctx, zeit.t, gruppen_aus={GRUPPE}, tot={OPFER, "ueb-vollstaendigkeit"})
        await wd.tick()
        zeit.t += 5.0
    assert await _befehle(ctx) == []  # nichts gestapelt
    assert [e for e in await _events(ctx) if e.type == m.AGENT_STALE] == []
    alerts = await _alerts(ctx, "prozess-ausgefallen")
    assert len(alerts) == 1 and alerts[0].data["gruppe"] == GRUPPE  # einmal je Minute, nicht je Takt
    stand = await _stand(ctx)
    assert stand["zustand"] == "ausgefallen" and stand["restarts_gesamt"] == 0

    zeit.t += 10.0
    await _lage(ctx, zeit.t, gruppen_aus={GRUPPE}, tot={OPFER, "ueb-vollstaendigkeit"})
    await wd.tick()
    assert len(await _alerts(ctx, "prozess-ausgefallen")) == 2 and await _befehle(ctx) == []

    # Der Prozess ist wieder da (Docker), die Agenten noch nicht: jetzt je Agent genau ein Befehl.
    zeit.t += 1.0
    await _lage(ctx, zeit.t, tot={OPFER, "ueb-vollstaendigkeit"})
    await wd.tick()
    await wd.tick()
    assert sorted(b["agent"] for b in await _befehle(ctx)) == sorted([OPFER, "ueb-vollstaendigkeit"])


async def test_zustaende_haengt_neu_gestartet_ok(ctx):
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    grenze = ctx.settings.step_timeout_s + HANG_GRACE_S

    await _lage(ctx, zeit.t, haengt={OPFER: grenze - 0.5})  # lang, aber noch im Rahmen
    await wd.tick()
    assert await _befehle(ctx) == [] and (await _stand(ctx))["zustand"] == "ok"

    await _lage(ctx, zeit.t, haengt={OPFER: grenze + 0.5})  # Lebenszeichen frisch, Schritt hängt
    await wd.tick()
    befehle = await _befehle(ctx)
    assert len(befehle) == 1 and befehle[0]["grund"].startswith("hängt seit")
    stand = await _stand(ctx)
    assert stand["zustand"] == "hängt" and stand["restarts_gesamt"] == 1
    assert stand["letzter_grund"] == befehle[0]["grund"] and stand["letzter_neustart_ts"] == zeit.t

    zeit.t += 1.0  # der Supervisor hat neu gestartet, der neue Agent meldet sich
    await _lage(ctx, zeit.t)
    await wd.tick()
    stand = await _stand(ctx)
    assert stand["zustand"] == "neu gestartet" and stand["restarts_gesamt"] == 1

    zeit.t += FRESH_S
    await _lage(ctx, zeit.t)
    await wd.tick()
    stand = await _stand(ctx)
    assert stand["zustand"] == "ok"
    assert stand["restarts_gesamt"] == 1 and stand["letzter_grund"].startswith("hängt seit")
    assert len(await _befehle(ctx)) == 1


async def test_veraltetes_lebenszeichen_und_sauber_gestoppter_agent(ctx):
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    await _lage(ctx, zeit.t, gestoppt={"ueb-vollstaendigkeit"})
    zeit.t += ctx.settings.stale_after_s + 0.1  # alle Lebenszeichen sind jetzt zu alt
    for group in GROUPS:
        await ctx.redis.set(proc_key(group), json.dumps({"ts": zeit.t}))
    await wd.tick()
    befehle = await _befehle(ctx)
    namen = {b["agent"] for b in befehle}
    assert OPFER in namen and all(b["grund"].startswith("Lebenszeichen ") for b in befehle)
    assert "ueb-vollstaendigkeit" not in namen  # sauber beendet: kein Neustart
    assert "watchdog" not in {b["agent"] for g in GROUPS for b in await _befehle(ctx, g)}


# ================================ Nacharbeit nach B09 =========================================
@pytest.fixture
def prod(settings, redis):
    """Zeitkonstanten wie im Betrieb (Lebenszeichen 2 s, veraltet nach 8 s, Schritt 120 s)."""
    werte = {**settings.__dict__, "heartbeat_s": 2.0, "stale_after_s": 8.0, "step_timeout_s": 120.0}
    context = make_ctx(type(settings)(**werte), redis)
    yield context
    context.store.close()


async def _verlauf(ctx, agent: str = OPFER) -> list[float]:
    return json.loads(await ctx.redis.hget(OPS_WATCHDOG_HISTORY, agent))


def test_fenster_ist_deutlich_laenger_als_der_groesste_abstand():
    assert WINDOW_S >= 10 * MAX_COOLDOWN_S
    assert history_cap(8.0) == 6 and cooldown_s(history_cap(8.0), 8.0) == MAX_COOLDOWN_S
    assert history_cap(0.4) == 10 and history_cap(1000.0) == ALERT_AFTER


async def test_b09_9_abstand_faellt_bei_dauerhaft_defektem_agenten_nie_wieder(prod):
    ctx = prod
    zeit = Zeit()
    start = zeit.t
    wd = _wd(ctx, zeit)

    async def runde(dt: float) -> int:
        zeit.t += dt
        await _lage(ctx, zeit.t, tot={OPFER})
        await wd.tick()
        return len(await _befehle(ctx))

    assert await runde(0) == 1
    abstaende = [cooldown_s(n, 8.0) for n in range(1, 30)]
    assert abstaende[:6] == [16.0, 32.0, 64.0, 128.0, 256.0, 300.0] and set(abstaende[5:]) == {300.0}
    for n, abstand in enumerate(abstaende, 1):
        if n % 8 == 0:
            wd = _wd(ctx, zeit)  # der Watchdog startet zwischendurch selbst neu
        assert await runde(abstand - 1) == n  # kurz vor Ablauf: kein Befehl
        assert await runde(1) == n + 1  # bei Ablauf: genau einer
        assert len(await _verlauf(ctx)) <= history_cap(8.0)  # der Verlauf wächst nicht
    assert zeit.t - start > 2 * 3600  # über zwei Stunden, 30 statt rund 97 Neustarts
    assert len(await _alerts(ctx, "agent-fehlerhaeufung")) == 1
    assert (await _stand(ctx))["restarts_gesamt"] == 30


async def test_verlauf_wird_gekuerzt_fenster_und_laenge(prod):
    """Sichert das Kürzen von `ops:watchdog:verlauf` ab (Mutation M16 des Prüfers)."""
    ctx = prod
    zeit = Zeit()
    wd = _wd(ctx, zeit)

    async def runde(dt: float, tot=(OPFER,)) -> int:
        zeit.t += dt
        await _lage(ctx, zeit.t, tot=set(tot))
        await wd.tick()
        return len(await _befehle(ctx))

    assert await runde(0) == 1
    for n in range(1, 9):  # 9 Neustarts in Folge
        assert await runde(cooldown_s(n, 8.0)) == n + 1
    verlauf = await _verlauf(ctx)
    assert len(verlauf) == history_cap(8.0) == 6 and verlauf[-1] == zeit.t  # nur die jüngsten bleiben

    # Kurze Ruhe (kürzer als das Fenster): Der nächste Ausfall wird sofort behandelt, der Abstand
    # danach bleibt aber auf der Obergrenze.
    assert await runde(1000, tot=()) == 9
    assert await runde(1) == 10
    assert await runde(MAX_COOLDOWN_S - 1) == 10
    assert await runde(1) == 11

    # Lange Ruhe (länger als das Fenster): Alte Zeitpunkte fallen heraus, der Abstand beginnt neu.
    assert await runde(WINDOW_S + 1, tot=()) == 11
    assert await runde(1) == 12
    assert await _verlauf(ctx) == [zeit.t]
    assert await runde(cooldown_s(1, 8.0) - 1) == 12
    assert await runde(1) == 13
    assert len(await _verlauf(ctx)) == 2
    assert (
        len(await _alerts(ctx, "agent-fehlerhaeufung")) == 1
    )  # 3 im Fenster sind noch nicht wieder erreicht
    assert await runde(cooldown_s(2, 8.0)) == 14
    assert len(await _alerts(ctx, "agent-fehlerhaeufung")) == 2  # neue Häufung nach langer Ruhe


async def test_b09_13_prozess_stirbt_keine_befehle_und_keine_gezaehlten_neustarts(prod):
    """Agenten und Prozess verstummen gleichzeitig. Die Agenten gelten nach 8 s als ausgefallen, der
    Prozess wird erst nach 24 s gemeldet: Auch dazwischen darf es keine Neustart-Befehle geben."""
    ctx = prod
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    gruppe = [spec.name for spec in ctx.registry.group(GRUPPE)]
    await _lage(ctx, zeit.t)  # letztes Lebenszeichen von Prozess und Agenten: jetzt
    for _ in range(60):  # zwei Minuten, alle 2 s
        zeit.t += 2
        for spec in ctx.registry.agents:  # alle anderen Gruppen leben weiter
            if spec.group != GRUPPE:
                await ctx.redis.set(hb_key(spec.name), json.dumps({"ts": zeit.t, "status": "bereit"}))
        for group in GROUPS:
            if group != GRUPPE:
                await ctx.redis.set(proc_key(group), json.dumps({"ts": zeit.t}))
        await wd.tick()
    for group in GROUPS:
        assert await _befehle(ctx, group) == []
    assert [e for e in await _events(ctx) if e.type == m.AGENT_STALE] == []
    for name in gruppe:
        stand = await _stand(ctx, name)
        assert (stand["restarts_gesamt"], stand["zustand"]) == (0, "ausgefallen")
    assert not await ctx.redis.exists(OPS_WATCHDOG_HISTORY)
    alerts = await _alerts(ctx, "prozess-ausgefallen")
    assert len(alerts) == 2 and {a.data["gruppe"] for a in alerts} == {GRUPPE}  # nach 24 s, dann je Minute


@pytest.mark.parametrize(("alter", "befehl"), [(4.0, True), (4.5, False)])
async def test_b09_13_neustart_nur_bei_frischem_lebenszeichen_des_prozesses(prod, alter, befehl):
    ctx = prod
    zeit = Zeit()
    wd = _wd(ctx, zeit)
    await _lage(ctx, zeit.t, tot={OPFER})
    await ctx.redis.set(proc_key(GRUPPE), json.dumps({"ts": zeit.t - alter}))
    await wd.tick()
    assert bool(await _befehle(ctx)) is befehl
    assert (await _stand(ctx))["restarts_gesamt"] == (1 if befehl else 0)
    assert await _alerts(ctx, "prozess-ausgefallen") == []  # noch nicht als ausgefallen gemeldet
