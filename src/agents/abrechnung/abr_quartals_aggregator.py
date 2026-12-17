"""abr-quartals-aggregator: führt die Summen je Leistungsquartal und stellt den Quartalsabschluss bereit (T46).

Regelbasiert, kein Modell.

Schritt im Playbook (`handle`):
- Liest das Quartal aus dem Fall und die Kennzahlen aus dem Ergebnis von `abr-bericht` und zählt sie in
  Redis im Hash `abr:quartal:<quartal>` auf (`faelle`, `zeilen`, `fehler_gesamt`, je Fehlerart ein Feld).
- Jeder Fall zählt genau einmal, auch wenn die Nachricht doppelt zugestellt wird: Fallkennung merken und
  Summen erhöhen geschehen in einem Lua-Skript, also zusammen oder gar nicht.
- Liefert `quartal`, `faelle`, `fehler_je_art` (Stand nach diesem Fall). Fehlt das Quartal oder der
  Bericht, ist das Ergebnis `fail` (fachlich nicht erfüllt); gezählt wird dann nichts.

Quartalsabschluss (`tick`), auf der simulierten Uhr:
- Fällig ist der Abschluss eines Leistungsquartals, sobald das darauf folgende Quartal zu Ende ist
  (`ABSCHLUSS_VERSATZ_QUARTALE = 1`). Grund: Der Generator rechnet das abgeschlossene Vorquartal ab, die
  Fälle zu 2025-Q4 treffen also erst im Lauf von 2026-Q1 ein. Ein Abschluss schon am Ende des
  Leistungsquartals käme vor dem ersten Fall. Diese Lesart des Vertrags („nach Quartalsende“) ist eine
  Annahme und steht im STAND-Block; mit Versatz 0 gilt die wörtliche Lesart.
- Der Abschluss ist ein Ereignis `ops.alert` mit `art: "quartalsabschluss"` und den Summen zum Zeitpunkt
  des Abschlusses. Genau einmal je Quartal, auch nach einem Neustart und bei mehreren Replikaten: Die
  Marke `abr:quartal-abschluss:<quartal>` und das Ereignis werden in einer Redis-Transaktion geschrieben
  (WATCH auf Marke und Summen). Entweder geschieht beides oder nichts.
- Abgeschlossen werden nur Quartale, zu denen mindestens ein Fall gezählt wurde. Fälle, die nach dem
  Abschluss eintreffen, werden weiter gezählt und zusätzlich im Feld `nach_abschluss` ausgewiesen.

Die Summen sind Zählwerte über Befunde des Beispielsystems, keine Abrechnung gegenüber einer Kasse.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.exceptions import WatchError

from src.agents.abrechnung._hilfen_b23 import ARTEN, JeArt, Kennzahlen, quartal_teile
from src.core import messages as m
from src.core.agent import Agent
from src.core.bus import EVENTS, EVENTS_MAXLEN
from src.core.messages import Event, StepResult, Task

AGENT_NAME = "abr-quartals-aggregator"
QUELLE = "abr-bericht"
INDEX_KEY = "abr:quartale"  # Menge der Quartale, zu denen es Summen gibt
ABSCHLUSS_VERSATZ_QUARTALE = 1


def summen_key(quartal: str) -> str:
    return f"abr:quartal:{quartal}"


def faelle_key(quartal: str) -> str:
    return f"abr:quartal-faelle:{quartal}"


def abschluss_key(quartal: str) -> str:
    return f"abr:quartal-abschluss:{quartal}"


# KEYS: Summen, gezählte Fälle, Index, Abschlussmarke. ARGV: Fallkennung, Quartal, Zeilen, Funde gesamt,
# danach je Fehlerart die Anzahl in der Reihenfolge von ARTEN. Rückgabe 1 = gezählt, 0 = war schon gezählt.
_ZAEHLEN_LUA = """
if redis.call('SADD', KEYS[2], ARGV[1]) == 0 then return 0 end
redis.call('SADD', KEYS[3], ARGV[2])
redis.call('HINCRBY', KEYS[1], 'faelle', 1)
redis.call('HINCRBY', KEYS[1], 'zeilen', ARGV[3])
redis.call('HINCRBY', KEYS[1], 'fehler_gesamt', ARGV[4])
if tonumber(ARGV[4]) > 0 then redis.call('HINCRBY', KEYS[1], 'faelle_mit_fehler', 1) end
for i = 5, #ARGV, 2 do
  redis.call('HINCRBY', KEYS[1], ARGV[i], ARGV[i + 1])
end
if redis.call('EXISTS', KEYS[4]) == 1 then redis.call('HINCRBY', KEYS[1], 'nach_abschluss', 1) end
return 1
"""


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quartal: str
    faelle: int = Field(ge=0)
    fehler_je_art: JeArt
    zeilen: int = Field(ge=0)
    fehler_gesamt: int = Field(ge=0)
    gezaehlt: bool
    abgeschlossen: bool


def _s(wert: Any) -> str:
    return wert.decode() if isinstance(wert, bytes | bytearray) else str(wert)


def _zahlen(roh: dict[Any, Any]) -> dict[str, int]:
    return {_s(feld): int(_s(wert)) for feld, wert in (roh or {}).items()}


def summen_lesen(roh: dict[Any, Any]) -> dict[str, Any]:
    """Hash aus Redis → Summen mit festen Feldern (fehlende Felder sind 0)."""
    zahlen = _zahlen(roh)
    return {
        "faelle": zahlen.get("faelle", 0),
        "zeilen": zahlen.get("zeilen", 0),
        "fehler_gesamt": zahlen.get("fehler_gesamt", 0),
        "faelle_mit_fehler": zahlen.get("faelle_mit_fehler", 0),
        "nach_abschluss": zahlen.get("nach_abschluss", 0),
        "fehler_je_art": {art: zahlen.get(f"art:{art}", 0) for art in ARTEN},
    }


def faellig_ab(quartal: str, versatz: int = ABSCHLUSS_VERSATZ_QUARTALE) -> float | None:
    """Simulierter Zeitpunkt, ab dem der Abschluss fällig ist: Ende des Leistungsquartals plus `versatz`
    ganze Quartale. '2025-Q4' mit Versatz 1 → 2026-04-01T00:00 UTC. Ungültiges Quartal → None."""
    teile = quartal_teile(quartal)
    if teile is None:
        return None
    jahr, nummer = teile
    index = jahr * 4 + (nummer - 1) + 1 + max(0, versatz)  # erstes Quartal, das nicht mehr dazugehört
    return datetime(index // 4, 3 * (index % 4) + 1, 1, tzinfo=UTC).timestamp()


class AbrQuartalsAggregator(Agent):
    output_model = Ergebnis
    tick_interval_s: ClassVar[float] = 2.0
    versatz_quartale: ClassVar[int] = ABSCHLUSS_VERSATZ_QUARTALE

    # -- Schritt im Playbook -----------------------------------------------------------------
    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task)["payload"]
        quartal = payload.get("quartal")
        if quartal_teile(quartal) is None:
            return self._nicht_gezaehlt("", "Quartal fehlt oder hat nicht die Form JJJJ-Qn")
        quartal = quartal.strip()
        bericht = self.results(task).get(QUELLE)
        try:
            kennzahlen = Kennzahlen.model_validate(
                bericht.get("kennzahlen") if isinstance(bericht, dict) else None
            )
        except ValidationError:
            return self._nicht_gezaehlt(quartal, f"Kennzahlen von {QUELLE} fehlen oder sind ungültig")

        je_art = kennzahlen.je_art.model_dump()
        argv: list[Any] = [task.case_id, quartal, kennzahlen.zeilen, kennzahlen.fehler_gesamt]
        for art in ARTEN:
            argv += [f"art:{art}", je_art[art]]
        redis = self.ctx.redis
        gezaehlt = await redis.eval(
            _ZAEHLEN_LUA,
            4,
            summen_key(quartal),
            faelle_key(quartal),
            INDEX_KEY,
            abschluss_key(quartal),
            *argv,
        )
        summen = summen_lesen(await redis.hgetall(summen_key(quartal)))
        abgeschlossen = bool(await redis.exists(abschluss_key(quartal)))
        data = {
            "quartal": quartal,
            "faelle": summen["faelle"],
            "fehler_je_art": summen["fehler_je_art"],
            "zeilen": summen["zeilen"],
            "fehler_gesamt": summen["fehler_gesamt"],
            "gezaehlt": bool(int(gezaehlt)),
            "abgeschlossen": abgeschlossen,
        }
        note = f"{quartal}: {summen['faelle']} Fall/Fälle gezählt"
        if abgeschlossen:
            note += " (Fall nach dem Quartalsabschluss)"
        return StepResult(data=data, note=note)

    def _nicht_gezaehlt(self, quartal: str, grund: str) -> StepResult:
        data = {
            "quartal": quartal,
            "faelle": 0,
            "fehler_je_art": dict.fromkeys(ARTEN, 0),
            "zeilen": 0,
            "fehler_gesamt": 0,
            "gezaehlt": False,
            "abgeschlossen": False,
        }
        return StepResult(outcome="fail", data=data, note=grund)

    # -- Quartalsabschluss -------------------------------------------------------------------
    async def tick(self) -> None:
        now = self.ctx.clock.now()
        for quartal in sorted(_s(q) for q in await self.ctx.redis.smembers(INDEX_KEY)):
            ab = faellig_ab(quartal, self.versatz_quartale)
            if ab is not None and now >= ab:
                await self.abschliessen(quartal, now)

    async def abschliessen(self, quartal: str, now_sim: float) -> bool:
        """Schreibt Marke und Ereignis in einer Transaktion. True nur für den Aufruf, der abschließt;
        False, wenn das Quartal schon abgeschlossen ist oder sich die Summen gerade ändern (der nächste
        Takt versucht es erneut)."""
        redis = self.ctx.redis
        marke, summen_k = abschluss_key(quartal), summen_key(quartal)
        async with redis.pipeline(transaction=True) as pipe:
            await pipe.watch(marke, summen_k)
            if await pipe.exists(marke):
                await pipe.unwatch()
                return False
            summen = summen_lesen(await pipe.hgetall(summen_k))
            if summen["faelle"] == 0:
                await pipe.unwatch()
                return False
            data = {
                "art": "quartalsabschluss",
                "quartal": quartal,
                "faelle": summen["faelle"],
                "faelle_mit_fehler": summen["faelle_mit_fehler"],
                "zeilen": summen["zeilen"],
                "fehler_gesamt": summen["fehler_gesamt"],
                "fehler_je_art": summen["fehler_je_art"],
                "abgeschlossen_sim": self.ctx.clock.iso(now_sim),
                "hinweis": "Zählwerte des Beispielsystems; kein Versand an eine Kasse",
            }
            event = Event(
                case_id="",
                trace_id="",
                playbook="",
                step="",
                type=m.OPS_ALERT,
                agent=self.name,
                data=data,
                ts_sim=now_sim,
                ts_real=time.time(),
            )
            pipe.multi()
            # Dieselbe Form wie Bus.publish, aber in derselben Transaktion wie die Marke.
            pipe.xadd(EVENTS, {"data": event.model_dump_json()}, maxlen=EVENTS_MAXLEN, approximate=True)
            pipe.set(marke, json.dumps(data, ensure_ascii=False))
            try:
                await pipe.execute()
            except WatchError:
                return False
        self._set("bereit", f"Quartalsabschluss {quartal} bereitgestellt")
        return True


AGENT = AbrQuartalsAggregator
