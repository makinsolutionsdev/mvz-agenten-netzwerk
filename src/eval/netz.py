"""Das Netz im eigenen Prozess der Eval: Engine plus ein Supervisor je Gruppe, eigener Speicher.

Jeder Lauf bekommt eine neue SQLite-Datei, eine neue Gold-Datei und ein leeres Redis (fakeredis; mit
`EVAL_REDIS_URL` ein echtes Redis, dessen Datenbank leer sein muss). Ein laufendes Netz wird nicht berührt:
Weder `REDIS_URL` noch `DB_PATH` noch `GOLD_PATH` der Umgebung werden verwendet.

Abweichungen vom Betrieb, alle im Bericht genannt (`EINSTELLUNGEN`):
- Die simulierte Uhr steht und wird nur von Hand gestellt (`uhr_vor`). Fall Nummer n hat so in jedem Lauf
  denselben Inhalt, und die Wartezeit einer Überweisung auf den Befund wird übersprungen statt abgewartet.
- Im Mock ist die Aufrufrate angehoben und der Takt des Reglers `rate-limiter` ausgesetzt (er stellte die
  Rate sonst auf die Betriebsgrenze von 5 Aufrufen je Sekunde zurück); das Tagesbudget ist hoch angesetzt,
  weil der Mock kein Geld kostet und ein Stopp den Lauf nur verlängerte. Im Live-Modus gilt beides nicht.
- Kein Generator speist selbst ein (`cases_per_hour = 0`): Die Eval baut die Fälle über `build(index, rng)`
  der Generatoren, schreibt das Gold und legt die Fälle an.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

from src.agents.fallstrom.basis import Entwurf, append_gold
from src.core.agent import Context
from src.core.bus import DELAYED, Bus
from src.core.clock import SimClock
from src.core.config import Settings, load_settings
from src.core.engine import Engine
from src.core.limits import Limits
from src.core.llm import LLM
from src.core.messages import Task
from src.core.playbook import load_playbooks
from src.core.registry import GROUPS, load_registry, resolve_class
from src.core.runner import Supervisor
from src.core.store import Store
from src.eval.akten import ENDZUSTAENDE

TAG_S = 86400.0
WARTE_AGENT = "ueb-befund-ruecklauf"  # wartet mit Defer auf simulierte Tage
GENERATOREN = {
    "termin": "gen-termin",
    "ueberweisung": "gen-ueberweisung-diktat",
    "arztbrief": "gen-ueberweisung-diktat",
    "abrechnung": "gen-abrechnung",
}
FALLTYPEN = ("termin", "ueberweisung", "arztbrief", "abrechnung")

MOCK_RATE = 1000.0
MOCK_BUDGET_USD = 1000.0
# Sprünge der simulierten Uhr in Tagen: erst hinter den spätesten simulierten Befund (höchstens 10 Tage),
# dann hinter die Frist von 14 Tagen aus dem Playbook, danach bei Bedarf wochenweise weiter.
UHR_SPRUENGE_TAGE = (11.0, 4.0, 7.0, 7.0, 7.0)


class ZaehlBus(Bus):
    """Bus, der die gesendeten Schritt-Aufträge zählt (Nenner der Dead-Letter-Quote)."""

    def __init__(self, redis) -> None:
        super().__init__(redis)
        self.gesendet = 0

    async def send_task(self, task: Task) -> str:
        self.gesendet += 1
        return await super().send_task(task)


class StehendeUhr(SimClock):
    """Simulierte Uhr, die nur läuft, wenn die Eval sie stellt."""

    def __init__(self) -> None:
        super().__init__(factor=1.0, real_anchor=0.0, time_fn=lambda: 0.0)

    def vor(self, tage: float) -> None:
        self.sim_anchor += tage * TAG_S


@dataclass
class Fall:
    """Ein Eval-Fall: Entwurf des Generators mit Kennung."""

    case_id: str
    generator: str
    index: int
    entwurf: Entwurf


@dataclass
class EvalNetz:
    ctx: Context
    engine: Engine
    supervisors: dict[str, Supervisor]
    bus: ZaehlBus
    uhr: StehendeUhr
    live: bool
    tasks: list[asyncio.Task] = field(default_factory=list)
    spruenge: list[float] = field(default_factory=list)

    async def start(self, max_s: float = 60.0) -> None:
        self.tasks = [asyncio.create_task(self.engine.run(), name="eval-engine")]
        self.tasks += [asyncio.create_task(s.run(), name=f"eval-{g}") for g, s in self.supervisors.items()]
        soll = sum(spec.replicas for spec in self.ctx.registry.agents)
        ende = time.monotonic() + max_s
        while sum(len(s.tasks) for s in self.supervisors.values()) < soll:
            if time.monotonic() > ende:
                raise RuntimeError("Netz der Eval startet nicht: nicht alle Agenten laufen")
            await asyncio.sleep(0.02)

    async def stop(self) -> None:
        self.engine.stop()
        for supervisor in self.supervisors.values():
            supervisor.stop()
        if not self.tasks:  # nie gestartet (z. B. Fehler beim Aufbau)
            return
        _done, pending = await asyncio.wait(self.tasks, timeout=15)
        for task in pending:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def stubs(self) -> list[str]:
        """Agenten, die in diesem Netz als Platzhalter laufen."""
        return sorted(
            {
                name
                for s in self.supervisors.values()
                for (name, _r), agent in s.agents.items()
                if agent.is_stub
            }
        )

    def neustarts(self) -> dict[str, int]:
        """Neustarts je Agent, gelesen aus den laufenden Instanzen (derselbe Zähler wie in `agent_status`)."""
        zahlen: dict[str, int] = {}
        for supervisor in self.supervisors.values():
            for (name, _replica), agent in supervisor.agents.items():
                zahlen[name] = zahlen.get(name, 0) + int(agent.restarts)
        return zahlen

    # -- Fälle -------------------------------------------------------------------------------
    async def baue_faelle(self, je_typ: int) -> list[Fall]:
        """Baut je Falltyp `je_typ` Fälle über `build(index, rng)` der Generatoren. Der Generator für
        Überweisung und Diktat wechselt je Nummer; für je `je_typ` Fälle beider Typen läuft er bis 2 × je_typ."""
        faelle: list[Fall] = []
        for name, anzahl in (
            ("gen-termin", je_typ),
            ("gen-ueberweisung-diktat", 2 * je_typ),
            ("gen-abrechnung", je_typ),
        ):
            spec = self.ctx.registry.get(name)
            cls, _stub = resolve_class(spec)
            gen = cls(self.ctx, spec)
            for index in range(1, anzahl + 1):
                entwurf = await gen.build(index, gen.rng_for(index))
                faelle.append(Fall(gen.case_id_for(index), name, index, entwurf))
        return faelle

    async def lege_an(self, fall: Fall) -> None:
        """Wie die Basis der Generatoren: erst das Gold, dann der Fall."""
        append_gold(
            self.ctx.settings.gold_path,
            {
                "case_id": fall.case_id,
                "type": fall.entwurf.case_type,
                "generator": fall.generator,
                "index": fall.index,
                "synthetisch": True,
                "soll": fall.entwurf.soll,
                "marker": fall.entwurf.marker,
                "created_sim": self.ctx.clock.iso(),
            },
        )
        await self.ctx.new_case(
            fall.entwurf.case_type, fall.entwurf.payload, source=fall.generator, case_id=fall.case_id
        )

    async def _zurueckgestellt(self) -> set[str]:
        faelle = set()
        for raw in await self.ctx.redis.zrange(DELAYED, 0, -1):
            with contextlib.suppress(ValueError, KeyError, TypeError):
                faelle.add(json.loads(raw)["task"]["case_id"])
        return faelle

    async def ruhelage(self, case_ids: list[str]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """(ruhende Fälle mit Zustand, noch laufende Fälle). Ruhend ist ein Fall in einem Endzustand oder
        einer, dessen Auftrag bei `ueb-befund-ruecklauf` auf die simulierte Uhr zurückgestellt ist."""
        wartend = await self._zurueckgestellt()
        ruhend: dict[str, dict[str, Any]] = {}
        offen: list[str] = []
        for case_id in case_ids:
            state = self.ctx.store.get_case_state(case_id)
            if state is not None and (
                state["status"] in ENDZUSTAENDE
                or (state["status"] == "laeuft" and state["agent"] == WARTE_AGENT and case_id in wartend)
            ):
                ruhend[case_id] = state
            else:
                offen.append(case_id)
        return ruhend, offen

    async def lauf(self, faelle: list[Fall], parallel: int, max_s: float) -> dict[str, Any]:
        """Legt die Fälle an (höchstens `parallel` gleichzeitig unterwegs), wartet auf die Ruhelage, stellt
        die Uhr vor, bis jeder Fall in einem Endzustand ist oder `max_s` echte Sekunden um sind.

        Gibt je Fall den Zeitpunkt der ersten Ruhelage zurück (`ende_real`, aus `case_state.updated_real`):
        das Ende für die Latenz. Für eine Überweisung ist das die Übergabe an `ueb-befund-ruecklauf`."""
        frist = time.monotonic() + max_s
        ende_real: dict[str, float] = {}
        wartepunkt: dict[str, bool] = {}
        unterwegs: list[str] = []
        rest = list(faelle)

        async def pruefe() -> None:
            nonlocal unterwegs
            ruhend, offen = await self.ruhelage(unterwegs)
            for case_id, state in ruhend.items():
                if case_id not in ende_real:
                    ende_real[case_id] = float(state["updated_real"])
                    wartepunkt[case_id] = state["status"] == "laeuft"
            unterwegs = offen

        while (rest or unterwegs) and time.monotonic() < frist:
            while rest and len(unterwegs) < parallel:
                fall = rest.pop(0)
                await self.lege_an(fall)
                unterwegs.append(fall.case_id)
            await asyncio.sleep(0.02)
            await pruefe()

        alle = [fall.case_id for fall in faelle]
        nicht_am_ende = self._nicht_am_ende(alle)
        for tage in UHR_SPRUENGE_TAGE:
            if not nicht_am_ende or rest or unterwegs or time.monotonic() >= frist:
                break
            self.uhr.vor(tage)
            self.spruenge.append(tage)
            # Nach dem Sprung laufen Fälle wieder an: warten, bis alles ruht.
            await asyncio.sleep(0.2)
            while time.monotonic() < frist:
                _ruhend, offen = await self.ruhelage(alle)
                if not offen:
                    break
                await asyncio.sleep(0.05)
            # Eine Frist greift erst im nächsten Takt der Engine: kurz nachfassen, bevor neu gestellt wird.
            stabil = time.monotonic() + 1.5
            while time.monotonic() < min(stabil, frist):
                await asyncio.sleep(0.1)
                _ruhend, offen = await self.ruhelage(alle)
                if offen:
                    stabil = time.monotonic() + 1.5
            nicht_am_ende = self._nicht_am_ende(alle)
        return {
            "ende_real": ende_real,
            "wartepunkt": wartepunkt,
            "nicht_angelegt": [fall.case_id for fall in rest],
            "nicht_am_ende": self._nicht_am_ende(alle) if not rest else alle,
        }

    def _nicht_am_ende(self, case_ids: list[str]) -> list[str]:
        offen = []
        for case_id in case_ids:
            state = self.ctx.store.get_case_state(case_id)
            if state is None or state["status"] not in ENDZUSTAENDE:
                offen.append(case_id)
        return offen


async def _redis(url: str | None):
    if url:
        from redis.asyncio import Redis

        client = Redis.from_url(url, decode_responses=True)
        if await client.dbsize() != 0:
            await client.aclose()
            raise RuntimeError(
                "EVAL_REDIS_URL zeigt auf eine Datenbank, die nicht leer ist. Die Eval löscht nichts Fremdes: "
                "eine leere Datenbank angeben (z. B. …/14)."
            )
        return client
    import fakeredis

    return fakeredis.FakeAsyncRedis(decode_responses=True)


def einstellungen(ordner: str, lauf: int, llm_mode: str) -> Settings:
    """Einstellungen eines Laufs. Speicherpfade liegen immer im Arbeitsordner der Eval."""
    werte: dict[str, Any] = {
        "db_path": os.path.join(ordner, f"lauf{lauf}.db"),
        "gold_path": os.path.join(ordner, f"gold{lauf}.jsonl"),
        "redis_url": "eval://eigenes-redis",  # wird nicht benutzt: Der Client wird übergeben
        "llm_mode": llm_mode,
        "cases_per_hour": 0,
        "time_factor": 1.0,
        "heartbeat_s": 1.0,
        "stale_after_s": 8.0,
        "retry_base_s": 0.05,
    }
    if llm_mode == "mock":
        werte["daily_budget_usd"] = MOCK_BUDGET_USD
    return load_settings(**werte)


async def baue_netz(ordner: str, lauf: int, llm_mode: str = "mock", redis_url: str | None = None) -> EvalNetz:
    settings = einstellungen(ordner, lauf, llm_mode)
    for pfad in (settings.db_path, settings.gold_path):
        for endung in ("", "-wal", "-shm"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(pfad + endung)
    redis = await _redis(redis_url)
    store = Store(settings.db_path)
    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)
    live = llm_mode == "live"
    extras: dict[str, Any] = {
        "engine_tick_s": 0.05,
        "status_interval_s": 1.0,
        "grace_s": 5.0,
        # Schonzeit nach der Freigabe eines zurückgestellten Auftrags (Kern: sonst ein ganzer Schritt-Timeout).
        "release_grace_s": 1.0,
    }
    if not live:
        limits.max_rate = limits.max_burst = MOCK_RATE
        await redis.hset("rl:config", mapping={"rate": MOCK_RATE, "burst": MOCK_RATE})
        extras["rate_tick_s"] = 1e9  # Regler ausgesetzt, siehe Modulkommentar
    bus = ZaehlBus(redis)
    uhr = StehendeUhr()
    ctx = Context(
        settings=settings,
        redis=redis,
        bus=bus,
        store=store,
        clock=uhr,
        limits=limits,
        llm=LLM(settings, store, limits),
        registry=load_registry(settings.registry_path),
        read_block_ms=20,
        extras=extras,
    )
    engine = Engine(ctx, load_playbooks(settings.playbook_dir, ctx.registry.names()))
    supervisors = {group: Supervisor(ctx, group) for group in GROUPS}
    return EvalNetz(ctx=ctx, engine=engine, supervisors=supervisors, bus=bus, uhr=uhr, live=live)


async def baue_pruefkontext(ordner: str, llm_mode: str = "mock") -> Context:
    """Kontext für die Kritiker-Messung: eigene SQLite-Datei, eigenes fakeredis, keine Engine, kein
    Supervisor. Die Proben werden dort angelegt und der Kritiker direkt aufgerufen; ein Netz, das die
    Probe-Fälle als verwaist aufgreifen könnte, gibt es darin nicht."""
    import fakeredis

    settings = einstellungen(ordner, 0, llm_mode)
    settings = load_settings(
        **{
            **{
                k: getattr(settings, k)
                for k in ("llm_mode", "cases_per_hour", "time_factor", "daily_budget_usd")
            },
            "db_path": os.path.join(ordner, "kritiker.db"),
            "gold_path": os.path.join(ordner, "kritiker-gold.jsonl"),
            "redis_url": "eval://eigenes-redis",
        }
    )
    for endung in ("", "-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(settings.db_path + endung)
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    store = Store(settings.db_path)
    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)
    if llm_mode != "live":
        limits.max_rate = limits.max_burst = MOCK_RATE
        await redis.hset("rl:config", mapping={"rate": MOCK_RATE, "burst": MOCK_RATE})
    return Context(
        settings=settings,
        redis=redis,
        bus=Bus(redis),
        store=store,
        clock=StehendeUhr(),
        limits=limits,
        llm=LLM(settings, store, limits),
        registry=load_registry(settings.registry_path),
        read_block_ms=20,
    )


async def schliesse(netz: EvalNetz, eigenes_redis_leeren: bool) -> None:
    await netz.stop()
    netz.ctx.store.close()
    with contextlib.suppress(Exception):
        if eigenes_redis_leeren:
            await netz.ctx.redis.flushdb()  # nur die eigene, beim Start leere Datenbank
        await netz.ctx.redis.aclose()


def einstellungen_text(live: bool) -> list[str]:
    """Abweichungen vom Betrieb für den Bericht."""
    zeilen = [
        "Simulierte Uhr steht und wird von der Eval gestellt "
        f"(Sprünge in Tagen: {', '.join(str(int(t)) for t in UHR_SPRUENGE_TAGE[:2])}, danach bei Bedarf je 7).",
        "Kein Generator speist ein (`cases_per_hour = 0`); die Eval baut die Fälle über `build(index, rng)`.",
        "Technische Takte verkürzt: `read_block_ms = 20`, Takt der Engine 0,05 s, Wiederholungspause 0,05 s, "
        "Schonzeit nach Freigabe eines zurückgestellten Auftrags 1 s.",
    ]
    if live:
        zeilen.append("Live: Aufrufrate und Tagesbudget wie im Betrieb (Grenzen des Kerns unverändert).")
    else:
        zeilen.append(
            f"Aufrufrate im Eval-Prozess angehoben: `ctx.limits.max_rate = max_burst = {int(MOCK_RATE)}` "
            "(Betrieb: 5/s, Burst 10); Takt des Reglers `rate-limiter` ausgesetzt, damit er die Rate nicht "
            "zurückstellt."
        )
        zeilen.append(
            f"Tagesbudget im Eval-Prozess {int(MOCK_BUDGET_USD)} USD (Rechenwert, der Mock kostet nichts): "
            "kein Drosseln oder Stoppen durch das Budget."
        )
    return zeilen
