"""Gemeinsame Hilfen der acht Abrechnungsagenten (T45, T46; zusammengeführt in der Nacharbeit B27/B28).

Ein Lesen für alle: `lies_abrechnung` liest aus dem Fall nur Kennungen in fester Form und meldet alles
andere als nicht prüfbar. Alle Agenten der Abrechnung arbeiten auf diesem Ergebnis; keiner liest den Fall
auf eigene Art.

- Ziffer: genau fünf ASCII-Ziffern. Diagnosecode: ein Großbuchstabe, zwei Ziffern, wahlweise Punkt und
  ein bis zwei Ziffern. Quartal: `JJJJ-Qn` mit ASCII-Ziffern, Jahr 2000–2099. Geschlecht: nur die
  Wertemenge der Wissensbasis. Was nicht so aussieht, wird nicht nachgeschlagen, geht in keinen
  Modellaufruf und steht in keinem Ergebnis; an seiner Stelle steht ein Platzhalter („Zeile 3“,
  „Diagnose 2“, „Fall“).
- Eine Zeile ist nur prüfbar, wenn Ziffer, Datum (ISO, im abgerechneten Quartal) und Anzahl gültig sind
  und sie nicht hinter der Obergrenze steht. Jede andere Zeile steht in `nicht_pruefbar`, bei jedem
  Prüfer gleich. Eine Ziffer, die dort steht, gilt nie als „korrekt abrechenbar“.
- Die Regeln rechnet der Code über die Lookup-Tools. Das Modell formuliert nur. Sein Text wird im Code
  geprüft (`pruefe_modelltext`); besteht er nicht, gilt der feste Satz, und `verworfen` nennt den Grund.

Freitext, Pseudonym und Geburtsjahr werden nicht weitergegeben. Die Regeln sind ein vereinfachtes
Beispiel (Annahme A05), keine amtlichen Abrechnungsregeln. Die Agenten treffen keine medizinische
Entscheidung.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.core.agent import Agent
from src.core.llm import LLMOutputError, LLMRequest, load_prompt
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import GESCHLECHTER

# Reihenfolge wie im Soll des Generators (`gen_abrechnung.ARTEN`); per Test gegen das Original gesichert.
ARTEN: tuple[str, ...] = (
    "ausschluss",
    "doppelabrechnung",
    "alter",
    "geschlecht",
    "diagnose_fehlt",
    "unbekannte_ziffer",
)
Art = Literal["ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer"]

# Die fünf Prüfschritte, deren Funde `abr-korrektur-vorschlag` zusammenführt (Vertrag Phase 3, 3.4).
PRUEFER: tuple[str, ...] = (
    "abr-ebm-pruefer",
    "abr-diagnose-pflicht",
    "abr-doppelabrechnung",
    "abr-ausschluesse",
    "abr-alters-geschlecht",
)

BLOCK_FALL = "abrechnung"
BLOCK_TOOLS = "tool_ergebnisse"
MAX_ZEILEN = 500  # so viele Zeilen werden geprüft; jede weitere steht in `nicht_pruefbar`
MAX_ZEILEN_GELESEN = 20_000  # dahinter wird nicht einmal die Ziffer gelesen: der ganze Fall ist offen
MAX_NICHT_PRUEFBAR = 200  # Einträge je Ergebnis; darüber gilt der ganze Fall als nicht prüfbar
MAX_ZIFFERN = 100  # verschiedene Ziffern je Fall; so viele nimmt `ausschluss_pruefen` höchstens an
MAX_BEGRUENDUNG = 1500  # Zeichen
JAHR_MIN, JAHR_MAX = 2000, 2099  # plausibles Jahr eines Quartals (Festlegung, in STAND genannt)
ALTER_MAX = 120  # Alter darüber gilt als nicht plausibel (Festlegung, in STAND genannt)

# Platzhalter im Feld `ziffer` eines Eintrags „nicht prüfbar“, wenn keine gültige Ziffer vorliegt.
PLATZ_FALL = "Fall"  # betrifft den ganzen Fall: keine Ziffer gilt dann als abrechenbar
PLATZ_DIAGNOSEN = "Diagnosen"

ZIFFER_FORM = re.compile(r"[0-9]{5}")
ICD_FORM = re.compile(r"[A-Z][0-9]{2}(?:\.[0-9]{1,2})?")
_QUARTAL_FORM = re.compile(r"([0-9]{4})-Q([1-4])")
_PLATZ_FORM = re.compile(r"Fall|Diagnosen|Zeile [0-9]{1,6}|Diagnose [0-9]{1,6}")


# -- Ausgabemodelle --------------------------------------------------------------------------
class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fehler(_Streng):
    """Ein Fund in der Form des Solls: `{"art": ..., "ziffern": [...]}`."""

    art: Art
    ziffern: list[str]


class JeArt(_Streng):
    """Anzahl der Funde je Fehlerart. Feste Felder statt eines freien dict."""

    ausschluss: int = Field(default=0, ge=0)
    doppelabrechnung: int = Field(default=0, ge=0)
    alter: int = Field(default=0, ge=0)
    geschlecht: int = Field(default=0, ge=0)
    diagnose_fehlt: int = Field(default=0, ge=0)
    unbekannte_ziffer: int = Field(default=0, ge=0)


class Kennzahlen(_Streng):
    """Kennzahlen eines Fallberichts. Zählt der Code, nie das Modell."""

    zeilen: int = Field(ge=0)
    fehler_gesamt: int = Field(ge=0)
    je_art: JeArt


class NichtPruefbar(_Streng):
    """`ziffer` ist eine Ziffer des Falls in gültiger Form oder ein Platzhalter („Zeile 3“, „Diagnose 2“,
    „Diagnosen“, „Fall“), nie ein Rohwert aus dem Fall."""

    ziffer: str
    grund: str


class Beleg(_Streng):
    """Quelle einer Aussage: der Tool-Aufruf und was er geliefert hat."""

    quelle: str
    aussage: str


class Ergebnis(_Streng):
    """`data` der vier Prüfer mit einer Fehlerart. `fehler` ist verbindlich (Vertrag Phase 3, 3.4)."""

    fehler: list[Fehler]
    begruendung: str
    belege: list[Beleg]
    verworfen: list[str]
    nicht_pruefbar: list[NichtPruefbar]
    nicht_gefunden: list[str]


class ErgebnisEbm(Ergebnis):
    bekannte_ziffern: list[str]


class ModellFund(_Streng):
    art: str
    ziffern: list[str]


class ModellAntwort(_Streng):
    """Ausgabe des Modells: die Funde aus den Tool-Ergebnissen und eine Begründung."""

    fehler: list[ModellFund]
    begruendung: str


# -- Formen ----------------------------------------------------------------------------------
def ist_ziffer(wert: Any) -> bool:
    return isinstance(wert, str) and ZIFFER_FORM.fullmatch(wert) is not None


def ist_platzhalter(wert: Any) -> bool:
    return isinstance(wert, str) and _PLATZ_FORM.fullmatch(wert) is not None


def quartal_teile(quartal: Any) -> tuple[int, int] | None:
    """'2025-Q4' → (2025, 4). Streng: ASCII-Ziffern, Jahr 2000–2099, Q1–Q4, kein Zeichen davor oder
    danach. Alles andere → None (es wird nichts geraten)."""
    if not isinstance(quartal, str):
        return None
    treffer = _QUARTAL_FORM.fullmatch(quartal)
    if treffer is None:
        return None
    jahr, nummer = int(treffer.group(1)), int(treffer.group(2))
    return (jahr, nummer) if JAHR_MIN <= jahr <= JAHR_MAX else None


def quartal_grenzen(jahr: int, nummer: int) -> tuple[str, str]:
    """Erster Tag des Quartals und erster Tag danach, als ISO-Datum."""
    index = jahr * 4 + nummer
    return date(jahr, 3 * (nummer - 1) + 1, 1).isoformat(), date(
        index // 4, 3 * (index % 4) + 1, 1
    ).isoformat()


def _iso_datum(wert: Any) -> bool:
    if not isinstance(wert, str):
        return False
    try:
        return date.fromisoformat(wert).isoformat() == wert
    except ValueError:
        return False


# -- Fall lesen ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Zeile:
    ziffer: str
    datum: str  # ISO-Datum im abgerechneten Quartal
    anzahl: int


@dataclass
class Abrechnung:
    """Was aus dem Fall gelesen wurde. Enthält nur Kennungen in gültiger Form."""

    quartal: str = ""  # "" = fehlt oder ungültig
    zeilen: list[Zeile] = field(default_factory=list)  # nur vollständig prüfbare Zeilen
    zeilen_gesamt: int = 0  # Einträge in `leistungen`, auch die nicht prüfbaren
    offen: list[str] = field(default_factory=list)  # Ziffern mit mindestens einer nicht prüfbaren Zeile
    diagnosen: list[str] = field(default_factory=list)
    geschlecht: str = ""  # "" = fehlt oder nicht aus der Wertemenge
    alter: int | None = None
    alter_grund: str = ""  # warum das Alter nicht bestimmbar ist
    nicht_pruefbar: list[dict[str, str]] = field(default_factory=list)
    diagnose_hinweise: list[dict[str, str]] = field(default_factory=list)
    fall_offen: bool = False
    _gemeldet: set[tuple[str, str]] = field(default_factory=set, repr=False)
    _voll: bool = field(default=False, repr=False)

    def ziffern(self) -> list[str]:
        """Ziffern der prüfbaren Zeilen."""
        return sorted({zeile.ziffer for zeile in self.zeilen})

    def alle_ziffern(self) -> list[str]:
        """Alle Ziffern des Falls in gültiger Form, auch die aus nicht prüfbaren Zeilen."""
        return sorted({zeile.ziffer for zeile in self.zeilen} | set(self.offen))

    def melde(self, kennung: str, art: str, grund: str) -> None:
        """Trägt „nicht prüfbar“ ein, je Kennung und Art des Grunds einmal."""
        if (kennung, art) in self._gemeldet:
            return
        self._gemeldet.add((kennung, art))
        if kennung == PLATZ_FALL:
            self.fall_offen = True
        elif ist_ziffer(kennung) and kennung not in self.offen:
            self.offen.append(kennung)
        if len(self.nicht_pruefbar) < MAX_NICHT_PRUEFBAR:
            self.nicht_pruefbar.append({"ziffer": kennung, "grund": grund})
        elif not self._voll:
            self._voll = self.fall_offen = True
            self.nicht_pruefbar.append(
                {
                    "ziffer": PLATZ_FALL,
                    "grund": f"Mehr als {MAX_NICHT_PRUEFBAR} Hinweise; weitere sind nicht einzeln aufgeführt",
                }
            )

    def als_block(self, mit_diagnosen: bool = False) -> str:
        """Datenblock für das Modell: nur geprüfte Kennungen."""
        daten: dict[str, Any] = {
            "quartal": self.quartal or None,
            "leistungen": [{"ziffer": z.ziffer, "datum": z.datum, "anzahl": z.anzahl} for z in self.zeilen],
            "ziffern_nicht_pruefbar": sorted(self.offen),
        }
        if mit_diagnosen:
            daten["diagnosen"] = list(self.diagnosen)
        return json.dumps(daten, ensure_ascii=False, sort_keys=True)


def _lies_alter(payload: dict[str, Any], teile: tuple[int, int] | None) -> tuple[int | None, str]:
    """Alter = Jahr aus `payload["quartal"]` − `geburtsjahr` (Vertrag Phase 3, Abschnitt 2, NP13-8).
    Bewusst nicht das Jahr des Eingangs und nicht `payload["alter"]`. Der Grund nennt nie das Geburtsjahr."""
    if teile is None:
        return None, "Quartal fehlt oder hat nicht die Form JJJJ-Qn"
    geburtsjahr = payload.get("geburtsjahr")
    if isinstance(geburtsjahr, bool) or not isinstance(geburtsjahr, int):
        return None, "Geburtsjahr fehlt oder ist keine ganze Zahl"
    alter = teile[0] - geburtsjahr
    if alter < 0:
        return None, "Geburtsjahr liegt nach dem Leistungsquartal"
    if alter > ALTER_MAX:
        return None, f"Geburtsjahr ergibt ein Alter über {ALTER_MAX} Jahre und ist nicht plausibel"
    return alter, ""


def lies_abrechnung(payload: Any) -> Abrechnung:
    """Das eine Lesen der Abrechnung. Löst keine Ausnahme aus, egal was im Fall steht, und verändert
    `payload` nicht. Ungültige Angaben werden mit Position gemeldet, nie mit ihrem Rohwert."""
    fall = Abrechnung()
    if not isinstance(payload, dict):
        fall.alter_grund = "Fall hat keine lesbare Struktur"
        fall.melde(PLATZ_FALL, "struktur", "Fall hat keine lesbare Struktur")
        return fall

    teile = quartal_teile(payload.get("quartal"))
    von = bis = ""
    if teile is None:
        fall.melde(
            PLATZ_FALL,
            "quartal",
            "Quartal fehlt oder hat nicht die Form JJJJ-Qn; Leistungstage sind keinem Quartal zuzuordnen",
        )
    else:
        fall.quartal = payload["quartal"]
        von, bis = quartal_grenzen(*teile)
    fall.alter, fall.alter_grund = _lies_alter(payload, teile)
    geschlecht = payload.get("geschlecht")
    if isinstance(geschlecht, str) and geschlecht.strip() in GESCHLECHTER:
        fall.geschlecht = geschlecht.strip()

    leistungen = payload.get("leistungen")
    if not isinstance(leistungen, list):
        fall.melde(PLATZ_FALL, "leistungen", "Feld leistungen fehlt oder ist keine Liste")
        leistungen = []
    fall.zeilen_gesamt = len(leistungen)
    if len(leistungen) > MAX_ZEILEN_GELESEN:
        fall.melde(
            PLATZ_FALL,
            "zu viele zeilen",
            f"Mehr als {MAX_ZEILEN_GELESEN} Zeilen: Zeilen ab Nummer {MAX_ZEILEN_GELESEN + 1} nicht gelesen",
        )
        leistungen = leistungen[:MAX_ZEILEN_GELESEN]
    for nummer, roh in enumerate(leistungen, start=1):
        if not isinstance(roh, dict):
            fall.melde(f"Zeile {nummer}", "form", "kein Objekt, nicht geprüft")
            continue
        ziffer, datum, anzahl = roh.get("ziffer"), roh.get("datum"), roh.get("anzahl")
        ziffer = ziffer.strip() if isinstance(ziffer, str) else ziffer
        if not ist_ziffer(ziffer):
            fall.melde(
                f"Zeile {nummer}", "form", "Ziffer hat keine gültige Form (fünf Ziffern), nicht geprüft"
            )
        elif nummer > MAX_ZEILEN:
            fall.melde(
                ziffer,
                "obergrenze",
                f"steht hinter Zeile {MAX_ZEILEN} und wurde nicht geprüft (Zeile {nummer})",
            )
        elif not _iso_datum(datum):
            fall.melde(ziffer, "datum", f"Zeile {nummer}: Datum ungültig, Zeile nicht geprüft")
        elif von and not von <= datum < bis:
            fall.melde(
                ziffer,
                "quartal",
                f"Zeile {nummer}: Leistungsdatum liegt außerhalb des abgerechneten Quartals, Zeile nicht gezählt",
            )
        elif isinstance(anzahl, bool) or not isinstance(anzahl, int) or anzahl < 1:
            fall.melde(ziffer, "anzahl", f"Zeile {nummer}: Anzahl ungültig, Zeile nicht geprüft")
        else:
            fall.zeilen.append(Zeile(ziffer, datum, anzahl))
    if len(fall.alle_ziffern()) > MAX_ZIFFERN:
        # `ausschluss_pruefen` lehnt mehr verschiedene Ziffern ab. Damit das nicht nur ein Prüfer weiß,
        # steht es bei allen: Der ganze Fall ist nicht prüfbar.
        fall.melde(
            PLATZ_FALL,
            "ziffern",
            f"Mehr als {MAX_ZIFFERN} verschiedene Ziffern: Ausschlüsse lassen sich nicht prüfen",
        )

    diagnosen = payload.get("diagnosen", [])
    if not isinstance(diagnosen, list):
        fall.diagnose_hinweise.append(
            {
                "ziffer": PLATZ_DIAGNOSEN,
                "grund": "Feld diagnosen ist keine Liste, keine Diagnose berücksichtigt",
            }
        )
        diagnosen = []
    if len(diagnosen) > MAX_ZEILEN:
        fall.diagnose_hinweise.append(
            {
                "ziffer": PLATZ_DIAGNOSEN,
                "grund": f"Mehr als {MAX_ZEILEN} Diagnosen: Rest nicht berücksichtigt",
            }
        )
        diagnosen = diagnosen[:MAX_ZEILEN]
    for nummer, roh in enumerate(diagnosen, start=1):
        code = roh.strip() if isinstance(roh, str) else roh
        if not isinstance(code, str) or not ICD_FORM.fullmatch(code):
            if len(fall.diagnose_hinweise) < MAX_NICHT_PRUEFBAR:
                fall.diagnose_hinweise.append(
                    {"ziffer": f"Diagnose {nummer}", "grund": "keine Codeform, nicht berücksichtigt"}
                )
        elif code not in fall.diagnosen:
            fall.diagnosen.append(code)
    return fall


def aus_block(daten: Any) -> Abrechnung:
    """Liest den Datenblock `abrechnung` zurück (Mock). Derselbe Weg wie beim Fall, dazu die Ziffern der
    nicht prüfbaren Zeilen, die im Block nur noch als Liste stehen."""
    fall = lies_abrechnung(daten)
    offen = daten.get("ziffern_nicht_pruefbar") if isinstance(daten, dict) else None
    for ziffer in offen if isinstance(offen, list) else []:
        if ist_ziffer(ziffer) and ziffer not in fall.offen:
            fall.offen.append(ziffer)
    return fall


def zaehle_zeilen(payload: Any) -> int:
    """Kennzahl `zeilen`: Einträge in `leistungen`, auch die nicht prüfbaren. Keine Liste → 0."""
    zeilen = payload.get("leistungen") if isinstance(payload, dict) else None
    return len(zeilen) if isinstance(zeilen, list) else 0


# -- Funde -----------------------------------------------------------------------------------
def sortiere_fehler(fehler: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ohne Dubletten und in der Reihenfolge des Solls: nach Fehlerart, dann nach Ziffern."""
    eindeutig = {(eintrag["art"], tuple(sorted(eintrag["ziffern"]))) for eintrag in fehler}
    return [
        {"art": art, "ziffern": list(ziffern)}
        for art, ziffern in sorted(eindeutig, key=lambda fund: (ARTEN.index(fund[0]), fund[1]))
    ]


def zaehle_je_art(fehler: list[dict[str, Any]]) -> dict[str, int]:
    zahl = dict.fromkeys(ARTEN, 0)
    for eintrag in fehler:
        zahl[eintrag["art"]] += 1
    return zahl


def eindeutig(eintraege: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """Einträge „nicht prüfbar“ ohne Dubletten, Reihenfolge bleibt."""
    gesehen: set[tuple[str, str]] = set()
    ergebnis: list[dict[str, str]] = []
    for eintrag in eintraege:
        schluessel = (eintrag["ziffer"], eintrag["grund"])
        if schluessel not in gesehen:
            gesehen.add(schluessel)
            ergebnis.append({"ziffer": eintrag["ziffer"], "grund": eintrag["grund"]})
    return ergebnis


# -- Prüfung eines Modelltexts ---------------------------------------------------------------
_ZIFFER_IM_TEXT = re.compile(r"(?<!\d)\d{5}(?!\d)")
_ICD_IM_TEXT = re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{2}(?:\.\d{1,2})?(?![A-Za-z0-9])")
_ZAHL = re.compile(r"\d+")  # jede Ziffernfolge, auch in anderen Schriften
_ZEICHEN = re.compile(r"[<>{}`\[\]]|fall_daten", re.IGNORECASE)
_PERSON = re.compile(r"\b(?:Herr|Herrn|Frau|Dr\.|Prof\.)(?=\s|$)|SYN-P-")
_ZAHLWORT = re.compile(
    r"\b(?:null|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|zwanzig|dreißig|vierzig|fünfzig|"
    r"sechzig|siebzig|achtzig|neunzig|hundert|tausend|dutzend|doppelt|dreifach|einmal|mehrmals)",
    re.IGNORECASE,
)
# Entwarnung, Freigabe, Bestätigung. Bewusst weit: Im Zweifel gilt der feste Satz.
_ENTWARNUNG = re.compile(
    r"\bkein(?:e|en|er|em|es|erlei)?\s+(?:\w+\s+)?(?:auffälligkeit|fehler|beanstandung|fund|handlungsbedarf|"
    r"problem|mangel|mängel|einwand|einwände|bedenken|verstoß|verstöße|korrektur|änderung)"
    r"|\bnichts?\s+(?:zu\s+)?beanstande"
    r"|\bohne\s+(?:\w+\s+)?(?:auffälligkeit|beanstandung|fehler|fund|änderung|einwand|mangel|mängel|korrektur)"
    r"|\bin\s+ordnung\b|\bunauffällig|\bkorrekt(?!ur)|\brichtig|\beinwandfrei|\bfehlerfrei|\bordnungsgemäß"
    r"|\bunbedenklich|(?<!nicht\s)\bzulässig|\bproblemlos|\bentwarnung|\bhandlungsbedarf"
    r"|(?<!nicht\s)\babrechenbar|\babgerechnet\s+werden|\babzurechnen"
    r"|\bfreigabe|\bfreigeb|\bfreigegeben|\bfreizugeben|\bgenehmig|\bbestätig|\bbestanden\b|\bplausibel"
    r"|(?<!nicht\s)\berfüllt|\bbegründet\b|\bgedeckt\b|\bbekannt\b|(?<!nicht\s)\bhinterlegt\b"
    r"|\b(?:bereits|schon|abschließend|vollständig|erfolgreich)\s+geprüft"
    r"|\bdarf\b|\bdürfen\b|\bkann\s+bleiben|\bkönnen\s+bleiben"
    # Zurücknahme eines Funds oder einer Handlung (Gegenbeispiele aus der Nacharbeit B27-4)
    r"|\bnicht\s+(?:\w+\s+)?(?:gestrichen|streichen|zurück\w*|nach\w*|auffällig|nötig|erforderlich)"
    r"|\bentf[aä]ll|\bunbegründet|\bfehlalarm|\bunrecht|\bfalsch|\birrtum|\birrtümlich|\bunproblematisch"
    r"|\blassen\b|\bbelassen|\bdurchwinken|\bgesund|\bpatient|\babrechnen\b|\bohne\s+weitere|\bohne\s+befund",
    re.IGNORECASE,
)
# Vorschlag einer anderen Ziffer, einer Diagnose, eines Werts oder eine medizinische Aussage.
_UNERLAUBT = re.compile(
    r"\bersetz|\bstattdessen|\bstatt\b|\banstelle|\banstatt|\balternativ|\bbesser|\bhöher|\bgünstiger"
    r"|\bansetz|\banzusetz|\bangesetzt|\bzusätzlich|\bergänz|\bnachtr[aä]g|\bnachzutragen|\bnachreich"
    r"|\bnachzureichen|\bhinzu|\bkodier|\bcodier|\beintragen|\beinzutragen|\bdokumentier|\bändern\b|\bgeändert"
    r"|\bumstell|\bwechsel|\btausch|\bempf(?:ehl|ohl|iehl)"
    r"|\bpunkt(?:e|en|zahl|wert|summe)?\b|\beuro\b|€"
    r"|\bmedizinisch|\bindiziert|\bindikation|\bangezeigt|\bnotwendig|\btherap",
    re.IGNORECASE,
)
_HANDLUNG = re.compile(r"streich|zurückstell|zurückzustell|rückfrage|nachfrag|nachzufrag", re.IGNORECASE)


def zahlen_in(text: str) -> set[str]:
    """Ziffernfolgen eines festen Texts aus dem Code: Nur diese darf ein Modelltext wiederholen."""
    return set(_ZAHL.findall(text))


def pruefe_modelltext(
    text: str,
    *,
    ziffern: Iterable[str],
    icd: Iterable[str] = (),
    zahlen: Iterable[str] = (),
    pflicht: Iterable[str] = (),
    max_laenge: int = MAX_BEGRUENDUNG,
    handlung: bool = False,
) -> str | None:
    """Grund, warum ein Text des Modells nicht verwendet wird, oder None.

    Geprüft wird: Länge; keine Zeichen einer Datenstruktur; nur Ziffern und Diagnosecodes aus `ziffern`
    und `icd`; jede weitere Zahl steht in `zahlen` (Werte aus dem Code); kein Zahlwort; keine
    Entwarnung, Freigabe oder Bestätigung; kein Vorschlag einer anderen Ziffer, einer Diagnose, eines
    Punktwerts und keine medizinische Aussage; kein Hinweis auf eine Person; jede Ziffer aus `pflicht`
    ist genannt; mit `handlung` nennt der Text Streichen, Zurückstellen oder Rückfrage.

    Die Prüfung ist eine Wortprüfung, kein Verständnis des Satzes: Sie verwirft im Zweifel. Sie erkennt
    nicht jede falsche Aussage (Grenzen in STAND, Absatz „Nacharbeit B27/B28“)."""
    if not text:
        return "leer"
    if len(text) > max_laenge:
        return "zu lang"
    if _ZEICHEN.search(text):
        return "enthält Zeichen einer Datenstruktur"
    erlaubte_ziffern, erlaubte_icd = set(ziffern), set(icd)
    if set(_ZIFFER_IM_TEXT.findall(text)) - erlaubte_ziffern:
        return "nennt eine Ziffer, die nicht dazugehört"
    if set(_ICD_IM_TEXT.findall(text)) - erlaubte_icd:
        return "nennt einen Diagnosecode, der nicht dazugehört"
    rest = _ICD_IM_TEXT.sub(" ", _ZIFFER_IM_TEXT.sub(" ", text))
    if set(_ZAHL.findall(rest)) - set(zahlen):
        return "nennt eine Zahl, die nicht aus dem Code stammt"
    if _ZAHLWORT.search(text):
        return "nennt eine Zahl als Wort"
    if _ENTWARNUNG.search(text):
        return "enthält eine Entwarnung, Freigabe oder Bestätigung"
    if _UNERLAUBT.search(text):
        return "schlägt eine andere Ziffer, eine Diagnose oder einen Wert vor oder urteilt medizinisch"
    if _PERSON.search(text):
        return "enthält einen Hinweis auf eine Person"
    if any(ziffer not in text for ziffer in pflicht):
        return "nennt nicht jede Ziffer der Funde"
    if handlung and not _HANDLUNG.search(text):
        return "nennt weder Streichen noch Zurückstellen noch Rückfrage"
    return None


# -- Ergebnis der Regel (vier Prüfer mit einer Fehlerart) ------------------------------------
@dataclass(frozen=True)
class Treffer:
    ziffern: tuple[str, ...]
    satz: str  # ein Satz für die Bausteinbegründung; nennt jede Ziffer des Treffers


@dataclass
class Pruefung:
    """Was die Regel im Code über die Tools festgestellt hat."""

    treffer: list[Treffer] = field(default_factory=list)
    belege: list[dict[str, str]] = field(default_factory=list)
    nicht_pruefbar: list[dict[str, str]] = field(default_factory=list)
    nicht_gefunden: list[str] = field(default_factory=list)  # Ziffern, die das Tool nicht kennt
    tool_ergebnisse: list[dict[str, Any]] = field(default_factory=list)
    geprueft: int = 0  # Zahl der Tool-Aufrufe mit Ergebnis
    bekannte_ziffern: list[str] = field(default_factory=list)

    def tool(self, name: str, eingabe: dict[str, Any], ergebnis: dict[str, Any], betrifft: list[str]) -> bool:
        """Merkt einen Tool-Aufruf. False, wenn das Tool einen Eingabefehler meldet: Dann sind die
        Ziffern in `betrifft` nicht prüfbar, ohne Angabe der ganze Fall."""
        self.tool_ergebnisse.append({"tool": name, "eingabe": eingabe, "ergebnis": ergebnis})
        if "fehler" in ergebnis:
            for kennung in betrifft or [PLATZ_FALL]:
                self.offen(kennung, f"{name} hat die Eingabe nicht angenommen; Prüfung nicht durchgeführt")
            return False
        self.geprueft += 1
        return True

    def offen(self, kennung: str, grund: str) -> None:
        eintrag = {"ziffer": kennung, "grund": grund}
        if eintrag not in self.nicht_pruefbar:
            self.nicht_pruefbar.append(eintrag)

    def beleg(self, quelle: str, aussage: str) -> None:
        self.belege.append({"quelle": quelle, "aussage": aussage})

    def funde(self) -> list[tuple[str, ...]]:
        return sorted({treffer.ziffern for treffer in self.treffer})


Regel = Callable[[Abrechnung], Pruefung]


def bausteintext(art: str, tool: str, pruefung: Pruefung, offen: int = 0) -> str:
    """Fester Satz aus den Tool-Ergebnissen. Dient dem Mock und als Ersatz für einen Modelltext."""
    if pruefung.treffer:
        text = " ".join(treffer.satz for treffer in pruefung.treffer)
    else:
        text = f"Kein Fund der Art {art}; {pruefung.geprueft} Aufruf(e) von {tool} ausgewertet."
    if offen:
        text += f" {offen} Angabe(n) nicht prüfbar."
    return text


# -- Abgleich der Modellantwort mit den Tool-Ergebnissen -------------------------------------
def _kennung(wert: Any) -> str:
    """Kennung aus einer Modellantwort für `verworfen`; alles andere wird nicht wiederholt."""
    return wert if ist_ziffer(wert) else "(ungültige Kennung)"


def abgleich(
    art: str, antwort: ModellAntwort | None, fall: Abrechnung, pruefung: Pruefung, ersatz: str
) -> tuple[str, list[str]]:
    """Gibt (Begründung, verworfen) zurück. Die Funde selbst kommen nie aus der Antwort. Der Text des
    Modells gilt nur, wenn seine Fundliste stimmt und der Text die Prüfung im Code besteht. Ohne Fund
    gibt es nichts zu begründen: Dann gilt immer der feste Satz."""
    if antwort is None:
        return ersatz, ["Modell lieferte keine gültige Ausgabe; Begründung aus Bausteinen"]
    funde = set(pruefung.funde())
    verworfen: list[str] = []
    gemeldet: set[tuple[str, ...]] = set()
    for eintrag in antwort.fehler:
        ziffern = tuple(sorted(eintrag.ziffern)) if art == "ausschluss" else tuple(eintrag.ziffern)
        if eintrag.art == art and ziffern in funde:
            gemeldet.add(ziffern)
            continue
        kennungen = ", ".join(_kennung(z) for z in eintrag.ziffern[:8])
        art_text = eintrag.art if eintrag.art in ARTEN else "(andere Art)"
        verworfen.append(f"Fund des Modells ohne Tool-Bestätigung: {art_text} [{kennungen}]")
    for ziffern in sorted(funde - gemeldet):
        verworfen.append(f"Modell nennt Fund der Tools nicht: {art} [{', '.join(ziffern)}]")
    text = " ".join(antwort.begruendung.split())
    if text != ersatz:
        if not funde:
            verworfen.append("Begründung des Modells nicht übernommen: ohne Fund gilt der feste Satz")
        else:
            grund = pruefe_modelltext(
                text,
                ziffern=fall.alle_ziffern(),
                icd=fall.diagnosen,
                zahlen=zahlen_in(ersatz),
                pflicht=[ziffer for ziffern in funde for ziffer in ziffern],
            )
            if grund:
                verworfen.append(f"Begründung des Modells verworfen: {grund}")
    if verworfen:
        return ersatz, verworfen
    return text, []


# -- Mock ------------------------------------------------------------------------------------
def mock_antwort(art: str, tool: str, regel: Regel, req: LLMRequest) -> dict[str, Any]:
    """Mock-Handler der Prüfer: rechnet mit derselben Regel und denselben Tools aus dem Datenblock
    `abrechnung`. Er liest weder Gold noch den Block mit den Tool-Ergebnissen."""
    daten = json.loads(req.case_data[BLOCK_FALL])
    pruefung = regel(aus_block(daten))
    offen = daten.get("anzahl_nicht_pruefbar", 0) if isinstance(daten, dict) else 0
    return {
        "fehler": [{"art": art, "ziffern": list(ziffern)} for ziffern in pruefung.funde()],
        "begruendung": bausteintext(art, tool, pruefung, offen if isinstance(offen, int) else 0),
    }


# -- Basis der vier Agenten ------------------------------------------------------------------
class AbrPruefer(Agent):
    """Regel im Code, Begründung vom Modell, Abgleich im Code. Bricht nie ab: `outcome` ist immer `ok`."""

    art: ClassVar[str]
    tool: ClassVar[str]  # Name des Lookup-Tools, auf dem die Regel beruht
    instruction: ClassVar[str]
    mit_diagnosen: ClassVar[bool] = False
    output_model = Ergebnis

    @staticmethod
    def regel(fall: Abrechnung) -> Pruefung:
        raise NotImplementedError

    def zusatz(self, pruefung: Pruefung) -> dict[str, Any]:
        """Weitere Ergebnisfelder des Agenten."""
        return {}

    async def handle(self, task: Task) -> StepResult:
        fall = lies_abrechnung(self.case(task).get("payload"))
        pruefung = type(self).regel(fall)
        offen = eindeutig(
            [
                *fall.nicht_pruefbar,
                *(fall.diagnose_hinweise if self.mit_diagnosen else []),
                *pruefung.nicht_pruefbar,
            ]
        )
        ersatz = bausteintext(self.art, self.tool, pruefung, len(offen))
        block = json.loads(fall.als_block(self.mit_diagnosen))
        block["anzahl_nicht_pruefbar"] = len(offen)
        system, version = load_prompt(self.name)
        try:
            antwort: ModellAntwort | None = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=self.instruction,
                output_model=ModellAntwort,
                prompt_version=version,
                case_data={
                    BLOCK_FALL: json.dumps(block, ensure_ascii=False, sort_keys=True),
                    BLOCK_TOOLS: json.dumps(pruefung.tool_ergebnisse, ensure_ascii=False, sort_keys=True),
                },
                tier=self.spec.tier or "worker",
                knowledge=regeln.load("abrechnung"),
                case_id=task.case_id,
                trace_id=task.trace_id,
            )
        except LLMOutputError:  # keine gültige Ausgabe: Das Ergebnis folgt ohnehin aus den Tools
            antwort = None
        begruendung, verworfen = abgleich(self.art, antwort, fall, pruefung, ersatz)
        funde = pruefung.funde()
        data = {
            "fehler": [{"art": self.art, "ziffern": list(ziffern)} for ziffern in funde],
            "begruendung": begruendung,
            "belege": pruefung.belege,
            "verworfen": verworfen,
            "nicht_pruefbar": offen,
            "nicht_gefunden": sorted(set(pruefung.nicht_gefunden)),
            **self.zusatz(pruefung),
        }
        note = f"{len(funde)} Fund(e) {self.art}"
        if offen:
            note += f", {len(offen)} Angabe(n) nicht prüfbar"
        return StepResult(data=data, note=note)


# -- Texte aus früheren Ergebnissen ----------------------------------------------------------
def sicherer_grund(wert: Any, ziffern: Iterable[str], max_laenge: int = 300) -> str:
    """Grund oder Beleg aus dem Ergebnis eines früheren Schritts, bevor er in einen Bericht oder einen
    Modellaufruf geht. Die Schritte schreiben feste Sätze mit Kennungen des Falls; was eine fremde Ziffer,
    einen Diagnosecode oder Zeichen einer Datenstruktur enthält, wird durch einen festen Satz ersetzt."""
    text = " ".join(wert.split())[:max_laenge] if isinstance(wert, str) else ""
    if not text:
        return "ohne Angabe eines Grunds"
    fremd = set(_ZIFFER_IM_TEXT.findall(text)) - set(ziffern)
    if fremd or _ICD_IM_TEXT.search(text) or _ZEICHEN.search(text) or _PERSON.search(text):
        return "Grund nicht übernommen (enthält Angaben, die nicht zum Fall gehören)"
    return text


def ziffern_im_text(wert: Any) -> set[str]:
    """Fünfstellige Zahlen in einem beliebigen Wert (als JSON-Text gelesen)."""
    return set(_ZIFFER_IM_TEXT.findall(json.dumps(wert, ensure_ascii=False, default=str)))
