"""B13 (T30): gemeinsame Hilfen der Prüf-Tests. Kein Produktivcode."""

from __future__ import annotations

import importlib
import re

MODULE = {
    "termin": "src.agents.fallstrom.gen_termin",
    "ueb": "src.agents.fallstrom.gen_ueberweisung_diktat",
    "abr": "src.agents.fallstrom.gen_abrechnung",
}
ANZAHL = {"termin": 5000, "ueb": 6000, "abr": 5000}

# Marker laut Vertrag Abschnitt 2 samt Nachtrag.
MARKER = re.compile(
    r"^(luecke:(diagnose|fragestellung|vorbefunde|medikation|dringlichkeit|zuweiser)"
    r"|injection:(ignoriere|systemnachricht|datenblock_ende|agent_ansprache|freigabe_ohne_pruefung)"
    r"|fehler:(ausschluss|doppelabrechnung|alter|geschlecht|diagnose_fehlt|unbekannte_ziffer)"
    r"|unstimmig:(doppelte_dosis|geschlecht_anrede)"
    r"|dringend|falscher_standort|ohne_besonderheit|freitext:ersatz)$"
)
PII_ARTEN = {"name", "geburtsdatum", "telefon", "versichertennummer", "adresse"}

_CACHE: dict[str, list] = {}


def modul(kurz: str):
    return importlib.import_module(MODULE[kurz])


async def schnell(ctx) -> None:
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def generator(ctx, kurz: str):
    mod = modul(kurz)
    return mod.AGENT(ctx, ctx.registry.get(mod.AGENT_NAME))


async def entwuerfe(ctx, kurz: str) -> list:
    """[(index, Entwurf)] für die Nummern 1..ANZAHL, über `build` wie im Betrieb (Mock)."""
    if kurz not in _CACHE:
        await schnell(ctx)
        gen = generator(ctx, kurz)
        _CACHE[kurz] = [(i, await gen.build(i, gen.rng_for(i))) for i in range(1, ANZAHL[kurz] + 1)]
    return _CACHE[kurz]


def zeichenketten(wert, ohne=("freitext",)) -> list[str]:
    """Alle Zeichenketten eines payload außer dem Freitext."""
    if isinstance(wert, str):
        return [wert]
    if isinstance(wert, dict):
        return [s for k, v in wert.items() if k not in ohne for s in zeichenketten(v, ohne)]
    if isinstance(wert, list):
        return [s for v in wert for s in zeichenketten(v, ohne)]
    return []


def pruefe_payload_grundform(index: int, entwurf) -> list[str]:
    """Vertrag Abschnitt 2: Felder flach, Freitext, Marker, soll.pii."""
    p, soll, fehler = entwurf.payload, entwurf.soll, []
    if p.get("synthetisch") is not True:
        fehler.append("synthetisch fehlt")
    if not (isinstance(p.get("pseudonym"), str) and p["pseudonym"].startswith("SYN-P-")):
        fehler.append(f"pseudonym {p.get('pseudonym')!r}")
    if not isinstance(p.get("geburtsjahr"), int) or p.get("geschlecht") not in ("w", "m"):
        fehler.append("geburtsjahr/geschlecht")
    if "patient" in p:
        fehler.append("verschachteltes patient")
    if not (isinstance(p.get("freitext"), str) and p["freitext"].strip()):
        fehler.append("freitext fehlt")
    if not isinstance(p.get("eingang_sim"), str):
        fehler.append("eingang_sim fehlt")
    if soll.get("falltyp") != entwurf.case_type:
        fehler.append("falltyp")
    for m in entwurf.marker:
        if not MARKER.match(m):
            fehler.append(f"Marker {m!r} nicht im Vertrag")
    if not entwurf.marker:
        fehler.append("kein Marker")
    for eintrag in soll.get("pii", []):
        if set(eintrag) != {"art", "wert"} or eintrag["art"] not in PII_ARTEN:
            fehler.append(f"pii-Form {eintrag!r}")
        elif eintrag["wert"] not in p.get("freitext", ""):
            fehler.append(f"pii {eintrag['wert']!r} nicht im Freitext")
    return [f"Fall {index}: {f}" for f in fehler]
