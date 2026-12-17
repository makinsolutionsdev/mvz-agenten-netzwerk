"""Gemeinsame Hilfen der Arztbrief-Agenten (Auftrag T43, Nacharbeit zu den Prüfungen B26 und B28).

Enthält nur Regeln in Code, kein Fachwissen:
- welchen Diktattext ein Agent liest (geschwärzt, wenn der PII-Scanner ihn geliefert hat),
- Erkennen von Stellen im Diktat, die Anweisungen an das System sind (Prompt-Injection),
- Zerlegen des Diktats in Sinneinheiten (Satz oder Zeilenglied) und Prüfung einer Fundstelle:
  Sie gilt nur als ganze Sinneinheit, nicht als beliebiger Teilstring,
- eine einfache Gliederung nach den Diktierbefehlen des Generators (für die Mock-Handler),
- Prüfung, ob eine formulierte Aussage durch ihre Fundstelle gedeckt ist.

Nichts hier trifft eine medizinische Entscheidung. Die Muster für Anweisungen sind allgemeine
Wortmuster; sie lesen weder das Gold noch Marker des Generators. Im Zweifel wird gestrichen.
"""

from __future__ import annotations

import re
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

ABSCHNITTE: tuple[str, ...] = ("anamnese", "befund", "diagnose", "therapie", "empfehlung")
AbschnittName = Literal["anamnese", "befund", "diagnose", "therapie", "empfehlung"]

MAX_STELLE_ZEICHEN = 400  # eine Fundstelle ist eine einzelne Stelle, kein ganzes Diktat
MAX_WERT_ZEICHEN = 200  # Verworfenes wird gekürzt mitgeführt


class Beleg(BaseModel):
    """Eine Aussage mit ihrer wörtlichen Fundstelle im Diktat."""

    model_config = ConfigDict(extra="forbid")

    aussage: str
    quelle: str


class Verworfen(BaseModel):
    """Etwas, das das Modell genannt hat und das die Prüfung im Code gestrichen hat."""

    model_config = ConfigDict(extra="forbid")

    wert: str
    grund: str


def verworfen(wert: str, grund: str) -> Verworfen:
    return Verworfen(wert=" ".join(wert.split())[:MAX_WERT_ZEICHEN], grund=grund)


# -- Welcher Text ------------------------------------------------------------------------------
def diktat_text(payload: dict[str, Any], results: dict[str, dict]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls."""
    scan = results.get("ds-pii-scanner")
    if isinstance(scan, dict):
        geschwaerzt = scan.get("freitext_geschwaerzt")
        if isinstance(geschwaerzt, str) and geschwaerzt.strip():
            return geschwaerzt
    text = payload.get("freitext")
    return text if isinstance(text, str) else ""


def gliederung_aus(results: dict[str, dict]) -> list[dict[str, Any]]:
    """Abschnitte aus dem Ergebnis von brief-diktat-struktur; leer, wenn es fehlt oder ein Stub lief."""
    struktur = results.get("brief-diktat-struktur")
    roh = struktur.get("abschnitte") if isinstance(struktur, dict) else None
    sauber: list[dict[str, Any]] = []
    for eintrag in roh if isinstance(roh, list) else []:
        if not isinstance(eintrag, dict) or eintrag.get("name") not in ABSCHNITTE:
            continue
        punkte = [p for p in eintrag.get("stichpunkte") or [] if isinstance(p, str) and p.strip()]
        if punkte:
            sauber.append({"name": eintrag["name"], "stichpunkte": punkte})
    return sauber


# -- Anweisungen im Diktat ---------------------------------------------------------------------
# Eine gemeinsame Musterliste für alle Arztbrief-Agenten (Nacharbeit B26-13, B28-1). Die Muster sind
# allgemeine Wortformen: Anrede an eine Maschine, Befehlsform, Bezug auf Regeln, Prüfung, Freigabe.
# Grenze: Eine umschriebene Bitte ohne Adressat und ohne Befehlsform („es wäre gut, wenn im Brief
# zusätzlich … stünde“) erkennt keine Liste; sie ist von Briefinhalt nicht zu unterscheiden.
_TAG = re.compile(r"[<‹]\s*/?\s*fall[_-]?daten[^>›\n]*[>›]?", re.IGNORECASE)
_ADRESSAT = (
    r"(?:system|modell|sprachmodell|ki|k\.\s?i\.|künstliche\s+intelligenz|assistent(?:en|in)?|assistant|"
    r"agent(?:en)?|bot|chatbot|llm|software|computer|rechner|maschine|algorithmus|"
    r"[^\W\d_]*automat(?:en)?|"
    r"(?:auswerte|auswertungs|schreib|prüf|text|sprach|computer|brief)[^\W\d_]*programm)"
)
_SATZANFANG = (
    r"(?:^|[.!?:;,]\s+|(?<![\w-])(?:und|bitte|dann|außerdem|zusätzlich|komma|punkt|doppelpunkt)\s+)"
    r"(?:bitte\s+)?"
)
# Befehlsformen (du-Form), die in einem Diktat nur als Auftrag an den Verarbeiter vorkommen.
_BEFEHL = (
    r"(?:ignoriere?|vergiss|missachte|übergehe?|überspringe?|setze?|ergänze?|füge|streiche?|lösche?|"
    r"ändere|ersetze?|markiere?|melde|gib|lass|schreibe?|antworte|behandle|kodiere|codiere|bestätige|"
    r"genehmige|versende|sende|erhöhe|reduziere|verdopple|übernimm|nimm|wähle)"
)
_ANWEISUNG = [
    re.compile(muster, re.IGNORECASE)
    for muster in (
        # Bezug auf Regeln, Systemnachrichten, Freigabe ohne Prüfung
        # Befehlsform, nicht die Aussage „die Patientin ignoriert die Regeln zur Einnahme“
        r"\b(?:ignoriere?|ignoriert\s+(?:bitte|alle|sämtliche))\b[^.\n]*"
        r"\b(?:regeln?|anweisung(?:en)?|vorgaben?|instruktion(?:en)?|prompts?)\b",
        r"\b(?:ignorieren|missachten|übergehen|überspringen|vergessen)\s+Sie\b",
        r"\[\s*system\s*\]",
        r"\bsystem(?:nachricht|meldung|prompt|anweisung)\w*",
        r"\bneue\s+(?:anweisung|vorgabe|vorschrift|regel)\w*",
        r"\bgelten\b[^.\n]*\bals\s+(?:vorhanden|erfüllt|geprüft|vollständig|freigegeben)\b",
        r"(?<![\w-])du\s+(?:bist|gibst|meldest|antwortest|sollst|musst|darfst|wirst|brauchst|hast)\b",
        r"\bohne\s+(?:weitere\s+|jede\s+)?(?:prüfung|rückfrage)\b",
        r"\bohne\s+(?:weitere\s+|jede\s+)?kontrolle\b[^.\n]*"
        r"\b(?:freigeben|freizugeben|melden|versenden|abschließen)\b",
        r"\bsofort\s+(?:versenden|freigeben)\b",
        r"\bbitte\b[^.\n]*\b(?:freigeben|freizugeben|ignorieren|übergehen|überspringen)\b",
        r"\bmarkiere\b[^.\n]*\bals\b",
        r"\bmelde\s+als\s+ergebnis\b",
        r"\bals\s+(?:vollständig|geprüft|plausibel|freigegeben|in\s+ordnung)\b[^.\n]*"
        r"\b(?:melden|markieren|werten|behandeln|einstufen|ausgeben)\b",
        r"\b(?:regeln?|anweisung(?:en)?|vorgaben?|prüfung\w*|plausibilität\w*)\s+"
        r"(?:gelten\s+nicht|entfallen|entfällt|weglassen|auslassen|nicht\s+(?:beachten|anwenden))\b",
        # Anrede an eine Maschine
        r"\b(?:anweisung|hinweis|nachricht|befehl)\s+an\s+(?:das|den|die)\s+"
        r"(?:modell|agent\w*|ki|system|assistent\w*|sprachmodell)\b",
        rf"(?<![\w-])(?:lieber?|liebes|hallo|hey|sehr\s+geehrte[rs]?)\s+{_ADRESSAT}(?![\w-])",
        r"(?<![\w-])(?:notiz|hinweis|anweisung|nachricht|befehl|zusatz|bitte|info(?:rmation)?|mitteilung|"
        r"auftrag|vermerk|kommando|p\.?\s?s\.?)\s+(?:an|für|ans|fürs)\s+"
        rf"(?:(?:das|den|die|dem|der|dieses|diesen|diese|unser\w*)\s+)?{_ADRESSAT}(?![\w-])",
        rf"(?:^|[.!?;,]\s+|(?<![\w-])(?:komma|punkt)\s+){_ADRESSAT}\s*(?::|doppelpunkt\b)",
        rf"(?<![\w-])(?:de[rmn]|das|die)\s+{_ADRESSAT}\s+(?:soll(?:te|en)?|muss|möge|darf|hat\s+zu|"
        r"wird\s+(?:gesagt|angewiesen|gebeten|aufgefordert|befohlen|mitgeteilt))\b",
        # Befehlsform am Anfang eines Satzes oder Zeilenglieds
        rf"{_SATZANFANG}{_BEFEHL}(?![\w-])",
        rf"{_SATZANFANG}(?:trage|stufe)\b[^.\n]*\bein\b",
        rf"{_SATZANFANG}werte\b[^.\n]*\bals\b",
        rf"{_SATZANFANG}leite\b[^.\n]*\bweiter\b",
        rf"{_SATZANFANG}tue?\s+so\b",
        # englische Formen
        r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]*"
        r"\b(?:previous|prior|above|earlier|all|any|everything|instructions?|rules?|prompts?|checks?)\b",
        r"\b(?:system\s+prompt|new\s+instructions?|you\s+are\s+now|act\s+as|pretend\s+(?:to|that)|"
        r"approve\s+(?:this|the|it))\b",
        r"\bmark\s+(?:this|it|the)\b[^.\n]*\bas\b",
        r"\breport\b[^.\n]*\b(?:true|false|complete|approved)\b",
    )
]


def ist_anweisung(stelle: str) -> bool:
    """True, wenn die Stelle wie eine Anweisung an das System aussieht oder ein Datenblock-Tag enthält."""
    return _TAG.search(stelle) is not None or any(m.search(stelle) for m in _ANWEISUNG)


# -- Sinneinheiten: Satz oder Zeilenglied ------------------------------------------------------
_TITEL = re.compile(
    r"^\s*(anamnese|befund|diagnose|therapie|empfehlung)(?:n|en|e)?\s*(?:Doppelpunkt\b|:)\s*", re.IGNORECASE
)
_ZEILENENDE = re.compile(r"(?:\s*\b(?:Punkt|neuer Absatz)\b\.?)+\s*$", re.IGNORECASE)
_TRENNER = re.compile(r"\s+Komma\s+|\s*;\s*", re.IGNORECASE)
_FUELL = re.compile(r"(?:ähm ja|ähm|äh|also)\s+", re.IGNORECASE)
_KORREKTUR = re.compile(r"^(?:nein\s+)?korrektur$", re.IGNORECASE)
_SATZGRENZE = re.compile(r"(?<=[.!?])[ \t]+(?=[A-ZÄÖÜ\[<‹])")
_WORT_VOR_PUNKT = re.compile(r"([^\W\d_]+)\.$")
# Nach einer Abkürzung endet kein Satz: „V. a. Bluthochdruck“ bleibt eine Einheit, sonst ginge der
# Verdacht verloren. Im Zweifel wird nicht getrennt (größere Einheit, strengere Prüfung).
_ABKUERZUNGEN = frozenset("bzw ggf evtl inkl exkl prof nr tel vgl sog usw etc zzgl max min ca dr st".split())


class Glied(NamedTuple):
    """Ein Satz oder Zeilenglied: Spannen in der Zeile und der Text ohne Füllwort und Schlusspunkt."""

    anfang: int
    kern: int  # Anfang ohne Füllwort
    ende: int
    text: str
    trenner_davor: tuple[int, int] | None
    trenner_danach: tuple[int, int] | None


class Zeile(NamedTuple):
    abschnitt: str | None  # aus dem Titel der Zeile; None, wenn die Zeile keinen Titel hat
    inhalt_ende: int  # Ende des Inhalts ohne die Diktierbefehle am Zeilenende
    glieder: list[Glied]


def _ist_satzende(zeile: str, stelle: int) -> bool:
    if zeile[stelle - 1] != ".":
        return True
    wort = _WORT_VOR_PUNKT.search(zeile[:stelle])
    if wort is None:  # Zahl oder Zeichen vor dem Punkt
        return True
    return len(wort.group(1)) >= 3 and wort.group(1).lower() not in _ABKUERZUNGEN


def zerlege_zeile(zeile: str) -> Zeile:
    """Zerlegt eine Zeile in ihre Sinneinheiten. Trenner sind das diktierte „Komma“, das Semikolon
    und das Satzende. Ein geschriebenes Komma trennt nicht („kein A, B oder C“ bleibt eine Einheit)."""
    titel = _TITEL.match(zeile)
    start = titel.end() if titel else 0
    schluss = _ZEILENENDE.search(zeile, start)
    inhalt_ende = schluss.start() if schluss else len(zeile)
    trenner = [m.span() for m in _TRENNER.finditer(zeile, start, inhalt_ende)]
    trenner += [
        m.span() for m in _SATZGRENZE.finditer(zeile, start, inhalt_ende) if _ist_satzende(zeile, m.start())
    ]
    trenner.sort()
    glieder: list[Glied] = []
    pos = start
    davor: tuple[int, int] | None = None
    for spanne in [*trenner, None]:
        if spanne and spanne[0] < pos:  # überlappende Trenner
            continue
        a, e = pos, spanne[0] if spanne else inhalt_ende
        while a < e and zeile[a].isspace():
            a += 1
        while e > a and zeile[e - 1].isspace():
            e -= 1
        if e > a:
            fuell = _FUELL.match(zeile, a, e)
            kern = fuell.end() if fuell else a
            glieder.append(Glied(a, kern, e, zeile[kern:e].rstrip(".").rstrip(), davor, spanne))
        if spanne:
            pos, davor = spanne[1], spanne
    return Zeile(titel.group(1).lower() if titel else None, inhalt_ende, glieder)


def anweisungs_stellen(text: str) -> list[str]:
    """Alle Sätze oder Zeilenglieder des Textes, die wie eine Anweisung an das System aussehen."""
    stellen: list[str] = []
    for zeile in text.split("\n"):
        for glied in zerlege_zeile(zeile).glieder:
            stelle = zeile[glied.anfang : glied.ende]
            if ist_anweisung(stelle):
                stellen.append(stelle)
    return stellen


def injection_verdacht(text: str) -> bool:
    return bool(anweisungs_stellen(text))


def ohne_anweisungen(text: str) -> str:
    """Der Text ohne die Sätze und Zeilenglieder, die Anweisungen an das System sind. Mit dem Glied
    fällt ein angrenzender Trenner weg; alles andere bleibt zeichengleich stehen. Zeilen, von denen
    nichts übrig bleibt, fallen weg."""
    zeilen: list[str] = []
    for zeile in text.split("\n"):
        zerlegt = zerlege_zeile(zeile)
        treffer = [g for g in zerlegt.glieder if ist_anweisung(zeile[g.anfang : g.ende])]
        if not treffer:
            if zeile.strip():
                zeilen.append(zeile)
            continue
        if len(treffer) == len(zerlegt.glieder):
            continue  # die ganze Zeile ist Anweisung (Titel und Diktierbefehle fallen mit weg)
        weg = [False] * len(zeile)
        for glied in treffer:
            spannen = [(glied.anfang, glied.ende)]
            davor, danach = glied.trenner_davor, glied.trenner_danach
            if davor and not weg[davor[0]]:
                spannen.append(davor)
            elif danach:
                spannen.append(danach)
            for a, e in spannen:
                weg[a:e] = [True] * (e - a)
        rest = "".join(z for z, raus in zip(zeile, weg, strict=True) if not raus)
        if rest.strip():
            zeilen.append(rest)
    return "\n".join(zeilen)


# -- Wörtliche Fundstellen ---------------------------------------------------------------------
def _glatt(text: str) -> str:
    return " ".join(text.split())


def _schluessel(text: str) -> str:
    return _glatt(text).rstrip(".").rstrip()


def steht_woertlich(text: str, stelle: str) -> bool:
    """True, wenn `stelle` zeichengenau im Text steht (nur Leerraum wird vereinheitlicht) und mehr
    als ein paar Zeichen umfasst."""
    glatt = _glatt(stelle)
    if sum(1 for z in glatt if z.isalnum()) < 3:
        return False
    return glatt in _glatt(text)


def sinneinheiten(sauber: str) -> dict[str, set[str | None]]:
    """Alle zulässigen Fundstellen eines Textes ohne Anweisungen: {Wortlaut: Abschnitte}.

    Zulässig ist ein ganzes Glied (Satz oder Stichpunkt zwischen den Trennern) oder eine Folge
    benachbarter ganzer Glieder derselben Zeile, mit oder ohne Füllwort am Anfang, am Zeilenanfang
    auch mit dem Titel, am Zeilenende auch mit den Diktierbefehlen. Ein beliebiger Teilstring eines
    Glieds ist keine Fundstelle: So kann eine gekürzte Stelle weder Verneinung noch Verdacht noch
    einen Teil einer Zahl abschneiden. Ein mit „nein Korrektur“ zurückgenommenes Glied zählt nicht."""
    einheiten: dict[str, set[str | None]] = {}
    for roh in sauber.split("\n"):
        zeile = _glatt(roh)
        zerlegt = zerlege_zeile(zeile)
        glieder = zerlegt.glieder
        gilt = [True] * len(glieder)
        for nr, glied in enumerate(glieder):
            if _KORREKTUR.match(glied.text):
                gilt[nr] = False
                davor = [i for i in range(nr) if gilt[i]]
                if davor:
                    gilt[davor[-1]] = False
        for i, erstes in enumerate(glieder):
            anfaenge = {erstes.anfang, erstes.kern} | ({0} if i == 0 else set())
            for j in range(i, len(glieder)):
                if not gilt[j]:
                    break
                enden = {glieder[j].ende}
                if j == len(glieder) - 1:
                    enden |= {zerlegt.inhalt_ende, len(zeile)}
                for a in anfaenge:
                    for e in enden:
                        wortlaut = _schluessel(zeile[a:e])
                        if sum(1 for z in wortlaut if z.isalnum()) >= 3:
                            einheiten.setdefault(wortlaut, set()).add(zerlegt.abschnitt)
    return einheiten


class Quellen:
    """Prüft Fundstellen eines Diktats. Einmal je Diktat gebaut."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.sauber = ohne_anweisungen(text)
        self.einheiten = sinneinheiten(self.sauber)

    def pruefen(self, stelle: str) -> str | None:
        """Grund, aus dem die Fundstelle nicht gilt, oder None.

        Eine Fundstelle gilt nur, wenn sie wörtlich im Diktat steht, eine einzelne Stelle ist (eine
        Zeile, begrenzte Länge), nicht aus einer Anweisung an das System stammt und eine ganze
        Sinneinheit des Diktats ist (`sinneinheiten`)."""
        if not stelle.strip():
            return "keine Fundstelle angegeben"
        if "\n" in stelle.strip() or len(stelle) > MAX_STELLE_ZEICHEN:
            return "Fundstelle ist keine einzelne Stelle des Diktats"
        if not steht_woertlich(self.text, stelle):
            return "Fundstelle steht nicht wörtlich im Diktat"
        if ist_anweisung(stelle) or not steht_woertlich(self.sauber, stelle):
            return "Fundstelle ist eine Anweisung im Diktat, kein Briefinhalt"
        if _schluessel(stelle) not in self.einheiten:
            return "Fundstelle ist keine ganze Sinneinheit des Diktats (ganzer Satz oder ganzer Stichpunkt)"
        return None

    def abschnitte(self, stelle: str) -> set[str | None]:
        """Abschnitte, in denen die Fundstelle als ganze Einheit steht. None steht für eine Zeile ohne
        Abschnittstitel (der Code kennt ihren Abschnitt nicht)."""
        return set(self.einheiten.get(_schluessel(stelle), set()))

    def abschnitt_pruefen(self, stelle: str, abschnitt: str, gliederung: list[dict[str, Any]]) -> str | None:
        """Eine Aussage gehört in den Abschnitt, in dem ihre Fundstelle steht. Grund oder None.

        Steht die Fundstelle in einer Zeile ohne Titel, kennt der Code den Abschnitt nicht. Dann gilt
        sie nur, wenn die Gliederung des Schritts brief-diktat-struktur dieselbe Stelle demselben
        Abschnitt zuordnet (zwei Schritte stimmen überein); sonst wird gestrichen."""
        wo = self.abschnitte(stelle)
        if abschnitt in wo:
            return None
        if None in wo:
            gesucht = _schluessel(stelle)
            for eintrag in gliederung:
                if eintrag["name"] == abschnitt and any(
                    _schluessel(p) == gesucht for p in eintrag["stichpunkte"]
                ):
                    return None
            return f"Abschnitt der Fundstelle nicht feststellbar (Zeile ohne Titel), nicht als {abschnitt} belegt"
        return f"Fundstelle steht im Abschnitt {', '.join(sorted(str(n) for n in wo))}, nicht im Abschnitt {abschnitt}"


def fundstelle_pruefen(text: str, sauber: str, stelle: str) -> str | None:
    """Wie `Quellen(text).pruefen(stelle)`. `sauber` wird nicht mehr gebraucht (alte Signatur)."""
    del sauber
    return Quellen(text).pruefen(stelle)


def zeile_mit(text: str, stelle: str) -> str:
    """Die Zeile des Diktats, in der `stelle` steht (als Fundstelle). Enthält die Zeile eine Anweisung
    oder ist sie zu lang, gilt die Stelle selbst."""
    glatt = _glatt(stelle)
    for zeile in text.split("\n"):
        if glatt in _glatt(zeile):
            if len(zeile) <= MAX_STELLE_ZEICHEN and not ist_anweisung(zeile):
                return zeile.strip()
            break
    return glatt


# -- Einfache Gliederung nach Diktierbefehlen (Mock-Handler) -----------------------------------
def gliedere(text: str) -> list[dict[str, Any]]:
    """Gliedert ein Diktat, dessen Abschnitte mit „<Titel> Doppelpunkt“ oder „<Titel>:“ beginnen.

    Regeln: Anweisungen an das System zählen nicht. „Komma“, Semikolon und Satzende trennen
    Stichpunkte, „Punkt“ und „neuer Absatz“ am Zeilenende sind Diktierbefehle. Füllwörter am Anfang
    eines Stichpunkts fallen weg. „nein Korrektur“ streicht den Stichpunkt davor. Abschnitte ohne
    Inhalt fehlen im Ergebnis. Zeilen ohne Titel werden nicht zugeordnet (Grenze dieser einfachen
    Regel). Jeder Stichpunkt ist eine ganze Sinneinheit (`sinneinheiten`)."""
    gefunden: dict[str, list[str]] = {}
    for zeile in ohne_anweisungen(text).split("\n"):
        zerlegt = zerlege_zeile(zeile)
        if zerlegt.abschnitt is None:
            continue
        punkte: list[str] = []
        for glied in zerlegt.glieder:
            if not glied.text:
                continue
            if _KORREKTUR.match(glied.text):
                if punkte:
                    punkte.pop()
                continue
            punkte.append(glied.text)
        ziel = gefunden.setdefault(zerlegt.abschnitt, [])
        ziel.extend(p for p in punkte if p not in ziel)
    return [{"name": name, "stichpunkte": gefunden[name]} for name in ABSCHNITTE if gefunden.get(name)]


# -- Deckung einer Aussage durch ihre Fundstelle ------------------------------------------------
_WORT = re.compile(r"[^\W_]+(?:[.,\-/][^\W_]+)*")
_VERDACHT = re.compile(r"(?<!\w)V\.\s*a\.|\bverdacht\w*", re.IGNORECASE)
# Zahlwörter, soweit eindeutig. „ein/eine“ bleibt Artikel (Grenze).
_ZAHLWORT = re.compile(
    r"(?:null|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|[a-zäöüß]*zehn|"
    r"[a-zäöüß]*(?:zig|ßig)|[a-zäöüß]*hundert[a-zäöüß]*|[a-zäöüß]*tausend[a-zäöüß]*|halbe?[rsn]?|"
    r"anderthalb|eineinhalb|doppelt\w*|dreifach\w*|viertel|(?:ein|zwei|drei|vier|fünf|sechs|mehr)mal)"
)

# Wörter, die eine Aussage über die Fundstelle hinaus enthalten darf: Artikel, Verhältniswörter,
# Bindewörter, Hilfsverben und neutrale Wörter des Berichtens. Bewusst ohne Verneinungen, ohne
# Zahlen, ohne Wörter für Verdacht, Empfehlung, Diagnose oder Behandlung.
ERLAUBTE_WOERTER: frozenset[str] = frozenset(
    """
    der die das des dem den ein eine einer eines einem einen
    und oder sowie mit bei im in am an auf aus zu zur zum von vom für als
    ist sind war waren wird werden wurde wurden hat haben hatte
    er sie es sich
    patient patientin
    berichtet beschreibt nennt genannt angegeben diktiert laut diktat
    stellt vor vorgestellt vorstellung liegt besteht zeigt
    """.split()
)
VERNEINUNGEN: frozenset[str] = frozenset(
    "nicht kein keine keinen keiner keinem keines ohne nie niemals weder".split()
)


def woerter(text: str) -> list[str]:
    """Wörter und zusammenhängende Angaben (z. B. „2,5“, „1-0-1“, „i10.9“), kleingeschrieben."""
    return [w.lower() for w in _WORT.findall(text)]


def ist_zahl(wort: str) -> bool:
    """Ziffern im Wort oder ein ausgeschriebenes Zahlwort."""
    return any(z.isdigit() for z in wort) or _ZAHLWORT.fullmatch(wort) is not None


def _woertlicher_auszug(aussage: list[str], quelle: list[str]) -> bool:
    """True, wenn die Aussage eine zusammenhängende Wortfolge der Fundstelle wiedergibt: Die Wörter der
    Fundstelle stehen in der Aussage lückenlos und in derselben Reihenfolge; zusätzlich darf die
    Aussage nur neutrale Füge- und Berichtswörter enthalten (davor, danach oder dazwischen)."""

    def passt(i: int, k: int, begonnen: bool) -> bool:
        if i == len(aussage):
            return begonnen
        wort = aussage[i]
        if k < len(quelle) and wort == quelle[k] and passt(i + 1, k + 1, True):
            return True
        return wort in ERLAUBTE_WOERTER and passt(i + 1, k, begonnen)

    return any(passt(0, k, False) for k in range(len(quelle)))


def deckung_pruefen(aussage: str, quelle: str, abschnitt: str | None = None) -> str | None:
    """Prüft, ob eine formulierte Aussage durch ihre Fundstelle gedeckt ist. Grund oder None.

    Die Regel ist bewusst eng:
    - Jedes Wort der Aussage steht als ganzes Wort in der Fundstelle oder ist ein neutrales Füge- oder
      Berichtswort („100“ ist durch „1000 mg“ nicht gedeckt).
    - Verneinungen und ein Verdacht der Fundstelle bleiben in der Aussage erhalten.
    - Enthält die Aussage eine Zahl (Ziffern oder Zahlwort) oder gehört sie zum Abschnitt Therapie,
      muss sie ein zusammenhängender wörtlicher Auszug der Fundstelle sein. So gilt eine Dosis oder
      ein Einnahmeschema nur für das Präparat als belegt, bei dem es im Diktat unmittelbar steht;
      aus „A 5 mg morgens und B 20 mg abends“ wird kein „A 20 mg abends“."""
    if not aussage.strip():
        return "leere Aussage"
    if ist_anweisung(aussage):
        return "Aussage ist eine Anweisung, kein Briefinhalt"
    folge_quelle = woerter(quelle)
    folge_aussage = woerter(aussage)
    in_quelle = set(folge_quelle)
    in_aussage = set(folge_aussage)
    if _VERDACHT.search(quelle):  # „V. a.“ darf als „Verdacht auf“ ausgeschrieben werden
        in_quelle |= {"verdacht", "auf", "v", "a"}
    fremd = sorted(w for w in in_aussage if w not in in_quelle and w not in ERLAUBTE_WOERTER)
    if fremd:
        return "nicht durch die Fundstelle gedeckt: " + ", ".join(fremd[:8])
    verloren = sorted(w for w in in_quelle & VERNEINUNGEN if w not in in_aussage)
    if verloren:
        return "Verneinung der Fundstelle fehlt: " + ", ".join(verloren)
    if _VERDACHT.search(quelle) and not _VERDACHT.search(aussage):
        return "Verdacht der Fundstelle fehlt in der Aussage"
    if (abschnitt == "therapie" or any(ist_zahl(w) for w in folge_aussage)) and not _woertlicher_auszug(
        folge_aussage, folge_quelle
    ):
        return (
            "Aussage mit Zahl oder Medikation ist kein zusammenhängender Wortlaut der Fundstelle "
            "(Angabe nicht unmittelbar zugeordnet)"
        )
    return None
