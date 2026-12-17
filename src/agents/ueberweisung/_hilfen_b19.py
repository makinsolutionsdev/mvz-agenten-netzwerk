"""Gemeinsame Hilfen der drei Agenten von B19 (Versand-Mock, Befundrücklauf, Fristenwächter).

Alles hier ist reiner Code ohne Modell und ohne Netzwerk:
- Ergebnisse der Vorstufen werden nie ungeprüft übernommen. Fachrichtung und Standort gelten nur,
  wenn das Lookup-Tool sie zeichengenau kennt. Vorstufen können Stubs sein (dann fehlen die Felder).
- Der Befundrücklauf ist simuliert: In diesem Beispielsystem gibt es keine Gegenstelle. Ob und nach
  wie vielen Tagen ein Befund zurückkommt, folgt deterministisch aus der Fallkennung
  (`ruecklauf_plan`). Die Anteile sind eine Setzung des Beispielsystems, keine Messung.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Literal

from src.knowledge.tools import fachrichtung_suchen, standort_suchen, ueberweisungsregel

TAG_S = 86400.0
MATCHER = "ueb-facharzt-matcher"
PARSER = "ueb-parser"
VERSAND = "ueb-versand-kim-mock"
VOLLST = "ueb-vollstaendigkeit"
# Feldnamen der Überweisung (Vertrag Phase 3, Abschnitt 3.2). Nur diese Namen dürfen in Belegen stehen.
FELDNAMEN = ("zuweiser", "diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit")

# Setzung für den simulierten Rücklauf (je 100 Fälle): 75 kommen, 10 Irrläufer, 15 nie.
ANTEIL_KOMMT = 75
ANTEIL_IRRLAEUFER = 10
RUECKLAUF_TAGE_MAX = 10  # ein Befund kommt nach 1 bis 10 simulierten Tagen
# Technische Obergrenze des Wartens in simulierten Tagen. Keine fachliche Frist: Die steht im
# Playbook (timeout) und in der Wissensbasis (ueberweisungsregel). Sie verhindert nur, dass ein
# Auftrag ohne Frist im Playbook ewig zurückgestellt bleibt.
MAX_WARTETAGE = 60


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def bestaetigte_fachrichtung(results: dict[str, Any]) -> str | None:
    """Fachrichtungscode aus dem Ergebnis des Matchers, nur wenn `fachrichtung_suchen` ihn
    zeichengenau als Code kennt. Stub, fehlendes Feld, unbekannter Code → None."""
    code = _dict(results.get(MATCHER)).get("fachrichtung_code")
    if not isinstance(code, str) or not code:
        return None
    treffer = fachrichtung_suchen(code)
    if treffer.get("gefunden") is True and treffer.get("code") == code:
        return code
    return None


def bestaetigter_standort(results: dict[str, Any], fachrichtung_code: str | None) -> str | None:
    """Standortcode aus dem Ergebnis des Matchers, nur wenn er in der Trefferliste von
    `standort_suchen` zur bestätigten Fachrichtung steht."""
    code = _dict(results.get(MATCHER)).get("standort_code")
    if fachrichtung_code is None or not isinstance(code, str) or not code:
        return None
    treffer = standort_suchen(fachrichtung_code).get("treffer") or []
    return code if any(_dict(zeile).get("code") == code for zeile in treffer) else None


def regel(fachrichtung_code: str | None) -> dict[str, Any] | None:
    """Überweisungsregel der Fachrichtung oder None („nicht gefunden“ ist ein gültiges Ergebnis)."""
    if fachrichtung_code is None:
        return None
    treffer = ueberweisungsregel(fachrichtung_code)
    return treffer if treffer.get("gefunden") is True else None


def tatsaechlich_versendet(versand: Any) -> bool:
    """True nur für ein Versand-Ergebnis mit `versendet: true` und einer Kennung der Mock-Nachricht."""
    versand = _dict(versand)
    nachricht = versand.get("nachricht_id")
    return versand.get("versendet") is True and isinstance(nachricht, str) and bool(nachricht)


def versand_zeit(store: Any, case_id: str) -> float | None:
    """Simulierter Zeitpunkt, zu dem der Versand-Schritt dieses Falls gespeichert wurde. Ein gescheiterter
    Versand (`versendet: false`) ist kein Beginn einer Wartezeit (B26-2)."""
    zeiten = [
        row["finished_sim"]
        for row in store.get_steps(case_id)
        if row["agent"] == VERSAND and _dict(row["result"]).get("versendet") is True
    ]
    return float(zeiten[-1]) if zeiten and zeiten[-1] is not None else None


def nachricht_id(case_id: str, step: str) -> str:
    """Kennung der Mock-Nachricht. Folgt nur aus Fall und Schritt: Eine Wiederholung desselben
    Schritts erzeugt dieselbe Kennung, es entsteht keine zweite Nachricht."""
    return "KIM-MOCK-" + hashlib.sha256(f"kim-mock:{case_id}:{step}".encode()).hexdigest()[:16]


@dataclass(frozen=True)
class RuecklaufPlan:
    art: Literal["kommt", "irrlaeufer", "nie"]
    tage: int | None  # simulierte Tage bis zum Eingang; None = es kommt nichts


def ruecklauf_plan(case_id: str) -> RuecklaufPlan:
    """Simulierter Rücklauf, deterministisch aus der Fallkennung (kein Zufall, kein Zustand)."""
    zahl = int(hashlib.sha256(f"ruecklauf:{case_id}".encode()).hexdigest(), 16)
    los = zahl % 100
    tage = 1 + (zahl // 100) % RUECKLAUF_TAGE_MAX
    if los < ANTEIL_KOMMT:
        return RuecklaufPlan("kommt", tage)
    if los < ANTEIL_KOMMT + ANTEIL_IRRLAEUFER:
        return RuecklaufPlan("irrlaeufer", tage)
    return RuecklaufPlan("nie", None)
