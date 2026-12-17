"""Akten: ein Fall mit Soll und Ergebnissen, so wie die Kennzahl-Funktionen ihn lesen.

Eine Akte ist ein einfaches dict:
    case_id, type, playbook, status, step_id, payload,
    soll, marker                      (aus dem Gold; nur die Eval und der eval-runner lesen es)
    results   {agent: data}           (je Agent das jüngste Ergebnis)
    outcomes  {agent: outcome}
    schritte  [{step, agent, outcome, result, duration_ms}]   (nach Schritt-Kennung sortiert)
    latenz_s                          (echte Sekunden, None = nicht bestimmt)

Dieses Modul liest nur den Speicher (`Store`) und das schon geladene Gold. Es wird auch vom Agenten
`eval-runner` benutzt und importiert deshalb nichts, was nur die Eval braucht.
"""

from __future__ import annotations

from typing import Any

# Zustände, in denen ein Fall ohne äußeren Anstoß nicht weiterläuft. Für die Eval sind das die Endzustände.
ENDZUSTAENDE = (
    "abgeschlossen",
    "abgebrochen",
    "wartet_auf_freigabe",
    "wartet_auf_rueckfrage",
    "eskaliert",
    "ohne_playbook",
)


def _schritt_schluessel(step: str) -> tuple[int, str]:
    kopf, _, rest = str(step).partition(":")
    return (int(kopf) if kopf.isdigit() else 10**6, rest)


def baue_akte(
    case: dict[str, Any],
    state: dict[str, Any] | None,
    steps: list[dict[str, Any]],
    gold: dict[str, Any] | None,
    latenz_s: float | None = None,
) -> dict[str, Any]:
    """Setzt eine Akte aus Fall, Zustand, Schritt-Zeilen (in Speicherreihenfolge) und Gold-Zeile zusammen."""
    results: dict[str, Any] = {}
    outcomes: dict[str, str] = {}
    for row in steps:  # Speicherreihenfolge: das jüngste Ergebnis je Agent gewinnt
        results[row["agent"]] = row["result"]
        outcomes[row["agent"]] = row["outcome"]
    schritte = [
        {
            "step": row["step"],
            "agent": row["agent"],
            "outcome": row["outcome"],
            "result": row["result"],
            "duration_ms": row.get("duration_ms", 0),
        }
        for row in sorted(steps, key=lambda r: _schritt_schluessel(r["step"]))
    ]
    return {
        "case_id": case["case_id"],
        "type": case["type"],
        "payload": case.get("payload") or {},
        "playbook": (state or {}).get("playbook", ""),
        "status": (state or {}).get("status"),
        "step_id": (state or {}).get("step_id", ""),
        "soll": (gold or {}).get("soll"),
        "marker": list((gold or {}).get("marker") or []),
        "hat_gold": gold is not None,
        "results": results,
        "outcomes": outcomes,
        "schritte": schritte,
        "latenz_s": latenz_s,
    }


def lade_akten(
    store,
    gold: dict[str, dict[str, Any]],
    case_ids: list[str],
    ende_real: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Akten der genannten Fälle aus dem Speicher. `ende_real` (Fall → echte Zeit des Endes) ergibt die
    Latenz ab `cases.created_real`; ohne Angabe bleibt sie None."""
    akten = []
    for case_id in case_ids:
        case = store.get_case(case_id)
        if case is None:
            continue
        ende = (ende_real or {}).get(case_id)
        latenz = max(0.0, ende - float(case["created_real"])) if ende is not None else None
        akten.append(
            baue_akte(
                case, store.get_case_state(case_id), store.get_steps(case_id), gold.get(case_id), latenz
            )
        )
    return akten


def zuletzt_beendete(store, limit: int) -> list[str]:
    """Die zuletzt in einen Endzustand gelangten Fälle, neueste zuerst."""
    marken = ",".join("?" for _ in ENDZUSTAENDE)
    rows = store.query(
        f"SELECT case_id FROM case_state WHERE status IN ({marken}) ORDER BY updated_real DESC LIMIT ?",  # noqa: S608
        (*ENDZUSTAENDE, int(limit)),
    )
    return [row["case_id"] for row in rows]
