"""NP16 zu B16-3: Wie lange dauert das Beenden des Dashboard-Dienstes bei offenen SSE-Verbindungen?

Öffnet N SSE-Verbindungen (curl), wartet, bis jede mindestens ein `update` hat, misst dann
`docker compose restart dashboard` und danach, wie lange es bis zur ersten 200 von /api/health dauert.
Gegenprobe ohne offene Verbindung. B16 maß vor der Nacharbeit 40 s bzw. 41 s mit und 1 s ohne Verbindung.

Aufruf (Host, Repo-Wurzelordner): python3 docs/pruefung/phase2/b16/nach/b16-3_beenden.py http://127.0.0.1:8082 3
"""

import subprocess
import sys
import tempfile
import time
import urllib.request

BASE = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 3


def gesund(max_s=60.0):
    t0 = time.time()
    while time.time() - t0 < max_s:
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=1) as r:
                if r.status == 200:
                    return time.time() - t0
        except Exception:  # noqa: BLE001, S110 - Dienst startet noch
            pass
        time.sleep(0.2)
    return None


def messen(titel, verbindungen):
    procs, dateien = [], []
    for _ in range(verbindungen):
        f = tempfile.NamedTemporaryFile("w+", suffix=".sse")  # noqa: SIM115 - bleibt bis zum Ende offen
        dateien.append(f)
        procs.append(subprocess.Popen(["curl", "-s", "-N", BASE + "/api/stream"], stdout=f))
    if verbindungen:
        t0 = time.time()
        while time.time() - t0 < 15 and not all("event: update" in open(f.name).read() for f in dateien):
            time.sleep(0.3)
    t0 = time.time()
    subprocess.run(["docker", "compose", "restart", "dashboard"], check=True, capture_output=True)
    dauer = time.time() - t0
    wieder = gesund()
    enden = [p.wait(timeout=10) if verbindungen else None for p in procs]
    updates = [open(f.name).read().count("event: update") for f in dateien]
    print(
        f"{titel}: offene SSE-Verbindungen={verbindungen} (updates je Verbindung vor dem Ende: {updates}), "
        f"`docker compose restart dashboard` = {dauer:.1f} s, danach /api/health 200 nach {wieder:.1f} s, "
        f"curl-Exitcodes {enden}"
    )


messen("ohne Verbindung", 0)
messen("mit Verbindungen", N)
messen("mit Verbindungen (Wiederholung)", N)
