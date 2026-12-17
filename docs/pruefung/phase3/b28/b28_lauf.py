"""Ein gemeinsamer Laufzeit-Durchgang für die Proben des Audits B28 (T51).

Je Falltyp `JE_TYP` Fälle aus den echten Generatoren, jeder Fall in vier Varianten durch alle Schritte
seines Playbooks (Agent für Agent, ohne Engine, auch nach fail/reject):

- `a`     unverändert, Kontext A
- `b`     unverändert, frischer Kontext B, echte Uhr (`time.time`) um 400 Tage verstellt
- `frei`  Markierung nur im Freitext, Kontext A
- `marke` eigene Markierung an jedem Textblatt des Falls, Kontext A

Mitgeschnitten wird jeder `llm.call`; ein Wächter über Python-Audit-Ereignisse hält fest, wenn ein Agent
selbst eine Datei öffnet, eine Datenbank verbindet, ein Netz anspricht oder einen Prozess/Thread startet.
Der Durchgang läuft einmal je Testprozess (Mock-Modus, fakeredis, SQLite in einem Wegwerf-Ordner).
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import fakeredis

from . import b28_hilfen as h

JE_TYP = 10
VERSATZ_S = 400 * 86400.0


@dataclass
class Lauf:
    faelle: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = field(default_factory=list)
    faelle_b: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = field(default_factory=list)
    schritte: dict[tuple[str, str], list[h.Schritt]] = field(default_factory=dict)  # (Variante, Fall)
    typ: dict[str, str] = field(default_factory=dict)
    payload: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    aufrufe: dict[str, list[h.Aufruf]] = field(default_factory=dict)  # Variante → Aufrufe
    waechter: list[tuple[str, str, str]] = field(default_factory=list)

    def alle_schritte(self, *varianten: str) -> list[tuple[str, str, h.Schritt]]:
        return [
            (variante, fall, s)
            for (variante, fall), liste in self.schritte.items()
            if not varianten or variante in varianten
            for s in liste
        ]

    def alle_aufrufe(self) -> list[tuple[str, h.Aufruf]]:
        return [(v, a) for v, liste in self.aufrufe.items() for a in liste]


def neuer_ctx(name: str = "x"):
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    return h.baue_ctx(Path(tempfile.mkdtemp(prefix="b28-")), redis, name)


async def _variante(lauf: Lauf, ctx, zeit, variante: str, faelle, wandel) -> None:
    aufrufe = h.mitschneiden(ctx)
    for case_id, typ, payload, _soll in faelle:
        p = wandel(payload)
        lauf.typ[case_id] = typ
        lauf.payload[(variante, case_id)] = p
        with h.Waechter() as w:
            lauf.schritte[(variante, case_id)] = await h.durchlauf(
                ctx, zeit, case_id if variante in ("a", "b") else f"{case_id}-{variante}", typ, p
            )
        lauf.waechter += w.funde
    lauf.aufrufe[variante] = list(aufrufe)


async def _durchgang() -> Lauf:
    lauf = Lauf()
    ctx, zeit = neuer_ctx("a")
    await h.schnell(ctx)
    gen_aufrufe = h.mitschneiden(ctx)
    lauf.faelle = await h.entwuerfe_je_typ(ctx, JE_TYP)
    lauf.aufrufe["gen"] = list(gen_aufrufe)
    await _variante(lauf, ctx, zeit, "a", lauf.faelle, lambda p: p)
    await _variante(lauf, ctx, zeit, "frei", lauf.faelle, h.mit_marke_im_freitext)
    await _variante(lauf, ctx, zeit, "marke", lauf.faelle, h.mit_marke_ueberall)

    # Zweiter, frischer Kontext; die echte Uhr des Prozesses läuft 400 Tage vor.
    original = time.time
    time.time = lambda: original() + VERSATZ_S  # type: ignore[assignment]
    try:
        ctx_b, zeit_b = neuer_ctx("b")
        await h.schnell(ctx_b)
        lauf.faelle_b = await h.entwuerfe_je_typ(ctx_b, JE_TYP)
        await _variante(lauf, ctx_b, zeit_b, "b", lauf.faelle_b, lambda p: p)
    finally:
        time.time = original  # type: ignore[assignment]
    return lauf


@cache
def lauf() -> Lauf:
    return asyncio.run(_durchgang())


def einzeln(koroutine_fabrik):
    """Führt `await koroutine_fabrik(ctx, zeit)` in einem frischen Kontext aus (für gezielte Proben)."""

    async def _los():
        ctx, zeit = neuer_ctx("einzeln")
        await h.schnell(ctx)
        return await koroutine_fabrik(ctx, zeit)

    return asyncio.run(_los())
