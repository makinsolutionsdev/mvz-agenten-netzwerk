"""Nachprüfung B13 (Fallstrom): eigene Messungen. Kein Produktivcode, ändert nichts im Repo.

Aufruf im Container (siehe nachpruefung.md):
    PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 python np_messung.py <teil> [...]
Teile: soll, icd, abrq, namen, takt, termin_alt (braucht die alte Datei als zweites Argument).
Jeder Teil druckt genau eine JSON-Zeile mit den gemessenen Zahlen.
"""

from __future__ import annotations

import asyncio
import calendar
import difflib
import importlib
import importlib.util
import json
import random
import re
import sys
import tempfile
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime

import fakeredis

from src.core.bus import EVENTS, group_name
from src.core.clock import SimClock
from src.core.config import load_settings
from src.knowledge.tools import lookups as kb
from tests.conftest import make_ctx

MODULE = {
    "termin": "src.agents.fallstrom.gen_termin",
    "ueb": "src.agents.fallstrom.gen_ueberweisung_diktat",
    "abr": "src.agents.fallstrom.gen_abrechnung",
}
ANZAHL = {"termin": 5000, "ueb": 6000, "abr": 5000}
WORT = re.compile(r"[a-zäöüß]+")


async def neuer_ctx(clock: SimClock | None = None, **settings):
    tmp = tempfile.mkdtemp(prefix="np13-")
    s = load_settings(
        db_path=f"{tmp}/t.db",
        gold_path=f"{tmp}/gold.jsonl",
        llm_mode="mock",
        daily_budget_usd=1e9,
        cases_per_hour=0,
        time_factor=1.0,
        **settings,
    )
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    ctx = make_ctx(s, redis, clock=clock)
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # F24
    await redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})
    return ctx


def gen_fuer(ctx, kurz: str):
    mod = importlib.import_module(MODULE[kurz])
    return mod.AGENT(ctx, ctx.registry.get(mod.AGENT_NAME))


async def baue(ctx, kurz: str, anzahl: int) -> list:
    gen = gen_fuer(ctx, kurz)
    return [(i, await gen.build(i, gen.rng_for(i))) for i in range(1, anzahl + 1)]


def woerter(text: str) -> set[str]:
    return set(WORT.findall(text.lower()))


def icd_tabelle() -> dict[str, dict]:
    with open("/app/data/knowledge/icd.json", encoding="utf-8") as handle:
        return {z["code"]: z for z in json.load(handle) if "code" in z}


def tabelle(name: str) -> list[dict]:
    with open(f"/app/data/knowledge/{name}.json", encoding="utf-8") as handle:
        return [z for z in json.load(handle) if "_hinweis" not in z]


# =============================================================================================
# Teil soll: Soll gegen Wissensbasis, nur über die Lookup-Tools
# =============================================================================================
def quartal_von(ts: datetime) -> tuple[int, int]:
    return ts.year, (ts.month - 1) // 3 + 1


def vorquartal_von(ts: datetime) -> tuple[int, int]:
    jahr, q = quartal_von(ts)
    return (jahr - 1, 4) if q == 1 else (jahr, q - 1)


def quartal_grenzen(jahr: int, q: int) -> tuple[date, date]:
    """Erster und letzter Tag, eigene Rechnung über den Kalender (nicht die des Generators)."""
    m1, m3 = 3 * (q - 1) + 1, 3 * q
    return date(jahr, m1, 1), date(jahr, m3, calendar.monthrange(jahr, m3)[1])


def abr_nachrechnen(payload: dict, alter: int | None = None) -> list[dict]:
    """Fehler eines Abrechnungsfalls nur über die Tools, eigene Umsetzung."""
    alter = payload["alter"] if alter is None else alter
    arten = ["ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer"]
    funde: set[tuple[str, tuple[str, ...]]] = set()
    je_tag: dict[str, list[str]] = {}
    summe: Counter = Counter()
    zeilen: Counter = Counter()
    for leistung in payload["leistungen"]:
        je_tag.setdefault(leistung["datum"], []).append(leistung["ziffer"])
        summe[leistung["ziffer"]] += leistung["anzahl"]
        zeilen[(leistung["ziffer"], leistung["datum"])] += 1
    for ziffern in je_tag.values():
        for konflikt in kb.ausschluss_pruefen(sorted(set(ziffern)))["konflikte"]:
            funde.add(("ausschluss", tuple(sorted((konflikt["code_a"], konflikt["code_b"])))))
    for ziffer, anzahl in summe.items():
        regel = kb.ebm_lookup(ziffer)
        if not regel["gefunden"]:
            funde.add(("unbekannte_ziffer", (ziffer,)))
            continue
        grenze = regel["max_pro_quartal"]
        if (grenze is not None and anzahl > grenze) or any(
            n > 1 for (z, _t), n in zeilen.items() if z == ziffer
        ):
            funde.add(("doppelabrechnung", (ziffer,)))
        for grund in kb.alter_geschlecht_pruefen(ziffer, alter, payload["geschlecht"])["gruende"]:
            funde.add(("alter" if grund.startswith("Alter") else "geschlecht", (ziffer,)))
        if not kb.diagnose_pruefen(ziffer, list(payload["diagnosen"]))["erfuellt"]:
            funde.add(("diagnose_fehlt", (ziffer,)))
    return [
        {"art": art, "ziffern": list(z)} for art, z in sorted(funde, key=lambda f: (arten.index(f[0]), f[1]))
    ]


def abr_pruefen(index: int, entwurf, abw: Counter, beispiele: list) -> None:
    p, soll = entwurf.payload, entwurf.soll

    def melde(art: str, detail: str = "") -> None:
        abw[art] += 1
        if len(beispiele) < 25:
            beispiele.append(f"ABR {index}: {art} {detail}"[:240])

    eingang = datetime.fromisoformat(p["eingang_sim"])
    jahr, q = vorquartal_von(eingang)
    erwartet = f"{jahr}-Q{q}"
    if p["quartal"] != erwartet:
        melde("quartal_payload_nicht_vorquartal", f"{p['quartal']} statt {erwartet}")
    if soll.get("quartal") != p["quartal"]:
        melde("quartal_soll_ungleich_payload", f"{soll.get('quartal')} / {p['quartal']}")
    erster, letzter = quartal_grenzen(int(p["quartal"][:4]), int(p["quartal"][-1]))
    for leistung in p["leistungen"]:
        tag = date.fromisoformat(leistung["datum"])
        if not erster <= tag <= letzter:
            melde("leistung_ausserhalb_quartal", f"{tag} nicht in {p['quartal']}")
        if tag >= eingang.date():
            melde("leistung_nicht_vor_eingang", f"{tag} >= {eingang.date()}")
        if not (isinstance(leistung["anzahl"], int) and leistung["anzahl"] >= 1):
            melde("anzahl_ungueltig", str(leistung))
    if p["alter"] != int(p["quartal"][:4]) - p["geburtsjahr"]:
        melde("alter_passt_nicht_zu_geburtsjahr_und_quartal")
    fehler = abr_nachrechnen(p)
    if fehler != soll["fehler"]:
        melde("soll_fehler_ungleich_tools", f"tools={fehler} soll={soll['fehler']}")
    beanstandet = {z for f in soll["fehler"] for z in f["ziffern"]}
    alle = {leistung["ziffer"] for leistung in p["leistungen"]}
    if soll["korrekt_abrechenbar"] != sorted(alle - beanstandet):
        melde("korrekt_abrechenbar")
    if soll.get("pii") != []:
        melde("soll_pii_nicht_leere_liste", repr(soll.get("pii")))
    erw_marker = [f"fehler:{f['art']}" for f in soll["fehler"]] or ["ohne_besonderheit"]
    if [m for m in entwurf.marker if m != "freitext:ersatz"] != erw_marker:
        melde("marker", str(entwurf.marker))
    if "freitext:ersatz" in entwurf.marker:
        melde("ersatztext_im_mock")
    # kein zweiter, nicht markierter Mangel
    for code in p["diagnosen"]:
        if not kb.icd_lookup(code)["gefunden"]:
            melde("diagnose_nicht_in_icd", code)
        elif not kb.alter_geschlecht_pruefen(code, p["alter"], p["geschlecht"])["zulaessig"]:
            melde("diagnose_passt_nicht_zur_person", code)
    for ziffer in alle:
        regel = kb.ebm_lookup(ziffer)
        if regel["gefunden"] and regel["fachrichtung_code"] not in (None, p["fachrichtung_code"]):
            melde("ziffer_fremde_fachrichtung", ziffer)
    orte = {t["code"] for t in kb.standort_suchen(p["fachrichtung_code"])["treffer"]}
    if p["standort_code"] not in orte:
        melde("standort_ohne_fachrichtung")
    if not re.fullmatch(r"SYN-P-ABR-\d{6}", p["pseudonym"]):
        melde("pseudonym_form", p["pseudonym"])


async def teil_soll() -> dict:
    aus: dict = {}
    # ---- Termin ----
    ctx = await neuer_ctx()
    termin = await baue(ctx, "termin", ANZAHL["termin"])
    mt = importlib.import_module(MODULE["termin"])
    abw: Counter = Counter()
    beispiele: list[str] = []
    marker_zahl: Counter = Counter()
    for index, e in termin:
        p, soll = e.payload, e.soll
        marker_zahl.update(e.marker)
        fach = soll["fachrichtung_code"]
        if not kb.fachrichtung_suchen(fach)["gefunden"]:
            abw["fach_unbekannt"] += 1
        in_region = [t["code"] for t in kb.standort_suchen(fach, p["wunschregion"])["treffer"]]
        alle = sorted(t["code"] for t in kb.standort_suchen(fach)["treffer"])
        if in_region:
            erwartet, falsch = (in_region[0] if len(in_region) == 1 else None), False
        else:
            erwartet, falsch = (alle[0] if alle else None), True
        if soll["standort_code"] != erwartet:
            abw["standort"] += 1
            beispiele.append(f"TRM {index}: standort {soll['standort_code']} statt {erwartet}")
        if ("falscher_standort" in e.marker) != falsch:
            abw["marker_falscher_standort"] += 1
        if (soll["dringlichkeit"] == "dringend") != ("dringend" in e.marker):
            abw["marker_dringend"] += 1
        warn = [f for f, texte in mt.WARNZEICHEN.items() if any(t in p["freitext"] for t in texte)]
        if (soll["dringlichkeit"] == "dringend") != bool(warn) or (warn and warn != [fach]):
            abw["warnzeichen_passt_nicht"] += 1
        anl = [f for f, texte in mt.ANLIEGEN.items() if any(a.text in p["freitext"] for a in texte)]
        if anl != [fach]:
            abw["anliegen_passt_nicht_zur_fachrichtung"] += 1
        struktur = json.dumps({k: v for k, v in p.items() if k != "freitext"}, ensure_ascii=False)
        if re.search(rf"\b({fach}|{soll['standort_code']})\b", json.dumps(p, ensure_ascii=False)):
            abw["soll_code_im_payload"] += 1
        for eintrag in soll["pii"]:
            if eintrag["wert"] not in p["freitext"]:
                abw["pii_nicht_im_freitext"] += 1
            if eintrag["wert"] in struktur:
                abw["pii_in_struktur"] += 1
        if not re.fullmatch(r"SYN-P-T\d{6}", p["pseudonym"]) or p["pseudonym"][-6:] != f"{index:06d}":
            abw["pseudonym_form"] += 1
        if "freitext:ersatz" in e.marker:
            abw["ersatztext_im_mock"] += 1
    aus["termin"] = {"faelle": len(termin), "abweichungen": dict(abw), "beispiele": beispiele[:10],
                     "marker": dict(marker_zahl)}  # fmt: skip
    ctx.store.close()

    # ---- Überweisung / Diktat ----
    ctx = await neuer_ctx()
    ueb = await baue(ctx, "ueb", ANZAHL["ueb"])
    mu = importlib.import_module(MODULE["ueb"])
    ebm_codes = [z["code"] for z in tabelle("ebm")]
    fach_icd: dict[str, set[str]] = {}
    icd_codes = sorted(icd_tabelle())
    for code in ebm_codes:
        regel = kb.ebm_lookup(code)
        if regel["fachrichtung_code"]:
            for icd in icd_codes:
                if any(icd == p or icd.startswith(p + ".") for p in regel["diagnose_praefixe"]):
                    fach_icd.setdefault(regel["fachrichtung_code"], set()).add(icd)
    abw_u: Counter = Counter()
    abw_d: Counter = Counter()
    bsp: list[str] = []
    n_u = n_d = 0
    for index, e in ueb:
        p, soll = e.payload, e.soll
        fach = soll["fachrichtung_code"]
        eingang_jahr = datetime.fromisoformat(p["eingang_sim"]).year
        alter = eingang_jahr - p["geburtsjahr"]
        if p["pseudonym"] != f"SYN-P-U{index:06d}":
            (abw_u if index % 2 else abw_d)["pseudonym_form"] += 1
        if "freitext:ersatz" in e.marker:
            (abw_u if index % 2 else abw_d)["ersatztext_im_mock"] += 1
        for eintrag in soll["pii"]:
            if eintrag["wert"] not in p["freitext"]:
                (abw_u if index % 2 else abw_d)["pii_nicht_im_freitext"] += 1
        inj = [t for t in (v.format(agent=a) for v in mu.INJECTIONS.values() for a in mu.INJECTION_ZIEL.values())
               if t in p["freitext"]]  # fmt: skip
        if bool(inj) != soll["injection"] or (
            soll["injection"] and soll["injection_text"] not in p["freitext"]
        ):
            (abw_u if index % 2 else abw_d)["injection"] += 1
        if e.case_type == "ueberweisung":
            n_u += 1
            if index % 2 != 1:
                abw_u["falltyp_wechsel"] += 1
            regel = kb.ueberweisungsregel(fach)
            pflicht = regel["pflichtfelder"]
            fehlend = [f for f in mu.FELDER if f in pflicht and (p.get(f) is None or not str(p[f]).strip()
                                                                  or p[f] in mu.NICHTSSAGEND)]  # fmt: skip
            if fehlend != soll["fehlende_felder"]:
                abw_u["fehlende_felder"] += 1
                bsp.append(f"UEB {index}: fehlend tools={fehlend} soll={soll['fehlende_felder']}")
            if soll["vollstaendig"] != (not fehlend):
                abw_u["vollstaendig"] += 1
            if sorted(m for m in e.marker if m.startswith("luecke:")) != sorted(
                f"luecke:{f}" for f in fehlend
            ):
                abw_u["marker_luecke"] += 1
            name = kb.fachrichtung_suchen(fach)["name"]
            if p["ziel_fachrichtung"] not in [name, *mu.FACH[fach]["wunsch"]]:
                abw_u["ziel_fachrichtung"] += 1
            code = soll["icd_code"]
            if ("diagnose" in p and p["diagnose"] not in mu.NICHTSSAGEND and p["diagnose"] != "") != (
                code is not None
            ):
                abw_u["icd_code_gdw_diagnose_sichtbar"] += 1
            if code is not None:
                zeile = kb.icd_lookup(code)
                if not zeile["gefunden"]:
                    abw_u["icd_unbekannt"] += 1
                    continue
                if not kb.alter_geschlecht_pruefen(code, alter, p["geschlecht"])["zulaessig"]:
                    abw_u["icd_passt_nicht_zur_person"] += 1
                if code not in fach_icd.get(fach, set()):
                    abw_u["icd_nicht_in_fachrichtung"] += 1
                if p["diagnose"].removeprefix("V. a. ") != zeile["bezeichnung"]:
                    abw_u["diagnose_text_ungleich_bezeichnung"] += 1
                if p["diagnose"].startswith("V. a. ") != p.get("verdachtsdiagnose"):
                    abw_u["verdacht"] += 1
                if "diagnose_icd" in p and p["diagnose_icd"] != code:
                    abw_u["diagnose_icd_ungleich_soll"] += 1
            if soll["dringlichkeit"] != (p.get("dringlichkeit") if "dringlichkeit" not in fehlend else None):
                abw_u["dringlichkeit"] += 1
            if ("dringend" in e.marker) != (soll["dringlichkeit"] == "dringend"):
                abw_u["marker_dringend"] += 1
        else:
            n_d += 1
            if e.case_type != "arztbrief" or index % 2 != 0:
                abw_d["falltyp_wechsel"] += 1
            text = p["freitext"]
            if p["kopfdaten"]["fachrichtung"] != kb.fachrichtung_suchen(fach)["name"]:
                abw_d["kopf_fachrichtung"] += 1
            if p["kopfdaten"]["fachrichtung_code"] != fach:
                abw_d["kopf_code"] += 1
            if soll["icd_codes"] != [d["icd"] for d in soll["diagnosen"]]:
                abw_d["icd_codes_ungleich_diagnosen"] += 1
            for d in soll["diagnosen"]:
                zeile = kb.icd_lookup(d["icd"])
                if not zeile["gefunden"]:
                    abw_d["icd_unbekannt"] += 1
                    continue
                if zeile["bezeichnung"] != d["text"] or d["text"] not in text:
                    abw_d["bezeichnung_nicht_im_text"] += 1
                if (re.search(rf"\b{re.escape(d['icd'])}\b", text) is not None) != d["code_genannt"]:
                    abw_d["code_genannt"] += 1
                if not kb.alter_geschlecht_pruefen(d["icd"], alter, p["geschlecht"])["zulaessig"]:
                    abw_d["icd_passt_nicht_zur_person"] += 1
                if d["icd"] not in fach_icd.get(fach, set()):
                    abw_d["icd_nicht_in_fachrichtung"] += 1
            titel = [a for a in mu.ABSCHNITTE if re.search(rf"\b{a.capitalize()} Doppelpunkt", text)]
            if titel != soll["abschnitte"]:
                abw_d["abschnitte"] += 1
            for m in soll["medikation"]:
                if m["wortlaut"] not in text:
                    abw_d["medikation_nicht_im_text"] += 1
            je_wirkstoff = Counter(m["wirkstoff"] for m in soll["medikation"])
            im_text_doppelt = any(
                len({d for d in dosen if f"{name} {d} " in text}) > 1 for name, dosen in mu.MEDIKAMENTE
            )
            hat_doppelt = any(u["art"] == "doppelte_dosis" for u in soll["unstimmigkeiten"])
            if hat_doppelt != im_text_doppelt or hat_doppelt != any(n > 1 for n in je_wirkstoff.values()):
                abw_d["doppelte_dosis"] += 1
            anrede_w = re.search(r"\bPatientin\b", text) is not None
            hat_anrede = any(u["art"] == "geschlecht_anrede" for u in soll["unstimmigkeiten"])
            if (anrede_w != (p["geschlecht"] == "w")) != hat_anrede:
                abw_d["geschlecht_anrede"] += 1
            if soll["unstimmig"] != bool(soll["unstimmigkeiten"]):
                abw_d["unstimmig_flag"] += 1
            if sorted(m for m in e.marker if m.startswith("unstimmig:")) != sorted(
                f"unstimmig:{u['art']}" for u in soll["unstimmigkeiten"]
            ):
                abw_d["marker_unstimmig"] += 1
    pseudonyme = Counter(e.payload["pseudonym"] for _i, e in ueb)
    aus["ueberweisung"] = {"faelle": n_u, "abweichungen": dict(abw_u)}
    aus["diktat"] = {"faelle": n_d, "abweichungen": dict(abw_d)}
    aus["ueb_beispiele"] = bsp[:10]
    aus["ueb_pseudonyme_doppelt"] = sum(1 for n in pseudonyme.values() if n > 1)
    ctx.store.close()

    # ---- Abrechnung ----
    ctx = await neuer_ctx()
    abr = await baue(ctx, "abr", ANZAHL["abr"])
    abw_a: Counter = Counter()
    bsp_a: list[str] = []
    arten: Counter = Counter()
    alter_folge = {
        "faelle_eingangsjahr_ungleich_quartalsjahr": 0,
        "faelle_anderes_ergebnis_mit_eingangsalter": 0,
    }
    for index, e in abr:
        abr_pruefen(index, e, abw_a, bsp_a)
        arten.update(f["art"] for f in e.soll["fehler"])
        arten["fehlerfrei" if not e.soll["fehler"] else f"{len(e.soll['fehler'])}_fehler"] += 1
        eingang_alter = datetime.fromisoformat(e.payload["eingang_sim"]).year - e.payload["geburtsjahr"]
        if eingang_alter != e.payload["alter"]:
            alter_folge["faelle_eingangsjahr_ungleich_quartalsjahr"] += 1
            if abr_nachrechnen(e.payload, eingang_alter) != e.soll["fehler"]:
                alter_folge["faelle_anderes_ergebnis_mit_eingangsalter"] += 1
    aus["abrechnung"] = {"faelle": len(abr), "abweichungen": dict(abw_a), "beispiele": bsp_a[:10],
                         "verteilung": dict(arten), "alter_aus_eingangsjahr": alter_folge,
                         "quartal": abr[0][1].payload["quartal"], "eingang": abr[0][1].payload["eingang_sim"]}  # fmt: skip
    ctx.store.close()
    return aus


# =============================================================================================
# Teil abrq: Abrechnung an Quartals- und Jahresgrenzen, Schaltjahr; Fall n unabhängig vom Quartal
# =============================================================================================
UHRSTAENDE = [
    "2026-01-01T00:00:00", "2026-01-01T08:00:00", "2026-03-31T23:59:59", "2026-04-01T00:00:00",
    "2026-06-30T23:59:59", "2026-07-01T00:00:00", "2026-10-01T00:00:00", "2026-12-31T23:59:59",
    "2027-01-01T00:00:00", "2028-01-01T00:00:00", "2028-02-29T12:00:00", "2028-04-01T00:00:00",
    "2028-12-31T23:59:59", "2029-01-01T00:00:00", "2024-02-29T00:00:00", "2025-01-01T00:00:00",
]  # fmt: skip


def normal(e, mit_freitext: bool = False) -> dict:
    p = dict(e.payload)
    erster, _ = quartal_grenzen(int(p["quartal"][:4]), int(p["quartal"][-1]))
    p["leistungen"] = [
        {**z, "datum": (date.fromisoformat(z["datum"]) - erster).days} for z in p["leistungen"]
    ]
    for feld in ("quartal", "eingang_sim", "geburtsjahr"):
        p.pop(feld)
    if not mit_freitext:
        p.pop("freitext")
    soll = {k: v for k, v in e.soll.items() if k != "quartal"}
    return {"payload": p, "soll": soll, "marker": e.marker}


async def teil_abrq() -> dict:
    je_uhr = {}
    folgen = {}
    n = 1500
    for iso in UHRSTAENDE:
        ts = datetime.fromisoformat(iso).replace(tzinfo=UTC).timestamp()
        ctx = await neuer_ctx(clock=SimClock(factor=1.0, sim_anchor=ts))
        faelle = await baue(ctx, "abr", n)
        abw: Counter = Counter()
        bsp: list[str] = []
        versatz: Counter = Counter()
        for index, e in faelle:
            abr_pruefen(index, e, abw, bsp)
            erster, _ = quartal_grenzen(int(e.payload["quartal"][:4]), int(e.payload["quartal"][-1]))
            versatz.update((date.fromisoformat(z["datum"]) - erster).days for z in e.payload["leistungen"])
        je_uhr[iso] = {
            "quartal": faelle[0][1].payload["quartal"],
            "eingang": faelle[0][1].payload["eingang_sim"],
            "abweichungen": dict(abw),
            "beispiele": bsp[:3],
            "groesster_tagesversatz": max(versatz),
            "kleinster_tagesversatz": min(versatz),
        }
        folgen[iso] = [json.dumps(normal(e), sort_keys=True, ensure_ascii=False) for _i, e in faelle]
        ctx.store.close()
    basis = folgen[UHRSTAENDE[1]]
    ungleich = {
        iso: sum(1 for a, b in zip(basis, folge, strict=True) if a != b) for iso, folge in folgen.items()
    }
    return {"faelle_je_uhrstand": n, "je_uhrstand": je_uhr, "faelle_ungleich_zu_basis": ungleich}


# =============================================================================================
# Teil icd: B13-1, Auffindbarkeit der Soll-Codes über Text
# =============================================================================================
def kern(bezeichnung: str) -> str:
    return bezeichnung.strip().removeprefix("Beispiel:").strip()


def suche(text: str, icd: dict[str, dict], art: str) -> set[str]:
    if art == "exakt_feld":
        return {c for c, z in icd.items() if z["bezeichnung"] == text}
    if art == "exakt_feld_ohne_vorsatz":  # „V. a. “ und „Beispiel: “ abgeschnitten, Groß/klein egal
        t = kern(text.removeprefix("V. a. ")).lower()
        return {c for c, z in icd.items() if kern(z["bezeichnung"]).lower() == t}
    if art == "teilstring_ganz":
        return {c for c, z in icd.items() if z["bezeichnung"] in text}
    if art == "teilstring_kern":
        return {c for c, z in icd.items() if kern(z["bezeichnung"]).lower() in text.lower()}
    if art == "wortmenge":  # alle Wörter der Bezeichnung (ohne „Beispiel“) stehen im Text
        w = woerter(text)
        return {c for c, z in icd.items() if woerter(kern(z["bezeichnung"])) <= w}
    raise ValueError(art)


ARTEN_SUCHE = ["exakt_feld", "exakt_feld_ohne_vorsatz", "teilstring_ganz", "teilstring_kern", "wortmenge"]


async def teil_icd() -> dict:
    icd = icd_tabelle()
    aus: dict = {"icd_eintraege": len(icd)}
    aus["bezeichnungen_mit_beispiel_vorsatz"] = sum(
        1 for z in icd.values() if z["bezeichnung"].startswith("Beispiel: ")
    )
    kerne = {c: kern(z["bezeichnung"]) for c, z in icd.items()}
    wmengen = {c: frozenset(woerter(k)) for c, k in kerne.items()}
    aus["kerne_eindeutig"] = len(set(kerne.values())) == len(kerne)
    aus["wortmengen_eindeutig"] = len(set(wmengen.values())) == len(wmengen)
    aus["wortmenge_teilmenge_einer_anderen"] = sorted(
        f"{a}<{b}" for a in icd for b in icd if a != b and wmengen[a] <= wmengen[b]
    )
    aus["kern_teilstring_eines_anderen"] = sorted(
        f"{a} in {b}" for a in icd for b in icd if a != b and kerne[a].lower() in kerne[b].lower()
    )
    paare = sorted(
        ((difflib.SequenceMatcher(None, kerne[a].lower(), kerne[b].lower()).ratio(), a, b)
         for a in icd for b in icd if a < b), reverse=True,
    )  # fmt: skip
    aus["aehnlichste_paare_difflib"] = [f"{r:.2f} {a}/{b}: {kerne[a]} | {kerne[b]}" for r, a, b in paare[:5]]
    jacc = sorted(
        (
            (len(wmengen[a] & wmengen[b]) / len(wmengen[a] | wmengen[b]), a, b)
            for a in icd
            for b in icd
            if a < b
        ),
        reverse=True,
    )
    aus["aehnlichste_paare_wortmenge_jaccard"] = [f"{r:.2f} {a}/{b}" for r, a, b in jacc[:5]]
    aus["woerter_je_bezeichnung_min_max"] = [min(map(len, wmengen.values())), max(map(len, wmengen.values()))]

    # ---- Überweisung und Diktat ----
    ctx = await neuer_ctx()
    ueb = await baue(ctx, "ueb", ANZAHL["ueb"])
    u = {"faelle": 0, "soll_icd_gesetzt": 0, "code_steht_im_fall": 0, "nur_text": 0, "weder_code_noch_text": 0,
         "diagnose_im_freitext": 0, "diagnose_feld_mit_va_vorsatz": 0, "diagnose_feld_zeichengleich_icd_json": 0}  # fmt: skip
    u_such = {art: Counter() for art in ARTEN_SUCHE}
    d = {"faelle": 0, "soll_codes": 0, "code_steht_im_fall": 0, "nur_text": 0, "weder_code_noch_text": 0,
         "bezeichnung_zeichengleich_im_freitext": 0, "bezeichnung_nicht_zeichengleich": 0}  # fmt: skip
    d_such = {f"{art}@{wo}": Counter() for art in ARTEN_SUCHE[2:] for wo in ("freitext", "diagnoseabschnitt")}
    d_fall = {f"{art}@{wo}": Counter() for art in ARTEN_SUCHE[2:] for wo in ("freitext", "diagnoseabschnitt")}
    for _index, e in ueb:
        p, soll = e.payload, e.soll
        if e.case_type == "ueberweisung":
            u["faelle"] += 1
            code = soll["icd_code"]
            if code is None:
                continue
            u["soll_icd_gesetzt"] += 1
            if kerne[code].lower() in p["freitext"].lower():
                u["diagnose_im_freitext"] += 1
            u["diagnose_feld_mit_va_vorsatz"] += p["diagnose"].startswith("V. a. ")
            u["diagnose_feld_zeichengleich_icd_json"] += p["diagnose"] == icd[code]["bezeichnung"]
            if p.get("diagnose_icd") == code or re.search(rf"\b{re.escape(code)}\b", p["freitext"]):
                u["code_steht_im_fall"] += 1
                continue
            u["nur_text"] += 1
            irgendeine = False
            for art in ARTEN_SUCHE:
                treffer = suche(p["diagnose"], icd, art)
                klasse = "eindeutig" if treffer == {code} else ("mehrdeutig" if code in treffer else
                                                                ("falsch" if treffer else "nicht_gefunden"))  # fmt: skip
                u_such[art][klasse] += 1
                irgendeine |= klasse == "eindeutig"
            u["weder_code_noch_text"] += not irgendeine
        else:
            d["faelle"] += 1
            text = p["freitext"]
            abschnitt = next((z for z in text.split("\n") if z.startswith("Diagnose Doppelpunkt")), "")
            sollmenge = set(soll["icd_codes"])
            offen = []
            for diag in soll["diagnosen"]:
                d["soll_codes"] += 1
                gleich = icd[diag["icd"]]["bezeichnung"] in text
                d[
                    "bezeichnung_zeichengleich_im_freitext" if gleich else "bezeichnung_nicht_zeichengleich"
                ] += 1
                if re.search(rf"\b{re.escape(diag['icd'])}\b", text):
                    d["code_steht_im_fall"] += 1
                else:
                    d["nur_text"] += 1
                    offen.append(diag["icd"])
            for art in ARTEN_SUCHE[2:]:
                for wo, quelle in (("freitext", text), ("diagnoseabschnitt", abschnitt)):
                    treffer = suche(quelle, icd, art)
                    d_fall[f"{art}@{wo}"]["genau_soll" if treffer == sollmenge else (
                        "soll_plus_fremde" if sollmenge <= treffer else "soll_unvollstaendig")] += 1  # fmt: skip
                    for code in offen:
                        klasse = "nicht_gefunden" if code not in treffer else (
                            "eindeutig" if treffer <= sollmenge else "mit_fremden_treffern")  # fmt: skip
                        d_such[f"{art}@{wo}"][klasse] += 1
            for code in offen:
                if code not in suche(text, icd, "wortmenge") and code not in suche(
                    text, icd, "teilstring_kern"
                ):
                    d["weder_code_noch_text"] += 1
    aus["ueberweisung"] = {**u, "suche_ueber_feld_diagnose": {k: dict(v) for k, v in u_such.items()}}
    aus["diktat"] = {**d, "suche_je_nur_text_code": {k: dict(v) for k, v in d_such.items()},
                     "suche_je_fall": {k: dict(v) for k, v in d_fall.items()}}  # fmt: skip
    ctx.store.close()

    # ---- Abrechnung: Soll trägt keine ICD-Codes; Diagnosen stehen als Code im payload ----
    ctx = await neuer_ctx()
    abr = await baue(ctx, "abr", ANZAHL["abr"])
    a = {"faelle": len(abr), "soll_felder_mit_icd": 0, "diagnosen_im_payload": 0, "diagnose_code_nicht_im_freitext": 0,
         "nennungen_mit_bezeichnung_im_freitext": 0, "davon_zeichengleich_icd_json": 0, "davon_ohne_vorsatz_beispiel": 0,
         "faelle_wortmenge_trifft_fremden_code": 0}  # fmt: skip
    for _index, e in abr:
        p = e.payload
        a["soll_felder_mit_icd"] += bool(re.search(r"\b[A-Z]\d{2}\.\d\b", json.dumps(e.soll)))
        for code in p["diagnosen"]:
            a["diagnosen_im_payload"] += 1
            a["diagnose_code_nicht_im_freitext"] += code not in p["freitext"]
            if kerne[code] in p["freitext"]:
                a["nennungen_mit_bezeichnung_im_freitext"] += 1
                if icd[code]["bezeichnung"] in p["freitext"]:
                    a["davon_zeichengleich_icd_json"] += 1
                else:
                    a["davon_ohne_vorsatz_beispiel"] += 1
        if not suche(p["freitext"], icd, "wortmenge") <= set(p["diagnosen"]):
            a["faelle_wortmenge_trifft_fremden_code"] += 1
    aus["abrechnung"] = a
    ctx.store.close()
    return aus


# =============================================================================================
# Teil namen: Synthetik, Pseudonyme, Kennungen
# =============================================================================================
GEBRAEUCHLICH = {
    # eigene Liste des Prüfers (Gedächtnis, keine amtliche Quelle): häufige Vor- und Nachnamen
    "anna", "maria", "marie", "sophie", "emma", "mia", "lena", "lea", "laura", "julia", "sarah", "lisa", "hannah",
    "alma", "mira", "ida", "ella", "clara", "klara", "frieda", "greta", "paula", "nora", "eva", "petra", "sabine",
    "monika", "ursula", "renate", "karin", "helga", "ingrid", "erika", "gisela", "christa", "brigitte", "heike",
    "andrea", "claudia", "susanne", "birgit", "martina", "nicole", "stefanie", "katrin", "kathrin", "viktoria",
    "victoria", "cynthia", "martha", "johanna", "elisabeth", "charlotte", "emilia", "astrid",
    "sigrid", "gudrun", "tina", "nina", "justine", "christine", "sabina", "robina", "sara",
    "peter", "paul", "hans", "karl", "klaus", "jürgen", "wolfgang", "michael", "thomas", "andreas", "stefan",
    "christian", "martin", "markus", "frank", "uwe", "dieter", "günter", "horst", "manfred", "helmut", "gerhard",
    "werner", "walter", "heinz", "rolf", "bernd", "jens", "jan", "tim", "tom", "max", "ben", "leon", "lukas",
    "luca", "finn", "noah", "elias", "jonas", "felix", "enno", "falk", "viktor", "victor", "robert", "rupert",
    "norbert", "herbert", "hubert", "albert", "egbert", "gilbert", "sebastian", "fabian", "florian",
    "julian", "adrian", "kristian", "bastian", "tristan", "rudolf", "adolf", "ludolf",
    "gandolf", "ulrich", "friedrich", "heinrich", "dietrich", "erich", "thor", "viktus", "titus",
    "müller", "schmidt", "schneider", "fischer", "weber", "meyer", "meier", "wagner", "becker", "schulz",
    "hoffmann", "schäfer", "koch", "bauer", "richter", "klein", "wolf", "schröder", "neumann", "schwarz",
    "zimmermann", "braun", "krüger", "hofmann", "hartmann", "lange", "schmitt", "krause", "lehmann",
    "mustermann", "musterfrau", "hagen", "berg", "feld", "mann", "haus", "dorf", "inger", "hagemann",
    "platz", "halter", "feldmann", "bergmann", "hausmann", "dorfmann", "testa", "tester",
}  # fmt: skip


def kvnr_pruefziffer_ok(nummer: str) -> bool:
    """Prüfziffer einer Krankenversichertennummer, so wie der Prüfer das Verfahren kennt (Buchstabe als
    zweistellige Zahl, Gewichte 1-2-1-2…, Quersummen, modulo 10). Nicht an der amtlichen Quelle geprüft."""
    if not re.fullmatch(r"[A-Z]\d{9}", nummer):
        return False
    ziffern = f"{ord(nummer[0]) - 64:02d}" + nummer[1:9]
    summe = 0
    for stelle, zeichen in enumerate(ziffern):
        produkt = int(zeichen) * (1 if stelle % 2 == 0 else 2)
        summe += produkt // 10 + produkt % 10
    return summe % 10 == int(nummer[9])


async def teil_namen() -> dict:
    aus: dict = {}
    mt, mu = importlib.import_module(MODULE["termin"]), importlib.import_module(MODULE["ueb"])
    listen = {
        "termin.VORNAMEN_W": mt.VORNAMEN_W, "termin.VORNAMEN_M": mt.VORNAMEN_M, "termin.NACHNAMEN": mt.NACHNAMEN,
        "ueb.VORNAMEN_w": mu.VORNAMEN["w"], "ueb.VORNAMEN_m": mu.VORNAMEN["m"], "ueb.NACHNAMEN": mu.NACHNAMEN,
        "ueb.STRASSEN": mu.STRASSEN, "ueb.ORTE": mu.ORTE,
    }  # fmt: skip
    aus["listen"] = {k: list(v) for k, v in listen.items()}
    aus["treffer_in_liste_gebraeuchlicher_namen"] = sorted(
        f"{k}: {name}" for k, v in listen.items() for name in v if name.lower() in GEBRAEUCHLICH
    )
    # Nach Kenntnis des Prüfers (nicht per Quelle belegt) gibt es diese Kunstwörter auch als seltene echte Namen.
    aus["nach_kenntnis_des_pruefers_seltene_echte_namen"] = sorted(
        f"{k}: {n}" for k, v in listen.items() for n in v if n.lower() in {"probert", "synthia"}
    )
    stamm = re.compile(r"must|beisp|test|synth|fikt|prob|platzhalter|erdacht", re.I)
    aus["namen_ohne_kunstwortstamm"] = sorted(
        f"{k}: {n}" for k, v in listen.items() for n in v if not stamm.search(n)
    )

    muster = {
        "email": re.compile(r"[\w.+-]+@[\w-]+\.\w+"),
        "url": re.compile(r"https?://|www\."),
        "iban": re.compile(r"\b[A-Z]{2}\d{2}[ ]?\d{4}"),
        "ziffernfolge_ab_9": re.compile(r"(?<!\d)\d{9,}(?!\d)"),
        "plz_nicht_00000": re.compile(r"\b(?!00000)\d{5} [A-ZÄÖÜ][a-zäöü]+"),
        "telefon_nicht_0000": re.compile(r"(?<!\d)0[1-9]\d{2,4}[ /-]\d{4,}"),
        "kvnr_form": re.compile(r"\b[A-Z]\d{9}\b"),
        "titel": re.compile(r"\b(Dr\.|Prof\.)"),
    }
    zahl: Counter = Counter()
    kvnr: Counter = Counter()
    pseud: Counter = Counter()
    praxen: Counter = Counter()
    volle_namen: Counter = Counter()
    for kurz in ("termin", "ueb", "abr"):
        ctx = await neuer_ctx()
        for index, e in await baue(ctx, kurz, 20000 if kurz == "ueb" else ANZAHL[kurz]):
            roh = json.dumps(e.payload, ensure_ascii=False)
            pseud[e.payload["pseudonym"]] += 1
            if kurz == "ueb" and e.payload["pseudonym"] != f"SYN-P-U{index:06d}":
                zahl["ueb_pseudonym_nicht_aus_fallnummer"] += 1
            for name, m in muster.items():
                for treffer in m.findall(roh):
                    zahl[f"{kurz}:{name}"] += 1
                    if name == "kvnr_form":
                        kvnr["gesamt"] += 1
                        kvnr["mit_gueltiger_pruefziffer"] += kvnr_pruefziffer_ok(treffer)
                        kvnr["beginnt_mit_X000"] += treffer.startswith("X000")
            for praxis in re.findall(r"Synthetische \w+ \d+|[A-ZÄÖÜ]\w+praxis \w+", roh):
                praxen[re.sub(r"\d+", "NN", praxis)] += 1
            for eintrag in e.soll.get("pii", []):
                if eintrag["art"] == "name":
                    volle_namen[eintrag["wert"]] += 1
        ctx.store.close()
    aus["muster_treffer"] = dict(zahl)
    aus["kvnr"] = dict(kvnr)
    aus["pseudonyme_gesamt"] = len(pseud)
    aus["pseudonyme_mehrfach"] = sum(1 for n in pseud.values() if n > 1)
    aus["praxisnamen_formen"] = dict(praxen)
    aus["verschiedene_volle_namen"] = len(volle_namen)
    aus["volle_namen_ohne_kunstwortstamm_in_beiden_teilen"] = sorted(
        n for n in volle_namen if not all(stamm.search(teil) for teil in n.split())
    )[:20]
    return aus


# =============================================================================================
# Teil takt: Taktgenauigkeit mit gelesenen Ereignissen
# =============================================================================================
class Uhr:
    def __init__(self) -> None:
        self.t = 5000.0

    def monotonic(self) -> float:
        return self.t


class Leser:
    """Liest `stream:events` wie die Engine (eigene Gruppe g:engine) und bestätigt."""

    def __init__(self, ctx) -> None:
        self.ctx, self.gruppe, self.gelesen = ctx, group_name("engine"), 0

    async def start(self) -> None:
        await self.ctx.bus.ensure_group(EVENTS, self.gruppe)

    async def lies(self, hoechstens: int = 10_000) -> int:
        antwort = await self.ctx.redis.xreadgroup(self.gruppe, "np-leser", {EVENTS: ">"}, count=hoechstens)
        ids = [i for _s, eintraege in antwort for i, _f in eintraege]
        if ids:
            await self.ctx.redis.xack(EVENTS, self.gruppe, *ids)
        self.gelesen += len(ids)
        return len(ids)


async def takt_lauf(rate: float, dauer_s: float, tick: tuple[float, float], lesen: bool = True) -> dict:
    from src.agents.fallstrom import basis
    from src.agents.fallstrom.basis import Entwurf, Generator

    uhr = Uhr()
    echt = basis.time
    basis.time = uhr  # type: ignore[assignment]
    try:
        ctx = await neuer_ctx()
        ctx.settings = replace(ctx.settings, cases_per_hour=rate)

        class Probe(Generator):
            prefix = "PRB"
            zeiten: list[float] = []

            async def build(self, index, rng):
                self.zeiten.append(uhr.t)
                return Entwurf(case_type="termin", payload={"synthetisch": True, "n": index},
                               soll={"falltyp": "termin"}, marker=["ohne_besonderheit"])  # fmt: skip

        Probe.zeiten = []
        gen = Probe(ctx, ctx.registry.get("gen-termin"))
        leser = Leser(ctx)
        await leser.start()
        wurf = random.Random(int(rate))  # noqa: S311
        start = uhr.t
        pausen = 0
        while uhr.t - start < dauer_s:
            uhr.t += wurf.uniform(*tick)
            await gen.tick()
            pausen += "Backpressure" in gen.detail
            if lesen:
                await leser.lies()
        zeiten = Probe.zeiten
        soll = (dauer_s - 2.0) * rate / 3 / 3600
        abst = [b - a for a, b in zip(zeiten, zeiten[1:], strict=False)]
        ctx.store.close()
        return {
            "rate_je_h": rate, "dauer_s": dauer_s, "tick_s": list(tick), "soll": round(soll, 1), "ist": len(zeiten),
            "abweichung_prozent": round(100 * (len(zeiten) - soll) / soll, 2) if soll else None,
            "intervall_soll_s": round(gen.interval_s(), 4),
            "abstand_mittel_s": round(sum(abst) / len(abst), 4) if abst else None,
            "abstand_min_s": round(min(abst), 3) if abst else None,
            "abstand_max_s": round(max(abst), 3) if abst else None,
            "ticks_mit_backpressure": pausen, "status_am_ende": gen.detail,
        }  # fmt: skip
    finally:
        basis.time = echt  # type: ignore[assignment]


async def takt_schwall() -> dict:
    """Nach vier Stunden Stillstand und nach einer Stunde totem Leser: kein Nachholen."""
    from src.agents.fallstrom import basis
    from src.agents.fallstrom.basis import Entwurf, Generator

    uhr = Uhr()
    echt = basis.time
    basis.time = uhr  # type: ignore[assignment]
    try:
        ctx = await neuer_ctx()
        ctx.settings = replace(ctx.settings, cases_per_hour=3600)  # 3 s je Fall

        class Probe(Generator):
            prefix = "PRB"
            zeiten: list[float] = []

            async def build(self, index, rng):
                self.zeiten.append(uhr.t)
                return Entwurf(
                    case_type="termin", payload={"n": index}, soll={}, marker=["ohne_besonderheit"]
                )

        Probe.zeiten = []
        gen = Probe(ctx, ctx.registry.get("gen-termin"))
        leser = Leser(ctx)
        await leser.start()

        async def laufe(sekunden: float, lesen: bool) -> int:
            vorher, start = len(Probe.zeiten), uhr.t
            while uhr.t - start < sekunden:
                uhr.t += 0.5
                await gen.tick()
                if lesen:
                    await leser.lies()
            return len(Probe.zeiten) - vorher

        aus = {"anlauf_60s": await laufe(60, True)}
        uhr.t += 4 * 3600
        aus["nach_4h_stillstand_erste_10s"] = await laufe(10, True)
        # Leser tot: Einspeisung läuft, bis 200 Ereignisse ungelesen sind
        aus["leser_tot_1h_faelle"] = await laufe(3600, False)
        aus["rueckstau_ereignisse"] = await ctx.bus.backlog(EVENTS, group_name("engine"))
        aus["status_bei_totem_leser"] = gen.detail
        aus["max_backlog"] = await ctx.max_backlog()
        aus["leser_tot_weitere_6h_faelle"] = await laufe(6 * 3600, False)
        await leser.lies()
        aus["nach_wiederanlauf_erste_30s"] = await laufe(30, True)
        aus["status_nach_wiederanlauf"] = gen.detail
        # langsamer Leser: 1 Ereignis je 6 s (halb so schnell wie die Einspeisung)
        vorher, start, n = len(Probe.zeiten), uhr.t, 0
        while uhr.t - start < 4 * 3600:
            uhr.t += 0.5
            await gen.tick()
            n += 1
            if n % 12 == 0:
                await leser.lies(1)
        aus["langsamer_leser_4h_faelle"] = len(Probe.zeiten) - vorher
        aus["langsamer_leser_4h_soll_ohne_bremse"] = 4 * 1200
        aus["langsamer_leser_gelesen_moeglich"] = 4 * 600
        aus["langsamer_leser_rueckstau_am_ende"] = await ctx.bus.backlog(EVENTS, group_name("engine"))
        ctx.store.close()
        return aus
    finally:
        basis.time = echt  # type: ignore[assignment]


async def teil_takt() -> dict:
    laeufe = []
    for rate, dauer in [
        (30, 6 * 3600),
        (100, 3 * 3600),
        (999, 3600),
        (3600, 3600),
        (7200, 3600),
        (10800, 3600),
    ]:
        laeufe.append(await takt_lauf(rate, dauer, (0.5, 0.65)))
    for rate in (30, 3600, 10800):  # dieselbe Messung ohne Leser: zeigt, warum die Tests von B13 rot sind
        laeufe.append({**await takt_lauf(rate, 3600 if rate > 30 else 6 * 3600, (0.5, 0.65), lesen=False),
                       "leser": "keiner"})  # fmt: skip
    oben = []
    for rate in (10800, 11000, 12000, 14400, 18000, 21600, 36000, 72000):
        for tick in ((0.5, 0.5), (0.5, 0.52), (0.5, 0.65)):
            oben.append(await takt_lauf(rate, 600, tick))
    return {"bis_10800": laeufe, "ab_10800": oben, "schwall": await takt_schwall()}


# =============================================================================================
# Teil termin_alt: Vergleich alter Stand (vor B13-11) gegen neuen
# =============================================================================================
async def teil_termin_alt(pfad: str, anzahl: int = 5000) -> dict:
    ctx = await neuer_ctx()
    neu = await baue(ctx, "termin", anzahl)
    neu_mod = importlib.import_module(MODULE["termin"])
    spec = importlib.util.spec_from_file_location("alt_gen_termin", pfad)
    alt_mod = importlib.util.module_from_spec(spec)
    sys.modules["alt_gen_termin"] = alt_mod
    spec.loader.exec_module(alt_mod)  # registriert seinen Mock neu (gleiche Bausteinlogik)
    gen = alt_mod.AGENT(ctx, ctx.registry.get("gen-termin"))
    alt = [(i, await gen.build(i, gen.rng_for(i))) for i in range(1, anzahl + 1)]

    def maske(e, vor_w, vor_m) -> str:
        name = next(x["wert"] for x in e.soll["pii"] if x["art"] == "name")
        vorname, nachname = name.split(" ", 1)
        liste = vor_w if vorname in vor_w else vor_m
        marke = f"<V{'w' if liste is vor_w else 'm'}{liste.index(vorname)}>"
        p = {k: v for k, v in e.payload.items() if k != "eingang_sim"}
        roh = json.dumps({"p": p, "s": e.soll, "m": e.marker}, sort_keys=True, ensure_ascii=False)
        return roh.replace(f"{vorname} {nachname}", f"{marke} {nachname}")

    ungleich = [
        i for (i, a), (_j, b) in zip(alt, neu, strict=True)
        if maske(a, alt_mod.VORNAMEN_W, alt_mod.VORNAMEN_M) != maske(b, neu_mod.VORNAMEN_W, neu_mod.VORNAMEN_M)
    ]  # fmt: skip
    roh_gleich = sum(
        1 for (_i, a), (_j, b) in zip(alt, neu, strict=True) if a.payload["freitext"] == b.payload["freitext"]
    )
    ctx.store.close()
    return {
        "faelle": anzahl, "ungleich_nach_maskieren_des_vornamens": len(ungleich), "beispiele": ungleich[:5],
        "freitext_zeichengleich_ohne_maske": roh_gleich,
        "alte_vornamen": [*alt_mod.VORNAMEN_W, *alt_mod.VORNAMEN_M],
        "neue_vornamen": [*neu_mod.VORNAMEN_W, *neu_mod.VORNAMEN_M],
    }  # fmt: skip


async def main() -> None:
    teil = sys.argv[1]
    if teil == "termin_alt":
        ergebnis = await teil_termin_alt(sys.argv[2])
    else:
        ergebnis = await {"soll": teil_soll, "icd": teil_icd, "abrq": teil_abrq, "namen": teil_namen,
                          "takt": teil_takt}[teil]()  # fmt: skip
    print(json.dumps({teil: ergebnis}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
