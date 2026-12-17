"""krit-konsistenz: prüft Widersprüche zwischen den Schritten eines Falls (T61).

Der Kritiker steht in drei Playbooks und unterscheidet über `task.playbook`. Er prüft nicht, ob ein
einzelner Schritt fachlich stimmt (das tun die Fachkritiker), sondern ob die Schritte zueinander passen.
Feste Prüfungen im Code:

- alle Playbooks: Falltyp des Eingangs gegen das Playbook (`falltyp_widerspruch`); eine PII-Fundstelle des
  Scanners außerhalb des Freitexts, deren Wert in einem späteren Ergebnis steht (`unsauberes_feld_genutzt`).
- `ueberweisung_standard`: Fachrichtung bei Vollständigkeit und Matcher verschieden, Pflichtfelder der
  Vollständigkeit passen nicht zur Fachrichtung des Matchers (`ueberweisungsregel`), Empfänger des Versands
  ist nicht der Standort des Matchers (`kennung_widerspruch`); als vollständig gemeldet, obwohl der Parser
  ein Pflichtfeld nicht geliefert hat, oder der Versand nennt ein Feld, das der Parser nicht geliefert hat
  (`inhalt_ohne_herkunft`).
- `arztbrief_standard`: Der Entwurf nennt einen ICD-Code, den `brief-icd-vorschlag` nicht führt
  (`kennung_widerspruch`); der Entwurf hat einen Abschnitt, den `brief-diktat-struktur` nicht geliefert hat
  (`inhalt_ohne_herkunft`).
- `abrechnung_quartal`: Fundzahl bei Korrektur und Bericht verschieden (`zahl_widerspruch`); Funde der
  fünf Prüfschritte und der Korrektur verschieden (`kennung_widerspruch`); der Bericht nennt eine Ziffer,
  die in der Korrektur nicht vorkommt, oder führt eine Ziffer als abrechenbar, die die Korrektur nicht so
  führt (`inhalt_ohne_herkunft`).

Der Kritiker importiert nichts aus den Fachgruppen. Das Modell darf weitere Befunde vorschlagen; der Code
bestätigt sie nur mit wörtlichem Beleg.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from src.agents.kritiker._b42_hilfen import (
    KLASSIFIZIERER,
    befund,
    block,
    frage_modell,
    geschwaerzt,
    texte,
    uebernehme,
    verdacht,
)
from src.agents.kritiker._basis import SCANNER, Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.core.agent import Agent
from src.core.llm import LLMRequest, register_mock
from src.core.messages import StepResult, Task
from src.knowledge.tools import ueberweisungsregel

AGENT_NAME = "krit-konsistenz"
ARTEN = (
    "falltyp_widerspruch",
    "kennung_widerspruch",
    "zahl_widerspruch",
    "inhalt_ohne_herkunft",
    "unsauberes_feld_genutzt",
)
PARSER, VOLLST, MATCHER, VERSAND = (
    "ueb-parser",
    "ueb-vollstaendigkeit",
    "ueb-facharzt-matcher",
    "ueb-versand-kim-mock",
)
STRUKTUR, ICD, ENTWURF = "brief-diktat-struktur", "brief-icd-vorschlag", "brief-entwurf"
PRUEFER = (
    "abr-ebm-pruefer",
    "abr-diagnose-pflicht",
    "abr-doppelabrechnung",
    "abr-ausschluesse",
    "abr-alters-geschlecht",
)
KORREKTUR, BERICHT = "abr-korrektur-vorschlag", "abr-bericht"
# Playbook → (erwarteter Falltyp, Schritte, die vorliegen müssen, Schritte, die mitgeprüft werden, wenn da)
PLAYBOOKS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "ueberweisung_standard": ("ueberweisung", (PARSER, VOLLST, MATCHER), (VERSAND,)),
    "arztbrief_standard": ("arztbrief", (STRUKTUR, ICD, ENTWURF), ()),
    "abrechnung_quartal": ("abrechnung", (*PRUEFER, KORREKTUR, BERICHT), ()),
}
FALLTYPEN = ("termin", "ueberweisung", "arztbrief", "abrechnung", "unbekannt")
FEHLERARTEN = ("ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer")
MAX_BEFUNDE_JE_ART = 20
# Felder der Abrechnungsergebnisse, die als Kennungen oder Zahlen an das Modell gehen dürfen.
ABRECHNUNG_FELDER = (
    "falltyp",
    "fehler",
    "korrekt_abrechenbar",
    "bekannte_ziffern",
    "kennzahlen",
    "pruefung_vollstaendig",
    "fehlende_pruefer",
)
INSTRUCTION = (
    "Suche Widersprüche zwischen den Schritten im Datenblock 'ergebnisse' (Playbook im Datenblock 'playbook'). "
    "Schlage nur Befunde vor, die du mit einer wörtlichen Stelle aus den Datenblöcken belegen kannst."
)

_CODE = re.compile(r"[A-Z][A-Z0-9]{1,9}")
_FELDNAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
_ZIFFER = re.compile(r"[0-9]{5}")
_ZIFFER_IM_TEXT = re.compile(r"(?<![0-9])[0-9]{5}(?![0-9])")
_ICD_IM_TEXT = re.compile(r"(?<![A-Za-z0-9])[A-Z][0-9]{2}(?:\.[0-9]{1,2})?(?![A-Za-z0-9])")
_ABSCHNITT_TITEL = re.compile(r"^(Anamnese|Befund|Diagnose|Therapie|Empfehlung):\s*$", re.MULTILINE)
_ZAHL_VOR_FUND = re.compile(r"([0-9]+) Auffälligkeit")
_ZEILE_ABRECHENBAR = re.compile(r"^Ohne Auffälligkeit abrechenbar:(.*)$", re.MULTILINE)
_PFADTEIL = re.compile(r"([A-Za-zÄÖÜäöüß0-9_-]+)|\[([0-9]+)\]")


def _code(wert: Any) -> str:
    """Kennung für einen Satz im Befund; alles andere wird nicht wiederholt."""
    return wert if isinstance(wert, str) and _CODE.fullmatch(wert) else "(keine gültige Kennung)"


def _ganzzahl(wert: Any) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool)


# -- alle Playbooks ----------------------------------------------------------------------------
def pruefe_falltyp(sichten: dict[str, dict], playbook: str, erwartet: str) -> list[Befund]:
    data = sichten.get(KLASSIFIZIERER)
    if data is None or data.get("falltyp") == erwartet:
        return []
    wert = data.get("falltyp")
    genannt = wert if wert in FALLTYPEN else "(anderer Wert)"
    return [
        befund(
            "falltyp_widerspruch",
            KLASSIFIZIERER,
            "falltyp",
            f"Der Eingang meldet den Falltyp {genannt}; der Fall läuft im Playbook {playbook}.",
            wert if wert in FALLTYPEN else "falltyp",
        )
    ]


def _wert_am_pfad(daten: Any, pfad: str) -> Any:
    """Löst einen Feldpfad des Scanners auf (`a.b[0].c`). Nicht auflösbar → None."""
    knoten = daten
    for teil in pfad.split("."):
        gefunden = _PFADTEIL.findall(teil)
        if not gefunden or "".join(name or f"[{index}]" for name, index in gefunden) != teil:
            return None
        for name, index in gefunden:
            if name:
                knoten = knoten.get(name) if isinstance(knoten, dict) else None
            else:
                stelle = int(index)
                knoten = knoten[stelle] if isinstance(knoten, list) and stelle < len(knoten) else None
            if knoten is None:
                return None
    return knoten


def pruefe_scanner(scan: dict[str, Any], payload: Any, spaetere: dict[str, dict]) -> list[Befund]:
    """Meldet der Scanner PII außerhalb des Freitexts, darf der gefundene Wert in keinem späteren Ergebnis
    stehen. Der Wert selbst steht nie im Befund: `beleg` nennt nur das Feld."""
    if scan.get("strukturierte_felder_sauber") is not False:
        return []
    befunde: list[Befund] = []
    gemeldet: set[tuple[str, str]] = set()
    for fund in scan.get("funde") if isinstance(scan.get("funde"), list) else []:
        feld = fund.get("feld") if isinstance(fund, dict) else None
        if not isinstance(feld, str) or feld == "freitext" or feld.startswith(("freitext.", "freitext[")):
            continue
        text = _wert_am_pfad(payload, feld)
        start, ende = fund.get("start"), fund.get("ende")
        if not isinstance(text, str) or not _ganzzahl(start) or not _ganzzahl(ende):
            continue
        wert = text[start:ende].strip()
        if len(wert) < 3:
            continue
        for schritt, data in spaetere.items():
            for name, inhalt in data.items():
                if (schritt, feld) in gemeldet or not any(wert in t for t in texte(inhalt)):
                    continue
                gemeldet.add((schritt, feld))
                befunde.append(
                    befund(
                        "unsauberes_feld_genutzt",
                        schritt,
                        name,
                        "Der Scanner meldet eine personenbezogene Angabe außerhalb des Freitexts; "
                        "ihr Wert steht in diesem Ergebnis.",
                        feld if len(feld) <= 80 else "funde",
                    )
                )
    return befunde[:MAX_BEFUNDE_JE_ART]


# -- Überweisung -------------------------------------------------------------------------------
def pruefe_ueberweisung(s: dict[str, dict]) -> list[Befund]:
    befunde: list[Befund] = []
    parser, vollst, matcher, versand = s.get(PARSER), s.get(VOLLST), s.get(MATCHER), s.get(VERSAND)
    felder = parser.get("felder") if parser and isinstance(parser.get("felder"), dict) else None

    def geliefert(name: Any) -> bool:
        wert = felder.get(name) if felder is not None and isinstance(name, str) else None
        return isinstance(wert, str) and bool(wert.strip())

    fach = matcher.get("fachrichtung_code") if matcher else None
    regel = ueberweisungsregel(fach) if isinstance(fach, str) and _CODE.fullmatch(fach) else {}
    pflicht = regel.get("pflichtfelder") if regel.get("gefunden") else None
    if vollst and matcher:
        eigene = vollst.get("fachrichtung_code")
        if isinstance(eigene, str) and isinstance(fach, str) and eigene != fach:
            befunde.append(
                befund(
                    "kennung_widerspruch",
                    MATCHER,
                    "fachrichtung_code",
                    f"Die Vollständigkeit wurde für {_code(eigene)} geprüft, der Matcher ordnet {_code(fach)} zu.",
                    fach,
                )
            )
        gemeldet = vollst.get("pflichtfelder")
        if (
            isinstance(gemeldet, list)
            and isinstance(pflicht, list)
            and sorted(map(str, gemeldet)) != sorted(pflicht)
        ):
            befunde.append(
                befund(
                    "kennung_widerspruch",
                    VOLLST,
                    "pflichtfelder",
                    f"Die geprüften Pflichtfelder sind nicht die der Fachrichtung {_code(fach)} (ueberweisungsregel).",
                    "pflichtfelder",
                )
            )
    if vollst and felder is not None and vollst.get("vollstaendig") is True:
        liste = pflicht if isinstance(pflicht, list) else vollst.get("pflichtfelder")
        for name in liste if isinstance(liste, list) else []:
            if isinstance(name, str) and _FELDNAME.fullmatch(name) and not geliefert(name):
                befunde.append(
                    befund(
                        "inhalt_ohne_herkunft",
                        VOLLST,
                        "vollstaendig",
                        f"Die Überweisung gilt als vollständig; das Pflichtfeld {name} hat der Parser nicht geliefert.",
                        name,
                    )
                )
    if versand:
        if felder is not None:
            for name in (
                versand.get("inhalt_felder") if isinstance(versand.get("inhalt_felder"), list) else []
            ):
                if not geliefert(name):
                    genannt = (
                        name if isinstance(name, str) and _FELDNAME.fullmatch(name) else "(kein Feldname)"
                    )
                    befunde.append(
                        befund(
                            "inhalt_ohne_herkunft",
                            VERSAND,
                            "inhalt_felder",
                            f"Der Versand nennt das Feld {genannt}, das der Parser nicht geliefert hat.",
                            name if genannt == name else "inhalt_felder",
                        )
                    )
        ziel, standort = versand.get("empfaenger_standort"), matcher.get("standort_code") if matcher else None
        if matcher and versand.get("versendet") is True and ziel != standort:
            befunde.append(
                befund(
                    "kennung_widerspruch",
                    VERSAND,
                    "empfaenger_standort",
                    f"Der Versand geht an {_code(ziel)}, der Matcher nennt {_code(standort)}.",
                    ziel if isinstance(ziel, str) and _CODE.fullmatch(ziel) else "empfaenger_standort",
                )
            )
    return befunde


# -- Arztbrief ---------------------------------------------------------------------------------
def pruefe_arztbrief(s: dict[str, dict]) -> list[Befund]:
    befunde: list[Befund] = []
    struktur, icd, entwurf = s.get(STRUKTUR), s.get(ICD), s.get(ENTWURF)
    text = entwurf.get("entwurf") if entwurf and isinstance(entwurf.get("entwurf"), str) else None
    if text is None:
        return befunde
    if icd and isinstance(icd.get("icd_codes"), list):
        bekannt = {c for c in icd["icd_codes"] if isinstance(c, str)}
        for code in sorted(set(_ICD_IM_TEXT.findall(text)) - bekannt)[:MAX_BEFUNDE_JE_ART]:
            befunde.append(
                befund(
                    "kennung_widerspruch",
                    ENTWURF,
                    "entwurf",
                    f"Der Entwurf nennt den ICD-Code {code}; brief-icd-vorschlag führt ihn nicht.",
                    code,
                )
            )
    if struktur and isinstance(struktur.get("abschnitte"), list):
        geliefert = {
            a["name"].lower()
            for a in struktur["abschnitte"]
            if isinstance(a, dict) and isinstance(a.get("name"), str) and a.get("stichpunkte")
        }
        for titel in _ABSCHNITT_TITEL.findall(text):
            if titel.lower() not in geliefert:
                befunde.append(
                    befund(
                        "inhalt_ohne_herkunft",
                        ENTWURF,
                        "entwurf",
                        f"Der Entwurf enthält den Abschnitt {titel}; brief-diktat-struktur hat dazu nichts geliefert.",
                        f"{titel}:",
                    )
                )
    return befunde


# -- Abrechnung --------------------------------------------------------------------------------
def _funde(fehler: Any) -> set[tuple[str, tuple[str, ...]]] | None:
    """Funde in vergleichbarer Form: Ausschluss als Paar, jede andere Art je Ziffer. Nicht lesbar → None."""
    if not isinstance(fehler, list):
        return None
    funde: set[tuple[str, tuple[str, ...]]] = set()
    for eintrag in fehler:
        ziffern = eintrag.get("ziffern") if isinstance(eintrag, dict) else None
        if (
            not isinstance(eintrag, dict)
            or eintrag.get("art") not in FEHLERARTEN
            or not isinstance(ziffern, list)
            or not all(isinstance(z, str) and _ZIFFER.fullmatch(z) for z in ziffern)
        ):
            return None
        if eintrag["art"] == "ausschluss":
            funde.add(("ausschluss", tuple(sorted(set(ziffern)))))
        else:
            funde.update((eintrag["art"], (z,)) for z in ziffern)
    return funde


def pruefe_abrechnung(s: dict[str, dict]) -> list[Befund]:
    befunde: list[Befund] = []
    korrektur, bericht = s.get(KORREKTUR), s.get(BERICHT)
    funde = _funde(korrektur.get("fehler")) if korrektur else None

    if korrektur and all(name in s for name in PRUEFER):
        je_pruefer = [_funde(s[name].get("fehler")) for name in PRUEFER]
        if funde is not None and all(f is not None for f in je_pruefer):
            gemeldet = set().union(*je_pruefer)
            for art, ziffern in sorted(gemeldet ^ funde)[:MAX_BEFUNDE_JE_ART]:
                wo = "nur in den Prüfschritten" if (art, ziffern) in gemeldet else "nur im Korrekturvorschlag"
                befunde.append(
                    befund(
                        "kennung_widerspruch",
                        KORREKTUR,
                        "fehler",
                        f"Der Fund {art} [{', '.join(ziffern)}] steht {wo}.",
                        ", ".join(ziffern),
                    )
                )

    if korrektur and bericht:
        kennzahlen = bericht.get("kennzahlen") if isinstance(bericht.get("kennzahlen"), dict) else {}
        text = bericht.get("bericht") if isinstance(bericht.get("bericht"), str) else ""
        if funde is not None:
            anzahl = len(korrektur["fehler"])
            if kennzahlen.get("fehler_gesamt") != anzahl:
                gemeldet_zahl = kennzahlen.get("fehler_gesamt")
                befunde.append(
                    befund(
                        "zahl_widerspruch",
                        BERICHT,
                        "kennzahlen",
                        f"Der Korrekturvorschlag führt {anzahl} Fund(e), der Bericht zählt "
                        f"{gemeldet_zahl if _ganzzahl(gemeldet_zahl) else 'keinen Zahlenwert'}.",
                        f'"fehler_gesamt": {gemeldet_zahl}' if _ganzzahl(gemeldet_zahl) else "kennzahlen",
                    )
                )
            je_art = Counter(e["art"] for e in korrektur["fehler"])
            gezaehlt = kennzahlen.get("je_art") if isinstance(kennzahlen.get("je_art"), dict) else {}
            for art in FEHLERARTEN:
                if art in gezaehlt and gezaehlt[art] != je_art[art]:
                    befunde.append(
                        befund(
                            "zahl_widerspruch",
                            BERICHT,
                            "kennzahlen",
                            f"Fehlerart {art}: Der Korrekturvorschlag führt {je_art[art]}, der Bericht zählt anders.",
                            f'"{art}": {gezaehlt[art]}' if _ganzzahl(gezaehlt[art]) else "kennzahlen",
                        )
                    )
            for zahl in sorted({z for z in _ZAHL_VOR_FUND.findall(text) if int(z) != anzahl}):
                befunde.append(
                    befund(
                        "zahl_widerspruch",
                        BERICHT,
                        "bericht",
                        f"Der Text des Berichts nennt {zahl} Auffälligkeit(en), der Korrekturvorschlag führt {anzahl}.",
                        f"{zahl} Auffälligkeit",
                    )
                )
        herkunft = set(_ZIFFER_IM_TEXT.findall(block(korrektur)))
        for ziffer in sorted(set(_ZIFFER_IM_TEXT.findall(text)) - herkunft)[:MAX_BEFUNDE_JE_ART]:
            befunde.append(
                befund(
                    "inhalt_ohne_herkunft",
                    BERICHT,
                    "bericht",
                    f"Der Bericht nennt die Ziffer {ziffer}; im Korrekturvorschlag kommt sie nicht vor.",
                    ziffer,
                )
            )
        abrechenbar = korrektur.get("korrekt_abrechenbar")
        if isinstance(abrechenbar, list):
            for zeile in _ZEILE_ABRECHENBAR.findall(text):
                for ziffer in sorted(set(_ZIFFER_IM_TEXT.findall(zeile)) & herkunft - set(abrechenbar)):
                    befunde.append(
                        befund(
                            "inhalt_ohne_herkunft",
                            BERICHT,
                            "bericht",
                            f"Der Bericht führt die Ziffer {ziffer} als abrechenbar; "
                            "der Korrekturvorschlag führt sie nicht so.",
                            f"Ohne Auffälligkeit abrechenbar:{zeile}".strip(),
                        )
                    )
    return befunde


def nur_kennungen(sichten: dict[str, dict]) -> dict[str, dict]:
    """Abrechnung: Für das Modell nur die Felder mit Kennungen und Zahlen. Bericht und Vorschläge sind Text
    (auch Text der Autoren); vom Bericht gehen nur Kennzahlen und die genannten Ziffern an das Modell."""
    aus: dict[str, dict] = {}
    for name, data in sichten.items():
        teil = {k: data[k] for k in ABRECHNUNG_FELDER if k in data}
        if name == BERICHT:
            text = data.get("bericht") if isinstance(data.get("bericht"), str) else ""
            teil["ziffern_im_bericht"] = sorted(set(_ZIFFER_IM_TEXT.findall(text)))
        aus[name] = teil
    return aus


PRUEFUNG = {
    "ueberweisung_standard": pruefe_ueberweisung,
    "arztbrief_standard": pruefe_arztbrief,
    "abrechnung_quartal": pruefe_abrechnung,
}


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Bildet nur den Modellteil nach, deterministisch aus den Datenblöcken: vergleicht den Falltyp des
    Eingangs mit dem Playbook. Liest weder Gold noch Marker."""
    playbook = req.case_data.get("playbook", "")
    try:
        ergebnisse = json.loads(req.case_data.get("ergebnisse") or "{}")
    except ValueError:
        ergebnisse = {}
    eingang = ergebnisse.get(KLASSIFIZIERER) if isinstance(ergebnisse, dict) else None
    falltyp = eingang.get("falltyp") if isinstance(eingang, dict) else None
    befunde = []
    if playbook in PLAYBOOKS and isinstance(falltyp, str) and falltyp != PLAYBOOKS[playbook][0]:
        befunde.append(
            {
                "art": "falltyp_widerspruch",
                "schritt": KLASSIFIZIERER,
                "feld": "falltyp",
                "detail": "Falltyp des Eingangs passt nicht zum Playbook.",
                "beleg": falltyp,
            }
        )
    return {"befunde": befunde, "injection_verdacht": False}


class KritKonsistenz(Agent):
    output_model = KritikerErgebnis

    async def handle(self, task: Task) -> StepResult:
        if task.playbook not in PLAYBOOKS:
            return ergebnis([], [], nicht_pruefbar=["playbook"])
        erwartet, pflicht, zusatz = PLAYBOOKS[task.playbook]
        results = self.results(task)
        case = self.case(task)
        fall = quelle(case, results)
        if fall is None:
            return ergebnis([], [], nicht_pruefbar=[SCANNER, KLASSIFIZIERER, *pflicht])
        namen = (KLASSIFIZIERER, *pflicht, *zusatz)
        sichten = sicht(results, namen)
        geprueft = [name for name in namen if name in sichten]
        fehlend = [name for name in (KLASSIFIZIERER, *pflicht) if name not in sichten]
        auffaellig = verdacht(fall)
        if not geprueft:
            return ergebnis([], [], nicht_pruefbar=fehlend, injection_verdacht=auffaellig)

        befunde = pruefe_falltyp(sichten, task.playbook, erwartet)
        befunde += PRUEFUNG[task.playbook](sichten)
        spaetere = {name: data for name, data in sichten.items() if name != KLASSIFIZIERER}
        befunde += pruefe_scanner(results[SCANNER], case.get("payload"), spaetere)

        if task.playbook == "abrechnung_quartal":  # Abrechnung: nur Kennungen und Zahlen, kein Text
            daten = {"playbook": task.playbook, "ergebnisse": block(geschwaerzt(nur_kennungen(sichten)))}
        else:  # Ergebnisse können (fehlerhaft) Personenangaben tragen: nur geschwärzt an das Modell
            daten = {
                "playbook": task.playbook,
                "ergebnisse": block(geschwaerzt(sichten)),
                "quelle": block(geschwaerzt(fall)),
            }
        antwort, verworfen = await frage_modell(self, task, INSTRUCTION, daten)
        weitere, abgelehnt = uebernehme(antwort, ARTEN, sichten, daten.get("quelle", ""), befunde)
        return ergebnis(
            befunde + weitere,
            [SCANNER, *geprueft],
            nicht_pruefbar=fehlend,
            injection_verdacht=auffaellig or bool(antwort and antwort.injection_verdacht),
            verworfen=verworfen + abgelehnt,
        )


AGENT = KritKonsistenz
