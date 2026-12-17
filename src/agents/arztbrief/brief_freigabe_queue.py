"""brief-freigabe-queue: stellt den Brief mit allen offenen Punkten zur Freigabe (T44). Regelbasiert.

Der Agent gibt nichts frei. Er fasst zusammen, was die Schritte davor gemeldet haben, damit ein Mensch
die offenen Punkte auf einen Blick sieht. Den Eintrag in der Freigabe-Queue und das Warten auf die
Entscheidung übernimmt die Engine über `human_review: true` im Playbook: ohne Freigabe kein Abschluss.

Die Zusammenfassung enthält keine personenbezogenen Daten. Sie wird nur aus Zahlen, Codes und Arten
gebaut (Anzahl Abschnitte, ICD-Codes, Arten der Hinweise), nie aus Freitext des Falls oder aus frei
formulierten Feldern früherer Schritte. Kennungen werden vor der Übernahme gegen ein festes Muster geprüft.

Fehlende oder Stub-Ergebnisse früherer Schritte sind kein Fehler: Sie stehen als „kein Ergebnis“ in der
Zusammenfassung und bleiben damit für den Menschen sichtbar.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief._hilfen_b21 import feld
from src.core.agent import Agent
from src.core.messages import StepResult, Task

OHNE = "kein Ergebnis"
_ART = re.compile(r"[a-z][a-z0-9_]{0,39}")
_CODE = re.compile(r"[A-Z][A-Z0-9.]{1,9}")
_KENNUNG = re.compile(r"DIK-\d{1,9}")


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    freigabe_angefordert: bool
    zusammenfassung: str


def _arten(eintraege: Any) -> list[str]:
    """Arten aus einer Liste von {art, ...}; nur Werte in der Form eines Bezeichners."""
    arten = {
        e["art"]
        for e in eintraege or []
        if isinstance(e, dict) and isinstance(e.get("art"), str) and _ART.fullmatch(e["art"])
    }
    return sorted(arten)


def _codes(werte: Any) -> list[str]:
    return sorted({w for w in werte or [] if isinstance(w, str) and _CODE.fullmatch(w)})


def _liste(werte: list[str]) -> str:
    return ", ".join(werte) if werte else "keine"


def zusammenfassung(payload: dict[str, Any], results: dict[str, Any]) -> str:
    kopf = payload.get("kopfdaten") if isinstance(payload.get("kopfdaten"), dict) else {}
    kennung = kopf.get("diktat_kennung")
    fach = kopf.get("fachrichtung_code")
    zeilen = [
        "Arztbrief-Entwurf zur Freigabe durch einen Menschen. Agenten haben geordnet und geprüft, nicht entschieden.",
        f"Diktat: {kennung if isinstance(kennung, str) and _KENNUNG.fullmatch(kennung) else 'ohne Kennung'}"
        f" · Fachrichtung: {fach if isinstance(fach, str) and _CODE.fullmatch(fach) else 'nicht angegeben'}",
    ]

    abschnitte = feld(results, "brief-diktat-struktur", "abschnitte", list)
    if abschnitte is None:
        zeilen.append(f"Gliederung: {OHNE}")
    else:
        namen = [a["name"] for a in abschnitte if isinstance(a, dict) and isinstance(a.get("name"), str)]
        zeilen.append(
            f"Gliederung: {len(abschnitte)} Abschnitte ({_liste([n for n in namen if _ART.fullmatch(n)])})"
        )

    codes = feld(results, "brief-icd-vorschlag", "icd_codes", list)
    if codes is None:
        zeilen.append(f"ICD-Vorschläge: {OHNE}")
    else:
        verworfen = feld(results, "brief-icd-vorschlag", "verworfen", list) or []
        zeilen.append(
            f"ICD-Vorschläge (zu bestätigen): {_liste(_codes(codes))} · verworfen: {len(verworfen)}"
        )

    medikation = feld(results, "brief-medikation-abgleich", "medikation", list)
    if medikation is None:
        zeilen.append(f"Medikation: {OHNE}")
    else:
        unstimmig = _arten(feld(results, "brief-medikation-abgleich", "unstimmigkeiten", list))
        zeilen.append(f"Medikation: {len(medikation)} Angaben · Unstimmigkeiten: {_liste(unstimmig)}")

    entwurf = feld(results, "brief-entwurf", "entwurf", str)
    if entwurf is None:
        zeilen.append(f"Entwurf: {OHNE}")
    else:
        belege = feld(results, "brief-entwurf", "belege", list) or []
        zeilen.append(f"Entwurf: {len(entwurf)} Zeichen · belegte Aussagen: {len(belege)}")

    plausibel = feld(results, "brief-plausi", "plausibel", bool)
    if plausibel is None:
        zeilen.append(f"Plausibilität: {OHNE}")
    else:
        hinweise = _arten(feld(results, "brief-plausi", "hinweise", list))
        zeilen.append(
            f"Plausibilität: {'plausibel' if plausibel else 'NICHT plausibel'} · Hinweise: {_liste(hinweise)}"
        )

    policy = feld(results, "ds-policy-pruefer", "ok", bool)
    if policy is None:
        zeilen.append(f"Datenschutzprüfung: {OHNE}")
    else:
        zeilen.append(f"Datenschutzprüfung: {'in Ordnung' if policy else 'NICHT in Ordnung'}")

    verdacht = sorted(
        agent
        for agent, daten in results.items()
        if isinstance(daten, dict) and daten.get("injection_verdacht") is True
    )
    zeilen.append(
        f"Verdacht auf Anweisung im Diktat: {'ja (' + ', '.join(verdacht) + ')' if verdacht else 'nein'}"
    )
    stubs = sorted(
        agent for agent, daten in results.items() if isinstance(daten, dict) and daten.get("stub") is True
    )
    if stubs:
        zeilen.append(f"Platzhalter-Schritte ohne Fachergebnis: {', '.join(stubs)}")
    return "\n".join(zeilen)


class BriefFreigabeQueue(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        text = zusammenfassung(case["payload"], self.results(task))
        return StepResult(
            data={"freigabe_angefordert": True, "zusammenfassung": text},
            note="zur Freigabe gestellt",
        )


AGENT = BriefFreigabeQueue
