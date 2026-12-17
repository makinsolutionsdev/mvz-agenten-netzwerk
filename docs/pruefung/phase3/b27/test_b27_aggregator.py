"""B27 Schwerpunkt 4: Quartals-Aggregator. Genau ein Abschluss je Quartal bei Neustart, mehreren Instanzen,
doppelter Zustellung, Fällen nach dem Abschluss und Redis-Fehlern. Lesart `versatz_quartale = 1`."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from src.agents.abrechnung import abr_quartals_aggregator as qa
from src.agents.abrechnung._hilfen_b23 import ARTEN
from src.core import messages as m
from src.core.bus import EVENTS
from src.core.clock import SimClock
from src.core.messages import Event, Task

AGENT = qa.AGENT_NAME


def _ts(jahr: int, monat: int, tag: int) -> float:
    return datetime(jahr, monat, tag, tzinfo=UTC).timestamp()


@pytest.fixture
def zeit(ctx):
    stand = [_ts(2026, 1, 10)]
    ctx.clock = SimClock(factor=1.0, real_anchor=0.0, sim_anchor=0.0, time_fn=lambda: stand[0])
    return stand


def _agent(ctx, replica: int = 0):
    return qa.AGENT(ctx, ctx.registry.get(AGENT), replica)


def _kennzahlen(zeilen=3, **je_art) -> dict:
    return {
        "zeilen": zeilen,
        "fehler_gesamt": sum(je_art.values()),
        "je_art": {**dict.fromkeys(ARTEN, 0), **je_art},
    }


async def _zaehle(ctx, agent, case_id, quartal="2025-Q4", kennzahlen=None):
    if ctx.store.get_case(case_id) is None:
        payload = {"synthetisch": True, "quartal": quartal, "leistungen": []}
        ctx.store.create_case(case_id, "abrechnung", "t-" + case_id, payload, ctx.clock.now(), "b27")
        data = {"bericht": "x", "kennzahlen": kennzahlen or _kennzahlen()}
        ctx.store.save_step(case_id, f"9:{qa.QUELLE}", qa.QUELLE, "ok", data, finished_sim=ctx.clock.now())
    result = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="t-" + case_id,
            playbook="abrechnung_quartal",
            step=f"10:{AGENT}",
            agent=AGENT,
        )
    )
    qa.Ergebnis.model_validate(result.data)
    return result


async def _abschluesse(ctx, quartal: str | None = None) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    events = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    treffer = [e for e in events if e.type == m.OPS_ALERT and e.data.get("art") == "quartalsabschluss"]
    return [e for e in treffer if quartal is None or e.data["quartal"] == quartal]


async def _summen(ctx, quartal="2025-Q4"):
    return qa.summen_lesen(await ctx.redis.hgetall(qa.summen_key(quartal)))


# -- Fälligkeit -------------------------------------------------------------------------------
async def test_abschluss_erst_nach_ende_des_folgequartals(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "A1")
    for stand in (_ts(2026, 1, 10), _ts(2026, 3, 31), _ts(2026, 4, 1) - 1):
        zeit[0] = stand
        await agent.tick()
        assert await _abschluesse(ctx) == []
    zeit[0] = _ts(2026, 4, 1)
    await agent.tick()
    (e,) = await _abschluesse(ctx)
    assert e.data["quartal"] == "2025-Q4" and e.data["faelle"] == 1


# -- doppelte Zustellung ----------------------------------------------------------------------
async def test_doppelte_und_gleichzeitige_zustellung_zaehlt_einmal(ctx, zeit):
    agenten = [_agent(ctx, i) for i in range(4)]
    await _zaehle(ctx, agenten[0], "D1", kennzahlen=_kennzahlen(5, alter=2))
    ergebnisse = await asyncio.gather(*[_zaehle(ctx, a, "D1") for a in agenten for _ in range(5)])
    assert [r.data["gezaehlt"] for r in ergebnisse] == [False] * 20
    assert all(r.outcome == "ok" for r in ergebnisse)
    s = await _summen(ctx)
    assert (s["faelle"], s["zeilen"], s["fehler_gesamt"], s["fehler_je_art"]["alter"]) == (1, 5, 2, 2)
    # 30 verschiedene Fälle gleichzeitig über vier Instanzen, jeder dreimal zugestellt
    await asyncio.gather(*[_zaehle(ctx, agenten[i % 4], f"D-{i % 30}") for i in range(90)])
    assert (await _summen(ctx))["faelle"] == 31


async def test_fehler_zwischen_zaehlen_und_antwort_zaehlt_bei_wiederholung_nicht_doppelt(
    ctx, zeit, monkeypatch
):
    """Redis fällt aus, nachdem das Lua-Skript gezählt hat, aber bevor der Schritt sein Ergebnis hat. Die
    Wiederholung des Schritts darf nicht noch einmal zählen."""
    agent = _agent(ctx)
    echt = ctx.redis.hgetall
    zustand = {"kaputt": True}

    async def hgetall(key):
        if zustand["kaputt"]:
            zustand["kaputt"] = False
            raise RedisConnectionError("b27: Verbindung weg")
        return await echt(key)

    monkeypatch.setattr(ctx.redis, "hgetall", hgetall)
    with pytest.raises(RedisConnectionError):
        await _zaehle(ctx, agent, "F1", kennzahlen=_kennzahlen(4, ausschluss=1))
    ergebnis = await _zaehle(ctx, agent, "F1")
    s = await _summen(ctx)
    assert (s["faelle"], s["zeilen"], s["fehler_gesamt"]) == (1, 4, 1)
    assert ergebnis.data["faelle"] == 1


# -- genau ein Abschluss ----------------------------------------------------------------------
async def test_viele_instanzen_gleichzeitig_und_neustart_ein_abschluss(ctx, zeit):
    erste = [_agent(ctx, i) for i in range(12)]
    for i in range(7):
        await _zaehle(ctx, erste[i], f"M{i}", kennzahlen=_kennzahlen(2, alter=1))
    zeit[0] = _ts(2026, 4, 2)
    await asyncio.gather(*[a.tick() for a in erste], *[a.tick() for a in erste])
    # „Neustart“: neue Instanzen auf demselben Redis
    await asyncio.gather(*[_agent(ctx, i).tick() for i in range(12)])
    zeit[0] = _ts(2027, 1, 1)
    await asyncio.gather(*[_agent(ctx, i).tick() for i in range(3)])
    (e,) = await _abschluesse(ctx)
    assert e.data["faelle"] == 7 and e.data["fehler_je_art"]["alter"] == 7 and e.data["zeilen"] == 14
    assert e.data["abgeschlossen_sim"].startswith("2026-04-02")


async def test_zaehlen_und_abschliessen_gleichzeitig_abschluss_stimmt_mit_summen(ctx, zeit):
    """Während die Takte abschließen, treffen weitere Fälle ein. Genau ein Abschluss; jeder Fall steht entweder
    im Abschluss oder unter `nach_abschluss`, keiner in beiden und keiner in keinem."""
    agenten = [_agent(ctx, i) for i in range(6)]
    await _zaehle(ctx, agenten[0], "G-start")
    zeit[0] = _ts(2026, 4, 2)
    aufgaben = []
    for i in range(60):
        aufgaben.append(_zaehle(ctx, agenten[i % 6], f"G-{i}"))
        if i % 5 == 0:
            aufgaben.append(agenten[(i + 1) % 6].tick())
    await asyncio.gather(*aufgaben)
    await agenten[0].tick()
    (e,) = await _abschluesse(ctx)
    s = await _summen(ctx)
    assert s["faelle"] == 61
    assert e.data["faelle"] + s["nach_abschluss"] == s["faelle"], (e.data["faelle"], s)


async def test_faelle_nach_dem_abschluss_kein_zweiter_abschluss(ctx, zeit):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "N1")
    zeit[0] = _ts(2026, 4, 2)
    await agent.tick()
    for i in range(5):
        r = await _zaehle(ctx, agent, f"N-spaet-{i}", kennzahlen=_kennzahlen(1, geschlecht=1))
        assert r.data["abgeschlossen"] is True and r.outcome == "ok"
        await agent.tick()
    zeit[0] = _ts(2026, 10, 2)
    await _agent(ctx, 1).tick()
    (e,) = await _abschluesse(ctx)
    s = await _summen(ctx)
    assert e.data["faelle"] == 1 and s["faelle"] == 6 and s["nach_abschluss"] == 5


async def test_mehrere_quartale_je_ein_abschluss_in_richtiger_reihenfolge(ctx, zeit):
    agent = _agent(ctx)
    for q in ("2025-Q3", "2025-Q4", "2026-Q1", "2026-Q2"):
        await _zaehle(ctx, agent, f"Q-{q}", quartal=q)
    zeit[0] = _ts(2026, 7, 2)  # fällig: 2025-Q3 (ab 2026-01-01), 2025-Q4 (ab 04-01), 2026-Q1 (ab 07-01)
    await agent.tick()
    await agent.tick()
    assert sorted(e.data["quartal"] for e in await _abschluesse(ctx)) == ["2025-Q3", "2025-Q4", "2026-Q1"]


# -- Redis-Fehler mitten in der Transaktion ---------------------------------------------------
class _Stoerung:
    """Lässt `execute` der Pipeline scheitern: 'vor' = nichts wurde gesendet, 'nach' = EXEC lief, die
    Antwort ging verloren."""

    def __init__(self, redis, art: str, mal: int = 1) -> None:
        self.redis, self.art, self.mal = redis, art, mal
        self.echt = redis.pipeline

    def pipeline(self, *args, **kwargs):
        pipe = self.echt(*args, **kwargs)
        echt_execute = pipe.execute
        stoerung = self

        async def execute(*a, **k):
            if stoerung.mal > 0:
                stoerung.mal -= 1
                if stoerung.art == "nach":
                    await echt_execute(*a, **k)
                else:
                    await pipe.reset()
                raise RedisConnectionError("b27: Verbindung mitten in der Transaktion weg")
            return await echt_execute(*a, **k)

        pipe.execute = execute
        return pipe


@pytest.mark.parametrize("art", ["vor", "nach"])
async def test_redis_fehler_in_der_transaktion_ein_abschluss(ctx, zeit, monkeypatch, art):
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "R1")
    zeit[0] = _ts(2026, 4, 2)
    # 'vor': zwei Takte scheitern, bevor etwas geschrieben ist. 'nach': der erste Takt schreibt, die Antwort
    # geht verloren; jeder weitere Takt findet die Marke.
    monkeypatch.setattr(
        ctx.redis, "pipeline", _Stoerung(ctx.redis, art, mal=2 if art == "vor" else 1).pipeline
    )
    for _ in range(2 if art == "vor" else 1):
        with pytest.raises(RedisConnectionError):
            await agent.tick()
    marke = await ctx.redis.exists(qa.abschluss_key("2025-Q4"))
    ereignisse = await _abschluesse(ctx)
    assert bool(marke) == bool(ereignisse), "Marke und Ereignis gehören zusammen"
    await agent.tick()
    await _agent(ctx, 1).tick()
    assert len(await _abschluesse(ctx)) == 1
    assert await ctx.redis.exists(qa.abschluss_key("2025-Q4"))


# -- Quartale, die den Takt stören ------------------------------------------------------------
@pytest.mark.parametrize("gift", ["0000-Q1", "0000-Q2", "9999-Q4", "9999-Q3"])
async def test_ein_fall_mit_unmoeglichem_jahr_blockiert_die_abschluesse_nicht(ctx, zeit, gift):
    """Das Quartal kommt aus dem Fall (nicht vertrauenswürdig). `JJJJ-Qn` lässt das Jahr 0000 und 9999 zu;
    `faellig_ab` rechnet daraus ein Datum außerhalb des Kalenders."""
    agent = _agent(ctx)
    r = await _zaehle(ctx, agent, "P-gift", quartal=gift)
    await _zaehle(ctx, agent, "P-gut", quartal="2025-Q4")
    zeit[0] = _ts(2026, 4, 2)
    fehler = None
    try:
        await agent.tick()
    except Exception as exc:  # der laufende Agent fängt das ab und zählt tick_errors
        fehler = exc
    abschluesse = [e.data["quartal"] for e in await _abschluesse(ctx)]
    print(
        f"\nB27-GIFT {gift}: gezaehlt={r.data['gezaehlt']} outcome={r.outcome} tick_fehler={fehler!r} abschluesse={abschluesse}"
    )
    assert fehler is None, f"tick() scheitert an Quartal {gift}: {fehler!r}"
    assert "2025-Q4" in abschluesse


async def test_unmoegliches_jahr_im_laufenden_netz(net, ctx):
    """Derselbe Fall Ende-zu-Ende: Ein einziger Fall mit Quartal 0000-Q1 darf den Abschluss der anderen
    Quartale im laufenden Netz nicht verhindern."""
    from tests._b27.hilfen_b27 import endzustand, fall, ins_netz, schnell, zeile

    from tests.conftest import wait_for

    await schnell(ctx)
    gift = await ins_netz(ctx, fall([zeile("90030")], quartal="0000-Q1"), "B27-GIFT-NETZ")
    gut = await ins_netz(ctx, fall([zeile("90030")]), "B27-GUT-NETZ")
    zustaende = (await endzustand(ctx, gift), await endzustand(ctx, gut))
    index = sorted(await ctx.redis.smembers(qa.INDEX_KEY))
    print(f"\nB27-GIFT-NETZ zustaende={zustaende} index={index}")
    assert "2025-Q4" in index
    if "0000-Q1" not in index:
        return  # der Fall kam nicht bis zum Aggregator: hier kein Befund
    (agent,) = [a for s in net.supervisors.values() for (name, _r), a in s.agents.items() if name == AGENT]
    stand = [_ts(2026, 4, 2)]
    ctx.clock = SimClock(factor=1.0, real_anchor=0.0, sim_anchor=0.0, time_fn=lambda: stand[0])
    try:
        await wait_for(lambda: _abschluesse(ctx, "2025-Q4"), max_s=10)
    except AssertionError:
        pytest.fail(
            f"kein Abschluss für 2025-Q4 nach 10 s; tick_errors={agent.tick_errors}, Status: {agent.detail if hasattr(agent, 'detail') else ''}"
        )


async def test_quartal_mit_fremden_ziffernzeichen_wird_nicht_als_eigenes_quartal_gezaehlt(ctx, zeit):
    """`\\d` trifft auch Ziffern anderer Schriften. '２０２５-Q4' (vollbreit) ist nicht die Form JJJJ-Qn."""
    agent = _agent(ctx)
    r = await _zaehle(ctx, agent, "U1", quartal="２０２５-Q4")
    index = sorted(await ctx.redis.smembers(qa.INDEX_KEY))
    assert r.outcome == "fail" and index == [], f"gezählt unter {index}"


async def test_abschluss_nutzt_nur_die_simulierte_uhr(ctx, zeit):
    """Die echte Uhr steht weit nach dem Fälligkeitstag, die simulierte davor: kein Abschluss."""
    agent = _agent(ctx)
    await _zaehle(ctx, agent, "Z1", quartal="2020-Q1")  # nach echter Zeit längst fällig
    zeit[0] = _ts(2020, 6, 30)
    await agent.tick()
    assert await _abschluesse(ctx) == []
    zeit[0] = _ts(2020, 7, 1)
    await agent.tick()
    assert len(await _abschluesse(ctx)) == 1
