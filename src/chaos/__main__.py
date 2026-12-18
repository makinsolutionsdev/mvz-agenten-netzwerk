"""Chaos-Test gegen das laufende Mock-Netz: `python -m src.chaos` (aufgerufen von `make chaos`).

Umgebungsvariablen:
  CHAOS_MINUTES    Dauer der Störungen in Minuten (Standard 10)
  CHAOS_SEED       Seed für den Plan (Standard: Uhrzeit; steht im Bericht)
  CHAOS_SETTLE_S   Beruhigungszeit höchstens, in Sekunden (Standard 180)
  CHAOS_SABOTAGE   `verlust`: löscht am Ende der Störungen einen Auftrag; der Lauf muss dann scheitern
  CHAOS_REPORT_DIR Zielordner des Berichts (Standard `docs/`)
  CHAOS_COMMIT     Stand des Codes, gesetzt von `make chaos`; steht im Bericht.
                   -dirty: Code im Arbeitsbaum weicht vom Commit ab (Prüfung über make, ohne docs/ und STAND/README/CLAUDE; auch neue, unversionierte Dateien)

Rückgabewert 0 = bestanden, 1 = nicht bestanden oder abgebrochen (Netz nicht im Mock, nicht bereit).
Der Bericht landet in `docs/chaos-report.md` und `.json`; ein Sabotage-Lauf schreibt
`docs/chaos-report.sabotage.*`, damit er den Bericht des echten Laufs nicht überschreibt.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time

from src.chaos import bericht
from src.chaos.ablauf import fuehre_aus, plane
from src.chaos.vorbedingung import warte_auf_netz
from src.core.config import ROOT
from src.core.runner import build_context

SABOTAGEN = ("", "verlust")


def parameter_aus_umgebung(env=os.environ) -> dict:
    seed_roh = (env.get("CHAOS_SEED") or "").strip()
    sabotage = (env.get("CHAOS_SABOTAGE") or "").strip().lower()
    if sabotage not in SABOTAGEN:
        raise ValueError(f"CHAOS_SABOTAGE kennt nur 'verlust', nicht {sabotage!r}")
    minuten = float(env.get("CHAOS_MINUTES") or 10)
    settle = float(env.get("CHAOS_SETTLE_S") or 180)
    if not 0 < minuten <= 240 or not 0 < settle <= 3600:
        raise ValueError("CHAOS_MINUTES muss in (0, 240] liegen, CHAOS_SETTLE_S in (0, 3600]")
    return {
        "chaos_minutes": minuten,
        "chaos_seed": int(seed_roh) if seed_roh else int(time.time()),
        "seed_aus_uhrzeit": not seed_roh,
        "chaos_settle_s": settle,
        "chaos_sabotage": sabotage,
        "commit": (env.get("CHAOS_COMMIT") or "").strip(),
    }


async def main() -> int:
    try:
        parameter = parameter_aus_umgebung()
    except ValueError as exc:
        print(f"ABBRUCH: {exc}", file=sys.stderr)
        return 1
    ctx = await build_context()
    ok, grund = await warte_auf_netz(ctx)
    if not ok:
        print(f"ABBRUCH, kein Bericht geschrieben: {grund}", file=sys.stderr)
        return 1
    print(f"Vorbedingung erfüllt: {grund}")
    plan = plane(parameter["chaos_seed"], parameter["chaos_minutes"] * 60, ctx.registry)
    print(f"Plan (Seed {plan.seed}): {plan.as_dict()}")
    lauf = await fuehre_aus(
        ctx, plan, settle_max_s=parameter["chaos_settle_s"], sabotage=parameter["chaos_sabotage"]
    )
    daten = bericht.als_dict(lauf, parameter, grund)
    name = "chaos-report.sabotage" if parameter["chaos_sabotage"] else "chaos-report"
    pfad_md, pfad_json = bericht.schreibe(
        daten, os.environ.get("CHAOS_REPORT_DIR") or str(ROOT / "docs"), name
    )
    for pruefung in lauf.pruefungen:
        print(
            f"Prüfung {pruefung.nr} ({pruefung.name}): {'bestanden' if pruefung.bestanden else 'NICHT BESTANDEN'}"
        )
        for befund in pruefung.befunde[:5]:
            print(f"  - {befund}")
    print(f"Bericht: {pfad_md} und {pfad_json}")
    print(f"Gesamturteil: {'bestanden' if lauf.bestanden else 'NICHT BESTANDEN'}")
    return 0 if lauf.bestanden else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
