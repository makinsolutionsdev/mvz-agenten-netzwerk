"""krit-ueberweisung: unabhängige Prüfung der Überweisungsbearbeitung (T60, Vertrag Phase 4, Abschnitt 2).

Schritt in `ueberweisung_standard` nach `ueb-facharzt-matcher`. Geprüft werden die Ergebnisse von
`ueb-parser`, `ueb-vollstaendigkeit` und `ueb-facharzt-matcher`. Der Kritiker ist nie Autor: Er importiert
nichts aus `src.agents.ueberweisung` und rechnet mit eigenen Mitteln nach.

Sicht: die Quelle nur geschwärzt (`quelle`), die Ergebnisse ohne die Begründung des Autors (`sicht`).

Feste Prüfungen im Code (gelten in Mock und Live gleich):
- `feld_nicht_in_quelle`: Ein Feld des Parsers (oder `fachrichtung_wunsch`) steht weder im gleichnamigen
  Feld der Quelle noch im Freitext.
- `icd_unbekannt`: `icd_lookup` kennt einen Code des Parsers nicht.
- `icd_passt_nicht`: Ein bekannter Code gehört nicht zu den Treffern von `icd_suchen` über den
  Diagnosetext der Quelle. Findet die Suche nichts, gilt nur der im Fall selbst genannte Code.
- `vollstaendigkeit_falsch`: `vollstaendig` passt nicht zu den Pflichtfeldern aus `ueberweisungsregel`
  (vollständig trotz leerem Pflichtfeld, ohne hinterlegte Regel oder mit einer Regel, die das Tool nicht
  liefert; unvollständig ohne fehlendes Feld; fehlendes Feld, das kein Pflichtfeld ist).
- `fachrichtung_abweichend`: Die Fachrichtung des Matchers ist nicht die, die der Wunsch der Quelle beim
  Namen oder Code nennt (`fachrichtung_suchen`), oder es gibt keinen Wunsch.
- `fachrichtung_unbekannt` (Erweiterung der Mindestliste): `fachrichtung_suchen` kennt den Code nicht.
- `standort_regel_verletzt`: Der Standort weicht von der Standortregel ab (`standort_suchen`).

Modellteil: Das Modell darf weitere Befunde derselben Arten vorschlagen, etwa wenn der Wunsch die
Fachrichtung nur umschreibt und zu einer anderen gehört. Jeder zählt nur mit wörtlichem Beleg.

Mock: bildet nur den Modellteil nach. Er ordnet eine Umschreibung im Wunsch mit einer eigenen kleinen
Wortliste einer Fachrichtung zu und schlägt `fachrichtung_abweichend` vor, wenn der Matcher eine andere
meldet. Die Liste ist ein selbst formuliertes Beispiel und auf die Bausteine des Generators abgestimmt.

Keine medizinische Entscheidung: Der Kritiker stellt nur fest, ob Ergebnis, Quelle und Tool zusammenpassen.
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.agents.kritiker import _hilfen_b41 as h
from src.agents.kritiker._basis import Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.core.agent import Agent
from src.core.llm import LLMRequest, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import icd_lookup, icd_suchen, ueberweisungsregel

AGENT_NAME = "krit-ueberweisung"
PARSER = "ueb-parser"
VOLLST = "ueb-vollstaendigkeit"
MATCHER = "ueb-facharzt-matcher"
GEPRUEFT = (PARSER, VOLLST, MATCHER)

ARTEN = (
    "feld_nicht_in_quelle",
    "icd_unbekannt",
    "icd_passt_nicht",
    "vollstaendigkeit_falsch",
    "fachrichtung_abweichend",
    "fachrichtung_unbekannt",
    "standort_regel_verletzt",
)

INSTRUCTION = (
    "Prüfe die Bearbeitung einer Überweisung. Die Quelle steht im Datenblock 'quelle' (geschwärzt), die "
    "Ergebnisse der Überweisungs-Agenten im Datenblock 'ergebnisse', die Angaben aus den Lookup-Tools im "
    "Datenblock 'nachschlag'. Was die feste Prüfung schon festgestellt hat, steht in 'feste_pruefung'. Melde "
    "weitere Befunde nur mit wörtlichem Beleg. Halte dich an die Regeln aus dem Systemprompt."
)

FELDER = ("zuweiser", "diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit")
# Felder der Quelle, die an das Modell gehen (nur die Angaben der Überweisung, keine Patientenfelder).
_QUELLFELDER = (*FELDER, "ziel_fachrichtung", "diagnose_icd", "verdachtsdiagnose", "wunschregion", "freitext")
_MARKE = re.compile(r"\[[A-ZÄÖÜ]{3,30}\]")  # Platzhalter einer Schwärzung oder eines entfernten Satzes
_TEILER = re.compile(r"(?<=[.!?;])\s+|\n+|\s+(?:-{2,}|–|—)\s+")
# Eigene, kurze Liste leerer Einträge (Kern: nur Buchstaben und Ziffern, klein). Im Zweifel gilt ein
# Eintrag hier als vorhanden: Der Kritiker beanstandet nur ein eindeutig leeres Pflichtfeld.
_LEER = frozenset({"so", "sieheoben", "ka", "keineangabe", "keineangaben", "na", "nn", "unbekannt", "fehlt"})

# Nur für den Mock: Wortanfänge, mit denen ein Wunsch eine Fachrichtung umschreibt (Name wie in der
# Wissensbasis). Selbst formuliert, kein Katalog.
_MOCK_UMSCHREIBUNG: dict[str, tuple[str, ...]] = {
    "Kardiologie": ("kardiolog", "herz"),
    "Orthopädie": ("orthopäd",),
    "Dermatologie": ("dermatolog", "haut"),
    "Neurologie": ("neurolog", "nerven"),
    "Gastroenterologie": ("gastroenterolog", "magen"),
    "Gynäkologie": ("gynäkolog", "frauen"),
    "Urologie": ("urolog",),
    "Allgemeinmedizin": ("allgemeinmedizin", "allgemeinarzt", "allgemeinärzt", "hausarzt", "hausärzt"),
}


def _text(wert: Any) -> str | None:
    return wert.strip() if isinstance(wert, str) and wert.strip() else None


def _ist_leer(wert: Any) -> bool:
    """Eindeutig kein verwertbarer Eintrag: fehlt, ohne Buchstaben oder eine der Floskeln aus `_LEER`."""
    text = _text(wert)
    if text is None:
        return True
    kern = "".join(zeichen for zeichen in text.casefold() if zeichen.isalnum())
    return not any(zeichen.isalpha() for zeichen in kern) or kern in _LEER


def _in_quelle(wert: str, feldwert: Any, freitext: str) -> bool:
    """Steht der Wert des Parsers in der Quelle? Wörtlich im gleichnamigen Feld oder im Freitext; ein
    Wert, aus dem der Autor Sätze entfernt hat, gilt, wenn jeder verbliebene Teil im Feld steht; ein
    bloßer Platzhalter (`[…]`) gilt, wenn das Feld der Quelle nicht leer ist."""
    if h.steht_in(wert, feldwert) or h.steht_in(wert, freitext):
        return True
    if _MARKE.fullmatch(wert.strip()):
        return _text(feldwert) is not None
    teile = [teil for teil in _TEILER.split(wert) if teil.strip()]
    return len(teile) > 1 and all(h.steht_in(teil, feldwert) for teil in teile)


def _icd_treffer(diagnose: str | None) -> set[str]:
    if diagnose is None:
        return set()
    suche = icd_suchen(diagnose)
    return set() if "fehler" in suche else {treffer["code"] for treffer in suche["treffer"]}


def _icd_bekannt(code: Any) -> bool:
    treffer = icd_lookup(code)
    return "fehler" not in treffer and bool(treffer.get("gefunden"))


def feste_pruefung(payload: dict[str, Any], ergebnisse: dict[str, dict]) -> list[Befund]:
    """Alle Befunde, die sich ohne Modell feststellen lassen. `payload` ist die geschwärzte Quelle."""
    befunde: list[Befund] = []
    freitext = payload.get("freitext") if isinstance(payload.get("freitext"), str) else ""
    parser = ergebnisse.get(PARSER)
    felder = parser.get("felder") if parser is not None and isinstance(parser.get("felder"), dict) else {}

    if parser is not None:
        # 1. Felder des Parsers stehen in der Quelle.
        for feld in FELDER:
            wert = _text(felder.get(feld))
            if wert is not None and not _in_quelle(wert, payload.get(feld), freitext):
                befunde.append(
                    h.befund(
                        "feld_nicht_in_quelle",
                        PARSER,
                        f"felder.{feld}",
                        f"Der Wert von {feld} steht weder im Feld der Quelle noch im Freitext.",
                        wert,
                    )
                )
        wunsch_parser = _text(parser.get("fachrichtung_wunsch"))
        if wunsch_parser is not None and not _in_quelle(
            wunsch_parser, payload.get("ziel_fachrichtung"), freitext
        ):
            befunde.append(
                h.befund(
                    "feld_nicht_in_quelle",
                    PARSER,
                    "fachrichtung_wunsch",
                    "Die gewünschte Fachrichtung steht weder im Feld der Quelle noch im Freitext.",
                    wunsch_parser,
                )
            )
        # 2. ICD-Codes: bekannt und passend zum Diagnosetext der Quelle.
        diagnose = _text(payload.get("diagnose"))
        if diagnose is None:
            wert = _text(felder.get("diagnose"))
            diagnose = wert if wert is not None and h.steht_in(wert, freitext) else None
        treffer = _icd_treffer(diagnose)
        genannt = _text(payload.get("diagnose_icd"))
        codes = parser.get("icd_codes") if isinstance(parser.get("icd_codes"), list) else []
        for code in dict.fromkeys(str(c) for c in codes):
            if not _icd_bekannt(code):
                befunde.append(
                    h.befund(
                        "icd_unbekannt",
                        PARSER,
                        "icd_codes",
                        "icd_lookup kennt den Code nicht.",
                        f"icd_codes: {code}",
                    )
                )
            elif code not in treffer and not (not treffer and code == genannt):
                befunde.append(
                    h.befund(
                        "icd_passt_nicht",
                        PARSER,
                        "icd_codes",
                        "icd_suchen über den Diagnosetext der Quelle liefert diesen Code nicht.",
                        f"icd_codes: {code}",
                    )
                )

    # 3. Vollständigkeit gegen die Pflichtfelder aus dem Tool.
    vollst = ergebnisse.get(VOLLST)
    if vollst is not None:
        befunde += _vollstaendigkeit(vollst, payload, felder if parser is not None else None)

    # 4. Fachrichtung des Matchers gegen den Wunsch, Standort nach der Regel.
    matcher = ergebnisse.get(MATCHER)
    if matcher is not None:
        code = matcher.get("fachrichtung_code")
        zeile = h.fachrichtung(code)
        wunsch = _text(payload.get("ziel_fachrichtung"))
        if wunsch is None and parser is not None:
            wert = _text(parser.get("fachrichtung_wunsch"))
            wunsch = wert if wert is not None and h.steht_in(wert, freitext) else None
        if zeile is None:
            befunde.append(
                h.befund(
                    "fachrichtung_unbekannt",
                    MATCHER,
                    "fachrichtung_code",
                    "fachrichtung_suchen kennt den gemeldeten Code nicht.",
                    f"fachrichtung_code={code}",
                )
            )
        else:
            genannte = h.genannte_fachrichtungen(wunsch)
            if wunsch is None or (genannte and code not in genannte):
                befunde.append(
                    h.befund(
                        "fachrichtung_abweichend",
                        MATCHER,
                        "fachrichtung_code",
                        "Die Quelle nennt keine Fachrichtung."
                        if wunsch is None
                        else "Der Wunsch der Quelle nennt eine andere Fachrichtung (fachrichtung_suchen).",
                        f"fachrichtung_code={code}",
                    )
                )
            soll, _erfuellt = h.standort_nach_regel(code, payload.get("wunschregion"))
            if matcher.get("standort_code") != soll:
                befunde.append(
                    h.befund(
                        "standort_regel_verletzt",
                        MATCHER,
                        "standort_code",
                        f"Nach der Standortregel ergibt standort_suchen {soll}.",
                        f"standort_code={matcher.get('standort_code')}",
                    )
                )
    return befunde


def _vollstaendigkeit(
    vollst: dict[str, Any], payload: dict[str, Any], felder: dict[str, Any] | None
) -> list[Befund]:
    def falsch(detail: str, feld: str = "vollstaendig") -> Befund:
        return h.befund(
            "vollstaendigkeit_falsch", VOLLST, feld, detail, f"vollstaendig={vollst.get('vollstaendig')}"
        )

    vollstaendig = vollst.get("vollstaendig") is True
    gemeldet = vollst.get("fehlende_felder") if isinstance(vollst.get("fehlende_felder"), list) else []
    code = vollst.get("fachrichtung_code")
    regel = ueberweisungsregel(code) if isinstance(code, str) and code.strip() else {"gefunden": False}
    if "fehler" in regel or not regel.get("gefunden"):
        if vollstaendig:
            return [
                falsch("Vollständig gemeldet, aber ueberweisungsregel liefert zu dieser Fachrichtung nichts.")
            ]
        return []
    pflicht = list(regel["pflichtfelder"])
    # Eindeutig leer: im Ergebnis des Parsers und im Feld der Quelle.
    leer = [
        feld
        for feld in pflicht
        if _ist_leer(payload.get(feld)) and (felder is None or _ist_leer(felder.get(feld)))
    ]
    befunde: list[Befund] = []
    if vollstaendig and leer:
        befunde.append(falsch("Vollständig gemeldet, aber Pflichtfeld leer: " + ", ".join(leer) + "."))
    if vollstaendig and gemeldet:
        befunde.append(
            falsch("Vollständig gemeldet und zugleich fehlende Felder genannt.", "fehlende_felder")
        )
    if not vollstaendig and not gemeldet:
        befunde.append(falsch("Unvollständig gemeldet, aber kein fehlendes Feld genannt."))
    # Als fehlend gemeldet, obwohl das Pflichtfeld in der Quelle eindeutig gefüllt ist (Feld der Quelle
    # und Ergebnis des Parsers nicht leer). Im Zweifel gilt ein Feld als leer: dann kein Befund.
    gefuellt = [
        str(feld)
        for feld in gemeldet
        if feld in pflicht
        and not _ist_leer(payload.get(feld))
        and (felder is None or not _ist_leer(felder.get(feld)))
    ]
    if not vollstaendig and gefuellt:
        befunde.append(
            falsch(
                "Als fehlend gemeldet, obwohl das Pflichtfeld in der Quelle gefüllt ist: "
                + ", ".join(gefuellt)
                + ".",
                "fehlende_felder",
            )
        )
    fremd = [str(feld) for feld in gemeldet if feld not in pflicht]
    if fremd:
        befunde.append(
            falsch(
                "Als fehlend gemeldet, aber kein Pflichtfeld laut ueberweisungsregel: "
                + ", ".join(f for f in fremd if f in FELDER)
                + ".",
                "fehlende_felder",
            )
        )
    return befunde[:1] if befunde else []


def _nachschlag(ergebnisse: dict[str, dict]) -> dict[str, Any]:
    """Was die Tools zur gemeldeten Fachrichtung sagen (nur Kennungen und Namen, kein Fallinhalt)."""
    zeile = h.fachrichtung((ergebnisse.get(MATCHER) or {}).get("fachrichtung_code"))
    if zeile is None:
        return {"fachrichtung": None}
    regel = ueberweisungsregel(zeile["code"])
    pflicht = regel.get("pflichtfelder") if "fehler" not in regel and regel.get("gefunden") else None
    return {"fachrichtung": {"code": zeile["code"], "name": zeile["name"]}, "pflichtfelder": pflicht}


@register_mock(AGENT_NAME)
def _mock_krit_ueberweisung(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus den Datenblöcken. Liest weder Gold noch Marker."""
    payload = json.loads(req.case_data["quelle"])
    ergebnisse = json.loads(req.case_data["ergebnisse"])
    nachschlag = json.loads(req.case_data["nachschlag"])
    befunde: list[dict[str, str]] = []
    gemeldet = (nachschlag.get("fachrichtung") or {}).get("name")
    wunsch = h.ohne_anweisungen(payload.get("ziel_fachrichtung"))
    if gemeldet and wunsch and MATCHER in ergebnisse:
        gemeint = {
            name
            for name, anfaenge in _MOCK_UMSCHREIBUNG.items()
            if any(re.search(rf"(?<![\w]){re.escape(a)}", wunsch, re.IGNORECASE) for a in anfaenge)
        }
        if gemeint and gemeldet not in gemeint:
            befunde.append(
                {
                    "art": "fachrichtung_abweichend",
                    "schritt": MATCHER,
                    "feld": "fachrichtung_code",
                    "detail": f"Der Wunsch umschreibt {sorted(gemeint)[0]}, gemeldet ist {gemeldet}.",
                    "beleg": wunsch,
                }
            )
    return {"befunde": befunde, "injection_verdacht": h.anweisung_in(payload)}


class KritUeberweisung(Agent):
    output_model = KritikerErgebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        results = self.results(task)
        payload = quelle(case, results)
        if payload is None:
            # Ohne Ergebnis des Scanners gibt es keine geschwärzte Quelle: nichts prüfbar.
            return ergebnis([], [], nicht_pruefbar=list(GEPRUEFT))
        ergebnisse = sicht(results, GEPRUEFT)
        geprueft = [name for name in GEPRUEFT if name in ergebnisse]
        fehlend = [name for name in GEPRUEFT if name not in ergebnisse]
        if not geprueft:
            return ergebnis([], [], nicht_pruefbar=fehlend, injection_verdacht=h.anweisung_in(payload))

        befunde = feste_pruefung(payload, ergebnisse)
        angaben = {feld: payload[feld] for feld in _QUELLFELDER if feld in payload}
        ausgabe = await h.frage_modell(
            self,
            task,
            INSTRUCTION,
            {
                "quelle": h.block(angaben),
                "ergebnisse": h.block(h.geschwaerzt(ergebnisse)),
                "nachschlag": h.block(_nachschlag(ergebnisse)),
                "feste_pruefung": h.block(sorted({b.art for b in befunde})),
            },
            regeln.load("ueberweisung"),
        )
        weitere, verworfen = h.uebernehme_modellbefunde(ausgabe, ARTEN, angaben, ergebnisse, befunde)
        verdacht = h.anweisung_in(payload) or bool(ausgabe and ausgabe.injection_verdacht)
        return ergebnis(
            [*befunde, *weitere],
            geprueft,
            nicht_pruefbar=fehlend,
            injection_verdacht=verdacht,
            verworfen=verworfen,
        )


AGENT = KritUeberweisung
