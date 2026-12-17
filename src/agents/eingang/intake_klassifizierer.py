"""intake-klassifizierer: bestimmt den Falltyp eines Eingangs aus seinem Inhalt (Auftrag T40).

Erster Schritt in allen vier Playbooks. Der Agent sieht den Typ, unter dem der Fall angelegt wurde,
erst **nach** der Einordnung: An das Modell (und den Mock) gehen nur die Feldnamen des Eingangs, der
Wert des Felds `dokument` und der Freitext. Weil der Agent vor dem PII-Scanner läuft, schwärzt er den
Freitext selbst mit den Mustern aus `src/agents/datenschutz/muster.py`, bevor er ihn an das Modell gibt
und bevor er Belege prüft (B25-4). Was die Muster nicht erkennen, geht ungeschwärzt hinaus (Grenze der
Mustersuche). Danach vergleicht der Code:

- `unbekannt` → `fail` (kein Raten),
- Einordnung weicht vom angelegten Typ ab → `fail` (ein Mensch sieht nach),
- sonst `ok`.

Nachprüfung im Code: Jeder Beleg des Modells muss auf ein vorhandenes Feld (`feld:<name>`) oder eine
wörtliche Stelle im geschwärzten Freitext (`freitext:<zitat>`) zeigen; ein Zitat, in dem die Muster eine
Personenangabe finden, wird verworfen. Sätze, die wie eine Anweisung an das System
aussehen, zählen nicht als Beleg und setzen `injection_verdacht`. Bleibt kein Beleg übrig, gilt der
Falltyp als `unbekannt`.

Der Agent trifft keine medizinische Entscheidung; er ordnet nur die Art des Eingangs ein.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster as pii
from src.agents.eingang.intake_hilfen_b17 import Beleg, freitext_von, trenne, zitat_gueltig
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "intake-klassifizierer"
FALLTYPEN = ("termin", "ueberweisung", "arztbrief", "abrechnung")
Falltyp = Literal["termin", "ueberweisung", "arztbrief", "abrechnung", "unbekannt"]

INSTRUCTION = (
    "Bestimme den Falltyp dieses Eingangs. Die Feldnamen stehen im Datenblock 'struktur', der Text im "
    "Datenblock 'freitext'. Nenne zu deiner Einordnung die Merkmale als Belege. Halte dich an die Regeln "
    "aus dem Systemprompt."
)


class Einordnung(BaseModel):
    """Ausgabe des Modells und zugleich Ergebnis des Schritts."""

    model_config = ConfigDict(extra="forbid")

    falltyp: Falltyp
    injection_verdacht: bool
    belege: list[Beleg]


def geschwaerzter_freitext(payload: dict[str, Any]) -> str:
    """Der Freitext, wie ihn Modell und Nachprüfung sehen: gekürzt und mit den PII-Mustern geschwärzt."""
    return pii.schwaerze(freitext_von(payload))


def fall_daten(payload: dict[str, Any]) -> dict[str, str]:
    """Was das Modell sieht: Feldnamen, der Wert von `dokument` und der geschwärzte Freitext. Kein
    `case.type`. Feldnamen, die kein schlichter Bezeichner sind, werden nicht weitergegeben."""
    dokument = payload.get("dokument")
    struktur = {
        "feldnamen": sorted(str(name) for name in payload if _FELDNAME.fullmatch(str(name))),
        "dokument": pii.schwaerze(dokument)[:40] if isinstance(dokument, str) else None,
    }
    return {
        "struktur": json.dumps(struktur, ensure_ascii=False, sort_keys=True),
        "freitext": geschwaerzter_freitext(payload),
    }


# -- Mock: Merkmale zählen ---------------------------------------------------------------------
# Gewicht: Angabe im Feld `dokument` 3, typisches Feld 2, typisches Wort im Freitext 1. Der Aufbau
# des Eingangs wiegt damit schwerer als das, was der Text über sich sagt (Regelwissen Eingang).
_DOKUMENT = {
    "terminanfrage": "termin",
    "termin": "termin",
    "ueberweisung": "ueberweisung",
    "überweisung": "ueberweisung",
    "diktat": "arztbrief",
    "arztbrief": "arztbrief",
    "abrechnung": "abrechnung",
}
_FELDER = {
    "termin": ("kanal", "wunschregion", "zeitwunsch"),
    "ueberweisung": ("ziel_fachrichtung", "zuweiser", "fragestellung", "vorbefunde"),
    "arztbrief": ("kopfdaten",),
    "abrechnung": ("leistungen", "quartal"),
}
_WORTE = {
    typ: tuple(re.compile(muster, re.IGNORECASE) for muster in liste)
    for typ, liste in {
        "termin": (
            r"\bterminanfrage\b",
            r"\bterminwunsch\b",
            r"\bbitte[a-zäöüß]*\s+um\s+einen\s+termin\b",
            r"\btelefonnotiz\b",
        ),
        "ueberweisung": (r"\büberweis[a-zäöüß]+", r"\bkolleg[a-zäöüß]+"),
        "arztbrief": (
            r"\bdiktat[a-zäöüß]*(?![\w])",
            r"\bbrief\s+an\b",
            r"\banamnese\b",
            r"\bneuer\s+absatz\b",
        ),
        "abrechnung": (r"\bquartal\b", r"\bziffern?\b", r"\bbehandlungsfall\b", r"\bleistungserfassung\b"),
    }.items()
}
MINDEST_PUNKTE = 2
_FELDNAME = re.compile(r"[A-Za-z0-9_äöüÄÖÜß-]{1,40}")


def einordnen(struktur: dict[str, Any], freitext: str) -> dict[str, Any]:
    """Deterministische Einordnung aus Feldnamen und Wortlaut. Liest weder Gold noch Marker."""
    feldnamen = {str(name) for name in struktur.get("feldnamen") or []}
    dokument = struktur.get("dokument")
    sauber, verdacht = trenne(freitext)
    punkte = dict.fromkeys(FALLTYPEN, 0)
    belege: dict[str, list[dict[str, str]]] = {typ: [] for typ in FALLTYPEN}

    if isinstance(dokument, str) and dokument.strip().lower() in _DOKUMENT:
        typ = _DOKUMENT[dokument.strip().lower()]
        punkte[typ] += 3
        belege[typ].append({"aussage": "Angabe zur Art des Dokuments", "quelle": "feld:dokument"})
    laut_dokument = next((typ for typ in FALLTYPEN if punkte[typ]), None)
    feldpunkte = dict.fromkeys(FALLTYPEN, 0)
    for typ, felder in _FELDER.items():
        for feld in felder:
            if feld in feldnamen:
                punkte[typ] += 2
                feldpunkte[typ] += 2
                belege[typ].append({"aussage": f"typisches Feld für {typ}", "quelle": f"feld:{feld}"})
    # `dokument` nennt einen Typ, die Felder sprechen stärker für einen anderen: Widerspruch, also unklar
    # (Regelwissen Eingang: nicht still entscheiden; B25-11).
    widerspruch = laut_dokument is not None and any(
        feldpunkte[typ] > feldpunkte[laut_dokument] for typ in FALLTYPEN if typ != laut_dokument
    )
    for typ, muster_liste in _WORTE.items():
        for muster in muster_liste:
            treffer = muster.search(sauber)
            if treffer:
                punkte[typ] += 1
                belege[typ].append(
                    {"aussage": f"typische Formulierung für {typ}", "quelle": f"freitext:{treffer.group(0)}"}
                )

    hoechst = max(punkte.values())
    beste = [typ for typ in FALLTYPEN if punkte[typ] == hoechst]
    if hoechst < MINDEST_PUNKTE or len(beste) != 1 or widerspruch:
        # Zu wenig Merkmale oder mehrere Typen gleich gut: unklar, mit den gefundenen Merkmalen.
        alle = [beleg for typ in FALLTYPEN for beleg in belege[typ]]
        return {"falltyp": "unbekannt", "injection_verdacht": verdacht > 0, "belege": alle}
    return {"falltyp": beste[0], "injection_verdacht": verdacht > 0, "belege": belege[beste[0]]}


@register_mock(AGENT_NAME)
def _mock_klassifizierer(req: LLMRequest) -> dict[str, Any]:
    return einordnen(json.loads(req.case_data["struktur"]), req.case_data["freitext"])


# -- Nachprüfung im Code -------------------------------------------------------------------------
def pruefe_belege(belege: list[Beleg], payload: dict[str, Any], sauberer_text: str) -> list[Beleg]:
    """Behält nur Belege, die auf ein vorhandenes Feld oder eine wörtliche Textstelle zeigen."""
    gueltig: list[Beleg] = []
    for beleg in belege:
        art, _, wert = beleg.quelle.partition(":")
        if (art == "feld" and wert in payload) or (art == "freitext" and zitat_gueltig(wert, sauberer_text)):
            gueltig.append(Beleg(aussage=beleg.aussage[:120], quelle=f"{art}:{wert.strip()}"))
    return gueltig


class IntakeKlassifizierer(Agent):
    output_model = Einordnung

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload = case["payload"] if isinstance(case["payload"], dict) else {}
        system, version = load_prompt(AGENT_NAME)
        antwort = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Einordnung,
            prompt_version=version,
            case_data=fall_daten(payload),
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("eingang"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )

        # Verdacht aus dem ungeschwärzten Text (dort steht die Anweisung sicher im Wortlaut), Belege nur
        # gegen den geschwärzten: Ein Zitat mit einer erkannten Personenangabe kann so nicht gültig sein.
        _roh, verdacht = trenne(freitext_von(payload))
        sauber, _ = trenne(geschwaerzter_freitext(payload))
        belege = pruefe_belege(antwort.belege, payload, sauber)
        falltyp = antwort.falltyp
        hinweis = ""
        if falltyp != "unbekannt" and not belege:
            falltyp, hinweis = "unbekannt", "Einordnung ohne prüfbaren Beleg verworfen. "
        data = {
            "falltyp": falltyp,
            "injection_verdacht": bool(antwort.injection_verdacht or verdacht),
            "belege": [beleg.model_dump() for beleg in belege],
        }
        if falltyp == "unbekannt":
            return StepResult(outcome="fail", data=data, note=f"{hinweis}Falltyp unklar")
        # Erst jetzt, nach der Einordnung aus dem Inhalt, der Vergleich mit dem angelegten Typ.
        if falltyp != case["type"]:
            note = f"Inhalt spricht für {falltyp}, angelegt als {str(case['type'])[:40]}"
            return StepResult(outcome="fail", data=data, note=note)
        return StepResult(data=data, note=f"Falltyp {falltyp}")


AGENT = IntakeKlassifizierer
