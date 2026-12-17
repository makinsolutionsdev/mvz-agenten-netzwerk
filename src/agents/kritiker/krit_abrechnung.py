"""krit-abrechnung: unabhängige Prüfung der Abrechnungsprüfung (T61, Vertrag Phase 4, Abschnitt 2).

Der Kritiker rechnet die Funde selbst über die Lookup-Tools nach und vergleicht sie mit dem Ergebnis von
`abr-korrektur-vorschlag` (`fehler`, `korrekt_abrechenbar`) und `abr-bericht` (`kennzahlen`, Text). Er
übernimmt nichts vom Autor und importiert nichts aus der Gruppe `abrechnung`.

Nachrechnung (vereinfachtes Beispiel, keine amtliche Regel; Regeln aus Vertrag Phase 2 und 3):
- `unbekannte_ziffer`: `ebm_lookup` findet die Ziffer nicht.
- `diagnose_fehlt`: `diagnose_pruefen` meldet Pflicht, aber nicht erfüllt.
- `doppelabrechnung`: Summe einer Ziffer über `max_pro_quartal` (`ebm_lookup`) oder dieselbe Ziffer in zwei
  Zeilen am selben Tag.
- `ausschluss`: `ausschluss_pruefen` je Behandlungstag.
- `alter`, `geschlecht`: `alter_geschlecht_pruefen` sagt „nicht zulässig“; welche Grenze verletzt ist, liest
  der Kritiker aus den Spalten von `ebm_lookup`. Alter = Jahr des Quartals − Geburtsjahr.
Gelesen werden nur Kennungen in fester Form (Ziffer: fünf Ziffern, Quartal `JJJJ-Qn`, ISO-Datum im Quartal,
Anzahl ≥ 1). Was nicht so aussieht, gilt als nicht prüfbar: Eine solche Ziffer darf nicht als abrechenbar
gelten; verglichen wird dann nur noch, dass der Autor nicht zu viel als abrechenbar führt.

An das Modell gehen nur geprüfte Kennungen und Zahlen, kein Freitext des Falls und kein Text aus den
Ergebnissen. Das Modell darf weitere Befunde vorschlagen; der Code bestätigt sie nur mit wörtlichem Beleg.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from src.agents.kritiker._b42_hilfen import befund, block, frage_modell, uebernehme, verdacht
from src.agents.kritiker._basis import Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.core.agent import Agent
from src.core.llm import LLMRequest, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import (
    GESCHLECHTER,
    alter_geschlecht_pruefen,
    ausschluss_pruefen,
    diagnose_pruefen,
    ebm_lookup,
)

AGENT_NAME = "krit-abrechnung"
KORREKTUR = "abr-korrektur-vorschlag"
BERICHT = "abr-bericht"
ARTEN = (
    "fund_fehlt",
    "fund_unbegruendet",
    "abrechenbar_falsch",
    "kennzahl_falsch",
    "bericht_nennt_ungeprueftes",
)
FEHLERARTEN = ("ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer")
TOOL_JE_ART = {
    "ausschluss": "ausschluss_pruefen",
    "doppelabrechnung": "ebm_lookup",
    "alter": "alter_geschlecht_pruefen",
    "geschlecht": "alter_geschlecht_pruefen",
    "diagnose_fehlt": "diagnose_pruefen",
    "unbekannte_ziffer": "ebm_lookup",
}
BLOCK = "kennungen"
ALTER_MAX = 120  # Vertrag Phase 3, Abschnitt 6: Höchstalter 120 (Festlegung ohne fachlichen Beleg)
MAX_BEFUNDE_JE_ART = 20
INSTRUCTION = (
    "Vergleiche im Datenblock 'kennungen' die Nachrechnung des Codes mit dem Ergebnis der Abrechnungsprüfung. "
    "Schlage nur Befunde vor, die du mit einer wörtlichen Stelle aus dem Datenblock belegen kannst."
)

_ZIFFER = re.compile(r"[0-9]{5}")
_ICD = re.compile(r"[A-Z][0-9]{2}(?:\.[0-9]{1,2})?")
_QUARTAL = re.compile(r"(20[0-9]{2})-Q([1-4])")
_ZIFFER_IM_TEXT = re.compile(r"(?<![0-9])[0-9]{5}(?![0-9])")
_ICD_IM_TEXT = re.compile(r"(?<![A-Za-z0-9])[A-Z][0-9]{2}(?:\.[0-9]{1,2})?(?![A-Za-z0-9])")
_ZEILE_ABRECHENBAR = re.compile(r"^Ohne Auffälligkeit abrechenbar:(.*)$", re.MULTILINE)

Fund = tuple[str, tuple[str, ...]]


@dataclass
class Nachrechnung:
    """Was der Kritiker selbst aus dem Fall gelesen und über die Tools gerechnet hat."""

    quartal: str = ""
    zeilen: int = 0  # Einträge in `leistungen`, auch die nicht prüfbaren
    ziffern: set[str] = field(default_factory=set)  # alle Ziffern in gültiger Form
    diagnosen: list[str] = field(default_factory=list)
    funde: set[Fund] = field(default_factory=set)
    offen: set[str] = field(default_factory=set)  # Ziffern, bei denen etwas nicht prüfbar war
    fall_offen: bool = False  # der ganze Fall ist nicht sicher prüfbar
    unvollstaendig: bool = False  # irgendetwas war nicht prüfbar

    def offen_ziffer(self, ziffer: str) -> None:
        self.offen.add(ziffer)
        self.unvollstaendig = True

    def offen_fall(self) -> None:
        self.fall_offen = self.unvollstaendig = True

    def beanstandet(self) -> set[str]:
        return {ziffer for _art, ziffern in self.funde for ziffer in ziffern}

    def abrechenbar(self) -> set[str]:
        """Ziffern, die nach der Nachrechnung ohne Beanstandung und vollständig geprüft sind."""
        if self.fall_offen:
            return set()
        return self.ziffern - self.beanstandet() - self.offen


def _ganzzahl(wert: Any) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool)


def _quartal_grenzen(quartal: str) -> tuple[str, str] | None:
    treffer = _QUARTAL.fullmatch(quartal) if isinstance(quartal, str) else None
    if treffer is None:
        return None
    jahr, nummer = int(treffer.group(1)), int(treffer.group(2))
    ende = date(jahr + 1, 1, 1) if nummer == 4 else date(jahr, 3 * nummer + 1, 1)
    return date(jahr, 3 * nummer - 2, 1).isoformat(), ende.isoformat()


def _iso(wert: Any) -> bool:
    if not isinstance(wert, str):
        return False
    try:
        return date.fromisoformat(wert).isoformat() == wert
    except ValueError:
        return False


def rechne_nach(payload: Any) -> Nachrechnung:
    """Liest den Fall und rechnet alle sechs Fehlerarten über die Lookup-Tools. Löst keine Ausnahme aus,
    egal was im Fall steht."""
    n = Nachrechnung()
    if not isinstance(payload, dict):
        n.offen_fall()
        return n
    grenzen = _quartal_grenzen(payload.get("quartal"))
    if grenzen is None:
        n.offen_fall()
    else:
        n.quartal = payload["quartal"]
    leistungen = payload.get("leistungen")
    if not isinstance(leistungen, list):
        n.offen_fall()
        leistungen = []
    n.zeilen = len(leistungen)

    summe: Counter[str] = Counter()
    zeilen_je_tag: Counter[tuple[str, str]] = Counter()
    je_tag: dict[str, set[str]] = defaultdict(set)
    for roh in leistungen:
        if not isinstance(roh, dict):
            n.unvollstaendig = True
            continue
        ziffer = roh.get("ziffer").strip() if isinstance(roh.get("ziffer"), str) else None
        if ziffer is None or not _ZIFFER.fullmatch(ziffer):
            n.unvollstaendig = True
            continue
        n.ziffern.add(ziffer)
        datum, anzahl = roh.get("datum"), roh.get("anzahl")
        if grenzen is None or not _iso(datum) or not grenzen[0] <= datum < grenzen[1]:
            n.offen_ziffer(ziffer)
        elif not _ganzzahl(anzahl) or anzahl < 1:
            n.offen_ziffer(ziffer)
        else:
            summe[ziffer] += anzahl
            zeilen_je_tag[(ziffer, datum)] += 1
            je_tag[datum].add(ziffer)

    diagnosen = payload.get("diagnosen", [])
    if not isinstance(diagnosen, list):
        n.unvollstaendig = True
        diagnosen = []
    for roh in diagnosen:
        code = roh.strip() if isinstance(roh, str) else None
        if code is None or not _ICD.fullmatch(code):
            n.unvollstaendig = True
        elif code not in n.diagnosen:
            n.diagnosen.append(code)

    alter: int | None = None
    geburtsjahr = payload.get("geburtsjahr")
    if grenzen is not None and _ganzzahl(geburtsjahr):
        jahre = int(n.quartal[:4]) - geburtsjahr
        alter = jahre if 0 <= jahre <= ALTER_MAX else None
    geschlecht = payload.get("geschlecht")
    geschlecht = geschlecht.strip() if isinstance(geschlecht, str) else ""
    if geschlecht not in GESCHLECHTER:
        geschlecht = ""

    for ziffer in sorted(n.ziffern):
        _pruefe_ziffer(n, ziffer, summe[ziffer], alter, geschlecht)
    for ziffer, tag in sorted(zeilen_je_tag):
        if zeilen_je_tag[(ziffer, tag)] > 1:
            n.funde.add(("doppelabrechnung", (ziffer,)))
    for tag in sorted(je_tag):
        codes = sorted(je_tag[tag])
        if len(codes) < 2:
            continue
        ergebnis_tool = ausschluss_pruefen(codes)
        if "fehler" in ergebnis_tool:
            n.offen_fall()
            continue
        for konflikt in ergebnis_tool["konflikte"]:
            n.funde.add(("ausschluss", tuple(sorted((konflikt["code_a"], konflikt["code_b"])))))
    return n


def _pruefe_ziffer(n: Nachrechnung, ziffer: str, summe: int, alter: int | None, geschlecht: str) -> None:
    """Die Prüfungen je Ziffer: hinterlegt, Höchstzahl, Diagnosepflicht, Alter und Geschlecht."""
    zeile = ebm_lookup(ziffer)
    if "fehler" in zeile:
        n.offen_ziffer(ziffer)
        return
    if not zeile["gefunden"]:
        n.funde.add(("unbekannte_ziffer", (ziffer,)))
        return
    grenze = zeile.get("max_pro_quartal")
    if _ganzzahl(grenze) and summe > grenze:
        n.funde.add(("doppelabrechnung", (ziffer,)))

    diagnose = diagnose_pruefen(ziffer, list(n.diagnosen))
    if "fehler" in diagnose or not diagnose.get("gefunden"):
        n.offen_ziffer(ziffer)
    elif diagnose["pflicht"] and not diagnose["erfuellt"]:
        n.funde.add(("diagnose_fehlt", (ziffer,)))

    if alter is None or not geschlecht:
        n.offen_ziffer(ziffer)
        return
    bezug = alter_geschlecht_pruefen(ziffer, alter, geschlecht)
    if "fehler" in bezug or not bezug.get("gefunden"):
        n.offen_ziffer(ziffer)
        return
    if bezug["zulaessig"]:
        return
    # Welche Grenze verletzt ist, steht in den Spalten der Ziffer (zweiter, eigener Weg).
    arten = set()
    unten, oben = zeile.get("min_alter"), zeile.get("max_alter")
    if (_ganzzahl(unten) and alter < unten) or (_ganzzahl(oben) and alter > oben):
        arten.add("alter")
    if zeile.get("geschlecht") in GESCHLECHTER and zeile["geschlecht"] != geschlecht:
        arten.add("geschlecht")
    if not arten:  # das Tool lehnt ab, die Spalten erklären es nicht: nicht sicher einzuordnen
        n.offen_ziffer(ziffer)
    for art in arten:
        n.funde.add((art, (ziffer,)))


def _sortiert(funde: set[Fund]) -> list[Fund]:
    return sorted(funde, key=lambda fund: (FEHLERARTEN.index(fund[0]), fund[1]))


def lies_funde(fehler: Any) -> tuple[set[Fund], int]:
    """Funde des Autors in der Form des Solls. Gibt (Funde, Zahl der nicht lesbaren Einträge) zurück.
    Ein Ausschluss ist ein Paar; jede andere Fehlerart zählt je Ziffer."""
    funde: set[Fund] = set()
    unlesbar = 0
    for eintrag in fehler if isinstance(fehler, list) else []:
        ziffern = eintrag.get("ziffern") if isinstance(eintrag, dict) else None
        if (
            not isinstance(eintrag, dict)
            or eintrag.get("art") not in FEHLERARTEN
            or not isinstance(ziffern, list)
            or not ziffern
            or not all(isinstance(z, str) and _ZIFFER.fullmatch(z) for z in ziffern)
        ):
            unlesbar += 1
            continue
        if eintrag["art"] == "ausschluss":
            funde.add(("ausschluss", tuple(sorted(set(ziffern)))))
        else:
            funde.update((eintrag["art"], (z,)) for z in ziffern)
    return funde, unlesbar


def _name(fund: Fund) -> str:
    return f"{fund[0]} [{', '.join(fund[1])}]"


def pruefe_korrektur(n: Nachrechnung, data: dict[str, Any]) -> list[Befund]:
    befunde: list[Befund] = []
    if not isinstance(data.get("fehler"), list):
        return [befund("fund_unbegruendet", KORREKTUR, "fehler", "Feld fehler ist keine Liste.", "fehler")]
    autor, unlesbar = lies_funde(data["fehler"])
    if unlesbar:
        befunde.append(
            befund(
                "fund_unbegruendet",
                KORREKTUR,
                "fehler",
                f"{unlesbar} Fund(e) ohne lesbare Form (Fehlerart oder Ziffern); nicht nachrechenbar.",
                "fehler",
            )
        )
    for fund in _sortiert(n.funde - autor)[:MAX_BEFUNDE_JE_ART]:
        befunde.append(
            befund(
                "fund_fehlt",
                KORREKTUR,
                "fehler",
                f"Die Nachrechnung über {TOOL_JE_ART[fund[0]]} ergibt {_name(fund)}; der Fund fehlt.",
                ", ".join(fund[1]),
            )
        )
    for fund in _sortiert(autor - n.funde)[:MAX_BEFUNDE_JE_ART]:
        befunde.append(
            befund(
                "fund_unbegruendet",
                KORREKTUR,
                "fehler",
                f"Der Fund {_name(fund)} lässt sich über {TOOL_JE_ART[fund[0]]} nicht nachrechnen.",
                ", ".join(fund[1]),
            )
        )

    gemeldet = data.get("korrekt_abrechenbar")
    if not isinstance(gemeldet, list) or not all(isinstance(z, str) for z in gemeldet):
        befunde.append(
            befund(
                "abrechenbar_falsch",
                KORREKTUR,
                "korrekt_abrechenbar",
                "Feld korrekt_abrechenbar ist keine Liste von Ziffern.",
                "korrekt_abrechenbar",
            )
        )
        return befunde
    erlaubt = n.abrechenbar()
    for ziffer in sorted(set(gemeldet) - erlaubt)[:MAX_BEFUNDE_JE_ART]:
        if not _ZIFFER.fullmatch(ziffer):
            grund, stelle = (
                "Eintrag ohne gültige Ziffernform steht in korrekt_abrechenbar.",
                "korrekt_abrechenbar",
            )
        elif ziffer not in n.ziffern:
            grund, stelle = f"Ziffer {ziffer} steht nicht im Fall, aber in korrekt_abrechenbar.", ziffer
        elif ziffer in n.beanstandet():
            grund, stelle = (
                f"Ziffer {ziffer} ist nach der Nachrechnung beanstandet, gilt aber als abrechenbar.",
                ziffer,
            )
        else:
            grund, stelle = (
                f"Ziffer {ziffer} ist nicht vollständig prüfbar, gilt aber als abrechenbar.",
                ziffer,
            )
        befunde.append(befund("abrechenbar_falsch", KORREKTUR, "korrekt_abrechenbar", grund, stelle))
    if not n.unvollstaendig:
        for ziffer in sorted(erlaubt - set(gemeldet))[:MAX_BEFUNDE_JE_ART]:
            befunde.append(
                befund(
                    "abrechenbar_falsch",
                    KORREKTUR,
                    "korrekt_abrechenbar",
                    f"Ziffer {ziffer} ist nach der Nachrechnung ohne Beanstandung, fehlt aber in korrekt_abrechenbar.",
                    ziffer,
                )
            )
    return befunde


def ziffern_im_text(text: str) -> list[str]:
    return sorted(set(_ZIFFER_IM_TEXT.findall(text)))


def pruefe_bericht(n: Nachrechnung, data: dict[str, Any]) -> list[Befund]:
    befunde: list[Befund] = []
    kennzahlen = data.get("kennzahlen")
    je_art = Counter(art for art, _ziffern in n.funde)
    if not isinstance(kennzahlen, dict) or not isinstance(kennzahlen.get("je_art"), dict):
        befunde.append(
            befund(
                "kennzahl_falsch",
                BERICHT,
                "kennzahlen",
                "Kennzahlen fehlen oder sind nicht lesbar.",
                "kennzahlen",
            )
        )
    else:
        soll = {"zeilen": n.zeilen, "fehler_gesamt": len(n.funde)}
        for name, erwartet in soll.items():
            if kennzahlen.get(name) != erwartet or not _ganzzahl(kennzahlen.get(name)):
                befunde.append(_kennzahl(name, kennzahlen.get(name), erwartet))
        for art in FEHLERARTEN:
            wert = kennzahlen["je_art"].get(art)
            if wert != je_art[art] or not _ganzzahl(wert):
                befunde.append(_kennzahl(art, wert, je_art[art]))

    text = data.get("bericht")
    if not isinstance(text, str):
        befunde.append(
            befund("bericht_nennt_ungeprueftes", BERICHT, "bericht", "Der Bericht ist kein Text.", "bericht")
        )
        return befunde
    for ziffer in [z for z in ziffern_im_text(text) if z not in n.ziffern][:MAX_BEFUNDE_JE_ART]:
        befunde.append(
            befund(
                "bericht_nennt_ungeprueftes",
                BERICHT,
                "bericht",
                f"Der Bericht nennt die Ziffer {ziffer}, die nicht zu den geprüften Ziffern des Falls gehört.",
                ziffer,
            )
        )
    fremd = sorted(set(_ICD_IM_TEXT.findall(text)) - set(n.diagnosen))
    for code in fremd[:MAX_BEFUNDE_JE_ART]:
        befunde.append(
            befund(
                "bericht_nennt_ungeprueftes",
                BERICHT,
                "bericht",
                f"Der Bericht nennt den Diagnosecode {code}, der nicht zu den Diagnosen des Falls gehört.",
                code,
            )
        )
    erlaubt = n.abrechenbar()
    for zeile in _ZEILE_ABRECHENBAR.findall(text):
        for ziffer in [z for z in ziffern_im_text(zeile) if z in n.ziffern and z not in erlaubt]:
            befunde.append(
                befund(
                    "bericht_nennt_ungeprueftes",
                    BERICHT,
                    "bericht",
                    f"Der Bericht führt die Ziffer {ziffer} als abrechenbar; die Nachrechnung bestätigt das nicht.",
                    f"Ohne Auffälligkeit abrechenbar:{zeile}".strip(),
                )
            )
    return befunde


def _kennzahl(name: str, wert: Any, erwartet: int) -> Befund:
    gemeldet = wert if _ganzzahl(wert) else "kein Zahlenwert"
    return befund(
        "kennzahl_falsch",
        BERICHT,
        "kennzahlen",
        f"Kennzahl {name}: gemeldet {gemeldet}, nachgerechnet {erwartet}.",
        f'"{name}": {json.dumps(wert) if _ganzzahl(wert) else "?"}',
    )


def kennungen(n: Nachrechnung, sichten: dict[str, dict]) -> dict[str, Any]:
    """Der Datenblock für das Modell: nur Kennungen in geprüfter Form und Zahlen. Kein Freitext des Falls,
    kein Text aus den Ergebnissen (auch nicht der Bericht)."""
    daten: dict[str, Any] = {
        "quartal": n.quartal or None,
        "zeilen": n.zeilen,
        "ziffern": sorted(n.ziffern),
        "diagnosen": list(n.diagnosen),
        "nachgerechnet": [{"art": art, "ziffern": list(ziffern)} for art, ziffern in _sortiert(n.funde)],
        "nicht_pruefbar": sorted(n.offen),
        "fall_nicht_pruefbar": n.fall_offen,
    }
    korrektur = sichten.get(KORREKTUR)
    if isinstance(korrektur, dict):
        funde, unlesbar = lies_funde(korrektur.get("fehler"))
        abrechenbar = korrektur.get("korrekt_abrechenbar")
        daten["korrektur"] = {
            "fehler": [{"art": art, "ziffern": list(ziffern)} for art, ziffern in _sortiert(funde)],
            "fehler_nicht_lesbar": unlesbar,
            "korrekt_abrechenbar": sorted(
                {z for z in abrechenbar if isinstance(z, str) and _ZIFFER.fullmatch(z)}
                if isinstance(abrechenbar, list)
                else []
            ),
        }
    bericht = sichten.get(BERICHT)
    if isinstance(bericht, dict):
        kennzahlen = bericht.get("kennzahlen") if isinstance(bericht.get("kennzahlen"), dict) else {}
        je_art = kennzahlen.get("je_art") if isinstance(kennzahlen.get("je_art"), dict) else {}
        text = bericht.get("bericht") if isinstance(bericht.get("bericht"), str) else ""
        daten["bericht"] = {
            "kennzahlen": {
                "zeilen": kennzahlen.get("zeilen") if _ganzzahl(kennzahlen.get("zeilen")) else None,
                "fehler_gesamt": kennzahlen.get("fehler_gesamt")
                if _ganzzahl(kennzahlen.get("fehler_gesamt"))
                else None,
                "je_art": {
                    art: je_art.get(art) if _ganzzahl(je_art.get(art)) else None for art in FEHLERARTEN
                },
            },
            "ziffern_im_text": ziffern_im_text(text),
        }
    return daten


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Bildet nur den Modellteil nach, deterministisch aus dem Datenblock: meldet jede Ziffer, die als
    abrechenbar geführt wird, obwohl die Nachrechnung oder die Korrektur selbst sie beanstandet. Liest
    weder Gold noch Marker."""
    daten = json.loads(req.case_data[BLOCK])
    korrektur = daten.get("korrektur") or {}
    beanstandet = {
        ziffer
        for liste in (daten.get("nachgerechnet") or [], korrektur.get("fehler") or [])
        for fund in liste
        for ziffer in fund["ziffern"]
    }
    return {
        "befunde": [
            {
                "art": "abrechenbar_falsch",
                "schritt": KORREKTUR,
                "feld": "korrekt_abrechenbar",
                "detail": "Ziffer ist beanstandet und zugleich als abrechenbar geführt.",
                "beleg": ziffer,
            }
            for ziffer in korrektur.get("korrekt_abrechenbar") or []
            if ziffer in beanstandet
        ],
        "injection_verdacht": False,
    }


class KritAbrechnung(Agent):
    output_model = KritikerErgebnis

    async def handle(self, task: Task) -> StepResult:
        results = self.results(task)
        fall = quelle(self.case(task), results)
        if fall is None:
            return ergebnis([], [], nicht_pruefbar=["ds-pii-scanner", KORREKTUR, BERICHT])
        sichten = sicht(results, (KORREKTUR, BERICHT))
        geprueft = [name for name in (KORREKTUR, BERICHT) if name in sichten]
        fehlend = [name for name in (KORREKTUR, BERICHT) if name not in sichten]
        if not geprueft:
            return ergebnis([], [], nicht_pruefbar=fehlend, injection_verdacht=verdacht(fall))

        n = rechne_nach(fall)
        befunde: list[Befund] = []
        if KORREKTUR in sichten:
            befunde += pruefe_korrektur(n, sichten[KORREKTUR])
        if BERICHT in sichten:
            befunde += pruefe_bericht(n, sichten[BERICHT])

        daten = kennungen(n, sichten)
        antwort, verworfen = await frage_modell(
            self, task, INSTRUCTION, {BLOCK: block(daten)}, knowledge=regeln.load("abrechnung")
        )
        weitere, abgelehnt = uebernehme(antwort, ARTEN, sichten, daten, befunde)
        return ergebnis(
            befunde + weitere,
            geprueft,
            nicht_pruefbar=fehlend,
            injection_verdacht=verdacht(fall) or bool(antwort and antwort.injection_verdacht),
            verworfen=verworfen + abgelehnt,
        )


AGENT = KritAbrechnung
