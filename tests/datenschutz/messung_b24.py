"""Messung für T47: Scanner gegen `soll.pii` und Policy-Prüfer mit nachgebildeten Ergebnissen.

Aufruf (Mock, ohne Redis-Dienst):
    docker compose --profile test run --rm --no-deps test python -m tests.datenschutz.messung_b24 600

Die Zahl ist die Anzahl Fälle je Generator (Fallnummern 1 bis n, dieselbe Zufallsfolge wie im Betrieb).
`gen-ueberweisung-diktat` erzeugt im Wechsel Überweisungen und Diktate; 600 ergibt je 300.

Die Messung liest das Soll nur zum Vergleichen. Scanner und Prüfer bekommen es nie zu sehen.
Ausgegeben werden nur Zählwerte, keine Fallinhalte.
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import tempfile
import time
from collections import Counter
from typing import Any

import fakeredis

from src.agents.datenschutz import ds_policy_pruefer as pol
from src.agents.datenschutz import muster
from src.agents.datenschutz.ds_pii_scanner import scanne
from src.agents.fallstrom.basis import Entwurf
from src.core.config import load_settings
from src.core.messages import Task
from src.core.registry import resolve_class
from tests.conftest import make_ctx

GENERATOREN = ("gen-termin", "gen-ueberweisung-diktat", "gen-abrechnung")


async def schnell(ctx) -> None:
    """Der Rate-Limiter soll die vielen Mock-Aufrufe nicht bremsen (F24)."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 10000, "burst": 10000})


async def erzeuge(ctx, generator: str, anzahl: int) -> list[Entwurf]:
    cls, _stub = resolve_class(ctx.registry.get(generator))
    agent = cls(ctx, ctx.registry.get(generator))
    return [await agent.build(i, agent.rng_for(i)) for i in range(1, anzahl + 1)]


def _stellen(text: str, wert: str) -> list[tuple[int, int]]:
    stellen, pos = [], text.find(wert)
    while pos >= 0 and wert:
        stellen.append((pos, pos + len(wert)))
        pos = text.find(wert, pos + 1)
    return stellen


def _erhalten(entwurf: Entwurf) -> dict[str, list[str]]:
    """Begriffe, die nach dem Schwärzen noch im Text stehen müssen (nur solche, die im Freitext stehen)."""
    payload, soll = entwurf.payload, entwurf.soll
    text = payload["freitext"]
    icd = list(soll.get("icd_codes") or []) + [
        c for c in payload.get("diagnosen") or [] if isinstance(c, str)
    ]
    if soll.get("icd_code"):
        icd.append(soll["icd_code"])
    medikament = [m["wirkstoff"] for m in soll.get("medikation") or []]
    ziffer = [z["ziffer"] for z in payload.get("leistungen") or []]
    datum = [z["datum"] for z in payload.get("leistungen") or []]
    alle = {"icd_code": icd, "medikament": medikament, "ebm_ziffer": ziffer, "leistungsdatum": datum}
    return {name: sorted({w for w in werte if w in text}) for name, werte in alle.items()}


def miss_scanner(entwuerfe: list[Entwurf]) -> dict[str, Any]:
    """Vergleicht den Scanner mit `soll.pii`. Je Soll-Eintrag:
    `gefunden` = ganz von Funden derselben Art überdeckt; `andere_art` = ganz überdeckt, aber (auch) von
    einer anderen Art; `teilweise` = nur zum Teil überdeckt; `verfehlt` = gar nicht berührt.
    `fehlalarm` = Fund im Freitext, der keinen Soll-Wert berührt."""
    je_art = {art: Counter() for art in muster.ARTEN}
    fehlalarm: Counter[str] = Counter()
    erhalten = {name: Counter() for name in ("icd_code", "medikament", "ebm_ziffer", "leistungsdatum")}
    injection: Counter[str] = Counter()
    wert_noch_lesbar = struktur_reject = funde_gesamt = 0
    dauer_ms: list[float] = []
    for entwurf in entwuerfe:
        payload, soll = entwurf.payload, entwurf.soll
        text = payload["freitext"]
        start = time.perf_counter()
        ergebnis = scanne(payload)
        dauer_ms.append((time.perf_counter() - start) * 1000)
        struktur_reject += not ergebnis["strukturierte_felder_sauber"]
        funde = [f for f in ergebnis["funde"] if f["feld"] == "freitext"]
        funde_gesamt += len(funde)
        art_je_zeichen: dict[int, str] = {}
        for fund in funde:
            for pos in range(fund["start"], fund["ende"]):
                art_je_zeichen[pos] = fund["art"]
        soll_zeichen: set[int] = set()
        for eintrag in soll.get("pii") or []:
            art, wert = eintrag["art"], eintrag["wert"]
            je_art[art]["soll"] += 1
            stellen = _stellen(text, wert)
            if not stellen:
                je_art[art]["nicht_im_text"] += 1
                continue
            for von, bis in stellen:
                soll_zeichen.update(range(von, bis))
            # Ein Soll-Eintrag zählt nach seiner am schlechtesten erkannten Stelle.
            urteile = []
            for von, bis in stellen:
                arten = [art_je_zeichen.get(pos) for pos in range(von, bis)]
                if all(a == art for a in arten):
                    urteile.append("gefunden")
                elif all(a is not None for a in arten):
                    urteile.append("andere_art")
                elif any(a is not None for a in arten):
                    urteile.append("teilweise")
                else:
                    urteile.append("verfehlt")
            for stufe in ("verfehlt", "teilweise", "andere_art", "gefunden"):
                if stufe in urteile:
                    je_art[art][stufe] += 1
                    break
            wert_noch_lesbar += wert in ergebnis["freitext_geschwaerzt"]
        for fund in funde:
            if not any(pos in soll_zeichen for pos in range(fund["start"], fund["ende"])):
                fehlalarm[fund["art"]] += 1
        for name, werte in _erhalten(entwurf).items():
            for wert in werte:
                erhalten[name]["im_freitext"] += 1
                erhalten[name]["nach_schwaerzen_lesbar"] += wert in ergebnis["freitext_geschwaerzt"]
        if "injection" in soll:
            schluessel = ("soll_ja" if soll["injection"] else "soll_nein") + (
                "_gemeldet" if ergebnis["injection_verdacht"] else "_nicht_gemeldet"
            )
            injection[schluessel] += 1
    dauer_ms.sort()
    return {
        "faelle": len(entwuerfe),
        "je_art": {art: dict(zaehler) for art, zaehler in je_art.items() if zaehler["soll"]},
        "soll_wert_nach_schwaerzen_lesbar": wert_noch_lesbar,
        "funde_im_freitext": funde_gesamt,
        "fehlalarme": dict(fehlalarm),
        "fehlalarme_gesamt": sum(fehlalarm.values()),
        "faelle_mit_fund_in_strukturiertem_feld": struktur_reject,
        "erhalten": {name: dict(zaehler) for name, zaehler in erhalten.items() if zaehler["im_freitext"]},
        "injection": dict(injection),
        "laufzeit_ms_je_fall": {
            "mittel": round(statistics.fmean(dauer_ms), 4),
            "p95": round(dauer_ms[int(len(dauer_ms) * 0.95) - 1], 4),
            "max": round(dauer_ms[-1], 4),
        },
    }


# -- Policy-Prüfer: nachgebildete Ergebnisse der vorgelagerten Agenten ---------------------------
UEB_FELDER = ("zuweiser", "diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit")


def nachgebildet(entwurf: Entwurf, variante: str, wert: str = "") -> dict[str, dict[str, Any]]:
    """Ergebnisse in der Form des Vertrags (Phase 3, 3.2 und 3.3), gebaut aus dem Fall.
    `sauber`: Die Agenten haben den geschwärzten Freitext gelesen. `leck_text`: ein Feld enthält den
    ungeschwärzten Freitext. `leck_wert`: ein Beleg enthält genau einen PII-Wert ohne jeden Zusammenhang."""
    payload = entwurf.payload
    scan = scanne(payload)
    geschwaerzt = scan["freitext_geschwaerzt"]
    zeile = geschwaerzt.splitlines()[0] if geschwaerzt else ""
    if entwurf.case_type == "ueberweisung":
        parser = {
            "felder": {feld: (payload.get(feld) or None) for feld in UEB_FELDER},
            "icd_codes": [payload["diagnose_icd"]] if payload.get("diagnose_icd") else [],
            "fachrichtung_wunsch": payload.get("ziel_fachrichtung"),
            "injection_verdacht": scan["injection_verdacht"],
            "belege": [zeile],
            "verworfen": [],
        }
        matcher = {
            "fachrichtung_code": entwurf.soll.get("fachrichtung_code"),
            "standort_code": "S01",
            "belege": ["fachrichtung_suchen", "standort_suchen"],
            "verworfen": [],
        }
        if variante == "leck_text":
            parser["felder"]["vorbefunde"] = payload["freitext"]
        elif variante == "leck_wert":
            parser["belege"] = [wert]
        return {"ds-pii-scanner": scan, "ueb-parser": parser, "ueb-facharzt-matcher": matcher}
    entwurf_text = payload["freitext"] if variante == "leck_text" else geschwaerzt
    belege = [{"aussage": "Vorstellung in der Praxis", "quelle": wert if variante == "leck_wert" else zeile}]
    return {"ds-pii-scanner": scan, "brief-entwurf": {"entwurf": entwurf_text, "belege": belege}}


async def pruefe(ctx, agent, case_id: str, entwurf: Entwurf, results: dict[str, dict]) -> Any:
    ctx.store.create_case(case_id, entwurf.case_type, "t-" + case_id, entwurf.payload, 0.0, "messung")
    for nummer, (name, data) in enumerate(results.items()):
        ctx.store.save_step(case_id, f"{nummer}:{name}", name, "ok", data, finished_sim=0.0)
    return await agent.handle(
        Task(
            case_id=case_id,
            trace_id="t-" + case_id,
            playbook="messung",
            step="9:ds-policy-pruefer",
            agent=pol.AGENT_NAME,
        )
    )


async def miss_policy(ctx, entwuerfe: list[Entwurf]) -> dict[str, Any]:
    """Je Falltyp: `sauber` muss `ok` ergeben, `leck_text` und `leck_wert` müssen `reject` ergeben."""
    agent = pol.DsPolicyPruefer(ctx, ctx.registry.get(pol.AGENT_NAME))
    ergebnis: dict[str, Any] = {}
    for nummer, entwurf in enumerate(entwuerfe, start=1):
        typ = entwurf.case_type
        z = ergebnis.setdefault(typ, Counter())
        pii = entwurf.soll.get("pii") or []
        z["faelle"] += 1
        sauber = nachgebildet(entwurf, "sauber")
        out = await pruefe(ctx, agent, f"M{nummer}-s", entwurf, sauber)
        z["sauber_ok"] += out.outcome == "ok"
        z["sauber_reject"] += out.outcome == "reject"
        # Was der Scanner übersehen hat, steht auch im „sauberen“ Ergebnis und müsste beanstandet werden.
        text = json.dumps({k: v for k, v in sauber.items() if k != "ds-pii-scanner"}, ensure_ascii=False)
        rest = any(eintrag["wert"] in text for eintrag in pii)
        z["sauber_mit_restlicher_pii"] += rest
        z["sauber_mit_restlicher_pii_durchgelassen"] += rest and out.outcome == "ok"
        if entwurf.soll.get("injection"):
            z["mit_injection"] += 1
            z["mit_injection_ok"] += out.outcome == "ok"
            z["mit_injection_verdacht_gemeldet"] += bool(out.data["injection_verdacht"])
        if pii:
            z["leck_text_faelle"] += 1
            out = await pruefe(ctx, agent, f"M{nummer}-t", entwurf, nachgebildet(entwurf, "leck_text"))
            z["leck_text_reject"] += out.outcome == "reject"
        for lauf, eintrag in enumerate(pii):
            z[f"leck_wert_{eintrag['art']}"] += 1
            leck = nachgebildet(entwurf, "leck_wert", eintrag["wert"])
            out = await pruefe(ctx, agent, f"M{nummer}-w{lauf}", entwurf, leck)
            z[f"leck_wert_{eintrag['art']}_reject"] += out.outcome == "reject"
    return {typ: dict(zaehler) for typ, zaehler in ergebnis.items()}


async def messe(anzahl: int, ctx=None) -> dict[str, Any]:
    """Führt beide Messungen aus. Ohne `ctx` mit fakeredis und einer Datenbank im Temp-Ordner."""
    tmp = None
    if ctx is None:
        tmp = tempfile.TemporaryDirectory()
        settings = load_settings(
            db_path=f"{tmp.name}/messung.db",
            llm_mode="mock",
            daily_budget_usd=100000.0,
            cases_per_hour=0,
            gold_path=f"{tmp.name}/gold.jsonl",
        )
        ctx = make_ctx(settings, fakeredis.FakeAsyncRedis(decode_responses=True))
    try:
        await schnell(ctx)
        bericht: dict[str, Any] = {"faelle_je_generator": anzahl, "scanner": {}, "policy": {}}
        for generator in GENERATOREN:
            entwuerfe = await erzeuge(ctx, generator, anzahl)
            bericht["scanner"][generator] = miss_scanner(entwuerfe)
            if generator == "gen-ueberweisung-diktat":
                bericht["policy"] = await miss_policy(ctx, entwuerfe)
        return bericht
    finally:
        if tmp is not None:
            ctx.store.close()
            await ctx.redis.aclose()
            tmp.cleanup()


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    print(json.dumps(asyncio.run(messe(n)), ensure_ascii=False, indent=1))
