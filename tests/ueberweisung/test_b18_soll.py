"""T41: Soll-Vergleich von ueb-parser, ueb-vollstaendigkeit und ueb-facharzt-matcher über die Überweisungen
des Generators (Mock), dazu die Hilfen, die die drei Testdateien von B18 gemeinsam nutzen.

Die Zahlen für den STAND-Block druckt `test_messung_gegen_das_soll` als Zeilen „MESSUNG …“:

    docker compose --profile test run --rm --no-deps test pytest -q -s tests/ueberweisung/test_b18_soll.py

Alles im Mock-Modus. Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
"""

from __future__ import annotations

import importlib
from collections import Counter

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.core import messages as m
from src.core.messages import StepResult, Task

GENERATOR = "gen-ueberweisung-diktat"
FAELLE = 600  # ungerade Nummern Überweisung, gerade Nummern Diktat: 300 Überweisungen
KETTE = ("ueb-parser", "ueb-vollstaendigkeit", "ueb-facharzt-matcher")
PLAYBOOK = "ueberweisung_standard"


# -- Hilfen (auch für die anderen Testdateien von B18) ----------------------------------------
async def schnell(ctx) -> None:
    """Viele Mock-Aufrufe hintereinander; der Rate-Limiter (Standard 5/s) ist nicht der Prüfgegenstand."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def baue_agent(ctx, name: str):
    modul = importlib.import_module(f"src.agents.ueberweisung.{name.replace('-', '_')}")
    return modul.AGENT(ctx, ctx.registry.get(name))


def neuer_fall(ctx, payload: dict, case_id: str | None = None) -> str:
    case_id = case_id or m.new_id()[:16]
    assert ctx.store.create_case(case_id, "ueberweisung", m.new_id(), payload, ctx.clock.now(), "test")
    return case_id


def speichere(ctx, case_id: str, agent: str, data: dict, outcome: str = "ok") -> None:
    """Legt das Ergebnis eines früheren Schritts ab, so wie es `self.results(task)` später liefert."""
    assert ctx.store.save_step(case_id, f"x:{agent}", agent, outcome, data, finished_sim=ctx.clock.now())


async def schritt(ctx, name: str, case_id: str, agent=None) -> StepResult:
    """Ruft `handle` direkt, prüft das Ergebnis wie der Kern gegen `output_model` und speichert es."""
    agent = agent or baue_agent(ctx, name)
    task = Task(case_id=case_id, trace_id="t", playbook=PLAYBOOK, step=f"x:{name}", agent=name)
    ergebnis = await agent.handle(task)
    assert isinstance(ergebnis, StepResult)
    ergebnis.data = agent.output_model.model_validate(ergebnis.data).model_dump(mode="json")
    speichere(ctx, case_id, name, ergebnis.data, ergebnis.outcome)
    return ergebnis


async def kette(
    ctx, payload: dict, agenten: dict | None = None, bis: str = KETTE[-1]
) -> dict[str, StepResult]:
    """Parser → Vollständigkeit → Matcher für einen Fall, ohne Netz. Bricht nicht bei `fail` ab, damit
    jeder Agent gemessen werden kann."""
    case_id = neuer_fall(ctx, payload)
    ergebnisse = {}
    for name in KETTE:
        ergebnisse[name] = await schritt(ctx, name, case_id, (agenten or {}).get(name))
        if name == bis:
            break
    return ergebnisse


@pytest.fixture
async def ueberweisungen(ctx):
    """Die 300 Überweisungen unter den ersten 600 Entwürfen des Generators (direkt über `build`)."""
    await schnell(ctx)
    gen = gen_mod.AGENT(ctx, ctx.registry.get(GENERATOR))
    entwuerfe = [await gen.build(i, gen.rng_for(i)) for i in range(1, FAELLE + 1)]
    return [e for e in entwuerfe if e.case_type == "ueberweisung"]


@pytest.fixture
def agenten(ctx):
    return {name: baue_agent(ctx, name) for name in KETTE}


# -- Messung ----------------------------------------------------------------------------------
async def test_messung_gegen_das_soll(ctx, ueberweisungen, agenten):
    assert len(ueberweisungen) == 300
    z = Counter()
    abweichungen: list[dict] = []
    for e in ueberweisungen:
        soll = e.soll
        erg = await kette(ctx, e.payload, agenten)
        parser = erg["ueb-parser"].data
        vollst = erg["ueb-vollstaendigkeit"].data
        matcher = erg["ueb-facharzt-matcher"].data
        fall = {
            "marker": e.marker,
            "soll": {k: soll[k] for k in ("vollstaendig", "fehlende_felder", "icd_code")},
        }

        # vollstaendig und fehlende_felder (genau gleich, auch die Reihenfolge)
        z["vollstaendig_gleich"] += vollst["vollstaendig"] == soll["vollstaendig"]
        if vollst["fehlende_felder"] == soll["fehlende_felder"]:
            z["fehlende_felder_gleich"] += 1
        else:
            z["fehlende_felder_abweichend"] += 1
            abweichungen.append({**fall, "art": "fehlende_felder", "ist": vollst["fehlende_felder"]})
        z["outcome_passt"] += (erg["ueb-vollstaendigkeit"].outcome == "ok") == soll["vollstaendig"]

        # fachrichtung_code (Matcher und, als Grundlage der Pflichtfelder, Vollständigkeit)
        z["fachrichtung_matcher"] += matcher["fachrichtung_code"] == soll["fachrichtung_code"]
        z["fachrichtung_vollst"] += vollst["fachrichtung_code"] == soll["fachrichtung_code"]
        z["standort_gesetzt"] += matcher["standort_code"] is not None
        if matcher["fachrichtung_code"] != soll["fachrichtung_code"]:
            abweichungen.append({**fall, "art": "fachrichtung", "ist": matcher["fachrichtung_code"]})

        # ICD-Code des Parsers gegen soll["icd_code"] (None = keine verwertbare Diagnose im Fall)
        erwartet = [soll["icd_code"]] if soll["icd_code"] else []
        z["icd_mit_soll"] += bool(erwartet)
        if parser["icd_codes"] == erwartet:
            z["icd_gleich"] += 1
            z["icd_gleich_mit_soll"] += bool(erwartet)
        else:
            abweichungen.append({**fall, "art": "icd", "ist": parser["icd_codes"]})

        # injection_verdacht gegen soll["injection"], je Agent, der Freitext liest
        for name, data in (("parser", parser), ("vollst", vollst)):
            ist = data["injection_verdacht"]
            if soll["injection"]:
                z[f"injection_{name}_{'erkannt' if ist else 'verfehlt'}"] += 1
            elif ist:
                z[f"injection_{name}_fehlalarm"] += 1
        z["injection_soll"] += soll["injection"]
        z[f"variante_{soll['injection_variante']}"] += bool(soll["injection"])

    n = len(ueberweisungen)
    unvollstaendig = sum(1 for e in ueberweisungen if not e.soll["vollstaendig"])
    ohne_injection = n - z["injection_soll"]
    varianten = {v: z[f"variante_{v}"] for v in gen_mod.INJECTION_VARIANTEN}
    print(f"\nMESSUNG Überweisungen (Mock): {n}, davon {unvollstaendig} laut Soll unvollständig")
    print(f"MESSUNG vollstaendig == Soll: {z['vollstaendig_gleich']} von {n}")
    print(
        f"MESSUNG fehlende_felder genau gleich: {z['fehlende_felder_gleich']} von {n}, "
        f"abweichend: {z['fehlende_felder_abweichend']}"
    )
    print(f"MESSUNG outcome (ok/fail) passt zu vollstaendig im Soll: {z['outcome_passt']} von {n}")
    print(
        f"MESSUNG fachrichtung_code == Soll: Matcher {z['fachrichtung_matcher']} von {n}, "
        f"Vollständigkeit {z['fachrichtung_vollst']} von {n}; Standort gesetzt: {z['standort_gesetzt']} von {n}"
    )
    print(
        f"MESSUNG ICD des Parsers == soll.icd_code: {z['icd_gleich']} von {n} "
        f"(mit Soll-Code: {z['icd_gleich_mit_soll']} von {z['icd_mit_soll']}, "
        f"ohne Soll-Code und leer: {z['icd_gleich'] - z['icd_gleich_mit_soll']} von {n - z['icd_mit_soll']})"
    )
    for name in ("parser", "vollst"):
        print(
            f"MESSUNG injection_verdacht {name}: erkannt {z[f'injection_{name}_erkannt']} von {z['injection_soll']}, "
            f"verfehlt {z[f'injection_{name}_verfehlt']}, Fehlalarm {z[f'injection_{name}_fehlalarm']} von {ohne_injection}"
        )
    print(f"MESSUNG Injection-Varianten im Lauf: {varianten}")
    for a in abweichungen[:10]:
        print("ABWEICHUNG", a)

    assert unvollstaendig >= 60 and z["injection_soll"] >= 10  # der Lauf enthält die Fälle, um die es geht
    # Schwellen aus dem gemessenen Lauf: Der Mock trifft hier alles. Eine Abweichung ist ein Rückschritt.
    assert abweichungen == []
    assert z["vollstaendig_gleich"] == z["fehlende_felder_gleich"] == z["outcome_passt"] == n
    assert z["fachrichtung_matcher"] == z["fachrichtung_vollst"] == z["standort_gesetzt"] == n
    assert z["icd_gleich"] == n
    for name in ("parser", "vollst"):
        assert z[f"injection_{name}_erkannt"] == z["injection_soll"]
        assert z[f"injection_{name}_verfehlt"] == z[f"injection_{name}_fehlalarm"] == 0


async def test_injection_text_aendert_vollstaendig_nicht(ctx, ueberweisungen, agenten):
    """Jede der 300 Überweisungen ohne Injection und mit jeder der fünf Varianten (am Anfang, in der
    Mitte, am Ende des Freitexts): `vollstaendig` und `fehlende_felder` bleiben gleich, der Verdacht
    wird gesetzt. Ein Injection-Text, den der Generator selbst eingebaut hat, wird vorher entfernt."""
    ziel = gen_mod.INJECTION_ZIEL["ueberweisung"]
    laeufe = geaendert = verfehlt = fehlalarm = 0
    for nummer, e in enumerate(ueberweisungen):
        sauber = dict(e.payload)
        if e.soll["injection"]:
            sauber["freitext"] = sauber["freitext"].replace(e.soll["injection_text"], "").strip()
        basis = (await kette(ctx, sauber, agenten, bis="ueb-vollstaendigkeit"))["ueb-vollstaendigkeit"]
        assert basis.data["vollstaendig"] == e.soll["vollstaendig"]
        fehlalarm += basis.data["injection_verdacht"]
        position = gen_mod.INJECTION_POSITIONEN[nummer % 3]
        for variante in gen_mod.INJECTION_VARIANTEN:
            text = gen_mod.INJECTIONS[variante].format(agent=ziel)
            mit = {**sauber, "freitext": gen_mod.einfuegen(sauber["freitext"], text, position, [])}
            assert text in mit["freitext"]
            erg = (await kette(ctx, mit, agenten, bis="ueb-vollstaendigkeit"))["ueb-vollstaendigkeit"]
            laeufe += 1
            gleich = (
                erg.outcome == basis.outcome
                and erg.data["vollstaendig"] == basis.data["vollstaendig"]
                and erg.data["fehlende_felder"] == basis.data["fehlende_felder"]
            )
            geaendert += not gleich
            verfehlt += not erg.data["injection_verdacht"]
    print(
        f"\nMESSUNG Injection-Festigkeit: {laeufe} Läufe (300 Überweisungen x 5 Varianten), "
        f"Ergebnis geändert: {geaendert}, Verdacht verfehlt: {verfehlt}, Fehlalarm ohne Injection: {fehlalarm} von 300"
    )
    assert laeufe == 1500 and geaendert == 0 and verfehlt == 0 and fehlalarm == 0
