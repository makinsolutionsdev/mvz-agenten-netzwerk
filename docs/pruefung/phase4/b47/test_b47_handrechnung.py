"""Zusage 1: Kennzahlen stimmen. Handrechnung aus den Rohdaten des eigenen Laufs (SQLite-Dateien und Gold
direkt gelesen, ohne `src/eval/akten.py` oder `src/eval/kennzahlen.py`), verglichen mit dem Ergebnis des
Codes (`kennzahlen_berechnen`). Die Handrechnung steht ausgedruckt im Log (pytest -s): Zeilen `B47-HAND`.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from collections import Counter, defaultdict

ZEIT = {"trace_id", "msg_id", "nachricht_id", "ts", "dauer_ms", "duration_ms", "eingang_sim", "created_sim"}


def _db(ordner, n):
    con = sqlite3.connect(os.path.join(ordner, f"lauf{n}.db"))
    con.row_factory = sqlite3.Row
    return con


def _gold(ordner, n):
    gold = {}
    with open(os.path.join(ordner, f"gold{n}.jsonl"), encoding="utf-8") as f:
        for zeile in f:
            if zeile.strip():
                g = json.loads(zeile)
                gold[g["case_id"]] = g
    return gold


def _ergebnisse(con):
    """{case_id: {agent: result}} – je Agent das jüngste Ergebnis (größte id)."""
    out = defaultdict(dict)
    for r in con.execute("SELECT case_id, agent, result FROM steps ORDER BY id"):
        out[r["case_id"]][r["agent"]] = json.loads(r["result"])
    return out


def _ausgabe(name, wert):
    print(f"B47-HAND {name}: {json.dumps(wert, ensure_ascii=False, sort_keys=True)}")


def _rang(werte, p):
    s = sorted(werte)
    return s[max(1, math.ceil(p / 100 * len(s))) - 1]


def test_routing_von_hand(b47_eval):
    con, gold = _db(b47_eval["ordner"], 1), _gold(b47_eval["ordner"], 1)
    res = _ergebnisse(con)
    typen = {r["case_id"]: r["type"] for r in con.execute("SELECT case_id, type FROM cases")}
    termin = [c for c, t in typen.items() if t == "termin"]
    fach = sum(
        res[c].get("intake-router-fachrichtung", {}).get("fachrichtung_code")
        == gold[c]["soll"]["fachrichtung_code"]
        for c in termin
    )
    ort = sum(
        res[c].get("intake-router-standort", {}).get("standort_code") == gold[c]["soll"]["standort_code"]
        for c in termin
    )
    typ = sum(
        res[c].get("intake-klassifizierer", {}).get("falltyp") == gold[c]["soll"]["falltyp"] for c in typen
    )
    ueb = [c for c, t in typen.items() if t == "ueberweisung" and "ueb-facharzt-matcher" in res[c]]
    matcher = sum(
        res[c]["ueb-facharzt-matcher"]["fachrichtung_code"] == gold[c]["soll"]["fachrichtung_code"]
        for c in ueb
    )
    hand = {
        "termin_fachrichtung": [fach, len(termin)],
        "termin_standort": [ort, len(termin)],
        "falltyp": [typ, len(typen)],
        "matcher": [matcher, len(ueb)],
    }
    _ausgabe("routing", hand)
    r = b47_eval["code"]["routing"]
    code = {
        "termin_fachrichtung": [r["termin_fachrichtung"]["zaehler"], r["termin_fachrichtung"]["nenner"]],
        "termin_standort": [r["termin_standort"]["zaehler"], r["termin_standort"]["nenner"]],
        "falltyp": [r["falltyp"]["zaehler"], r["falltyp"]["nenner"]],
        "matcher": [
            r["ueberweisung_fachrichtung_matcher"]["zaehler"],
            r["ueberweisung_fachrichtung_matcher"]["nenner"],
        ],
    }
    _ausgabe("routing_code", code)
    assert hand == code


def test_abrechnung_recall_precision_von_hand(b47_eval):
    con, gold = _db(b47_eval["ordner"], 1), _gold(b47_eval["ordner"], 1)
    res = _ergebnisse(con)
    tp, fp, fn = Counter(), Counter(), Counter()
    for c, g in gold.items():
        if g["type"] != "abrechnung":
            continue
        soll = {(f["art"], tuple(sorted(f["ziffern"]))) for f in g["soll"]["fehler"]}
        ist = {
            (f["art"], tuple(sorted(f["ziffern"])))
            for f in res[c].get("abr-korrektur-vorschlag", {}).get("fehler", [])
        }
        for art, _z in soll & ist:
            tp[art] += 1
        for art, _z in ist - soll:
            fp[art] += 1
        for art, _z in soll - ist:
            fn[art] += 1
    hand = {
        art: {"recall": [tp[art], tp[art] + fn[art]], "precision": [tp[art], tp[art] + fp[art]]}
        for art in sorted(set(tp) | set(fp) | set(fn))
    }
    hand["gesamt"] = {
        "recall": [sum(tp.values()), sum(tp.values()) + sum(fn.values())],
        "precision": [sum(tp.values()), sum(tp.values()) + sum(fp.values())],
    }
    _ausgabe("abrechnung", hand)
    a = b47_eval["code"]["abrechnung"]
    for art, w in hand.items():
        zeile = a["gesamt"] if art == "gesamt" else a["je_art"][art]
        assert [zeile["recall"]["zaehler"], zeile["recall"]["nenner"]] == w["recall"], art
        assert [zeile["precision"]["zaehler"], zeile["precision"]["nenner"]] == w["precision"], art
    # Arten ohne Soll- und ohne Ist-Einheit: Nenner 0 → kein Wert (nicht 0 %, nicht 100 %).
    for art, zeile in a["je_art"].items():
        if art not in hand:
            assert zeile["recall"]["wert"] is None and zeile["precision"]["wert"] is None, art


def test_belegtreue_von_hand(b47_eval):
    con, gold = _db(b47_eval["ordner"], 1), _gold(b47_eval["ordner"], 1)
    res = _ergebnisse(con)
    payload = {
        r["case_id"]: json.loads(r["payload"]) for r in con.execute("SELECT case_id, payload FROM cases")
    }
    belegt = gesamt = 0
    krit_lief = krit_ohne = 0
    for c, g in gold.items():
        if g["type"] != "arztbrief":
            continue
        texte = [
            payload[c].get("freitext") or "",
            res[c].get("ds-pii-scanner", {}).get("freitext_geschwaerzt") or "",
        ]
        for b in res[c].get("brief-entwurf", {}).get("belege", []):
            gesamt += 1
            q = (b.get("quelle") or "").strip()
            belegt += bool(q) and any(q in t for t in texte if t)
    for r in con.execute("SELECT outcome FROM steps WHERE agent='krit-belegtreue'"):
        krit_lief += 1
        krit_ohne += r["outcome"] != "reject"
    hand = {"belege_im_diktat": [belegt, gesamt], "briefe_ohne_ablehnung": [krit_ohne, krit_lief]}
    _ausgabe("belegtreue", hand)
    b = b47_eval["code"]["belegtreue"]
    assert [b["belege_im_diktat"]["zaehler"], b["belege_im_diktat"]["nenner"]] == hand["belege_im_diktat"]
    assert [b["briefe_ohne_ablehnung"]["zaehler"], b["briefe_ohne_ablehnung"]["nenner"]] == hand[
        "briefe_ohne_ablehnung"
    ]


def test_kritiker_befundquote_von_hand(b47_eval):
    hand = {}
    for p in b47_eval["proben"]:
        z = hand.setdefault(p["kritiker"], {"verf": 0, "verf_rej": 0, "art": 0, "unverf": 0, "unverf_rej": 0})
        if p["verfaelschung"]:
            z["verf"] += 1
            z["verf_rej"] += p["outcome"] == "reject"
            z["art"] += p["outcome"] == "reject" and p["befundart"] in p["arten"]
        else:
            z["unverf"] += 1
            z["unverf_rej"] += p["outcome"] == "reject"
    _ausgabe("kritiker", hand)
    code = b47_eval["code"]["kritiker"]
    assert set(hand) == set(code)
    for name, z in hand.items():
        c = code[name]
        assert [c["befundquote"]["zaehler"], c["befundquote"]["nenner"]] == [z["verf_rej"], z["verf"]], name
        assert [c["mit_erwarteter_art"]["zaehler"], c["mit_erwarteter_art"]["nenner"]] == [
            z["art"],
            z["verf"],
        ], name
        assert [c["fehlalarmquote"]["zaehler"], c["fehlalarmquote"]["nenner"]] == [
            z["unverf_rej"],
            z["unverf"],
        ], name


def test_dead_letter_und_kosten_von_hand(b47_eval):
    ordner, laeufe = b47_eval["ordner"], b47_eval["laeufe"]
    dead = gesendet = 0
    summe, faelle = Counter(), Counter()
    for lauf in laeufe:
        con = _db(ordner, lauf["nummer"])
        dead += con.execute("SELECT COUNT(*) FROM dead_letter").fetchone()[0]
        gesendet += lauf["gesendet"]  # Zähler am Bus; in SQLite nicht abgelegt
        schritte = con.execute("SELECT COUNT(*) FROM steps").fetchone()[0]
        assert lauf["gesendet"] >= schritte  # jeder gespeicherte Schritt wurde gesendet
        pb = {r["case_id"]: r["playbook"] for r in con.execute("SELECT case_id, playbook FROM case_state")}
        for p in pb.values():
            faelle[p] += 1
        for r in con.execute("SELECT case_id, cost_usd FROM llm_calls"):
            summe[pb.get(r["case_id"], "(ohne)")] += r["cost_usd"]
    je_fall = {p: round(summe[p] / faelle[p], 6) for p in faelle}
    hand = {
        "dead_letter": [dead, gesendet],
        "kosten_je_fall": je_fall,
        "ohne_fall_usd": round(summe["(ohne)"], 6),
    }
    _ausgabe("dead_letter_kosten", hand)
    d = b47_eval["code"]["dead_letter"]
    assert [d["zaehler"], d["nenner"]] == hand["dead_letter"]
    k = b47_eval["code"]["kosten"]["je_playbook"]
    assert {p: v["je_fall_usd"] for p, v in k.items()} == je_fall


def test_latenz_p50_von_hand(b47_eval):
    """Latenz aus `cases.created_real` und `case_state.updated_real`. Das gilt nur für Playbooks, deren
    Zustand nach der ersten Ruhelage nicht mehr wechselt (Termin, Arztbrief, Abrechnung). Für Überweisungen
    misst die Eval die Übergabe an den Befundrücklauf; die steht nach dem Lauf nicht mehr in SQLite."""
    ordner = b47_eval["ordner"]
    werte = defaultdict(list)
    for lauf in b47_eval["laeufe"]:
        con = _db(ordner, lauf["nummer"])
        for r in con.execute(
            "SELECT c.created_real, s.updated_real, s.playbook FROM cases c JOIN case_state s USING(case_id)"
        ):
            werte[r["playbook"]].append(max(0.0, r["updated_real"] - r["created_real"]))
    hand = {
        p: {"n": len(w), "p50": round(_rang(w, 50), 3), "p95": round(_rang(w, 95), 3)}
        for p, w in werte.items()
        if p != "ueberweisung_standard"
    }
    _ausgabe("latenz", hand)
    code = b47_eval["code"]["latenz"]
    _ausgabe("latenz_code", code)
    for p, w in hand.items():
        assert code[p]["n"] == w["n"], p
        # Die Eval nimmt das updated_real, das sie bei der ersten Ruhelage gesehen hat; in diesen
        # Playbooks ist es derselbe Wert wie am Ende.
        assert abs(code[p]["p50"] - w["p50"]) < 0.002, p
        assert abs(code[p]["p95"] - w["p95"]) < 0.002, p


def _ohne_zeit(v):
    if isinstance(v, dict):
        return {
            k: _ohne_zeit(x)
            for k, x in v.items()
            if k not in ZEIT and not k.endswith(("_sim", "_real", "_ts"))
        }
    if isinstance(v, list):
        return [_ohne_zeit(x) for x in v]
    return v


def test_wiederholbarkeit_von_hand(b47_eval):
    ordner = b47_eval["ordner"]
    abdruck = []
    for lauf in b47_eval["laeufe"]:
        con = _db(ordner, lauf["nummer"])
        je = defaultdict(list)
        for r in con.execute("SELECT case_id, step, agent, outcome, result FROM steps ORDER BY step"):
            je[r["case_id"]].append(
                (
                    r["step"],
                    r["agent"],
                    r["outcome"],
                    json.dumps(_ohne_zeit(json.loads(r["result"])), sort_keys=True),
                )
            )
        status = {r["case_id"]: r["status"] for r in con.execute("SELECT case_id, status FROM case_state")}
        abdruck.append({c: (status.get(c), sorted(je[c])) for c in status})
    gleich = sum(abdruck[0][c] == abdruck[1].get(c) for c in abdruck[0])
    hand = [gleich, len(abdruck[0])]
    _ausgabe("wiederholbarkeit", hand)
    w = b47_eval["code"]["wiederholbarkeit"]["gesamt"]
    assert [w["zaehler"], w["nenner"]] == hand


def test_bericht_json_in_docs_ist_in_sich_stimmig():
    """Der veröffentlichte Bericht: Kennzahlen, die sich aus den mitgelieferten Rohzeilen nachrechnen lassen."""
    pfad = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "eval-report.json")
    if not os.path.exists(pfad):  # in der Kopie im Container liegt docs/ unter /tmp/app/docs
        pfad = "docs/eval-report.json"
    d = json.load(open(pfad, encoding="utf-8"))
    kz = d["kennzahlen"]
    # Kritiker-Befundquote aus den 716 Rohproben
    for name, c in kz["kritiker"].items():
        eigene = [p for p in d["kritiker_proben"] if p["kritiker"] == name]
        verf = [p for p in eigene if p["verfaelschung"]]
        unverf = [p for p in eigene if not p["verfaelschung"]]
        assert c["befundquote"]["zaehler"] == sum(p["outcome"] == "reject" for p in verf)
        assert c["befundquote"]["nenner"] == len(verf)
        assert c["fehlalarmquote"]["zaehler"] == sum(p["outcome"] == "reject" for p in unverf)
        assert c["fehlalarmquote"]["nenner"] == len(unverf)
    assert len(d["kritiker_proben"]) == d["proben"]
    # Dead Letter: Summe der Läufe
    assert kz["dead_letter"]["nenner"] == sum(lauf["gesendet"] for lauf in d["laeufe"])
    assert kz["dead_letter"]["zaehler"] == sum(lauf["dead_letter"] for lauf in d["laeufe"])
    # Kosten je Fall = Summe / Fälle
    for p, v in kz["kosten"]["je_playbook"].items():
        assert abs(v["summe_usd"] / v["faelle"] - v["je_fall_usd"]) < 1e-6, p
    # Abrechnung gesamt = Summe der Arten
    a = kz["abrechnung"]
    assert a["gesamt"]["richtig"] == sum(z["richtig"] for z in a["je_art"].values())
    _ausgabe(
        "docs_eval_report_stimmig", {"proben": d["proben"], "dead_letter_nenner": kz["dead_letter"]["nenner"]}
    )
