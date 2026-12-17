"""NP-Betrieb / Nacharbeit B08: B09-9 (Abstand), B09-10 (hängender Takt), B09-13 (toter Prozess),
B09-14 (Kürzen ohne Engine-Gruppe), B09-15 (Lücken), B09-16 (Bezeichner im Audit).

Läuft gegen fakeredis und gegen echtes Redis (`lauf.sh real`).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from src.agents.betrieb.audit_logger import GAP, GROUP, LOST, PLACEHOLDER, AuditLogger, detail, ident
from src.agents.betrieb.watchdog import OPS_WATCHDOG, OPS_WATCHDOG_HISTORY, Watchdog
from src.core import messages as m
from src.core.agent import Agent, hb_key
from src.core.bus import EVENTS
from src.core.engine import GROUP as ENGINE_GROUP
from src.core.messages import Event, StepResult
from src.core.registry import GROUPS
from src.core.runner import control_key, proc_key
from tests.conftest import make_ctx, wait_for

from .hilfen_np import np_befund

OPFER = "ueb-parser"
GRUPPE = "ueberweisung"
FERN = 4_000_000_000.0  # Lebenszeichen mit ferner Zeit bleiben über die ganze Simulation frisch


@pytest.fixture
def prod(settings, redis):
    """Zeitkonstanten wie im Betrieb: Lebenszeichen 2 s, veraltet nach 8 s, Schritt 120 s."""
    context = make_ctx(
        type(settings)(
            **{**settings.__dict__, "heartbeat_s": 2.0, "stale_after_s": 8.0, "step_timeout_s": 120.0}
        ),
        redis,
    )
    yield context
    context.store.close()


def _wd(ctx, zeit: dict) -> Watchdog:
    wd = Watchdog(ctx, ctx.registry.get("watchdog"))
    wd.now = lambda: zeit["t"]
    wd.started = zeit["t"] - 10_000
    return wd


async def _gesund(ctx, name: str, ts: float = FERN, busy=None) -> None:
    await ctx.redis.set(hb_key(name), json.dumps({"ts": ts, "status": "bereit", "busy_since": busy}))


async def _alle_gesund(ctx) -> None:
    for spec in ctx.registry.agents:
        await _gesund(ctx, spec.name)
    for group in GROUPS:
        await ctx.redis.set(proc_key(group), json.dumps({"ts": FERN}))


async def _events(ctx) -> list[Event]:
    return [Event.model_validate_json(f["data"]) for _id, f in await ctx.redis.xrange(EVENTS)]


async def _alarme(ctx, art: str) -> list[dict]:
    return [e.data for e in await _events(ctx) if e.type == m.OPS_ALERT and e.data.get("art") == art]


async def _lauf(ctx, zeit: dict, sekunden: float, tot, takt_s: float = 2.0) -> list[float]:
    """Lässt den Watchdog `sekunden` lang ticken. `tot(t)` sagt, ob das Opfer zur Zeit t tot ist.
    Gibt die Zeitpunkte der Neustart-Befehle zurück; ein Befehl gilt als sofort ausgeführt."""
    wd = _wd(ctx, zeit)
    befehle: list[float] = []
    for _ in range(int(sekunden / takt_s)):
        if tot(zeit["t"]):
            await ctx.redis.delete(hb_key(OPFER))
        else:
            await _gesund(ctx, OPFER)
        await wd.tick()
        n = await ctx.redis.llen(control_key(GRUPPE))
        if n:
            befehle.extend([zeit["t"]] * n)
            await ctx.redis.delete(control_key(GRUPPE))
        zeit["t"] += takt_s
    return befehle


# ================================ B09-9: Abstand ====================================================
async def test_b09_9_abstand_waechst_bis_zur_obergrenze_und_faellt_nie(prod):
    zeit = {"t": 2_000_000.0}
    await _alle_gesund(prod)
    befehle = await _lauf(prod, zeit, 6 * 3600, tot=lambda t: True)
    abstaende = [b - a for a, b in zip(befehle, befehle[1:], strict=False)]
    assert abstaende[:6] == [16.0, 32.0, 64.0, 128.0, 256.0, 300.0]
    assert set(abstaende[5:]) == {300.0}
    assert abstaende == sorted(abstaende)
    assert len(await _alarme(prod, "agent-fehlerhaeufung")) == 1
    eintrag = json.loads(await prod.redis.hget(OPS_WATCHDOG, OPFER))
    assert eintrag["restarts_gesamt"] == len(befehle)
    assert len(json.loads(await prod.redis.hget(OPS_WATCHDOG_HISTORY, OPFER))) <= 6


async def test_b09_9_nach_einer_stunde_gesund_beginnt_der_abstand_neu(prod):
    """Beschreibend (so in Block T25 ausgewiesen): Nach einer Stunde ohne Neustart beginnt der Abstand
    wieder bei 16 s, und die Häufung wird erneut gemeldet."""
    zeit = {"t": 2_000_000.0}
    start = zeit["t"]
    await _alle_gesund(prod)
    befehle = await _lauf(prod, zeit, 3 * 3600, tot=lambda t: t - start < 600 or t - start > 600 + 3700)
    spaet = [b for b in befehle if b - start > 600 + 3700]
    assert [b - a for a, b in zip(spaet, spaet[1:], strict=False)][:2] == [16.0, 32.0]
    assert len(await _alarme(prod, "agent-fehlerhaeufung")) == 2


async def test_b09_9_einordnung_agent_faellt_alle_25_minuten_aus_haeufung_wird_wiederholt_gemeldet(prod):
    """Beschreibend, Folge des Fensters von 3600 s: Fällt ein Agent regelmäßig, aber seltener als der
    größte Abstand aus (hier alle 25 Minuten für 10 s), liegen bei jedem Neustart wieder genau drei im
    Fenster. „agent-fehlerhaeufung“ kommt dann bei jedem Ausfall, nicht genau einmal."""
    zeit = {"t": 2_000_000.0}
    start = zeit["t"]
    await _alle_gesund(prod)
    befehle = await _lauf(prod, zeit, 5 * 3600, tot=lambda t: (t - start) % 1500 < 10)
    assert len(befehle) == 12
    assert len(await _alarme(prod, "agent-fehlerhaeufung")) == 10


# ================================ B09-10: hängender Takt (kurz) =====================================
async def test_b09_10_haengender_takt_ist_am_lebenszeichen_zu_sehen(ctx):
    haengt = asyncio.Event()

    class Takt(Agent):
        tick_interval_s = 0.01

        async def handle(self, task):
            return StepResult(data={})

        async def tick(self):
            haengt.set()
            await asyncio.Event().wait()

    agent = Takt(ctx, ctx.registry.get(OPFER))
    task = asyncio.create_task(agent.run())
    try:
        await asyncio.wait_for(haengt.wait(), 5)
        await wait_for(lambda: agent.busy_since is not None)

        async def im_lebenszeichen():
            raw = await ctx.redis.get(hb_key(OPFER))
            return raw and json.loads(raw)["busy_since"] is not None

        await wait_for(im_lebenszeichen)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# ================================ B09-13: toter Gruppenprozess ======================================
@pytest.mark.parametrize("agent_alter", [0.0, 1.0, 1.9])
@pytest.mark.parametrize("prozess_alter", [0.0, 0.5, 0.99])
async def test_b09_13_prozess_stirbt_keine_befehle_keine_gezaehlten_neustarts(
    prod, agent_alter, prozess_alter
):
    """Der ganze Prozess stirbt zur Zeit T. Die letzten Lebenszeichen sind so alt, wie es der Takt im
    Betrieb erlaubt (Agent bis 2 s, Prozess bis 1 s). Über zwei Minuten: kein Befehl, kein `agent.stale`,
    kein gezählter Neustart, wohl aber die Meldung „prozess-ausgefallen“."""
    zeit = {"t": 7_000_000.0}
    await _alle_gesund(prod)
    gruppe = [s.name for s in prod.registry.group(GRUPPE)]
    for name in gruppe:
        await _gesund(prod, name, ts=zeit["t"] - agent_alter)
    await prod.redis.set(proc_key(GRUPPE), json.dumps({"ts": zeit["t"] - prozess_alter}))
    wd = _wd(prod, zeit)
    for _ in range(240):
        zeit["t"] += 0.5
        await wd.tick()
    assert await prod.redis.llen(control_key(GRUPPE)) == 0
    assert [e for e in await _events(prod) if e.type == m.AGENT_STALE] == []
    for name in gruppe:
        eintrag = json.loads(await prod.redis.hget(OPS_WATCHDOG, name))
        assert eintrag["restarts_gesamt"] == 0 and eintrag["zustand"] == "ausgefallen"
    assert [a["gruppe"] for a in await _alarme(prod, "prozess-ausgefallen")] == [GRUPPE, GRUPPE]


async def test_b09_13_einzelner_toter_agent_bei_lebendem_prozess_wird_weiter_neu_gestartet(prod):
    """Gegenprobe: Die Bedingung darf echte Neustarts nicht verhindern."""
    zeit = {"t": 7_000_000.0}
    await _alle_gesund(prod)
    await _gesund(prod, OPFER, ts=zeit["t"])
    wd = _wd(prod, zeit)
    befehl_nach = None
    for i in range(40):
        zeit["t"] += 0.5
        await prod.redis.set(proc_key(GRUPPE), json.dumps({"ts": zeit["t"] - 1.0}))  # Prozess lebt
        await wd.tick()
        if await prod.redis.llen(control_key(GRUPPE)):
            befehl_nach = (i + 1) * 0.5
            break
    assert befehl_nach == 8.5  # erster Takt nach Ablauf der Frist von 8 s


@np_befund(
    "NP09-12", "Prozess stirbt, während ein Schritt kurz vor der Hänger-Grenze steht: gezählter Neustart"
)
async def test_b09_13_haenger_grenze_wird_kurz_nach_dem_tod_des_prozesses_erreicht(prod):
    """Die Sperre hängt am Alter des Prozess-Lebenszeichens (höchstens 4 s). „Hängt“ wird aber aus
    `busy_since` im letzten Lebenszeichen gerechnet, nicht aus dessen Alter. Überschreitet ein Schritt die
    Hänger-Grenze (150 s) in den ersten 4 s nach dem Tod des Prozesses, ordnet der Watchdog einen
    Neustart an und zählt ihn, obwohl niemand ihn ausführt."""
    zeit = {"t": 7_000_000.0}
    await _alle_gesund(prod)
    await _gesund(prod, OPFER, ts=zeit["t"], busy=zeit["t"] - 148.5)  # Grenze bei 150 s
    await prod.redis.set(proc_key(GRUPPE), json.dumps({"ts": zeit["t"]}))  # letzter Herzschlag: jetzt
    wd = _wd(prod, zeit)
    for _ in range(240):
        zeit["t"] += 0.5
        await wd.tick()
    eintrag = json.loads(await prod.redis.hget(OPS_WATCHDOG, OPFER))
    assert (await prod.redis.llen(control_key(GRUPPE)), eintrag["restarts_gesamt"]) == (0, 0)


# ================================ Audit: Hilfen =====================================================
def _logger(ctx, replica: int = 0) -> AuditLogger:
    return AuditLogger(ctx, ctx.registry.get("audit-logger"), replica)


def _audit(ctx) -> list[dict]:
    return ctx.store.query("SELECT * FROM audit ORDER BY id")


async def _publish(ctx, n: int, start: int = 0, **fields) -> list[str]:
    values = {"type": m.STEP_COMPLETED, "agent": OPFER, "outcome": "ok", **fields}
    return [
        await ctx.bus.publish(
            Event(case_id=f"c{i % 7}", trace_id="t", playbook="pb", step=f"{i}:x", ts_sim=float(i), **values)
        )
        for i in range(start, start + n)
    ]


def _luecken(ctx) -> list[dict]:
    return [json.loads(r["detail"]) for r in _audit(ctx) if r["action"] == GAP]


# ================================ B09-14: Kürzen ohne Engine-Gruppe ==================================
async def test_b09_14_ohne_engine_gruppe_wird_nicht_gekuerzt_und_die_engine_bekommt_alles(ctx):
    ctx.extras.update(audit_keep_newest=5, audit_trim_interval_s=0.0, audit_alert_len=10)
    ids = await _publish(ctx, 40)
    logger = _logger(ctx)
    for _ in range(3):
        await logger.tick()
    stau = await _alarme(ctx, "events-stau")
    assert len(stau) == 1 and stau[0]["gruppe"] == "g:engine (fehlt)"
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    rows = await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1)
    assert [sid for sid, _f in rows][:40] == ids
    for sid, _f in rows:
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
    await logger.tick()  # jetzt darf gekürzt werden
    assert await ctx.redis.xlen(EVENTS) == 5


async def test_b09_14_grenze_andere_spaetere_gruppe_sieht_nur_den_rest(ctx):
    """Beschreibend, als Grenze ausgewiesen: Für jede andere später angelegte Gruppe bleibt B09-14."""
    ctx.extras.update(audit_keep_newest=5, audit_trim_interval_s=0.0)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await _publish(ctx, 40)
    for sid, _f in await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1):
        await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
    await _logger(ctx).tick()
    await ctx.bus.ensure_group(EVENTS, "g:spaeter")
    rows = await ctx.bus.read_new(EVENTS, "g:spaeter", "c", count=100, block_ms=1)
    assert len(rows) == 5


async def test_nachgestellt_zwei_instanzen_mit_abstuerzen_und_engine_gruppe_wird_gekuerzt(ctx):
    """Der Test des Prüfers scheitert heute nur an seiner letzten Zeile („gekürzt wurde trotzdem“), weil
    er ohne Engine-Gruppe läuft. Hier mit einer Engine-Gruppe, die alles liest und bestätigt: je
    Ereignis genau ein Eintrag, und am Ende ist bis auf die neuesten 50 gekürzt."""
    import random

    rng = random.Random(26)
    ctx.settings = type(ctx.settings)(**{**ctx.settings.__dict__, "claim_idle_ms": 1})
    ctx.extras.update(audit_keep_newest=50, audit_trim_interval_s=0.0)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    alle: list[str] = []
    original_ack = ctx.bus.ack
    original_audit = ctx.store.audit

    async def ack(stream, group, msg_id, delete=False):
        if stream == EVENTS and group == GROUP and rng.random() < 0.03:
            raise ConnectionError("Absturz vor dem Bestätigen")
        return await original_ack(stream, group, msg_id, delete=delete)

    def audit(*a, **k):
        if rng.random() < 0.03:
            raise RuntimeError("Absturz vor dem Schreiben")
        return original_audit(*a, **k)

    async def engine_liest():
        while rows := await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1):
            for sid, _f in rows:
                await original_ack(EVENTS, ENGINE_GROUP, sid)

    ctx.bus.ack = ack
    ctx.store.audit = audit
    logger = [_logger(ctx, 0), _logger(ctx, 1)]
    abstuerze = 0
    for runde in range(40):
        alle += await _publish(ctx, rng.randint(0, 60), start=len(alle))
        await engine_liest()
        for i in (0, 1):
            try:
                await logger[i].tick()
            except (ConnectionError, RuntimeError):
                abstuerze += 1
                logger[i] = _logger(ctx, i)
        if runde % 5 == 0:
            await asyncio.sleep(0.002)
    ctx.bus.ack, ctx.store.audit = original_ack, original_audit
    for _ in range(3):
        await asyncio.sleep(0.005)
        await engine_liest()
        for one in logger:
            one._last_foreign = float("-inf")
            await one.tick()
    assert abstuerze > 5
    keys = [r["dedup_key"] for r in _audit(ctx)]
    assert len(keys) == len(set(keys)) == len(alle)
    assert sorted(keys) == sorted(alle)
    assert (await ctx.redis.xpending(EVENTS, GROUP))["pending"] == 0
    assert await ctx.redis.xlen(EVENTS) == 50


async def test_nachgestellt_b09_14_case_created_erreicht_die_spaeter_gestartete_engine(ctx):
    """Die „Einordnung“ des Prüfers setzte voraus, dass ohne Engine-Gruppe gekürzt wird. Das geschieht
    nicht mehr; das Ereignis `case.created` steht noch im Stream und die Engine verarbeitet es."""
    from src.core.engine import Engine
    from src.core.playbook import load_playbooks

    ctx.extras.update(audit_keep_newest=1, audit_trim_interval_s=0.0)
    case_id = await ctx.new_case("ueberweisung", {"synthetisch": True}, "test")
    await _publish(ctx, 5)
    await _logger(ctx).tick()
    typen = [Event.model_validate_json(f["data"]).type for _i, f in await ctx.redis.xrange(EVENTS)]
    assert typen[0] == m.CASE_CREATED and len(typen) == 6
    engine = Engine(ctx, load_playbooks(ctx.settings.playbook_dir, ctx.registry.names()))
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    for msg_id, fields in await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1):
        await engine._consume(msg_id, fields)
    assert ctx.store.get_case_state(case_id)["status"] == "laeuft"


# ================================ B09-15: Lücken =====================================================
async def test_b09_15_luecke_wird_mit_genauer_anzahl_sichtbar(ctx):
    await ctx.bus.ensure_group(EVENTS, GROUP)
    ids = await _publish(ctx, 100)
    await ctx.redis.xtrim(EVENTS, maxlen=30, approximate=False)  # wie MAXLEN, nur exakt
    logger = _logger(ctx)
    await logger.tick()
    luecken = _luecken(ctx)
    assert [d["anzahl"] for d in luecken] == [70]
    assert luecken[0]["vor"] == ids[70]
    assert [r["dedup_key"] for r in _audit(ctx) if r["action"] == m.STEP_COMPLETED] == ids[70:]
    assert [a["anzahl"] for a in await _alarme(ctx, "audit-luecke")] == [70]
    await logger.tick()
    await _logger(ctx).tick()  # auch ein Neustart meldet dieselbe Lücke nicht noch einmal
    assert len(_luecken(ctx)) == 1 and len(await _alarme(ctx, "audit-luecke")) == 1


async def test_b09_15_zweite_luecke_wird_mit_ihrer_eigenen_anzahl_gemeldet(ctx):
    """Nach einer ersten Lücke liest der Logger weiter; später entsteht eine zweite. Die Anzahl der
    zweiten Lücke enthält die erste nicht noch einmal. (31 statt 30: Auch die Meldung „audit-luecke“
    der ersten Lücke stand ungelesen im Stream und wurde mit gekürzt.)"""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await _publish(ctx, 100)
    await ctx.redis.xtrim(EVENTS, maxlen=30, approximate=False)
    logger = _logger(ctx)
    await logger.tick()
    await _publish(ctx, 50, start=100)
    await ctx.redis.xtrim(EVENTS, maxlen=20, approximate=False)  # 30 der 50 neuen und die Meldung sind weg
    await logger.tick()
    assert [d["anzahl"] for d in _luecken(ctx)] == [70, 31]
    assert len([r for r in _audit(ctx) if r["action"] == m.STEP_COMPLETED]) == 30 + 20


async def test_b09_15_nach_einer_luecke_faellt_der_rueckstau_wieder_auf_null(ctx):
    """Kann eine MAXLEN-Lücke den Rückstau dauerhaft hochhalten (`lag` stimmt nach dem Kürzen nicht
    mehr)? Geprüft für den Audit-Logger und für die Engine-Gruppe."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await ctx.bus.ensure_group(EVENTS, ENGINE_GROUP)
    await _publish(ctx, 100)
    await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=10, block_ms=1)
    await ctx.redis.xtrim(EVENTS, maxlen=30, approximate=False)
    logger = _logger(ctx)
    await logger.tick()
    await logger.tick()  # liest auch die eigene Meldung „audit-luecke“
    assert await ctx.bus.backlog(EVENTS, GROUP) == 0
    for _ in range(3):
        for sid, _f in await ctx.bus.read_own_pending(EVENTS, ENGINE_GROUP, "engine-0", count=100):
            await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
        for sid, _f in await ctx.bus.read_new(EVENTS, ENGINE_GROUP, "engine-0", count=100, block_ms=1):
            await ctx.bus.ack(EVENTS, ENGINE_GROUP, sid)
    assert (await ctx.redis.xpending(EVENTS, ENGINE_GROUP))["pending"] == 0
    assert await ctx.bus.backlog(EVENTS, ENGINE_GROUP) == 0
    assert await ctx.max_backlog() == 0


async def test_b09_15_zugestellt_und_dann_geloescht_bekommt_einen_eintrag(ctx):
    ids = await _publish(ctx, 5)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await ctx.bus.read_new(EVENTS, GROUP, "audit-logger-0", count=5, block_ms=1)  # Absturz danach
    await ctx.redis.xdel(EVENTS, ids[1], ids[3])
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert sorted(r["dedup_key"] for r in rows if r["action"] == LOST) == [ids[1], ids[3]]
    assert {r["dedup_key"] for r in rows if r["action"] != LOST} >= {ids[0], ids[2], ids[4]}
    assert [a["anzahl"] for a in await _alarme(ctx, "events-verloren")] == [2]


# -- die vier ausgewiesenen nicht erkannten Fälle (Block T25) -----------------------------------------
async def test_b09_15_nicht_erkannt_1_kuerzen_zwischen_pruefung_und_lesen(ctx):
    """Beschreibend (ausgewiesen). Die Lücke bleibt auch später unerkannt: Nach dem Lesen liegt die
    Leseposition hinter ihr."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await _publish(ctx, 40)
    logger = _logger(ctx)
    original = ctx.bus.read_new
    einmal = {"an": True}

    async def read_new(stream, group, consumer, count=1, block_ms=1000):
        if einmal["an"] and group == GROUP:
            einmal["an"] = False
            await ctx.redis.xtrim(EVENTS, maxlen=10, approximate=False)
        return await original(stream, group, consumer, count=count, block_ms=block_ms)

    ctx.bus.read_new = read_new
    try:
        await logger.tick()
    finally:
        ctx.bus.read_new = original
    await logger.tick()
    assert len([r for r in _audit(ctx) if r["action"] == m.STEP_COMPLETED]) == 10
    assert _luecken(ctx) == [] and await _alarme(ctx, "audit-luecke") == []


async def test_b09_15_einzeln_geloeschter_eintrag_vor_einer_luecke_wird_mitgezaehlt(ctx):
    """Beschreibend. Versuch, den ausgewiesenen Fall 2 („Redis kennt `entries-read` nicht“) herzustellen:
    Ein einzelner Eintrag hinter der Leseposition wird gelöscht (`lag` ist danach unbekannt), dann wird
    gekürzt. `entries-read` bleibt bekannt, die Lücke wird gemeldet, und der einzeln gelöschte Eintrag
    zählt mit: 24 gekürzte + 1 gelöschter = 25. Fall 2 selbst ließ sich so nicht herstellen."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    ids = await _publish(ctx, 40)
    logger = _logger(ctx)
    await ctx.bus.read_new(EVENTS, GROUP, logger.consumer, count=5, block_ms=1)
    await ctx.redis.xdel(EVENTS, ids[20])
    gruppe = next(g for g in await ctx.redis.xinfo_groups(EVENTS) if g["name"] == GROUP)
    assert gruppe.get("lag") is None and gruppe.get("entries-read") == 5
    await ctx.redis.xtrim(EVENTS, maxlen=10, approximate=False)
    await logger.tick()
    assert [d["anzahl"] for d in _luecken(ctx)] == [25]


async def test_b09_15_nicht_erkannt_3_einzeln_geloeschte_noch_nicht_zugestellte_eintraege(ctx):
    """Beschreibend (ausgewiesen): Die Leseposition liegt im Stream, ein einzelner ungelesener Eintrag
    dahinter wird gelöscht."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    logger = _logger(ctx)
    await _publish(ctx, 3)
    await logger.tick()
    ids = await _publish(ctx, 7, start=3)
    await ctx.redis.xdel(EVENTS, ids[4])
    await logger.tick()
    rows = _audit(ctx)
    assert len(rows) == 9 and ids[4] not in {r["dedup_key"] for r in rows}
    assert await _alarme(ctx, "audit-luecke") == [] and await _alarme(ctx, "events-verloren") == []


async def test_b09_15_leseposition_am_anfang_ein_geloeschter_eintrag_wird_als_luecke_gezaehlt(ctx):
    """Beschreibend: Hat der Logger noch nie gelesen (Position 0-0), gilt jeder vorn fehlende Eintrag
    als Lücke, auch ein einzeln gelöschter erster Eintrag."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    ids = await _publish(ctx, 10)
    await ctx.redis.xdel(EVENTS, ids[0])
    await _logger(ctx).tick()
    assert [d["anzahl"] for d in _luecken(ctx)] == [1]


async def test_b09_15_nicht_erkannt_4_geleertes_redis(ctx):
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await _publish(ctx, 10)
    await ctx.redis.flushdb()
    await _publish(ctx, 3, start=10)
    await _logger(ctx).tick()
    assert len(_audit(ctx)) == 3 and _luecken(ctx) == []


# -- weitere Fälle --------------------------------------------------------------------------------------
async def test_b09_15_stream_ganz_leer_gekuerzt_wird_mit_dem_naechsten_ereignis_erkannt(ctx):
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await _publish(ctx, 10)
    await ctx.redis.xtrim(EVENTS, maxlen=0, approximate=False)
    logger = _logger(ctx)
    await logger.tick()
    assert _luecken(ctx) == []  # leerer Stream: noch nichts zu sehen
    await _publish(ctx, 2, start=10)
    await logger.tick()
    assert [d["anzahl"] for d in _luecken(ctx)] == [10]


@np_befund(
    "NP09-14", "zweite Lücke an derselben Leseposition (nach neu angelegter Gruppe) bekommt keinen Eintrag"
)
async def test_b09_15_zweite_luecke_an_derselben_leseposition_bekommt_einen_eigenen_eintrag(ctx):
    """Der Audit-Eintrag der Lücke trägt `dedup_key = luecke:<Leseposition>`. Entsteht später noch
    einmal eine Lücke an derselben Leseposition (die Gruppe wurde neu angelegt und steht wieder bei
    0-0), verwirft die Datenbank den zweiten Eintrag; nur die flüchtige Meldung kommt."""
    await ctx.bus.ensure_group(EVENTS, GROUP)
    await _publish(ctx, 20)
    await ctx.redis.xtrim(EVENTS, maxlen=5, approximate=False)
    await _logger(ctx).tick()
    assert [d["anzahl"] for d in _luecken(ctx)] == [15]
    await ctx.redis.xgroup_destroy(EVENTS, GROUP)  # Gruppe geht verloren und wird neu angelegt
    await _publish(ctx, 20, start=20)
    await ctx.redis.xtrim(EVENTS, maxlen=5, approximate=False)
    await _logger(ctx).tick()
    letzte = (await _alarme(ctx, "audit-luecke"))[-1]
    assert letzte["nach"] == "0-0" and letzte["anzahl"] > 15  # die Meldung kommt (und zählt die erste Lücke mit)
    assert len(_luecken(ctx)) == 2  # tatsächlich 1


# ================================ B09-16: Bezeichner =================================================
@pytest.mark.parametrize(
    "wert",
    [
        "Erika Mustermann",
        "Mustermann",
        "erika mustermann",
        "Diagnose: I10",
        "erika@example.org",
        "a" * 65,
        "zeile\numbruch",
        "abc\n",
        "<script>",
        "A123456789",
        "x;y",
        "é",
        123,
        None,
        ["a"],
    ],
)
def test_b09_16_freitext_wird_ersetzt(wert):
    assert ident(wert) == PLACEHOLDER


def test_b09_16_betroffener_agent_und_gruppe_nur_aus_bekannten_namen(ctx):
    bekannt = {*ctx.registry.names(), "engine", "supervisor"}
    event = Event(
        case_id="",
        trace_id="",
        playbook="",
        step="",
        ts_sim=0.0,
        type=m.OPS_ALERT,
        agent="watchdog",
        data={"art": "prozess-ausgefallen", "agent": "mustermann", "gruppe": "mustermann"},
    )
    out = detail(event, "1-0", bekannt)
    assert out["betrifft"] == PLACEHOLDER and out["gruppe"] == PLACEHOLDER
    assert out["art"] == "prozess-ausgefallen"


@np_befund("NP09-13", "das Bezeichner-Muster lässt mehr durch als „ein einzelnes kleingeschriebenes Wort“")
@pytest.mark.parametrize(
    "wert",
    ["1985-03-07", "030-1234567", "erika.mustermann", "mustermann_erika_1985-03-07", "k123456789", "i10.90"],
)
def test_b09_16_daten_nummern_und_zusammengesetzte_namen_werden_ersetzt(wert):
    """Ausgewiesene Grenze: „Ein einzelnes kleingeschriebenes Wort bestünde das Muster.“ Tatsächlich
    bestehen auch Datumsangaben, Ziffernfolgen (Telefon, Versichertennummer klein geschrieben) und mit
    Punkt, Strich oder Unterstrich zusammengesetzte Namen bis 64 Zeichen."""
    assert ident(wert) == PLACEHOLDER


async def test_b09_16_ende_zu_ende_spalten_actor_und_action(ctx):
    await ctx.bus.ensure_group(EVENTS, GROUP)
    marke = "Erika Mustermann, geb. 07.03.1985"
    await _publish(ctx, 1, type=marke, agent=marke)
    await ctx.emit(m.OPS_ALERT, "watchdog", {"art": marke, "agent": marke, "gruppe": marke, "hinweis": marke})
    await _logger(ctx).tick()
    rows = _audit(ctx)
    assert len(rows) == 2
    assert marke not in json.dumps(rows, ensure_ascii=False)
    assert rows[0]["actor"] == PLACEHOLDER and rows[0]["action"] == PLACEHOLDER
