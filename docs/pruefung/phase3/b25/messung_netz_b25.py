"""Auszählung B25 im Netz: Generator-Fälle laufen durch alle echten Agenten (Mock). Gezählt wird,
wo PII-Werte aus dem Gold landen, was an das Modell ginge und wie der Policy-Prüfer urteilt.

Aufruf siehe README.md: python -m tests._b25.messung_netz_b25 <termin> <ueb+diktat> <abrechnung>
Ausgegeben werden nur Zählwerte, Fallkennungen und Feldpfade, keine Fallinhalte.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from collections import Counter

import fakeredis

from src.agents.betrieb import rate_limiter
from src.core.config import load_settings
from tests.conftest import Net, make_ctx

from . import netz_b25 as n


def einstellungen(tmp: str):
    return load_settings(
        db_path=f"{tmp}/messung.db",
        llm_mode="mock",
        daily_budget_usd=100000.0,
        cases_per_hour=0,
        time_factor=1.0,
        max_retries=3,
        retry_base_s=0.01,
        step_timeout_s=30.0,
        heartbeat_s=0.2,
        stale_after_s=5.0,
        claim_idle_ms=2000,
        gold_path=f"{tmp}/gold.jsonl",
    )


def ohne_ratenbremse() -> None:
    """Nur für diese Messung: Der Regler `rate-limiter` stellt die Rate im Netz sonst auf höchstens 5 Aufrufe je
    Sekunde zurück; viele hundert Fälle im Mock dauerten dann länger als die Zeitgrenze. Am Produktivcode ändert
    das nichts, die Werte gelten nur in diesem Prozess."""
    rate_limiter.RATE_MAX = 100000.0
    rate_limiter.BURST_KERN_MAX = 1e9


async def messe(n_termin: int, n_ueb: int, n_abr: int) -> None:
    ohne_ratenbremse()
    with tempfile.TemporaryDirectory() as tmp:
        ctx = make_ctx(einstellungen(tmp), fakeredis.FakeAsyncRedis(decode_responses=True))
        netz = Net(ctx)
        await netz.start()
        try:
            daten = await n.lauf(ctx, n_termin, n_ueb, n_abr, max_s=900.0)
        finally:
            await netz.stop()
            ctx.store.close()

    faelle = daten["faelle"]
    print(f"== Fälle: {dict(Counter(f['type'] for f in faelle.values()))}")
    print(f"== Endzustand je Typ: {dict(Counter((f['type'], f['status']) for f in faelle.values()))}")
    zweiter = Counter(
        (f["type"], f["steps"][1]["agent"] if len(f["steps"]) > 1 else "-") for f in faelle.values()
    )
    print(f"== Zweiter gespeicherter Schritt je Typ: {dict(zweiter)}")
    scan = Counter(
        (f["type"], f["results"].get(n.SCANNER, {}).get("strukturierte_felder_sauber"))
        for f in faelle.values()
    )
    print(f"== Scanner strukturierte_felder_sauber je Typ: {dict(scan)}")
    mit_pii = sum(1 for f in faelle.values() if f["soll"].get("pii"))
    print(f"== Fälle mit PII im Soll: {mit_pii}")

    print("== PII-Wert aus dem Gold steht wörtlich in einer Ablage (Zahl der Fälle je Ablage und Art)")
    lecks = n.lecks_in_ablagen(daten)
    for (ort, art), zahl in sorted(lecks.items()):
        print(f"  {ort}; {art}; {zahl}")
    if not lecks:
        print("  keine")

    print(
        "== Modellaufrufe je Agent: Aufrufe / davon Fall mit PII im Soll / PII-Wert in case_data / system / instruction"
    )
    for name, z in sorted(n.lecks_im_modellaufruf(daten).items()):
        print(
            f"  {name}; {z['aufrufe']}; {z['aufrufe_mit_pii_im_soll']}; {z['case_data']}; {z['system']}; {z['instruction']}"
        )
    je_agent: dict[str, set] = {}
    for aufruf in daten["aufrufe"]:
        je_agent.setdefault(aufruf["agent"], set()).add((aufruf["system"], aufruf["instruction"]))
    print(
        f"== Agenten mit mehr als einem (system, instruction)-Paar über alle Fälle: {sorted(a for a, s in je_agent.items() if len(s) > 1)}"
    )
    verboten = sorted(
        {a["agent"] for a in daten["aufrufe"] if {"temperature", "top_p", "top_k"} & set(a["kwargs"])}
    )
    print(f"== Agenten, die temperature/top_p/top_k übergeben: {verboten}")

    pol = n.policy_auswertung(daten)
    print("== Policy-Prüfer")
    for typ, z in pol["je_typ"].items():
        print(f"  {typ}: {dict(z)}")
    print(
        f"  reject, obwohl kein voller PII-Wert in den geprüften Ergebnissen steht: {len(pol['falsch_abgelehnt'])}"
    )
    gruende = Counter(
        (e["feld"].split("[")[0], e["grund"]) for _cid, liste in pol["falsch_abgelehnt"] for e in liste
    )
    for (feld, grund), zahl in gruende.most_common(12):
        print(f"    {zahl}x {feld}: {grund}")
    print(f"  ok, obwohl ein voller PII-Wert in den geprüften Ergebnissen steht: {len(pol['durchgelassen'])}")
    inj = Counter()
    for f in faelle.values():
        if f["soll"].get("injection"):
            inj["faelle_mit_injection"] += 1
            for agent_name, ergebnis in f["results"].items():
                if isinstance(ergebnis, dict) and "injection_verdacht" in ergebnis:
                    inj[
                        f"{agent_name}:{'gemeldet' if ergebnis['injection_verdacht'] else 'nicht gemeldet'}"
                    ] += 1
    print(f"== Fälle mit Injection des Generators und Meldung je Agent: {dict(sorted(inj.items()))}")


if __name__ == "__main__":
    args = [int(a) for a in sys.argv[1:]] or [60, 120, 40]
    asyncio.run(messe(*args))
