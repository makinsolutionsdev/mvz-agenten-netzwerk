"""Die vier Prüfungen des Chaos-Tests (Vertrag Phase 4, Abschnitt 5).

Jede Prüfung ist eine Funktion über Store und Redis, die nur liest: Sie ändert weder die Datenbank
noch Redis und hängt an keinem Zustand des Ablaufs. Deshalb lässt sich jede mit einem gebauten
Zustand einzeln zum Scheitern bringen (`tests/chaos/test_pruefungen.py`).

Das Netz läuft weiter, während geprüft wird. Zwei Prüfungen arbeiten deshalb mit einer zweiten
Beobachtung:
- Verlust (2): Ein Fall gilt erst als verloren, wenn er in zwei aufeinanderfolgenden Beobachtungen
  unverändert ohne Auftrag auf demselben Schritt steht (`frueher`). Ohne frühere Beobachtung zählt
  jeder Kandidat sofort.
- Fortschritt (4): Verglichen wird mit den Zustandsmarken vom Ende der Störungen (`vorher`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from src.core.agent import INTAKE_PAUSE_KEY, INTAKE_PAUSE_MAX_S, hb_key
from src.core.bus import DELAYED, agent_stream, group_name
from src.core.clock import ANCHOR_KEY, SIM_START

AGGREGATOR_INDEX = "abr:quartale"
VERSAND_AGENT = "ueb-versand-kim-mock"
BERICHT_AGENT = "abr-bericht"
INDEX_OFFENE_FREIGABE = "idx_review_offen"
REGULAERES_ENDE = ("abgeschlossen", "wartet_auf_freigabe")
MAX_BEFUNDE = 20
UEBERFAELLIG_AB_S = 86400.0  # simulierte Sekunden; der Ablauf setzt 60 echte Sekunden × Zeitfaktor
STILLSTAND_S = 60.0  # echte Sekunden ohne Zustandswechsel, ab denen ein offener Fall als stehend gilt
WARTESCHLANGE_FAKTOR = 5  # so viele Stillstandszeiten darf ein Fall bei einem tätigen Agenten anstehen
TAETIG = ("arbeitet", "gedrosselt", "wiederholt")
MINDEST_NEU_BEENDET = 3  # so viele nach den Störungen angelegte Fälle müssen regulär enden

Marke = tuple[str, str, float]  # (Status, Schritt-Kennung, updated_real); ohne Zustand ("", "", 0.0)


@dataclass
class Pruefung:
    nr: int
    name: str
    bestanden: bool
    zahlen: dict[str, Any]
    befunde: list[str] = field(default_factory=list)
    # Nur für die nächste Beobachtung, nicht für den Bericht: Kandidaten mit ihrer Zustandsmarke.
    merkmale: dict[str, Marke] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "nr": self.nr,
            "name": self.name,
            "bestanden": self.bestanden,
            "zahlen": self.zahlen,
            "befunde": self.befunde[:MAX_BEFUNDE],
            "befunde_gesamt": len(self.befunde),
        }


def _s(value: Any) -> Any:
    return value.decode() if isinstance(value, bytes) else value


def _json(raw: Any) -> Any:
    try:
        return json.loads(_s(raw))
    except (TypeError, ValueError):
        return None


async def einspeisepause_bis(redis, now: float | None = None) -> float | None:
    """Ende der vom Orchestrator angeordneten Einspeisepause (echte Zeit), wenn sie jetzt wirkt; sonst None.
    Dieselbe Regel wie `Context.intake_paused()` im Kern: wirksam nur, wenn das Ende in der Zukunft liegt
    und höchstens INTAKE_PAUSE_MAX_S entfernt ist. Liest nur; der Test ändert die Pause nie."""
    now = time.time() if now is None else now
    try:
        until = float(_s(await redis.get(INTAKE_PAUSE_KEY)) or 0)
    except (TypeError, ValueError):
        return None
    return until if now < until <= now + INTAKE_PAUSE_MAX_S else None


def zustandsmarken(store) -> dict[str, Marke]:
    """Zustandsmarke jedes Falls. Fälle ohne Zustand haben die leere Marke."""
    rows = store.query(
        "SELECT c.case_id, s.status, s.step_id, s.updated_real FROM cases c"
        " LEFT JOIN case_state s ON s.case_id=c.case_id"
    )
    return {
        r["case_id"]: (r["status"] or "", r["step_id"] or "", float(r["updated_real"] or 0.0)) for r in rows
    }


async def simzeit_untergrenze(redis) -> float:
    """Untergrenze der simulierten Zeit, ohne den Zeitfaktor zu kennen: Die Uhr beginnt bei SIM_START oder
    beim Anker in Redis und läuft nur vorwärts."""
    anker = _json(await redis.get(ANCHOR_KEY))
    sim = float(anker.get("sim") or SIM_START) if isinstance(anker, dict) else SIM_START
    return max(SIM_START, sim)


async def offene_auftraege(
    redis, agenten: Iterable[str]
) -> tuple[set[tuple[str, str]], dict[tuple[str, str], float]]:
    """(Fall, Schritt) aller Aufträge in den Agenten-Streams (zugestellt oder nicht, solange
    unbestätigt) und aller zurückgestellten Aufträge mit ihrer spätesten Fälligkeit (simulierte Zeit)."""
    im_stream: set[tuple[str, str]] = set()
    for name in agenten:
        for _msg_id, fields in await redis.xrange(agent_stream(name)):
            task = _json({_s(k): _s(v) for k, v in (fields or {}).items()}.get("data"))
            if isinstance(task, dict):
                im_stream.add((str(task.get("case_id")), str(task.get("step"))))
    zurueckgestellt: dict[tuple[str, str], float] = {}
    for raw, faellig in await redis.zrange(DELAYED, 0, -1, withscores=True):
        obj = _json(raw)
        if not isinstance(obj, dict):
            continue
        task = obj["task"] if isinstance(obj.get("task"), dict) else obj
        key = (str(task.get("case_id")), str(task.get("step")))
        zurueckgestellt[key] = max(float(faellig), zurueckgestellt.get(key, float("-inf")))
    return im_stream, zurueckgestellt


async def taetige_agenten(store, redis, registry, now: float, fenster_s: float) -> set[str]:
    """Agenten, die gerade arbeiten: ein gespeichertes Ergebnis in den letzten `fenster_s` Sekunden oder ein
    frisches Lebenszeichen eines Replikats mit Status arbeitet, gedrosselt oder wiederholt. Ein Fall, der bei
    einem solchen Agenten ansteht, wartet in der Warteschlange und steht nicht still."""
    taetig = {
        r["agent"]
        for r in store.query(
            "SELECT agent FROM steps GROUP BY agent HAVING MAX(finished_real) >= ?", (now - fenster_s,)
        )
    }
    for spec in registry.agents:
        for replica in range(spec.replicas):
            hb = _json(await redis.get(hb_key(spec.name, replica)))
            if (
                isinstance(hb, dict)
                and hb.get("status") in TAETIG
                and now - float(hb.get("ts") or 0) <= fenster_s
            ):
                taetig.add(spec.name)
    return taetig


async def zugestellte_auftraege(
    redis, agenten: Iterable[str]
) -> dict[tuple[str, str], tuple[str, str, float]]:
    """(Fall, Schritt) aller zugestellten, unbestätigten Aufträge (Pending-Liste der Gruppe des Agenten) →
    (Agent, Verbraucher, Leerlauf in s seit der letzten Zustellung). Eine neue Zustellung oder Übernahme
    (XCLAIM) setzt den Leerlauf zurück."""
    zugestellt: dict[tuple[str, str], tuple[str, str, float]] = {}
    for name in agenten:
        stream = agent_stream(name)
        try:
            pending = await redis.xpending_range(stream, group_name(name), min="-", max="+", count=10000)
        except Exception:
            continue  # Gruppe (noch) nicht vorhanden
        for eintrag in pending or []:
            msg_id = _s(eintrag.get("message_id"))
            rows = await redis.xrange(stream, min=msg_id, max=msg_id)
            if not rows:
                continue
            task = _json({_s(k): _s(v) for k, v in (rows[0][1] or {}).items()}.get("data"))
            if isinstance(task, dict):
                zugestellt[(str(task.get("case_id")), str(task.get("step")))] = (
                    name,
                    str(_s(eintrag.get("consumer"))),
                    float(eintrag.get("time_since_delivered") or 0) / 1000,
                )
    return zugestellt


async def _warten_erklaert(redis, zurueckgestellt, now_sim, ueberfaellig_ab_s):
    """Funktion (Fall, Schritt) → (zurückgestellt?, überfällig?). Überfällig ist ein Auftrag, dessen
    Fälligkeit mehr als `ueberfaellig_ab_s` simulierte Sekunden zurückliegt: Die Engine hätte ihn längst
    freigeben müssen; das ist kein erklärtes Warten mehr (B47-4)."""
    jetzt = now_sim if now_sim is not None else await simzeit_untergrenze(redis)

    def pruefe(key: tuple[str, str]) -> tuple[bool, bool]:
        if key not in zurueckgestellt:
            return False, False
        return True, zurueckgestellt[key] < jetzt - ueberfaellig_ab_s

    return pruefe


# -- 1. Alle Agenten laufen --------------------------------------------------------------------
async def pruefe_agenten(store, redis, registry, stale_after_s: float, now: float | None = None) -> Pruefung:
    """Jedes Replikat jedes Agenten der Registry hat ein frisches Lebenszeichen und ist weder
    `gestoppt` (Lebenszeichen) noch `ausgefallen` (Tabelle `agent_status`, schreibt der Supervisor)."""
    now = time.time() if now is None else now
    status = {r["agent"]: r["status"] for r in store.query("SELECT agent, status FROM agent_status")}
    erwartet = frisch = stubs = 0
    befunde: list[str] = []
    for spec in registry.agents:
        for replica in range(spec.replicas):
            erwartet += 1
            name = spec.name if replica == 0 else f"{spec.name}#{replica}"
            beat = _json(await redis.get(hb_key(spec.name, replica)))
            if not isinstance(beat, dict):
                befunde.append(f"{name}: kein Lebenszeichen")
                continue
            age = now - float(beat.get("ts") or 0.0)
            if age > stale_after_s:
                befunde.append(f"{name}: Lebenszeichen {age:.1f} s alt (Grenze {stale_after_s:g} s)")
                continue
            if beat.get("status") == "gestoppt":
                befunde.append(f"{name}: Lebenszeichen meldet gestoppt")
                continue
            if replica == 0 and status.get(spec.name) == "ausgefallen":
                befunde.append(f"{name}: agent_status meldet ausgefallen")
                continue
            frisch += 1
            stubs += 1 if beat.get("stub") else 0
    return Pruefung(
        1,
        "Alle Agenten laufen",
        frisch == erwartet and erwartet > 0,
        {
            "erwartet": erwartet,
            "frisch_und_laufend": frisch,
            "nicht_in_ordnung": erwartet - frisch,
            "davon_stubs": stubs,
            "grenze_lebenszeichen_s": stale_after_s,
        },
        befunde,
    )


# -- 2. Keine Nachricht verloren ---------------------------------------------------------------
async def pruefe_verlust(
    store,
    redis,
    registry,
    frueher: dict[str, Marke] | None = None,
    schonfrist_s: float = 45.0,
    now: float | None = None,
    now_sim: float | None = None,
    ueberfaellig_ab_s: float = UEBERFAELLIG_AB_S,
) -> Pruefung:
    """Jeder Fall hat einen Zustand und steht nicht länger als `schonfrist_s` in `angelegt`; jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein
    gespeichertes Ergebnis, einen Auftrag im Stream des Agenten, einen zurückgestellten Auftrag oder
    einen Dead-Letter-Eintrag (der Auftrag ist dann sichtbar gescheitert, nicht verloren).

    Reihenfolge der Lesezugriffe: erst Zustand, dann Streams, dann Zurückgestelltes, zuletzt Ergebnisse.
    Ein Auftrag verschwindet erst aus dem Stream, nachdem sein Ergebnis gespeichert ist; so entsteht
    aus der Bewegung des Netzes kein falscher Verlust, außer in dem Augenblick, in dem ein
    zurückgestellter Auftrag wieder in den Stream wandert. Dafür gibt es `frueher`: die Kandidaten
    der vorigen Beobachtung. Verloren ist nur, wer dort mit derselben Zustandsmarke schon stand.

    Fälle ohne Zustand zählen erst nach `schonfrist_s` (die Engine holt sie nach 30 s nach).
    Ein zurückgestellter Auftrag zählt nur, solange er nicht überfällig ist (`now_sim`, sonst die
    Untergrenze der simulierten Zeit; Toleranz `ueberfaellig_ab_s`)."""
    now = time.time() if now is None else now
    faelle = store.query(
        "SELECT c.case_id, c.created_real, s.status, s.step_id, s.agent, s.updated_real FROM cases c"
        " LEFT JOIN case_state s ON s.case_id=c.case_id"
    )
    im_stream, zurueckgestellt = await offene_auftraege(redis, [a.name for a in registry.agents])
    warten = await _warten_erklaert(redis, zurueckgestellt, now_sim, ueberfaellig_ab_s)
    mit_ergebnis = {
        r["case_id"]
        for r in store.query(
            "SELECT s.case_id FROM case_state s JOIN steps t ON t.case_id=s.case_id AND t.step=s.step_id"
            " WHERE s.status='laeuft'"
        )
    }
    im_dead_letter = {(r["case_id"], r["step"]) for r in store.query("SELECT case_id, step FROM dead_letter")}

    zahlen = {
        "faelle_gesamt": len(faelle),
        "ohne_zustand": 0,
        "ohne_zustand_in_schonfrist": 0,
        "in_laeuft": 0,
        "mit_ergebnis": 0,
        "auftrag_im_stream": 0,
        "auftrag_zurueckgestellt": 0,
        "zurueckgestellt_ueberfaellig": 0,
        "in_angelegt_ueber_schonfrist": 0,
        "im_dead_letter": 0,
        "ohne_auftrag_beobachtet": 0,
        "verloren": 0,
    }
    kandidaten: dict[str, Marke] = {}
    texte: dict[str, str] = {}
    for fall in faelle:
        case_id = fall["case_id"]
        if fall["status"] is None:
            if now - float(fall["created_real"]) < schonfrist_s:
                zahlen["ohne_zustand_in_schonfrist"] += 1
                continue
            zahlen["ohne_zustand"] += 1
            kandidaten[case_id] = ("", "", 0.0)
            texte[case_id] = f"{case_id}: Fall ohne Zustand seit {now - float(fall['created_real']):.0f} s"
            continue
        if fall["status"] == "angelegt":
            # Die Engine sendet den ersten Auftrag im selben Zug; wer länger in angelegt steht, hat keinen.
            if now - float(fall["updated_real"]) >= schonfrist_s:
                zahlen["in_angelegt_ueber_schonfrist"] += 1
                kandidaten[case_id] = ("angelegt", fall["step_id"], float(fall["updated_real"]))
                texte[case_id] = (
                    f"{case_id}: steht seit {now - float(fall['updated_real']):.0f} s in angelegt ohne Auftrag"
                )
            continue
        if fall["status"] != "laeuft":
            continue
        zahlen["in_laeuft"] += 1
        key = (case_id, fall["step_id"])
        zurueck, ueberfaellig = warten(key)
        if case_id in mit_ergebnis:
            zahlen["mit_ergebnis"] += 1
        elif key in im_stream:
            zahlen["auftrag_im_stream"] += 1
        elif zurueck and not ueberfaellig:
            zahlen["auftrag_zurueckgestellt"] += 1
        elif key in im_dead_letter:
            zahlen["im_dead_letter"] += 1
        else:
            kandidaten[case_id] = (fall["status"], fall["step_id"], float(fall["updated_real"]))
            grund = (
                "nur mit überfälligem zurückgestelltem Auftrag"
                if zurueck
                else "ohne Ergebnis und ohne Auftrag"
            )
            zahlen["zurueckgestellt_ueberfaellig"] += 1 if zurueck else 0
            texte[case_id] = (
                f"{case_id}: steht seit {now - float(fall['updated_real']):.0f} s auf Schritt "
                f"{fall['step_id']} (Agent {fall['agent']}) {grund}"
            )
    zahlen["ohne_auftrag_beobachtet"] = len(kandidaten)
    verloren = [c for c, marke in kandidaten.items() if frueher is None or frueher.get(c) == marke]
    zahlen["verloren"] = len(verloren)
    return Pruefung(
        2,
        "Keine Nachricht verloren",
        not verloren,
        zahlen,
        [texte[c] for c in sorted(verloren)],
        merkmale=kandidaten,
    )


# -- 3. Kein Ergebnis doppelt ------------------------------------------------------------------
async def pruefe_dubletten(store, redis) -> Pruefung:
    """Vier Teilprüfungen. Zwei davon sind durch einen eindeutigen Schlüssel in SQLite erzwungen und
    können nur scheitern, wenn der Schlüssel fehlt; das steht in `strukturell` und im Bericht."""
    befunde: list[str] = []

    # a) doppelte Zeile je (Fall, Schritt): UNIQUE(case_id, step) in `steps`
    doppelt = store.query(
        "SELECT case_id, step, COUNT(*) AS n FROM steps GROUP BY case_id, step HAVING n > 1"
    )
    befunde += [f"{r['case_id']}: Schritt {r['step']} hat {r['n']} Ergebnisse" for r in doppelt]
    schema = store.one("SELECT sql FROM sqlite_master WHERE type='table' AND name='steps'")
    steps_unique = bool(schema and "UNIQUE(case_id, step)" in (schema["sql"] or ""))

    # b) höchstens eine offene Freigabe je Fall: eindeutiger Teilindex idx_review_offen
    offen = store.query(
        "SELECT case_id, COUNT(*) AS n FROM human_review WHERE status='offen' GROUP BY case_id HAVING n > 1"
    )
    befunde += [f"{r['case_id']}: {r['n']} offene Freigaben" for r in offen]
    index = store.one(
        "SELECT name FROM sqlite_master WHERE type='index' AND name=?", (INDEX_OFFENE_FREIGABE,)
    )

    # c) höchstens ein (Mock-)Versand je Überweisung: nicht durch einen Schlüssel erzwungen. Eine
    #    Wiederholung des Schritts hätte eine eigene Schritt-Kennung und damit eine eigene Zeile.
    versand: dict[str, list[str]] = {}
    kennungen: dict[str, set[str]] = {}
    for row in store.query("SELECT case_id, step, result FROM steps WHERE agent=?", (VERSAND_AGENT,)):
        result = _json(row["result"])
        if isinstance(result, dict) and result.get("versendet") is True:
            versand.setdefault(row["case_id"], []).append(row["step"])
            kennungen.setdefault(str(result.get("nachricht_id")), set()).add(row["case_id"])
    versand_doppelt = {c: steps for c, steps in versand.items() if len(steps) > 1}
    kennung_doppelt = {k: faelle for k, faelle in kennungen.items() if len(faelle) > 1}
    befunde += [f"{c}: {len(s)} Versandergebnisse ({', '.join(s)})" for c, s in versand_doppelt.items()]
    befunde += [f"Nachricht {k}: in {len(f)} Fällen" for k, f in kennung_doppelt.items()]

    # d) Quartalssummen zählen jeden Fall einmal: Summe gegen die Menge der gezählten Fälle und
    #    gegen eine eigene Nachrechnung aus den gespeicherten Berichten. Nicht durch SQLite erzwungen;
    #    die Menge in Redis verhindert das doppelte Zählen im Aggregator (SADD im selben Skript).
    quartale = sorted(_s(q) for q in await redis.smembers(AGGREGATOR_INDEX))
    quartal_fehler = 0
    gezaehlt_gesamt = 0
    for quartal in quartale:
        async with redis.pipeline(transaction=True) as pipe:  # Summe und Menge im selben Augenblick
            pipe.hgetall(f"abr:quartal:{quartal}")
            pipe.smembers(f"abr:quartal-faelle:{quartal}")
            roh, mitglieder = await pipe.execute()
        summen = {_s(k): _s(v) for k, v in roh.items()}
        mitglieder = sorted(_s(c) for c in mitglieder)
        gezaehlt_gesamt += len(mitglieder)
        soll = {"faelle": len(mitglieder), "zeilen": 0, "fehler_gesamt": 0}
        ohne_bericht = 0
        for case_id in mitglieder:
            row = store.one(
                "SELECT result FROM steps WHERE case_id=? AND agent=? ORDER BY id DESC LIMIT 1",
                (case_id, BERICHT_AGENT),
            )
            kennzahlen = (_json(row["result"]) or {}).get("kennzahlen") if row else None
            if not isinstance(kennzahlen, dict):
                ohne_bericht += 1
                continue
            soll["zeilen"] += int(kennzahlen.get("zeilen") or 0)
            soll["fehler_gesamt"] += int(kennzahlen.get("fehler_gesamt") or 0)
        ist = {k: int(summen.get(k) or 0) for k in soll}
        if ohne_bericht:
            quartal_fehler += 1
            befunde.append(f"Quartal {quartal}: {ohne_bericht} gezählte Fälle ohne gespeicherten Bericht")
        elif ist != soll:
            quartal_fehler += 1
            befunde.append(f"Quartal {quartal}: Summen {ist} weichen von der Nachrechnung {soll} ab")

    zahlen = {
        "schritt_ergebnisse": store.one("SELECT COUNT(*) AS n FROM steps")["n"],
        "doppelte_schritt_ergebnisse": len(doppelt),
        "offene_freigaben": store.one("SELECT COUNT(*) AS n FROM human_review WHERE status='offen'")["n"],
        "faelle_mit_mehreren_offenen_freigaben": len(offen),
        "ueberweisungen_mit_versand": len(versand),
        "ueberweisungen_mit_mehrfachem_versand": len(versand_doppelt),
        "nachricht_kennungen_in_mehreren_faellen": len(kennung_doppelt),
        "quartale": len(quartale),
        "in_quartalssummen_gezaehlte_faelle": gezaehlt_gesamt,
        "quartale_mit_abweichung": quartal_fehler,
        "strukturell": {
            "schritt_ergebnis_je_fall_und_schritt": steps_unique,
            "eine_offene_freigabe_je_fall": index is not None,
            "ein_versand_je_ueberweisung": False,
            "quartalssummen": False,
        },
    }
    return Pruefung(3, "Kein Ergebnis doppelt", not befunde, zahlen, befunde)


# -- 4. Jeder Fall läuft im Playbook weiter ------------------------------------------------------
async def pruefe_fortschritt(
    store,
    redis,
    registry,
    vorher: dict[str, Marke],
    t_ende: float,
    frueher: set[str] | None = None,
    pause_ende: float | None = None,
    now: float | None = None,
    now_sim: float | None = None,
    ueberfaellig_ab_s: float = UEBERFAELLIG_AB_S,
    stillstand_s: float = STILLSTAND_S,
    mindest_neu_beendet: int = MINDEST_NEU_BEENDET,
    warteschlange_max_s: float | None = None,
    beobachtung_ab_s: float | None = None,
    je_typ: bool = True,
) -> Pruefung:
    """Jeder offene Fall bewegt sich oder wartet erklärt; nach den Störungen enden neue Fälle regulär.

    Stehend ist ein Fall
    - von vor dem Ende der Störungen (`vorher`: Zustandsmarken in diesem Augenblick), der damals offen war
      und jetzt keinen Zustand hat, in `angelegt` steht oder mit unveränderter Marke in `laeuft` steht;
    - jeder Fall, alt oder nach den Störungen angelegt (B47-6), der in `angelegt` oder `laeuft` seit
      `stillstand_s` echten Sekunden unverändert steht.
    Ausgenommen ist ein Fall in `laeuft`, dessen Auftrag zurückgestellt ist und nicht überfällig
    (Fälligkeit nicht mehr als `ueberfaellig_ab_s` simulierte Sekunden vor `now_sim`, B47-4).
    Ein unveränderter Fall in `laeuft`, dessen Auftrag im Stream liegt und noch niemandem zugestellt ist und
    dessen Agent gerade tätig ist (`taetige_agenten`), steht in der Warteschlange (Drosselung, Rückstau) und
    gilt erst nach `warteschlange_max_s` (Standard: fünf Stillstandszeiten) als stehend. Ein zugestellter,
    unbestätigter Auftrag gilt nur als in Arbeit, wenn er bei einem Verbraucher dieses Agenten liegt und seit
    weniger als `stillstand_s` zugestellt ist; sonst hängt die Zustellung (B47-11).
    Die Prüfung besteht erst, wenn seit dem Ende der Störungen (bzw. der Einspeisepause) `beobachtung_ab_s`
    (Standard `stillstand_s`) vergangen sind: Vorher kann kein neuer Fall als stehend gelten (B47-10).
    `je_typ`: Jeder Falltyp mit neuen Fällen braucht mindestens einen, der regulär beendet ist oder erklärt auf
    simulierte Zeit wartet (Überweisungen warten simulierte Tage auf den Befund).
    `frueher`: stehende Fälle der vorigen Beobachtung; ist sie gegeben, zählt nur, wer in beiden steht.
    Dazu müssen mindestens `mindest_neu_beendet` nach den Störungen angelegte Fälle regulär beendet sein.
    `pause_ende`: Ende einer Einspeisepause des Orchestrators, die über das Ende der Störungen hinaus
    wirkte. Während der Pause entstehen keine Fälle; dann zählen nur Fälle, die nach dem Ende der Pause
    angelegt und regulär beendet wurden."""
    now = time.time() if now is None else now
    faelle = store.query(
        "SELECT c.case_id, c.type, c.created_real, s.status, s.step_id, s.agent, s.updated_real FROM cases c"
        " LEFT JOIN case_state s ON s.case_id=c.case_id"
    )
    agenten = [a.name for a in registry.agents]
    im_stream, zurueckgestellt = await offene_auftraege(redis, agenten)
    zugestellt = await zugestellte_auftraege(redis, agenten)
    verbraucher = {f"{a.name}-{r}" for a in registry.agents for r in range(a.replicas)}
    warten = await _warten_erklaert(redis, zurueckgestellt, now_sim, ueberfaellig_ab_s)
    beobachtung_ab_s = stillstand_s if beobachtung_ab_s is None else beobachtung_ab_s
    if warteschlange_max_s is None:
        warteschlange_max_s = WARTESCHLANGE_FAKTOR * stillstand_s
    taetig = await taetige_agenten(store, redis, registry, now, stillstand_s)
    zahlen: dict[str, Any] = {
        "faelle_vor_ende_der_stoerungen": 0,
        "davon_bei_ende_offen": 0,
        "seitdem_bewegt": 0,
        "wartet_auf_simulierte_zeit": 0,
        "in_warteschlange_eines_taetigen_agenten": 0,
        "in_arbeit_zugestellt": 0,
        "zustellung_haengt": 0,
        "zurueckgestellt_ueberfaellig": 0,
        "neue_faelle_nach_den_stoerungen": 0,
        "davon_offen": 0,
        "davon_regulaer_beendet": 0,
        "stehend_beobachtet": 0,
        "stehend": 0,
        "davon_neue_faelle": 0,
        "mindestens_regulaer_beendet": mindest_neu_beendet,
        "stillstand_ab_s": stillstand_s,
        "warteschlange_hoechstens_s": warteschlange_max_s,
        "beobachtet_seit_ende_s": 0.0,
        "beobachtung_mindestens_s": beobachtung_ab_s,
    }
    nach_pause = pause_ende is not None and pause_ende > t_ende
    if nach_pause:
        zahlen["einspeisepause_bis"] = round(pause_ende, 1)
        zahlen["neue_faelle_nach_ende_der_pause"] = 0
        zahlen["davon_regulaer_beendet_nach_ende_der_pause"] = 0
    basis = pause_ende if nach_pause else t_ende
    zahlen["beobachtet_seit_ende_s"] = round(max(0.0, now - basis), 1)
    alle_typen: set[str] = set()
    typ_neu: dict[str, int] = {}
    typ_erreicht: dict[str, int] = {}  # regulär beendet oder erklärt auf simulierte Zeit wartend
    stehend: dict[str, str] = {}
    neu_ids: set[str] = set()
    for fall in faelle:
        case_id = fall["case_id"]
        marke: Marke = (fall["status"] or "", fall["step_id"] or "", float(fall["updated_real"] or 0.0))
        neu = float(fall["created_real"]) >= t_ende
        offen = marke[0] in ("angelegt", "laeuft")
        typ = str(fall["type"])
        alle_typen.add(typ)
        zaehlt_je_typ = float(fall["created_real"]) >= basis
        if zaehlt_je_typ:
            typ_neu[typ] = typ_neu.get(typ, 0) + 1
            if marke[0] in REGULAERES_ENDE:
                typ_erreicht[typ] = typ_erreicht.get(typ, 0) + 1
        if neu:
            neu_ids.add(case_id)
            zahlen["neue_faelle_nach_den_stoerungen"] += 1
            zahlen["davon_regulaer_beendet"] += 1 if marke[0] in REGULAERES_ENDE else 0
            zahlen["davon_offen"] += 1 if offen or marke[0] == "" else 0
            if nach_pause and float(fall["created_real"]) >= pause_ende:
                zahlen["neue_faelle_nach_ende_der_pause"] += 1
                zahlen["davon_regulaer_beendet_nach_ende_der_pause"] += (
                    1 if marke[0] in REGULAERES_ENDE else 0
                )
            alt: Marke | None = None
        else:
            zahlen["faelle_vor_ende_der_stoerungen"] += 1
            alt = vorher.get(case_id, ("", "", 0.0))
            if alt[0] not in ("", "angelegt", "laeuft"):
                continue  # lag schon am Ende der Störungen bei einem Menschen oder war beendet
            zahlen["davon_bei_ende_offen"] += 1
            if marke[0] == "":
                stehend[case_id] = f"{case_id}: hat nach der Beruhigungszeit keinen Zustand"
                continue
        if not offen:
            if not neu:
                zahlen["seitdem_bewegt"] += 1
            continue
        unveraendert = (alt is not None and marke == alt) or now - marke[2] >= stillstand_s
        if marke[0] == "angelegt" and (alt is not None or unveraendert):
            # Wer nach dem Ende der Störungen in angelegt steht, hat keinen Auftrag (B47-5).
            stehend[case_id] = f"{case_id}: steht in angelegt seit {now - marke[2]:.0f} s"
            continue
        zurueck, ueberfaellig = warten((case_id, marke[1]))
        if zurueck and not ueberfaellig:
            zahlen["wartet_auf_simulierte_zeit"] += 1
            if zaehlt_je_typ:
                typ_erreicht[typ] = typ_erreicht.get(typ, 0) + 1
            continue
        if not unveraendert:
            if not neu:
                zahlen["seitdem_bewegt"] += 1
            continue
        key = (case_id, marke[1])
        zustellung = zugestellt.get(key)
        if zustellung is not None:
            _agent, wer, leerlauf = zustellung
            if wer in verbraucher and wer.startswith(f"{_agent}-") and leerlauf < stillstand_s:
                zahlen["in_arbeit_zugestellt"] += 1
                continue
        elif key in im_stream and fall["agent"] in taetig and now - marke[2] < warteschlange_max_s:
            zahlen["in_warteschlange_eines_taetigen_agenten"] += 1
            continue
        zahlen["zurueckgestellt_ueberfaellig"] += 1 if zurueck else 0
        zusatz = ", zurückgestellter Auftrag überfällig" if zurueck else ""
        if zustellung is not None:
            zahlen["zustellung_haengt"] += 1
            zusatz += f", zugestellt an {zustellung[1]} vor {zustellung[2]:.0f} s und nicht bestätigt"
        stehend[case_id] = (
            f"{case_id}: ohne Fortschritt in laeuft auf Schritt {marke[1]} (Agent {fall['agent']}) "
            f"seit {now - marke[2]:.0f} s{zusatz}" + (" [nach den Störungen angelegt]" if neu else "")
        )
    zahlen["stehend_beobachtet"] = len(stehend)
    bestaetigt = sorted(c for c in stehend if frueher is None or c in frueher)
    zahlen["stehend"] = len(bestaetigt)
    zahlen["davon_neue_faelle"] = sum(1 for c in bestaetigt if c in neu_ids)
    befunde = [stehend[c] for c in bestaetigt]
    if now - basis < beobachtung_ab_s:
        befunde.append(
            f"Seit dem Ende der {'Einspeisepause' if nach_pause else 'Störungen'} erst {now - basis:.0f} s "
            f"beobachtet (mindestens {beobachtung_ab_s:.0f} s, sonst kann kein neuer Fall als stehend gelten)"
        )
    zahlen["neue_faelle_je_typ"] = dict(sorted(typ_neu.items()))
    zahlen["davon_beendet_oder_wartend_je_typ"] = {t: typ_erreicht.get(t, 0) for t in sorted(typ_neu)}
    zahlen["typen_ohne_neuen_fall"] = sorted(alle_typen - set(typ_neu))
    if je_typ:
        for t in sorted(typ_neu):
            if typ_erreicht.get(t, 0) == 0:
                befunde.append(
                    f"Falltyp {t}: {typ_neu[t]} neue Fälle, keiner regulär beendet oder erklärt wartend"
                )
    if nach_pause:
        if zahlen["davon_regulaer_beendet_nach_ende_der_pause"] < mindest_neu_beendet:
            befunde.append(
                f"Nach dem Ende der Einspeisepause des Orchestrators wurden "
                f"{zahlen['davon_regulaer_beendet_nach_ende_der_pause']} neu angelegte Fälle regulär beendet "
                f"(mindestens {mindest_neu_beendet})"
            )
    elif zahlen["davon_regulaer_beendet"] < mindest_neu_beendet:
        befunde.append(
            f"Nach den Störungen wurden {zahlen['davon_regulaer_beendet']} neu angelegte Fälle regulär beendet "
            f"(mindestens {mindest_neu_beendet})"
        )
    return Pruefung(
        4,
        "Jeder Fall läuft im Playbook weiter",
        not befunde,
        zahlen,
        befunde,
        merkmale={c: ("", "", 0.0) for c in stehend},
    )
