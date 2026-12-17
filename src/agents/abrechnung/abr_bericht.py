"""abr-bericht: fasst die Prüfung eines Abrechnungsfalls als Bericht zusammen (T46).

Ablauf:
1. Gelesen wird der Fall über `lies_abrechnung` (`_hilfen.py`), wie bei allen Prüfern. Grundlage ist das
   Ergebnis von `abr-korrektur-vorschlag` (Funde, abrechenbare Ziffern, Vorschläge, nicht Prüfbares).
   Fehlt es oder hat es nicht die erwartete Form, sagt der Bericht das (`grundlage_vollstaendig: false`)
   und zählt nur, was vorliegt.
2. Die Kennzahlen zählt der Code (`kennzahlen_zaehlen`): Zeilen der Abrechnung, Funde gesamt, Funde je
   Fehlerart. Das Modell wird nach keiner Zahl gefragt.
3. Punktsummen rechnet der Code aus `ebm_lookup` (`punktsummen_rechnen`): Punkte je Ziffer mal Anzahl,
   über die prüfbaren Zeilen mit hinterlegter Ziffer. Zeilen ohne Punktwert (Ziffer nicht hinterlegt,
   Zeile nicht prüfbar) werden gezählt und ausgewiesen, nicht geschätzt. Es sind Beispielwerte des
   Auszugs, keine Vergütung.
4. Der Bericht besteht aus einem festen Teil, den der Code aus den Ergebnissen baut (drei Gruppen: ohne
   Auffälligkeit abrechenbar, auffällig mit Grund, nicht prüfbar mit Grund), und einer kurzen
   Zusammenfassung, die das Modell formuliert (`llm.call`). Die Zusammenfassung wird im Code geprüft
   (`pruefe_zusammenfassung`); besteht sie nicht oder liefert das Modell keine gültige Ausgabe, gilt der
   feste Satz aus `zusammenfassung_aus_code`.

In den Bericht und in den Modellaufruf gehen nur Kennungen in geprüfter Form: Ziffern (fünf Ziffern),
das Quartal (`JJJJ-Qn`, sonst „unbekannt“), Namen der Prüfschritte. Texte aus früheren Ergebnissen
(Vorschlag, Beleg, Grund) werden erneut geprüft und sonst durch einen festen Satz ersetzt. Der Bericht
enthält kein Pseudonym, kein Geburtsjahr und keinen freien Text des Falls. Was nicht prüfbar war, steht
unter „Nicht prüfbar“ und nie unter „Ohne Auffälligkeit abrechenbar“.
Vereinfachter Beispielauszug, keine medizinische Entscheidung.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.agents.abrechnung._hilfen import (
    ARTEN,
    PRUEFER,
    Abrechnung,
    Fehler,
    Kennzahlen,
    eindeutig,
    ist_platzhalter,
    ist_ziffer,
    lies_abrechnung,
    pruefe_modelltext,
    sicherer_grund,
    sortiere_fehler,
    zaehle_je_art,
    zaehle_zeilen,
)
from src.agents.abrechnung.abr_korrektur_vorschlag import pruefe_vorschlag, vorschlag_aus_code
from src.core.agent import Agent
from src.core.llm import LLMOutputError, LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import ebm_lookup

AGENT_NAME = "abr-bericht"
QUELLE = "abr-korrektur-vorschlag"
BLOCK = "pruefergebnis"
MAX_ZUSAMMENFASSUNG = 600
_ZIFFER = re.compile(r"(?<!\d)\d{5}(?!\d)")
_ZAHL_MIT_WORT = re.compile(r"(\d+)\W*(\w*)")
INSTRUCTION = (
    "Fasse das Prüfergebnis im Datenblock 'pruefergebnis' in zwei bis drei sachlichen Sätzen zusammen. "
    "Nenne nur Ziffern und Befunde, die dort stehen. Keine Personenangaben, keine neuen Zahlen, keine Bewertung."
)


class Antwort(BaseModel):
    """Ausgabe des Modells: nur der Wortlaut der Zusammenfassung."""

    model_config = ConfigDict(extra="forbid")

    zusammenfassung: str


class Punktsummen(BaseModel):
    """Aus `ebm_lookup` gerechnet, nie geschätzt. Beispielwerte des Auszugs, keine Vergütung."""

    model_config = ConfigDict(extra="forbid")

    erfasst: int = Field(ge=0)  # Punkte mal Anzahl über die prüfbaren Zeilen mit hinterlegter Ziffer
    ohne_auffaelligkeit: int = Field(ge=0)  # davon auf Ziffern aus `korrekt_abrechenbar`
    zeilen_mit_punktwert: int = Field(ge=0)
    zeilen_ohne_punktwert: int = Field(ge=0)  # Ziffer nicht hinterlegt oder Zeile nicht prüfbar


class Ergebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bericht: str
    kennzahlen: Kennzahlen
    punktsummen: Punktsummen
    grundlage_vollstaendig: bool
    pruefung_vollstaendig: bool
    belege: list[str]
    verworfen: list[str]


def grundlage_lesen(results: dict[str, Any], fall: Abrechnung) -> dict[str, Any]:
    """Liest das Ergebnis von `abr-korrektur-vorschlag` vorsichtig. Was nicht die erwartete Form hat, wird
    nicht übernommen und in `verworfen` genannt."""
    data = results.get(QUELLE) if isinstance(results, dict) else None
    grundlage: dict[str, Any] = {
        "vorhanden": isinstance(data, dict) and isinstance(data.get("fehler"), list),
        "fehler": [],
        "korrekt_abrechenbar": [],
        "vorschlaege": {},
        "nicht_pruefbar": eindeutig([*fall.nicht_pruefbar, *fall.diagnose_hinweise]),
        "fehlende_pruefer": [],
        "als_vollstaendig_gemeldet": False,
        "verworfen": [],
    }
    if not grundlage["vorhanden"]:
        return grundlage
    im_fall = set(fall.alle_ziffern())
    verworfen: list[str] = grundlage["verworfen"]
    funde = []
    for eintrag in data["fehler"]:
        try:
            fund = Fehler.model_validate(eintrag)
        except ValidationError:
            verworfen.append("Fund ohne gültige Form übergangen")
            continue
        if not fund.ziffern or not set(fund.ziffern) <= im_fall:
            verworfen.append(f"Fund nennt Ziffern, die nicht im Fall stehen: {fund.art}")
            continue
        funde.append(fund.model_dump())
    grundlage["fehler"] = sortiere_fehler(funde)

    offen: list[dict[str, str]] = list(grundlage["nicht_pruefbar"])
    for eintrag in data.get("nicht_pruefbar") if isinstance(data.get("nicht_pruefbar"), list) else []:
        kennung = eintrag.get("ziffer") if isinstance(eintrag, dict) else None
        if (ist_ziffer(kennung) and kennung in im_fall) or ist_platzhalter(kennung):
            offen.append({"ziffer": kennung, "grund": sicherer_grund(eintrag.get("grund"), im_fall)})
        else:
            verworfen.append("Eintrag nicht prüfbar ohne gültige Form übergangen")
    grundlage["nicht_pruefbar"] = eindeutig(offen)

    abrechenbar = data.get("korrekt_abrechenbar")
    if isinstance(abrechenbar, list) and not fall.fall_offen:
        nicht = {e["ziffer"] for e in grundlage["nicht_pruefbar"]} | set(fall.offen)
        nicht |= {ziffer for fund in grundlage["fehler"] for ziffer in fund["ziffern"]}
        grundlage["korrekt_abrechenbar"] = sorted(
            {c for c in abrechenbar if isinstance(c, str) and c in im_fall and c not in nicht}
        )

    for eintrag in data.get("vorschlaege") if isinstance(data.get("vorschlaege"), list) else []:
        if not isinstance(eintrag, dict) or not isinstance(eintrag.get("ziffern"), list):
            continue
        ziffern = sorted(c for c in eintrag["ziffern"] if isinstance(c, str))
        schluessel = (eintrag.get("art"), tuple(ziffern))
        if {"art": schluessel[0], "ziffern": ziffern} not in grundlage["fehler"]:
            continue
        text = " ".join(eintrag["vorschlag"].split()) if isinstance(eintrag.get("vorschlag"), str) else ""
        if pruefe_vorschlag(text, schluessel[0], ziffern, fall.diagnosen) is not None:
            verworfen.append(f"Vorschlagstext nicht übernommen, fester Text verwendet: {schluessel[0]}")
            text = vorschlag_aus_code(schluessel[0], ziffern)
        grundlage["vorschlaege"][schluessel] = (text, sicherer_grund(eintrag.get("beleg"), im_fall, 500))

    fehlende = data.get("fehlende_pruefer")
    if isinstance(fehlende, list):
        grundlage["fehlende_pruefer"] = [name for name in fehlende if name in PRUEFER]
        if len(grundlage["fehlende_pruefer"]) != len(fehlende):
            verworfen.append("Unbekannter Name in fehlende_pruefer übergangen")
    grundlage["als_vollstaendig_gemeldet"] = data.get("pruefung_vollstaendig") is True and isinstance(
        fehlende, list
    )
    return grundlage


def vollstaendig(grundlage: dict[str, Any]) -> bool:
    """Nur dann vollständig geprüft, wenn die Grundlage vorliegt, kein Prüfschritt fehlt, nichts als nicht
    prüfbar gemeldet ist und `abr-korrektur-vorschlag` selbst die Prüfung als vollständig meldet."""
    return bool(
        grundlage["vorhanden"]
        and not grundlage["fehlende_pruefer"]
        and not grundlage["nicht_pruefbar"]
        and grundlage["als_vollstaendig_gemeldet"]
    )


def kennzahlen_zaehlen(payload: Any, fehler: list[dict[str, Any]]) -> dict[str, Any]:
    """Die Kennzahlen des Berichts. Einzige Stelle, an der gezählt wird."""
    return {"zeilen": zaehle_zeilen(payload), "fehler_gesamt": len(fehler), "je_art": zaehle_je_art(fehler)}


def punktsummen_rechnen(fall: Abrechnung, abrechenbar: list[str]) -> dict[str, int]:
    """Punktsummen aus `ebm_lookup`. Liefert das Tool für eine Ziffer keinen Punktwert, zählt ihre Zeile
    unter `zeilen_ohne_punktwert`; es wird nichts geschätzt."""
    punkte: dict[str, int | None] = {}
    for ziffer in fall.ziffern():
        ergebnis = ebm_lookup(ziffer)
        wert = ergebnis.get("punkte") if ergebnis.get("gefunden") else None
        punkte[ziffer] = wert if isinstance(wert, int) and not isinstance(wert, bool) and wert >= 0 else None
    summen = {"erfasst": 0, "ohne_auffaelligkeit": 0, "zeilen_mit_punktwert": 0}
    for zeile in fall.zeilen:
        wert = punkte[zeile.ziffer]
        if wert is None:
            continue
        summen["erfasst"] += wert * zeile.anzahl
        summen["zeilen_mit_punktwert"] += 1
        if zeile.ziffer in abrechenbar:
            summen["ohne_auffaelligkeit"] += wert * zeile.anzahl
    summen["zeilen_ohne_punktwert"] = max(0, fall.zeilen_gesamt - summen["zeilen_mit_punktwert"])
    return summen


def _zahl(wert: int) -> str:
    """Mit Tausenderpunkt, damit eine Summe nicht wie eine Jahreszahl oder eine Ziffer aussieht."""
    return f"{wert:,}".replace(",", ".")


def fester_teil(
    quartal: str, kennzahlen: dict[str, Any], punkte: dict[str, int], grundlage: dict[str, Any]
) -> tuple[str, list[str]]:
    """Der Teil des Berichts, den der Code aus den Ergebnissen baut. Gibt (Text, Belege) zurück."""
    je_art = ", ".join(f"{art}: {kennzahlen['je_art'][art]}" for art in ARTEN if kennzahlen["je_art"][art])
    zeilen = [
        f"Prüfbericht Abrechnung, Quartal {quartal or 'unbekannt'}. "
        "Vereinfachter Beispielauszug; Vorschläge, keine Änderung an der Abrechnung.",
        f"Kennzahlen: {kennzahlen['zeilen']} Zeile(n), {kennzahlen['fehler_gesamt']} Auffälligkeit(en)"
        + (f" ({je_art})." if je_art else "."),
        f"Punktsummen (berechnet aus ebm_lookup, Beispielwerte): {_zahl(punkte['erfasst'])} Punkte in "
        f"{punkte['zeilen_mit_punktwert']} Zeile(n) mit Punktwert, davon {_zahl(punkte['ohne_auffaelligkeit'])} "
        f"Punkte auf Ziffern ohne Auffälligkeit; {punkte['zeilen_ohne_punktwert']} Zeile(n) ohne Punktwert "
        "(Ziffer nicht hinterlegt oder Zeile nicht prüfbar).",
    ]
    belege: list[str] = []
    abrechenbar = grundlage["korrekt_abrechenbar"]
    zeilen.append(
        "Ohne Auffälligkeit abrechenbar: " + (", ".join(abrechenbar) if abrechenbar else "keine Ziffer") + "."
    )
    if grundlage["fehler"]:
        zeilen.append("Auffällig:")
        for eintrag in grundlage["fehler"]:
            vorschlag, beleg = grundlage["vorschlaege"].get(
                (eintrag["art"], tuple(eintrag["ziffern"])), ("", "")
            )
            zeile = f"- {eintrag['art']}, Ziffer(n) {', '.join(eintrag['ziffern'])}"
            if vorschlag:
                zeile += f": {vorschlag}"
            if beleg:
                zeile += f" [Beleg: {beleg}]"
                belege.append(f"{eintrag['art']} {', '.join(eintrag['ziffern'])}: {beleg}"[:500])
            zeilen.append(zeile)
    else:
        zeilen.append("Auffällig: nichts gemeldet.")
    offen = [
        f"- {'Ziffer ' if ist_ziffer(e['ziffer']) else ''}{e['ziffer']}: {e['grund']}"
        for e in grundlage["nicht_pruefbar"]
    ]
    if not grundlage["vorhanden"]:
        offen.append(f"- Das Ergebnis von {QUELLE} liegt nicht vor; der Fall gilt als nicht geprüft.")
    if grundlage["fehlende_pruefer"]:
        offen.append(
            "- Ohne Ergebnis blieben die Prüfschritte: " + ", ".join(grundlage["fehlende_pruefer"]) + "."
        )
    zeilen.extend(["Nicht prüfbar:", *offen] if offen else ["Nicht prüfbar: nichts gemeldet."])
    return "\n".join(zeilen), belege


def zusammenfassung_aus_code(kennzahlen: dict[str, Any], pruefung_vollstaendig: bool) -> str:
    """Fester Satz. Dient dem Mock und als Ersatz für eine unbrauchbare Zusammenfassung des Modells."""
    if not pruefung_vollstaendig:
        return (
            f"Die Prüfung ist unvollständig; gemeldet sind {kennzahlen['fehler_gesamt']} Auffälligkeit(en) "
            f"in {kennzahlen['zeilen']} Zeile(n). Ein Mensch entscheidet über das weitere Vorgehen."
        )
    if kennzahlen["fehler_gesamt"] == 0:
        return (
            f"Die Prüfung der {kennzahlen['zeilen']} Zeile(n) hat nichts beanstandet. "
            "Die Freigabe entscheidet ein Mensch."
        )
    return (
        f"Die Prüfung der {kennzahlen['zeilen']} Zeile(n) meldet {kennzahlen['fehler_gesamt']} Auffälligkeit(en). "
        "Zu jeder liegt ein Korrekturvorschlag vor; über die Vorschläge entscheidet ein Mensch."
    )


def pruefe_zusammenfassung(
    text: str, fall: Abrechnung, kennzahlen: dict[str, Any], pruefung_vollstaendig: bool
) -> str | None:
    """Grund, warum der Text des Modells nicht verwendet wird, oder None. Der feste Satz gilt immer. Ein
    anderer Text muss die Wortprüfung bestehen: nur Ziffern des Falls, keine Diagnosecodes, als Zahlen nur
    die Kennzahlen `zeilen` und `fehler_gesamt` (das Quartal in seiner geprüften Form darf genannt werden),
    keine Entwarnung oder Freigabe, kein Vorschlag, kein Hinweis auf eine Person."""
    if text == zusammenfassung_aus_code(kennzahlen, pruefung_vollstaendig):
        return None
    ohne_quartal = text.replace(fall.quartal, " ") if fall.quartal else text
    # Jede Zahl steht direkt vor dem Wort ihrer Kennzahl, damit die Werte nicht vertauscht werden können.
    ohne_ziffern = _ZIFFER.sub(" ", ohne_quartal)
    for zahl, wort in _ZAHL_MIT_WORT.findall(ohne_ziffern):
        erwartet = (
            kennzahlen["zeilen"]
            if wort.lower().startswith("zeile")
            else kennzahlen["fehler_gesamt"]
            if wort.lower().startswith(("auffälligkeit", "fund"))
            else None
        )
        if erwartet is None or zahl != str(erwartet):
            return "nennt eine Zahl, die nicht bei ihrer Kennzahl steht"
    return pruefe_modelltext(
        ohne_quartal.strip(),
        ziffern=fall.alle_ziffern(),
        zahlen={str(kennzahlen["zeilen"]), str(kennzahlen["fehler_gesamt"])},
        max_laenge=MAX_ZUSAMMENFASSUNG,
    )


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Mock: der feste Satz aus den Angaben des Datenblocks."""
    daten = json.loads(req.case_data[BLOCK])
    return {"zusammenfassung": zusammenfassung_aus_code(daten["kennzahlen"], daten["pruefung_vollstaendig"])}


class AbrBericht(Agent):
    output_model = Ergebnis

    async def handle(self, task: Task) -> StepResult:
        payload = self.case(task).get("payload")
        fall = lies_abrechnung(payload)
        grundlage = grundlage_lesen(self.results(task), fall)
        kennzahlen = kennzahlen_zaehlen(payload, grundlage["fehler"])
        punkte = punktsummen_rechnen(fall, grundlage["korrekt_abrechenbar"])
        ganz = vollstaendig(grundlage)
        teil, belege = fester_teil(fall.quartal, kennzahlen, punkte, grundlage)

        daten = {
            "quartal": fall.quartal or None,
            "kennzahlen": kennzahlen,
            "fehler": grundlage["fehler"],
            "korrekt_abrechenbar": grundlage["korrekt_abrechenbar"],
            "nicht_pruefbar": grundlage["nicht_pruefbar"],
            "fehlende_pruefer": grundlage["fehlende_pruefer"],
            "grundlage_vorhanden": grundlage["vorhanden"],
            "pruefung_vollstaendig": ganz,
        }
        system, version = load_prompt(AGENT_NAME)
        verworfen = list(grundlage["verworfen"])
        try:
            antwort = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=INSTRUCTION,
                output_model=Antwort,
                prompt_version=version,
                case_data={BLOCK: json.dumps(daten, ensure_ascii=False, sort_keys=True)},
                tier=self.spec.tier or "worker",
                knowledge=regeln.load("abrechnung"),
                case_id=task.case_id,
                trace_id=task.trace_id,
            )
            text = " ".join(antwort.zusammenfassung.split())
            grund = pruefe_zusammenfassung(text, fall, kennzahlen, ganz)
        except LLMOutputError:  # keine gültige Ausgabe: Bericht und Kennzahlen kommen ohnehin aus dem Code
            text, grund = "", "Modell lieferte keine gültige Ausgabe"
        if grund is not None:
            verworfen.append(f"Zusammenfassung des Modells verworfen: {grund}")
            text = zusammenfassung_aus_code(kennzahlen, ganz)
        data = {
            "bericht": f"{teil}\nZusammenfassung: {text}",
            "kennzahlen": kennzahlen,
            "punktsummen": punkte,
            "grundlage_vollstaendig": grundlage["vorhanden"] and not grundlage["fehlende_pruefer"],
            "pruefung_vollstaendig": ganz,
            "belege": belege,
            "verworfen": verworfen[:50],
        }
        note = f"{kennzahlen['fehler_gesamt']} Auffälligkeit(en) im Bericht"
        if not ganz:
            note += "; Prüfung unvollständig"
        return StepResult(data=data, note=note)


AGENT = AbrBericht
