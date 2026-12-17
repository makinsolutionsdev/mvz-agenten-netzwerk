"""NP16: Zeitreihe der API, eine Zeile je Sekunde (Störfälle B16-4, B16-5, B16-6).

Je Zeile: Uhrzeit, Sekunde, HTTP-Status und Kurzfassung von /api/overview, Status eines Agenten aus
/api/agents, Zahl der Meldungen (/api/alerts, X-Total-Count) und die neueste Meldung.
Nur GET, nur Standardbibliothek.

Aufruf (Host): python3 docs/pruefung/phase2/b16/nach/zeitreihe.py http://127.0.0.1:8082 ueb-parser 45
"""

import json
import sys
import time
import urllib.error
import urllib.request

BASE, AGENT, SEK = sys.argv[1], sys.argv[2], int(sys.argv[3])


def get(path):
    t0 = time.time()
    try:
        with urllib.request.urlopen(BASE + path, timeout=2) as r:
            return r.status, r.headers.get("X-Total-Count"), json.loads(r.read()), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, None, None, time.time() - t0
    except Exception as e:  # noqa: BLE001 - jede Störung ist hier ein Messwert
        return type(e).__name__, None, None, time.time() - t0


start = time.time()
for i in range(SEK):
    so, _, ov, dt = get("/api/overview")
    sa, _, ag, _ = get("/api/agents")
    sl, total, al, _ = get("/api/alerts?limit=1")
    teile = [time.strftime("%H:%M:%S"), f"t={i:02d}", f"overview[{so},{dt:.2f}s]"]
    if ov:
        teile.append(
            "agents={aktiv}/{gesamt} engine={e} alter={a} proz={p}/{pg} aus={aus} faelle={f} ohne_zustand={oz}".format(
                aktiv=ov["agents"]["aktiv"],
                gesamt=ov["agents"]["gesamt"],
                e=ov["engine"]["aktiv"],
                a=ov["engine"]["alter_s"],
                p=ov["prozesse"]["aktiv"],
                pg=ov["prozesse"]["gesamt"],
                aus=",".join(ov["prozesse"]["ausgefallen"]) or "-",
                f=ov["cases"]["gesamt"],
                oz=ov["cases"]["ohne_zustand"],
            )
        )
    teile.append(f"agents[{sa}]")
    if ag:
        x = next(a for a in ag if a["agent"] == AGENT)
        teile.append(
            f"{AGENT}: status={x['status']!r} detail={x['detail']!r} restarts={x['restarts']} age_s={x['age_s']}"
        )
    teile.append(f"alerts[{sl}] total={total}")
    if al:
        teile.append(f"neueste={al[0]['art']}/{al[0]['agent']}")
    print(" | ".join(teile), flush=True)
    time.sleep(max(0.0, start + i + 1 - time.time()))
