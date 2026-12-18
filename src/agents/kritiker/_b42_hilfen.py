"""Gemeinsamer Modellteil der drei Kritiker von B42 (`krit-abrechnung`, `krit-konsistenz`, `krit-belegtreue`).

Das Modell schlägt vor, der Code entscheidet (Vertrag Phase 4, Abschnitt 2):
- Die festen Prüfungen laufen im Code des jeweiligen Kritikers, vor dem Modellaufruf.
- Ein Vorschlag des Modells zählt nur, wenn seine Art zur Liste des Kritikers gehört, `schritt` ein
  geprüfter Agent und `feld` ein Feld in dessen Ergebnis ist und `beleg` wörtlich in der Quelle oder im
  geprüften Ergebnis steht. Alles andere steht unter `verworfen`.
- Der Satz des Modells (`detail`) wird nie übernommen: Er könnte Fallinhalt wiedergeben. Im Befund steht
  ein fester Satz; die Fundstelle steht im Beleg.
- Ein Modell, das nichts meldet, hebt keinen Befund des Codes auf: Die Befunde des Codes stehen fest,
  bevor die Antwort gelesen wird.

Kein Import aus den Fachgruppen: Ein Kritiker ist nie Autor.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster
from src.agents.kritiker._basis import Befund, Verworfen, beleg_vorhanden
from src.core.agent import Agent
from src.core.llm import LLMOutputError, load_prompt
from src.core.messages import Task

KLASSIFIZIERER = "intake-klassifizierer"
MAX_VORSCHLAEGE = 20  # so viele Vorschläge des Modells werden je Aufruf höchstens gelesen
MAX_BELEG = 400
_KENNUNG = re.compile(r"[^a-z0-9_.@-]")


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModellBefund(_Streng):
    art: str
    schritt: str
    feld: str
    detail: str
    beleg: str


class ModellAntwort(_Streng):
    """Ausgabe des Modells: Vorschläge für weitere Befunde. Der Code prüft jeden einzeln."""

    befunde: list[ModellBefund]
    injection_verdacht: bool


def block(wert: Any) -> str:
    """Datenblock für das Modell: stabiler JSON-Text."""
    return json.dumps(wert, ensure_ascii=False, sort_keys=True)


def texte(wert: Any) -> Iterator[str]:
    """Alle Texte einer verschachtelten Struktur."""
    if isinstance(wert, str):
        yield wert
    elif isinstance(wert, dict):
        for teil in wert.values():
            yield from texte(teil)
    elif isinstance(wert, list):
        for teil in wert:
            yield from texte(teil)


def verdacht(*werte: Any) -> bool:
    """Eigene Erkennung über `muster.py`: Steht in einem der Texte eine Anweisung an Agent, Modell oder
    System? Das ist ein Hinweis, kein Befund."""
    return any(muster.injection_verdacht(text) for wert in werte for text in texte(wert))


def geschwaerzt(wert: Any) -> Any:
    """Kopie verschachtelter Daten, jede Zeichenkette mit den Mustern aus `datenschutz.muster` geschwärzt.
    Ein Autor-Ergebnis, das (fehlerhaft) eine Personenangabe trägt, geht so nur geschwärzt an das Modell."""
    if isinstance(wert, str):
        return muster.schwaerze(wert)
    if isinstance(wert, dict):
        # auch die Schlüssel: Ein Autor könnte (fehlerhaft) eine Angabe in einen Feldnamen schreiben (B46-7)
        return {(muster.schwaerze(k) if isinstance(k, str) else k): geschwaerzt(v) for k, v in wert.items()}
    if isinstance(wert, list | tuple):
        return [geschwaerzt(v) for v in wert]
    return wert


def kennung(text: Any, max_laenge: int = 80) -> str:
    """Kennung aus einer Modellantwort für `verworfen`: nur Kleinbuchstaben, Ziffern und Trennzeichen.
    Freier Text des Modells wird so nie wiederholt."""
    roh = text.lower()[:max_laenge] if isinstance(text, str) else ""
    return _KENNUNG.sub("_", roh) or "(leer)"


def befund(art: str, schritt: str, feld: str, detail: str, beleg: Any) -> Befund:
    text = beleg if isinstance(beleg, str) else block(beleg)
    return Befund(art=art, schritt=schritt, feld=feld, detail=detail, beleg=text[:MAX_BELEG])


async def frage_modell(
    agent: Agent, task: Task, instruction: str, case_data: dict[str, str], knowledge: str = ""
) -> tuple[ModellAntwort | None, list[Verworfen]]:
    """Der eine Modellaufruf eines Kritikers. Stufe aus der Registry (`critic`). Liefert das Modell keine
    gültige Ausgabe, gelten allein die Prüfungen des Codes; `verworfen` nennt das."""
    system, version = load_prompt(agent.name)
    try:
        antwort = await agent.ctx.llm.call(
            agent=agent.name,
            system=system,
            instruction=instruction,
            output_model=ModellAntwort,
            prompt_version=version,
            case_data=case_data,
            tier=agent.spec.tier or "critic",
            knowledge=knowledge,
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
    except LLMOutputError:
        return None, [
            Verworfen(wert="modell", grund="keine gültige Ausgabe; es gelten die Prüfungen im Code")
        ]
    return antwort, []


def uebernehme(
    antwort: ModellAntwort | None,
    arten: Iterable[str],
    sichten: dict[str, dict],
    quellen: Any,
    vorhandene: list[Befund],
) -> tuple[list[Befund], list[Verworfen]]:
    """Prüft die Vorschläge des Modells. Gibt (bestätigte Befunde, verworfen) zurück.

    `sichten` sind die geprüften Ergebnisse ohne Begründung des Autors, `quellen` das, was der Kritiker
    als Quelle an das Modell gegeben hat. Der Beleg darf auch in der geschwärzten Fassung eines Ergebnisses
    stehen (so hat das Modell es gesehen); ein Beleg mit einer Personenangabe zählt nie. Ein Vorschlag, den der Code schon selbst gefunden hat (gleiche
    Art, gleicher Schritt, gleicher Beleg), wird nicht doppelt geführt."""
    if antwort is None:
        return [], []
    erlaubt = set(arten)
    bekannt = {(b.art, b.schritt, b.beleg.strip()) for b in vorhandene}
    bestaetigt: list[Befund] = []
    verworfen: list[Verworfen] = []
    for nummer, vorschlag in enumerate(antwort.befunde):
        name = f"{kennung(vorschlag.art, 40)}@{kennung(vorschlag.schritt, 40)}"
        if nummer >= MAX_VORSCHLAEGE:
            verworfen.append(
                Verworfen(wert="modell", grund=f"mehr als {MAX_VORSCHLAEGE} Vorschläge; Rest nicht gelesen")
            )
            break
        if vorschlag.art not in erlaubt:
            verworfen.append(Verworfen(wert=name, grund="Befundart gehört nicht zur Liste dieses Kritikers"))
            continue
        ergebnis = sichten.get(vorschlag.schritt)
        if not isinstance(ergebnis, dict):
            verworfen.append(Verworfen(wert=name, grund="Schritt wurde nicht geprüft oder hat kein Ergebnis"))
            continue
        if vorschlag.feld not in ergebnis:
            verworfen.append(Verworfen(wert=name, grund="Feld steht nicht im Ergebnis des Schritts"))
            continue
        stelle = vorschlag.beleg.strip()
        if len(stelle) > MAX_BELEG or not beleg_vorhanden(
            stelle, quellen, ergebnis, *texte(quellen), *texte(ergebnis), *texte(geschwaerzt(ergebnis))
        ):
            verworfen.append(
                Verworfen(wert=name, grund="Beleg steht nicht wörtlich in Quelle oder geprüftem Ergebnis")
            )
            continue
        if muster.finde(stelle):
            verworfen.append(Verworfen(wert=name, grund="Beleg enthält eine Personenangabe"))
            continue
        schluessel = (vorschlag.art, vorschlag.schritt, stelle)
        if schluessel in bekannt:
            continue
        bekannt.add(schluessel)
        bestaetigt.append(
            befund(
                vorschlag.art,
                vorschlag.schritt,
                vorschlag.feld,
                "Vom Modell vorgeschlagen; der Beleg steht wörtlich in Quelle oder Ergebnis (im Code geprüft).",
                stelle,
            )
        )
    return bestaetigt, verworfen
