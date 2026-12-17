"""Mutationsprobe der Nachprüfung NP-Betrieb: Bemerkt die Suite `tests/` gezielte Fehler im Code?

Läuft nur in der Kopie im Container (`sh docs/pruefung/phase2/b09/nach/lauf.sh mutationen [Kennungen]`).
Zwei Gruppen:
  E..  Ersatz für die sieben Mutationen von B09, die auf den heutigen Code nicht mehr passen
       (M01, M03, M08, M11, M12, M17, M21): derselbe Fehler an der heutigen Stelle.
  N..  neue Mutationen für die Stellen der Nacharbeit (Abschirmung, Obergrenzen, Transaktion beim
       Bestätigen, stop vor dem Aufgeben, Nacharbeit B07 und B08).
  W..  M07 und M23 von B09 noch einmal, ohne `-x`: Dort wurde nur ein Test rot, der auch ohne
       Mutation wechselnd rot und grün ist (NP09-15).
Je Mutation: eine Textstelle ersetzen, Suite laufen lassen, Datei zurücksetzen. Ohne `-x`: Es zählt,
WELCHE Tests rot werden. Mit `NP_EIGENE=1` laufen stattdessen die Tests dieses Ordners.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path("/tmp/app")
assert Path.cwd() == ROOT, "nur in der Kopie im Container ausführen"

LLM, LIMITS, BUS, RUNNER, AGENT = (f"src/core/{n}.py" for n in ("llm", "limits", "bus", "runner", "agent"))
KOSTEN, RATE, WD, AUDIT = (
    f"src/agents/betrieb/{n}.py" for n in ("kosten_waechter", "rate_limiter", "watchdog", "audit_logger")
)

# (Kennung, Datei, alt, neu, Beschreibung)
MUTATIONEN = [
    # -- Ersatz für nicht mehr anwendbare Mutationen von B09 ---------------------------------------
    (
        "E01",
        LLM,
        'await asyncio.shield(self.limits.settle(reserved, actual, key=acct.get("key")))',
        "await asyncio.shield(self.limits.settle(reserved, actual))",
        "wie M01: llm.call rechnet auf dem aktuellen Tag ab (Schlüssel der Reservierung nicht übergeben)",
    ),
    (
        "E03",
        BUS,
        "                    return len(rest) + pending\n",
        "                    return pending\n",
        "wie M03: Bus.backlog zählt bei unbekanntem lag das Ungelesene nicht",
    ),
    (
        "E08",
        KOSTEN,
        "if cur < target - tonumber(ARGV[2]) then",
        "if cur ~= target then",
        "wie M08: Abgleich gleicht auch nach unten an (senkt den Zähler)",
    ),
    (
        "E11",
        KOSTEN,
        "  redis.call('INCRBYFLOAT', KEYS[1], string.format('%.17g', target - cur))",
        "  redis.call('INCRBYFLOAT', KEYS[1], string.format('%.17g', target))",
        "wie M11: Abgleich addiert bei einem Fehlbetrag die ganze Log-Summe (B09-3)",
    ),
    (
        "E12",
        RATE,
        '                if h["ts"] > episode_until:\n                    new_episode = True',
        "                if True:\n                    new_episode = True",
        "wie M12: Rate-Limiter senkt und meldet bei jedem Nachzügler erneut",
    ),
    (
        "E17",
        WD,
        "                    if fresh[spec.group]:",
        "                    if True:",
        "wie M17: Watchdog stapelt Befehle auch bei ausgefallenem Prozess",
    ),
    (
        "E21",
        AUDIT,
        "                out[target] = ident(event.data[source], allowed[source])",
        "                out[target] = event.data[source]",
        "wie M21: Audit-Logger übernimmt beliebige Werte aus data.art/agent/gruppe",
    ),
    # -- Wiederholung zweier Mutationen von B09 ohne `-x` (siehe NP09-15) ---------------------------
    (
        "W07",
        LIMITS,
        "if value < 0 then value = 0 end\n",
        "",
        "M07 von B09: settle lässt den Zähler wieder negativ werden",
    ),
    (
        "W23",
        AGENT,
        "                    if took_over:\n                        self.busy_since = time.time()",
        "                    if False:\n                        self.busy_since = time.time()",
        "M23 von B09: busy_since wird um tick() nicht mehr gesetzt",
    ),
    # -- neue Mutationen: Kern -------------------------------------------------------------------
    (
        "N01",
        LLM,
        'await asyncio.shield(self.limits.settle(reserved, actual, key=acct.get("key")))',
        'await self.limits.settle(reserved, actual, key=acct.get("key"))',
        "llm._settle: Abrechnung nicht mehr abgeschirmt",
    ),
    (
        "N02",
        LLM,
        '        reserved, acct["reserved"] = acct["reserved"], 0.0\n'
        '        await asyncio.shield(self.limits.settle(reserved, actual, key=acct.get("key")))',
        '        await asyncio.shield(self.limits.settle(acct["reserved"], actual, key=acct.get("key")))\n'
        '        acct["reserved"] = 0.0',
        "llm._settle: Reservierung erst nach dem Abrechnen ausgetragen (B09-1 wieder da)",
    ),
    (
        "N03",
        LLM,
        '                    await asyncio.shield(self.limits.settle(acct["reserved"], 0.0, key=acct.get("key")))',
        '                    await self.limits.settle(acct["reserved"], 0.0, key=acct.get("key"))',
        "llm.call finally: Freigabe nicht mehr abgeschirmt",
    ),
    (
        "N04",
        LIMITS,
        "        return min(self.max_rate, max(0.01, rate)), min(self.max_burst, max(1.0, burst))",
        "        return max(0.01, rate), max(1.0, burst)",
        "limits.rate_config: keine Obergrenzen (B09-4 wieder da)",
    ),
    (
        "N05",
        LIMITS,
        "        return min(self.max_rate, max(0.01, rate)), min(self.max_burst, max(1.0, burst))",
        "        return min(self.max_rate, max(0.01, rate)), max(1.0, burst)",
        "limits.rate_config: nur burst ohne Obergrenze",
    ),
    (
        "N06",
        LIMITS,
        "        return min(self.max_throttle_s, max(MIN_THROTTLE_S, delay))",
        "        return max(MIN_THROTTLE_S, delay)",
        "limits.throttle_delay: keine Obergrenze (B09-5 wieder da)",
    ),
    (
        "N07",
        RUNNER,
        "    limits = Limits(redis, settings.daily_budget_usd, max_throttle_s=settings.step_timeout_s / 2)",
        "    limits = Limits(redis, settings.daily_budget_usd)",
        "runner.build_context: Schritt-Timeout nicht an Limits übergeben (Obergrenze dann 60 s)",
    ),
    (
        "N08",
        LIMITS,
        "  if cur == nil or cur < 0 or cur ~= cur then return 'unveraendert' end",
        "  if cur == nil or cur ~= cur then cur = 0 end",
        "limits._SETTLE_LUA: unlesbarer Zähler wird wieder zu einer gültigen Zahl (B09-12 wieder da)",
    ),
    (
        "N09",
        BUS,
        "        async with self.redis.pipeline(transaction=True) as pipe:\n"
        "            pipe.xack(stream, group, msg_id)\n"
        "            pipe.xdel(stream, msg_id)\n"
        "            await pipe.execute()",
        "        await self.redis.xack(stream, group, msg_id)\n        await self.redis.xdel(stream, msg_id)",
        "bus.ack(delete=True): wieder zwei einzelne Befehle statt einer Transaktion (B09-17)",
    ),
    (
        "N10",
        BUS,
        "            pipe.xdel(stream, msg_id)\n",
        "",
        "bus.ack(delete=True): löscht nicht mehr",
    ),
    (
        "N11",
        BUS,
        "                    return len(rest) + pending\n",
        "                    return await self.length(stream)\n",
        "bus.backlog: bei unbekanntem lag wieder die Stream-Länge (bestätigte Reste zählen mit, B09-17)",
    ),
    (
        "N12",
        RUNNER,
        "                if agent is not None:\n                    agent.stop()",
        "                if agent is not None:\n                    pass",
        "runner._cancel: aufgegebene Task wird nicht gestoppt (B09-11 wieder da)",
    ),
    (
        "N13",
        AGENT,
        '        worst = await self.bus.backlog(EVENTS, group_name("engine"))',
        "        worst = 0",
        "agent.max_backlog: Rückstau der Engine zählt nicht mit",
    ),
    # -- neue Mutationen: Nacharbeit B07 ---------------------------------------------------------
    (
        "N14",
        KOSTEN,
        "        spent = counter - reserved  # Verbrauch ohne die Obergrenzen laufender Aufrufe",
        "        spent = counter",
        "Kosten-Wächter: Stufe wieder nach dem vollen Zähler (B09-7 wieder da)",
    ),
    (
        "N15",
        KOSTEN,
        "    return max(DELAY_KERN_S, round(value, 3))",
        "    return round(value / 2, 3)",
        "Kosten-Wächter: Verzögerung unter der Vorgabe des Kerns (B09-6 wieder da)",
    ),
    (
        "N16",
        KOSTEN,
        "local target = tonumber(ARGV[1]) + open",
        "local target = tonumber(ARGV[1])",
        "Kosten-Wächter: Abgleich ohne offene Reservierungen",
    ),
    (
        "N17",
        RATE,
        '                    "ts": now if future else ts,',
        '                    "ts": ts,',
        "Rate-Limiter: Zeitstempel in der Zukunft geht wieder in den Stand ein (B09-8 wieder da)",
    ),
    (
        "N18",
        RATE,
        "            return raw is not None and float(raw) > BURST_KERN_MAX  # auch inf",
        "            return False",
        "Rate-Limiter: unsinniger burst wird nicht mehr korrigiert",
    ),
    # -- neue Mutationen: Nacharbeit B08 ---------------------------------------------------------
    (
        "N19",
        WD,
        "        if age is not None and age <= stale / 2:",
        "        if age is not None and age <= max(PROC_STALE_S, 3 * stale):",
        "Watchdog: Prozess gilt bis zur Meldefrist als frisch (B09-13 wieder da)",
    ),
    (
        "N20",
        WD,
        "WINDOW_S = 3600.0",
        "WINDOW_S = 300.0",
        "Watchdog: Fenster wieder 300 s (B09-9 wieder da)",
    ),
    (
        "N21",
        AUDIT,
        '            limit, blocker = "0-1", f"{ENGINE_GROUP} (fehlt)"',
        '            blocker = ""',
        "Audit-Logger: kürzt auch ohne Engine-Gruppe (B09-14 wieder da)",
    ),
    (
        "N22",
        AUDIT,
        "        if missing <= 0:\n            return 0",
        "        if True:\n            return 0",
        "Audit-Logger: Lücke wird nicht mehr gemeldet (B09-15 wieder da)",
    ),
    (
        "N23",
        AUDIT,
        "        if not fields:\n            # Zugestellt, aber nicht mehr im Stream",
        "        if False:\n            # Zugestellt, aber nicht mehr im Stream",
        "Audit-Logger: zugestellt und gelöscht bekommt keinen Eintrag „ereignis.verloren“",
    ),
    (
        "N24",
        AUDIT,
        'IDENT = re.compile(r"[a-z0-9äöüß_.:#~-]{1,64}")',
        'IDENT = re.compile(r".{1,64}", re.S)',
        "Audit-Logger: Bezeichner-Muster lässt jeden Text bis 64 Zeichen durch (B09-16)",
    ),
]

TESTS = [
    "pytest",
    "-q",
    "-p",
    "no:cacheprovider",
    "tests",
    "--ignore=tests/knowledge",  # reine Wissensbasis, berührt diesen Code nicht
    "--ignore=tests/fallstrom/test_gen_abrechnung.py",  # wie bei B09: brauchen Dateien, die der Kopie fehlen
    "--ignore=tests/fallstrom/test_gen_termin.py",
    "--ignore=tests/fallstrom/test_gen_ueberweisung_diktat.py",
    "--ignore=tests/_b09",
    "--ignore=tests/_np09",
    "--ignore=tests/test_hooks.py",
    "--ignore=tests/test_regeln.py",
]
if os.environ.get("NP_EIGENE"):  # Gegenprobe: dieselben Mutationen gegen die Tests dieses Ordners
    TESTS = ["pytest", "-q", "-p", "no:cacheprovider", "tests/_np09"]


def lauf() -> tuple[bool, str]:
    try:
        res = subprocess.run(TESTS, capture_output=True, text=True, timeout=600, check=False)
    except subprocess.TimeoutExpired:
        return True, "Zeitgrenze 600 s (hängt)"
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    failed = [ln.split(" ")[1].split("::", 1)[-1][:70] for ln in lines if ln.startswith(("FAILED", "ERROR"))]
    text = lines[-1][:80] if lines else "keine Ausgabe"
    if failed:
        text += " | " + ", ".join(failed[:4]) + (f" (+{len(failed) - 4})" if len(failed) > 4 else "")
    return res.returncode != 0, text


def main() -> int:
    nur = set(sys.argv[1:])
    rot, text = lauf()
    print(f"Ausgangsstand: {'ROT' if rot else 'grün'} | {text}", flush=True)
    if rot and not os.environ.get("NP_EIGENE"):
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
