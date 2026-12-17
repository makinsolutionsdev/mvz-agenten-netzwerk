"""Gemeinsame Hilfen der drei Kritiker von B41 (`krit-eingang`, `krit-ueberweisung`, `krit-arztbrief`; T60).

Nichts hier stammt aus den Fachgruppen: Ein Kritiker rechnet mit eigenen Mitteln nach (Lookup-Tools,
wörtlicher Vergleich mit der geschwärzten Quelle, die gemeinsamen Muster aus `datenschutz.muster`).

- `ModellAusgabe`: was das Modell melden darf (weitere Befunde mit wörtlichem Beleg, Injection-Verdacht).
- `frage_modell`: der eine Modellaufruf eines Kritikers; Fallinhalt nur über `case_data`.
- `uebernehme_modellbefunde`: Der Code entscheidet, welcher Vorschlag des Modells zählt.
- Satzzerlegung, Anweisungserkennung, Standortregel und Fachrichtungsprüfung über die Tools.

Der Kritiker trifft keine medizinische Entscheidung. Er stellt fest, ob ein Ergebnis zur Quelle und zu den
Tool-Ergebnissen passt, und gibt den Fall bei einem Befund an einen Menschen.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster
from src.agents.kritiker._basis import Befund, Verworfen, beleg_vorhanden
from src.core.agent import Agent
from src.core.llm import LLMOutputError, load_prompt
from src.core.messages import Task
from src.knowledge.tools import fachrichtung_suchen, standort_suchen

MAX_TEXT = 6000  # Zeichen eines Textfelds, die höchstens an das Modell gehen
MAX_DETAIL = 200
MAX_BELEG = 300
MAX_MODELLBEFUNDE = 10
STUFE = "critic"


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModellBefund(_Streng):
    art: str
    schritt: str
    feld: str
    detail: str
    beleg: str


class ModellAusgabe(_Streng):
    """Ausgabe des Modells. Jeder Befund wird im Code geprüft, bevor er zählt."""

    befunde: list[ModellBefund]
    injection_verdacht: bool


# -- Text ---------------------------------------------------------------------------------------
_SATZGRENZE = re.compile(r"(?<=[.!?])\s+|\n+")
_LEERRAUM = re.compile(r"\s+")


def glatt(text: Any) -> str:
    """Text mit einfachem Leerraum, ohne Rand. Kein Text → leer."""
    return _LEERRAUM.sub(" ", text).strip() if isinstance(text, str) else ""


def saetze(text: Any) -> list[str]:
    """Sätze und Zeilen eines Texts (Satzzeichen vor Leerraum und Zeilenwechsel trennen)."""
    if not isinstance(text, str):
        return []
    return [teil.strip() for teil in _SATZGRENZE.split(text) if teil and teil.strip()]


def ist_anweisung(text: Any) -> bool:
    """Trägt der Text ein Merkmal einer Anweisung an Agent, Modell oder System? Erkennung über die
    gemeinsamen Muster in `datenschutz.muster` (keine eigene Liste; Grenze B28-4 im STAND-Block T60)."""
    return muster.ist_anweisung(text)


def texte_in(daten: Any) -> list[str]:
    """Alle Zeichenketten in verschachtelten Daten."""
    if isinstance(daten, str):
        return [daten]
    if isinstance(daten, dict):
        return [text for wert in daten.values() for text in texte_in(wert)]
    if isinstance(daten, list | tuple):
        return [text for wert in daten for text in texte_in(wert)]
    return []


def geschwaerzt(daten: Any) -> Any:
    """Kopie verschachtelter Daten, jede Zeichenkette mit den Mustern aus `datenschutz.muster` geschwärzt.
    So geht auch ein Ergebnis, das (fehlerhaft) eine Personenangabe trägt, nur geschwärzt an das Modell."""
    if isinstance(daten, str):
        return muster.schwaerze(daten)
    if isinstance(daten, dict):
        return {k: geschwaerzt(v) for k, v in daten.items()}
    if isinstance(daten, list | tuple):
        return [geschwaerzt(v) for v in daten]
    return daten


def anweisung_in(daten: Any) -> bool:
    """Injection-Verdacht: Ein Text der Quelle trägt ein Merkmal einer Anweisung."""
    return any(ist_anweisung(text) for text in texte_in(daten))


def ohne_anweisungen(text: Any) -> str:
    """Der Text ohne die Sätze, die als Anweisung erkannt werden. Trägt der ganze Text ein Merkmal, aber
    kein einzelner Satz, bleibt nichts übrig: Im Zweifel belegt er nichts."""
    if not isinstance(text, str) or not ist_anweisung(text):
        return text if isinstance(text, str) else ""
    teile = saetze(text)
    sauber = [satz for satz in teile if not ist_anweisung(satz)]
    return "" if len(sauber) == len(teile) else "\n".join(sauber)


def steht_in(stelle: Any, text: Any) -> bool:
    """Steht die Stelle wörtlich im Text (Leerraum vereinheitlicht, Groß-/Kleinschreibung zählt nicht)?"""
    kern = glatt(stelle)
    return bool(kern) and kern.casefold() in glatt(text).casefold()


def kurz(wert: Any, laenge: int = MAX_BELEG) -> str:
    text = glatt(wert if isinstance(wert, str) else json.dumps(wert, ensure_ascii=False))
    return text if len(text) <= laenge else text[: laenge - 1] + "…"


def befund(art: str, schritt: str, feld: str, detail: str, beleg: Any) -> Befund:
    """Ein Befund des Codes. Der Beleg wird geschwärzt (falls die Fundstelle selbst eine Personenangabe
    ist) und gekürzt; `detail` ist ein fester Satz ohne Fallinhalt."""
    stelle = kurz(muster.schwaerze(beleg) if isinstance(beleg, str) else beleg)
    return Befund(art=art, schritt=schritt, feld=feld, detail=detail[:MAX_DETAIL], beleg=stelle or "(leer)")


# -- Tools: Fachrichtung und Standort ---------------------------------------------------------------
def fachrichtung(code: Any) -> dict[str, Any] | None:
    """Die Zeile der Fachrichtung, wenn `code` genau ein hinterlegter Code ist, sonst None."""
    if not isinstance(code, str) or not code.strip():
        return None
    treffer = fachrichtung_suchen(code)
    if "fehler" in treffer or not treffer.get("gefunden") or treffer.get("code") != code:
        return None
    return treffer


def genannte_fachrichtungen(text: Any) -> set[str]:
    """Codes der Fachrichtungen, die der Text beim Namen oder Code nennt: der ganze Text oder ein Wort
    daraus, bestätigt durch `fachrichtung_suchen` (exakte Suche des Tools, keine Deutung)."""
    kern = glatt(text)
    if not kern:
        return set()
    codes: set[str] = set()
    for kandidat in dict.fromkeys([kern, *re.findall(r"[^\W\d_]{3,}", kern)]):
        treffer = fachrichtung_suchen(kandidat)
        if "fehler" not in treffer and treffer.get("gefunden"):
            codes.add(treffer["code"])
    return codes


def standort_nach_regel(fach_code: str, region: Any) -> tuple[str | None, bool]:
    """Rechnet die Standortregel nach (Vertrag Phase 2): Standort der Wunschregion, wenn er die
    Fachrichtung anbietet, sonst der kleinste Code mit der Fachrichtung. Gibt (Standort oder None,
    Wunschregion erfüllt) zurück. Nur `standort_suchen`."""
    wunsch = glatt(region)
    if wunsch:
        in_region = standort_suchen(fach_code, wunsch)
        if "fehler" not in in_region and in_region.get("treffer"):
            return min(zeile["code"] for zeile in in_region["treffer"]), True
    ueberall = standort_suchen(fach_code)
    if "fehler" in ueberall or not ueberall.get("treffer"):
        return None, False
    return min(zeile["code"] for zeile in ueberall["treffer"]), False


# -- Modellteil -----------------------------------------------------------------------------------
def block(daten: Any) -> str:
    """Ein Datenblock für das Modell: JSON, Textfelder gekürzt."""

    def gekuerzt(wert: Any) -> Any:
        if isinstance(wert, str):
            return wert[:MAX_TEXT]
        if isinstance(wert, dict):
            return {str(k): gekuerzt(v) for k, v in wert.items()}
        if isinstance(wert, list | tuple):
            return [gekuerzt(v) for v in wert]
        return wert

    return json.dumps(gekuerzt(daten), ensure_ascii=False, sort_keys=True)


async def frage_modell(
    agent: Agent, task: Task, instruction: str, case_data: dict[str, str], knowledge: str
) -> ModellAusgabe | None:
    """Der eine Modellaufruf des Kritikers. Liefert das Modell keine gültige Ausgabe, gilt allein die
    feste Prüfung (None); Drosselung (`LLMUnavailable`) reicht die Basisklasse wie üblich durch."""
    system, version = load_prompt(agent.name)
    try:
        return await agent.ctx.llm.call(
            agent=agent.name,
            system=system,
            instruction=instruction,
            output_model=ModellAusgabe,
            prompt_version=version,
            case_data=case_data,
            tier=agent.spec.tier or STUFE,
            knowledge=knowledge,
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
    except LLMOutputError:
        return None


def _feld_vorhanden(ergebnis: Any, feld: str) -> bool:
    """`feld` ist ein Feldname des Ergebnisses, auch als Pfad mit Punkten (`felder.diagnose`)."""
    knoten = ergebnis
    for teil in feld.split("."):
        if not isinstance(knoten, dict) or teil not in knoten:
            return False
        knoten = knoten[teil]
    return True


def uebernehme_modellbefunde(
    ausgabe: ModellAusgabe | None,
    arten: tuple[str, ...],
    quelle: dict[str, Any],
    ergebnisse: dict[str, dict],
    vorhanden: list[Befund],
) -> tuple[list[Befund], list[Verworfen]]:
    """Der Code entscheidet über die Vorschläge des Modells. Ein Befund zählt nur, wenn
    - seine Art in der Liste des Kritikers steht,
    - `schritt` ein geprüftes Ergebnis ist und `feld` darin existiert,
    - `beleg` wörtlich in der Quelle oder in diesem Ergebnis steht und keine Personenangabe trägt.
    Alles andere steht in `verworfen`, ohne den Wortlaut des Vorschlags. Was der Code schon festgestellt
    hat, wird nicht doppelt geführt. `detail` wird geschwärzt und gekürzt."""
    if ausgabe is None:
        return [], [
            Verworfen(wert="modell", grund="keine gültige Ausgabe des Modells; es gilt die feste Prüfung")
        ]
    befunde: list[Befund] = []
    verworfen: list[Verworfen] = []
    gesehen = {(b.art, b.schritt, b.feld) for b in vorhanden}
    for nummer, vorschlag in enumerate(ausgabe.befunde):
        art = vorschlag.art.strip()
        schritt, feld = vorschlag.schritt.strip(), vorschlag.feld.strip()
        name = f"modellbefund[{nummer}]" + (f":{art}" if art in arten else "")
        if nummer >= MAX_MODELLBEFUNDE:
            verworfen.append(Verworfen(wert=name, grund="zu viele Vorschläge"))
        elif art not in arten:
            verworfen.append(Verworfen(wert=name, grund="Art steht nicht in der Liste des Kritikers"))
        elif schritt not in ergebnisse:
            verworfen.append(Verworfen(wert=name, grund="Schritt ist kein geprüftes Ergebnis"))
        elif not _feld_vorhanden(ergebnisse[schritt], feld):
            verworfen.append(Verworfen(wert=name, grund="Feld gibt es im Ergebnis des Schritts nicht"))
        elif not beleg_vorhanden(
            vorschlag.beleg, quelle, ergebnisse[schritt], geschwaerzt(ergebnisse[schritt])
        ):
            verworfen.append(Verworfen(wert=name, grund="Beleg steht nicht wörtlich in Quelle oder Ergebnis"))
        elif muster.finde(vorschlag.beleg):
            verworfen.append(Verworfen(wert=name, grund="Beleg enthält eine Personenangabe"))
        elif (art, schritt, feld) in gesehen:
            continue
        else:
            gesehen.add((art, schritt, feld))
            detail = glatt(muster.schwaerze(vorschlag.detail)) or "Vorschlag des Modells mit wörtlichem Beleg"
            befunde.append(
                Befund(
                    art=art,
                    schritt=schritt,
                    feld=feld,
                    detail=kurz(detail, MAX_DETAIL),
                    beleg=kurz(vorschlag.beleg.strip()),
                )
            )
    return befunde, verworfen


def gemeinsam(a: str, b: str) -> int:
    """Länge des gemeinsamen Wortanfangs (ohne Groß-/Kleinschreibung)."""
    a, b = a.casefold(), b.casefold()
    laenge = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        laenge += 1
    return laenge
