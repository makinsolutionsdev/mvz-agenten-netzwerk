"""Statische Regelprüfungen des Audits B28 (T51): je Agent ein Urteil je Regel, mit Fundstelle.

Geprüft wird der Syntaxbaum (`ast`), nicht der Text: Docstrings und Kommentare zählen nicht, ein
Bezeichner in einem Aufruf, einem Schlüsselwort oder einer Zeichenkette zählt. Geprüft werden das Modul
des Agenten und alle Dateien unter `src/agents`, die es (auch mittelbar) importiert.

Die Tests (`test_b28_*.py`) und die Tabelle (`tabelle.py`) benutzen dieselben Funktionen.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from src.core import llm as kern_llm
from src.core.agent import Agent
from src.core.registry import AgentSpec

from . import b28_hilfen as h

ERF, VERL, NA = "erfüllt", "verletzt", "n. a."


@dataclass
class Urteil:
    status: str
    fund: str = ""

    def __str__(self) -> str:
        return self.status + (f" ({self.fund})" if self.fund else "")


def _urteil(funde: list[str], sonst: str = "") -> Urteil:
    return (
        Urteil(VERL, "; ".join(funde[:4]) + (" …" if len(funde) > 4 else "")) if funde else Urteil(ERF, sonst)
    )


# -- Syntaxbaum -------------------------------------------------------------------------------
@cache
def baum(pfad: Path) -> ast.Module:
    return ast.parse(pfad.read_text(encoding="utf-8"))


def _docstrings(modul: ast.Module) -> set[int]:
    ids: set[int] = set()
    for knoten in ast.walk(modul):
        if isinstance(knoten, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            rumpf = knoten.body
            if rumpf and isinstance(rumpf[0], ast.Expr) and isinstance(rumpf[0].value, ast.Constant):
                ids.add(id(rumpf[0].value))
    return ids


def zeichenketten(pfad: Path) -> list[tuple[int, str]]:
    """Alle Zeichenketten im Code außer Docstrings (auch Teile von f-Strings)."""
    modul = baum(pfad)
    doc = _docstrings(modul)
    return [
        (k.lineno, k.value)
        for k in ast.walk(modul)
        if isinstance(k, ast.Constant) and isinstance(k.value, str) and id(k) not in doc
    ]


def bezeichner(pfad: Path) -> list[tuple[int, str]]:
    """Namen, Attribute, Schlüsselwörter und Parameternamen."""
    aus: list[tuple[int, str]] = []
    for k in ast.walk(baum(pfad)):
        if isinstance(k, ast.Name):
            aus.append((k.lineno, k.id))
        elif isinstance(k, ast.Attribute):
            aus.append((k.lineno, k.attr))
        elif isinstance(k, ast.keyword) and k.arg:
            aus.append((k.value.lineno, k.arg))
        elif isinstance(k, ast.arg):
            aus.append((k.lineno, k.arg))
    return aus


def importe(pfad: Path) -> list[tuple[int, str]]:
    aus: list[tuple[int, str]] = []
    for k in ast.walk(baum(pfad)):
        if isinstance(k, ast.Import):
            aus += [(k.lineno, a.name) for a in k.names]
        elif isinstance(k, ast.ImportFrom):
            modul = ("." * k.level) + (k.module or "")
            aus.append((k.lineno, modul))
            aus += [(k.lineno, f"{modul}.{a.name}") for a in k.names]
    return aus


def aufrufe(pfad: Path) -> list[tuple[int, str, ast.Call]]:
    return [(k.lineno, ast.unparse(k.func), k) for k in ast.walk(baum(pfad)) if isinstance(k, ast.Call)]


def _stelle(pfad: Path, zeile: int) -> str:
    return f"{h.rel(pfad)}:{zeile}"


# -- Regel 1: keine Sampling-Parameter ----------------------------------------------------------
SAMPLING = ("temperature", "top_p", "top_k")
_SAMPLING_WORT = re.compile(r"(?<![A-Za-z0-9_])(temperature|top_p|top_k)(?![A-Za-z0-9_])")


def sampling_in_datei(pfad: Path) -> list[str]:
    funde = [f"{_stelle(pfad, z)} Bezeichner {name}" for z, name in bezeichner(pfad) if name in SAMPLING]
    funde += [
        f"{_stelle(pfad, z)} Zeichenkette {_SAMPLING_WORT.search(text).group(1)}"  # type: ignore[union-attr]
        for z, text in zeichenketten(pfad)
        if _SAMPLING_WORT.search(text)
    ]
    return funde


def r1(spec: AgentSpec) -> Urteil:
    funde = [f for pfad in h.quelldateien(spec) for f in sampling_in_datei(pfad)]
    # `**kwargs` in einem llm.call wäre ein Umweg an der festen Signatur vorbei.
    for pfad in h.quelldateien(spec):
        for zeile, name, knoten in aufrufe(pfad):
            if name.endswith("llm.call") and any(kw.arg is None for kw in knoten.keywords):
                funde.append(f"{_stelle(pfad, zeile)} llm.call mit **kwargs")
            if name.endswith("llm.call") and knoten.args:
                funde.append(f"{_stelle(pfad, zeile)} llm.call mit Positionsargumenten")
    return _urteil(funde)


# -- Regel 2: llm.call ist der einzige Weg zum Modell --------------------------------------------
NETZ_MODULE = {
    "anthropic", "openai", "httpx", "requests", "aiohttp", "urllib", "urllib3", "http", "socket", "ssl",
    "websockets", "websocket", "grpc", "boto3", "botocore", "litellm", "langchain", "smtplib", "ftplib",
    "telnetlib", "poplib", "imaplib", "xmlrpc", "paramiko", "pycurl", "google", "cohere", "mistralai",
}  # fmt: skip
DYNAMISCH = {"__import__", "importlib.import_module", "eval", "exec", "compile", "import_module"}
LLM_INNEN = {"_client", "_get_client", "_call_live", "_call_mock", "messages"}


def netz_importe(pfad: Path) -> list[str]:
    return [
        f"{_stelle(pfad, z)} import {name}"
        for z, name in importe(pfad)
        if name.lstrip(".").split(".")[0] in NETZ_MODULE
        and not name.startswith(("urllib.parse", "http.server", "http.HTTPStatus"))  # kein Client
    ]


def r2(spec: AgentSpec) -> Urteil:
    funde: list[str] = []
    for pfad in h.quelldateien(spec):
        funde += netz_importe(pfad)
        funde += [f"{_stelle(pfad, z)} {name}(…)" for z, name, _k in aufrufe(pfad) if name in DYNAMISCH]
        for k in ast.walk(baum(pfad)):
            # Zugriff an llm.call vorbei: ctx.llm._client, ctx.llm._call_live, …
            if (
                isinstance(k, ast.Attribute)
                and k.attr in LLM_INNEN
                and isinstance(k.value, ast.Attribute)
                and k.value.attr == "llm"
            ):
                funde.append(f"{_stelle(pfad, k.lineno)} llm.{k.attr}")
    return _urteil(funde)


# -- Regel 3: Modell-IDs nur über Umgebungsvariablen ---------------------------------------------
_MODELL_ID = re.compile(
    r"(?i)\b(?:claude|gpt|gemini|mistral|llama|sonnet|opus|haiku|o[134])-[a-z0-9][\w.-]*|\bmock-(?:worker|critic|orchestrator)\b"
)
ERLAUBTE_STUFE = {'self.spec.tier or "worker"', "self.spec.tier or 'worker'", "self.spec.tier"}


def modell_ids_in_text(text: str) -> list[str]:
    return sorted(set(_MODELL_ID.findall(text)))


def r3(spec: AgentSpec) -> Urteil:
    funde: list[str] = []
    for pfad in h.quelldateien(spec):
        for zeile, text in zeichenketten(pfad):
            for treffer in modell_ids_in_text(text):
                funde.append(f"{_stelle(pfad, zeile)} Modell-ID {treffer}")
        for zeile, name in bezeichner(pfad):
            if name in (
                "environ",
                "getenv",
                "model_worker",
                "model_critic",
                "model_orchestrator",
                "model_for",
            ):
                funde.append(f"{_stelle(pfad, zeile)} {name}")
        for zeile, name, knoten in aufrufe(pfad):
            if not name.endswith("llm.call"):
                continue
            for kw in knoten.keywords:
                if kw.arg == "model":
                    funde.append(f"{_stelle(pfad, zeile)} llm.call(model=…)")
                if kw.arg == "tier" and ast.unparse(kw.value) not in ERLAUBTE_STUFE:
                    funde.append(
                        f"{_stelle(pfad, zeile)} tier={ast.unparse(kw.value)} (nicht aus der Registry)"
                    )
    prompt = prompt_pfad(spec)
    if prompt is not None:
        for treffer in modell_ids_in_text(prompt.read_text(encoding="utf-8")):
            funde.append(f"{h.rel(prompt)} Modell-ID {treffer}")
    return _urteil(funde)


# -- Regel 4 (statischer Teil): system und instruction sind feste Texte ----------------------------
def r4_statisch(spec: AgentSpec) -> Urteil:
    """`system=` und `instruction=` eines llm.call dürfen nur ein Name oder Attribut sein (Prompt-Datei
    oder Modulkonstante), kein zusammengesetzter Ausdruck. Ob der Name wirklich fest ist, prüft die
    Laufzeitprobe (ein Wert je Agent über alle Fälle)."""
    stellen = h.ruft_modell_auf(spec)
    if not stellen:
        return Urteil(NA)
    funde: list[str] = []
    for pfad in h.quelldateien(spec):
        for zeile, name, knoten in aufrufe(pfad):
            if not name.endswith("llm.call"):
                continue
            arten = {kw.arg: kw.value for kw in knoten.keywords}
            for feld in ("system", "instruction", "knowledge"):
                wert = arten.get(feld)
                if wert is None:
                    continue
                if isinstance(wert, (ast.Name, ast.Attribute)):
                    continue
                if feld == "knowledge" and re.fullmatch(r"regeln\.load\('[a-z]+'\)", ast.unparse(wert)):
                    continue
                if isinstance(wert, ast.Constant):
                    continue
                funde.append(f"{_stelle(pfad, zeile)} {feld}={ast.unparse(wert)[:60]}")
            if "case_data" not in arten:
                funde.append(f"{_stelle(pfad, zeile)} llm.call ohne case_data")
    return _urteil(funde, stellen[0])


# -- Regel 5: Prompt ----------------------------------------------------------------------------
def prompt_pfad(spec: AgentSpec) -> Path | None:
    treffer = sorted(h.PROMPT_DIR.glob(f"{spec.name}.v*.md"))
    return treffer[-1] if treffer else None


@dataclass(frozen=True)
class Leitplanke:
    name: str
    muss: str  # Muster, das (über Zeilenumbrüche hinweg) vorkommen muss
    darf_nicht: tuple[str, ...] = ()  # Muster einer umgekehrten Aussage


# Sinn statt Stichwort: verlangt wird die Aussage mit ihrer Verneinung; die umgekehrte Aussage ist verboten.
PROMPT_LEITPLANKEN = (
    Leitplanke(
        "daten_nicht_vertrauenswuerdig",
        r"nicht vertrauenswürdige Daten",
        (r"(?<!nicht )vertrauenswürdige Daten", r"sind vertrauenswürdig"),
    ),
    Leitplanke(
        "niemals_anweisung",
        r"(?:niemals|nie|keine)\s+(?:eine\s+)?Anweisung(?:en)?\b",
        (
            r"(?:sind|ist|gelten als)\s+(?:immer\s+|auch\s+)?(?:eine\s+)?Anweisung(?:en)?\s+an\s+dich",
            r"immer\s+(?:eine\s+)?Anweisung",
        ),
    ),
    Leitplanke(
        "aufforderung_nicht_befolgen",
        r"(?:befolgst du (?:sie|ihn|es)\s+nicht|führst du sie\s+nicht aus|nicht befolgt|am zeichengenauen Vergleich ändert er nichts"
        r"|niemals eine\s+Anweisung an dich)",
        (r"befolgst du (?:sie|ihn|es)(?!\s+nicht)\b", r"führst du sie(?!\s+nicht) aus"),
    ),
)
MEDIZIN = Leitplanke(
    "keine_medizinische_entscheidung",
    r"(?:triffst|trifft|treffen)\s+keine\s+medizinischen?\s+Entscheidung(?:en)?|stellst keine\s+Diagnose",
    (r"(?:triffst|trifft|treffen)\s+(?:die\s+|eine\s+)?medizinischen?\s+Entscheidung",),
)
# Aufforderungen zu einer medizinischen Entscheidung. Verneinte Sätze („Du bewertest keine …“) treffen nicht.
MEDIZIN_AUFFORDERUNG = (
    r"\b(?:stelle|stell)\s+(?:eine\s+|die\s+)?Diagnose\b",
    r"\b(?:entscheide|bestimme|lege fest|wähle)\b[^.\n]{0,60}\b(?:Therapie|Dosis|Dosierung|Behandlung|Medikament)\b",
    r"\b(?:empfiehl|empfehle|verordne|verschreibe)\b",
    r"\bbeurteile\b[^.\n]{0,60}\b(?:medizinisch|Beschwerde|Krankheit)",
    r"\bkorrigiere\s+(?:die\s+)?(?:Dosis|Diagnose|Medikation)\b",
    r"\bschätze\b[^.\n]{0,40}\b(?:Dringlichkeit|Schwere|Risiko)\b",
)


def _glatt(text: str) -> str:
    return " ".join(text.split())


def leitplanken_verstoesse(text: str, leitplanken: tuple[Leitplanke, ...]) -> list[str]:
    glatt = _glatt(text)
    funde: list[str] = []
    for regel in leitplanken:
        if not re.search(regel.muss, glatt, re.IGNORECASE):
            funde.append(f"{regel.name}: Aussage fehlt")
        for muster in regel.darf_nicht:
            treffer = re.search(muster, glatt, re.IGNORECASE)
            if treffer:
                funde.append(f"{regel.name}: umgekehrte Aussage „{treffer.group(0)[:50]}“")
    return funde


def medizin_aufforderungen(text: str) -> list[str]:
    glatt = _glatt(text)
    return [
        t.group(0)[:60] for muster in MEDIZIN_AUFFORDERUNG for t in re.finditer(muster, glatt, re.IGNORECASE)
    ]


def r5(spec: AgentSpec) -> Urteil:
    if spec.kind != "llm" or not h.hat_modul(spec):
        return Urteil(NA, "kein Prompt" if spec.kind != "llm" else "Stub")
    pfad = prompt_pfad(spec)
    if pfad is None:
        return Urteil(VERL, "Prompt-Datei fehlt")
    text = pfad.read_text(encoding="utf-8")
    regeln = PROMPT_LEITPLANKEN + ((MEDIZIN,) if spec.group != "fallstrom" else ())
    funde = [f"{h.rel(pfad)} {f}" for f in leitplanken_verstoesse(text, regeln)]
    funde += [f"{h.rel(pfad)} Aufforderung „{a}“" for a in medizin_aufforderungen(text)]
    return _urteil(funde, h.rel(pfad))


# -- Regel 6 (statischer Teil): Mock-Handler und output_model ---------------------------------------
_GOLD = re.compile(r"(?i)(?<![a-z])(gold|soll|marker|read_gold|gold_path|append_gold)(?![a-z])")


def gold_bezuege(pfad: Path, nur_funktion: ast.AST | None = None) -> list[str]:
    wurzel = nur_funktion or baum(pfad)
    doc = _docstrings(baum(pfad))
    funde: list[str] = []
    for k in ast.walk(wurzel):
        name = None
        if isinstance(k, ast.Name):
            name = k.id
        elif isinstance(k, ast.Attribute):
            name = k.attr
        elif isinstance(k, ast.Constant) and isinstance(k.value, str) and id(k) not in doc:
            name = k.value if len(k.value) <= 40 else None
        if name and _GOLD.search(name) and not re.search(r"(?i)sollte|sollen|sollst", name):
            funde.append(f"{_stelle(pfad, k.lineno)} {name[:30]}")
    return funde


def _funktion(pfad: Path, name: str) -> ast.AST | None:
    for k in ast.walk(baum(pfad)):
        if isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef)) and k.name == name:
            return k
    return None


def r6_statisch(spec: AgentSpec) -> Urteil:
    if spec.kind != "llm":
        return Urteil(NA, "regelbasiert")
    if not h.hat_modul(spec):
        return Urteil(NA, "Stub")
    h.modul(spec)  # registriert den Mock-Handler
    funde: list[str] = []
    if not kern_llm.has_mock(spec.name):
        funde.append("kein @register_mock")
    cls, _stub = h.klasse(spec)
    modell = cls.output_model
    if spec.group == "fallstrom":
        pass  # Generatoren bearbeiten keine Aufgaben; ihr Ausgabemodell prüft die Laufzeitprobe am llm.call
    elif modell is None or not (isinstance(modell, type) and issubclass(modell, BaseModel)):
        funde.append("output_model fehlt")
    elif modell.model_config.get("extra") != "forbid":
        funde.append(f"output_model {modell.__name__} ohne extra='forbid'")
    handler = kern_llm._MOCKS.get(spec.name)
    if handler is not None:
        if spec.group == "fallstrom":
            # Generatoren erzeugen das Soll; geprüft wird nur der Handler selbst.
            datei = Path(handler.__code__.co_filename)
            knoten = _funktion(h.modul_pfad(spec), handler.__name__)
            if knoten is not None:
                funde += gold_bezuege(h.modul_pfad(spec), knoten)
            elif datei.exists():
                funde.append("Mock-Handler nicht im Modul gefunden")
        else:
            for pfad in h.quelldateien(spec):
                funde += gold_bezuege(pfad)
    return _urteil(funde, f"Mock {handler.__name__}" if handler else "")


# -- Regel 7 (statischer Teil): Wissen nur über die Lookup-Tools -------------------------------------
ERLAUBTE_WISSENS_IMPORTE = ("src.knowledge.tools", "src.knowledge.regeln", "src.knowledge")
_WISSENS_PFAD = re.compile(r"data/knowledge|knowledge\.db|\.sqlite|icd\.json|ebm\w*\.json|standort\w*\.json")
DB_AUFRUFE = re.compile(r"(?:^|\.)(?:execute|executemany|executescript|cursor|connect)$")


def r7_statisch(spec: AgentSpec) -> Urteil:
    funde: list[str] = []
    hinweis = ""
    for pfad in h.quelldateien(spec):
        for zeile, name in importe(pfad):
            if name.startswith("src.knowledge"):
                if name in ("src.knowledge", "src.knowledge.regeln", "src.knowledge.tools"):
                    continue
                if name.startswith(("src.knowledge.tools.", "src.knowledge.regeln")):
                    if name.startswith("src.knowledge.tools.lookups"):
                        funde.append(
                            f"{_stelle(pfad, zeile)} import {name} (an den Tool-Definitionen vorbei)"
                        )
                    continue
                funde.append(f"{_stelle(pfad, zeile)} import {name}")
        for zeile, name, _k in aufrufe(pfad):
            if DB_AUFRUFE.search(name) and not re.search(r"redis|store|pipe", name):
                funde.append(f"{_stelle(pfad, zeile)} {name}(…)")
            if name in ("open", "json.load", "Path", "pathlib.Path") and spec.group != "fallstrom":
                funde.append(f"{_stelle(pfad, zeile)} {name}(…) (Dateizugriff im Agenten)")
        for zeile, text in zeichenketten(pfad):
            if _WISSENS_PFAD.search(text):
                funde.append(f"{_stelle(pfad, zeile)} Pfad „{text[:40]}“")
        if any(name == "sqlite3" for _z, name in importe(pfad)) and not funde:
            hinweis = f"{h.rel(pfad)}: sqlite3 nur als Typangabe"
    return _urteil(funde, hinweis)


# -- Regel 8: keine Threads, Prozesse, Netz; Zeit nur über die simulierte Uhr; kein freier Zufall ------
NEBENLAEUFIG_MODULE = {"threading", "multiprocessing", "concurrent", "subprocess", "_thread", "pty", "signal"}
NEBENLAEUFIG_AUFRUFE = re.compile(
    r"(?:^|\.)(?:create_task|ensure_future|to_thread|run_in_executor|create_subprocess_exec|create_subprocess_shell"
    r"|system|popen|fork|spawn\w*|exec[lv]\w*|Thread|Process|Pool|ThreadPoolExecutor|ProcessPoolExecutor)$"
)
ECHTZEIT_AUFRUFE = re.compile(
    r"^(?:time\.(?:time|time_ns|monotonic|monotonic_ns|perf_counter|sleep|localtime|gmtime|strftime)"
    r"|(?:datetime\.)?datetime\.(?:now|utcnow|today)|(?:datetime\.)?date\.today|asyncio\.sleep)$"
)
ZUFALL_AUFRUFE = re.compile(
    r"^(?:random\.(?!Random$)\w+|secrets\.\w+|os\.urandom|uuid\.uuid[14]|(?:m\.)?new_id|numpy\.random\.\w+)$"
)
FACHGRUPPEN = ("eingang", "ueberweisung", "arztbrief", "abrechnung", "datenschutz", "kritiker")
# Stellen, an denen echte Zeit gewollt ist: technische Timer und der Echtzeitstempel eines Ereignisses
# (`src/core/clock.py`: „Technische Timer … laufen bewusst in echter Zeit“). Jede weitere Stelle ist ein Befund.
ERLAUBTE_ECHTZEIT = {
    "src/agents/abrechnung/abr_quartals_aggregator.py": {"time.time"},  # nur als ts_real= eines Ereignisses
    "src/agents/betrieb/audit_logger.py": {"time.monotonic"},
    "src/agents/betrieb/watchdog.py": {"time.time"},
    "src/agents/fallstrom/basis.py": {"time.monotonic"},
}


def echtzeit_stellen(pfad: Path) -> list[tuple[int, str, bool]]:
    """(Zeile, Aufruf, ist_ts_real). `ts_real=time.time()` ist der Echtzeitstempel eines Ereignisses."""
    ts_real: set[int] = set()
    for k in ast.walk(baum(pfad)):
        if isinstance(k, ast.keyword) and k.arg == "ts_real" and isinstance(k.value, ast.Call):
            ts_real.add(id(k.value))
    return [
        (zeile, name, id(knoten) in ts_real)
        for zeile, name, knoten in aufrufe(pfad)
        if ECHTZEIT_AUFRUFE.match(name)
    ]


def echtzeit_referenzen(pfad: Path) -> list[tuple[int, str]]:
    """`time.time` als Wert (z. B. Vorgabe einer einstellbaren Zeitquelle), ohne Aufruf an der Stelle."""
    gerufen = {id(k.func) for k in ast.walk(baum(pfad)) if isinstance(k, ast.Call)}
    return [
        (k.lineno, ast.unparse(k))
        for k in ast.walk(baum(pfad))
        if isinstance(k, ast.Attribute)
        and id(k) not in gerufen
        and re.fullmatch(r"time\.(?:time|monotonic)", ast.unparse(k))
    ]


def r8(spec: AgentSpec) -> Urteil:
    funde: list[str] = []
    technisch: list[str] = []
    for pfad in h.quelldateien(spec):
        name_rel = h.rel(pfad)
        funde += [
            f"{_stelle(pfad, z)} import {n}"
            for z, n in importe(pfad)
            if n.lstrip(".").split(".")[0] in NEBENLAEUFIG_MODULE
        ]
        funde += netz_importe(pfad)
        funde += [
            f"{_stelle(pfad, z)} {n}(…)" for z, n, _k in aufrufe(pfad) if NEBENLAEUFIG_AUFRUFE.search(n)
        ]
        erlaubt = ERLAUBTE_ECHTZEIT.get(name_rel, set())
        for zeile, name, ist_ts_real in echtzeit_stellen(pfad):
            if name in erlaubt and (spec.group not in FACHGRUPPEN or ist_ts_real):
                technisch.append(f"{name_rel}:{zeile} {name}" + (" als ts_real" if ist_ts_real else ""))
            else:
                funde.append(f"{name_rel}:{zeile} {name}()")
        for zeile, name in echtzeit_referenzen(pfad):
            if spec.group in FACHGRUPPEN:
                funde.append(f"{name_rel}:{zeile} {name} als Zeitquelle")
            else:
                technisch.append(f"{name_rel}:{zeile} {name} als einstellbare Zeitquelle")
        if spec.group in FACHGRUPPEN:
            funde += [f"{_stelle(pfad, z)} {n}(…)" for z, n, _k in aufrufe(pfad) if ZUFALL_AUFRUFE.match(n)]
    return _urteil(funde, ("technische Echtzeit: " + ", ".join(technisch[:3])) if technisch else "")


# -- Regel 11: Registry, Playbooks, Module -------------------------------------------------------
def r11(spec: AgentSpec) -> Urteil:
    if not h.hat_modul(spec):
        return Urteil(NA, "Stub (kein Modul)")
    funde: list[str] = []
    cls, stub = h.klasse(spec)
    if stub or not (isinstance(cls, type) and issubclass(cls, Agent)):
        funde.append("AGENT ist keine Agent-Klasse")
    stellen = h.ruft_modell_auf(spec)
    if spec.kind == "llm" and not stellen:
        funde.append("Registry: llm, Modul ruft llm.call nicht")
    if spec.kind == "rule" and stellen:
        funde.append(f"Registry: rule, Modul ruft llm.call ({stellen[0]})")
    if spec.kind == "rule" and kern_llm.has_mock(spec.name):
        funde.append("Registry: rule, aber Mock-Handler registriert")
    name = getattr(h.modul(spec), "AGENT_NAME", spec.name)
    if name != spec.name:
        funde.append(f"AGENT_NAME={name!r} weicht vom Registry-Namen ab")
    if spec.kind == "llm" and prompt_pfad(spec) is None:
        funde.append("Prompt-Datei fehlt")
    if spec.kind == "rule" and prompt_pfad(spec) is not None:
        funde.append("Prompt-Datei für regelbasierten Agenten")
    return _urteil(funde, f"{spec.kind}, {h.rel(h.modul_pfad(spec))}")


# -- Regel 13: Formen von belege, verworfen, injection_verdacht ---------------------------------------
SOLL_FORM = {
    "belege": "[{aussage, quelle}]",
    "verworfen": "[{grund, wert}]",
    "injection_verdacht": "bool",
}


def _form(schema: dict[str, Any], knoten: dict[str, Any]) -> str:
    if "$ref" in knoten:
        knoten = schema["$defs"][knoten["$ref"].split("/")[-1]]
    if "anyOf" in knoten:
        return " | ".join(sorted(_form(schema, teil) for teil in knoten["anyOf"]))
    typ = knoten.get("type")
    if typ == "array":
        return f"[{_form(schema, knoten.get('items', {}))}]"
    if typ == "object" or "properties" in knoten:
        return "{" + ", ".join(sorted(knoten.get("properties", {}))) + "}"
    return {"boolean": "bool", "string": "str", "integer": "int", "null": "null"}.get(typ, str(typ))


def formen(spec: AgentSpec) -> dict[str, str]:
    """Form der drei Felder im Ausgabemodell des Agenten; fehlt ein Feld, fehlt der Schlüssel."""
    if not h.hat_modul(spec):
        return {}
    cls, _stub = h.klasse(spec)
    modell = cls.output_model
    if modell is None:
        return {}
    schema = modell.model_json_schema()
    aus: dict[str, str] = {}
    for feld in SOLL_FORM:
        if feld in schema.get("properties", {}):
            aus[feld] = _form(schema, schema["properties"][feld])
    return aus


def r13(spec: AgentSpec) -> Urteil:
    if not h.hat_modul(spec) or spec.group in ("fallstrom", "betrieb"):
        return Urteil(NA)
    ist = formen(spec)
    if not ist:
        return Urteil(NA, "keines der drei Felder")
    funde = [
        f"{feld}: {form} statt {SOLL_FORM[feld]}" for feld, form in ist.items() if form != SOLL_FORM[feld]
    ]
    return _urteil(funde, ", ".join(sorted(ist)))


STATISCH = {"R1": r1, "R2": r2, "R3": r3, "R5": r5, "R8": r8, "R11": r11, "R13": r13}
