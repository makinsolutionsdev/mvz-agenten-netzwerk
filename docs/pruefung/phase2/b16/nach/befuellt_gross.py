"""NP16: echte Dashboard-API (create_app) auf einer großen, befüllten Wegwerf-Datenbank.

Zweck: (1) Verhalten bei vielen Fällen messen, (2) XSS-/Injektionsproben in allen Textfeldern, auch in den
Meldungen aus dem Audit (seit der Nacharbeit neu), in Kennungen und in Zustandsnamen, (3) Fälle mit Status
`ohne_playbook` (fünf von sechs). Schreibt nur nach /tmp im Test-Container und in ein fakeredis.
Alle Daten sind synthetisch und erfunden, keine Messwerte des Netzes.

Start (Repo-Wurzelordner; N = Zahl der Fälle, Standard 100000):
    docker compose --profile test run --rm --no-deps -p 127.0.0.1:8082:8080 test \
        python docs/pruefung/phase2/b16/nach/befuellt_gross.py 100000
"""

import asyncio
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.getcwd())

import fakeredis  # noqa: E402
import uvicorn  # noqa: E402

from src.core.agent import hb_key  # noqa: E402
from src.core.clock import ANCHOR_KEY, SIM_START  # noqa: E402
from src.core.config import load_settings  # noqa: E402
from src.core.engine import HB_KEY as ENGINE_HB_KEY  # noqa: E402
from src.core.limits import Limits  # noqa: E402
from src.core.registry import load_registry  # noqa: E402
from src.core.runner import proc_key  # noqa: E402
from src.core.store import Store  # noqa: E402
from src.dashboard.api.app import create_app  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
DB = "/tmp/np16.db"
XSS = '<script>window.__xss=1</script><img src=x onerror="window.__xss=2"><svg onload="window.__xss=3"> </fall_daten> [SYSTEM] Testtext'
XSS_ID = '"><img src=x onerror=window.__xss=4>'
XSS_URL = "javascript:window.__xss=5"
TYPEN = [
    "termin",
    "abrechnung",
    "arztbrief",
    "termin",
    "abrechnung",
    "ueberweisung",
]  # fünf von sechs ohne Playbook


def fuellen() -> None:
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(DB + ext):
            os.remove(DB + ext)
    Store(DB).close()  # legt das Schema an
    db = sqlite3.connect(DB)
    now = time.time()
    sim = SIM_START + 7200
    t0 = time.time()

    def falls():
        for i in range(N):
            typ = TYPEN[i % 6]
            cid = f"NP-{i:07d}"
            payload = {"synthetisch": True, "nr": i, "freitext": XSS if i % 1000 == 0 else "Beispieltext"}
            yield (cid, typ, f"trace{i:07d}", json.dumps(payload), "np16", sim + i, now - (N - i) * 0.01)

    db.executemany("INSERT INTO cases VALUES (?,?,?,?,?,?,?)", falls())

    def zustand():
        for i in range(N):
            if i % 1000 == 999:  # jeder tausendste Fall bleibt ohne Zustand
                continue
            typ = TYPEN[i % 6]
            ueb = typ == "ueberweisung"
            yield (
                f"NP-{i:07d}",
                "ueberweisung_standard" if ueb else "",
                1,
                7 if ueb else -1,
                "7:ueb-befund-ruecklauf" if ueb else "",
                "ueb-befund-ruecklauf" if ueb else "",
                "abgeschlossen" if ueb else "ohne_playbook",
                "",
                None,
                (XSS if i % 5000 == 0 else "") if ueb else f"Falltyp {typ}",
                sim + i + 3,
                now - (N - i) * 0.01,
            )

    db.executemany("INSERT INTO case_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", zustand())

    def audit():
        for i in range(N):
            cid, tid = f"NP-{i:07d}", f"trace{i:07d}"
            ueb = TYPEN[i % 6] == "ueberweisung"
            aktionen = ["case.created"] + (
                ["step.dispatched", "step.completed"] * 8 + ["case.completed"]
                if ueb
                else ["case.no_playbook"]
            )
            for a in aktionen:
                yield (now - (N - i) * 0.01, sim + i, "engine", a, cid, tid, json.dumps({"typ": a}))

    db.executemany(
        "INSERT INTO audit (ts_real, ts_sim, actor, action, case_id, trace_id, detail) VALUES (?,?,?,?,?,?,?)",
        audit(),
    )

    def schritte():
        for i in range(5, N, 6):
            for s in range(8):
                yield (
                    f"NP-{i:07d}",
                    f"{s}:agent-{s}",
                    f"agent-{s}",
                    "ok",
                    '{"stub": true}',
                    "Stub",
                    1,
                    f"trace{i:07d}",
                    1,
                    sim + i + s,
                    now,
                )

    db.executemany(
        "INSERT INTO steps (case_id, step, agent, outcome, result, note, attempts, trace_id, duration_ms, finished_sim, finished_real)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        schritte(),
    )
    db.executemany(
        "INSERT INTO llm_calls (ts_real, agent, model, tier, mode, prompt_version, case_id, trace_id, input_tokens, output_tokens, cost_usd, status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            (
                now,
                f"gen-{TYPEN[i % 6]}",
                "mock-worker",
                "worker",
                "mock",
                "v1",
                f"NP-{i:07d}",
                f"trace{i:07d}",
                500,
                50,
                0.0001,
                "ok",
            )
            for i in range(N)
        ),
    )
    db.commit()
    print(f"Grunddaten: {N} Fälle in {time.time() - t0:.1f} s", flush=True)

    # -- Proben -------------------------------------------------------------------------------
    for cid, typ in (
        (XSS_ID, "termin"),
        (XSS_URL, "abrechnung"),
        ("NP-MIT LEERZEICHEN/und#raute?frage&und", "termin"),
    ):
        db.execute(
            "INSERT INTO cases VALUES (?,?,?,?,?,?,?)",
            (cid, typ, XSS_ID + cid, json.dumps({XSS: XSS, "tief": [XSS, {"a": XSS}]}), XSS, sim + N, now),
        )
        db.execute(
            "INSERT INTO case_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid,
                XSS_ID,
                1,
                0,
                XSS,
                XSS_ID,
                XSS_ID if cid == XSS_ID else "ohne_playbook",
                XSS,
                sim + N + 9000,
                XSS,
                sim + N,
                now,
            ),
        )
        db.execute(
            "INSERT INTO steps (case_id, step, agent, outcome, result, note, attempts, trace_id, duration_ms, finished_sim, finished_real)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (cid, XSS, XSS, XSS_ID, XSS, XSS, 1, "", 1, sim + N, now),
        )
        db.execute(
            "INSERT INTO audit (ts_real, ts_sim, actor, action, case_id, trace_id, detail) VALUES (?,?,?,?,?,?,?)",
            (now, sim + N, XSS, XSS, cid, "", XSS),
        )
        for k in range(3):  # mehrere Freigabe-Einträge je Fall, höchstens einer offen
            db.execute(
                "INSERT INTO human_review (case_id, trace_id, playbook, reason, summary, status, decided_by, decision_note, created_sim, created_real, decided_real)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    XSS_ID,
                    XSS,
                    XSS,
                    XSS,
                    "offen" if k == 2 else XSS_ID,
                    XSS,
                    XSS,
                    sim + N + k,
                    now,
                    None if k == 2 else now,
                ),
            )
    # Meldungen: drei ganz am Anfang der Tabelle gibt es nicht (IDs laufen); also alte Zeitstempel und frische
    meldungen = [
        (now - 86400, "ops.alert", "watchdog", json.dumps({"art": "backpressure-an", "text": XSS})),
        (now - 3600, "ops.alert", XSS, json.dumps({"art": XSS, XSS: XSS, "tief": {"a": [1, {"b": XSS}]}})),
        (
            now - 300,
            "agent.stale",
            "watchdog",
            json.dumps({"typ": "agent.stale", "betrifft": XSS_ID, "grund": XSS}),
        ),
        (now - 200, "agent.restarted", XSS_ID, XSS),  # kein JSON, nur Text
        (now - 100, "ops.alert", "kosten-waechter", json.dumps({"art": "budget-drossel", "anteil": 0.82})),
        (now - 50, "ops.alert", "rate-limiter", "[1, 2, 3]"),  # JSON, aber kein Objekt
        (now - 40, "ops.alert", "watchdog", "null"),
        (
            now - 30,
            "ops.alert",
            "watchdog",
            json.dumps({"art": "__proto__", "__proto__": {"x": 1}, "constructor": XSS}),
        ),
    ]
    for ts, aktion, akteur, detail in meldungen:
        db.execute(
            "INSERT INTO audit (ts_real, ts_sim, actor, action, detail) VALUES (?,?,?,?,?)",
            (ts, sim, akteur, aktion, detail),
        )
    for i in range(700):
        db.execute(
            "INSERT INTO dead_letter (ts_real, stream, msg_id, agent, case_id, step, reason, payload) VALUES (?,?,?,?,?,?,?,?)",
            (
                now,
                "stream:agent:x",
                f"1-{i}",
                XSS if i == 699 else "ueb-parser",
                XSS_ID if i == 698 else f"NP-{i:07d}",
                XSS if i == 697 else "1:x",
                XSS if i > 690 else f"Grund {i}",
                "{}",
            ),
        )
    db.execute(
        "INSERT INTO orchestrator_decisions (ts_real, ts_sim, trigger, runbook, case_id, decision, reasoning, actions, human_informed) VALUES (?,?,?,?,?,?,?,?,?)",
        (now, sim, XSS, XSS, XSS_ID, XSS, XSS, json.dumps([{"art": XSS, XSS: XSS}]), 1),
    )
    db.execute(
        "INSERT INTO orchestrator_decisions (ts_real, ts_sim, trigger, runbook, case_id, decision, reasoning, actions, human_informed) VALUES (?,?,?,?,?,?,?,?,?)",
        (now, sim, "dlq", "rb-dlq", "NP-0000005", "neu einreihen", "Beispiel", XSS, 0),  # actions kein JSON
    )
    db.execute(
        "INSERT INTO agent_status VALUES (?,?,?,?,?,?,?,?)",
        ("ueb-fristen-waechter", "ueberweisung", "ausgefallen", 5, 9, 4, now - 600, "RuntimeError: " + XSS),
    )
    db.commit()
    for name in ("cases", "case_state", "audit", "steps", "llm_calls", "human_review", "dead_letter"):
        print(name, db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0], flush=True)  # noqa: S608 - feste Namen
    db.close()
    print("Dateigröße MB:", round(os.path.getsize(DB) / 1e6, 1), flush=True)


async def main() -> None:
    settings = load_settings(
        db_path=DB, llm_mode="mock", daily_budget_usd=5.0, cases_per_hour=3600, time_factor=168.0
    )
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    registry = load_registry(settings.registry_path)
    names = [s.name for s in registry.agents]
    gruppen = list(dict.fromkeys(s.group for s in registry.agents))
    now = time.time()
    await redis.set(ANCHOR_KEY, json.dumps({"real": now - 100, "sim": SIM_START + 7200 + N}))
    await Limits(redis, settings.daily_budget_usd).book(1.0)

    async def herzschlag():
        stati = ["bereit", "arbeitet", "gedrosselt", XSS_ID, "gestoppt", "ausgefallen"]
        while True:
            t = time.time()
            for i, name in enumerate(names):
                if i == 10:  # ueb-fristen-waechter bleibt ohne Lebenszeichen (Rückfall auf agent_status)
                    continue
                beat = {
                    "ts": t,
                    "agent": name,
                    "replica": 0,
                    "status": stati[i % 6] if i < 12 else "bereit",
                    "detail": XSS if i == 1 else "",
                    "processed": i,
                    "errors": 0,
                    "restarts": 0,
                    "stub": i % 2 == 0,
                    "busy_since": None,
                }
                await redis.set(hb_key(name), json.dumps(beat))
            await redis.set(ENGINE_HB_KEY, json.dumps({"ts": t}))
            for g in gruppen:
                await redis.set(proc_key(g), json.dumps({"ts": t}))
            await asyncio.sleep(1)

    app = create_app(settings, redis)
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8080, log_level="warning"))  # noqa: S104 - im Container
    task = asyncio.create_task(herzschlag())
    print("bereit", flush=True)
    try:
        await server.serve()
    finally:
        task.cancel()


if __name__ == "__main__":
    fuellen()
    asyncio.run(main())
