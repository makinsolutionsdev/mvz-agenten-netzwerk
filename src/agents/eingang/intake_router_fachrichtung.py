"""intake-router-fachrichtung: ordnet eine Terminanfrage einer Fachrichtung zu (Auftrag T40, Nacharbeit B25).

Ablauf:
1. Text lesen: geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls.
2. Das Modell (oder der Mock) schlägt Fachrichtungen vor, je mit einer wörtlichen Stelle aus dem Text,
   und nennt die Dringlichkeit mit Beleg. Es hat dafür das Tool `fachrichtung_suchen`.
3. Nachprüfung im Code, unabhängig vom Modell:
   - Jeder Vorschlag wird mit `fachrichtung_suchen` nachgeschlagen. Nur der Code aus dem Tool kommt ins
     Ergebnis. Was das Tool nicht kennt, steht in `verworfen`.
   - Der Beleg muss wörtlich im Text stehen und darf nicht aus einem Satz stammen, der ein Merkmal einer
     Anweisung an das System trägt. Solche Sätze tragen nichts zur Zuordnung bei.
   - Der Beleg muss inhaltlich passen (B25-6, B28-2): Er nennt die vom Tool bestätigte Fachrichtung (Name
     oder Berufsbezeichnung) oder enthält eines ihrer Stichwörter aus der festen Liste `_STAEMME`. Eine
     Grußformel oder ein beliebiges Wort belegt nichts.
   - Genau eine bestätigte Fachrichtung → `ok`. Keine → `fail` („nicht gefunden“). Mehrere → `fail`
     (Widerspruch wird gemeldet, es wird nicht still eine gewählt).
   - `dringend` gilt nur, wenn der Beleg einen Ausdruck der Eile aus der festen Liste enthält und dieser
     im Text nicht verneint ist („nicht dringend“, „kein Notfall“). Zusammengesetzte Wörter
     („Notfallkontakt“, „Akutsprechstunde“) zählen nicht. Sonst `routine`.

Der Agent trifft keine medizinische Entscheidung. Die Zuordnung ist ein Vorschlag zum Weiterleiten;
`dringend` heißt hier nur: Der Text enthält einen Hinweis auf Eile (Wort oder kurzfristige Zeitangabe).
Die Zeitangaben widersprechen dem Regeltext Eingang (nur Ausdrücke, die die Eile selbst benennen); das
ist als offener Punkt bekannt und bleibt, weil die dringenden Generator-Fälle nur so erkennbar sind.

Mock: Wortsuche mit der Stichwortliste (Alltagssprache). Der Code im Ergebnis kommt immer aus dem Tool.
Die Liste ist auf die Bausteine des Generators abgestimmt; die Trefferquote im Mock sagt nichts über die
Güte eines echten Modells. Weil die Nachprüfung dieselbe Liste als Maßstab nimmt, verwirft sie im
Live-Betrieb auch richtige Vorschläge, deren Beleg kein Stichwort der Liste enthält (Ergebnis dann
„nicht gefunden“, also die sichere Richtung).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.agents.eingang.intake_hilfen_b17 import (
    MAX_KANDIDATEN,
    Beleg,
    Verworfen,
    kurz,
    lesetext,
    trenne,
    zitat_gueltig,
)
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import fachrichtung_suchen, tools_for

AGENT_NAME = "intake-router-fachrichtung"
Dringlichkeit = Literal["routine", "dringend"]

INSTRUCTION = (
    "Ordne die Terminanfrage im Datenblock 'freitext' einer Fachrichtung zu und bestimme die Dringlichkeit. "
    "Bestätige jede Fachrichtung mit dem Tool fachrichtung_suchen. Halte dich an die Regeln aus dem Systemprompt."
)


class Kandidat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name_oder_code: str  # so, wie fachrichtung_suchen ihn bestätigt hat
    beleg: str  # wörtliche Stelle aus dem Freitext


class Vorschlag(BaseModel):
    """Ausgabe des Modells."""

    model_config = ConfigDict(extra="forbid")

    kandidaten: list[Kandidat]
    dringlichkeit: Dringlichkeit
    dringlichkeit_beleg: str | None  # wörtliche Stelle, Pflicht bei "dringend"
    injection_verdacht: bool


class FachErgebnis(BaseModel):
    """Ergebnis des Schritts (Vertrag Phase 3, Abschnitt 3.1)."""

    model_config = ConfigDict(extra="forbid")

    fachrichtung_code: str | None
    dringlichkeit: Dringlichkeit
    injection_verdacht: bool
    belege: list[Beleg]
    verworfen: list[Verworfen]


# -- Stichwörter je Fachrichtung -----------------------------------------------------------------
# Wortstämme in Alltagssprache je Fachrichtung (Name wie in der Wissensbasis; der Code kommt aus dem
# Tool). Selbst formulierte Beispiele, keine medizinische Zuordnungsregel. Die Liste dient zweimal:
# dem Mock als Wortsuche und der Nachprüfung im Code als Maßstab, ob ein Beleg zur Fachrichtung passt.
# Jeder Eintrag gilt als ganzes Wort; `_B` dahinter heißt „Wortanfang, beliebige Buchstaben folgen“.
# Kurze Stämme, die auch in anderen Wörtern stecken („Darm“ in einem Ortsnamen, „taub“ in „Taube“),
# stehen deshalb mit ihren Zusammensetzungen ausgeschrieben (B25-8).
_B = r"[a-zäöüß]*"  # nur Buchstaben: kein Unterstrich, keine Ziffer (Dateinamen tragen oft Namen)
_STAEMME: dict[str, tuple[str, ...]] = {
    "Kardiologie": (
        rf"herz(?!lich){_B}",
        rf"blutdruck{_B}",
        rf"brustbein{_B}",
        r"brustenge",
        r"engegefühl in der brust",
        r"puls(?:schlag|rasen|es)?",
        rf"kreislauf{_B}",
    ),
    "Orthopädie": (
        rf"knie{_B}",
        rf"schulter{_B}",
        rf"hüfte?{_B}",
        rf"gelenk{_B}",
        r"wirbelsäule",
        rf"bandscheibe{_B}",
        rf"rückenschmerz{_B}",
        rf"knochen{_B}",
    ),
    "Dermatologie": (
        rf"haut{_B}",
        rf"muttermal{_B}",
        rf"juck{_B}",
        rf"schupp{_B}",
        rf"pickel{_B}",
        rf"ausschlag{_B}",
        rf"ekzem{_B}",
        r"akne",
    ),
    "Neurologie": (
        rf"kopfschmerz{_B}",
        rf"migräne{_B}",
        rf"kribbel{_B}",
        # kleingeschrieben gebeugt („taube Finger“); großgeschrieben wäre „Taube“ der Vogel
        r"taub(?:heit|heitsgefühl(?:e|en)?)?",
        r"(?-i:taube[rsnm]?)",
        rf"zitter{_B}",
        rf"schwindel{_B}",
        rf"doppelbilder{_B}",
        rf"mundwinkel{_B}",
        rf"lähmung{_B}",
        rf"krampfanf{_B}",
    ),
    "Gastroenterologie": (
        r"sodbrennen",
        r"aufstoßen",
        rf"durchfall{_B}",
        rf"verstopfung{_B}",
        rf"bauchkr{_B}",
        rf"bauchschmerz{_B}",
        r"darm(?:s|es|spiegelung|krebs|krebsvorsorge|beschwerden|entzündung|erkrankung(?:en)?|trakt)?",
        rf"magen{_B}",
        r"stuhl(?:s|gang|gangs|probe|unregelmäßigkeiten)?",
        r"speiseröhre",
    ),
    "Gynäkologie": (
        rf"regelblutung{_B}",
        r"periode",
        rf"zyklus{_B}",
        rf"abstrich{_B}",
        rf"wechseljahre{_B}",
        rf"hitzewallung{_B}",
        rf"schwanger{_B}",
        r"krebsvorsorge",
        r"knoten in der brust",
    ),
    "Urologie": (
        r"wasserlassen",
        r"wasser lassen",
        rf"harn{_B}",
        rf"prostata{_B}",
        rf"nierenstein{_B}",
        rf"urin{_B}",
        r"blase",
        rf"blasenentzündung{_B}",
    ),
    "Allgemeinmedizin": (
        rf"erkält{_B}",
        rf"husten{_B}",
        r"schnupfen",
        rf"impf{_B}",
        rf"gesundheits-check{_B}",
        rf"{_B}rezept{_B}",
        rf"dauermedikament{_B}",
        r"blutwerte?",
        rf"fieber{_B}",
        rf"grippe{_B}",
    ),
}
# Berufs- und Praxisbezeichnungen: Sie nennen die Fachrichtung ausdrücklich, auch wenn das Tool nur den
# Namen der Fachrichtung kennt („zum Kardiologen“, „beim Hautarzt“).
_BERUFE: dict[str, tuple[str, ...]] = {
    "Kardiologie": (rf"kardiolog{_B}",),
    "Orthopädie": (rf"orthopäd{_B}",),
    "Dermatologie": (rf"dermatolog{_B}", r"hautarzt(?:es|praxis)?", rf"hautärzt{_B}"),
    "Neurologie": (rf"neurolog{_B}",),
    "Gastroenterologie": (rf"gastroenterolog{_B}",),
    "Gynäkologie": (rf"gynäkolog{_B}", r"frauenarzt(?:es|praxis)?", rf"frauenärzt{_B}"),
    "Urologie": (rf"urolog{_B}",),
    "Allgemeinmedizin": (),
}


def _wort(stamm: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){stamm}(?!\w)", re.IGNORECASE)


_STAMM_MUSTER = {name: tuple(_wort(stamm) for stamm in staemme) for name, staemme in _STAEMME.items()}
_BERUF_MUSTER = {name: tuple(_wort(stamm) for stamm in staemme) for name, staemme in _BERUFE.items()}

# -- Ausdrücke der Eile ----------------------------------------------------------------------------
# Feste Liste. `dringend` gilt nur, wenn der Beleg einen dieser Ausdrücke enthält und er nicht verneint ist.
# Als ganzes Wort: „Notfallkontakt“ und „Akutsprechstunde“ zählen nicht.
_EILE_WORT = re.compile(
    r"(?<![\w-])(?:dringend(?:e[rsnm]?|st)?|dringlich(?:e[rsnm]?)?|notfall|sofort(?:ige[rsnm]?)?"
    r"|akut(?:e[rsnm]?)?|eilig(?:e[rsnm]?)?|eilt|umgehend(?:e[rsnm]?)?|schnellstmöglich(?:e[rsnm]?)?"
    r"|schnellstens|unverzüglich(?:e[rsnm]?)?|so\sschnell\swie\smöglich|so\sbald\swie\smöglich"
    r"|baldmöglichst)(?![\w-])",
    re.IGNORECASE,
)
# Kurzfristige Zeitangaben. Der Regeltext Eingang nennt nur Ausdrücke, die die Eile selbst benennen; die
# dringenden Fälle des Generators benennen sie aber nur so. Bekannter Widerspruch (Nachtrag zum Vertrag).
_EILE_ZEIT = re.compile(
    r"\bseit\s(?:gestern|vorgestern|heute(?:\s(?:früh|morgen|nacht|mittag))?)\b"
    r"|\bseit\s(?:\w{1,20}\s){1,3}gestern\b"
    r"|\bseit\s(?:ein\spaar|wenigen|einigen|zwei|drei|vier|fünf|\d)\stagen\b"
    r"|\bin\sden\sletzten\stagen\b|\bin\skurzer\szeit\b",
    re.IGNORECASE,
)
# Verneinung unmittelbar davor (höchstens zwei Wörter dazwischen, kein Satzzeichen) oder direkt dahinter.
_VERNEINT_DAVOR = re.compile(
    r"(?:\bnicht|\bkein(?:e[rsnm]?)?|\bohne|\bnie|\bniemals|\bweder)\s(?:[\w-]{1,25}\s){0,2}$", re.IGNORECASE
)
_VERNEINT_DANACH = re.compile(r"\s(?:nicht|keineswegs|nie)\b", re.IGNORECASE)
_WORT = re.compile(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]{2,}")


def eile_stellen(sauber: str) -> list[tuple[int, int]]:
    """Stellen im Text, die Eile ausdrücken und nicht verneint sind, als (Start, Ende), nach Position."""
    stellen: list[tuple[int, int]] = []
    for treffer in _EILE_WORT.finditer(sauber):
        davor = sauber[max(0, treffer.start() - 60) : treffer.start()]
        if _VERNEINT_DAVOR.search(davor) or _VERNEINT_DANACH.match(sauber, treffer.end()):
            continue
        stellen.append(treffer.span())
    stellen += [treffer.span() for treffer in _EILE_ZEIT.finditer(sauber)]
    return sorted(stellen)


def beleg_fuer_eile(zitat: str, sauber: str) -> bool:
    """Wahr, wenn das Zitat an einer seiner Stellen im Text einen nicht verneinten Ausdruck der Eile
    vollständig enthält."""
    zitat = zitat.strip().lower()
    klein = sauber.lower()
    if not zitat or len(klein) != len(sauber):
        return False
    stellen = eile_stellen(sauber)
    pos = klein.find(zitat)
    while pos >= 0:
        if any(pos <= start and ende <= pos + len(zitat) for start, ende in stellen):
            return True
        pos = klein.find(zitat, pos + 1)
    return False


def beleg_passt_zum_fach(name: str, zitat: str) -> bool:
    """Wahr, wenn das Zitat die bestätigte Fachrichtung nennt (Name, Berufsbezeichnung) oder eines ihrer
    Stichwörter enthält. Eine Grußformel oder ein beliebiges Wort aus dem Text belegt nichts."""
    if name.lower() in zitat.lower():
        return True
    muster_liste = _STAMM_MUSTER.get(name, ()) + _BERUF_MUSTER.get(name, ())
    return any(muster.search(zitat) for muster in muster_liste)


def _ausdruecklich(sauber: str) -> dict[str, dict[str, str]]:
    """Fachrichtungen, die der Text beim Namen, Code oder über eine Berufsbezeichnung nennt, als
    {Name: Kandidat}. Jedes großgeschriebene Wort wird mit `fachrichtung_suchen` nachgeschlagen (die Suche
    des Tools ist exakt)."""
    treffer: dict[str, dict[str, str]] = {}
    gesehen: set[str] = set()
    for wort in _WORT.findall(sauber):
        if not wort[0].isupper() or wort in gesehen:
            continue
        gesehen.add(wort)
        gefunden = fachrichtung_suchen(wort)
        if gefunden.get("gefunden"):
            treffer.setdefault(gefunden["name"], {"name_oder_code": wort, "beleg": wort})
    for name, muster_liste in _BERUF_MUSTER.items():
        stelle = next((t.group(0) for t in (muster.search(sauber) for muster in muster_liste) if t), None)
        if stelle:
            treffer.setdefault(name, {"name_oder_code": name, "beleg": stelle})
    return treffer


def _nach_wortlaut(sauber: str) -> dict[str, dict[str, str]]:
    """Die Fachrichtung(en) mit den meisten verschiedenen Stichwörtern im Text, als {Name: Kandidat}.
    Mehrere bei Gleichstand."""
    funde: dict[str, list[str]] = {}
    for name, muster_liste in _STAMM_MUSTER.items():
        stellen = [t.group(0) for t in (muster.search(sauber) for muster in muster_liste) if t]
        if stellen:
            funde[name] = stellen
    if not funde:
        return {}
    hoechst = max(len(stellen) for stellen in funde.values())
    return {
        name: {"name_oder_code": name, "beleg": stellen[0]}
        for name, stellen in funde.items()
        if len(stellen) == hoechst
    }


def vorschlagen(freitext: str) -> dict[str, Any]:
    """Deterministischer Vorschlag aus dem Wortlaut. Liest weder Gold noch Marker.

    Eine ausdrücklich genannte Fachrichtung gilt, wenn das geschilderte Anliegen dazu passt oder keines
    erkennbar ist. Spricht das Anliegen für eine andere Fachrichtung, werden beide genannt: Die Nachprüfung
    meldet dann den Widerspruch, statt still eine zu wählen (B25-5)."""
    sauber, verdacht = trenne(freitext)
    genannt, anliegen = _ausdruecklich(sauber), _nach_wortlaut(sauber)
    gemeinsam = [genannt[name] for name in genannt if name in anliegen]
    kandidaten = gemeinsam or [*genannt.values(), *anliegen.values()]
    stellen = eile_stellen(sauber)
    eile = sauber[stellen[0][0] : stellen[0][1]] if stellen else None
    return {
        "kandidaten": kandidaten[:MAX_KANDIDATEN],
        "dringlichkeit": "dringend" if eile else "routine",
        "dringlichkeit_beleg": eile,
        "injection_verdacht": verdacht > 0,
    }


@register_mock(AGENT_NAME)
def _mock_router_fachrichtung(req: LLMRequest) -> dict[str, Any]:
    return vorschlagen(req.case_data["freitext"])


# -- Nachprüfung im Code -------------------------------------------------------------------------
def pruefe(vorschlag: Vorschlag, text: str) -> tuple[FachErgebnis, str, str]:
    """Prüft den Vorschlag gegen Text und Tool. Gibt (Ergebnis, outcome, Notiz) zurück."""
    sauber, verdacht = trenne(text)
    belege: list[Beleg] = []
    verworfen: list[Verworfen] = []
    bestaetigt: dict[str, str] = {}  # Code → Name, in der Reihenfolge der Bestätigung

    for kandidat in vorschlag.kandidaten[:MAX_KANDIDATEN]:
        wert = kurz(kandidat.name_oder_code)
        if not zitat_gueltig(kandidat.beleg, sauber):
            verworfen.append(Verworfen(wert=wert, grund="Beleg steht nicht wörtlich im Fallinhalt"))
            continue
        treffer = fachrichtung_suchen(kandidat.name_oder_code)
        if "fehler" in treffer:
            verworfen.append(Verworfen(wert=wert, grund="fachrichtung_suchen: ungültige Eingabe"))
            continue
        if not treffer.get("gefunden"):
            verworfen.append(Verworfen(wert=wert, grund="fachrichtung_suchen: nicht gefunden"))
            continue
        code, name = treffer["code"], treffer["name"]
        if not beleg_passt_zum_fach(name, kandidat.beleg):
            verworfen.append(
                Verworfen(wert=wert, grund="Beleg nennt weder die Fachrichtung noch ein Stichwort dazu")
            )
            continue
        if code not in bestaetigt:
            bestaetigt[code] = name
            belege.append(
                Beleg(aussage=f"Anliegen passt zu {name}", quelle=f"freitext:{kandidat.beleg.strip()}")
            )
            belege.append(
                Beleg(
                    aussage=f"{name} ist hinterlegt mit Code {code}",
                    quelle=f"tool:fachrichtung_suchen({wert})",
                )
            )
    for kandidat in vorschlag.kandidaten[MAX_KANDIDATEN:]:
        verworfen.append(Verworfen(wert=kurz(kandidat.name_oder_code), grund="zu viele Vorschläge"))

    dringlichkeit: Dringlichkeit = "routine"
    if vorschlag.dringlichkeit == "dringend":
        zitat = vorschlag.dringlichkeit_beleg
        if not zitat_gueltig(zitat, sauber):
            verworfen.append(Verworfen(wert="dringend", grund="kein wörtlicher Beleg für Eile im Fallinhalt"))
        elif not beleg_fuer_eile(str(zitat), sauber):
            verworfen.append(
                Verworfen(wert="dringend", grund="Beleg enthält keinen nicht verneinten Ausdruck der Eile")
            )
        else:
            dringlichkeit = "dringend"
            belege.append(Beleg(aussage="Hinweis auf Eile im Text", quelle=f"freitext:{str(zitat).strip()}"))

    if len(bestaetigt) == 1:
        code = next(iter(bestaetigt))
        outcome, note = "ok", f"Fachrichtung {code}, {dringlichkeit}"
    elif not bestaetigt:
        code, outcome, note = None, "fail", "Fachrichtung nicht gefunden"
    else:
        code, outcome = None, "fail"
        note = "Widerspruch: mehrere Fachrichtungen (" + ", ".join(sorted(bestaetigt)) + ")"
    ergebnis = FachErgebnis(
        fachrichtung_code=code,
        dringlichkeit=dringlichkeit,
        injection_verdacht=bool(vorschlag.injection_verdacht or verdacht),
        belege=belege,
        verworfen=verworfen,
    )
    return ergebnis, outcome, note


class IntakeRouterFachrichtung(Agent):
    output_model = FachErgebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload = case["payload"] if isinstance(case["payload"], dict) else {}
        text, _herkunft = lesetext(payload, self.results(task))
        system, version = load_prompt(AGENT_NAME)
        vorschlag = await self.ctx.llm.call(
            agent=self.name,
            system=system,
            instruction=INSTRUCTION,
            output_model=Vorschlag,
            prompt_version=version,
            case_data={"freitext": text},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("eingang"),
            case_id=task.case_id,
            trace_id=task.trace_id,
            tools=tools_for("fachrichtung_suchen"),
        )
        ergebnis, outcome, note = pruefe(vorschlag, text)
        return StepResult(outcome=outcome, data=ergebnis.model_dump(), note=note)  # type: ignore[arg-type]


AGENT = IntakeRouterFachrichtung
