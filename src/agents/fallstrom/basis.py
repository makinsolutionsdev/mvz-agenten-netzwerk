"""Gemeinsame Grundlage der drei Fall-Generatoren (Vertrag des Leads, Phase 2).

Ein Generator überschreibt nur `build()`. Die Basis kümmert sich um:
- Takt: `CASES_PER_HOUR` zählt echte Stunden und wird gleichmäßig auf die drei Generatoren verteilt.
- Backpressure: Ist ein Agenten-Stream zu lang, wird nichts eingespeist.
- Fortsetzen nach Neustart: Der Zähler liegt in Redis; die Zufallsfolge hängt nur von
  (Seed, Generator, laufender Nummer) ab. Fall Nummer n sieht deshalb immer gleich aus.
- Gold: Das Soll steht fest, bevor der Fall angelegt wird, und wird als eine JSON-Zeile angehängt.

Reihenfolge je Fall: Gold schreiben → Fall anlegen → Zähler erhöhen. Stirbt der Prozess dazwischen,
wird dieselbe Nummer wiederholt: Der Fall entsteht nicht doppelt (feste Fallkennung), eine Gold-Zeile
kann doppelt vorkommen. Wer Gold liest, nimmt je `case_id` die letzte Zeile (`read_gold`).

Alle Daten sind synthetisch. Keine echten Personen, Praxen oder Kassennummern.
"""

from __future__ import annotations

import fcntl
import json
import os
import random
import time
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from src.core.agent import Agent
from src.core.limits import LLMUnavailable
from src.core.messages import StepResult, Task

GENERATORS = 3  # so viele Generatoren teilen sich CASES_PER_HOUR
SEED = 20261217


_ADVANCE_LUA = """
local cur = tonumber(redis.call('GET', KEYS[1]) or '0')
if cur < tonumber(ARGV[1]) then redis.call('SET', KEYS[1], ARGV[1]) end
return 1
"""


def counter_key(name: str) -> str:
    return f"gen:{name}:count"


class Entwurf(BaseModel):
    """Ein neuer synthetischer Fall mit seinem Soll."""

    model_config = ConfigDict(extra="forbid")

    case_type: str  # termin | ueberweisung | arztbrief | abrechnung
    payload: dict[str, Any]
    soll: dict[str, Any]  # was die Fachagenten herausfinden sollen
    marker: list[str] = Field(default_factory=list)  # eingebaute Besonderheiten, z. B. "luecke:diagnose"


def append_gold(path: str, line: dict[str, Any]) -> None:
    """Hängt eine Zeile an. Ein einzelner write-Aufruf im Anhängemodus, damit sich Zeilen mehrerer
    Generatoren nicht vermischen."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = (json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        # Unter einer Dateisperre: Prüfen und Schreiben gehören zusammen, auch über Prozesse hinweg.
        fcntl.flock(fd, fcntl.LOCK_EX)
        # Endet die Datei mit einer abgerissenen Zeile (Absturz mitten im Schreiben), beginnt die
        # neue Zeile mit einem Zeilenende. Sonst klebte sie an der kaputten und wäre unlesbar (B13-4).
        size = os.fstat(fd).st_size
        if size > 0 and os.pread(fd, 1, size - 1) != b"\n":
            data = b"\n" + data
        # os.write darf weniger schreiben als verlangt; ohne die Schleife bliebe eine halbe Zeile (NP13-2).
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
    finally:
        os.close(fd)  # gibt auch die Sperre frei


def read_gold(path: str) -> dict[str, dict[str, Any]]:
    """Gold je `case_id`; bei doppelten Zeilen gilt die letzte. Unlesbare Zeilen werden übersprungen."""
    gold: dict[str, dict[str, Any]] = {}
    if not os.path.exists(path):
        return gold
    # Binär lesen und je Zeile dekodieren: Reißt eine Zeile mitten in einem Mehrbyte-Zeichen ab,
    # ist nur diese Zeile verloren und nicht das ganze Gold (NP13-1). UnicodeDecodeError ist ein ValueError.
    with open(path, "rb") as handle:
        for raw in handle:
            try:
                line = json.loads(raw.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(line, dict) and "case_id" in line:
                gold[line["case_id"]] = line
    return gold


class Generator(Agent):
    """Basisklasse der Generatoren. Unterklassen setzen `prefix` und überschreiben `build()`."""

    tick_interval_s: ClassVar[float] = 0.5
    prefix: ClassVar[str] = "GEN"  # Vorsatz der Fallkennung, z. B. "TRM" → TRM-000001
    seed: ClassVar[int] = SEED

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.next_at = time.monotonic() + 2.0

    # -- von Unterklassen zu überschreiben ---------------------------------------------------
    async def build(self, index: int, rng: random.Random) -> Entwurf:
        """Baut Fall Nummer `index`. Zufall nur über `rng`, Zeit nur über `self.ctx.clock`.
        Das Soll entsteht hier im Code; das Modell formuliert höchstens Freitext dazu."""
        raise NotImplementedError

    # -- Basis -------------------------------------------------------------------------------
    async def handle(self, task: Task) -> StepResult:
        return StepResult(data={"hinweis": "Generator bearbeitet keine Fallschritte"})

    def rng_for(self, index: int) -> random.Random:
        return random.Random(f"{self.seed}:{self.name}:{index}")  # noqa: S311 - Testdaten, keine Kryptografie

    def case_id_for(self, index: int) -> str:
        return f"{self.prefix}-{index:06d}"

    def interval_s(self) -> float:
        """Echte Sekunden zwischen zwei Fällen dieses Generators; 0 = nichts einspeisen.
        Grenze: Je Takt (0,5 s) entsteht höchstens ein Fall. Über 3 × 7200 Fällen je Stunde wird die
        Rate deshalb unterschritten; gemessen genau bis 10800/h (B13-6, Prüfung B13)."""
        rate = self.ctx.settings.cases_per_hour / GENERATORS
        return 3600.0 / rate if rate > 0 else 0.0

    async def generate_one(self) -> str | None:
        """Erzeugt den nächsten Fall. Gibt die Fallkennung zurück oder None, wenn gerade keiner
        entstehen kann (Modell vorübergehend nicht verfügbar)."""
        ctx = self.ctx
        index = int(await ctx.redis.get(counter_key(self.name)) or 0) + 1
        # Ging nur der Zähler verloren (Datenbank blieb), liegen die nächsten Nummern schon vor.
        # Sie werden in einem Zug übersprungen statt je Nummer einen Takt zu verbrauchen (B13-5).
        # Die erste Nummer darf vorliegen (Absturz zwischen Fallanlage und Zähler, siehe unten);
        # übersprungen wird nur, was dahinter schon existiert.
        skipped = 0
        while skipped < 100_000 and ctx.store.get_case(self.case_id_for(index + 1)) is not None:
            index += 1
            skipped += 1
        if skipped:
            await ctx.redis.eval(_ADVANCE_LUA, 1, counter_key(self.name), index)
            index += 1
        case_id = self.case_id_for(index)
        if ctx.store.get_case(case_id) is None:
            try:
                entwurf = await self.build(index, self.rng_for(index))
            except LLMUnavailable as exc:
                self._set("bereit", f"Modell nicht verfügbar: {exc.reason}")
                return None
            append_gold(
                ctx.settings.gold_path,
                {
                    "case_id": case_id,
                    "type": entwurf.case_type,
                    "generator": self.name,
                    "index": index,
                    "synthetisch": True,
                    "soll": entwurf.soll,
                    "marker": entwurf.marker,
                    "created_sim": ctx.clock.iso(),
                },
            )
            # Während `build` wartete, kann ein zweiter Lauf dieselbe Nummer angelegt haben.
            if ctx.store.get_case(case_id) is None:
                await ctx.new_case(entwurf.case_type, entwurf.payload, source=self.name, case_id=case_id)
        # Zähler auf mindestens diese Nummer setzen (nicht blind erhöhen): Zwei gleichzeitige Läufe
        # derselben Nummer überspringen so keine (B12-M3).
        await ctx.redis.eval(_ADVANCE_LUA, 1, counter_key(self.name), index)
        self._set("bereit", f"{index} Fälle erzeugt")
        return case_id

    async def tick(self) -> None:
        interval = self.interval_s()
        now = time.monotonic()
        if interval <= 0 or now < self.next_at:
            return
        if await self.ctx.overloaded():
            self.next_at = now + min(interval, 5.0)
            self._set("bereit", "Backpressure: Einspeisung pausiert")
            return
        # Schon vor dem Versuch verschieben: Scheitert `build` mit einem Fehler (z. B. 400 der API),
        # wird dieselbe Nummer erst nach einer Pause erneut versucht, nicht bei jedem Tick (B10-W1).
        due = self.next_at
        self.next_at = now + min(interval, 5.0)
        if await self.generate_one() is None:
            return
        # Am Soll-Zeitpunkt ausrichten, nicht am tatsächlichen: Sonst läuft die Verspätung je Fall
        # auf und die Rate wird unterschritten (B12-M2). Nach einer längeren Pause wird nicht nachgeholt.
        self.next_at = due + interval if due + interval > now else now + interval
