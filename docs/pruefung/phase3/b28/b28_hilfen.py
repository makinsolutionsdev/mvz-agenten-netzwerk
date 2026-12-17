"""Gemeinsame Bausteine des Regel-Audits B28 (T51).

- Liste aller Agenten aus der Registry mit Modul, Klasse und Quelltext.
- Ein Kontext mit stehender, verstellbarer Uhr (gleicher Eingang → gleiches Ergebnis prüfbar).
- Mitschnitt jedes `llm.call` (alle Argumente).
- Durchlauf eines Falls durch die Schritte seines Playbooks, Agent für Agent, ohne Engine.
- Wächter über Python-Audit-Ereignisse: Dateien, Datenbank, Netz, Prozesse, Threads.

Nichts hier ändert Produktivcode. Alles läuft im Mock-Modus.
"""

from __future__ import annotations

import ast
import copy
import importlib
import inspect
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.core import messages as m
from src.core.agent import Agent, Context, Defer
from src.core.bus import Bus
from src.core.clock import SIM_START, SimClock
from src.core.config import ROOT, load_settings
from src.core.limits import Limits
from src.core.llm import LLM
from src.core.messages import StepResult, Task
from src.core.playbook import load_playbooks
from src.core.registry import AgentSpec, load_registry, resolve_class
from src.core.store import Store

AGENTEN_DIR = ROOT / "src" / "agents"
PROMPT_DIR = AGENTEN_DIR / "prompts"
REGEL_DIR = ROOT / "src" / "knowledge" / "regeln"
PLAYBOOK_DIR = ROOT / "playbooks"
MARKE = "ZQXB28MARKE"
TAG_S = 86400.0

GENERATOR_JE_TYP = {
    "termin": "gen-termin",
    "ueberweisung": "gen-ueberweisung-diktat",
    "arztbrief": "gen-ueberweisung-diktat",
    "abrechnung": "gen-abrechnung",
}


# -- Registry, Module, Quelltext -------------------------------------------------------------
def registry():
    return load_registry(load_settings().registry_path)


def specs() -> list[AgentSpec]:
    return list(registry().agents)


def modul_pfad(spec: AgentSpec) -> Path:
    return AGENTEN_DIR / spec.group / f"{spec.name.replace('-', '_')}.py"


def hat_modul(spec: AgentSpec) -> bool:
    return modul_pfad(spec).exists()


def gebaute() -> list[AgentSpec]:
    return [s for s in specs() if hat_modul(s)]


def stubs() -> list[AgentSpec]:
    return [s for s in specs() if not hat_modul(s)]


def _lokale_importe(pfad: Path) -> set[Path]:
    """Dateien unter src/agents, die ein Modul importiert (eine Stufe)."""
    baum = ast.parse(pfad.read_text(encoding="utf-8"))
    ziele: set[Path] = set()
    for knoten in ast.walk(baum):
        namen: list[str] = []
        if isinstance(knoten, ast.ImportFrom) and knoten.module and knoten.level == 0:
            namen.append(knoten.module)
            namen += [f"{knoten.module}.{alias.name}" for alias in knoten.names]
        elif isinstance(knoten, ast.Import):
            namen += [alias.name for alias in knoten.names]
        for name in namen:
            if name.startswith("src.agents."):
                kandidat = ROOT / (name.replace(".", "/") + ".py")
                if kandidat.exists():
                    ziele.add(kandidat)
    return ziele


def quelldateien(spec: AgentSpec) -> list[Path]:
    """Das Modul des Agenten und alle Dateien unter src/agents, die es (auch mittelbar) importiert."""
    start = modul_pfad(spec)
    if not start.exists():
        return [AGENTEN_DIR / "stub.py"]
    gesehen: set[Path] = set()
    offen = [start]
    while offen:
        pfad = offen.pop()
        if pfad in gesehen:
            continue
        gesehen.add(pfad)
        offen += list(_lokale_importe(pfad))
    return sorted(gesehen)


def alle_agenten_dateien() -> list[Path]:
    return sorted(p for p in AGENTEN_DIR.rglob("*.py"))


def rel(pfad: Path) -> str:
    return str(pfad.relative_to(ROOT))


def klasse(spec: AgentSpec):
    return resolve_class(spec)


def modul(spec: AgentSpec):
    return importlib.import_module(spec.module)


def ruft_modell_auf(spec: AgentSpec) -> list[str]:
    """Fundstellen `datei:zeile`, an denen der Agent (oder eine Hilfsdatei, die er importiert und
    deren Klasse er erbt) `….llm.call(…)` aufruft."""
    stellen: list[str] = []
    for pfad in quelldateien(spec):
        baum = ast.parse(pfad.read_text(encoding="utf-8"))
        for knoten in ast.walk(baum):
            if (
                isinstance(knoten, ast.Call)
                and isinstance(knoten.func, ast.Attribute)
                and knoten.func.attr == "call"
                and isinstance(knoten.func.value, ast.Attribute)
                and knoten.func.value.attr == "llm"
            ):
                stellen.append(f"{rel(pfad)}:{knoten.lineno}")
    return stellen


# -- Kontext ----------------------------------------------------------------------------------
class Zeit:
    """Stehende Uhr, die der Test verstellt."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def tage_vor(self, tage: float) -> None:
        self.t += tage * TAG_S


def baue_ctx(tmp_path: Path, redis, name: str = "a") -> tuple[Context, Zeit]:
    ordner = tmp_path / name
    ordner.mkdir(parents=True, exist_ok=True)
    settings = load_settings(
        db_path=str(ordner / "test.db"),
        llm_mode="mock",
        daily_budget_usd=500.0,
        cases_per_hour=0,
        time_factor=1.0,
        max_retries=3,
        retry_base_s=0.01,
        step_timeout_s=5.0,
        heartbeat_s=0.05,
        stale_after_s=0.4,
        claim_idle_ms=100,
        gold_path=str(ordner / "gold.jsonl"),
    )
    zeit = Zeit()
    store = Store(settings.db_path)
    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)
    limits.max_rate = limits.max_burst = 100000.0
    ctx = Context(
        settings=settings,
        redis=redis,
        bus=Bus(redis),
        store=store,
        clock=SimClock(factor=1.0, real_anchor=zeit.t, sim_anchor=SIM_START, time_fn=zeit),
        limits=limits,
        llm=LLM(settings, store, limits),
        registry=load_registry(settings.registry_path),
        read_block_ms=20,
        extras={},
    )
    return ctx, zeit


async def schnell(ctx: Context) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


# -- Mitschnitt der Modellaufrufe -------------------------------------------------------------
@dataclass
class Aufruf:
    agent: str
    system: str
    instruction: str
    knowledge: str
    case_data: dict[str, str]
    tools: list[str]
    tier: str
    output_model: Any
    alle_argumente: dict[str, Any] = field(default_factory=dict)


def mitschneiden(ctx: Context) -> list[Aufruf]:
    """Ersetzt `ctx.llm.call` durch eine Hülle, die jeden Aufruf festhält und dann das Original ruft."""
    aufrufe: list[Aufruf] = []
    original = ctx.llm.call

    async def huelle(*args: Any, **kwargs: Any):
        aufrufe.append(
            Aufruf(
                agent=kwargs.get("agent", ""),
                system=kwargs.get("system", ""),
                instruction=kwargs.get("instruction", ""),
                knowledge=kwargs.get("knowledge", ""),
                case_data=copy.deepcopy(dict(kwargs.get("case_data") or {})),
                tools=[t.name for t in kwargs.get("tools") or []],
                tier=kwargs.get("tier", "worker"),
                output_model=kwargs.get("output_model"),
                alle_argumente={"args": args, **{k: v for k, v in kwargs.items()}},
            )
        )
        return await original(*args, **kwargs)

    ctx.llm.call = huelle  # type: ignore[method-assign]
    return aufrufe


# -- Fälle ------------------------------------------------------------------------------------
def instanz(ctx: Context, name: str) -> Agent:
    spec = ctx.registry.get(name)
    cls, _stub = resolve_class(spec)
    return cls(ctx, spec)


async def entwurf(ctx: Context, generator: str, index: int):
    gen = instanz(ctx, generator)
    return gen.case_id_for(index), await gen.build(index, gen.rng_for(index))  # type: ignore[attr-defined]


async def entwuerfe_je_typ(
    ctx: Context, je_typ: int
) -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    """Mindestens `je_typ` Fälle jedes Falltyps: (Fallkennung, Typ, payload, soll)."""
    faelle: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
    zahl: dict[str, int] = {}
    for generator in ("gen-termin", "gen-abrechnung", "gen-ueberweisung-diktat"):
        index = 0
        typen = {"gen-termin": ["termin"], "gen-abrechnung": ["abrechnung"]}.get(
            generator, ["ueberweisung", "arztbrief"]
        )
        while any(zahl.get(t, 0) < je_typ for t in typen) and index < je_typ * 20:
            index += 1
            case_id, e = await entwurf(ctx, generator, index)
            if zahl.get(e.case_type, 0) < je_typ:
                zahl[e.case_type] = zahl.get(e.case_type, 0) + 1
                faelle.append((case_id, e.case_type, e.payload, e.soll))
    return faelle


def lege_an(ctx: Context, case_id: str, typ: str, payload: dict[str, Any]) -> None:
    assert ctx.store.create_case(case_id, typ, m.new_id(), payload, ctx.clock.now(), "b28")


def playbooks(ctx: Context):
    return load_playbooks(str(PLAYBOOK_DIR), ctx.registry.names())


def playbook_fuer(ctx: Context, typ: str):
    treffer = [pb for pb in playbooks(ctx).values() if pb.matches({"type": typ})]
    assert len(treffer) == 1, f"{typ}: {len(treffer)} Playbooks greifen"
    return treffer[0]


@dataclass
class Schritt:
    agent: str
    outcome: str  # ok | fail | reject | defer | ausnahme
    data: dict[str, Any]
    note: str


async def ein_schritt(
    ctx: Context, zeit: Zeit | None, name: str, case_id: str, index: int, task_payload: dict | None = None
) -> Schritt:
    """Ruft `handle` direkt, validiert mit `output_model` wie die Basisklasse und speichert das Ergebnis."""
    agent = instanz(ctx, name)
    await agent.setup()  # der Stub registriert hier seinen Mock-Handler
    step = m.step_id(index, name)
    task = Task(
        case_id=case_id,
        trace_id="b28",
        playbook="b28",
        step=step,
        agent=name,
        payload=task_payload or {},
        created_sim=ctx.clock.now(),
    )
    ergebnis: StepResult | None = None
    for _versuch in range(4):
        try:
            ergebnis = await agent.handle(task)
            break
        except Defer as warten:
            if zeit is None:
                return Schritt(name, "defer", {}, str(warten))
            # Uhr auf den verlangten Zeitpunkt stellen und erneut versuchen.
            zeit.t += max(0.0, warten.due_sim - ctx.clock.now()) + 1.0
        except Exception as exc:  # noqa: BLE001 - der Prüfer will jede Ausnahme sehen
            return Schritt(name, "ausnahme", {}, f"{type(exc).__name__}: {exc}"[:300])
    if ergebnis is None:
        return Schritt(name, "defer", {}, "nach vier Versuchen noch zurückgestellt")
    assert isinstance(ergebnis, StepResult)
    data = ergebnis.data
    if agent.output_model is not None:
        data = agent.output_model.model_validate(data).model_dump(mode="json")
    ctx.store.save_step(
        case_id, step, name, ergebnis.outcome, data, finished_sim=ctx.clock.now(), note=ergebnis.note
    )
    return Schritt(name, ergebnis.outcome, data, ergebnis.note)


async def durchlauf(
    ctx: Context, zeit: Zeit | None, case_id: str, typ: str, payload: dict[str, Any], *, anlegen: bool = True
) -> list[Schritt]:
    """Alle Schritte des Playbooks in Reihenfolge, auch nach `fail`/`reject` (mehr Abdeckung als die
    Engine, die dort anhält). Ein `on_timeout`-Agent läuft zusätzlich einmal mit `anlass: on_timeout`."""
    if anlegen:
        lege_an(ctx, case_id, typ, payload)
    schritte: list[Schritt] = []
    pb = playbook_fuer(ctx, typ)
    for index, step in enumerate(pb.steps):
        schritte.append(await ein_schritt(ctx, zeit, step.agent, case_id, index))
        handler = step.handlers.get("on_timeout") or {}
        if handler.get("agent"):
            schritte.append(
                await ein_schritt(ctx, zeit, handler["agent"], case_id, index, {"anlass": "on_timeout"})
            )
    return schritte


# -- Hilfen für Text und Daten ----------------------------------------------------------------
def blaetter(wert: Any, pfad: str = "") -> list[tuple[str, Any]]:
    if isinstance(wert, dict):
        return [b for k, v in wert.items() for b in blaetter(v, f"{pfad}.{k}" if pfad else str(k))]
    if isinstance(wert, list):
        return [b for i, v in enumerate(wert) for b in blaetter(v, f"{pfad}[{i}]")]
    return [(pfad, wert)]


def mit_marke_im_freitext(payload: dict[str, Any], marke: str = MARKE) -> dict[str, Any]:
    kopie = copy.deepcopy(payload)
    text = kopie.get("freitext") if isinstance(kopie.get("freitext"), str) else ""
    kopie["freitext"] = f"{text}\nZusatzangabe {marke} ohne weitere Bedeutung."
    return kopie


def mit_marke_ueberall(wert: Any, marke: str = MARKE, zaehler: list[int] | None = None) -> Any:
    """Hängt an jedes Textblatt eine eigene Marke (`<MARKE><n>`)."""
    zaehler = zaehler if zaehler is not None else [0]
    if isinstance(wert, dict):
        return {k: mit_marke_ueberall(v, marke, zaehler) for k, v in wert.items()}
    if isinstance(wert, list):
        return [mit_marke_ueberall(v, marke, zaehler) for v in wert]
    if isinstance(wert, str):
        zaehler[0] += 1
        return f"{wert} {marke}{zaehler[0]}"
    return wert


# -- Wächter über Audit-Ereignisse ------------------------------------------------------------
class Waechter:
    """Sammelt sicherheitsrelevante Laufzeitereignisse, solange er aktiv ist.

    Python-Audit-Hooks lassen sich nicht entfernen; deshalb gibt es genau einen Hook je Prozess und
    einen Schalter."""

    _installiert = False
    _aktiv: Waechter | None = None

    EREIGNISSE = (
        "open",
        "sqlite3.connect",
        "socket.connect",
        "socket.bind",
        "socket.getaddrinfo",
        "socket.sendto",
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.fork",
        "os.forkpty",
        "os.posix_spawn",
        "os.spawn",
        "_thread.start_new_thread",
        "urllib.Request",
        "http.client.connect",
        "http.client.send",
    )

    def __init__(self) -> None:
        self.funde: list[tuple[str, str, str]] = []  # (Ereignis, Argument, aufrufende Agenten-Datei)

    @staticmethod
    def _aufrufer() -> str:
        """Der nächste Projekt-Rahmen (unter src/) im Aufrufstapel, wenn er in src/agents liegt; sonst leer.
        Ein Zugriff, den der Kern oder ein Lookup-Tool im Auftrag eines Agenten macht, zählt also nicht:
        Gesucht ist der Agent, der selbst öffnet, verbindet oder startet."""
        rahmen = inspect.currentframe()
        while rahmen is not None:
            datei = rahmen.f_code.co_filename
            if "/src/" in datei and "/tests/" not in datei:
                if "/src/agents/" in datei:
                    return datei.split("/src/agents/")[-1] + f":{rahmen.f_lineno}"
                return ""
            rahmen = rahmen.f_back
        return ""

    @classmethod
    def _hook(cls, ereignis: str, args: tuple) -> None:
        aktiv = cls._aktiv
        if aktiv is None or ereignis not in cls.EREIGNISSE:
            return
        ziel = str(args[0]) if args else ""
        if ereignis == "open" and ("__pycache__" in ziel or ziel.endswith((".py", ".pyc"))):
            return  # Import eines Moduls
        aufrufer = cls._aufrufer()
        if not aufrufer:
            return  # Kern, Wissensbasis, Test: nicht Gegenstand dieser Probe
        aktiv.funde.append((ereignis, str(args[0])[:200] if args else "", aufrufer))

    def __enter__(self) -> Waechter:
        if not Waechter._installiert:
            sys.addaudithook(Waechter._hook)
            Waechter._installiert = True
        Waechter._aktiv = self
        return self

    def __exit__(self, *exc: Any) -> None:
        Waechter._aktiv = None
