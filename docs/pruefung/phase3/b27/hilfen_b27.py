"""Hilfen der Prüfung B27 (T50, Abrechnung). Nur Testcode; ändert keinen Produktivcode.

Zwei Wege, einen Fall prüfen zu lassen:
- `kette(ctx, payload)`: ruft `handle` der fünf Prüfer, von `abr-korrektur-vorschlag` und `abr-bericht` in
  der Reihenfolge des Playbooks und speichert die Ergebnisse wie die Engine (`save_step`). Schnell, ohne Bus.
- `ins_netz(...)` / `endzustand(...)`: der Fall läuft durch das ganze Netz (Fixture `net`).
"""

from __future__ import annotations

import copy
import itertools
from typing import Any

from src.core import llm as llm_modul
from src.core.messages import Task
from src.core.runner import resolve_class
from tests.conftest import wait_for

PRUEFER = (
    "abr-ebm-pruefer",
    "abr-diagnose-pflicht",
    "abr-doppelabrechnung",
    "abr-ausschluesse",
    "abr-alters-geschlecht",
)
KETTE = (*PRUEFER, "abr-korrektur-vorschlag", "abr-bericht")
LLM_AGENTEN = KETTE  # alle sieben rufen das Modell
SCHRITTE = (
    "intake-klassifizierer",
    "ds-pii-scanner",
    *PRUEFER,
    "abr-korrektur-vorschlag",
    "krit-abrechnung",
    "abr-bericht",
    "abr-quartals-aggregator",
)
ENDE = (
    "wartet_auf_freigabe",
    "eskaliert",
    "wartet_auf_rueckfrage",
    "abgeschlossen",
    "abgebrochen",
    "ohne_playbook",
)
TAG1, TAG2, TAG3 = "2025-10-06", "2025-10-20", "2025-11-03"
_laufend = itertools.count(1)


async def schnell(ctx) -> None:
    """Kern-Grenze 5 Aufrufe/s für Massentests anheben (CLAUDE.md)."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def zeile(ziffer: Any, datum: Any = TAG1, anzahl: Any = 1) -> dict[str, Any]:
    return {"ziffer": ziffer, "datum": datum, "anzahl": anzahl}


def fall(leistungen: list[Any], diagnosen: Any = (), **weitere: Any) -> dict[str, Any]:
    """Synthetischer Abrechnungsfall in der Form des Generators. Mann, Jahrgang 1970, Quartal 2025-Q4."""
    payload = {
        "synthetisch": True,
        "quartal": "2025-Q4",
        "fachrichtung_code": "HAUS",
        "standort_code": "S01",
        "geburtsjahr": 1970,
        "alter": 55,
        "geschlecht": "m",
        "leistungen": list(leistungen),
        "diagnosen": list(diagnosen) if isinstance(diagnosen, list | tuple) else diagnosen,
        "pseudonym": "SYN-P-ABR-990000",
        "freitext": "Abrechnung Quartal 2025-Q4, Behandlungsfall. Patient, 55 Jahre. Erfasste Ziffern laut Leistungserfassung.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
    }
    payload.update(weitere)
    return {k: v for k, v in payload.items() if v is not ...}  # `feld=...` lässt das Feld weg


def baue(ctx, name: str):
    cls, ist_stub = resolve_class(ctx.registry.get(name))
    assert not ist_stub, name
    return cls(ctx, ctx.registry.get(name))


async def schritt(ctx, name: str, case_id: str) -> dict[str, Any]:
    agent = baue(ctx, name)
    nummer = SCHRITTE.index(name)
    ergebnis = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="trace",
            playbook="abrechnung_quartal",
            step=f"{nummer}:{name}",
            agent=name,
        )
    )
    data = agent.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    ctx.store.save_step(
        case_id, f"{nummer}:{name}", name, ergebnis.outcome, data, finished_sim=ctx.clock.now()
    )
    return {"outcome": ergebnis.outcome, "data": data}


async def kette(
    ctx,
    payload: Any,
    *,
    ohne: tuple[str, ...] = (),
    ersetze: dict[str, Any] | None = None,
    agenten: tuple[str, ...] = KETTE,
) -> dict[str, dict]:
    """Lässt den Fall durch die Agenten laufen. `ohne`: Schritt fehlt ganz. `ersetze`: statt des Agenten
    wird dieses Ergebnis gespeichert (nachgestellter fehlerhafter Prüfer). Gibt `{agent: data}` zurück,
    zusätzlich `_case_id` und `_payload_vorher`."""
    case_id = f"B27-K{next(_laufend):05d}"
    assert ctx.store.create_case(
        case_id, "abrechnung", "trace", copy.deepcopy(payload), ctx.clock.now(), "b27"
    )
    for name in agenten:
        if name in ohne:
            continue
        if ersetze and name in ersetze:
            nummer = SCHRITTE.index(name)
            ctx.store.save_step(
                case_id, f"{nummer}:{name}", name, "ok", ersetze[name], finished_sim=ctx.clock.now()
            )
            continue
        await schritt(ctx, name, case_id)
    ergebnisse = dict(ctx.store.get_results(case_id))
    ergebnisse["_case_id"] = case_id
    ergebnisse["_payload_nachher"] = ctx.store.get_case(case_id)["payload"]
    return ergebnisse


def alle_funde(ergebnisse: dict[str, dict]) -> set[tuple[str, tuple[str, ...]]]:
    return {(f["art"], tuple(f["ziffern"])) for f in ergebnisse["abr-korrektur-vorschlag"]["fehler"]}


def abrechenbar(ergebnisse: dict[str, dict]) -> list[str]:
    return ergebnisse["abr-korrektur-vorschlag"]["korrekt_abrechenbar"]


# -- Netz --------------------------------------------------------------------------------------
def status(ctx, case_id: str) -> str | None:
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def ins_netz(ctx, payload: Any, case_id: str) -> str:
    return await ctx.new_case("abrechnung", copy.deepcopy(payload), "b27", case_id=case_id)


async def endzustand(ctx, case_id: str, max_s: float = 40.0) -> str:
    """Wartet auf einen Ruhezustand oder einen Dead Letter. Gibt den Status zurück ('dead_letter' wenn
    eine Nachricht des Falls dort liegt und der Fall nicht weiterläuft)."""

    def fertig():
        if status(ctx, case_id) in ENDE:
            return status(ctx, case_id)
        return None

    return await wait_for(fertig, max_s=max_s)


def dead_letters(ctx, case_id: str | None = None) -> list[dict]:
    rows = ctx.store.query("SELECT * FROM dead_letter")
    return [r for r in rows if case_id is None or case_id in str(r)]


# -- Ersatz-Modell -----------------------------------------------------------------------------
def modell(monkeypatch, name: str, antwort: Any) -> list[llm_modul.LLMRequest]:
    """Ersetzt den Mock-Handler eines Agenten. `antwort`: festes dict oder Funktion (original_dict, req) → dict.
    `None` lässt das Original antworten und zeichnet nur auf. Gibt die Liste der Anfragen zurück."""
    anfragen: list[llm_modul.LLMRequest] = []
    original = llm_modul._MOCKS[name]

    def handler(req: llm_modul.LLMRequest) -> Any:
        anfragen.append(req)
        if antwort is None:
            return original(req)
        if callable(antwort):
            return antwort(original(req), req)
        return antwort

    monkeypatch.setitem(llm_modul._MOCKS, name, handler)
    return anfragen


def anfrage_text(req: llm_modul.LLMRequest) -> str:
    """Alles, was mit der Anfrage ans Modell ginge (ohne das feste Regelwissen)."""
    return "\n".join([req.system, req.instruction, *req.case_data.values()])
