"""Gemeinsame Bausteine der Netz-Prüfungen von B25: Generator-Fälle durch das ganze Netz schicken (Mock),
Modellaufrufe mitschneiden und danach alle Ablagen nach den PII-Werten aus dem Gold durchsuchen.

Das Gold wird nur zum Vergleichen gelesen; die Agenten sehen es nie.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Any

from src.agents.fallstrom.basis import read_gold
from src.core.bus import EVENTS
from src.core.registry import resolve_class
from tests.conftest import wait_for

RUHE = (
    "abgeschlossen",
    "abgebrochen",
    "wartet_auf_freigabe",
    "wartet_auf_rueckfrage",
    "eskaliert",
    "blockiert",
    "ohne_playbook",
)
POLICY = "ds-policy-pruefer"
SCANNER = "ds-pii-scanner"
QUELLEN = ("ueb-parser", "ueb-facharzt-matcher", "brief-entwurf")


async def schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


def agent(ctx, name: str):
    cls, stub = resolve_class(ctx.registry.get(name))
    return cls(ctx, ctx.registry.get(name))


class Mitschnitt:
    """Hängt sich vor `ctx.llm.call` und merkt sich je Aufruf, was an das Modell ginge."""

    def __init__(self, ctx) -> None:
        self.aufrufe: list[dict[str, Any]] = []
        self._original = ctx.llm.call

        async def call(**kwargs):
            self.aufrufe.append(
                {
                    "agent": kwargs.get("agent"),
                    "case_id": kwargs.get("case_id", ""),
                    "system": kwargs.get("system", ""),
                    "instruction": kwargs.get("instruction", ""),
                    "knowledge": kwargs.get("knowledge", ""),
                    "case_data": dict(kwargs.get("case_data") or {}),
                    "kwargs": sorted(kwargs),
                }
            )
            return await self._original(**kwargs)

        ctx.llm.call = call


def status(ctx, case_id: str) -> str | None:
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


def fertig(ctx, case_id: str) -> bool:
    """Der Fall ruht, oder er wartet nur noch auf den simulierten Befundrücklauf (Versand ist gelaufen)."""
    if status(ctx, case_id) in RUHE:
        return True
    return any(s["agent"] == "ueb-versand-kim-mock" for s in ctx.store.get_steps(case_id))


async def warte_auf(ctx, ids: list[str], max_s: float = 240.0) -> None:
    await wait_for(lambda: all(fertig(ctx, case_id) for case_id in ids), max_s=max_s, interval=0.1)
    # Audit-Logger und Ereignisstrom nachziehen lassen: warten, bis sich die Zahl der Audit-Zeilen nicht mehr ändert.
    letzte = {"n": -1, "seit": time.monotonic()}

    def ruhig() -> bool:
        n = ctx.store.one("SELECT COUNT(*) AS n FROM audit")["n"]
        if n != letzte["n"]:
            letzte.update(n=n, seit=time.monotonic())
            return False
        return time.monotonic() - letzte["seit"] > 0.6

    await wait_for(ruhig, max_s=30.0, interval=0.1)


async def erzeuge(ctx, generator: str, anzahl: int) -> list[str]:
    gen = agent(ctx, generator)
    ids = [await gen.generate_one() for _ in range(anzahl)]
    assert all(ids) and len(set(ids)) == anzahl
    return ids


def pii_werte(soll: dict[str, Any]) -> list[tuple[str, str]]:
    """(Art, Wert) aus `soll.pii`; für Namen zusätzlich jeder Namensteil ab vier Zeichen als Art `namensteil`."""
    werte: list[tuple[str, str]] = []
    for eintrag in soll.get("pii") or []:
        art, wert = eintrag["art"], eintrag["wert"]
        werte.append((art, wert))
        if art == "name":
            werte += [("namensteil", teil) for teil in re.split(r"[\s,]+", wert) if len(teil) >= 4]
    return werte


def _enthaelt(text: str, wert: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(wert)}(?!\w)", text) is not None


async def ablagen(ctx, case_id: str) -> dict[str, str]:
    """Alles, was zu einem Fall außerhalb des `payload` gespeichert oder gemeldet wurde, als {Ablage: Text}."""
    orte: dict[str, str] = {}
    for step in ctx.store.get_steps(case_id):
        orte[f"steps.result[{step['agent']}]"] = (
            json.dumps(step["result"], ensure_ascii=False)
            if not isinstance(step["result"], str)
            else step["result"]
        )
        orte[f"steps.note[{step['agent']}]"] = step["note"] or ""
    rows = await ctx.redis.xrange(EVENTS)
    orte["events"] = "\n".join(
        f["data"]
        for _id, f in rows
        if f'"case_id":"{case_id}"' in f["data"] or f'"case_id": "{case_id}"' in f["data"]
    )
    for tabelle, spalten in (
        ("audit", "detail || ' ' || action"),
        ("llm_calls", "error"),
        ("human_review", "reason || ' ' || summary || ' ' || decision_note"),
        ("dead_letter", "reason || ' ' || payload"),
        ("case_state", "detail"),
    ):
        zeilen = ctx.store.query(f"SELECT {spalten} AS t FROM {tabelle} WHERE case_id=?", (case_id,))  # noqa: S608
        orte[tabelle] = "\n".join(z["t"] or "" for z in zeilen)
    return orte


async def lauf(ctx, n_termin: int, n_ueb: int, n_abr: int, max_s: float = 240.0) -> dict[str, Any]:
    """Schickt Generator-Fälle durch das Netz und sammelt alles für die Auswertung."""
    await schnell(ctx)
    mitschnitt = Mitschnitt(ctx)
    ids: list[str] = []
    for generator, anzahl in (
        ("gen-termin", n_termin),
        ("gen-ueberweisung-diktat", n_ueb),
        ("gen-abrechnung", n_abr),
    ):
        if anzahl:
            ids += await erzeuge(ctx, generator, anzahl)
    await warte_auf(ctx, ids, max_s)
    gold = read_gold(ctx.settings.gold_path)
    faelle = {}
    for case_id in ids:
        case = ctx.store.get_case(case_id)
        faelle[case_id] = {
            "type": case["type"],
            "payload": case["payload"],
            "soll": gold[case_id]["soll"],
            "marker": gold[case_id].get("marker", []),
            "status": status(ctx, case_id),
            "steps": ctx.store.get_steps(case_id),
            "results": ctx.store.get_results(case_id),
            "ablagen": await ablagen(ctx, case_id),
        }
    return {"faelle": faelle, "aufrufe": mitschnitt.aufrufe}


def lecks_in_ablagen(daten: dict[str, Any]) -> Counter:
    """Zählt je (Ablage, Art), in wie vielen Fällen ein PII-Wert aus dem Gold wörtlich steht."""
    zaehler: Counter = Counter()
    for fall in daten["faelle"].values():
        werte = pii_werte(fall["soll"])
        for ort, text in fall["ablagen"].items():
            for art in {art for art, wert in werte if _enthaelt(text, wert)}:
                zaehler[(ort, art)] += 1
    return zaehler


def lecks_im_modellaufruf(daten: dict[str, Any]) -> dict[str, Counter]:
    """Je Agent: in wie vielen Aufrufen stand ein PII-Wert aus dem Gold in case_data, system oder instruction."""
    je_agent: dict[str, Counter] = {}
    for aufruf in daten["aufrufe"]:
        fall = daten["faelle"].get(aufruf["case_id"])
        if fall is None:
            continue
        z = je_agent.setdefault(aufruf["agent"], Counter())
        z["aufrufe"] += 1
        werte = [wert for art, wert in pii_werte(fall["soll"]) if art != "namensteil"]
        if not werte:
            continue
        z["aufrufe_mit_pii_im_soll"] += 1
        daten_text = "\n".join(str(v) for v in aufruf["case_data"].values())
        z["case_data"] += any(_enthaelt(daten_text, w) for w in werte)
        z["system"] += any(_enthaelt(aufruf["system"], w) for w in werte)
        z["instruction"] += any(_enthaelt(aufruf["instruction"], w) for w in werte)
    return je_agent


def policy_auswertung(daten: dict[str, Any]) -> dict[str, Any]:
    """Urteil des Policy-Prüfers je Falltyp, getrennt nach „PII-Wert aus dem Gold steht wirklich in den
    geprüften Ergebnissen“ (voller Wert) und „steht nicht darin“."""
    aus: dict[str, Any] = {"je_typ": {}, "falsch_abgelehnt": [], "durchgelassen": []}
    for case_id, fall in daten["faelle"].items():
        ergebnis = fall["results"].get(POLICY)
        if ergebnis is None:
            continue
        geprueft = json.dumps({q: fall["results"].get(q) for q in QUELLEN}, ensure_ascii=False)
        volle = [(art, wert) for art, wert in pii_werte(fall["soll"]) if art != "namensteil"]
        wirklich = sorted({art for art, wert in volle if _enthaelt(geprueft, wert)})
        z = aus["je_typ"].setdefault(fall["type"], Counter())
        z["geprueft"] += 1
        z["ok" if ergebnis["ok"] else "reject"] += 1
        z["injection_verdacht"] += bool(ergebnis.get("injection_verdacht"))
        if wirklich:
            z["mit_pii_im_ergebnis"] += 1
            if ergebnis["ok"]:
                aus["durchgelassen"].append((case_id, wirklich))
        elif not ergebnis["ok"]:
            z["reject_ohne_pii_wert"] += 1
            aus["falsch_abgelehnt"].append((case_id, ergebnis["ueberfluessig"]))
    return aus
