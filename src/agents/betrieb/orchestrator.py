"""Orchestrator: greift nur bei Ausnahmen ein, nach Runbook, mit geschlossenem Maßnahmenkatalog.

Nicht im Normalpfad
- Der Orchestrator steht in keinem Playbook. `handle()` liefert `fail`. Er liest `stream:events` in
  `tick()` über die eigene Consumer Group `g:orchestrator` (ab `$` angelegt: Ein erster Start
  entscheidet nicht den ganzen Verlauf nach). Ereignisse, die kein Auslöser sind, werden nur bestätigt:
  kein Modellaufruf, keine Entscheidung, kein Schlüssel in Redis.

Auslöser → Runbook (Tabelle in `orchestrator_runbooks.AUSLOESER`, Vertrag Phase 4 Abschnitt 3)
- `ops.alert` nach `art`, `step.timeout` ohne Behandler, `case.escalated` nach Ablehnung eines
  Kritikers, `case.no_playbook`, `step.dead_letter` ab einer Schwelle je Zeitfenster (Tabelle
  `dead_letter`), offener Circuit Breaker (im Takt aus `cb:<modell>:open_until` gelesen).

Modell schlägt vor, Code entscheidet
- Das Modell bekommt das Runbook als `knowledge` und als `case_data` ausschließlich geprüfte
  Kennungen und Zahlen (`_kennung`, `_zahlen`): keinen Freitext aus `data.grund`, `data.hinweis`,
  Notizen oder dem Fall. Die Ausgabe ist ein Enum über den Katalog.
- Der Code prüft den Vorschlag gegen `erlaubte_massnahmen` und die Grenzen (Pause, einmal
  wiederholen je Fall und Schritt, eskalieren nur, wenn der Fall bei keinem Menschen liegt).
  Unzulässig → `standard_massnahme`; die Begründung nennt die Abweichung.
- Ohne Modell handlungsfähig: Ist das Modell nicht verfügbar (Budget, Rate, Breaker, keine gültige
  Ausgabe, keine Antwort in `modell_timeout()`) oder die Obergrenze der Modellaufrufe erreicht, gilt
  sofort die Standardmaßnahme. Je Takt dürfen Modellaufrufe zusammen höchstens die Hälfte des
  Schritt-Timeouts dauern (`TAKT_MODELL_ANTEIL`); danach entscheidet der Takt ohne Modell. So bleibt ein
  Takt sicher unter der Hängergrenze des Watchdogs (Schritt-Timeout plus Schonzeit). Bei Budgetstufe `drossel` oder `stopp` wird gar nicht erst gefragt,
  weil `llm.call` dann warten würde.

Nie: Agenten neu starten (allein der Watchdog), Fälle abbrechen, Freigaben erteilen, Ergebnisse
ändern, Budget oder Rate anheben, medizinische Aussagen. Dafür gibt es im Code keinen Weg.

Reihenfolge je Auslöser: Abklingzeit prüfen → entscheiden → Entscheidung und Audit-Eintrag speichern →
Wirkung auslösen → Ereignis `orchestrator.decision` → Schlüssel `orch:erledigt:<Stream-ID>` setzen →
bestätigen. Wird das Ereignis erneut zugestellt, entsteht keine zweite Entscheidung: Entweder steht
der Schlüssel schon, oder der Audit-Eintrag (eindeutiger `dedup_key`) zeigt, dass entschieden ist;
dann wird nur die Wirkung nachgeholt. Grenze: Zwischen den beiden Schreibvorgängen Entscheidung und
Audit liegt kein `await`; nur ein harter Prozessabbruch genau dazwischen kann eine zweite Zeile erzeugen.

Zustand in Redis
- `orch:erledigt:<kennung>` (1 Tag), `orch:abkling:<runbook>:<schluessel>` (Abklingzeit),
  `orch:unterdrueckt:<runbook>:<schluessel>` (in der Abklingzeit gezählte Ereignisse),
  `orch:wiederholt:<fall>:<schritt>` (7 Tage), `orch:modell` und `orch:modell:<runbook>` (Zeitpunkte
  der Modellaufrufe der letzten Stunde), `ops:orchestrator` (Zähler für die Anzeige).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from src.agents.betrieb.orchestrator_runbooks import (
    MODELLAUFRUFE_PRO_STUNDE,
    Massnahme,
    Runbook,
    lade_runbooks,
)
from src.core import messages as m
from src.core.agent import INTAKE_PAUSE_KEY, INTAKE_PAUSE_MAX_S, Agent
from src.core.bus import EVENTS, group_name
from src.core.limits import LLMUnavailable
from src.core.llm import LLMError, LLMRequest, load_prompt, register_mock
from src.core.messages import Event, StepResult, Task
from src.core.playbook import load_playbooks
from src.core.registry import GROUPS

log = logging.getLogger("orchestrator")

NAME = "orchestrator"
GROUP = group_name(NAME)
BATCH = 200
MAX_BATCHES = 10  # je Takt, damit ein großer Rückstand den Agenten nicht blockiert
# Länger wartet ein Takt nie auf eine Antwort (höchstens ein Viertel des Schritt-Timeouts).
MODELL_TIMEOUT_S = 30.0
# Anteil des Schritt-Timeouts, den Modellaufrufe in einem Takt zusammen dauern dürfen.
TAKT_MODELL_ANTEIL = 0.5
TAKT_S = 1.0  # echte Sekunden zwischen zwei Takten (extras: orchestrator_takt_s)
ERLEDIGT_TTL_S = 86400
WIEDERHOLT_TTL_S = 7 * 86400
BREAKER_PRUEFEN_S = 5.0  # Abstand, in dem die Breaker-Schlüssel gelesen werden
MAX_VERSUCHE = 5  # so oft wird ein Ereignis versucht, bevor es mit Audit-Eintrag aufgegeben wird
HINWEIS = "orchestrator-hinweis"
AKTION = "orchestrator.entscheidung"
UNGUELTIG = "[ungueltig]"
# Für Kennungen ohne geschlossene Menge im Ereignis (Falltyp, Modell): steht der Wert nicht in der
# bekannten Menge, geht nur dieser Platzhalter weiter. Die Kennungsform allein ließe Sätze mit
# Bindestrichen durch (B46-5).
UNBEKANNT = "[unbekannt]"
STAND = "ops:orchestrator"

ALERT_RUNBOOK = {
    "budget-drossel": "budget-knapp",
    "budget-stopp": "budget-knapp",
    "rate-backoff": "api-stoerung",
    "backpressure-an": "rueckstau",
    "events-stau": "rueckstau",
    "agent-fehlerhaeufung": "agent-fehlerhaeufung",
    "prozess-ausgefallen": "agent-fehlerhaeufung",
    "neustart-gescheitert": "agent-fehlerhaeufung",
}
# Nur diese Zahlenfelder aus `event.data` gehen an das Modell.
ZAHLEN_FELDER = (
    "share",
    "spent_usd",
    "budget_usd",
    "delay_s",
    "status",
    "rate_alt",
    "rate_neu",
    "hits_5min",
    "treffer_neu",
    "max_backlog",
    "schwelle",
    "laenge",
    "neustarts_im_fenster",
    "replica",
)
BEIM_MENSCHEN = ("eskaliert", "wartet_auf_freigabe", "wartet_auf_rueckfrage")
BEENDET = ("abgeschlossen", "abgebrochen")
WIEDERHOLBAR = ("laeuft", "eskaliert", "wartet_auf_rueckfrage")  # wie Engine._on_command

_KENNUNG = re.compile(r"[a-z0-9_.:-]{1,64}")
_SCHRITT_TEILE = re.compile(
    r"(?P<index>\d{1,3}):(?P<agent>[a-z0-9-]{1,48})(?:~(?P<behandler>[a-z0-9-]{1,48}))?(?:#\d{1,3})?"
)
# Zustände, die der Kern in `case_state.status` schreibt (src/core/engine.py).
FALL_STATUS = {
    "angelegt",
    "laeuft",
    "ohne_playbook",
    "eskaliert",
    "wartet_auf_freigabe",
    "wartet_auf_rueckfrage",
    "abgeschlossen",
    "abgebrochen",
}
_TRIGGER_TYP = re.compile(r"""case\.type\s*==\s*["']([a-z0-9_-]{1,64})["']""")

ANWEISUNG = (
    "Ein Auslöser ist eingetreten. Im Datenblock `ausloeser` stehen seine Kennungen und Zahlen, im "
    "Regelwissen das zuständige Runbook. Schlage genau eine Maßnahme vor, die das Runbook erlaubt, und "
    "begründe sie in ein bis zwei Sätzen mit Auslöser und Runbook. Setze `pause_sekunden` nur bei "
    "einspeisung_pausieren, sonst 0."
)


class Vorschlag(BaseModel):
    """Ausgabe des Modells. `massnahme` ist ein Enum über den geschlossenen Katalog."""

    model_config = ConfigDict(extra="forbid")

    massnahme: Massnahme
    begruendung: str
    mensch_informieren: bool
    pause_sekunden: int


@dataclass
class Ausloeser:
    kennung: str  # Stream-ID des Ereignisses (oder eine gebildete Kennung beim Breaker)
    runbook: str
    schluessel: str  # Fall, Agent oder Art: Einheit der Abklingzeit
    trigger: str  # Kurzform für die Spalte `trigger`
    typ: str
    art: str = ""
    case_id: str = ""
    trace_id: str = ""
    daten: dict[str, Any] = field(default_factory=dict)  # nur geprüfte Kennungen und Zahlen


@dataclass
class Entscheidung:
    massnahme: Massnahme
    begruendung: str
    mensch: bool = False
    pause_sekunden: int = 0


def _kennung(wert: Any, erlaubt=None) -> str:
    """Gibt `wert` nur zurück, wenn es eine Kennung ist (und, falls angegeben, in `erlaubt` steht).
    Alles andere wird zum Platzhalter: kein Freitext an das Modell."""
    if not isinstance(wert, str) or _KENNUNG.fullmatch(wert) is None:
        return UNGUELTIG
    if erlaubt is not None and wert not in erlaubt:
        return UNGUELTIG
    return wert


def _bekannt(wert: Any, bekannt: set[str]) -> str:
    """Wie `_kennung` mit Menge, aber ein unbekannter Wert wird zu `UNBEKANNT`: Falltyp und Modell haben
    keinen Platzhalter für „ungültig“, nur für „nicht aus Playbooks bzw. Konfiguration bekannt“."""
    if isinstance(wert, str) and wert in bekannt and _KENNUNG.fullmatch(wert):
        return wert
    return UNBEKANNT


def bekannte_falltypen(playbooks: dict[str, Any]) -> set[str]:
    """Falltypen, die in einem Playbook-Auslöser als `case.type == "…"` stehen."""
    return {typ for pb in playbooks.values() for typ in _TRIGGER_TYP.findall(pb.trigger or "")}


def bekannte_modelle(ctx) -> set[str]:
    """Modell-IDs aus der Konfiguration (MODEL_WORKER, MODEL_CRITIC, MODEL_ORCHESTRATOR) und die
    Platzhalter des Mock-Modus aus der Preistabelle. Nichts davon kommt aus einem Ereignis."""
    s = ctx.settings
    modelle = {s.model_worker, s.model_critic, s.model_orchestrator}
    preise = getattr(getattr(ctx, "llm", None), "prices", None) or {}
    mock = preise.get("mock") if isinstance(preise, dict) else None
    if isinstance(mock, dict):
        modelle |= {v for v in mock.values() if isinstance(v, str)}
    return {x for x in modelle if x}


def _zahlen(data: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for feld in ZAHLEN_FELDER:
        wert = data.get(feld)
        if isinstance(wert, (int, float)) and not isinstance(wert, bool) and math.isfinite(wert):
            out[feld] = wert
    return out


def _satz(text: str, laenge: int = 300) -> str:
    return " ".join(str(text).split())[:laenge]


# -- Mock ----------------------------------------------------------------------------------
@register_mock(NAME)
def _mock(req: LLMRequest) -> dict:
    """Deterministischer Vorschlag aus den Kennungen des Auslösers. Bildet nur den Modellteil nach;
    geprüft und begrenzt wird der Vorschlag im Agenten, in Mock und Live gleich."""
    try:
        daten = json.loads(req.case_data.get("ausloeser", "{}"))
    except ValueError:
        daten = {}
    runbook, art = daten.get("runbook", ""), daten.get("art", "")
    massnahme, mensch, pause = Massnahme.MENSCH_INFORMIEREN, False, 0
    if runbook == "budget-knapp":
        massnahme, pause = Massnahme.EINSPEISUNG_PAUSIEREN, 300
    elif runbook == "api-stoerung":
        massnahme, pause, mensch = Massnahme.EINSPEISUNG_PAUSIEREN, 60, art == "breaker-offen"
    elif runbook == "rueckstau" and art == "backpressure-an":
        massnahme, pause = Massnahme.EINSPEISUNG_PAUSIEREN, 30
    elif runbook == "agent-fehlerhaeufung" and daten.get("ereignis_typ") == m.STEP_TIMEOUT:
        if daten.get("fall_vorhanden") and not daten.get("bereits_wiederholt"):
            massnahme = Massnahme.FALL_WIEDERHOLEN
    elif runbook == "fall-ohne-playbook":
        massnahme = Massnahme.FALL_ESKALIEREN
    elif runbook == "dead-letter-voll":
        massnahme, pause, mensch = Massnahme.EINSPEISUNG_PAUSIEREN, 120, True
    return {
        "massnahme": massnahme.value,
        "begruendung": f"Mock-Vorschlag nach Runbook {_kennung(runbook)} für Auslöser {_kennung(art)}.",
        "mensch_informieren": mensch,
        "pause_sekunden": pause,
    }


class Orchestrator(Agent):
    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        # Ausnahmen eilen nicht auf Millisekunden: ein Takt je Sekunde hält die Last auf Redis und der
        # Ereignisschleife klein (ein schneller Takt verlängerte die Takte anderer Betriebsagenten messbar).
        self.tick_interval_s = float(ctx.extras.get("orchestrator_takt_s", TAKT_S))
        # Erster Takt erst nach einem Abstand: Die Gruppe steht ab `setup()`, verpasst wird nichts, und der
        # Start der Gruppe betrieb wird nicht zusätzlich belastet.
        self._last_tick = time.monotonic()
        # Beides scheitert laut: kein stiller Start mit halbem Regelwerk.
        self.runbooks: dict[str, Runbook] = lade_runbooks(ctx.extras.get("runbook_dir"))
        self.playbooks = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())
        self.prompt, self.prompt_version = load_prompt(NAME)
        self.agenten = {*ctx.registry.names(), "engine", "supervisor"}
        self.falltypen = bekannte_falltypen(self.playbooks)
        self.modelle = bekannte_modelle(ctx)
        self.entschieden = 0
        self.modellaufrufe = 0
        self._gesehen: dict[str, float] = {}  # Stream-ID → erster Blick (für die Karenzzeit)
        self._versuche: dict[str, int] = {}
        self._last_foreign = float("-inf")
        self._last_breaker = float("-inf")
        self._takt_beginn = time.monotonic()

    async def setup(self) -> None:
        await self.ctx.bus.ensure_group(EVENTS, GROUP, start="$")

    async def handle(self, task: Task) -> StepResult:
        return StepResult(
            outcome="fail",
            data={"hinweis": "Der Orchestrator steht in keinem Playbook und bearbeitet keine Fallschritte"},
            note="Orchestrator bearbeitet keine Fallschritte",
        )

    # -- Takt ------------------------------------------------------------------------------
    def modell_timeout(self) -> float:
        grenze = self.ctx.extras.get("orchestrator_modell_timeout_s", MODELL_TIMEOUT_S)
        return max(0.1, min(grenze, self.ctx.settings.step_timeout_s / 4))

    async def tick(self) -> None:
        ctx = self.ctx
        self._takt_beginn = time.monotonic()
        await ctx.bus.ensure_group(EVENTS, GROUP, start="$")  # auch nach einem geleerten Redis wieder da
        # 1. Eigene unbestätigte Einträge (Absturz vor dem Bestätigen, oder Karenzzeit läuft noch).
        own = await ctx.bus.read_own_pending(EVENTS, GROUP, self.consumer, count=BATCH)
        await self._stapel(own)
        # 2. Einträge eines anderen, verschwundenen Consumers dieser Gruppe übernehmen.
        now = time.monotonic()
        if now - self._last_foreign > min(ctx.settings.claim_idle / 1000, 60.0):
            self._last_foreign = now
            await self._stapel(
                await ctx.bus.claim_stale(EVENTS, GROUP, self.consumer, ctx.settings.claim_idle, count=BATCH)
            )
        # 3. Neue Ereignisse.
        for _ in range(MAX_BATCHES):
            rows = await ctx.bus.read_new(EVENTS, GROUP, self.consumer, count=BATCH, block_ms=1)
            await self._stapel(rows)
            if len(rows) < BATCH:
                break
        # 4. Offene Circuit Breaker (kein Ereignis auf dem Stream).
        if now - self._last_breaker >= ctx.extras.get("orchestrator_breaker_s", BREAKER_PRUEFEN_S):
            self._last_breaker = now
            await self._breaker()

    async def _stapel(self, rows: list[tuple[str, dict[str, str]]]) -> None:
        """Bearbeitet einen Stapel und bestätigt alles Erledigte in einem Aufruf."""
        fertig: list[str] = []
        try:
            for stream_id, fields in rows:
                if await self._ereignis(stream_id, fields):
                    fertig.append(stream_id)
        finally:
            if fertig:
                await asyncio.shield(self.ctx.redis.xack(EVENTS, GROUP, *fertig))
                for stream_id in fertig:
                    self._gesehen.pop(stream_id, None)
                    self._versuche.pop(stream_id, None)

    async def _ereignis(self, stream_id: str, fields: dict[str, str]) -> bool:
        """True: erledigt, kann bestätigt werden. False: bleibt offen (Karenzzeit oder Fehler)."""
        if not fields:
            return True  # zugestellt, aber nicht mehr im Stream: nichts zu entscheiden
        try:
            event = Event.model_validate_json(fields.get("data", ""))
        except ValidationError:
            return True  # ungültige Ereignisse protokolliert der Audit-Logger
        try:
            ausloeser = self.erkenne(event, stream_id)
            if ausloeser is None:
                return True
            karenz = self.runbooks[ausloeser.runbook].karenz_s
            if karenz > 0:
                erster_blick = self._gesehen.setdefault(stream_id, time.monotonic())
                if time.monotonic() - erster_blick < karenz:
                    return False
            await self.bearbeite(ausloeser)
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Ein einzelnes Ereignis darf den Takt nicht anhalten. Es bleibt offen und wird im nächsten
            # Takt erneut versucht; hilft das nicht, wird es mit Audit-Eintrag aufgegeben.
            self.errors += 1
            versuche = self._versuche.get(stream_id, 0) + 1
            self._versuche[stream_id] = versuche
            log.exception("Orchestrator: Ereignis %s nicht bearbeitbar (Versuch %s)", stream_id, versuche)
            if versuche < MAX_VERSUCHE:
                return False
            self.ctx.store.audit(
                self.name,
                "orchestrator.aufgegeben",
                ts_sim=self.ctx.clock.now(),
                detail={"stream_id": stream_id, "fehler": type(exc).__name__, "versuche": versuche},
                dedup_key=f"orchestrator-aufgegeben:{stream_id}",
            )
            return True

    # -- Auslöser erkennen -------------------------------------------------------------------
    def _ohne_behandler(self, event: Event) -> bool:
        """Frist abgelaufen und das Playbook nennt dafür nichts (die Engine eskaliert dann), oder der
        Behandler selbst antwortet nicht."""
        if "~" in event.step:
            return True
        playbook = self.playbooks.get(event.playbook)
        index = event.step.split(":", 1)[0]
        if playbook is None or not index.isdigit() or int(index) >= len(playbook.steps):
            return True
        return "on_timeout" not in playbook.steps[int(index)].handlers

    def erkenne(self, event: Event, stream_id: str) -> Ausloeser | None:
        """Ordnet ein Ereignis einem Runbook zu. None: kein Auslöser (der Normalfall)."""
        data = event.data if isinstance(event.data, dict) else {}
        basis: dict[str, Any] = {"ereignis_typ": event.type}
        gemeinsam = {"kennung": stream_id, "typ": event.type, "trace_id": event.trace_id}
        if event.type == m.OPS_ALERT:
            art = data.get("art")
            runbook = ALERT_RUNBOOK.get(art) if isinstance(art, str) else None
            if runbook is None:
                return None
            basis["art"] = art
            schluessel = art
            if "agent" in data:
                basis["agent"] = _kennung(data["agent"], self.agenten)
            if "engster_agent" in data and data["engster_agent"]:
                basis["engster_agent"] = _kennung(data["engster_agent"], self.agenten)
            if "gruppe" in data:
                gruppe = str(data["gruppe"]).removeprefix("g:").removesuffix(" (fehlt)")
                basis["gruppe"] = _kennung(gruppe, {*GROUPS, *self.agenten})
            if "modell" in data and data["modell"]:
                basis["modell"] = _bekannt(data["modell"], self.modelle)
            if runbook == "agent-fehlerhaeufung":
                betroffen = basis.get("agent") or basis.get("gruppe") or UNGUELTIG
                schluessel = f"{art}:{betroffen}"
            basis["zahlen"] = _zahlen(data)
            return Ausloeser(
                runbook=runbook,
                schluessel=schluessel,
                trigger=f"ops.alert:{art}",
                art=art,
                daten=basis,
                **gemeinsam,
            )
        if event.type == m.STEP_TIMEOUT:
            if not event.case_id or not self._ohne_behandler(event):
                return None
            basis.update(self._schritt_daten(event), art="frist-ohne-behandler")
            basis["agent"] = _kennung(data.get("agent"), self.agenten)
            return Ausloeser(
                runbook="agent-fehlerhaeufung",
                schluessel=f"fall:{event.case_id}",
                trigger="step.timeout:ohne-behandler",
                art="frist-ohne-behandler",
                case_id=event.case_id,
                daten=basis,
                **gemeinsam,
            )
        if event.type == m.CASE_ESCALATED:
            kritiker = data.get("agent")
            if data.get("anlass") != "on_reject" or not isinstance(kritiker, str):
                return None
            if not kritiker.startswith("krit-") or kritiker not in self.agenten or not event.case_id:
                return None
            basis.update(
                self._schritt_daten(event), art="kritiker-ablehnung", agent=kritiker, anlass="on_reject"
            )
            return Ausloeser(
                runbook="kritiker-widerspruch",
                schluessel=f"fall:{event.case_id}",
                trigger=f"case.escalated:on_reject:{kritiker}",
                art="kritiker-ablehnung",
                case_id=event.case_id,
                daten=basis,
                **gemeinsam,
            )
        if event.type == m.CASE_NO_PLAYBOOK:
            if not event.case_id:
                return None
            basis.update(art="kein-playbook", falltyp=_bekannt(data.get("type"), self.falltypen))
            return Ausloeser(
                runbook="fall-ohne-playbook",
                schluessel=f"fall:{event.case_id}",
                trigger="case.no_playbook",
                art="kein-playbook",
                case_id=event.case_id,
                daten=basis,
                **gemeinsam,
            )
        if event.type == m.STEP_DEAD_LETTER:
            grenzen = self.runbooks["dead-letter-voll"].grenzen
            fenster, schwelle = float(grenzen["fenster_s"]), int(grenzen["schwelle"])
            zeile = self.ctx.store.one(
                "SELECT COUNT(*) AS n FROM dead_letter WHERE ts_real>=?", (time.time() - fenster,)
            )
            anzahl = int(zeile["n"]) if zeile else 0
            if anzahl < schwelle:
                return None
            basis.update(art="dead-letter-schwelle", agent=_kennung(event.agent, self.agenten))
            basis["zahlen"] = {"dead_letter_im_fenster": anzahl, "schwelle": schwelle, "fenster_s": fenster}
            # Kein Fallbezug: Die Schwelle ist ein Zustand des Netzes, nicht dieses einen Falls.
            return Ausloeser(
                runbook="dead-letter-voll",
                schluessel="dead-letter",
                trigger=f"step.dead_letter:{anzahl}-in-{int(fenster)}s",
                art="dead-letter-schwelle",
                daten=basis,
                **gemeinsam,
            )
        return None

    def _schritt_daten(self, event: Event) -> dict[str, Any]:
        return {"schritt": self._schritt(event), "playbook": _kennung(event.playbook, set(self.playbooks))}

    def _schritt(self, event: Event) -> str:
        """Schritt-Kennung nur, wenn sie zum Playbook passt (B46-12): Form `<index>:<agent>[~<behandler>][#n]`,
        Agent und Behandler in der Registry; mit bekanntem Playbook muss der Index dort auf genau diesen
        Agenten zeigen und der Behandler einer seiner Handler sein. Sonst `UNBEKANNT`."""
        treffer = _SCHRITT_TEILE.fullmatch(event.step or "")
        if treffer is None:
            return UNBEKANNT
        index, agent, behandler = int(treffer["index"]), treffer["agent"], treffer["behandler"]
        if agent not in self.agenten or (behandler is not None and behandler not in self.agenten):
            return UNBEKANNT
        playbook = self.playbooks.get(event.playbook)
        if playbook is not None:
            if index >= len(playbook.steps) or playbook.steps[index].agent != agent:
                return UNBEKANNT
            if behandler is not None:
                handler_agenten = {
                    h.get("agent") for h in playbook.steps[index].handlers.values() if isinstance(h, dict)
                }
                if behandler not in handler_agenten:
                    return UNBEKANNT
        return event.step

    async def _breaker(self) -> None:
        """Offene Circuit Breaker sind kein Ereignis; sie werden hier aus Redis gelesen."""
        now = time.time()
        async for key in self.ctx.redis.scan_iter(match="cb:*:open_until", count=100):
            key = key.decode() if isinstance(key, bytes) else key
            try:
                bis = float(await self.ctx.redis.get(key) or 0)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(bis) or bis <= now:
                continue
            roh = key[len("cb:") : -len(":open_until")]
            modell = _bekannt(roh, self.modelle)
            # Abklingzeit und Erledigt-Marke je Schlüssel: Ein unbekannter Name wird zum Platzhalter plus
            # Prüfsumme, damit verschiedene Breaker getrennt bleiben, ohne dass Text aus dem Namen weitergeht.
            einheit = (
                modell
                if modell != UNBEKANNT
                else f"{UNBEKANNT}-{hashlib.sha256(roh.encode()).hexdigest()[:12]}"
            )
            await self.bearbeite(
                Ausloeser(
                    kennung=f"cb:{einheit}:{int(bis)}",
                    runbook="api-stoerung",
                    schluessel=f"cb:{einheit}",
                    trigger="cb:offen",
                    typ="cb.offen",
                    art="breaker-offen",
                    daten={
                        "ereignis_typ": "cb.offen",
                        "art": "breaker-offen",
                        "modell": modell,
                        "zahlen": {"offen_noch_s": round(bis - now, 1)},
                    },
                )
            )

    # -- Entscheiden -------------------------------------------------------------------------
    async def bearbeite(self, a: Ausloeser) -> Entscheidung | None:
        """Ein Auslöser → höchstens eine Entscheidung. None: schon erledigt oder in der Abklingzeit."""
        ctx, redis = self.ctx, self.ctx.redis
        runbook = self.runbooks[a.runbook]
        erledigt = f"orch:erledigt:{a.kennung}"
        if await redis.exists(erledigt):
            return None
        dedup = f"orchestrator:{a.kennung}"
        alt = ctx.store.one("SELECT detail FROM audit WHERE dedup_key=?", (dedup,))
        if alt is not None:
            # Entschieden und gespeichert, aber vor dem Abschluss unterbrochen: nur die Wirkung nachholen.
            detail = json.loads(alt["detail"])
            e = Entscheidung(
                Massnahme(detail["massnahme"]),
                "",
                bool(detail.get("mensch")),
                int(detail.get("pause_sekunden", 0)),
            )
        else:
            abkling = f"orch:abkling:{a.runbook}:{a.schluessel}"
            zaehler = f"orch:unterdrueckt:{a.runbook}:{a.schluessel}"
            if runbook.abklingzeit_s > 0:
                frei = await redis.set(
                    abkling, a.kennung, nx=True, px=max(1, int(runbook.abklingzeit_s * 1000))
                )
                if not frei and await redis.get(abkling) != a.kennung:
                    # In der Abklingzeit: zählen, nicht neu entscheiden.
                    await redis.incr(zaehler)
                    await redis.expire(zaehler, ERLEDIGT_TTL_S)
                    await redis.hincrby(STAND, "unterdrueckt", 1)
                    await redis.set(erledigt, "unterdrueckt", ex=ERLEDIGT_TTL_S)
                    return None
            unterdrueckt = int(await redis.get(zaehler) or 0)
            e = await self._entscheide(a, runbook, unterdrueckt)
            mensch = e.mensch or e.massnahme in (Massnahme.MENSCH_INFORMIEREN, Massnahme.FALL_ESKALIEREN)
            ts_sim = ctx.clock.now()
            # Zwei Schreibvorgänge ohne await dazwischen (siehe Modulkommentar).
            ctx.store.add_orchestrator_decision(
                trigger=a.trigger,
                runbook=a.runbook,
                decision=e.massnahme.value,
                reasoning=e.begruendung,
                ts_sim=ts_sim,
                case_id=a.case_id,
                actions=self._aktionen(e),
                human_informed=mensch,
            )
            ctx.store.audit(
                self.name,
                AKTION,
                ts_sim=ts_sim,
                case_id=a.case_id,
                trace_id=a.trace_id,
                detail={
                    "runbook": a.runbook,
                    "massnahme": e.massnahme.value,
                    "ausloeser": a.trigger,
                    "stream_id": a.kennung,
                    "pause_sekunden": e.pause_sekunden,
                    "mensch": e.mensch,
                },
                dedup_key=dedup,
            )
            self.entschieden += 1
            await redis.delete(zaehler)
            await redis.hincrby(STAND, "entscheidungen", 1)
        await self._ausfuehren(a, e)
        await ctx.emit(
            m.ORCHESTRATOR_DECISION,
            self.name,
            {"runbook": a.runbook, "massnahme": e.massnahme.value, "art": a.art},
            case_id=a.case_id,
            trace_id=a.trace_id,
        )
        await redis.set(erledigt, "1", ex=ERLEDIGT_TTL_S)
        return e

    @staticmethod
    def _aktionen(e: Entscheidung) -> list[dict[str, Any]]:
        aktionen: list[dict[str, Any]] = []
        if e.massnahme == Massnahme.FALL_WIEDERHOLEN:
            aktionen.append({"art": m.ORCHESTRATOR_COMMAND, "command": "wiederholen"})
        elif e.massnahme == Massnahme.FALL_ESKALIEREN:
            aktionen.append({"art": m.ORCHESTRATOR_COMMAND, "command": "eskalieren"})
        elif e.massnahme == Massnahme.EINSPEISUNG_PAUSIEREN:
            aktionen.append({"art": "einspeisung_pause", "sekunden": e.pause_sekunden})
        if e.mensch or e.massnahme == Massnahme.MENSCH_INFORMIEREN:
            aktionen.append({"art": m.OPS_ALERT, "meldung": HINWEIS})
        return aktionen

    async def _fall(self, a: Ausloeser) -> dict[str, Any]:
        """Zustand des betroffenen Falls als Kennungen (für Modell und Grenzen)."""
        if not a.case_id:
            return {"fall_vorhanden": False}
        state = self.ctx.store.get_case_state(a.case_id)
        if state is None:
            return {"fall_vorhanden": False}
        return {
            "fall_vorhanden": True,
            "fall_status": _bekannt(state["status"], FALL_STATUS),
            "schritt_index": int(state["step_index"]),
            "bereits_wiederholt": bool(
                await self.ctx.redis.exists(f"orch:wiederholt:{a.case_id}:{state['step_index']}")
            ),
        }

    async def _unzulaessig(
        self, massnahme: Massnahme, pause: int, a: Ausloeser, runbook: Runbook, fall: dict[str, Any]
    ) -> str:
        """Grenzen im Code. Leerer Text: zulässig. Sonst der Grund der Ablehnung."""
        if massnahme not in runbook.erlaubt:
            return f"{massnahme.value} ist im Runbook {runbook.name} nicht erlaubt"
        if massnahme == Massnahme.EINSPEISUNG_PAUSIEREN:
            if not 1 <= pause <= runbook.pause_sekunden_max:
                return f"Pause von {pause} s liegt außerhalb der Grenze 1 bis {runbook.pause_sekunden_max} s"
        if massnahme in (Massnahme.FALL_WIEDERHOLEN, Massnahme.FALL_ESKALIEREN):
            if not fall.get("fall_vorhanden"):
                return f"{massnahme.value} braucht einen Fall mit Zustand"
            status = fall["fall_status"]
            if massnahme == Massnahme.FALL_ESKALIEREN and status in BEIM_MENSCHEN:
                return f"der Fall liegt schon bei einem Menschen (Zustand {status})"
            if massnahme == Massnahme.FALL_WIEDERHOLEN:
                if status not in WIEDERHOLBAR:
                    return f"im Zustand {status} ist kein Schritt wiederholbar"
                if fall.get("bereits_wiederholt"):
                    return (
                        "dieser Schritt wurde für diesen Fall schon einmal durch den Orchestrator wiederholt"
                    )
        return ""

    async def _modell_frei(self, runbook: Runbook) -> str:
        """Prüft Obergrenzen und Budgetstufe. Leerer Text: Das Modell darf gefragt werden."""
        redis, now = self.ctx.redis, time.time()
        if runbook.modellaufrufe_pro_stunde <= 0:
            return f"Modell nicht befragt: Das Runbook {runbook.name} sieht keinen Modellaufruf vor"
        if time.monotonic() - self._takt_beginn > self.ctx.settings.step_timeout_s * TAKT_MODELL_ANTEIL:
            return "Modell nicht befragt: Zeitbudget des Takts für Modellaufrufe ist aufgebraucht"
        for key, grenze in (
            ("orch:modell", MODELLAUFRUFE_PRO_STUNDE),
            (f"orch:modell:{runbook.name}", runbook.modellaufrufe_pro_stunde),
        ):
            await redis.zremrangebyscore(key, "-inf", now - 3600)
            if int(await redis.zcard(key)) >= grenze:
                return f"Modell nicht befragt: Obergrenze von {grenze} Modellaufrufen je Stunde erreicht"
        stufe = await self.ctx.limits.budget_level()
        if stufe != "normal":
            return f"Modell nicht verfügbar: Budgetstufe {stufe}"
        return ""

    async def _vorschlag(
        self, a: Ausloeser, runbook: Runbook, daten: dict[str, Any]
    ) -> tuple[Vorschlag | None, str]:
        """Fragt das Modell. Gibt (Vorschlag, "") oder (None, Grund) zurück; wartet nie auf Verfügbarkeit."""
        grund = await self._modell_frei(runbook)
        if grund:
            return None, grund
        redis, now = self.ctx.redis, time.time()
        for key in ("orch:modell", f"orch:modell:{runbook.name}"):
            await redis.zadd(key, {f"{now}:{a.kennung}": now})
            await redis.expire(key, 7200)
        self.modellaufrufe += 1
        await redis.hincrby(STAND, "modellaufrufe", 1)
        try:
            vorschlag = await asyncio.wait_for(
                self.ctx.llm.call(
                    agent=self.name,
                    system=self.prompt,
                    instruction=ANWEISUNG,
                    output_model=Vorschlag,
                    prompt_version=self.prompt_version,
                    case_data={"ausloeser": json.dumps(daten, ensure_ascii=False, sort_keys=True)},
                    tier=self.spec.tier,
                    knowledge=runbook.text,
                    case_id=a.case_id,
                    trace_id=a.trace_id,
                ),
                timeout=self.modell_timeout(),
            )
        except LLMUnavailable as exc:
            return None, f"Modell nicht verfügbar: {_satz(exc.reason, 120)}"
        except TimeoutError:
            return None, "Modell nicht verfügbar: keine Antwort in der vorgesehenen Zeit"
        except LLMError as exc:
            # Der Text des Fehlers kann Modellausgabe enthalten und bleibt deshalb draußen.
            return None, f"Modell nicht verfügbar: keine gültige Ausgabe ({type(exc).__name__})"
        except Exception as exc:
            # Zum Beispiel fehlende Modell-ID im Live-Modus: Der Orchestrator bleibt handlungsfähig.
            log.warning("Orchestrator: Modellaufruf fehlgeschlagen: %s", type(exc).__name__)
            return None, f"Modell nicht verfügbar: Aufruf fehlgeschlagen ({type(exc).__name__})"
        return vorschlag, ""

    async def _entscheide(self, a: Ausloeser, runbook: Runbook, unterdrueckt: int) -> Entscheidung:
        fall = await self._fall(a)
        kopf = f"Auslöser: {a.trigger}. Runbook: {a.runbook}."
        if unterdrueckt:
            kopf += f" Seit der letzten Entscheidung {unterdrueckt} gleichartige Ereignisse in der Abklingzeit gezählt."
        if a.case_id and fall.get("fall_status") in BEENDET:
            return Entscheidung(
                Massnahme.NICHTS_TUN,
                f"{kopf} Maßnahme: nichts_tun. Der Fall ist inzwischen beendet "
                f"(Zustand {fall['fall_status']}); das Modell wurde nicht befragt.",
            )
        daten = {"runbook": a.runbook, **a.daten, **fall}
        vorschlag, grund = await self._vorschlag(a, runbook, daten)
        herkunft = ""
        if vorschlag is not None:
            pause = vorschlag.pause_sekunden if vorschlag.massnahme == Massnahme.EINSPEISUNG_PAUSIEREN else 0
            ablehnung = await self._unzulaessig(vorschlag.massnahme, pause, a, runbook, fall)
            if not ablehnung:
                mensch = (
                    runbook.mensch_immer
                    or (vorschlag.mensch_informieren and Massnahme.MENSCH_INFORMIEREN in runbook.erlaubt)
                    or self._wiederholt_beim_menschen(vorschlag.massnahme, fall)
                )
                return Entscheidung(
                    vorschlag.massnahme,
                    f"{kopf} Maßnahme: {self._nenne(vorschlag.massnahme, pause)}. Vorschlag des Modells "
                    f"übernommen, geprüft gegen erlaubte Maßnahmen und Grenzen. Begründung des Modells: "
                    f"{_satz(vorschlag.begruendung)}",
                    mensch,
                    pause,
                )
            herkunft = (
                f"Abweichung: Das Modell schlug {vorschlag.massnahme.value} vor; unzulässig, weil {ablehnung}. "
                "Es gilt die Standardmaßnahme des Runbooks."
            )
        else:
            herkunft = f"{grund}. Es gilt die Standardmaßnahme des Runbooks."
        massnahme, pause = runbook.standard, 0
        if massnahme == Massnahme.EINSPEISUNG_PAUSIEREN:
            pause = runbook.pause_sekunden
        ablehnung = await self._unzulaessig(massnahme, pause, a, runbook, fall)
        if ablehnung:
            # Auch die Standardmaßnahme scheitert an einer Grenze im Code: Mensch informieren, wenn das
            # Runbook es erlaubt, sonst nichts tun. Beides ändert keinen Fall.
            ersatz = (
                Massnahme.MENSCH_INFORMIEREN
                if Massnahme.MENSCH_INFORMIEREN in runbook.erlaubt
                else Massnahme.NICHTS_TUN
            )
            herkunft += f" Die Standardmaßnahme {massnahme.value} ist hier nicht ausführbar, weil {ablehnung}; stattdessen {ersatz.value}."
            massnahme, pause = ersatz, 0
        return Entscheidung(
            massnahme,
            f"{kopf} Maßnahme: {self._nenne(massnahme, pause)}. {herkunft}",
            runbook.mensch_immer or self._wiederholt_beim_menschen(massnahme, fall),
            pause,
        )

    @staticmethod
    def _wiederholt_beim_menschen(massnahme: Massnahme, fall: dict[str, Any]) -> bool:
        """Wird ein Fall wiederholt, der schon in der Freigabe-Queue liegt (die Engine hat ihn nach der
        Frist eskaliert), bleibt sein offener Eintrag dort stehen. Der Hinweis macht das sichtbar; der
        Orchestrator entscheidet den Eintrag nicht (keine Freigaben)."""
        return massnahme == Massnahme.FALL_WIEDERHOLEN and fall.get("fall_status") in BEIM_MENSCHEN

    @staticmethod
    def _nenne(massnahme: Massnahme, pause: int) -> str:
        return (
            f"{massnahme.value} ({pause} s)"
            if massnahme == Massnahme.EINSPEISUNG_PAUSIEREN
            else massnahme.value
        )

    # -- Wirkung -----------------------------------------------------------------------------
    async def _befehl(self, a: Ausloeser, command: str) -> None:
        await self.ctx.emit(
            m.ORCHESTRATOR_COMMAND,
            self.name,
            {"command": command, "grund": f"Orchestrator nach Runbook {a.runbook}", "runbook": a.runbook},
            case_id=a.case_id,
            trace_id=a.trace_id,
        )

    async def _ausfuehren(self, a: Ausloeser, e: Entscheidung) -> None:
        """Löst die Wirkung aus. Jede Wirkung ist wiederholbar (Nachholen nach einer Unterbrechung)."""
        redis = self.ctx.redis
        if e.massnahme == Massnahme.FALL_WIEDERHOLEN:
            state = self.ctx.store.get_case_state(a.case_id)
            if state is not None and state["status"] in WIEDERHOLBAR:
                merker = f"orch:wiederholt:{a.case_id}:{state['step_index']}"
                # Der Merker trägt die Kennung des Auslösers: Nur dieselbe Entscheidung darf den Befehl
                # nach einer Unterbrechung noch einmal senden, keine spätere.
                frei = await redis.set(merker, a.kennung, nx=True, ex=WIEDERHOLT_TTL_S)
                if frei or await redis.get(merker) == a.kennung:
                    await self._befehl(a, "wiederholen")
        elif e.massnahme == Massnahme.FALL_ESKALIEREN:
            state = self.ctx.store.get_case_state(a.case_id)
            if state is not None and state["status"] not in (*BEIM_MENSCHEN, *BEENDET):
                await self._befehl(a, "eskalieren")
        elif e.massnahme == Massnahme.EINSPEISUNG_PAUSIEREN:
            now = time.time()
            sekunden = max(0, min(int(e.pause_sekunden), int(INTAKE_PAUSE_MAX_S)))
            try:
                bisher = float(await redis.get(INTAKE_PAUSE_KEY) or 0)
            except (TypeError, ValueError):
                bisher = 0.0
            if not now < bisher <= now + INTAKE_PAUSE_MAX_S:
                bisher = 0.0  # abgelaufen oder unwirksam
            # Eine laufende längere Pause wird nicht verkürzt.
            await redis.set(INTAKE_PAUSE_KEY, max(bisher, now + sekunden), ex=int(INTAKE_PAUSE_MAX_S) + 60)
        if e.mensch or e.massnahme == Massnahme.MENSCH_INFORMIEREN:
            await self.ctx.emit(
                m.OPS_ALERT,
                self.name,
                {"art": HINWEIS, "runbook": a.runbook, "case_id": a.case_id, "ausloeser": a.trigger},
                case_id=a.case_id,
                trace_id=a.trace_id,
            )


AGENT = Orchestrator
