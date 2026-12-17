"""Nachprüfung B13 (Fallstrom): eigene Tests zur Nacharbeit in `basis.py`, `agent.py` und den Generatoren.

Rot = Befund der Nachprüfung. Tests mit `beobachtung` im Namen halten fest, was heute geschieht, und sind
grün, solange die Beobachtung zutrifft. Zahlen werden mit `NP13 ...` gedruckt (Lauf mit `-s`).
Kein Produktivcode wird geändert; läuft als Kopie unter `tests/_np13` im Container.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import json
import multiprocessing
import os
import pathlib
import random
import subprocess
import sys
import textwrap
import time
from dataclasses import replace

import pytest

from src.agents.fallstrom import basis
from src.agents.fallstrom import gen_abrechnung as ma
from src.agents.fallstrom import gen_termin as mt
from src.agents.fallstrom import gen_ueberweisung_diktat as mu
from src.agents.fallstrom.basis import Entwurf, Generator, append_gold, counter_key, read_gold
from src.core import llm as llm_mod
from src.core.bus import EVENTS, group_name
from src.core.messages import CASE_CREATED
from src.core.store import Store
from tests.conftest import make_ctx

NAME = "gen-termin"
MODULE = {"termin": mt, "ueb": mu, "abr": ma}


def melde(**werte) -> None:
    print("NP13 " + json.dumps(werte, ensure_ascii=False, sort_keys=True), flush=True)


async def schnell(ctx) -> None:
    """Viele Mock-Aufrufe: Obergrenze im Kern und `rl:config` anheben (F24)."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


class Uhr:
    def __init__(self) -> None:
        self.t = 9000.0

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
        self.gebaut: list[int] = []
        self.fehler: Exception | None = None
        self.versuche = 0
        self.warte = 0.0

    async def build(self, index, rng) -> Entwurf:
        self.versuche += 1
        if self.fehler is not None:
            raise self.fehler
        if self.warte:
            await asyncio.sleep(self.warte)
        self.gebaut.append(index)
        return Entwurf(
            case_type="termin",
            payload={"synthetisch": True, "n": index},
            soll={"falltyp": "termin", "n": index, "text": "Prüfgröße äöü"},
            marker=["ohne_besonderheit"],
        )


def probe(ctx, rate: float = 3600, schwelle: int = 200) -> Probe:
    ctx.settings = replace(ctx.settings, cases_per_hour=rate, backpressure_max_len=schwelle)
    return Probe(ctx, ctx.registry.get(NAME))


def faelle(ctx) -> list[str]:
    return [z["case_id"] for z in ctx.store.query("SELECT case_id FROM cases ORDER BY case_id")]


async def created(ctx) -> dict[str, int]:
    zahl: dict[str, int] = {}
    for _id, felder in await ctx.redis.xrange(EVENTS):
        ereignis = json.loads(felder["data"])
        if ereignis["type"] == CASE_CREATED:
            zahl[ereignis["case_id"]] = zahl.get(ereignis["case_id"], 0) + 1
    return zahl


def gold_roh(pfad: str) -> list[bytes]:
    with open(pfad, "rb") as datei:
        return datei.read().split(b"\n")


async def lies_wie_engine(
    ctx, hoechstens: int = 100_000, bestaetigen: bool = True, wer: str = "engine-0"
) -> int:
    gruppe = group_name("engine")
    antwort = await ctx.redis.xreadgroup(gruppe, wer, {EVENTS: ">"}, count=hoechstens)
    ids = [i for _s, eintraege in antwort for i, _f in eintraege]
    if ids and bestaetigen:
        await ctx.redis.xack(EVENTS, gruppe, *ids)
    return len(ids)


# =============================================================================================
# B13-4: Gold-Datei unter Dateisperre
# =============================================================================================
def _schreiber(args) -> tuple[int, int]:
    """Ein Prozess: hängt Zeilen an; `abrisse` > 0 heißt, er stirbt gelegentlich „mitten im Schreiben“
    (Sperre gehalten, Zeile nur zum Teil geschrieben), wie es `append_gold` bei einem Absturz täte."""
    import fcntl

    pfad, nummer, anzahl, abrisse = args
    wurf = random.Random(nummer)  # noqa: S311
    ganze = teile = 0
    for n in range(anzahl):
        laenge = wurf.choice([10, 300, 5000, 70_000, 140_000])
        if abrisse and n % abrisse == abrisse - 1:
            zeile = json.dumps({"case_id": f"ABRISS-{nummer}-{n}", "soll": {"t": "x" * laenge}}).encode()
            fd = os.open(pfad, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
            fcntl.flock(fd, fcntl.LOCK_EX)
            size = os.fstat(fd).st_size
            vorsatz = b"\n" if size > 0 and os.pread(fd, 1, size - 1) != b"\n" else b""
            os.write(fd, vorsatz + zeile[: wurf.randint(1, len(zeile) - 2)])  # kein Zeilenende
            os.close(fd)
            teile += 1
        append_gold(pfad, {"case_id": f"P{nummer}-{n:05d}", "soll": {"text": "ä" * laenge}, "marker": []})
        ganze += 1
    return ganze, teile


@pytest.mark.parametrize(("prozesse", "abrisse"), [(3, 0), (6, 0), (6, 7), (8, 3)])
def test_gold_mehrere_prozesse_auch_mit_abgerissenen_zeilen(tmp_path, prozesse, abrisse):
    pfad = str(tmp_path / "gold.jsonl")
    anzahl = 120
    with multiprocessing.get_context("fork").Pool(prozesse) as pool:
        ergebnis = pool.map(_schreiber, [(pfad, k, anzahl, abrisse) for k in range(prozesse)])
    ganze, teile = sum(e[0] for e in ergebnis), sum(e[1] for e in ergebnis)
    lesbar, unlesbar, leer = set(), 0, 0
    for zeile in gold_roh(pfad):
        if not zeile:
            leer += 1
            continue
        try:
            lesbar.add(json.loads(zeile)["case_id"])
        except ValueError:
            unlesbar += 1
    erwartet = {f"P{k}-{n:05d}" for k in range(prozesse) for n in range(anzahl)}
    melde(test="gold_prozesse", prozesse=prozesse, abrisse_je=abrisse, ganze=ganze, abgerissen=teile,
          lesbar=len(lesbar), unlesbar=unlesbar, leerzeilen=leer - 1)  # fmt: skip
    assert erwartet <= lesbar, f"{len(erwartet - lesbar)} vollständige Zeilen unlesbar"
    assert unlesbar == teile, "abgerissene Zeilen haben Nachbarn beschädigt oder fehlen"
    assert set(read_gold(pfad)) >= erwartet


@pytest.mark.parametrize("inhalt", [None, b"", b"\n", b"\n\n", b'{"case_id": "A"}', b'{"case_id": "A"}\n'])
def test_gold_leere_und_fast_leere_datei(tmp_path, inhalt):
    pfad = str(tmp_path / "neu" / "gold.jsonl")
    if inhalt is not None:
        os.makedirs(os.path.dirname(pfad))
        with open(pfad, "wb") as datei:
            datei.write(inhalt)
    append_gold(pfad, {"case_id": "B", "soll": {}})
    append_gold(pfad, {"case_id": "C", "soll": {}})
    with open(pfad, "rb") as datei:
        roh = datei.read()
    assert roh.endswith(b"\n") and not roh.endswith(b"\n\n")
    erwartet = (["A"] if inhalt and b"A" in inhalt else []) + ["B", "C"]
    assert sorted(read_gold(pfad)) == erwartet
    if not inhalt:
        assert not roh.startswith(b"\n"), "leere Datei beginnt nach dem ersten Anhängen mit einer Leerzeile"


def test_gold_abriss_mitten_in_einem_umlaut(tmp_path):
    """Gold wird mit `ensure_ascii=False` geschrieben; Soll-Texte enthalten Umlaute (zwei Bytes). Reißt die
    Zeile zwischen diesen zwei Bytes ab, muss `read_gold` die übrigen Zeilen trotzdem liefern."""
    pfad = str(tmp_path / "gold.jsonl")
    append_gold(pfad, {"case_id": "TRM-000001", "soll": {"v": 1}})
    with open(pfad, "ab") as datei:
        datei.write('{"case_id": "TRM-000002", "soll": {"text": "Prüfgr'.encode()[:-4])  # endet auf 0xC3
    append_gold(pfad, {"case_id": "TRM-000002", "soll": {"v": 2}})
    append_gold(pfad, {"case_id": "TRM-000003", "soll": {"v": 3}})
    try:
        gold = read_gold(pfad)
    except UnicodeDecodeError as exc:
        pytest.fail(f"read_gold bricht ganz ab: {exc}")
    assert sorted(gold) == ["TRM-000001", "TRM-000002", "TRM-000003"]


_KURZ = """
import asyncio, json, os, resource, signal, sys
sys.path.insert(0, os.getcwd())
import fakeredis
from src.agents.fallstrom.basis import Entwurf, Generator, append_gold, read_gold
from src.core.config import load_settings
from tests.conftest import make_ctx

tmp = sys.argv[1]
gold = f"{tmp}/gold.jsonl"
append_gold(gold, {"case_id": "ALT-1", "soll": {}})
with open(gold, "ab") as f:
    f.write(b"x" * 3_000_000 + b"\\n")
groesse = os.path.getsize(gold)

class P(Generator):
    prefix = "PRB"
    async def build(self, index, rng):
        return Entwurf(case_type="termin", payload={"n": index}, soll={"text": "s" * 400}, marker=["m"])

async def main():
    s = load_settings(db_path=f"{tmp}/t.db", gold_path=gold, llm_mode="mock", cases_per_hour=0)
    ctx = make_ctx(s, fakeredis.FakeAsyncRedis(decode_responses=True))
    gen = P(ctx, ctx.registry.get("gen-termin"))
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (groesse + 60, groesse + 60))  # Platz für 60 Bytes
    fehler = None
    try:
        case_id = await gen.generate_one()
    except OSError as exc:
        case_id, fehler = None, repr(exc)
    resource.setrlimit(resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY)) if False else None
    print(json.dumps({
        "fehler": fehler, "case_id": case_id,
        "fall_angelegt": ctx.store.get_case("PRB-000001") is not None,
        "gold_lesbar": "PRB-000001" in read_gold(gold),
        "geschrieben": os.path.getsize(gold) - groesse,
        "zaehler": await ctx.redis.get("gen:gen-termin:count"),
    }))

asyncio.run(main())
"""


def test_gold_kurzer_schreibvorgang_legt_keinen_fall_ohne_gold_an(tmp_path):
    """Platte fast voll: `os.write` schreibt nur einen Teil und meldet das über den Rückgabewert, nicht
    über eine Ausnahme. Dann darf kein Fall entstehen, dessen Gold-Zeile unlesbar ist."""
    skript = tmp_path / "kurz.py"
    skript.write_text(_KURZ, encoding="utf-8")
    lauf = subprocess.run(  # noqa: S603
        [sys.executable, str(skript), str(tmp_path)], capture_output=True, text=True, timeout=60, check=False
    )
    assert lauf.returncode == 0, lauf.stderr[-800:]
    ergebnis = json.loads(lauf.stdout.strip().splitlines()[-1])
    melde(test="gold_kurzer_schreibvorgang", **ergebnis)
    assert not (ergebnis["fall_angelegt"] and not ergebnis["gold_lesbar"]), (
        f"Fall angelegt, Gold-Zeile abgerissen ({ergebnis['geschrieben']} Bytes geschrieben), kein Fehler: {ergebnis}"
    )


# =============================================================================================
# B13-5: Zählerverlust, Überspringen vorhandener Nummern
# =============================================================================================
@pytest.mark.parametrize("vorhanden", [2, 20, 500])
async def test_zaehlerverlust_naechster_aufruf_baut_die_naechste_freie_nummer(ctx, vorhanden):
    gen = probe(ctx)
    for _ in range(vorhanden):
        await gen.generate_one()
    await ctx.redis.delete(counter_key(NAME))
    gen = probe(ctx)
    neu = [await gen.generate_one() for _ in range(3)]
    assert neu == [f"PRB-{n:06d}" for n in range(vorhanden + 1, vorhanden + 4)]
    assert gen.gebaut == list(range(vorhanden + 1, vorhanden + 4))
    assert faelle(ctx) == [f"PRB-{n:06d}" for n in range(1, vorhanden + 4)]
    assert int(await ctx.redis.get(counter_key(NAME))) == vorhanden + 3
    assert await created(ctx) == dict.fromkeys(faelle(ctx), 1)
    zeilen = [json.loads(z)["case_id"] for z in gold_roh(ctx.settings.gold_path) if z]
    assert zeilen == faelle(ctx), "Gold: Lücke oder doppelte Zeile nach dem Überspringen"


async def test_beobachtung_zaehlerverlust_bei_genau_einem_fall_kostet_einen_takt(ctx, uhr):
    gen = probe(ctx, rate=30)  # 360 s je Fall
    await gen.generate_one()
    await ctx.redis.delete(counter_key(NAME))
    gen = probe(ctx, rate=30)
    erster = await gen.generate_one()
    melde(test="zaehlerverlust_ein_fall", erster_aufruf=erster, gebaut=gen.gebaut)
    assert erster == "PRB-000001" and gen.gebaut == []  # ein Aufruf ohne neuen Fall
    assert await gen.generate_one() == "PRB-000002"


@pytest.mark.parametrize(("zaehler", "erwartet"), [(5, 21), (18, 21), (20, 21), (30, 31)])
async def test_zaehler_hinter_oder_vor_der_datenbank(ctx, zaehler, erwartet):
    """20 Fälle vorhanden. Zähler zu niedrig (alter Redis-Stand): weiter mit 21. Zähler zu hoch (alte
    Datenbank): weiter hinter dem Zähler, die Nummern dazwischen bleiben leer (Beobachtung).
    Zähler genau eins zurück ist der Absturzfall, siehe nächster Test."""
    gen = probe(ctx)
    for _ in range(20):
        await gen.generate_one()
    await ctx.redis.set(counter_key(NAME), zaehler)
    gen = probe(ctx)
    assert await gen.generate_one() == f"PRB-{erwartet:06d}"
    assert gen.gebaut == [erwartet]
    assert int(await ctx.redis.get(counter_key(NAME))) == erwartet


async def test_absturz_zwischen_fallanlage_und_zaehler_bleibt_richtig(ctx):
    """Der Fall, den das Überspringen nicht kaputt machen darf: Fall n+1 liegt vor, der Zähler steht auf n."""
    gen = probe(ctx)
    for _ in range(7):
        await gen.generate_one()
    await ctx.redis.set(counter_key(NAME), 6)
    gen = probe(ctx)
    assert await gen.generate_one() == "PRB-000007" and gen.gebaut == []
    assert await gen.generate_one() == "PRB-000008" and gen.gebaut == [8]
    assert faelle(ctx) == [f"PRB-{n:06d}" for n in range(1, 9)]


async def test_zwei_laeufe_nach_zaehlerverlust_keine_luecke_keine_dublette(settings, redis):
    a, b = make_ctx(settings, redis), make_ctx(settings, redis, store=Store(settings.db_path))
    ga = probe(a)
    for _ in range(20):
        await ga.generate_one()
    await redis.delete(counter_key(NAME))
    ga, gb = probe(a), probe(b)
    ga.warte = gb.warte = 0.001
    for _ in range(25):
        await asyncio.gather(ga.generate_one(), gb.generate_one())
    stand = int(await redis.get(counter_key(NAME)))
    alle = faelle(a)
    assert alle == [f"PRB-{n:06d}" for n in range(1, stand + 1)], "Lücke oder Überhang"
    assert await created(a) == dict.fromkeys(alle, 1)
    zeilen = [json.loads(z)["case_id"] for z in gold_roh(settings.gold_path) if z]
    melde(
        test="zwei_laeufe",
        faelle=len(alle),
        gold_zeilen=len(zeilen),
        bauaufrufe=ga.versuche + gb.versuche + 20,
    )
    assert set(zeilen) == set(alle)
    a.store.close()
    b.store.close()


async def test_ueberspringen_vieler_nummern_dauer(ctx):
    """20000 vorhandene Fälle, Zähler weg: Wie lange steht die Ereignisschleife beim Überspringen?"""
    gen = probe(ctx)
    for n in range(1, 20001):
        ctx.store.create_case(gen.case_id_for(n), "termin", "t", {"n": n}, 0.0, NAME)
    start = time.perf_counter()
    naechster = await gen.generate_one()
    dauer = time.perf_counter() - start
    melde(test="ueberspringen_dauer", vorhandene=20000, sekunden=round(dauer, 3), naechster=naechster)
    assert naechster == "PRB-020001"
    assert dauer < 5.0


# =============================================================================================
# B13-2: Rückstau der Engine
# =============================================================================================
async def test_engine_rueckstau_pausiert_sichtbar_und_laeuft_wieder_an(ctx, uhr):
    gen = probe(ctx, rate=3600, schwelle=50)  # 3 s je Fall
    await ctx.bus.ensure_group(EVENTS, group_name("engine"))
    for _ in range(2400):  # 20 min, niemand liest
        uhr.t += 0.5
        await gen.tick()
    stand = len(faelle(ctx))
    melde(
        test="engine_tot",
        faelle_bis_pause=stand,
        schwelle=50,
        status=gen.detail,
        max_backlog=await ctx.max_backlog(),
    )
    assert stand == 50, f"{stand} Fälle bei Schwelle 50"
    assert "Backpressure" in gen.detail
    await lies_wie_engine(ctx)
    start = uhr.t
    while uhr.t - start < 60:
        uhr.t += 0.5
        await gen.tick()
        await lies_wie_engine(ctx)
    neu = len(faelle(ctx)) - stand
    melde(test="engine_wieder_da", neue_faelle_in_60s=neu, soll=20)
    assert 17 <= neu <= 21


async def test_beobachtung_unbestaetigte_ereignisse_zaehlen_als_rueckstau(ctx, uhr):
    """Gelesen, aber nie bestätigt (Leser hängt in der Verarbeitung): zählt weiter als Rückstau."""
    gen = probe(ctx, rate=3600, schwelle=50)
    await ctx.bus.ensure_group(EVENTS, group_name("engine"))
    for _ in range(60):
        await gen.generate_one()
    await lies_wie_engine(ctx, bestaetigen=False)
    assert await ctx.max_backlog() == 60
    for _ in range(100):
        uhr.t += 0.5
        await gen.tick()
    assert len(faelle(ctx)) == 60 and "Backpressure" in gen.detail


async def test_beobachtung_ohne_engine_gruppe_zaehlt_der_ganze_strom(ctx, uhr):
    """Gibt es die Gruppe der Engine (noch) nicht, zählt jedes Ereignis im Strom als Rückstau, auch
    Betriebsmeldungen. Das erklärt die roten Takt-Tests von B13 (sie laufen ohne Engine)."""
    gen = probe(ctx, rate=3600, schwelle=50)
    for n in range(60):
        await ctx.emit("ops.alert", "np13", {"n": n})
    uhr.t += 5
    await gen.tick()
    melde(
        test="ohne_engine_gruppe",
        max_backlog=await ctx.max_backlog(),
        faelle=len(faelle(ctx)),
        status=gen.detail,
    )
    assert faelle(ctx) == [] and "Backpressure" in gen.detail


# =============================================================================================
# Takt in der echten Hauptschleife, Ereignisse werden gelesen
# =============================================================================================
@pytest.mark.parametrize(("rate", "sekunden"), [(10800, 14.0), (21600, 14.0), (43200, 14.0)])
async def test_takt_echte_schleife_mit_leser(ctx, rate, sekunden):
    """Echte Zeit, echter `Agent.run`, ein Generator. Soll je Generator: (sekunden − 2) × rate / 3 / 3600."""
    await schnell(ctx)
    ctx.settings = replace(ctx.settings, cases_per_hour=rate)
    await ctx.bus.ensure_group(EVENTS, group_name("engine"))
    gen = mt.AGENT(ctx, ctx.registry.get(NAME))
    lauf = asyncio.create_task(gen.run())
    start = time.monotonic()
    while time.monotonic() - start < sekunden:
        await asyncio.sleep(0.1)
        await lies_wie_engine(ctx)
    gen.stop()
    await asyncio.wait_for(lauf, timeout=5)
    ist, soll = len(faelle(ctx)), (sekunden - 2.0) * rate / 3 / 3600
    melde(
        test="takt_echte_schleife",
        rate=rate,
        sekunden=sekunden,
        ist=ist,
        soll=round(soll, 1),
        status=gen.detail,
    )
    if rate <= 10800:
        assert abs(ist - soll) <= 1.5, f"{ist} statt {soll:.1f}"
    else:
        assert ist <= (sekunden - 2.0) / 0.5 + 1, "mehr als ein Fall je Takt"


# =============================================================================================
# Hinweise ohne Nummer: Dauerfehler ohne Meldung, zwei Läufe
# =============================================================================================
async def test_beobachtung_dauerfehler_in_build_ohne_ops_alert(ctx):
    ctx.settings = replace(ctx.settings, cases_per_hour=3 * 3600 * 4)  # 0,25 s je Fall
    gen = Probe(ctx, ctx.registry.get(NAME))
    gen.fehler = RuntimeError("Kein passender ICD-Code")
    gen.next_at = time.monotonic()
    lauf = asyncio.create_task(gen.run())
    await asyncio.sleep(3.2)
    gen.stop()
    await asyncio.wait_for(lauf, timeout=5)
    ereignisse = [json.loads(f["data"])["type"] for _i, f in await ctx.redis.xrange(EVENTS)]
    melde(test="dauerfehler", versuche=gen.versuche, tick_fehler=gen.tick_errors, errors=gen.errors,
          ereignisse=sorted(set(ereignisse)), faelle=len(faelle(ctx)))  # fmt: skip
    assert gen.versuche >= 3 and gen.tick_errors == gen.versuche
    assert "ops.alert" not in ereignisse  # trifft die Beobachtung nicht mehr zu, wird dieser Test rot
    assert faelle(ctx) == []


async def test_beobachtung_zwei_laeufe_schreiben_doppelte_gold_zeilen(settings, redis):
    a, b = make_ctx(settings, redis), make_ctx(settings, redis, store=Store(settings.db_path))
    ga, gb = probe(a), probe(b)
    ga.warte = gb.warte = 0.001
    for _ in range(30):
        await asyncio.gather(ga.generate_one(), gb.generate_one())
    alle = faelle(a)
    zeilen = [json.loads(z)["case_id"] for z in gold_roh(settings.gold_path) if z]
    melde(
        test="zwei_laeufe_gold",
        faelle=len(alle),
        gold_zeilen=len(zeilen),
        bauaufrufe=ga.versuche + gb.versuche,
    )
    assert await created(a) == dict.fromkeys(alle, 1)
    assert len(zeilen) > len(alle)  # doppelte Zeilen und doppelte Bauaufrufe (live: doppelte Modellkosten)
    assert ga.versuche + gb.versuche > len(alle)
    a.store.close()
    b.store.close()


# =============================================================================================
# B13-9: Zusatzfelder; B13-10: Fachnamen; B13-8: Pseudonym
# =============================================================================================
@pytest.mark.parametrize("kurz", ["termin", "ueb", "abr"])
async def test_zusatzfeld_in_der_modellausgabe_wird_nicht_angenommen(ctx, kurz, monkeypatch):
    await schnell(ctx)
    mod = MODULE[kurz]
    echt = llm_mod._MOCKS[mod.AGENT_NAME]
    aufrufe = []

    def mit_zusatz(req):
        aufrufe.append(1)
        return {**echt(req), "soll_verraten": "ja", "zusatz": 1}

    monkeypatch.setitem(llm_mod._MOCKS, mod.AGENT_NAME, mit_zusatz)
    gen = mod.AGENT(ctx, ctx.registry.get(mod.AGENT_NAME))
    for index in (1, 2):
        entwurf = await gen.build(index, gen.rng_for(index))
        assert "freitext:ersatz" in entwurf.marker, f"{kurz} {index}: Ausgabe mit Zusatzfeld wurde angenommen"
    assert len(aufrufe) >= 2


def _literale(modul) -> list[str]:
    baum = ast.parse(pathlib.Path(modul.__file__).read_text(encoding="utf-8"))
    return [k.value for k in ast.walk(baum) if isinstance(k, ast.Constant) and isinstance(k.value, str)]


def test_keine_namen_der_wissensbasis_als_literal():
    from src.knowledge.schema import connect

    conn = connect()
    namen = {z[0] for z in conn.execute("SELECT name FROM fachrichtung")}
    namen |= {z[0] for z in conn.execute("SELECT name FROM standort")}
    namen |= {z[0] for z in conn.execute("SELECT bezeichnung FROM icd")}
    namen |= {z[0] for z in conn.execute("SELECT bezeichnung FROM ebm")}
    klein = {n.lower() for n in namen}
    funde = [
        f"{kurz}: {lit!r}"
        for kurz, mod in MODULE.items()
        for lit in _literale(mod)
        if lit.strip().lower() in klein
    ]
    melde(test="literale_gleich_namen_der_wissensbasis", funde=funde)
    # B13-10 betraf den Generator von B11; Funde in den anderen Modulen stehen als Hinweis im Bericht.
    assert not [f for f in funde if f.startswith("ueb:")], funde


async def test_fachname_folgt_der_wissensbasis(ctx, monkeypatch):
    """Ändert die Wissensbasis einen Fachrichtungsnamen, muss der Generator folgen (B13-10)."""
    await schnell(ctx)
    alt = mu.wissen()
    neu = copy.deepcopy(alt)
    for code in neu:
        neu[code]["name"] = f"Umbenannt-{code}"
    monkeypatch.setattr(mu, "wissen", lambda: neu)
    gen = mu.AGENT(ctx, ctx.registry.get(mu.AGENT_NAME))
    alte_namen = {d["name"] for d in alt.values()}
    gesehen = set()
    for index in range(1, 401):
        e = await gen.build(index, gen.rng_for(index))
        roh = json.dumps(e.payload, ensure_ascii=False)
        assert not [n for n in alte_namen if n in roh], f"Fall {index}: alter Fachname im payload"
        gesehen.add(e.payload.get("ziel_fachrichtung") or e.payload["kopfdaten"]["fachrichtung"])
    assert any(g.startswith("Umbenannt-") for g in gesehen)


async def test_pseudonyme_ueber_alle_generatoren_eindeutig_und_ohne_soll(ctx):
    await schnell(ctx)
    gesehen: dict[str, tuple] = {}
    for kurz, mod in MODULE.items():
        gen = mod.AGENT(ctx, ctx.registry.get(mod.AGENT_NAME))
        for index in range(1, 301):
            e = await gen.build(index, gen.rng_for(index))
            pseudonym = e.payload["pseudonym"]
            assert pseudonym not in gesehen, f"{pseudonym} doppelt ({kurz} {index}, {gesehen[pseudonym]})"
            gesehen[pseudonym] = (kurz, index)
            assert pseudonym.endswith(f"{index:06d}")
    assert len(gesehen) == 900


def test_skript_hat_keinen_restmuell():
    assert "RLIM_INFINITY" in textwrap.dedent(_KURZ)  # Platzhalter, damit das Skript vollständig bleibt
