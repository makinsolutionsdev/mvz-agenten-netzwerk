"""Takt und Backpressure der Generator-Basis (`src/agents/fallstrom/basis.py`, Entscheidung E16).

Geprüft wird die Basis des Leads mit einem kleinen Probe-Generator. Die Zeit kommt aus einer
gestellten Uhr (`time.monotonic` der Basis ist ersetzt); kein Test wartet echte Zeit ab.

Die Tests `test_mangel_…` belegten drei Mängel der Basis (M1–M3, STAND.md Block T29). Der Lead hat
sie beim Zusammenführen in `basis.py` behoben; seitdem sind es gewöhnliche Tests.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace

import pytest

from src.agents.fallstrom import basis
from src.agents.fallstrom.basis import Entwurf, Generator, append_gold, counter_key, read_gold
from src.core.bus import EVENTS, agent_stream, group_name
from src.core.limits import RateLimited
from src.core.messages import CASE_CREATED, Task

NAME = "gen-termin"  # Registry-Name, unter dem der Probe-Generator läuft (Zähler `gen:gen-termin:count`)
STAU_AGENT = "intake-klassifizierer"


class Uhr:
    """Ersatz für das Modul `time` in der Basis: Die Zeit läuft nur, wenn der Test sie vorstellt."""

    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def monotonic(self) -> float:
        return self.t

    def vor(self, sekunden: float) -> None:
        self.t += sekunden


@pytest.fixture
def uhr(monkeypatch) -> Uhr:
    gestellt = Uhr()
    monkeypatch.setattr(basis, "time", gestellt)
    return gestellt


class ProbeGenerator(Generator):
    prefix = "TST"

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.gebaut: list[int] = []
        self.stoerung: list[Exception] = []  # wird je build-Aufruf einmal ausgelöst
        self.schranke: asyncio.Barrier | None = None  # hält build an, bis alle Beteiligten dort sind

    async def build(self, index, rng) -> Entwurf:
        await asyncio.sleep(0)  # gibt die Kontrolle ab wie ein echter Modellaufruf
        if self.schranke is not None:
            await self.schranke.wait()
        if self.stoerung:
            raise self.stoerung.pop(0)
        self.gebaut.append(index)
        return Entwurf(
            case_type="termin",
            payload={"synthetisch": True, "nummer": index, "wurf": rng.random()},
            soll={"falltyp": "termin", "nummer": index},
            marker=["ohne_besonderheit"],
        )


def _gen(ctx, rate: float, schwelle: int = 200) -> ProbeGenerator:
    ctx.settings = replace(ctx.settings, cases_per_hour=rate, backpressure_max_len=schwelle)
    return ProbeGenerator(ctx, ctx.registry.get(NAME))


async def _zaehler(ctx) -> int:
    return int(await ctx.redis.get(counter_key(NAME)) or 0)


def _faelle(ctx) -> list[str]:
    return [zeile["case_id"] for zeile in ctx.store.query("SELECT case_id FROM cases ORDER BY case_id")]


async def _erzeugt_ereignisse(ctx, case_id: str) -> int:
    treffer = 0
    for _msg_id, felder in await ctx.redis.xrange(EVENTS):
        ereignis = json.loads(felder["data"])
        treffer += ereignis["type"] == CASE_CREATED and ereignis["case_id"] == case_id
    return treffer


def _roh(pfad: str) -> str:
    with open(pfad, encoding="utf-8") as datei:
        return datei.read()


def _gold_zeilen(pfad: str) -> list[dict]:
    return [json.loads(zeile) for zeile in _roh(pfad).splitlines()]


async def _stau(ctx, anzahl: int) -> None:
    await ctx.bus.ensure_group(agent_stream(STAU_AGENT), group_name(STAU_AGENT))
    for nummer in range(anzahl):
        await ctx.bus.send_task(
            Task(case_id=f"stau-{nummer}", trace_id="t", playbook="pb", step="0:x", agent=STAU_AGENT)
        )


async def _stau_abbauen(ctx, anzahl: int) -> None:
    stream, gruppe = agent_stream(STAU_AGENT), group_name(STAU_AGENT)
    zeilen = await ctx.redis.xreadgroup(gruppe, "abbau-0", {stream: ">"}, count=anzahl)
    for _stream, nachrichten in zeilen:
        for msg_id, _felder in nachrichten:
            await ctx.bus.ack(stream, gruppe, msg_id, delete=True)


# -- CASES_PER_HOUR ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("rate", "intervall"),
    [(30, 360.0), (90, 120.0), (3, 3600.0), (3600, 3.0), (1.5, 7200.0), (0, 0.0), (-5, 0.0)],
)
def test_intervall_je_generator_ist_3600_durch_ein_drittel_der_rate(ctx, uhr, rate, intervall):
    assert basis.GENERATORS == 3
    assert _gen(ctx, rate).interval_s() == pytest.approx(intervall)


async def test_takt_eine_stunde_bei_30_je_stunde_ergibt_10_faelle_im_abstand_von_360s(ctx, uhr):
    gen = _gen(ctx, 30)
    start = uhr.t
    zeiten: list[float] = []
    for _ in range(7200):  # eine Stunde in Schritten des Tick-Abstands (0,5 s)
        uhr.vor(0.5)
        vorher = len(gen.gebaut)
        await gen.tick()
        if len(gen.gebaut) > vorher:
            zeiten.append(uhr.t - start)
    assert gen.gebaut == list(range(1, 11))  # 30 je Stunde, drei Generatoren → 10 für diesen
    assert zeiten[0] == pytest.approx(2.0)  # Anlaufverzögerung der Basis
    assert [b - a for a, b in zip(zeiten, zeiten[1:], strict=False)] == [pytest.approx(360.0)] * 9
    assert await _zaehler(ctx) == 10
    assert _faelle(ctx) == [f"TST-{n:06d}" for n in range(1, 11)]
    assert sorted(read_gold(ctx.settings.gold_path)) == _faelle(ctx)


async def test_hoehere_rate_ergibt_entsprechend_mehr_faelle(ctx, uhr):
    gen = _gen(ctx, 90)  # Intervall 120 s
    for _ in range(1200):  # zehn Minuten
        uhr.vor(0.5)
        await gen.tick()
    assert gen.gebaut == [1, 2, 3, 4, 5]  # bei 2, 122, 242, 362 und 482 s


async def test_vor_ablauf_des_intervalls_entsteht_kein_zweiter_fall(ctx, uhr):
    gen = _gen(ctx, 30)
    uhr.vor(2.0)
    await gen.tick()
    assert gen.gebaut == [1]
    uhr.vor(359.5)
    await gen.tick()
    assert gen.gebaut == [1]
    uhr.vor(0.5)
    await gen.tick()
    assert gen.gebaut == [1, 2]


@pytest.mark.parametrize("rate", [0, -1])
async def test_rate_null_erzeugt_nichts(ctx, uhr, rate):
    gen = _gen(ctx, rate)
    for _ in range(200):
        uhr.vor(3600.0)
        await gen.tick()
    assert gen.gebaut == [] and _faelle(ctx) == []
    assert await ctx.redis.get(counter_key(NAME)) is None
    assert read_gold(ctx.settings.gold_path) == {}


# -- Backpressure ------------------------------------------------------------------------------
@pytest.mark.parametrize(("rueckstau", "erwartet"), [(0, 1), (2, 1), (3, 0), (4, 0), (50, 0)])
async def test_backpressure_schwelle_knapp_darunter_und_genau_erreicht(ctx, uhr, rueckstau, erwartet):
    gen = _gen(ctx, 30, schwelle=3)
    await _stau(ctx, rueckstau)
    assert await ctx.max_backlog() == rueckstau
    uhr.vor(2.0)
    await gen.tick()
    assert len(_faelle(ctx)) == erwartet
    assert await _zaehler(ctx) == erwartet
    assert len(read_gold(ctx.settings.gold_path)) == erwartet
    assert ("Backpressure" in gen.detail) == (erwartet == 0)


async def test_backpressure_pausiert_und_nach_abbau_geht_es_mit_derselben_nummer_weiter(ctx, uhr):
    gen = _gen(ctx, 30, schwelle=3)
    uhr.vor(2.0)
    await gen.tick()
    assert _faelle(ctx) == ["TST-000001"]
    await _stau(ctx, 3)  # genau an der Schwelle
    for _ in range(4000):  # über 30 Minuten unter Rückstau: kein Fall, Zähler bleibt
        uhr.vor(0.5)
        await gen.tick()
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 1
    assert gen.gebaut == [1] and "Backpressure" in gen.detail

    await _stau_abbauen(ctx, 1)  # knapp unter der Schwelle
    assert await ctx.max_backlog() == 2
    uhr.vor(5.0)  # die Basis prüft unter Rückstau spätestens alle 5 s erneut
    await gen.tick()
    assert _faelle(ctx) == ["TST-000001", "TST-000002"] and await _zaehler(ctx) == 2
    uhr.vor(359.5)
    await gen.tick()
    assert await _zaehler(ctx) == 2  # danach gilt wieder das normale Intervall
    uhr.vor(0.5)
    await gen.tick()
    assert _faelle(ctx) == ["TST-000001", "TST-000002", "TST-000003"]


async def test_unbestaetigte_nachrichten_zaehlen_zum_rueckstau(ctx, uhr):
    gen = _gen(ctx, 30, schwelle=3)
    await _stau(ctx, 3)
    stream, gruppe = agent_stream(STAU_AGENT), group_name(STAU_AGENT)
    await ctx.redis.xreadgroup(gruppe, "haengt-0", {stream: ">"}, count=3)  # zugestellt, nie bestätigt
    uhr.vor(2.0)
    await gen.tick()
    assert _faelle(ctx) == [] and "Backpressure" in gen.detail


# -- Modell nicht verfügbar ----------------------------------------------------------------------
async def test_llm_unavailable_kein_fall_kein_gold_zaehler_bleibt_dann_nachholen(ctx, uhr):
    gen = _gen(ctx, 30)
    gen.stoerung = [RateLimited("Aufrufrate ausgeschöpft", retry_after=1.0)] * 3
    uhr.vor(2.0)
    for versuch in range(3):
        await gen.tick()
        assert _faelle(ctx) == [] and await ctx.redis.get(counter_key(NAME)) is None
        assert read_gold(ctx.settings.gold_path) == {}
        assert "Modell nicht verfügbar" in gen.detail
        uhr.vor(4.5)
        await gen.tick()  # vor Ablauf der 5 s kein neuer Versuch
        assert len(gen.stoerung) == 2 - versuch
        uhr.vor(0.5)
    await gen.tick()  # Störung vorbei: dieselbe Nummer wird nachgeholt
    assert gen.gebaut == [1] and _faelle(ctx) == ["TST-000001"]
    assert await _zaehler(ctx) == 1
    assert list(read_gold(ctx.settings.gold_path)) == ["TST-000001"]
    assert len(_gold_zeilen(ctx.settings.gold_path)) == 1


# -- Absturz mitten im Fall ----------------------------------------------------------------------
async def test_absturz_zwischen_gold_und_fallanlage_ergibt_genau_einen_fall(ctx, uhr, monkeypatch):
    gen = _gen(ctx, 30)
    echt = ctx.new_case
    aufrufe = []

    async def stirbt_einmal(*args, **kwargs):
        aufrufe.append(1)
        if len(aufrufe) == 1:
            raise RuntimeError("Absturz vor der Fallanlage")
        return await echt(*args, **kwargs)

    monkeypatch.setattr(ctx, "new_case", stirbt_einmal)
    with pytest.raises(RuntimeError):
        await gen.generate_one()
    assert _faelle(ctx) == [] and await _zaehler(ctx) == 0
    assert len(_gold_zeilen(ctx.settings.gold_path)) == 1  # Gold steht schon

    neu = ProbeGenerator(ctx, ctx.registry.get(NAME))  # Neustart
    assert await neu.generate_one() == "TST-000001"
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 1
    zeilen = _gold_zeilen(ctx.settings.gold_path)
    assert [zeile["case_id"] for zeile in zeilen] == ["TST-000001", "TST-000001"]  # doppelt erlaubt
    assert zeilen[0]["soll"] == zeilen[1]["soll"] and zeilen[0]["marker"] == zeilen[1]["marker"]
    gold = read_gold(ctx.settings.gold_path)
    assert list(gold) == ["TST-000001"] and gold["TST-000001"]["index"] == 1
    assert await _erzeugt_ereignisse(ctx, "TST-000001") == 1
    assert ctx.store.get_case("TST-000001")["payload"]["nummer"] == 1
    assert await neu.generate_one() == "TST-000002"


async def test_absturz_zwischen_fallanlage_und_zaehler_ergibt_genau_einen_fall(ctx, uhr, monkeypatch):
    gen = _gen(ctx, 30)
    echt = ctx.redis.eval  # der Zähler wird per Skript gesetzt (seit der Behebung von M3)
    aufrufe = []

    async def stirbt_einmal(*args, **kwargs):
        aufrufe.append(1)
        if len(aufrufe) == 1:
            raise RuntimeError("Absturz vor dem Zähler")
        return await echt(*args, **kwargs)

    monkeypatch.setattr(ctx.redis, "eval", stirbt_einmal)
    with pytest.raises(RuntimeError):
        await gen.generate_one()
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 0

    neu = ProbeGenerator(ctx, ctx.registry.get(NAME))  # Neustart
    assert await neu.generate_one() == "TST-000001"
    assert neu.gebaut == []  # der vorhandene Fall wird nicht noch einmal gebaut
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 1
    assert len(_gold_zeilen(ctx.settings.gold_path)) == 1
    assert list(read_gold(ctx.settings.gold_path)) == ["TST-000001"]
    assert await _erzeugt_ereignisse(ctx, "TST-000001") == 1
    assert await neu.generate_one() == "TST-000002"
    assert _faelle(ctx) == ["TST-000001", "TST-000002"] and await _zaehler(ctx) == 2


async def test_absturz_zwischen_speichern_und_ereignis_fall_bleibt_einmalig_und_nachholbar(
    ctx, uhr, monkeypatch
):
    """Stirbt der Generator in `new_case` nach dem Speichern, aber vor `case.created`, legt die Basis
    den Fall nicht doppelt an. Das Ereignis sendet sie nicht nach; der Fall bleibt ohne Zustand und
    ist damit für das Nachholen der Engine sichtbar (`cases_without_state`)."""
    gen = _gen(ctx, 30)
    echt = ctx.bus.publish
    aufrufe = []

    async def stirbt_einmal(event):
        aufrufe.append(1)
        if len(aufrufe) == 1:
            raise RuntimeError("Absturz vor dem Ereignis")
        return await echt(event)

    monkeypatch.setattr(ctx.bus, "publish", stirbt_einmal)
    with pytest.raises(RuntimeError):
        await gen.generate_one()
    assert await gen.generate_one() == "TST-000001"
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 1
    assert list(read_gold(ctx.settings.gold_path)) == ["TST-000001"]
    assert await _erzeugt_ereignisse(ctx, "TST-000001") == 0
    verwaist = ctx.store.cases_without_state(time.time() + 1)
    assert [fall["case_id"] for fall in verwaist] == ["TST-000001"]


# -- Gold ------------------------------------------------------------------------------------
async def test_gleichzeitiges_anhaengen_an_gold_ergibt_nur_vollstaendige_zeilen(tmp_path):
    pfad = str(tmp_path / "sub" / "gold.jsonl")
    schreiber, je_schreiber = 12, 60

    async def schreibe(nummer: int) -> None:
        for laufend in range(je_schreiber):
            zeile = {
                "case_id": f"G{nummer:02d}-{laufend:03d}",
                "soll": {"text": "ä" * (500 + 37 * nummer)},  # lange Zeilen, auch mit Umlauten
                "marker": ["ohne_besonderheit"],
            }
            await asyncio.to_thread(append_gold, pfad, zeile)

    await asyncio.gather(*(schreibe(nummer) for nummer in range(schreiber)))
    roh = _roh(pfad)
    assert roh.endswith("\n")
    zeilen = [json.loads(zeile) for zeile in roh.splitlines()]  # jede Zeile ist vollständiges JSON
    assert len(zeilen) == schreiber * je_schreiber
    assert len({zeile["case_id"] for zeile in zeilen}) == schreiber * je_schreiber
    for zeile in zeilen:
        nummer = int(zeile["case_id"][1:3])
        assert zeile["soll"]["text"] == "ä" * (500 + 37 * nummer)
    assert len(read_gold(pfad)) == schreiber * je_schreiber


def test_read_gold_ueberspringt_abgeschnittene_zeile_und_nimmt_die_letzte(tmp_path):
    pfad = str(tmp_path / "gold.jsonl")
    append_gold(pfad, {"case_id": "A", "soll": {"v": 1}})
    append_gold(pfad, {"case_id": "B", "soll": {"v": 1}})
    with open(pfad, "a", encoding="utf-8") as datei:
        datei.write('{"case_id": "C", "soll": {"v"\n')  # Absturz mitten in einer Zeile
    append_gold(pfad, {"case_id": "A", "soll": {"v": 2}})
    gold = read_gold(pfad)
    assert sorted(gold) == ["A", "B"] and gold["A"]["soll"] == {"v": 2}
    assert read_gold(str(tmp_path / "fehlt.jsonl")) == {}


# -- Mängel der Basis (Belege, erwartete Fehlschläge) -------------------------------------------------
# Beleg für einen Mangel der Basis (von B12 gefunden, vom Lead in basis.py behoben; war xfail).
async def test_mangel_fehler_in_build_bremst_den_naechsten_versuch(ctx, uhr):
    gen = _gen(ctx, 30)
    gen.stoerung = [ValueError("Modellausgabe unbrauchbar")] * 2
    uhr.vor(2.0)
    with pytest.raises(ValueError):
        await gen.tick()
    uhr.vor(0.5)  # nächster Tick der Hauptschleife
    await gen.tick()  # pausiert: kein zweiter Bauversuch (sonst käme hier der zweite ValueError)
    assert len(gen.stoerung) == 1 and gen.gebaut == []
    uhr.vor(4.0)
    await gen.tick()  # 4,5 s nach dem Fehlschlag: noch Pause
    assert len(gen.stoerung) == 1
    uhr.vor(0.5)  # 5 s nach dem Fehlschlag: nächster Versuch, scheitert erneut
    with pytest.raises(ValueError):
        await gen.tick()
    assert gen.stoerung == [] and _faelle(ctx) == [] and await _zaehler(ctx) == 0
    uhr.vor(5.0)
    await gen.tick()  # Störung vorbei: dieselbe Nummer entsteht, kein Gold aus den Fehlversuchen
    assert gen.gebaut == [1] and _faelle(ctx) == ["TST-000001"]
    assert len(_gold_zeilen(ctx.settings.gold_path)) == 1


# Beleg für einen Mangel der Basis (von B12 gefunden, vom Lead in basis.py behoben; war xfail).
async def test_mangel_takt_haelt_die_rate_auch_wenn_ticks_nicht_aufs_intervall_fallen(ctx, uhr):
    # Ohne laufende Engine zählen die ungelesenen `case.created` zum Rückstau (B13-2). Die Schwelle liegt
    # hier weit darüber: Sonst deckelte die Backpressure bei 200 und die Obergrenze unten prüfte nichts.
    gen = _gen(ctx, 3600, schwelle=100_000)  # Intervall 3 s für diesen Generator
    for _ in range(1500):  # zehn Minuten, Tick alle 0,4 s (3 s ist kein Vielfaches davon)
        uhr.vor(0.4)
        await gen.tick()
        assert "Backpressure" not in gen.detail
    # Soll: (600 s − 2 s Anlauf) / 3 s ≈ 199. Vor der Behebung waren es 187 (Verspätung lief auf).
    assert 198 <= len(gen.gebaut) <= 200


async def test_nach_langer_pause_wird_nicht_nachgeholt(ctx, uhr):
    """B13-12, Mutation B4: Steht die Schleife eine Stunde (Prozess angehalten, Rechner schläft), kommen
    die 1200 versäumten Fälle nicht als Schwall. Danach gilt wieder ein Fall je Intervall."""
    gen = _gen(ctx, 3600, schwelle=100_000)  # Intervall 3 s
    uhr.vor(2.0)
    await gen.tick()
    assert gen.gebaut == [1]
    uhr.vor(3600.0)  # eine Stunde ohne einen einzigen Tick
    zeiten = []
    for _ in range(60):  # 30 s, Tick alle 0,5 s
        vorher = len(gen.gebaut)
        await gen.tick()
        if len(gen.gebaut) > vorher:
            zeiten.append(uhr.t)
        uhr.vor(0.5)
    assert "Backpressure" not in gen.detail
    assert len(zeiten) == 10  # bei 0, 3, …, 27 s nach der Pause; mit Nachholen wären es 60
    assert [round(b - a, 6) for a, b in zip(zeiten, zeiten[1:], strict=False)] == [3.0] * 9


async def test_rueckstau_ungelesener_ereignisse_der_engine_pausiert_die_einspeisung(ctx, uhr):
    """Seit B13-2 zählt auch der Rückstau der Engine an `stream:events`. In Tests läuft keine Engine:
    Jeder erzeugte Fall bleibt als ungelesenes `case.created` liegen und zählt zur Schwelle."""
    gen = _gen(ctx, 3600, schwelle=5)
    for _ in range(200):  # 100 s, ohne Schwelle wären das über 30 Fälle
        uhr.vor(0.5)
        await gen.tick()
    assert gen.gebaut == [1, 2, 3, 4, 5] and "Backpressure" in gen.detail
    assert await ctx.max_backlog() == 5


# Beleg für einen Mangel der Basis (von B12 gefunden, vom Lead in basis.py behoben; war xfail).
async def test_mangel_zwei_gleichzeitige_laeufe_ueberspringen_keine_nummer(ctx, uhr):
    erster, zweiter = _gen(ctx, 30), _gen(ctx, 30)
    # Beide stehen gleichzeitig in build (wie zwei Replikate während eines Modellaufrufs); so ist
    # der Ablauf gegen fakeredis und gegen echtes Redis derselbe.
    erster.schranke = zweiter.schranke = asyncio.Barrier(2)
    await asyncio.wait_for(asyncio.gather(erster.generate_one(), zweiter.generate_one()), timeout=5)
    # Vor der Behebung: Zähler 2 bei einem Fall, `case.created` doppelt.
    assert _faelle(ctx) == ["TST-000001"] and await _zaehler(ctx) == 1
    assert await _erzeugt_ereignisse(ctx, "TST-000001") == 1
    assert list(read_gold(ctx.settings.gold_path)) == ["TST-000001"]
    erster.schranke = None
    assert await erster.generate_one() == "TST-000002"  # keine Nummer übersprungen
