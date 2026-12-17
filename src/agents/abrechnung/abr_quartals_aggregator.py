"""abr-quartals-aggregator: führt die Summen je Leistungsquartal und stellt den Quartalsabschluss bereit (T46).

Regelbasiert, kein Modell.

Schritt im Playbook (`handle`):
- Liest das Quartal aus dem Fall und die Kennzahlen aus dem Ergebnis von `abr-bericht` und zählt sie in
  Redis im Hash `abr:quartal:<quartal>` auf (`faelle`, `zeilen`, `fehler_gesamt`, je Fehlerart ein Feld).
- Jeder Fall zählt genau einmal, auch wenn die Nachricht doppelt zugestellt wird: Fallkennung merken und
  Summen erhöhen geschehen in einem Lua-Skript, also zusammen oder gar nicht.
- Liefert `quartal`, `faelle`, `fehler_je_art` (Stand nach diesem Fall). Fehlt der Bericht oder ist das
  Quartal ungültig, ist das Ergebnis `fail` (fachlich nicht erfüllt) mit dem Grund in `note`; gezählt wird
  dann nichts, und das Quartal kommt nicht in den Index. Das Quartal stammt aus dem Fall und ist nicht
  vertrauenswürdig: Es zählt nur in der Form `JJJJ-Qn` mit ASCII-Ziffern, Jahr 2000–2099 und Q1–Q4
  (`quartal_teile` in `_hilfen.py`).
- Die Summen zählen **vor der Freigabe**: Der Schritt läuft im Playbook vor der Entscheidung eines
  Menschen. Fälle, die später abgelehnt werden, bleiben in den Summen (Grenze, steht in STAND). Fälle,
  deren Prüfung unvollständig war (`abr-bericht.pruefung_vollstaendig` ist nicht true), zählen in `faelle`
  mit und werden zusätzlich in `faelle_unvollstaendig` geführt.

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
- `tick` behandelt jedes Quartal des Index einzeln. Ein Eintrag, der sich nicht lesen lässt (ungültiger
  Schlüssel aus einem älteren Stand, Summen mit unlesbaren Werten), wird mit einem Logeintrag
  übersprungen und hält kein anderes Quartal auf. Fehler der Verbindung zu Redis werden nicht
  verschluckt: Sie beenden den Takt, der nächste Takt versucht es erneut.

Die Summen sind Zählwerte über Befunde des Beispielsystems, keine Abrechnung gegenüber einer Kasse.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.exceptions import ResponseError, WatchError

from src.agents.abrechnung._hilfen import ARTEN, JeArt, Kennzahlen, quartal_teile
from src.core import messages as m
from src.core.agent import Agent
from src.core.bus import EVENTS, EVENTS_MAXLEN
from src.core.messages import Event, StepResult, Task

AGENT_NAME = "abr-quartals-aggregator"
QUELLE = "abr-bericht"
INDEX_KEY = "abr:quartale"  # Menge der Quartale, zu denen es Summen gibt
ABSCHLUSS_VERSATZ_QUARTALE = 1
FELD_UNVOLLSTAENDIG = "faelle_unvollstaendig"
HINWEIS_ZAEHLUNG = (
    "Zählwerte des Beispielsystems vor der Freigabe: Über die Fälle hat noch kein Mensch entschieden, "
    "später abgelehnte Fälle sind enthalten; kein Versand an eine Kasse"
)

log = logging.getLogger("agent")


def summen_key(quartal: str) -> str:
    return f"abr:quartal:{quartal}"


def faelle_key(quartal: str) -> str:
    return f"abr:quartal-faelle:{quartal}"


def abschluss_key(quartal: str) -> str:
    return f"abr:quartal-abschluss:{quartal}"


# KEYS: Summen, gezählte Fälle, Index, Abschlussmarke. ARGV: Fallkennung, Quartal, Zeilen, Funde gesamt,
# danach Paare aus Feld und Anzahl (je Fehlerart, zuletzt faelle_unvollstaendig mit 0 oder 1).
# Rückgabe 1 = gezählt, 0 = war schon gezählt.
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
    faelle_unvollstaendig: int = Field(default=0, ge=0)
    gezaehlt: bool
    abgeschlossen: bool
    hinweis: str = HINWEIS_ZAEHLUNG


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


def unvollstaendig_lesen(roh: dict[Any, Any]) -> int:
    """Zahl der Fälle im Quartal, deren Prüfung unvollständig war. Eigenes Feld neben den Summen."""
    return _zahlen(roh).get(FELD_UNVOLLSTAENDIG, 0)


def faellig_ab(quartal: Any, versatz: int = ABSCHLUSS_VERSATZ_QUARTALE) -> float | None:
    """Simulierter Zeitpunkt, ab dem der Abschluss fällig ist: Ende des Leistungsquartals plus `versatz`
    ganze Quartale. '2025-Q4' mit Versatz 1 → 2026-04-01T00:00 UTC. Ungültiges Quartal oder ein Datum
    außerhalb des Kalenders → None; die Funktion löst keine Ausnahme aus."""
    teile = quartal_teile(quartal)
    if teile is None:
        return None
    jahr, nummer = teile
    index = jahr * 4 + (nummer - 1) + 1 + max(0, versatz)  # erstes Quartal, das nicht mehr dazugehört
    try:
        return datetime(index // 4, 3 * (index % 4) + 1, 1, tzinfo=UTC).timestamp()
    except (ValueError, OverflowError):
        return None


class AbrQuartalsAggregator(Agent):
    output_model = Ergebnis
    tick_interval_s: ClassVar[float] = 2.0
    versatz_quartale: ClassVar[int] = ABSCHLUSS_VERSATZ_QUARTALE

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._unlesbar: set[tuple[str, str]] = set()

    # -- Schritt im Playbook -----------------------------------------------------------------
    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task).get("payload")
        quartal = payload.get("quartal") if isinstance(payload, dict) else None
        if quartal_teile(quartal) is None:  # streng: ASCII-Ziffern, plausibles Jahr, Q1–Q4
            return self._nicht_gezaehlt(
                "", "Quartal fehlt oder ist ungültig (erwartet JJJJ-Qn, Jahr 2000–2099): Fall nicht gezählt"
            )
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
        # Vorsichtig: Nur ein Bericht, der die Prüfung ausdrücklich als vollständig meldet, zählt so.
        argv += [FELD_UNVOLLSTAENDIG, 0 if bericht.get("pruefung_vollstaendig") is True else 1]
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
        roh = await redis.hgetall(summen_key(quartal))
        summen = summen_lesen(roh)
        abgeschlossen = bool(await redis.exists(abschluss_key(quartal)))
        data = {
            "quartal": quartal,
            "faelle": summen["faelle"],
            "fehler_je_art": summen["fehler_je_art"],
            "zeilen": summen["zeilen"],
            "fehler_gesamt": summen["fehler_gesamt"],
            "faelle_unvollstaendig": unvollstaendig_lesen(roh),
            "gezaehlt": bool(int(gezaehlt)),
            "abgeschlossen": abgeschlossen,
            "hinweis": HINWEIS_ZAEHLUNG,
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
            "faelle_unvollstaendig": 0,
            "gezaehlt": False,
            "abgeschlossen": False,
            "hinweis": HINWEIS_ZAEHLUNG,
        }
        return StepResult(outcome="fail", data=data, note=grund)

    # -- Quartalsabschluss -------------------------------------------------------------------
    async def tick(self) -> None:
        now = self.ctx.clock.now()
        eintraege = await self.ctx.redis.smembers(INDEX_KEY)
        for roh in sorted(eintraege, key=repr):
            # Jedes Quartal für sich: Ein unlesbarer Eintrag hält die anderen nicht auf.
            try:
                quartal = _s(roh)
                ab = faellig_ab(quartal, self.versatz_quartale)
                if ab is None:
                    self._melde_unlesbar(roh, "kein gültiges Quartal")
                    continue
                if now >= ab:
                    await self.abschliessen(quartal, now)
            except (
                ValueError,
                TypeError,
                ArithmeticError,
                LookupError,
                ValidationError,
                ResponseError,
            ) as exc:
                self._melde_unlesbar(roh, type(exc).__name__)

    def _melde_unlesbar(self, eintrag: Any, grund: str) -> None:
        """Logeintrag je Eintrag und Grund einmal je Instanz, damit der Takt das Log nicht füllt."""
        schluessel = (repr(eintrag)[:80], grund)
        if schluessel not in self._unlesbar:
            self._unlesbar.add(schluessel)
            log.warning("%s: Eintrag %s im Quartalsindex übersprungen (%s)", self.name, schluessel[0], grund)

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
            roh = await pipe.hgetall(summen_k)
            summen = summen_lesen(roh)
            if summen["faelle"] == 0:
                await pipe.unwatch()
                return False
            data = {
                "art": "quartalsabschluss",
                "quartal": quartal,
                "faelle": summen["faelle"],
                "faelle_mit_fehler": summen["faelle_mit_fehler"],
                "faelle_unvollstaendig": unvollstaendig_lesen(roh),
                "zeilen": summen["zeilen"],
                "fehler_gesamt": summen["fehler_gesamt"],
                "fehler_je_art": summen["fehler_je_art"],
                "abgeschlossen_sim": self.ctx.clock.iso(now_sim),
                "stand": "vor_freigabe",
                "hinweis": HINWEIS_ZAEHLUNG,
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
