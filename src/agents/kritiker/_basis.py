"""Gemeinsame Grundlage der sechs Kritiker (vom Lead, Vertrag Phase 4, Abschnitt 2).

Ein Kritiker ist nie Autor des Geprüften. Er sieht
- die **Quelle**: den Fall, Textfelder nur in der geschwärzten Fassung des `ds-pii-scanner`, und
- das **Ergebnis** der Fachagenten ohne deren eigene Begründung (`AUTOR_FELDER` werden entfernt,
  die Notiz eines Schritts wird gar nicht erst geladen).

Das Modell schlägt Befunde vor, der Code entscheidet: Ein Befund zählt nur, wenn sein `beleg` wörtlich
in der Quelle oder im geprüften Ergebnis steht (`beleg_vorhanden`). Alles andere steht unter `verworfen`.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.core.messages import StepResult

SCANNER = "ds-pii-scanner"
# Felder, in denen ein Fachagent sein eigenes Vorgehen erklärt. Der Kritiker urteilt ohne sie.
AUTOR_FELDER = ("begruendung", "hinweis", "geprueft")


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Befund(_Streng):
    art: str  # Kennung in Kleinbuchstaben, z. B. "falsche_fachrichtung", "aussage_ohne_beleg"
    schritt: str  # Agent, dessen Ergebnis beanstandet wird
    feld: str  # Feld im Ergebnis dieses Agenten
    detail: str  # ein Satz, ohne Klarnamen und ohne Wiedergabe des Freitexts
    beleg: str  # wörtliche Stelle aus Quelle oder Ergebnis, an der der Befund hängt


class Verworfen(_Streng):
    wert: str
    grund: str


class KritikerErgebnis(_Streng):
    """Ergebnis jedes Kritikers. `urteil == "ablehnung"` genau dann, wenn `befunde` nicht leer ist."""

    urteil: Literal["ok", "ablehnung"]
    befunde: list[Befund]
    geprueft: list[str]  # Agenten, deren Ergebnis tatsächlich geprüft wurde
    nicht_pruefbar: list[str]  # Agenten, deren Ergebnis fehlte oder nicht lesbar war
    injection_verdacht: bool
    verworfen: list[Verworfen]  # Vorschläge des Modells, die der Code nicht bestätigen konnte


def _ohne_autor(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _ohne_autor(v) for k, v in value.items() if k not in AUTOR_FELDER}
    if isinstance(value, list):
        return [_ohne_autor(v) for v in value]
    return value


def sicht(results: dict[str, dict], agenten: tuple[str, ...] | list[str]) -> dict[str, dict]:
    """Ergebnisse der genannten Agenten ohne die Begründung des Autors. Fehlende Agenten fehlen auch hier."""
    return {name: _ohne_autor(copy.deepcopy(results[name])) for name in agenten if name in results}


def quelle(case: dict[str, Any], results: dict[str, dict]) -> dict[str, Any] | None:
    """Der Fallinhalt, wie ein Kritiker ihn lesen darf: Textfelder in der geschwärzten Fassung des
    Scanners. Ohne Ergebnis des Scanners gibt es keine Quelle (None): Der Kritiker liefert dann
    `fail` und nennt den Grund, statt ungeschwärzten Text an ein Modell zu geben."""
    scan = results.get(SCANNER)
    if not isinstance(scan, dict) or "freitext_geschwaerzt" not in scan:
        return None
    payload = copy.deepcopy(case.get("payload") or {})
    if "freitext" in payload:
        payload["freitext"] = scan["freitext_geschwaerzt"]
    for feld, text in (scan.get("felder_geschwaerzt") or {}).items():
        if feld in payload:
            payload[feld] = text
    return payload


def als_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def beleg_vorhanden(beleg: str, *texte: Any) -> bool:
    """Steht der Beleg wörtlich (bis auf Leerraum am Rand) in einem der Texte?"""
    kern = (beleg or "").strip()
    return len(kern) >= 3 and any(kern in als_text(text) for text in texte)


def ergebnis(
    befunde: list[Befund],
    geprueft: list[str],
    *,
    nicht_pruefbar: list[str] | None = None,
    injection_verdacht: bool = False,
    verworfen: list[Verworfen] | None = None,
) -> StepResult:
    """Baut das StepResult: Ablehnung (`reject`) bei mindestens einem Befund, `fail`, wenn nichts
    geprüft werden konnte, sonst `ok`. Die Notiz nennt nur Befundarten, nie Fallinhalt."""
    fehlend = list(nicht_pruefbar or [])
    data = KritikerErgebnis(
        urteil="ablehnung" if befunde else "ok",
        befunde=befunde,
        geprueft=geprueft,
        nicht_pruefbar=fehlend,
        injection_verdacht=injection_verdacht,
        verworfen=list(verworfen or []),
    ).model_dump(mode="json")
    if befunde:
        arten = sorted({b.art for b in befunde})
        return StepResult(outcome="reject", data=data, note=("Befunde: " + ", ".join(arten))[:300])
    if not geprueft:
        return StepResult(outcome="fail", data=data, note="nichts prüfbar: " + ", ".join(fehlend)[:250])
    return StepResult(outcome="ok", data=data, note="")
