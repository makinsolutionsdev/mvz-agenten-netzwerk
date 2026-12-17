"""NP16: Zahlenvergleich API ↔ Quelle. Liest die Ausgabe von quelle.py (JSON-Datei) und fragt die API ab.

Voraussetzung: Fallstrom gestoppt und Netz leergelaufen, sonst laufen die Zahlen zwischen beiden Abfragen weiter.
Aufruf (Host):
    docker compose exec -T dashboard python - < docs/pruefung/phase2/b16/nach/quelle.py > /tmp/np16.quelle.json
    python3 docs/pruefung/phase2/b16/nach/vergleich.py http://127.0.0.1:8082 /tmp/np16.quelle.json
"""

import json
import sys
import urllib.request

BASE, DATEI = sys.argv[1], sys.argv[2]
Q = json.load(open(DATEI))
R = Q["redis"]


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return json.loads(r.read()), r.headers.get("X-Total-Count")


ov, _ = get("/api/overview")
ag, _ = get("/api/agents")
su, _ = get("/api/cases/summary")
qu, _ = get("/api/queues")
co, _ = get("/api/costs")
al, al_total = get("/api/alerts?limit=500")
zeilen = []


def z(name, api, quelle, toleranz=0.0):
    gleich = api == quelle or (
        isinstance(api, int | float) and isinstance(quelle, int | float) and abs(api - quelle) <= toleranz
    )
    zeilen.append((name, api, quelle, "gleich" if gleich else "ABWEICHUNG"))


z("Fälle gesamt (overview.cases.gesamt ↔ COUNT cases)", ov["cases"]["gesamt"], Q["cases_gesamt"])
z(
    "Fälle je Status (overview.cases.je_status ↔ case_state GROUP BY status)",
    ov["cases"]["je_status"],
    Q["case_state_je_status"],
)
z(
    "Fälle ohne Zustand (overview.cases.ohne_zustand ↔ cases ohne case_state)",
    ov["cases"]["ohne_zustand"],
    Q["cases_ohne_zustand"],
)
z(
    "Fälle je Playbook und Status (/api/cases/summary ↔ GROUP BY playbook, status)",
    su,
    Q["case_state_je_playbook_status"],
)
for typ, n in sorted(Q["cases_je_typ"].items()):
    _, total = get(f"/api/cases?type={typ}&limit=1")
    z(f"Fälle vom Typ {typ} (X-Total-Count ↔ COUNT)", int(total), n)
for status, n in sorted(Q["case_state_je_status"].items()):
    _, total = get(f"/api/cases?status={status}&limit=1")
    z(f"Fälle im Status {status} (X-Total-Count ↔ COUNT)", int(total), n)
z("Dead Letter (overview.dlq ↔ COUNT dead_letter)", ov["dlq"], Q["dead_letter"])
z(
    "Offene Freigaben (overview.offene_freigaben ↔ human_review offen)",
    ov["offene_freigaben"],
    Q["human_review_offen"],
)
z(
    "Tagesbudget (overview.kosten.spent_usd ↔ Redis budget:spent:<Tag>)",
    ov["kosten"]["spent_usd"],
    float(R["budget_spent_heute"] or 0),
    1e-12,
)
z("Tagesbudget (costs.spent_usd ↔ Redis)", co["spent_usd"], float(R["budget_spent_heute"] or 0), 1e-12)
z(
    "Kosten gesamt (Summe costs.je_agent.cost_usd ↔ SUM llm_calls.cost_usd)",
    round(sum(a["cost_usd"] for a in co["je_agent"]), 9),
    round(Q["llm_calls_gesamt"]["cost"] or 0, 9),
)
z(
    "Aufrufe gesamt (Summe costs.je_agent.calls ↔ COUNT llm_calls)",
    sum(a["calls"] for a in co["je_agent"]),
    Q["llm_calls_gesamt"]["n"],
)
api_agent = {
    a["agent"]: (a["calls"], round(a["cost_usd"], 9), a["input_tokens"], a["output_tokens"])
    for a in co["je_agent"]
}
src_agent = {
    a["agent"]: (a["calls"], round(a["cost_usd"], 9), a["input_tokens"], a["output_tokens"])
    for a in Q["llm_calls_je_agent"]
}
z(f"Kosten je Agent, {len(src_agent)} Agenten (calls, cost, input, output)", api_agent, src_agent)
z(
    "Aufrufe je Modell",
    {m["model"]: (m["calls"], round(m["cost_usd"], 9)) for m in co["je_modell"]},
    {m["model"]: (m["calls"], round(m["cost_usd"], 9)) for m in Q["llm_calls_je_modell"]},
)
z(
    "Aufrufe je Status",
    {m["status"]: m["n"] for m in co["je_status"]},
    {m["status"]: m["n"] for m in Q["llm_calls_je_status"]},
)
z(
    "Agenten mit Lebenszeichen (overview.agents.aktiv ↔ hb:<agent>:* höchstens 8 s alt (stale_after_s))",
    ov["agents"]["aktiv"],
    R["hb_agenten_juenger_15s"],
)
z("davon Stub (overview.agents.stub ↔ hb mit stub)", ov["agents"]["stub"], R["hb_agenten_stub"])
z(
    "Neustarts (Summe /api/agents.restarts ↔ Summe hb.restarts)",
    sum(a["restarts"] for a in ag),
    R["hb_restarts_summe"],
)
z(
    "Prozesse aktiv (overview.prozesse.aktiv ↔ hb:proc:* höchstens 8 s alt)",
    ov["prozesse"]["aktiv"],
    sum(1 for a in R["hb_proc"].values() if a <= 8),
)
z(
    "Engine aktiv (overview.engine.aktiv ↔ hb:engine vorhanden und jung)",
    ov["engine"]["aktiv"],
    R["hb_engine_alter_s"] is not None and R["hb_engine_alter_s"] <= 8,
)
z("Ereignisstrom (queues.events_length ↔ XLEN stream:events)", qu["events_length"], R["xlen_stream_events"])
z("Zurückgestellt (queues.delayed ↔ ZCARD bus:delayed)", qu["delayed"], R["zcard_bus_delayed"])
z(
    "Rückstau gesamt (Summe queues.agents.backlog ↔ Summe pending+lag)",
    sum(a["backlog"] for a in qu["agents"]),
    sum((g[1] or 0) + (g[2] or 0) for s in R["streams"].values() for g in s["gruppen"]),
)
z(
    "Meldungen (X-Total-Count /api/alerts ↔ audit mit den drei Aktionen)",
    int(al_total),
    Q["audit_meldungen"]["n"],
)
for fall in Q["letzter_abgeschlossener_ueb_fall"]:
    t, _ = get(f"/api/trace/{fall['case_id']}")
    z(
        f"Fallspur {fall['case_id']} (steps, llm_calls, audit)",
        (len(t["steps"]), len(t["llm_calls"]), len(t["audit"])),
        (fall["steps"], fall["llm_calls"], fall["audit"]),
    )

print("| Wert | API | Quelle | Ergebnis |\n|---|---|---|---|")
for name, api, quelle, erg in zeilen:
    a, q_ = json.dumps(api, ensure_ascii=False), json.dumps(quelle, ensure_ascii=False)
    if len(a) > 90:
        a, q_ = a[:87] + "…", q_[:87] + "…"
    print(f"| {name} | {a} | {q_} | {erg} |")
print(f"\n{len(zeilen)} Vergleiche, Abweichungen: {sum(1 for x in zeilen if x[3] != 'gleich')}")
