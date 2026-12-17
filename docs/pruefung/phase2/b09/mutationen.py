"""Mutationsprobe B09 (T26): Bemerken die Tests der Suite gezielte Fehler im Code?

Läuft nur in der Kopie im Container (`sh docs/pruefung/phase2/b09/lauf.sh mutationen`), nie im Worktree.
Je Mutation: eine Textstelle ersetzen, die Suite laufen lassen (`pytest -q -x tests/`, ohne
tests/knowledge und ohne zwei Dateien, die Punkt-Dateien brauchen), Datei zurücksetzen.
„bemerkt“ = mindestens ein Test der Suite wird rot.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path("/tmp/app")
assert Path.cwd() == ROOT, "nur in der Kopie im Container ausführen"

# (Kennung, Datei, alt, neu, Beschreibung)
MUTATIONEN = [
    (
        "M01",
        "src/core/llm.py",
        'await self.limits.settle(acct["reserved"], actual, key=acct.get("key"))',
        'await self.limits.settle(acct["reserved"], actual)',
        "K1: llm.call rechnet wieder auf dem aktuellen Tag ab (Schlüssel der Reservierung nicht übergeben)",
    ),
    (
        "M02",
        "src/core/limits.py",
        "        key = key or self.budget_key()\n        await self.redis.eval(_SETTLE_LUA",
        "        key = self.budget_key()\n        await self.redis.eval(_SETTLE_LUA",
        "K1: Limits.settle ignoriert den übergebenen Tagesschlüssel",
    ),
    (
        "M03",
        "src/core/bus.py",
        '                    return await self.length(stream)\n                pending = info.get("pending") or 0',
        '                    lag = 0\n                pending = info.get("pending") or 0',
        "Bus.backlog: unbekannter lag zählt wieder als 0 (Stand vor der Lead-Behebung)",
    ),
    (
        "M04",
        "src/core/bus.py",
        "        # Stream vorhanden, Gruppe noch nicht: Alles darin wartet auf den Agenten.\n        return await self.length(stream)",
        "        return 0",
        "Bus.backlog: Stream ohne Gruppe zählt wieder 0",
    ),
    (
        "M05",
        "src/core/agent.py",
        "            return case_id  # Fall gibt es schon",
        "            pass  # Fall gibt es schon",
        "Context.new_case meldet case.created wieder bei jedem Aufruf",
    ),
    (
        "M06",
        "src/core/limits.py",
        "if spent + amount > budget and not (spent < budget and open <= 0.0000001) then return 0 end",
        "if spent + amount > budget and not (spent < budget) then return 0 end",
        "N5: Ein-Aufruf-Regel ohne Blick auf offene Reservierungen (beliebig viele gleichzeitig)",
    ),
    (
        "M07",
        "src/core/limits.py",
        "if value < 0 then value = 0 end\n",
        "",
        "settle: Zähler darf wieder negativ werden",
    ),
    (
        "M08",
        "src/agents/betrieb/kosten_waechter.py",
        "if cur < log_sum - tonumber(ARGV[2]) then",
        "if cur ~= log_sum then",
        "Abgleich: gleicht auch nach unten an (senkt den Zähler)",
    ),
    (
        "M09",
        "src/agents/betrieb/kosten_waechter.py",
        "            if now - float(calm_since) < self.entwarnung_s:\n                return",
        "            pass",
        "Kosten-Wächter: Entwarnung ohne Haltezeit",
    ),
    (
        "M10",
        "src/agents/betrieb/kosten_waechter.py",
        "        if _s(await pipe.get(key)) != _s(expected):\n            await pipe.unwatch()\n            return False",
        "        await pipe.get(key)",
        "write_with_event: kein Vergleich mit dem gelesenen Stand (zwei Instanzen melden doppelt)",
    ),
    (
        "M11",
        "src/agents/betrieb/kosten_waechter.py",
        '        bekannt = _json(await self.ctx.redis.get(KEY_ABGLEICH)).get("tag") == day',
        "        bekannt = False",
        "Abgleich: immer Verfahren log-plus-zaehler (addiert bei jedem Fehlbetrag die ganze Log-Summe)",
    ),
    (
        "M12",
        "src/agents/betrieb/rate_limiter.py",
        '            if any(h["ts"] > episode_until for h in fresh):',
        "            if True:",
        "Rate-Limiter: jeder Nachzügler senkt und meldet erneut",
    ),
    (
        "M13",
        "src/agents/betrieb/rate_limiter.py",
        "            and now >= backoff_until\n",
        "",
        "Rate-Limiter: hebt die Rate auch während eines laufenden Backoffs",
    ),
    (
        "M14",
        "src/agents/betrieb/rate_limiter.py",
        "    return min(RATE_MAX, max(RATE_MIN, rate + HEBEN_SCHRITT))",
        "    return max(RATE_MIN, rate + HEBEN_SCHRITT)",
        "Rate-Limiter: keine Obergrenze 5/s beim Anheben",
    ),
    (
        "M15",
        "src/agents/betrieb/watchdog.py",
        "                hung = busy is not None and now - busy > hang_limit",
        "                hung = busy is not None and now - busy > settings.step_timeout_s",
        "Watchdog: Hänger ohne Karenz (schießt Agenten kurz vor ihrem eigenen Timeout ab)",
    ),
    (
        "M16",
        "src/agents/betrieb/watchdog.py",
        "                        recent = [t for t in _json(histories.get(key), []) if now - t < WINDOW_S]",
        "                        recent = list(_json(histories.get(key), []))",
        "Watchdog: Verlauf wird nie gekürzt (wächst, Abstand bleibt für immer auf der Obergrenze)",
    ),
    (
        "M17",
        "src/agents/betrieb/watchdog.py",
        "                    if not down[spec.group]:",
        "                    if True:",
        "Watchdog: stapelt Befehle auch bei ausgefallenem Prozess",
    ),
    (
        "M18",
        "src/agents/betrieb/watchdog.py",
        "                if count == ALERT_AFTER:",
        "                if count >= ALERT_AFTER:",
        "Watchdog: Häufungsmeldung bei jedem weiteren Neustart",
    ),
    (
        "M19",
        "src/agents/betrieb/audit_logger.py",
        '            if pending and pending.get("min"):\n                safe = min(safe, pending["min"], key=_id)',
        "            pass",
        "Audit-Logger: Kürzen ohne Rücksicht auf Unbestätigtes",
    ),
    (
        "M20",
        "src/agents/betrieb/audit_logger.py",
        '            safe = _next(info["last-delivered-id"])  # erst XINFO ...',
        '            safe = "99999999999999-0"',
        "Audit-Logger: Kürzen ohne Rücksicht auf Ungelesenes",
    ),
    (
        "M21",
        "src/agents/betrieb/audit_logger.py",
        "            if isinstance(value, str) and len(value) <= 80:",
        "            if True:",
        "Audit-Logger: beliebige Werte aus data.art/agent/gruppe ins Detail",
    ),
    (
        "M22",
        "src/agents/betrieb/audit_logger.py",
        "                    dedup_key=stream_id,\n                )\n            self.written += 1",
        "                )\n            self.written += 1",
        "Audit-Logger: ohne dedup_key für gültige Ereignisse",
    ),
    (
        "M23",
        "src/core/agent.py",
        "                    if took_over:\n                        self.busy_since = time.time()",
        "                    if False:\n                        self.busy_since = time.time()",
        "Basisklasse: busy_since wird um tick() nicht mehr gesetzt (Stand vor ca7f141)",
    ),
    (
        "M24",
        "src/core/runner.py",
        '            await asyncio.wait({task}, timeout=self.ctx.extras.get("cancel_grace_s", 1.0))',
        "            await asyncio.wait({task})",
        "Supervisor._cancel wartet wieder ohne Frist",
    ),
    (
        "M25",
        "src/agents/betrieb/watchdog.py",
        "        aktiv = worst >= schwelle",
        "        aktiv = worst > schwelle",
        "Backpressure-Anzeige: > statt >= an der Schwelle",
    ),
]

TESTS = [
    "pytest",
    "-q",
    "-x",
    "-p",
    "no:cacheprovider",
    "tests",
    "--ignore=tests/knowledge",  # reine Wissensbasis, berührt diesen Code nicht
    # Generatoren: in der Kopie rot (ihnen fehlen Dateien); test_takt.py bleibt, dort liegt der Test zu new_case
    "--ignore=tests/fallstrom/test_gen_abrechnung.py",
    "--ignore=tests/fallstrom/test_gen_termin.py",
    "--ignore=tests/fallstrom/test_gen_ueberweisung_diktat.py",
    "--ignore=tests/_b09",
    "--ignore=tests/test_hooks.py",  # braucht .claude, fehlt in der Kopie
    "--ignore=tests/test_regeln.py",  # braucht Punkt-Dateien, fehlen in der Kopie
]
if os.environ.get("B09_EIGENE"):  # Gegenprobe: dieselben Mutationen gegen die Prüfer-Tests
    TESTS = ["pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/_b09"]


def lauf() -> tuple[bool, str]:
    try:
        res = subprocess.run(TESTS, capture_output=True, text=True, timeout=300, check=False)
    except subprocess.TimeoutExpired:
        return True, "Zeitgrenze 300 s (hängt)"
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    failed = [ln for ln in lines if ln.startswith("FAILED") or ln.startswith("ERROR")]
    return res.returncode != 0, (failed[0][:150] if failed else lines[-1][:150])


def main() -> int:
    nur = set(sys.argv[1:])
    rot, text = lauf()
    print(f"Ausgangsstand: {'ROT' if rot else 'grün'} | {text}", flush=True)
    if rot:
        return 1
    unbemerkt = []
    for kennung, datei, alt, neu, beschreibung in MUTATIONEN:
        if nur and kennung not in nur:
            continue
        path = ROOT / datei
        original = path.read_text(encoding="utf-8")
        if original.count(alt) != 1:
            print(
                f"{kennung} NICHT ANWENDBAR ({original.count(alt)} Fundstellen): {beschreibung}", flush=True
            )
            continue
        path.write_text(original.replace(alt, neu), encoding="utf-8")
        try:
            rot, text = lauf()
        finally:
            path.write_text(original, encoding="utf-8")
        if not rot:
            unbemerkt.append(kennung)
        print(f"{kennung} {'bemerkt  ' if rot else 'UNBEMERKT'} | {beschreibung} | {text}", flush=True)
    print(f"unbemerkt: {', '.join(unbemerkt) or 'keine'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
