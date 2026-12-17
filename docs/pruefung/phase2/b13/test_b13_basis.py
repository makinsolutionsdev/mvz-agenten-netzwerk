"""B13 (T30): Basis der Generatoren (`src/agents/fallstrom/basis.py`): Takt, Drift, Rückstau, Neustart,
Absturz, zwei Prozesse, Gold-Datei. Rot = Befund. Tests mit `beobachtung` im Namen halten ein Verhalten
fest, das nicht zugesagt ist, aber bewertet werden muss.
"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
import random
import subprocess
import sys
from dataclasses import replace

import pytest

from src.agents.fallstrom import basis
from src.agents.fallstrom.basis import Entwurf, Generator, append_gold, counter_key, read_gold
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.limits import BudgetStopped
from src.core.messages import CASE_CREATED, Task
from src.core.store import Store
from tests.conftest import make_ctx

from .b13_hilfen import generator, schnell

NAME = "gen-termin"
STAU_AGENT = "intake-klassifizierer"


class Uhr:
    def __init__(self) -> None:
        self.t = 5000.0

    def monotonic(self) -> float:
        return self.t


@pytest.fixture
def uhr(monkeypatch) -> Uhr:
    gestellt = Uhr()
    monkeypatch.setattr(basis, "time", gestellt)
    return gestellt


class Probe(Generator):
    prefix = "PRB"

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.gebaut: list[tuple[int, float]] = []
        self.fehler: Exception | None = None
        self.versuche = 0

    async def build(self, index, rng) -> Entwurf:
        self.versuche += 1
        if self.fehler is not None:
            raise self.fehler
        self.gebaut.append((index, basis.time.monotonic()))
        return Entwurf(
            case_type="termin",
            payload={"synthetisch": True, "n": index, "wurf": rng.random()},
            soll={"falltyp": "termin", "n": index},
            marker=["ohne_besonderheit"],
        )


def _probe(ctx, rate: float, schwelle: int = 200) -> Probe:
    ctx.settings = replace(ctx.settings, cases_per_hour=rate, backpressure_max_len=schwelle)
    return Probe(ctx, ctx.registry.get(NAME))


def _gold_zeilen(pfad: str) -> list[dict]:
    with open(pfad, encoding="utf-8") as datei:
        return [json.loads(z) for z in datei]


def _starte(arbeiter: str, umgebung: dict, arten: tuple[str, ...]) -> list[subprocess.Popen]:
    return [
        subprocess.Popen(
            [sys.executable, arbeiter, kurz, "60"], env=umgebung, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for kurz in arten
    ]


def _faelle(ctx) -> list[str]:
    return [z["case_id"] for z in ctx.store.query("SELECT case_id FROM cases ORDER BY case_id")]


async def _created(ctx) -> dict[str, int]:
    zahl: dict[str, int] = {}
    for _id, felder in await ctx.redis.xrange(EVENTS):
        ereignis = json.loads(felder["data"])
        if ereignis["type"] == CASE_CREATED:
            zahl[ereignis["case_id"]] = zahl.get(ereignis["case_id"], 0) + 1
    return zahl


async def _stau(ctx, anzahl: int) -> None:
    await ctx.bus.ensure_group(agent_stream(STAU_AGENT), group_name(STAU_AGENT))
    for n in range(anzahl):
        await ctx.bus.send_task(
            Task(case_id=f"s-{n}", trace_id="t", playbook="pb", step="0:x", agent=STAU_AGENT)
        )


async def _stau_weg(ctx) -> None:
    await ctx.redis.delete(agent_stream(STAU_AGENT))


# =============================================================================================
# Takt: CASES_PER_HOUR in echten Stunden, Drift bei unruhigen Ticks
# =============================================================================================
@pytest.mark.parametrize(
    ("rate", "dauer_s"),
    [(30, 3600 * 6), (100, 3600 * 3), (999, 3600), (3600, 3600), (10800, 600), (18000, 600)],
)
async def test_takt_trifft_die_rate_bei_unruhigen_ticks(ctx, uhr, rate, dauer_s):
    """Ticks kommen im Betrieb nicht genau alle 0,5 s (Leseblock, Arbeit). Hier 0,5 bis 0,65 s, zufällig."""
    gen = _probe(ctx, rate)
    wurf = random.Random(rate)  # noqa: S311
    start = uhr.t
    while uhr.t - start < dauer_s:
        uhr.t += wurf.uniform(0.5, 0.65)
        await gen.tick()
    soll = (dauer_s - 2.0) * rate / 3 / 3600
    ist = len(gen.gebaut)
    assert abs(ist - soll) <= max(1.0, soll * 0.01), f"Rate {rate}/h: {ist} Fälle statt {soll:.1f}"
    abstaende = [b[1] - a[1] for a, b in zip(gen.gebaut, gen.gebaut[1:], strict=False)]
    if abstaende:
        mittel = sum(abstaende) / len(abstaende)
        assert mittel == pytest.approx(gen.interval_s(), rel=0.01)


@pytest.mark.parametrize("rate", [36000, 72000])
async def test_takt_sehr_hohe_rate_wird_erreicht_oder_gemeldet(ctx, uhr, rate):
    """Oberhalb von 3 × 7200/h ist das Intervall kürzer als der Tick (0,5 s). Dann muss die Basis die
    Rate trotzdem liefern oder sichtbar machen, dass sie gedeckelt ist."""
    gen = _probe(ctx, rate)
    start = uhr.t
    while uhr.t - start < 120:
        uhr.t += 0.5
        await gen.tick()
    soll = 118 * rate / 3 / 3600
    ist = len(gen.gebaut)
    gemeldet = "gedeckelt" in gen.detail or "Rate" in gen.detail
    assert ist >= soll * 0.95 or gemeldet, (
        f"Rate {rate}/h: {ist} statt {soll:.0f} Fälle in 2 min, ohne Hinweis"
    )


async def test_nach_langer_pause_kein_nachhol_schwall(ctx, uhr):
    gen = _probe(ctx, 3600)  # 3 s je Fall
    for _ in range(40):
        uhr.t += 0.5
        await gen.tick()
    vorher = len(gen.gebaut)
    uhr.t += 4 * 3600  # Prozess stand vier Stunden (Rechner im Ruhezustand)
    for _ in range(5):  # 2,5 s
        uhr.t += 0.5
        await gen.tick()
    assert len(gen.gebaut) == vorher + 1


async def test_nach_rueckstau_kein_nachhol_schwall_und_gleiche_nummer(ctx, uhr):
    gen = _probe(ctx, 3600, schwelle=3)
    uhr.t += 2.0
    await gen.tick()
    await _stau(ctx, 5)
    for _ in range(7200):  # eine Stunde Rückstau
        uhr.t += 0.5
        await gen.tick()
    assert [n for n, _ in gen.gebaut] == [1] and "Backpressure" in gen.detail
    await _stau_weg(ctx)
    start = uhr.t
    while uhr.t - start < 30:
        uhr.t += 0.5
        await gen.tick()
    nummern = [n for n, _ in gen.gebaut]
    assert nummern == list(range(1, len(nummern) + 1))
    assert len(nummern) - 1 <= 30 / 3 + 1, f"{len(nummern) - 1} Fälle in 30 s nach dem Rückstau (Soll 10)"
    assert len(nummern) - 1 >= 30 / 3 - 2, "nach dem Rückstau läuft die Einspeisung nicht wieder an"


async def test_nach_budget_stopp_kein_schwall_kein_gold_kein_zaehler(ctx, uhr):
    gen = _probe(ctx, 3600)
    gen.fehler = BudgetStopped("Tagesbudget erreicht")
    for _ in range(7200):
        uhr.t += 0.5
        await gen.tick()
    assert gen.gebaut == [] and _faelle(ctx) == []
    assert read_gold(ctx.settings.gold_path) == {} and await ctx.redis.get(counter_key(NAME)) is None
    assert "Modell nicht verfügbar" in gen.detail
    # Versuche sind gebremst: höchstens einer je Intervall (3 s), nicht einer je Tick.
    assert gen.versuche <= 3600 / 3 + 2, f"{gen.versuche} Versuche in einer Stunde Stopp"
    gen.fehler = None
    start = uhr.t
    while uhr.t - start < 30:
        uhr.t += 0.5
        await gen.tick()
    assert 8 <= len(gen.gebaut) <= 11
    assert [n for n, _ in gen.gebaut] == list(range(1, len(gen.gebaut) + 1))


async def test_echter_generator_bei_budget_stopp(ctx, uhr, monkeypatch):
    """Dasselbe mit einem echten Generator und der echten LLM-Schicht: Budget verbraucht."""
    for kurz in ("termin", "ueb", "abr"):
        gen = generator(ctx, kurz)
        await ctx.redis.set(ctx.limits.budget_key(), ctx.settings.daily_budget_usd * 2)
        assert await gen.generate_one() is None, kurz
        assert ctx.store.query("SELECT COUNT(*) AS n FROM cases")[0]["n"] == 0
        assert read_gold(ctx.settings.gold_path) == {}
        assert await ctx.redis.get(counter_key(gen.name)) is None
        await ctx.redis.delete(ctx.limits.budget_key())


async def test_redis_fehler_im_takt_hinterlaesst_nichts_halbes(ctx, uhr, monkeypatch):
    gen = _probe(ctx, 3600)
    echt = ctx.redis.get

    async def kaputt(*a, **k):
        raise ConnectionError("Redis weg")

    monkeypatch.setattr(ctx.redis, "get", kaputt)
    uhr.t += 2.0
    for _ in range(20):
        with pytest.raises(ConnectionError):
            await gen.tick()
        uhr.t += 5.0
    assert _faelle(ctx) == [] and read_gold(ctx.settings.gold_path) == {}
    monkeypatch.setattr(ctx.redis, "get", echt)
    await gen.tick()
    assert _faelle(ctx) == ["PRB-000001"]


async def test_beobachtung_dauerfehler_in_build_haelt_den_generator_ohne_meldung_an(ctx, uhr):
    """Nicht zugesagt, aber zu bewerten: Wirft `build` für eine Nummer dauerhaft (kein LLMUnavailable),
    versucht die Basis dieselbe Nummer alle 5 s für immer. Es gibt keinen Zähler für Fehlversuche und
    keine `ops.alert`-Meldung; sichtbar ist es nur im Statustext des Agenten (`tick-Fehler`)."""
    gen = _probe(ctx, 3600)
    gen.fehler = RuntimeError("Kein passender ICD-Code")
    uhr.t += 2.0
    fehlschlaege = 0
    for _ in range(720):  # eine Stunde
        try:
            await gen.tick()
        except RuntimeError:
            fehlschlaege += 1
        uhr.t += 5.0
    alerts = [json.loads(f["data"]) for _i, f in await ctx.redis.xrange(EVENTS)]
    assert fehlschlaege == 720 and _faelle(ctx) == []
    assert not [a for a in alerts if a["type"] == "ops.alert"]  # Beleg: keine Meldung


async def test_rueckstau_der_engine_bremst_die_einspeisung(ctx, uhr):
    """Jeder neue Fall ist zuerst ein `case.created` in `stream:events`, das die Engine lesen muss.
    Kommt die Engine nicht nach (langsam, hängt, wird neu gestartet), wächst genau dieser Rückstau.
    Die Einspeisung muss dann pausieren, sonst wird der Stau nur größer."""
    from src.core.engine import GROUP

    gen = _probe(ctx, 3600, schwelle=50)
    await ctx.bus.ensure_group(EVENTS, GROUP)
    for _ in range(400):  # 400 Fälle angelegt, die Engine hat keinen davon gelesen
        await gen.generate_one()
    assert await ctx.bus.backlog(EVENTS, GROUP) == 400
    vorher = len(_faelle(ctx))
    for _ in range(60):
        uhr.t += 0.5
        await gen.tick()
    assert len(_faelle(ctx)) == vorher, (
        f"{len(_faelle(ctx)) - vorher} weitere Fälle trotz 400 ungelesener Ereignisse der Engine "
        f"(max_backlog meldet {await ctx.max_backlog()}, Schwelle 50)"
    )


async def test_takt_laeuft_in_der_echten_hauptschleife(ctx):
    """Ohne gestellte Uhr: `Agent.run` ruft `tick` wirklich auf. 3 × 3600/h → 1 Fall je Sekunde je Generator,
    nach 2 s Anlauf. In rund 5,6 s echter Zeit also 3 bis 5 Fälle."""
    await schnell(ctx)
    ctx.settings = replace(ctx.settings, cases_per_hour=3 * 3600)
    gen = generator(ctx, "termin")
    lauf = asyncio.create_task(gen.run())
    await asyncio.sleep(5.6)
    gen.stop()
    await asyncio.wait_for(lauf, timeout=5)
    assert 3 <= len(_faelle(ctx)) <= 5, _faelle(ctx)
    assert sorted(read_gold(ctx.settings.gold_path)) == _faelle(ctx)


# =============================================================================================
# Determinismus und Neustart mit den echten Generatoren
# =============================================================================================
def _ohne_zeit(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k not in ("eingang_sim",)}


@pytest.mark.parametrize("kurz", ["termin", "ueb", "abr"])
async def test_neustart_mitten_im_lauf_ergibt_dieselbe_folge_wie_ein_lauf_am_stueck(
    kurz, settings, redis, tmp_path
):
    """Lauf A: 40 Fälle am Stück. Lauf B: Neustart (neue Instanz, neuer Store) nach 1, 7, 8, 23 Fällen.
    Gleicher Seed → gleiche Fälle, lückenlos, keine Dublette, je Fall eine Gold-Zeile."""
    ergebnisse = []
    for lauf, schnitte in (("a", []), ("b", [1, 7, 8, 23])):
        await redis.flushdb()
        s = replace(
            settings,
            db_path=str(tmp_path / f"{kurz}-{lauf}.db"),
            gold_path=str(tmp_path / f"{kurz}-{lauf}.jsonl"),
        )
        ctx = make_ctx(s, redis)
        await schnell(ctx)
        gen = generator(ctx, kurz)
        ids = []
        for n in range(40):
            if n in schnitte:
                ctx.store.close()
                ctx = make_ctx(s, redis)
                gen = generator(ctx, kurz)
            ids.append(await gen.generate_one())
        assert ids == [gen.case_id_for(n) for n in range(1, 41)]
        zeilen = _gold_zeilen(s.gold_path)
        assert [z["case_id"] for z in zeilen] == ids  # genau eine Zeile je Fall, in Reihenfolge
        assert await _created(ctx) == dict.fromkeys(ids, 1)
        ergebnisse.append(
            (
                [_ohne_zeit(ctx.store.get_case(c)["payload"]) for c in ids],
                [{k: v for k, v in z.items() if k != "created_sim"} for z in zeilen],
            )
        )
        ctx.store.close()
    assert ergebnisse[0][1] == ergebnisse[1][1], "Gold unterscheidet sich zwischen den Läufen"
    assert ergebnisse[0][0] == ergebnisse[1][0], "payload unterscheidet sich zwischen den Läufen"


async def test_zufall_haengt_nur_an_seed_name_und_nummer(ctx):
    a, b = generator(ctx, "termin"), generator(ctx, "abr")
    assert a.rng_for(7).random() == a.rng_for(7).random()
    assert a.rng_for(7).random() != a.rng_for(8).random()
    assert a.rng_for(7).random() != b.rng_for(7).random()
    assert a.rng_for(7).random() == random.Random(f"{basis.SEED}:gen-termin:7").random()  # noqa: S311


async def test_zaehlerverlust_bei_vorhandenen_faellen_kostet_keine_takte(ctx, uhr):
    """Geht nur der Zähler verloren (Redis-Volume neu, Datenbank bleibt), soll der Generator beim
    nächsten Fall weitermachen und nicht je vorhandenem Fall ein ganzes Intervall verbrauchen."""
    gen = _probe(ctx, 30)  # 360 s je Fall
    for _ in range(20):
        await gen.generate_one()
    assert len(_faelle(ctx)) == 20
    await ctx.redis.delete(counter_key(NAME))
    gen = _probe(ctx, 30)
    start = uhr.t
    while uhr.t - start < 3 * 360 + 5:  # Zeit für drei neue Fälle
        uhr.t += 0.5
        await gen.tick()
    neu = len(_faelle(ctx)) - 20
    assert neu >= 2, (
        f"in drei Intervallen nach Zählerverlust {neu} neue Fälle (Zähler steht bei {await ctx.redis.get(counter_key(NAME))})"
    )


# =============================================================================================
# Absturz und zwei Läufe gleichzeitig
# =============================================================================================
async def test_verwaister_fall_wird_von_der_engine_nachgeholt(net):
    """Absturz zwischen Speichern und `case.created`: Der Generator sendet nicht nach. Die Engine muss
    den Fall finden (sonst wäre er still verloren)."""
    ctx = net.ctx
    ctx.extras["orphan_grace_s"] = 0.2
    await schnell(ctx)
    gen = generator(ctx, "ueb")
    echt = ctx.bus.publish
    aus = {"an": True}

    async def verschluckt(event):
        if aus["an"] and event.type == CASE_CREATED:
            aus["an"] = False
            raise ConnectionError("Absturz vor dem Ereignis")
        return await echt(event)

    ctx.bus.publish = verschluckt
    try:
        with pytest.raises(ConnectionError):
            await gen.generate_one()
        assert await gen.generate_one() == "UEB-000001"  # Neustart: Fall ist da, Zähler wird nachgezogen
    finally:
        ctx.bus.publish = echt
    from tests.conftest import wait_for

    await wait_for(lambda: ctx.store.get_case_state("UEB-000001") is not None, max_s=8)
    assert list(read_gold(ctx.settings.gold_path)) == ["UEB-000001"]


async def test_zwei_laeufe_mit_getrennten_datenbankverbindungen(settings, redis):
    """Zwei Replikate desselben Generators (eigener Store je Prozess, dieselbe Datei, dasselbe Redis),
    hier im selben Prozess verschränkt: jede Nummer genau ein Fall, genau ein `case.created`."""
    a, b = make_ctx(settings, redis), make_ctx(settings, redis, store=Store(settings.db_path))
    await schnell(a)
    ga, gb = generator(a, "termin"), generator(b, "termin")
    for _ in range(30):
        await asyncio.gather(ga.generate_one(), gb.generate_one())
    faelle = _faelle(a)
    stand = int(await redis.get(counter_key("gen-termin")))
    assert faelle == [f"TRM-{n:06d}" for n in range(1, stand + 1)]
    assert await _created(a) == dict.fromkeys(faelle, 1)
    assert sorted(read_gold(settings.gold_path)) == faelle
    a.store.close()
    b.store.close()


@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="braucht echtes Redis (zwei Prozesse)")
async def test_zwei_prozesse_desselben_generators(settings, redis, tmp_path):
    """B12 meldet: Zwei Prozesse könnten beide `case.created` senden. Hier mit echten Prozessen."""
    arbeiter = os.path.join(os.path.dirname(__file__), "b13_arbeiter.py")
    umgebung = {
        **os.environ,
        "REDIS_URL": os.environ["TEST_REDIS_URL"],
        "DB_PATH": settings.db_path,
        "GOLD_PATH": settings.gold_path,
        "LLM_MODE": "mock",
        "PYTHONPATH": os.getcwd(),
    }
    await redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    Store(settings.db_path).close()
    prozesse = _starte(arbeiter, umgebung, ("termin", "termin", "termin", "abr", "abr"))
    ausgaben = [await asyncio.to_thread(p.communicate, None, 120) for p in prozesse]
    assert [p.returncode for p in prozesse] == [0] * 5, [a[1].decode()[-600:] for a in ausgaben]
    store = Store(settings.db_path)
    faelle = [z["case_id"] for z in store.query("SELECT case_id FROM cases ORDER BY case_id")]
    created: dict[str, int] = {}
    for _id, felder in await redis.xrange(EVENTS):
        ereignis = json.loads(felder["data"])
        if ereignis["type"] == CASE_CREATED:
            created[ereignis["case_id"]] = created.get(ereignis["case_id"], 0) + 1
    for name, prefix in (("gen-termin", "TRM"), ("gen-abrechnung", "ABR")):
        stand = int(await redis.get(counter_key(name)))
        eigene = [c for c in faelle if c.startswith(prefix)]
        assert eigene == [f"{prefix}-{n:06d}" for n in range(1, stand + 1)], f"{name}: Lücke oder Überhang"
        assert 60 <= stand <= 180
    doppelt = {c: n for c, n in created.items() if n != 1}
    assert not doppelt, f"case.created mehrfach: {dict(list(doppelt.items())[:5])} ({len(doppelt)} Fälle)"
    assert sorted(created) == faelle
    gold = read_gold(settings.gold_path)
    assert sorted(gold) == faelle
    for case_id in faelle:  # Gold passt zum gespeicherten Fall (gleiche Nummer → gleiches Soll)
        assert (
            gold[case_id]["type"]
            == store.query("SELECT type FROM cases WHERE case_id=?", (case_id,))[0]["type"]
        )
    store.close()


# =============================================================================================
# Gold-Datei
# =============================================================================================
def _schreibe(args) -> None:
    pfad, nummer, anzahl, laenge = args
    for n in range(anzahl):
        append_gold(pfad, {"case_id": f"P{nummer}-{n:05d}", "soll": {"text": "ä" * laenge}, "marker": []})


@pytest.mark.parametrize("laenge", [300, 5000, 70000])
def test_gold_drei_prozesse_haengen_gleichzeitig_an(tmp_path, laenge):
    """Drei echte Prozesse (wie drei Generatoren in getrennten Containern), auch Zeilen über 4 KiB und 64 KiB."""
    pfad = str(tmp_path / "gold.jsonl")
    anzahl = 400 if laenge < 60000 else 120
    with multiprocessing.get_context("fork").Pool(3) as pool:
        pool.map(_schreibe, [(pfad, k, anzahl, laenge) for k in range(3)])
    with open(pfad, encoding="utf-8") as datei:
        zeilen = datei.read().splitlines()
    assert len(zeilen) == 3 * anzahl
    geladen = [json.loads(z) for z in zeilen]
    assert len({z["case_id"] for z in geladen}) == 3 * anzahl
    assert all(z["soll"]["text"] == "ä" * laenge for z in geladen)


def test_gold_abgerissene_zeile_ohne_zeilenende_kostet_nicht_die_naechste_zeile(tmp_path):
    """Absturz mitten im Schreiben (Platte voll, Stromausfall): Die letzte Zeile endet ohne Zeilenende.
    Der Neustart wiederholt dieselbe Nummer und hängt ihre Gold-Zeile an. Diese Zeile muss lesbar sein,
    sonst hat der Fall kein Gold."""
    pfad = str(tmp_path / "gold.jsonl")
    append_gold(pfad, {"case_id": "TRM-000001", "soll": {"v": 1}})
    with open(pfad, "ab") as datei:
        datei.write(b'{"case_id": "TRM-000002", "soll": {"fachrichtung_co')  # abgerissen, kein \n
    append_gold(pfad, {"case_id": "TRM-000002", "soll": {"v": 2}})  # Wiederholung nach Neustart
    append_gold(pfad, {"case_id": "TRM-000003", "soll": {"v": 3}})
    gold = read_gold(pfad)
    assert sorted(gold) == ["TRM-000001", "TRM-000002", "TRM-000003"], f"Gold nur für {sorted(gold)}"


def test_gold_doppelte_zeile_letzte_gilt_und_fremdes_wird_uebersprungen(tmp_path):
    pfad = str(tmp_path / "gold.jsonl")
    append_gold(pfad, {"case_id": "A", "soll": {"v": 1}})
    with open(pfad, "a", encoding="utf-8") as datei:
        datei.write('\n[1, 2]\n"text"\n{"ohne": "kennung"}\nnull\n')
    append_gold(pfad, {"case_id": "A", "soll": {"v": 2}})
    assert read_gold(pfad) == {"A": {"case_id": "A", "soll": {"v": 2}}}


async def test_gold_schreibfehler_legt_keinen_fall_an(ctx, monkeypatch):
    gen = _probe(ctx, 30)

    def voll(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(basis, "append_gold", voll)
    with pytest.raises(OSError):
        await gen.generate_one()
    assert _faelle(ctx) == [] and await ctx.redis.get(counter_key(NAME)) is None


async def test_gold_soll_und_gespeicherter_fall_gehoeren_zusammen(ctx):
    """Je Generator 60 Fälle über den normalen Weg: Gold-Zeile, Fall und Zähler passen zueinander."""
    await schnell(ctx)
    for kurz in ("termin", "ueb", "abr"):
        gen = generator(ctx, kurz)
        ids = [await gen.generate_one() for _ in range(60)]
        gold = read_gold(ctx.settings.gold_path)
        for n, case_id in enumerate(ids, start=1):
            fall, zeile = ctx.store.get_case(case_id), gold[case_id]
            assert zeile["index"] == n and zeile["generator"] == gen.name and zeile["synthetisch"] is True
            assert zeile["type"] == fall["type"] == zeile["soll"]["falltyp"]
            assert fall["payload"]["synthetisch"] is True and fall["source"] == gen.name
        assert int(await ctx.redis.get(counter_key(gen.name))) == 60
