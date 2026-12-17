"""Simulierte Uhr.

Fachliche Zeit (Fristen, Rückläufe, Quartale, Zeitstempel in Fällen) kommt ausschließlich von hier.
Mit TIME_FACTOR=168 entspricht eine echte Stunde einer simulierten Woche.

Technische Timer (Heartbeat, Backoff, Rate-Limit-Fenster, Tagesbudget) laufen bewusst in echter
Zeit: Sie schützen echte Ressourcen und dürfen sich nicht mit dem Zeitraffer beschleunigen.

Der Anker liegt in Redis, damit alle Prozesse dieselbe Zeit sehen und ein Neustart die
simulierte Zeit nicht zurücksetzt.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime

ANCHOR_KEY = "clock:anchor"
# Simulationsbeginn: Anfang eines Quartals, damit ein ganzes Abrechnungsquartal sichtbar wird.
SIM_START = datetime(2026, 1, 1, 8, 0, tzinfo=UTC).timestamp()

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_duration(text: str | int | float) -> float:
    """'14d' -> Sekunden. Erlaubt: s, m, h, d, w."""
    if isinstance(text, (int, float)):
        return float(text)
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhdw])\s*", text)
    if not match:
        raise ValueError(f"Ungültige Dauer: {text!r}")
    return float(match.group(1)) * _UNITS[match.group(2)]


class SimClock:
    def __init__(
        self,
        factor: float = 1.0,
        real_anchor: float | None = None,
        sim_anchor: float = SIM_START,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        if factor <= 0:
            raise ValueError("TIME_FACTOR muss größer 0 sein")
        self.factor = factor
        self._time = time_fn
        self.real_anchor = time_fn() if real_anchor is None else real_anchor
        self.sim_anchor = sim_anchor

    def now(self) -> float:
        """Simulierte Zeit als Unix-Zeitstempel."""
        return self.sim_anchor + (self._time() - self.real_anchor) * self.factor

    def real(self) -> float:
        return self._time()

    def iso(self, ts: float | None = None) -> str:
        return datetime.fromtimestamp(self.now() if ts is None else ts, UTC).isoformat(timespec="seconds")

    def today(self) -> str:
        return self.iso()[:10]

    def quarter(self, ts: float | None = None) -> str:
        moment = datetime.fromtimestamp(self.now() if ts is None else ts, UTC)
        return f"{moment.year}-Q{(moment.month - 1) // 3 + 1}"

    def real_seconds(self, sim_seconds: float) -> float:
        return sim_seconds / self.factor

    @classmethod
    async def shared(cls, redis, factor: float) -> SimClock:
        """Liest oder setzt den gemeinsamen Anker in Redis (erste Instanz gewinnt)."""
        candidate = json.dumps({"real": time.time(), "sim": SIM_START})
        await redis.set(ANCHOR_KEY, candidate, nx=True)
        raw = await redis.get(ANCHOR_KEY)
        anchor = json.loads(raw)
        return cls(factor=factor, real_anchor=anchor["real"], sim_anchor=anchor["sim"])
