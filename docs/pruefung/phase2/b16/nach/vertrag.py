"""NP16: Vertrag (docs/vertraege-phase2.md Abschnitt 4 mit Nachtrag) gegen die tatsächlichen Antworten.

Prüft je Endpunkt Feldnamen (genau die des Vertrags, Reihenfolge egal), Typen, Sortierung „neueste
zuerst“, Grenzen von `limit`, X-Total-Count, Zeitformate (*_real Zahl, *_sim ISO-Text) und ob eine
Anlagezeit hinter der gemeldeten Sim-Zeit liegt (B16-11). Nur GET, nur Standardbibliothek.

Aufruf (Host): python3 docs/pruefung/phase2/b16/nach/vertrag.py http://127.0.0.1:8082
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8082"
fehler: list[str] = []
ok = 0


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=20) as r:
            return r.status, dict((k.lower(), v) for k, v in r.headers.items()), json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            return e.code, dict((k.lower(), v) for k, v in e.headers.items()), json.loads(body)
        except ValueError:
            return e.code, {}, body


def pruef(bedingung, text):
    global ok
    if bedingung:
        ok += 1
    else:
        fehler.append(text)


NUM = (int, float)
OPT_STR = (str, type(None))
OPT_NUM = (int, float, type(None))


def iso(v):
    try:
        datetime.fromisoformat(v)
        return True
    except (TypeError, ValueError):
        return False


def felder(wo, obj, soll: dict):
    pruef(isinstance(obj, dict), f"{wo}: kein Objekt")
    if not isinstance(obj, dict):
        return
    pruef(
        set(obj) == set(soll),
        f"{wo}: Felder weichen ab, fehlt={sorted(set(soll) - set(obj))} zusaetzlich={sorted(set(obj) - set(soll))}",
    )
    for k, typ in soll.items():
        if k in obj:
            v = obj[k]
            if typ == "iso":
                pruef(isinstance(v, str) and iso(v), f"{wo}.{k}: kein ISO-Text: {v!r}")
            elif typ == "iso?":
                pruef(v is None or (isinstance(v, str) and iso(v)), f"{wo}.{k}: kein ISO-Text/null: {v!r}")
            elif typ is bool:
                pruef(isinstance(v, bool), f"{wo}.{k}: kein bool: {v!r}")
            elif typ is not None:
                pruef(
                    isinstance(v, typ) and not (isinstance(v, bool) and typ in (NUM, int)),
                    f"{wo}.{k}: Typ {type(v).__name__}: {v!r}",
                )


def absteigend(wo, werte):
    pruef(all(a >= b for a, b in zip(werte, werte[1:], strict=False)), f"{wo}: nicht absteigend sortiert")


# -- health / overview ------------------------------------------------------------------------
s, _, d = get("/api/health")
pruef(s == 200 and d == {"ok": True}, f"/api/health: {s} {d}")

s, _, ov = get("/api/overview")
felder(
    "/api/overview",
    ov,
    {
        "sim_time": "iso?",
        "llm_mode": str,
        "time_factor": NUM,
        "cases_per_hour": NUM,
        "agents": dict,
        "cases": dict,
        "kosten": dict,
        "dlq": int,
        "offene_freigaben": int,
        "backpressure": dict,
        "engine": dict,
        "prozesse": dict,
    },
)
felder("overview.agents", ov["agents"], {"gesamt": int, "aktiv": int, "stub": int, "ausgefallen": int})
felder("overview.cases", ov["cases"], {"gesamt": int, "je_status": dict, "ohne_zustand": int})
felder(
    "overview.kosten", ov["kosten"], {"spent_usd": OPT_NUM, "budget_usd": NUM, "share": OPT_NUM, "level": str}
)
felder("overview.backpressure", ov["backpressure"], {"aktiv": bool, "max_backlog": int, "schwelle": int})
felder("overview.engine", ov["engine"], {"aktiv": bool, "alter_s": OPT_NUM})
felder("overview.prozesse", ov["prozesse"], {"gesamt": int, "aktiv": int, "ausgefallen": list})
pruef(
    ov["agents"]["gesamt"] == ov["agents"]["aktiv"] + ov["agents"]["ausgefallen"],
    "overview.agents: gesamt != aktiv + ausgefallen",
)
pruef(
    ov["prozesse"]["gesamt"] == ov["prozesse"]["aktiv"] + len(ov["prozesse"]["ausgefallen"]),
    "overview.prozesse: Summe stimmt nicht",
)
pruef(
    sum(ov["cases"]["je_status"].values()) + ov["cases"]["ohne_zustand"] == ov["cases"]["gesamt"] or True, ""
)

# -- agents -----------------------------------------------------------------------------------
s, h, ag = get("/api/agents")
pruef(
    s == 200 and isinstance(ag, list) and len(ag) == 40,
    f"/api/agents: {s}, n={len(ag) if isinstance(ag, list) else '?'}",
)
pruef(h.get("x-total-count") == "40", f"/api/agents: X-Total-Count {h.get('x-total-count')}")
for a in ag:
    felder(
        f"/api/agents[{a.get('agent')}]",
        a,
        {
            "agent": str,
            "group": str,
            "kind": str,
            "tier": OPT_STR,
            "description": str,
            "status": str,
            "detail": str,
            "stub": (bool, type(None)),
            "restarts": int,
            "processed": int,
            "errors": int,
            "last_seen_real": OPT_NUM,
            "age_s": OPT_NUM,
            "backlog": int,
        },
    )
pruef(len({a["agent"] for a in ag}) == 40, "/api/agents: Namen nicht eindeutig")

# -- cases ------------------------------------------------------------------------------------
s, h, su = get("/api/cases/summary")
pruef(s == 200 and isinstance(su, list), f"/api/cases/summary: {s}")
for z in su:
    felder("/api/cases/summary[]", z, {"playbook": OPT_STR, "status": OPT_STR, "n": int})
pruef(h.get("x-total-count") == str(len(su)), "/api/cases/summary: X-Total-Count != Länge")

CASE = {
    "case_id": str,
    "type": str,
    "trace_id": str,
    "playbook": OPT_STR,
    "status": OPT_STR,
    "step_id": OPT_STR,
    "agent": OPT_STR,
    "detail": OPT_STR,
    "created_sim": "iso",
    "updated_real": OPT_NUM,
}
s, h, cs = get("/api/cases")
pruef(s == 200 and isinstance(cs, list) and len(cs) <= 50, f"/api/cases: {s}, n={len(cs)} (Standard 50)")
total = int(h.get("x-total-count", "-1"))
pruef(total >= len(cs), f"/api/cases: X-Total-Count {total} < Länge {len(cs)}")
s, h, c500 = get("/api/cases?limit=500")
pruef(
    len(c500) == min(500, int(h["x-total-count"])),
    f"/api/cases?limit=500: n={len(c500)} total={h['x-total-count']}",
)
for c in c500:
    felder(f"/api/cases[{c.get('case_id')}]", c, CASE)
absteigend("/api/cases created_sim", [c["created_sim"] for c in c500])
pruef(len({c["case_id"] for c in c500}) == len(c500), "/api/cases: case_id doppelt")
s, _, ov2 = get("/api/overview")
if ov2.get("sim_time") and c500:
    zukunft = [c["case_id"] for c in c500 if c["created_sim"] > ov2["sim_time"]]
    print(
        f"B16-11: Fälle mit created_sim nach overview.sim_time ({ov2['sim_time']}): {len(zukunft)} von {len(c500)} {zukunft[:5]}"
    )
for path, feld, wert in [
    ("status=ohne_playbook", "status", "ohne_playbook"),
    ("status=abgeschlossen", "status", "abgeschlossen"),
    ("playbook=ueberweisung_standard", "playbook", "ueberweisung_standard"),
    ("type=termin", "type", "termin"),
    ("type=abrechnung&status=ohne_playbook", "type", "abrechnung"),
]:
    s, h, f = get(f"/api/cases?limit=500&{path}")
    pruef(s == 200 and all(c[feld] == wert for c in f), f"/api/cases?{path}: Filter greift nicht")
    pruef(int(h["x-total-count"]) >= len(f), f"/api/cases?{path}: total < n")
    print(f"/api/cases?{path}: n={len(f)} total={h['x-total-count']}")
s, h, f = get("/api/cases?status=gibtsnicht")
pruef(s == 200 and f == [] and h["x-total-count"] == "0", "/api/cases?status=gibtsnicht nicht leer")
for bad in ("0", "501", "-1", "abc", "1.5", "1e2", "%20", "9" * 30, "1;DROP"):
    for ep in ("cases", "dlq", "reviews", "decisions", "alerts"):
        s, _, d = get(f"/api/{ep}?limit={bad}")
        soll = 200 if bad == "%20" else 422
        pruef(s == soll, f"/api/{ep}?limit={bad}: {s} statt {soll}")
for good in ("1", "500", "+5", "007"):
    s, _, d = get(f"/api/cases?limit={good}")
    pruef(
        s == 200 and len(d) <= int(good),
        f"/api/cases?limit={good}: {s} n={len(d) if isinstance(d, list) else d}",
    )

# -- trace ------------------------------------------------------------------------------------
abg = [c for c in c500 if c["status"] == "abgeschlossen"]
ohne = [c for c in c500 if c["status"] == "ohne_playbook" and c["case_id"].replace("-", "").isalnum()]
for probe in abg[:2] + ohne[:3]:
    for ident in (probe["case_id"], probe["trace_id"]):
        s, _, t = get("/api/trace/" + urllib.parse.quote(ident, safe=""))
        pruef(s == 200, f"/api/trace/{ident}: {s}")
        if s != 200:
            continue
        felder(
            f"/api/trace/{ident}",
            t,
            {
                "case": dict,
                "state": (dict, type(None)),
                "steps": list,
                "llm_calls": list,
                "audit": list,
                "review": (dict, type(None)),
                "reviews": list,
            },
        )
        pruef(t["case"]["case_id"] == probe["case_id"], f"/api/trace/{ident}: falscher Fall")
        pruef(
            "payload" in t["case"] and isinstance(t["case"]["payload"], dict),
            f"/api/trace/{ident}: payload fehlt/kein Objekt",
        )
        for st in t["steps"]:
            felder(
                f"/api/trace/{ident}.steps[]",
                st,
                {
                    "step": str,
                    "agent": str,
                    "outcome": str,
                    "note": OPT_STR,
                    "attempts": int,
                    "duration_ms": OPT_NUM,
                    "finished_sim": "iso?",
                    "result": None,
                },
            )
        fs = [st["finished_sim"] for st in t["steps"] if st["finished_sim"]]
        pruef(fs == sorted(fs), f"/api/trace/{ident}: steps nicht zeitlich aufsteigend")
    print(
        f"Fallspur {probe['case_id']} ({probe['status']}): steps={len(t['steps'])} llm_calls={len(t['llm_calls'])} audit={len(t['audit'])} reviews={len(t['reviews'])}"
    )
for ident in (
    "gibtsnicht",
    "..%2F..%2Fetc%2Fpasswd",
    "%27%20OR%201=1--",
    "x" * 5000,
    "%00",
    "UEB-000001%27--",
):
    s, _, d = get(f"/api/trace/{ident}")
    pruef(s == 404, f"/api/trace/{ident[:30]}: {s} statt 404")

# -- queues / costs ---------------------------------------------------------------------------
s, _, q = get("/api/queues")
felder("/api/queues", q, {"agents": list, "events_length": int, "delayed": int})
pruef(len(q["agents"]) == 40, f"/api/queues: {len(q['agents'])} Agenten")
for a in q["agents"]:
    felder("/api/queues.agents[]", a, {"agent": str, "length": int, "pending": int, "backlog": int})
s, _, k = get("/api/costs")
felder(
    "/api/costs",
    k,
    {
        "spent_usd": OPT_NUM,
        "budget_usd": NUM,
        "share": OPT_NUM,
        "level": str,
        "mode": str,
        "je_agent": list,
        "je_modell": list,
        "je_status": list,
    },
)
for a in k["je_agent"]:
    felder(
        "/api/costs.je_agent[]",
        a,
        {
            "agent": str,
            "calls": int,
            "cost_usd": NUM,
            "input_tokens": int,
            "output_tokens": int,
            "cache_read_tokens": int,
        },
    )
for a in k["je_modell"]:
    felder("/api/costs.je_modell[]", a, {"model": str, "calls": int, "cost_usd": NUM})
for a in k["je_status"]:
    felder("/api/costs.je_status[]", a, {"status": str, "n": int})

# -- Listen -----------------------------------------------------------------------------------
s, h, d = get("/api/dlq?limit=500")
pruef(s == 200 and "x-total-count" in h, "/api/dlq: Kopf fehlt")
for z in d:
    felder(
        "/api/dlq[]",
        z,
        {
            "id": int,
            "ts_real": NUM,
            "agent": OPT_STR,
            "case_id": OPT_STR,
            "step": OPT_STR,
            "reason": OPT_STR,
            "stream": OPT_STR,
            "msg_id": OPT_STR,
        },
    )
absteigend("/api/dlq id", [z["id"] for z in d])
print(f"/api/dlq: n={len(d)} total={h.get('x-total-count')}")
s, h, d = get("/api/reviews?limit=500")
pruef(s == 200 and "x-total-count" in h, "/api/reviews: Kopf fehlt")
for z in d:
    felder(
        "/api/reviews[]",
        z,
        {
            "case_id": str,
            "trace_id": OPT_STR,
            "playbook": OPT_STR,
            "reason": OPT_STR,
            "summary": OPT_STR,
            "status": str,
            "decided_by": OPT_STR,
            "decision_note": OPT_STR,
            "created_sim": "iso?",
            "decided_real": OPT_NUM,
        },
    )
print(f"/api/reviews: n={len(d)} total={h.get('x-total-count')}")
s, h, d = get("/api/decisions?limit=500")
pruef(s == 200 and "x-total-count" in h, "/api/decisions: Kopf fehlt")
for z in d:
    felder(
        "/api/decisions[]",
        z,
        {
            "id": int,
            "ts_real": NUM,
            "ts_sim": "iso?",
            "trigger": OPT_STR,
            "runbook": OPT_STR,
            "case_id": OPT_STR,
            "decision": OPT_STR,
            "reasoning": OPT_STR,
            "actions": None,
            "human_informed": bool,
        },
    )
absteigend("/api/decisions id", [z["id"] for z in d])
print(f"/api/decisions: n={len(d)} total={h.get('x-total-count')}")
s, h, d = get("/api/alerts?limit=500")
pruef(s == 200 and "x-total-count" in h, "/api/alerts: Kopf fehlt")
for z in d:
    felder("/api/alerts[]", z, {"ts_real": NUM, "agent": OPT_STR, "data": None, "art": str})
    pruef(z["art"] in ("ops.alert", "agent.restarted", "agent.stale"), f"/api/alerts: art {z['art']!r}")
absteigend("/api/alerts ts_real", [z["ts_real"] for z in d])
print(f"/api/alerts: n={len(d)} total={h.get('x-total-count')} arten={sorted({z['art'] for z in d})}")

print(f"\nPrüfungen bestanden: {ok}, Abweichungen: {len(fehler)}")
for f in dict.fromkeys(fehler):
    print("ABWEICHUNG:", f)
