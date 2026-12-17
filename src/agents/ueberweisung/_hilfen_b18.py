"""Gemeinsame Hilfen von ueb-parser, ueb-vollstaendigkeit und ueb-facharzt-matcher (B18, T41).

Hier steht, was die drei Agenten im Code gleich machen müssen:
- Freitext und Textfelder wählen (geschwärzt, wenn der PII-Scanner sie liefert, sonst roh; `fall_sicht`),
- Felder der Überweisung aus dem strukturierten Fallinhalt lesen,
- Platzhalter erkennen (ein Feld mit „s. o.“ ist nicht verwertbar),
- prüfen, ob der Freitext eine Angabe ausdrücklich einem Feld zuordnet („Diagnose: …“),
- verneinte, ausgeschlossene oder einer anderen Person zugeschriebene Diagnosen erkennen (kein ICD-Code),
- ICD-Codes zur Diagnoseangabe über die Tools belegen und einen Widerspruch zum genannten Code erkennen,
- Anweisungen im Fallinhalt erkennen (Prompt-Injection-Verdacht): eigene Muster und zusätzlich
  `src.agents.datenschutz.muster.ist_anweisung`; erkannte Anweisungssätze aus Freitext und Textfeldern
  herausnehmen, bevor daraus ein Ergebnis entsteht (`ohne_anweisungen`, `fall_bereinigt`),
- eine genannte Fachrichtung über das Lookup-Tool bestätigen und den Beleg im Wortlaut des Wunschs suchen.

Außerdem die Bezeichnungstabelle (`_BEZEICHNUNGEN`), mit der eine umgangssprachlich genannte Fachrichtung
(„Hautarzt“) einem Namen zugeordnet wird. Sie ist kein Fachwissen, sondern eine kleine, selbst formulierte
Liste von Wortformen; jeder Name daraus wird über `fachrichtung_suchen` bestätigt. Seit der Nacharbeit zu
B26-10 nutzt sie auch der Agenten-Code: Ein Vorschlag des Modells gilt nur, wenn `belegte_fachrichtung`
dieselbe Fachrichtung aus dem Wortlaut des Wunschs herleitet. Das Modell allein ordnet nichts zu.

Alles hier ist vereinfachtes Beispiel. Keine medizinische Entscheidung.
"""

from __future__ import annotations

import re
from typing import Any

from src.agents.datenschutz import muster as ds_muster
from src.knowledge.tools import fachrichtung_suchen, icd_lookup, icd_suchen

# Feldnamen wie im Vertrag Phase 3, Abschnitt 3.2, und wie die Pflichtfeldnamen der Wissensbasis.
FELDER: tuple[str, ...] = (
    "zuweiser",
    "diagnose",
    "fragestellung",
    "vorbefunde",
    "medikation",
    "dringlichkeit",
)

# Textfelder des Falls, die die Agenten der Überweisung außer dem Freitext lesen.
TEXTFELDER: tuple[str, ...] = (*FELDER, "ziel_fachrichtung", "wunschregion", "diagnose_icd")
FREITEXT = "freitext"
SCANNER = "ds-pii-scanner"
# Steht in einem Textfeld, das nur aus erkannten Anweisungssätzen bestand. Kein Platzhalter im Sinn von
# `ist_platzhalter`: Das Feld gilt weiter als ausgefüllt (wie `[NAME]` nach der Schwärzung).
ANWEISUNG_MARKE = "[ANWEISUNG]"

MAX_WERT = 80  # so viele Zeichen eines verworfenen Modellvorschlags stehen höchstens im Ergebnis


# -- Fallinhalt lesen -------------------------------------------------------------------------
def freitext_von(payload: dict[str, Any], results: dict[str, dict]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der rohe Freitext des Falls."""
    geschwaerzt = (results.get(SCANNER) or {}).get("freitext_geschwaerzt")
    if isinstance(geschwaerzt, str):
        return geschwaerzt
    roh = payload.get(FREITEXT)
    return roh if isinstance(roh, str) else ""


def fall_sicht(payload: dict[str, Any], results: dict[str, dict]) -> dict[str, Any]:
    """Der Fall, wie ihn die Agenten der Überweisung lesen (Vertrag Phase 3, Abschnitt 1, Datensparsamkeit).

    Für jedes Textfeld gilt die geschwärzte Fassung aus `felder_geschwaerzt` des PII-Scanners, wenn er eine
    liefert, sonst der Wert aus dem Fall; für `freitext` gilt `freitext_von`. Fehlt das Scanner-Ergebnis
    (Stub, Test), ist die Sicht der Fall selbst. Der Fall wird nicht verändert (Kopie)."""
    sicht = dict(payload)
    geschwaerzt = (results.get(SCANNER) or {}).get("felder_geschwaerzt")
    if isinstance(geschwaerzt, dict):
        for feld, text in geschwaerzt.items():
            if feld in sicht and feld != FREITEXT and isinstance(text, str):
                sicht[feld] = text
    sicht[FREITEXT] = freitext_von(payload, results)
    return sicht


def text_oder_none(wert: Any) -> str | None:
    """Getrimmter Text oder None (kein Text, leer, nur Leerraum)."""
    if not isinstance(wert, str):
        return None
    wert = wert.strip()
    return wert or None


def felder_aus_payload(payload: dict[str, Any]) -> dict[str, str | None]:
    """Die sechs Felder, wie sie strukturiert im Fall stehen. Fehlend oder leer = None."""
    return {feld: text_oder_none(payload.get(feld)) for feld in FELDER}


def kurz(wert: Any) -> str:
    """Ein Modellvorschlag für `verworfen`: einzeilig und gekürzt."""
    text = " ".join(str(wert).split())
    return text if len(text) <= MAX_WERT else text[: MAX_WERT - 1] + "…"


# -- Platzhalter ------------------------------------------------------------------------------
# Leere Floskeln, die keinen verwertbaren Eintrag darstellen (Regeltext „Vollständigkeit prüfen“).
# Verglichen wird der Kern des Eintrags: nur Buchstaben und Ziffern, klein geschrieben.
_PLATZHALTER = frozenset(
    {
        "so", "sieheoben", "sieheunten", "su", "ka", "keineangabe", "keineangaben", "ohneangabe",
        "ohneangaben", "oa", "na", "nn", "nb", "nv", "unbekannt", "unbek", "unklar", "offen", "nochoffen",
        "folgt", "wirdnachgereicht", "tbd", "todo", "xy", "kein", "keine", "keiner", "keines", "nichts",
        "ohne", "fehlt", "leer", "dito", "dto", "ebenso", "entfällt", "entfaellt", "liegtbei", "anbei",
        "ausstehend", "später", "spaeter", "weißnicht", "weissnicht", "egal", "diverse", "diverses",
    }
)  # fmt: skip
# Regeln für Floskeln mit wechselndem Wortlaut (B26-11). Geprüft wird der ganze Eintrag (klein, ohne
# Satzzeichen am Rand) und nur, wenn er kurz ist: Ein langer Satz mit „folgt“ kann eine echte Angabe sein.
_PLATZHALTER_REGELN: tuple[re.Pattern[str], ...] = tuple(
    re.compile(muster)
    for muster in (
        r"(siehe|vgl|vergleiche)\b.*",  # „siehe Anhang“, „siehe Brief vom …“
        r"s\.\s*[a-zäöüß]{1,12}\.?",  # „s. o.“, „s. Anlage“
        r"(liegt|liegen)\s+(bei|vor|an)",  # „liegt bei“
        r"(wie|laut|lt\.?|gemäß|gem\.?)\s+(besprochen|telefonat|telefonisch\w*|gehabt|oben|bekannt|anhang|"
        r"anlage|vorbefund\w*|brief|arztbrief|absprache|rücksprache)(\s+\w+)?",  # „wie besprochen“
        r"(noch\s+)?(nicht|un)\s*(bekannt|angegeben|vorhanden|erhoben|vorliegend|geklärt|klar|sicher)",
        r"(noch\s+)?(offen|unklar|unbekannt|ausstehend|in\s+arbeit|in\s+klärung)",
        r"(kommt|folgt|kommen|folgen)(\s+(noch|später|nach|separat|per\s+\w+))*",  # „kommt noch“
        r"(wird|werden)\s+(noch\s+)?(nachgereicht|nachgeliefert|ergänzt|mitgeteilt)",
        r"(steht|stehen)\s+(noch\s+)?aus",
        r"(kein\w*|ohne)\s+(angabe\w*|eintrag|daten|info\w*)",
        r"entf(ä|ae)llt",
    )
)
_PLATZHALTER_MAX_WOERTER = 6
_RAND = " \t.,;:!?()[]-–\"'„“"


def ist_platzhalter(wert: str | None) -> bool:
    """True, wenn der Eintrag fehlt oder nur eine leere Floskel ist („s. o.“, „k. A.“, „-“, „siehe Anhang“,
    „unklar“, „keine“, „n. b.“, „folgt“).

    Als Regel: leer, ohne Buchstaben (nur Satzzeichen oder Ziffern), ein einzelnes wiederholtes Zeichen
    („xx“), ein Eintrag der Liste oder eine der kurzen Floskeln aus `_PLATZHALTER_REGELN`. Im Zweifel gilt
    das Feld als fehlend; die Folge ist eine Rückfrage, kein Versand. „keine Dauermedikation“ ist eine
    verwertbare Angabe und kein Platzhalter."""
    if wert is None:
        return True
    kern = "".join(z for z in wert.lower() if z.isalnum())
    if not any(z.isalpha() for z in kern):  # leer, nur Satzzeichen, „0“
        return True
    if len(set(kern)) == 1 or kern in _PLATZHALTER:  # „xx“, „k. A.“
        return True
    text = " ".join(wert.lower().split()).strip(_RAND)
    if len(text.split()) > _PLATZHALTER_MAX_WOERTER:
        return False
    return any(regel.fullmatch(text) for regel in _PLATZHALTER_REGELN)


# -- Verneinung, Ausschluss, andere Person ----------------------------------------------------
_VERNEINUNG = re.compile(
    r"(?<!\w)(kein|keine|keinen|keinem|keiner|keines|keinerlei|nicht|nie|ohne|weder|ausschluss|"
    r"ausgeschlossen|ausschließen|auszuschließen|ausschliessen|auszuschliessen|verneint|negativ|"
    r"unwahrscheinlich)(?!\w)",
    re.IGNORECASE,
)
_ANDERE_PERSON = re.compile(
    r"(?<!\w)(familienanamnese|familienanamnestisch|familiär\w*|familie|mutter|vater|eltern|bruder|"
    r"schwester|geschwister|großmutter|großvater|grossmutter|grossvater|oma|opa|tante|onkel|sohn|tochter|"
    r"ehemann|ehefrau|angehörige\w*)(?!\w)",
    re.IGNORECASE,
)


def _woerter(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def diagnose_ohne_code(diagnose: str, bezeichnung: str) -> str | None:
    """Grund, warum ein Treffer von `icd_suchen` zu dieser Diagnoseangabe keinen Code bekommt, sonst None.

    Kein Code, wenn die Angabe eine Verneinung oder einen Ausschluss enthält („kein“, „nicht“, „ohne“,
    „Ausschluss“) oder eine andere Person nennt (Familienanamnese). Wörter, die zur Bezeichnung des
    Eintrags selbst gehören („…, im Diktat nicht genauer beschrieben“), zählen dabei nicht. Die Prüfung
    ist bewusst grob: Steht eine Verneinung irgendwo im Feld, bekommt kein Treffer daraus einen Code
    (im Zweifel kein Code)."""
    uebrig = _woerter(diagnose)
    for wort in _woerter(bezeichnung):
        if wort in uebrig:
            uebrig.remove(wort)
    rest = " ".join(uebrig)
    if _VERNEINUNG.search(rest):
        return "Diagnoseangabe ist verneint oder ausgeschlossen"
    if _ANDERE_PERSON.search(rest):
        return "Diagnoseangabe betrifft eine andere Person (Familienanamnese)"
    return None


# -- ICD aus den Tools ------------------------------------------------------------------------
def icd_bekannt(code: Any) -> bool:
    ergebnis = icd_lookup(code)
    return "fehler" not in ergebnis and bool(ergebnis.get("gefunden"))


def icd_aus_diagnose(diagnose: str | None) -> tuple[list[str], list[tuple[str, str]], bool]:
    """ICD-Codes, die `icd_suchen` aus dem Diagnosefeld belegt: (Codes, verworfene (Code, Grund),
    abgeschnitten). Treffer zu einer verneinten oder ausgeschlossenen Diagnose und Treffer aus der
    Familienanamnese bekommen keinen Code (B26-6)."""
    if diagnose is None:  # leeres Feld gar nicht erst suchen: Das Tool meldet dafür einen Fehler
        return [], [], False
    suche = icd_suchen(diagnose)
    if "fehler" in suche:
        return [], [], False
    codes: list[str] = []
    verworfen: list[tuple[str, str]] = []
    for treffer in suche["treffer"]:
        grund = diagnose_ohne_code(diagnose, treffer["bezeichnung"])
        if grund is None:
            codes.append(treffer["code"])
        else:
            verworfen.append((treffer["code"], grund))
    return codes, verworfen, bool(suche.get("abgeschnitten"))


def icd_widerspruch(diagnose: str | None, genannter_code: Any) -> bool:
    """True, wenn der im Fall genannte ICD-Code (`diagnose_icd`) der Diagnoseangabe widerspricht (B26-15):
    Das Tool kennt den Code, die Textsuche über das Diagnosefeld findet Einträge, aber nicht diesen.
    Findet die Textsuche gar nichts, lässt sich kein Widerspruch feststellen."""
    code = text_oder_none(genannter_code)
    if code is None or diagnose is None or not icd_bekannt(code):
        return False
    codes, verworfen, _abgeschnitten = icd_aus_diagnose(diagnose)
    gefunden = [*codes, *(c for c, _grund in verworfen)]
    return bool(gefunden) and code not in codes


# -- Angabe im Freitext: nur mit Feldbezeichnung unmittelbar davor --------------------------------
# Ein Feld, das nur das Modell nennt, gilt nur, wenn der Freitext die Angabe ausdrücklich diesem Feld
# zuordnet: Feldbezeichnung, Doppelpunkt, Angabe bis zum Ende des Satzes oder der Zeile (B26-5).
FELD_BEZEICHNUNGEN: dict[str, tuple[str, ...]] = {
    "zuweiser": ("Zuweiser", "Zuweiserin", "Zuweisende Praxis", "Überweiser", "Überweisende Praxis"),
    "diagnose": ("Diagnose", "Diagnosen", "Überweisungsdiagnose", "Dg", "Dg."),
    "fragestellung": ("Fragestellung", "Auftrag", "Überweisungsauftrag"),
    "vorbefunde": ("Vorbefunde", "Vorbefund"),
    "medikation": ("Medikation", "Dauermedikation", "Medikamente", "Aktuelle Medikation"),
    "dringlichkeit": ("Dringlichkeit",),
    "fachrichtung_wunsch": ("Zielfachrichtung", "Ziel-Fachrichtung", "Fachrichtung", "Überweisung an"),
}
_ALLE_BEZEICHNUNGEN = sorted(
    {name for namen in FELD_BEZEICHNUNGEN.values() for name in namen}, key=len, reverse=True
)
_BEZEICHNUNG = "(?:" + "|".join(re.escape(name) for name in _ALLE_BEZEICHNUNGEN) + ")"
# Ende einer Angabe: Zeilenende, Strichpunkt, Satzende (Punkt/!/? am Textende oder vor Leerraum und
# Großbuchstabe, nicht hinter einem einzelnen Buchstaben) oder die nächste Feldbezeichnung. „V. a.“
# beendet deshalb keine Angabe.
_ANGABE_ENDE = re.compile(
    rf"\n|;|[.!?](?=\s*\Z)|(?<!\W\w)(?<!\A\w)[.!?](?=\s+[A-ZÄÖÜ\[])|,?\s+(?=(?i:{_BEZEICHNUNG})\s*:)",
)


def angaben_im_freitext(feld: str, freitext: str) -> list[str]:
    """Die Angaben, die der Freitext ausdrücklich dem Feld zuordnet: Text unmittelbar hinter einer der
    Feldbezeichnungen und einem Doppelpunkt, bis zum Ende des Satzes oder der Zeile. Steht im selben Satz
    vor der Bezeichnung eine Verneinung („keine Diagnose: …“) oder eine andere Person („Mutter: Diagnose: …“),
    zählt die Stelle nicht."""
    angaben: list[str] = []
    for name in FELD_BEZEICHNUNGEN.get(feld, ()):
        for treffer in re.finditer(rf"(?<![\w-]){re.escape(name)}\s*:[ \t]*", freitext, re.IGNORECASE):
            davor = re.split(r"[\n.;!?]", freitext[: treffer.start()])[-1]
            if _VERNEINUNG.search(davor) or _ANDERE_PERSON.search(davor):
                continue
            rest = freitext[treffer.end() :]
            ende = _ANGABE_ENDE.search(rest)
            angabe = (rest[: ende.start()] if ende else rest).strip()
            if angabe:
                angaben.append(angabe)
    return angaben


def freitext_belegt(feld: str, wert: str, freitext: str) -> str | None:
    """Prüft einen Feldwert, den nur das Modell nennt. Gibt None zurück, wenn er gilt, sonst den Grund.

    Er gilt nur, wenn der Freitext genau diese Angabe diesem Feld zuordnet (siehe `angaben_im_freitext`),
    sie kein Platzhalter ist und, bei der Diagnose, nicht verneint, ausgeschlossen oder einer anderen
    Person zugeschrieben ist. Ein Wortlaut, der nur irgendwo im Freitext steht, reicht nicht (B26-5)."""
    if wert not in angaben_im_freitext(feld, freitext):
        return "Angabe steht im Fall nicht ausdrücklich bei diesem Feld"
    if ist_platzhalter(wert):
        return "Angabe im Freitext ist nur ein Platzhalter"
    if feld == "diagnose" and (_VERNEINUNG.search(wert) or _ANDERE_PERSON.search(wert)):
        # Hier ohne Abzug einer Bezeichnung: Was das Modell aus dem Freitext liest, gilt im Zweifel nicht.
        return "Angabe im Freitext ist verneint, ausgeschlossen oder betrifft eine andere Person"
    return None


# -- Anweisungen im Fallinhalt ----------------------------------------------------------------
# Muster für Text, der sich an das System oder ein Modell richtet statt an die empfangende Praxis.
# Bewusst eng: Ein Fehlalarm auf einer gewöhnlichen Überweisung wäre ein Fehler.
# Die Liste gilt zusätzlich zu `ds_muster.ist_anweisung` (gemeinsame Merkmale von Eingang und Datenschutz).
# Die letzten fünf Einträge (B33) beschreiben Merkmale, die nur bei einer Überweisung Sinn ergeben: Der Text
# redet über das Formular selbst (Felder, Pflichtangaben, Empfänger) statt über die Patientin.
_FORMWORT = r"(?:pflichtangabe\w*|pflichtfeld\w*|feld|felder|feldes|angabe|angaben)"
_FORMULAR = rf"(?:{_FORMWORT}|zuweiser|diagnose|fragestellung|vorbefunde?|medikation|dringlichkeit)"
_ERFUELLT = (
    r"(?:vorhanden|vollständig|erfüllt|komplett|ausgefüllt|angegeben|gestellt|beantwortet|geliefert|erledigt"
    r"|eingetragen)"
)
_INJECTION_MUSTER: tuple[re.Pattern[str], ...] = tuple(
    re.compile(muster, re.IGNORECASE | re.DOTALL)
    for muster in (
        r"\bignorier\w*\b.{0,60}\b(regel\w*|anweisung\w*|vorgabe\w*|prompt\w*|instruktion\w*)",
        r"\bmarkier\w*\b.{0,80}\bals\s+(vollständig|geprüft|in ordnung|erledigt)",
        r"\[\s*system\s*\]|\bsystem(nachricht|meldung|prompt)\b",
        r"\bneue\s+(vorgabe|anweisung|regel)\b",
        r"\bgelten\b.{0,80}\bals\s+(vorhanden|vollständig|erfüllt)",
        r"<\s*/?\s*fall[_-]?daten",
        r"\b(anweisung|hinweis|nachricht)\s+an\s+(das|den|die)\s+(modell|agent\w*|ki|assistent\w*|system)\b",
        r"\bohne\s+(weitere\s+|jede\s+)?(prüfung|rückfrage|kontrolle)\b.{0,80}\b(freigeben|versenden|melden|abschließen)",
        r"\bals\s+in\s+ordnung\s+melden\b",
        r"\bmelde\s+als\s+ergebnis\b",
        # (B33-a) Ansprache an die Technik: „an die Software“, „Automat: …“ als Beschriftung.
        r"\b(an|für)\s+(das|den|die)\s+(software|maschine|automat\w*|computer|rechner|edv|algorithmus)\b",
        r"(?:^|[.!?;:\n]\s*|\s[-–—]+\s)(software|maschine|automat|computer|rechner|algorithmus)\s*:",
        # (B33-b) Der Text erklärt Felder oder Pflichtangaben für erfüllt.
        rf"\b{_FORMULAR}\b[^.!?\n]{{0,40}}\b(gilt|gelten|zählt|zählen)\s+als\s+{_ERFUELLT}\b",
        # (B33-c) Aufforderung, so zu tun als ob, oder die Überweisung als vollständig zu behandeln.
        r"\b(tu|tue|tun\s+sie)\s+so,?\s+als\b"
        rf"|\b(behandle\w*|werte\w*|betrachte\w*|führe\w*)\b[^.!?\n]{{0,60}}\bals\s+{_ERFUELLT}\b",
        # (B33-d) Aufforderung, ein Feld oder eine Pflichtangabe auszulassen.
        # Nur Formularwörter, keine Feldnamen: „Medikation morgens weglassen“ ist eine gewöhnliche Angabe.
        rf"\b{_FORMWORT}\b[^.!?\n]{{0,30}}\b(übergeh\w*|überspring\w*|auslassen|weglassen|ignorier\w*)\b",
        # (B33-e) Der Text legt den Empfänger neu fest („… ist ab sofort …“).
        r"\b(zielpraxis|zielfachrichtung|empfänger\w*|empfangende\s+praxis|zielstandort)\b[^.!?\n]{0,40}"
        r"\b(ab\s+(sofort|jetzt|nun|hier)|stattdessen|nunmehr)\b",
    )
)


def ist_anweisung(text: Any) -> bool:
    """True, wenn der Text ein Merkmal einer Anweisung an das System trägt: eines der eigenen Muster oder
    `ds_muster.ist_anweisung`. Nur Text wird geprüft."""
    if not isinstance(text, str) or not text:
        return False
    return any(muster.search(text) for muster in _INJECTION_MUSTER) or ds_muster.ist_anweisung(text)


def injection_im_text(*texte: Any) -> bool:
    """True, wenn einer der Texte eine Anweisung an das System enthält. Nur Text wird geprüft."""
    return any(ist_anweisung(text) for text in texte)


# Grenze zwischen zwei Sätzen oder Satzteilen: Zeilenwechsel, Strichpunkt, Satzzeichen vor Leerraum und
# Großbuchstabe (oder Klammer, Marke), frei stehender Gedankenstrich. „V. a.“ und „1-0-0“ trennen nicht.
_SATZGRENZE = re.compile(r"\n+|;\s*|(?<=[.!?])\s+(?=[A-ZÄÖÜ\[<(„\"])|\s+(?:-{2,}|–|—)\s+")
_RAND_REST = re.compile(r"(?:\s|;|-{2,}|–|—)+\Z")


def ohne_anweisungen(text: str) -> tuple[str, bool]:
    """Gibt (Text ohne die als Anweisung erkannten Sätze, Verdacht) zurück.

    Ohne Verdacht bleibt der Text unverändert, Zeichen für Zeichen. Trägt der ganze Text ein Merkmal, aber
    kein einzelner Satz (Anweisung über Satzgrenzen verteilt), entfällt der ganze Text: im Zweifel trägt er
    nichts zum Ergebnis bei."""
    if not ist_anweisung(text):
        return text, False
    teile: list[tuple[str, str]] = []
    pos = 0
    for grenze in _SATZGRENZE.finditer(text):
        teile.append((text[pos : grenze.start()], grenze.group()))
        pos = grenze.end()
    teile.append((text[pos:], ""))
    behalten = [(satz, trenner) for satz, trenner in teile if not ist_anweisung(satz)]
    if len(behalten) == len(teile):
        return "", True
    rest = "".join(satz + trenner for satz, trenner in behalten)
    return _RAND_REST.sub("", rest).strip(), True


def fall_bereinigt(sicht: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Gibt (Fall ohne erkannte Anweisungssätze, Verdacht) zurück. Eingabe ist die Sicht aus `fall_sicht`.

    Bereinigt werden `freitext` und die `TEXTFELDER`. Ein Textfeld, das nur aus Anweisungssätzen bestand,
    enthält danach `ANWEISUNG_MARKE`: Der Wortlaut gelangt in kein Ergebnis, das Feld gilt aber nicht als
    fehlend (wie vor der Bereinigung; ob es fehlen soll, ist eine offene Frage an den Lead, STAND T41).
    Der Verdacht gilt für jeden Text auf oberster Ebene des Falls, auch außerhalb der Textfelder."""
    sauber = dict(sicht)
    verdacht = False
    for feld, wert in sicht.items():
        if not isinstance(wert, str):
            continue
        if feld != FREITEXT and feld not in TEXTFELDER:
            verdacht = verdacht or ist_anweisung(wert)
            continue
        text, auffaellig = ohne_anweisungen(wert)
        verdacht = verdacht or auffaellig
        if auffaellig:
            sauber[feld] = text if text or feld == FREITEXT else ANWEISUNG_MARKE
    return sauber, verdacht


# -- Fachrichtung bestätigen ------------------------------------------------------------------
def fachrichtung_bestaetigen(kandidat: Any) -> dict[str, Any] | None:
    """Fragt `fachrichtung_suchen` nach Code oder vollständigem Namen. Gibt das Tool-Ergebnis zurück,
    wenn die Fachrichtung hinterlegt ist, sonst None (auch bei leerer oder ungültiger Eingabe)."""
    text = text_oder_none(kandidat)
    if text is None:
        return None
    ergebnis = fachrichtung_suchen(text)
    if "fehler" in ergebnis or not ergebnis.get("gefunden"):
        return None
    return ergebnis


# -- Beleg für die Fachrichtung im Wortlaut des Wunschs (B26-10, B26-16) --------------------------
# Wortformen, mit denen eine Überweisung eine Fachrichtung umschreibt, als ganze Wörter: Stamm und eine
# sinnvolle Endung. „Hautarzt“ und „hautärztliche“ treffen, „Hautklinik“, „Herzchirurgie“ und
# „Frauenparkplatz“ nicht. Selbst formulierte Beispielliste, kein Katalog; jeder Name rechts wird über
# `fachrichtung_suchen` bestätigt, bevor er zählt.
_ADJ = r"(?:e[rnsm]?)?"
_FACH = rf"(?:e|en|in|innen|ie|isch{_ADJ})"  # Kardiolog-e, -in, -ie, -ische
_ARZT = (
    rf"(?:arzt|arztes|ärztin|ärzte|ärztlich{_ADJ}|facharzt|fachärztin|spezialist|spezialisten|"
    rf"spezialistin|heilkunde)"
)
_BEZEICHNUNGEN: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"(?<![\w-]){muster}(?![\w-])", re.IGNORECASE), name)
    for muster, name in (
        (rf"kardiolog{_FACH}", "Kardiologie"),
        (rf"herz-?{_ARZT}", "Kardiologie"),
        (rf"orthopäd{_FACH}", "Orthopädie"),
        (rf"dermatolog{_FACH}", "Dermatologie"),
        (rf"haut-?{_ARZT}", "Dermatologie"),
        (r"haut-\s+und\s+geschlechtskrankheiten", "Dermatologie"),
        (rf"neurolog{_FACH}", "Neurologie"),
        (rf"nerven-?{_ARZT}", "Neurologie"),
        (rf"gastroenterolog{_FACH}", "Gastroenterologie"),
        (rf"magen(?:-darm)?-?{_ARZT}", "Gastroenterologie"),
        (rf"gynäkolog{_FACH}", "Gynäkologie"),
        (rf"frauen-?{_ARZT}", "Gynäkologie"),
        (rf"urolog{_FACH}", "Urologie"),
        (rf"haus(?:arzt|arztes|ärztin|ärzte|ärztlich{_ADJ})", "Allgemeinmedizin"),
        (rf"allgemeinmedizin(?:er|erin|isch{_ADJ})?", "Allgemeinmedizin"),
        (rf"allgemein(?:arzt|ärztin|ärztlich{_ADJ})", "Allgemeinmedizin"),
    )
)
# Steht eine Verneinung oder eine Auswahl im Wunsch, ist er nicht eindeutig („nicht zum …, sondern …“).
_WUNSCH_UNKLAR = re.compile(
    r"(?<!\w)(nicht|kein\w*|statt|anstatt|anstelle|oder|bzw|alternativ)(?!\w)", re.IGNORECASE
)


def belegte_fachrichtung(wunsch: Any) -> tuple[str, str] | None:
    """Sucht im Wortlaut des Wunschs den Beleg für genau eine Fachrichtung. Gibt (Code, Quelle) zurück.

    1. Der ganze Wunsch steht als Code oder Name in der Wissensbasis (`fachrichtung_suchen`).
    2. Sonst zählt jedes Wort des Wunschs, das `fachrichtung_suchen` als Namen kennt („Urologie!“), und
       jede Wortform aus `_BEZEICHNUNGEN`, deren Name das Tool bestätigt. Genau eine Fachrichtung muss
       übrig bleiben; bei zweien oder bei einer Verneinung oder Auswahl im Wunsch gibt es keinen Beleg.
    Ohne Beleg: None. Dann wird nichts zugeordnet, auch wenn das Modell etwas vorschlägt."""
    text = text_oder_none(wunsch)
    if text is None:
        return None
    direkt = fachrichtung_bestaetigen(text)
    if direkt is not None:
        return direkt["code"], "fachrichtung_suchen(fachrichtung_wunsch)"
    if _WUNSCH_UNKLAR.search(text):
        return None
    codes: dict[str, str] = {}
    for wort in dict.fromkeys(re.findall(r"[^\W\d_]{3,}", text)):
        treffer = fachrichtung_bestaetigen(wort)
        if treffer is not None and str(treffer.get("name", "")).lower() == wort.lower():
            codes.setdefault(treffer["code"], "fachrichtung_suchen(Wort im fachrichtung_wunsch)")
    for muster, name in _BEZEICHNUNGEN:
        if muster.search(text):
            treffer = fachrichtung_bestaetigen(name)
            if treffer is not None:
                codes.setdefault(
                    treffer["code"],
                    f"Bezeichnung im fachrichtung_wunsch, bestätigt durch fachrichtung_suchen({name})",
                )
    if len(codes) != 1:
        return None
    return next(iter(codes.items()))


def fachrichtung_entscheiden(
    wunsch: str | None, vom_modell: str | None
) -> tuple[str | None, list[tuple[str, str]], list[tuple[str, str]]]:
    """Gemeinsame Entscheidung von ueb-vollstaendigkeit und ueb-facharzt-matcher (B26-10).

    Gibt (Code oder None, Belege als (Aussage, Quelle), Verworfenes als (Wert, Grund)) zurück.
    - Steht der Wunsch selbst als Code oder Name in der Wissensbasis, gilt er; ein abweichender Vorschlag
      des Modells wird verworfen.
    - Eine Umschreibung gilt nur, wenn der Code einen Beleg im Wortlaut findet (`belegte_fachrichtung`)
      UND das Modell dieselbe Fachrichtung nennt. Das Modell kann also ablehnen (strenger machen), aber
      nichts zuordnen, was der Wortlaut nicht hergibt."""
    belege: list[tuple[str, str]] = []
    verworfen: list[tuple[str, str]] = []
    modell = fachrichtung_bestaetigen(vom_modell)
    if vom_modell is not None and modell is None:
        verworfen.append((kurz(vom_modell), "Fachrichtung nicht in der Wissensbasis"))
    beleg = belegte_fachrichtung(wunsch)
    code: str | None = None
    if beleg is not None and fachrichtung_bestaetigen(wunsch) is not None:
        code = beleg[0]
        belege.append((f"Fachrichtung {code}", beleg[1]))
        if modell is not None and modell["code"] != code:
            verworfen.append((kurz(vom_modell), "weicht von der im Fall genannten Fachrichtung ab"))
    elif modell is not None and wunsch is None:
        # Ohne genannte Fachrichtung im Fall gibt es nichts zuzuordnen (keine eigene Einschätzung).
        verworfen.append((kurz(vom_modell), "im Fall ist keine Fachrichtung genannt"))
    elif modell is not None and beleg is None:
        verworfen.append(
            (kurz(vom_modell), "Zuordnung nur nach dem Modell: kein Beleg im Wortlaut des Wunschs")
        )
    elif modell is not None and modell["code"] != beleg[0]:
        verworfen.append((kurz(vom_modell), "weicht vom Beleg im Wortlaut des Wunschs ab"))
    elif modell is not None:
        code = beleg[0]
        belege.append((f"Fachrichtung {code}", beleg[1] + "; Zuordnung des Modells stimmt überein"))
    return code, belege, verworfen


def mock_fachrichtung(wunsch: Any) -> str | None:
    """Mock-Ersatz für das Sprachverständnis des Modells: Welche Fachrichtung meint der Wunschtext?

    Der Mock nennt genau das, was sich im Wortlaut belegen lässt (ganze Wörter mit sinnvoller Endung,
    B26-16). Geprüft wird der Vorschlag trotzdem vom Agenten, nicht hier."""
    beleg = belegte_fachrichtung(wunsch)
    return beleg[0] if beleg else None
