"""B01: Garantie 8 – 9 Prozesse schreiben gleichzeitig in dieselbe SQLite-Datei."""

from __future__ import annotations

import multiprocessing as mp
import time


def _worker(path: str, idx: int, n: int, q) -> None:
    from src.core.store import Store

    store = Store(path)
    errors, worst = 0, 0.0
    for i in range(n):
        t = time.monotonic()
        try:
            store.save_step(f"c{idx}-{i}", "0:x", f"a{idx}", "ok", {"i": i, "pad": "x" * 2000}, finished_sim=1.0)
            store.audit(f"a{idx}", "test", ts_sim=1.0, case_id=f"c{idx}-{i}", detail={"i": i})
            store.set_agent_status(f"a{idx}", "g", "bereit", processed=i)
            store.get_step(f"c{idx}-{i}", "0:x")
            # derselbe Schlüssel aus allen Prozessen: genau einer darf gewinnen
            store.save_step(f"shared-{i}", "0:x", f"a{idx}", "ok", {"von": idx}, finished_sim=1.0)
        except Exception as exc:  # noqa: BLE001
            errors += 1
            print("FEHLER", idx, type(exc).__name__, exc)
        worst = max(worst, time.monotonic() - t)
    q.put((idx, errors, worst))


def test_b01_sqlite_9_prozesse(tmp_path):
    path = str(tmp_path / "multi.db")
    n = 400
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(path, i, n, q)) for i in range(9)]
    t0 = time.monotonic()
    for p in procs:
        p.start()
    results = [q.get(timeout=120) for _ in procs]
    for p in procs:
        p.join()
    dur = time.monotonic() - t0
    from src.core.store import Store

    store = Store(path)
    own = store.one("SELECT COUNT(*) n FROM steps WHERE case_id NOT LIKE 'shared-%'")["n"]
    shared = store.one("SELECT COUNT(*) n FROM steps WHERE case_id LIKE 'shared-%'")["n"]
    audit = store.one("SELECT COUNT(*) n FROM audit")["n"]
    errors = sum(r[1] for r in results)
    worst = max(r[2] for r in results)
    print(f"B01-SQLite: 9 Prozesse x {n} Runden in {dur:.1f}s, Fehler={errors}, eigene={own}, shared={shared}, "
          f"audit={audit}, längste Blockade einer Runde (5 Operationen)={worst * 1000:.0f} ms")
    assert errors == 0 and own == 9 * n and shared == n and audit == 9 * n
