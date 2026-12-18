"""Dauerlauf ohne Eingriff gegen das laufende Mock-Netz: `python -m src.dauerlauf`.

Belegt die Definition of Done 2 des Auftrags („Alle 4 Playbooks laufen im Mock-Modus 1 h ohne Eingriff“).

Umgebungsvariablen:
  DAUERLAUF_MINUTES      Dauer des Beobachtungsfensters in Minuten (Standard 60, Bereich (0, 1440])
  DAUERLAUF_INTERVALL_S  Abstand der Stichproben in Sekunden (Standard 60, Bereich (0, 3600])
  DAUERLAUF_SETTLE_S     Beruhigungszeit am Ende höchstens, in Sekunden (Standard 180, Bereich (0, 3600])
  DAUERLAUF_REPORT_DIR   Zielordner des Berichts (Standard `docs/`)
  DAUERLAUF_COMMIT       Stand des Codes, gesetzt vom Make-Ziel; steht im Bericht.
                         -dirty: Code im Arbeitsbaum weicht vom Commit ab (Prüfung über make, ohne docs/ und
                         STAND/README/CLAUDE; auch neue, unversionierte Dateien)

Rückgabewert 0 = bestanden, 1 = nicht bestanden oder abgebrochen (ungültige Parameter, Netz läuft nicht,
nicht im Mock, nicht bereit). Bericht: `docs/dauerlauf-report.md` und `.json`.

Der Lauf greift nicht ein. Einzige Stelle, an der ein Schreibbefehl auch nur vorkommt: `build_context` setzt den
Anker der simulierten Uhr mit `SET NX`, falls er fehlt. Deshalb wird vorher geprüft, dass der Anker existiert
(sonst läuft kein Netz, Abbruch); `SET NX` ändert dann nichts.
"""

from __future__ import annotations

import asyncio
import math
import os
import sys

from src.chaos.vorbedingung import warte_auf_netz
from src.core.clock import ANCHOR_KEY
from src.core.config import ROOT, get_settings
from src.core.runner import build_context
from src.dauerlauf import bericht
from src.dauerlauf.ablauf import beobachte

GRENZEN = {
    "DAUERLAUF_MINUTES": (60.0, 1440.0),
    "DAUERLAUF_INTERVALL_S": (60.0, 3600.0),
    "DAUERLAUF_SETTLE_S": (180.0, 3600.0),
}


def _zahl(env, name: str) -> float:
    standard, hoechstens = GRENZEN[name]
    roh = (env.get(name) or "").strip()
    try:
        wert = float(roh) if roh else standard
    except ValueError:
        raise ValueError(f"{name} ist keine Zahl: {roh!r}") from None
    if not math.isfinite(wert) or not 0 < wert <= hoechstens:
        raise ValueError(f"{name} muss in (0, {hoechstens:g}] liegen, nicht {roh!r}")
    return wert


def parameter_aus_umgebung(env=os.environ) -> dict:
    return {
        "dauerlauf_minutes": _zahl(env, "DAUERLAUF_MINUTES"),
        "dauerlauf_intervall_s": _zahl(env, "DAUERLAUF_INTERVALL_S"),
        "dauerlauf_settle_s": _zahl(env, "DAUERLAUF_SETTLE_S"),
        "commit": (env.get("DAUERLAUF_COMMIT") or "").strip(),
    }


async def main() -> int:
    try:
        parameter = parameter_aus_umgebung()
    except ValueError as exc:
        print(f"ABBRUCH: {exc}", file=sys.stderr)
        return 1
    from redis.asyncio import Redis

    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    if not await redis.exists(ANCHOR_KEY):
        print(
            "ABBRUCH, kein Bericht geschrieben: Kein Anker der simulierten Uhr in Redis, es läuft kein Netz"
        )
        return 1
    ctx = await build_context(settings=settings, redis=redis)
    ok, grund = await warte_auf_netz(ctx)
    if not ok:
        print(f"ABBRUCH, kein Bericht geschrieben: {grund}", file=sys.stderr)
        return 1
    print(f"Vorbedingung erfüllt: {grund}")
    lauf = await beobachte(
        ctx,
        dauer_s=parameter["dauerlauf_minutes"] * 60,
        intervall_s=parameter["dauerlauf_intervall_s"],
        settle_s=parameter["dauerlauf_settle_s"],
    )
    daten = bericht.als_dict(lauf, parameter, grund, ctx.settings)
    pfad_md, pfad_json = bericht.schreibe(daten, os.environ.get("DAUERLAUF_REPORT_DIR") or str(ROOT / "docs"))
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
