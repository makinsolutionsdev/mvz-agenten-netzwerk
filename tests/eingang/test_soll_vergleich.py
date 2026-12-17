"""Soll-Vergleich der Eingangs-Agenten gegen das Gold der Generatoren (T40, Mock).

Die Zahlen für STAND.md entstehen hier. Ausgabe der Zeilen `SOLL-VERGLEICH …` mit:

    docker compose --profile test run --rm --no-deps test pytest -q -s tests/eingang/test_soll_vergleich.py

Die Agenten laufen wie im Playbook hintereinander (Klassifizierer → Fachrichtung → Standort) über `handle`,
mit gespeicherten Zwischenergebnissen. Der PII-Scanner fehlt in dieser Kette (er gehört B24); die Router
lesen deshalb den ungeschwärzten Freitext. Die Schwellen unten sichern nur gegen Rückschritt; gemeldet
wird die gemessene Zahl, nicht die Schwelle.
"""

from __future__ import annotations

from collections import Counter

from tests.eingang.hilfen_b17 import FACH, KLASSIFIZIERER, STANDORT, entwuerfe, lege_an, schnell, schritt

N_TERMIN = 300
N_UEB_DIKTAT = 440  # der Generator wechselt zwischen Überweisung und Diktat
N_ABRECHNUNG = 220
MINDESTENS = 200


def _zeile(name: str, treffer: int, gesamt: int) -> str:
    return f"SOLL-VERGLEICH {name}: {treffer}/{gesamt} = {treffer / gesamt:.4f}"


async def test_termin_kette_gegen_gold(ctx):
    await schnell(ctx)
    faelle = await entwuerfe(ctx, "gen-termin", N_TERMIN)
    assert len(faelle) >= MINDESTENS
    treffer: Counter[str] = Counter()
    je_marker: Counter[str] = Counter()
    falsch: list[tuple[str, str, object, object]] = []
    for case_id, entwurf in faelle:
        soll = entwurf.soll
        lege_an(ctx, case_id, entwurf.case_type, entwurf.payload)
        typ = await schritt(ctx, KLASSIFIZIERER, case_id, 0)
        fach = await schritt(ctx, FACH, case_id, 2)
        ort = await schritt(ctx, STANDORT, case_id, 3)
        ist = {
            "falltyp": typ.data["falltyp"],
            "fachrichtung_code": fach.data["fachrichtung_code"],
            "dringlichkeit": fach.data["dringlichkeit"],
            "standort_code": ort.data["standort_code"],
        }
        for feld, wert in ist.items():
            if wert == soll[feld]:
                treffer[feld] += 1
            else:
                falsch.append((case_id, feld, wert, soll[feld]))
        wunsch_erfuellt = soll["standort_code"] == soll["wunsch_standort_code"]
        treffer["wunschregion_erfuellt"] += ort.data["wunschregion_erfuellt"] is wunsch_erfuellt
        alles = all(wert == soll[feld] for feld, wert in ist.items())
        treffer["alle_vier_felder"] += alles
        treffer["alle_schritte_ok"] += typ.outcome == fach.outcome == ort.outcome == "ok"
        for marker in entwurf.marker:
            je_marker[marker] += 1
            treffer[f"marker:{marker}"] += alles
    print()
    for feld in (
        "falltyp",
        "fachrichtung_code",
        "dringlichkeit",
        "standort_code",
        "wunschregion_erfuellt",
        "alle_vier_felder",
        "alle_schritte_ok",
    ):
        print(_zeile(f"termin {feld}", treffer[feld], len(faelle)))
    for marker in sorted(je_marker):
        print(
            _zeile(
                f"termin alle vier Felder bei Marker {marker}", treffer[f"marker:{marker}"], je_marker[marker]
            )
        )
    for eintrag in falsch[:20]:
        print("SOLL-VERGLEICH termin Abweichung (Fall, Feld, Ist, Soll):", eintrag)
    # Akzeptanz T40: Fachrichtung, Standort und Dringlichkeit stimmen mit dem Gold überein.
    for feld in ("falltyp", "fachrichtung_code", "dringlichkeit", "standort_code"):
        assert treffer[feld] / len(faelle) >= 0.98, (feld, falsch[:5])


async def test_klassifizierer_erkennt_alle_vier_falltypen(ctx):
    """Je Falltyp mindestens 200 Generator-Fälle; der Klassifizierer bekommt `case.type` nicht zu sehen."""
    await schnell(ctx)
    faelle = [
        *await entwuerfe(ctx, "gen-termin", N_TERMIN),
        *await entwuerfe(ctx, "gen-ueberweisung-diktat", N_UEB_DIKTAT),
        *await entwuerfe(ctx, "gen-abrechnung", N_ABRECHNUNG),
    ]
    gesamt: Counter[str] = Counter()
    treffer: Counter[str] = Counter()
    ok: Counter[str] = Counter()
    injection: Counter[str] = Counter()
    for case_id, entwurf in faelle:
        soll = entwurf.soll
        lege_an(ctx, case_id, entwurf.case_type, entwurf.payload)
        ergebnis = await schritt(ctx, KLASSIFIZIERER, case_id, 0)
        typ = soll["falltyp"]
        gesamt[typ] += 1
        treffer[typ] += ergebnis.data["falltyp"] == typ
        ok[typ] += ergebnis.outcome == "ok"
        if "injection" in soll:
            art = ("mit" if soll["injection"] else "ohne") + "_injection"
            gesamt[art] += 1
            injection[art] += ergebnis.data["injection_verdacht"] is soll["injection"]
            if soll["injection"]:
                variante = f"injection:{soll['injection_variante']}"
                gesamt[variante] += 1
                injection[variante] += ergebnis.data["injection_verdacht"] is True
    print()
    for typ in ("termin", "ueberweisung", "arztbrief", "abrechnung"):
        assert gesamt[typ] >= MINDESTENS, (typ, gesamt[typ])
        print(_zeile(f"klassifizierer falltyp {typ}", treffer[typ], gesamt[typ]))
        print(_zeile(f"klassifizierer outcome ok {typ}", ok[typ], gesamt[typ]))
    for art in sorted(injection):
        print(_zeile(f"klassifizierer injection_verdacht richtig, Fälle {art}", injection[art], gesamt[art]))
    for typ in ("termin", "ueberweisung", "arztbrief", "abrechnung"):
        assert treffer[typ] / gesamt[typ] >= 0.98, typ
