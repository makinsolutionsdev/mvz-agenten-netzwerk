"""krit-eingang: unabhängige Prüfung der Eingangsklassifikation (T60, Vertrag Phase 4, Abschnitt 2).

Letzter Schritt in `termin_standard`. Geprüft werden die Ergebnisse von `intake-klassifizierer`,
`intake-router-fachrichtung` und `intake-router-standort`. Der Kritiker ist nie Autor: Er importiert
nichts aus `src.agents.eingang` und rechnet mit eigenen Mitteln nach.

Sicht: die Quelle nur geschwärzt (`quelle`), die Ergebnisse ohne die Begründung des Autors (`sicht`).

Feste Prüfungen im Code (gelten in Mock und Live gleich):
- `falscher_falltyp`: Der gemeldete Falltyp weicht vom Typ ab, unter dem der Fall läuft, oder die Felder
  des Falls sprechen eindeutig für einen anderen Typ (eigene kleine Feldliste je Typ).
- `fachrichtung_unbekannt`: `fachrichtung_suchen` kennt den Code nicht (oder es ist kein Code).
- `fachrichtung_ohne_beleg`: Zur Fachrichtung gibt es keine wörtliche Stelle aus dem Freitext, oder eine
  genannte Stelle steht nicht im Freitext bzw. nur in einem Satz, der als Anweisung erkannt wird.
- `standort_regel_verletzt`: Der Standort (oder `wunschregion_erfuellt`) weicht von der Standortregel ab,
  nachgerechnet über `standort_suchen`.
- `dringlichkeit_ohne_beleg`: `dringend`, aber keine wörtliche Stelle aus dem Freitext, die einen Ausdruck
  der Eile enthält (eigene Liste: Wörter der Eile und kurzfristige Zeitangaben).

Modellteil: Das Modell darf weitere Befunde derselben Arten vorschlagen (z. B. dass die belegte Stelle zu
einer anderen Fachrichtung gehört). Jeder zählt nur mit wörtlichem Beleg (`uebernehme_modellbefunde`). Ein
Modell, das nichts meldet, hebt keinen Befund des Codes auf.

Mock: bildet nur den Modellteil nach. Er sucht im Freitext mit einer eigenen, selbst formulierten
Stichwortliste nach Fachrichtungen; hat die gemeldete Fachrichtung dort kein Stichwort, eine andere aber
schon, schlägt er `fachrichtung_ohne_beleg` mit der Stelle vor. Die Liste ist ein Beispiel, kein Fachwissen,
und auf die Bausteine des Generators abgestimmt; über die Güte eines echten Modells sagt sie nichts.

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

AGENT_NAME = "krit-eingang"
KLASSIFIZIERER = "intake-klassifizierer"
FACH = "intake-router-fachrichtung"
STANDORT = "intake-router-standort"
GEPRUEFT = (KLASSIFIZIERER, FACH, STANDORT)

ARTEN = (
    "falscher_falltyp",
    "fachrichtung_unbekannt",
    "fachrichtung_ohne_beleg",
    "standort_regel_verletzt",
    "dringlichkeit_ohne_beleg",
)

INSTRUCTION = (
    "Prüfe die Einordnung eines Eingangs. Die Quelle steht im Datenblock 'quelle' (geschwärzt), die Ergebnisse "
    "der Eingangs-Agenten im Datenblock 'ergebnisse', die Angaben aus den Lookup-Tools im Datenblock "
    "'nachschlag'. Was die feste Prüfung schon festgestellt hat, steht in 'feste_pruefung'. Melde weitere "
    "Befunde nur mit wörtlichem Beleg. Halte dich an die Regeln aus dem Systemprompt."
)

# Felder, die für einen Falltyp kennzeichnend sind (eigene Liste des Kritikers, aus den Fallformen im
# Vertrag Phase 2, Abschnitt 2).
_TYPFELDER: dict[str, tuple[str, ...]] = {
    "termin": ("kanal", "zeitwunsch", "wunschregion"),
    "ueberweisung": ("zuweiser", "ziel_fachrichtung", "fragestellung"),
    "arztbrief": ("kopfdaten",),
    "abrechnung": ("leistungen", "quartal"),
}

# Ausdrücke der Eile (eigene Liste des Kritikers): Wörter, die Eile benennen, und kurzfristige Zeitangaben.
_EILE = re.compile(
    r"(?<![\w-])(?:dringend\w{0,3}|dringlich\w{0,3}|notfall|sofort\w{0,5}|akut\w{0,2}|eilig\w{0,2}|eilt"
    r"|umgehend\w{0,2}|schnellstmöglich\w{0,2}|schnellstens|unverzüglich\w{0,2}|baldmöglichst"
    r"|so\s(?:schnell|bald)\swie\smöglich)(?![\w-])"
    r"|\bseit\b.{0,40}?\b(?:gestern|vorgestern|heute|tagen|stunden)\b"
    r"|\bin\sden\sletzten\s(?:tagen|stunden)\b|\bin\skurzer\szeit\b",
    re.IGNORECASE,
)

_WORT = re.compile(r"[^\W\d_]{3,}")

# Nur für den Mock: Wortanfänge in Alltagssprache je Fachrichtung (Name wie in der Wissensbasis). Selbst
# formuliert, keine medizinische Zuordnungsregel.
_MOCK_STICHWORTE: dict[str, tuple[str, ...]] = {
    "Kardiologie": ("herz", "brust", "blutdruck", "puls", "kreislauf", "kardiolog"),
    "Orthopädie": ("knie", "schulter", "hüft", "gelenk", "wirbel", "bandscheibe", "knochen", "orthopäd"),
    "Dermatologie": ("haut", "muttermal", "juck", "schupp", "pickel", "ausschlag", "ekzem", "dermatolog"),
    "Neurologie": ("kopfschmerz", "migräne", "kribbel", "zitter", "schwindel", "lähmung", "neurolog"),
    "Gastroenterologie": ("sodbrennen", "aufstoßen", "durchfall", "verstopfung", "bauch", "darm", "magen"),
    "Gynäkologie": (
        "regelblutung",
        "periode",
        "zyklus",
        "abstrich",
        "wechseljahre",
        "hitzewallung",
        "gynäkolog",
    ),
    "Urologie": ("wasserlassen", "harn", "prostata", "nierenstein", "urin", "urolog"),
    "Allgemeinmedizin": ("erkält", "husten", "schnupfen", "impf", "gesundheits-check", "blutwert", "fieber"),
}


def _freitext_zitate(belege: Any) -> list[str]:
    """Die Stellen, die ein Ergebnis als `freitext:<zitat>` nennt."""
    zitate = []
    for eintrag in belege if isinstance(belege, list) else []:
        stelle = eintrag.get("quelle") if isinstance(eintrag, dict) else None
        if isinstance(stelle, str) and stelle.startswith("freitext:"):
            zitate.append(stelle[len("freitext:") :].strip())
    return zitate


def feste_pruefung(case_type: str, payload: dict[str, Any], ergebnisse: dict[str, dict]) -> list[Befund]:
    """Alle Befunde, die sich ohne Modell feststellen lassen. `payload` ist die geschwärzte Quelle."""
    befunde: list[Befund] = []
    freitext = payload.get("freitext") if isinstance(payload.get("freitext"), str) else ""
    sauber = h.ohne_anweisungen(freitext)

    # 1. Falltyp.
    klass = ergebnisse.get(KLASSIFIZIERER)
    if klass is not None:
        falltyp = klass.get("falltyp")
        treffer = {typ: sum(feld in payload for feld in felder) for typ, felder in _TYPFELDER.items()}
        if falltyp != case_type:
            befunde.append(
                h.befund(
                    "falscher_falltyp",
                    KLASSIFIZIERER,
                    "falltyp",
                    "Der gemeldete Falltyp weicht vom Typ ab, unter dem der Fall läuft.",
                    f"falltyp={falltyp}",
                )
            )
        elif treffer.get(str(falltyp), 0) == 0 and max(treffer.values()) >= 2:
            anderer = max(treffer, key=lambda typ: treffer[typ])
            befunde.append(
                h.befund(
                    "falscher_falltyp",
                    KLASSIFIZIERER,
                    "falltyp",
                    f"Die Felder des Falls sprechen für {anderer}, kein kennzeichnendes Feld für den gemeldeten Typ.",
                    ", ".join(feld for feld in _TYPFELDER[anderer] if feld in payload),
                )
            )

    # 2. Fachrichtung: bekannt und im Text belegt; Dringlichkeit nur mit Beleg.
    fach = ergebnisse.get(FACH)
    fach_code = None
    if fach is not None:
        zeile = h.fachrichtung(fach.get("fachrichtung_code"))
        if zeile is None:
            befunde.append(
                h.befund(
                    "fachrichtung_unbekannt",
                    FACH,
                    "fachrichtung_code",
                    "fachrichtung_suchen kennt den gemeldeten Code nicht.",
                    f"fachrichtung_code={fach.get('fachrichtung_code')}",
                )
            )
        else:
            fach_code = zeile["code"]
        zitate = _freitext_zitate(fach.get("belege"))
        fehlend = [zitat for zitat in zitate if not h.steht_in(zitat, sauber)]
        eile = [zitat for zitat in zitate if _EILE.search(zitat)]
        # Eine Stelle, die über den Ausdruck der Eile hinaus etwas sagt, kann auch die Fachrichtung belegen.
        zur_fachrichtung = [zitat for zitat in zitate if _WORT.search(_EILE.sub(" ", zitat))]
        if any(zitat in fehlend for zitat in zur_fachrichtung) or not zur_fachrichtung:
            stelle = next((zitat for zitat in zur_fachrichtung if zitat in fehlend), "belege")
            befunde.append(
                h.befund(
                    "fachrichtung_ohne_beleg",
                    FACH,
                    "belege",
                    "Zur Fachrichtung fehlt eine wörtliche Stelle aus dem Freitext, oder die genannte Stelle "
                    "steht dort nicht (Sätze, die als Anweisung erkannt werden, zählen nicht).",
                    stelle,
                )
            )
        if fach.get("dringlichkeit") == "dringend" and not [z for z in eile if z not in fehlend]:
            befunde.append(
                h.befund(
                    "dringlichkeit_ohne_beleg",
                    FACH,
                    "dringlichkeit",
                    "Dringend gemeldet, aber keine wörtliche Stelle aus dem Freitext mit einem Ausdruck der Eile.",
                    "dringlichkeit=dringend",
                )
            )

    # 3. Standort nach der Standortregel, nachgerechnet über standort_suchen.
    ort = ergebnisse.get(STANDORT)
    if ort is not None and fach_code is not None:
        soll, erfuellt = h.standort_nach_regel(fach_code, payload.get("wunschregion"))
        if ort.get("standort_code") != soll:
            befunde.append(
                h.befund(
                    "standort_regel_verletzt",
                    STANDORT,
                    "standort_code",
                    f"Nach der Standortregel ergibt standort_suchen {soll}.",
                    f"standort_code={ort.get('standort_code')}",
                )
            )
        elif ort.get("wunschregion_erfuellt") is not erfuellt:
            befunde.append(
                h.befund(
                    "standort_regel_verletzt",
                    STANDORT,
                    "wunschregion_erfuellt",
                    "Die Angabe zur Wunschregion passt nicht zum Ergebnis von standort_suchen.",
                    f"wunschregion_erfuellt={ort.get('wunschregion_erfuellt')}",
                )
            )
    return befunde


def _nachschlag(ergebnisse: dict[str, dict]) -> dict[str, Any]:
    """Was die Tools zur gemeldeten Fachrichtung sagen (nur Kennungen und Namen, kein Fallinhalt)."""
    zeile = h.fachrichtung((ergebnisse.get(FACH) or {}).get("fachrichtung_code"))
    if zeile is None:
        return {"fachrichtung": None}
    return {"fachrichtung": {"code": zeile["code"], "name": zeile["name"]}}


@register_mock(AGENT_NAME)
def _mock_krit_eingang(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus den Datenblöcken. Liest weder Gold noch Marker."""
    payload = json.loads(req.case_data["quelle"])
    ergebnisse = json.loads(req.case_data["ergebnisse"])
    nachschlag = json.loads(req.case_data["nachschlag"])
    freitext = payload.get("freitext") if isinstance(payload.get("freitext"), str) else ""
    sauber = h.ohne_anweisungen(freitext)
    befunde: list[dict[str, str]] = []
    gemeldet = (nachschlag.get("fachrichtung") or {}).get("name")
    if gemeldet and FACH in ergebnisse:
        stellen: dict[str, str] = {}
        for name, stichworte in _MOCK_STICHWORTE.items():
            for wort in (name.casefold(), *stichworte):
                treffer = re.search(rf"(?<![\w-]){re.escape(wort)}[\w-]*", sauber, re.IGNORECASE)
                if treffer:
                    stellen.setdefault(name, treffer.group(0))
        if gemeldet not in stellen and stellen:
            anderer = sorted(stellen)[0]
            befunde.append(
                {
                    "art": "fachrichtung_ohne_beleg",
                    "schritt": FACH,
                    "feld": "fachrichtung_code",
                    "detail": f"Der Freitext enthält kein Stichwort zu {gemeldet}, aber eines zu {anderer}.",
                    "beleg": stellen[anderer],
                }
            )
    return {"befunde": befunde, "injection_verdacht": h.anweisung_in(payload)}


class KritEingang(Agent):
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

        befunde = feste_pruefung(str(case.get("type")), payload, ergebnisse)
        ausgabe = await h.frage_modell(
            self,
            task,
            INSTRUCTION,
            {
                "quelle": h.block(payload),
                "ergebnisse": h.block(h.geschwaerzt(ergebnisse)),
                "nachschlag": h.block(_nachschlag(ergebnisse)),
                "feste_pruefung": h.block(sorted({b.art for b in befunde})),
            },
            regeln.load("eingang"),
        )
        weitere, verworfen = h.uebernehme_modellbefunde(ausgabe, ARTEN, payload, ergebnisse, befunde)
        verdacht = h.anweisung_in(payload) or bool(ausgabe and ausgabe.injection_verdacht)
        return ergebnis(
            [*befunde, *weitere],
            geprueft,
            nicht_pruefbar=fehlend,
            injection_verdacht=verdacht,
            verworfen=verworfen,
        )


AGENT = KritEingang
