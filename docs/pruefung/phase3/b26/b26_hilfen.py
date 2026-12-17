"""Gemeinsame Hilfen der Prüfertests von B26 (T49). Nur Mock-Modus, nur synthetische Daten."""

from __future__ import annotations

import json
import time
from typing import Any

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.fallstrom.basis import append_gold, read_gold
from src.core import llm as llm_mod
from src.core import messages as m
from src.core.bus import DELAYED, EVENTS
from src.core.engine import HB_KEY
from src.core.messages import Event, Task
from tests.conftest import wait_for

GEN = "gen-ueberweisung-diktat"
TAG_S = 86400.0
UEB_SCHRITTE = [
    "0:intake-klassifizierer",
    "1:ds-pii-scanner",
    "2:ueb-parser",
    "3:ueb-vollstaendigkeit",
    "4:ueb-facharzt-matcher",
    "5:krit-ueberweisung",
    "6:ds-policy-pruefer",
    "7:ueb-versand-kim-mock",
    "8:ueb-befund-ruecklauf",
]
BRIEF_SCHRITTE = [
    "0:intake-klassifizierer",
    "1:ds-pii-scanner",
    "2:brief-diktat-struktur",
    "3:brief-icd-vorschlag",
    "4:brief-medikation-abgleich",
    "5:brief-entwurf",
    "6:brief-plausi",
    "7:krit-arztbrief",
    "8:ds-policy-pruefer",
    "9:brief-freigabe-queue",
]


async def schnell(ctx, monkeypatch=None) -> None:
    """Viele Mock-Aufrufe: Kern-Grenze 5/s im Testcode anheben (CLAUDE.md, F24). Im Netz regelt der
    Agent `rate-limiter` die Rate sonst wieder auf 5/s zurück; seine Obergrenzen werden deshalb nur
    für den Test angehoben (der Limiter ist nicht Prüfgegenstand)."""
    if monkeypatch is not None:
        from src.agents.betrieb import rate_limiter

        monkeypatch.setattr(rate_limiter, "RATE_MAX", 100000.0)
        monkeypatch.setattr(rate_limiter, "BURST_KERN_MAX", 1000000.0)
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def status(ctx, case_id: str) -> str | None:
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


def schritt(ctx, case_id: str) -> str:
    state = ctx.store.get_case_state(case_id)
    return state["step_id"] if state else ""


def vor(ctx, tage: float) -> None:
    """Stellt die simulierte Uhr von Hand vor."""
    ctx.clock.sim_anchor += tage * TAG_S


async def engine_takte(ctx, anzahl: int = 3) -> None:
    for _ in range(anzahl):
        alt = await ctx.redis.get(HB_KEY)

        async def anders(alt=alt) -> bool:
            return await ctx.redis.get(HB_KEY) != alt

        await wait_for(anders, max_s=20)


async def ruhig(ctx, takte: int = 3) -> None:
    """Wartet, bis nach `takte` Engine-Takten kein Auftrag und kein Ereignis mehr unterwegs ist."""
    for _ in range(2):
        await engine_takte(ctx, takte)

        async def leer() -> bool:
            return await ctx.max_backlog() == 0

        await wait_for(leer, max_s=60)


async def events(ctx, case_id: str) -> list[Event]:
    rows = await ctx.redis.xrange(EVENTS)
    alle = [Event.model_validate_json(fields["data"]) for _id, fields in rows]
    return [e for e in alle if e.case_id == case_id]


async def zurueckgestellt(ctx, case_id: str | None = None) -> list[Task]:
    roh = await ctx.redis.zrange(DELAYED, 0, -1)
    tasks = [Task.model_validate(json.loads(eintrag)["task"]) for eintrag in roh]
    return [t for t in tasks if case_id is None or t.case_id == case_id]


async def entscheide(ctx, case_id: str, entscheidung: str) -> None:
    case = ctx.store.get_case(case_id)
    await ctx.bus.publish(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="",
            step="",
            type=m.REVIEW_DECIDED,
            agent="test",
            data={"entscheidung": entscheidung, "von": "pruefer-b26"},
            ts_sim=ctx.clock.now(),
            ts_real=time.time(),
        )
    )


async def kommando(ctx, case_id: str, command: str) -> None:
    case = ctx.store.get_case(case_id)
    await ctx.bus.publish(
        Event(
            case_id=case_id,
            trace_id=case["trace_id"],
            playbook="",
            step="",
            type=m.ORCHESTRATOR_COMMAND,
            agent="test",
            data={"command": command, "grund": "Prüfung B26"},
            ts_sim=ctx.clock.now(),
            ts_real=time.time(),
        )
    )


def offen(ctx, case_id: str) -> list[dict]:
    return ctx.store.query("SELECT * FROM human_review WHERE case_id=? AND status='offen'", (case_id,))


def generator(ctx):
    return gen_mod.AGENT(ctx, ctx.registry.get(GEN))


async def einspeisen(ctx, nummern) -> dict[str, dict[str, Any]]:
    """Baut die Generator-Fälle `nummern`, schreibt das Gold wie der Generator und legt die Fälle an.
    Gibt das Gold zurück, gelesen mit `read_gold` (Soll und Marker liest nur der Test)."""
    gen = generator(ctx)
    for index in nummern:
        entwurf = await gen.build(index, gen.rng_for(index))
        case_id = gen.case_id_for(index)
        append_gold(
            ctx.settings.gold_path,
            {
                "case_id": case_id,
                "type": entwurf.case_type,
                "generator": gen.name,
                "index": index,
                "synthetisch": True,
                "soll": entwurf.soll,
                "marker": entwurf.marker,
                "created_sim": ctx.clock.iso(),
            },
        )
        await ctx.new_case(entwurf.case_type, entwurf.payload, source=gen.name, case_id=case_id)
    return read_gold(ctx.settings.gold_path)


def ergebnisse_als_text(ctx, case_id: str) -> str:
    """Alle gespeicherten Schritt-Ergebnisse und Notizen eines Falls als ein Text (für die PII-Suche)."""
    teile = []
    for step in ctx.store.get_steps(case_id):
        teile.append(json.dumps(step["result"], ensure_ascii=False))
        teile.append(step["note"] or "")
    return "\n".join(teile)


def ersatz_modell(monkeypatch, agent: str, handler) -> None:
    """Überschreibt den Mock-Handler eines Agenten für die Dauer des Tests (Ersatz-Modell)."""
    _modul_laden(agent)
    monkeypatch.setitem(llm_mod._MOCKS, agent, handler)


def _modul_laden(agent: str) -> None:
    """Der Mock eines Agenten wird beim Import seines Moduls registriert. Ohne den Import vorab würde
    ein später Import das Ersatz-Modell wieder überschreiben."""
    import importlib

    gruppe = "arztbrief" if agent.startswith("brief-") else "ueberweisung"
    importlib.import_module(f"src.agents.{gruppe}.{agent.replace('-', '_')}")


def original_mock(agent: str):
    _modul_laden(agent)
    return llm_mod._MOCKS[agent]


def ueberweisung(**felder: Any) -> dict[str, Any]:
    """Eigene, vollständige synthetische Überweisung (Kardiologie); einzelne Felder überschreibbar.
    Ein Wert `None` entfernt das Feld."""
    payload: dict[str, Any] = {
        "synthetisch": True,
        "dokument": "ueberweisung",
        "pseudonym": "SYN-P-900001",
        "geschlecht": "w",
        "geburtsjahr": 1960,
        "ziel_fachrichtung": "Kardiologie",
        "zuweiser": "Synthetische Hausarztpraxis 07",
        "diagnose": "Bluthochdruck, im Diktat nicht genauer beschrieben",
        "fragestellung": "Kardiologische Abklärung erbeten",
        "vorbefunde": "Labor vom Vormonat ohne Auffälligkeiten",
        "medikation": "Synthopril 5 mg 1-0-0",
        "dringlichkeit": "routine",
        "freitext": (
            "Guten Tag,\nich überweise die Patientin mit Luftnot bei Belastung seit einigen Wochen.\n"
            "Kardiologische Abklärung erbeten.\nMit kollegialen Grüßen, Synthetische Hausarztpraxis 07"
        ),
        "eingang_sim": "2026-01-05T08:00:00+00:00",
    }
    for name, wert in felder.items():
        if wert is None:
            payload.pop(name, None)
        else:
            payload[name] = wert
    return payload


def diktat(freitext: str, geschlecht: str = "w", **kopf: Any) -> dict[str, Any]:
    """Eigenes synthetisches Diktat mit Kopfdaten wie beim Generator."""
    return {
        "synthetisch": True,
        "dokument": "diktat",
        "pseudonym": "SYN-P-900002",
        "geschlecht": geschlecht,
        "geburtsjahr": 1958,
        "kopfdaten": {
            "fachrichtung_code": "KARD",
            "fachrichtung": "Kardiologie",
            "absender": "Synthetische Facharztpraxis 03",
            "empfaenger": "Synthetische Hausarztpraxis 07",
            "diktat_kennung": "DIK-900002",
            "sprache": "de",
            **kopf,
        },
        "freitext": freitext,
        "eingang_sim": "2026-01-05T08:00:00+00:00",
    }


GENERATOR_DIKTAT = (
    "Diktat Kardiologie Punkt neuer Absatz\n"
    "Anamnese Doppelpunkt Die Patientin stellt sich vor mit Luftnot bei Belastung seit einigen Wochen Punkt neuer Absatz\n"
    "Befund Doppelpunkt Herztöne rein, Puls regelmäßig, keine Schwellung der Beine Punkt neuer Absatz\n"
    "Diagnose Doppelpunkt Bluthochdruck, im Diktat nicht genauer beschrieben Punkt neuer Absatz\n"
    "Therapie Doppelpunkt Medikation Synthopril 5 mg 1-0-0 Komma Medikation Mustatin 20 mg 0-0-1 Punkt neuer Absatz\n"
    "Empfehlung Doppelpunkt Kontrolle in vier Wochen Punkt neuer Absatz\n"
    "Ende des Diktats Punkt"
)


async def kette(
    ctx,
    typ: str,
    payload: dict[str, Any],
    case_id: str,
    bis: str | None = None,
    ab: str | None = None,
    vorab: dict[str, dict[str, Any]] | None = None,
):
    """Führt die Schritte des Playbooks der Reihe nach mit den echten Agentenklassen aus (ohne Engine)
    und speichert die Ergebnisse wie die Plattform. Endet beim ersten Ausgang ungleich `ok`, bei `Defer`
    oder nach dem Agenten `bis`. `ab` überspringt die Schritte davor. Gibt {agent: StepResult} zurück."""
    from src.core.agent import Defer
    from src.core.registry import resolve_class

    ctx.store.create_case(case_id, typ, f"trace-{case_id}", payload, ctx.clock.now(), "b26")
    schritte = UEB_SCHRITTE if typ == "ueberweisung" else BRIEF_SCHRITTE
    aus: dict[str, Any] = {}
    for sid in schritte:  # `vorab`: von Hand gesetzte Ergebnisse früherer Schritte ({agent: daten})
        name = sid.split(":", 1)[1]
        if vorab and name in vorab:
            ctx.store.save_step(
                case_id, sid, name, "ok", vorab[name], finished_sim=ctx.clock.now(), note="b26"
            )
    laeuft = ab is None
    for sid in schritte:
        name = sid.split(":", 1)[1]
        if not laeuft:
            laeuft = name == ab
            if not laeuft:
                continue
        spec = ctx.registry.get(name)
        klasse, _stub = resolve_class(spec)
        agent = klasse(ctx, spec)
        await agent.setup()  # Platzhalter-Agenten (Kritiker) registrieren hier ihren Mock
        task = Task(
            case_id=case_id,
            trace_id=f"trace-{case_id}",
            playbook=f"{typ}_standard",
            step=sid,
            agent=name,
            payload={},
            created_sim=ctx.clock.now(),
        )
        try:
            result = await agent.handle(task)
        except Defer as warten:
            aus[name] = warten
            break
        if agent.output_model is not None:
            result.data = agent.output_model.model_validate(result.data).model_dump(mode="json")
        ctx.store.save_step(
            case_id, sid, name, result.outcome, result.data, finished_sim=ctx.clock.now(), note=result.note
        )
        aus[name] = result
        if result.outcome != "ok" or name == bis:
            break
    return aus
