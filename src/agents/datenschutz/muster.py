"""Gemeinsame PII-Muster für `ds-pii-scanner` und `ds-policy-pruefer` (Auftrag T47).

Das Modul ist reiner Code ohne Modell und ohne Zustand. Es kennt fünf Arten wie `soll.pii`:
`name`, `geburtsdatum`, `telefon`, `versichertennummer`, `adresse`.

Wie gesucht wird:
- **Versichertennummer:** ein Buchstabe und neun Ziffern als eigenes Wort (auch in Dreiergruppen), oder eine Kennung
  mit Ziffer hinter einem Stichwort („Versichertennummer“, „Vers.-Nr.“, „KVNR“).
- **Telefon:** Ziffernfolge, die mit `0` oder `+` beginnt (7 bis 15 Ziffern, Gruppen mit Leerzeichen,
  `/`, `-`, Klammern), oder eine Ziffernfolge hinter einem Stichwort („Tel.“, „erreichbar unter“).
- **Adresse:** Straßenwort mit üblicher Endung plus Hausnummer, wahlweise mit Postleitzahl und Ort;
  Postleitzahl und Ort allein nur hinter „wohnhaft“, „Anschrift“ oder „Adresse“.
- **Geburtsdatum:** ein Datum nur dann, wenn ein Geburtsbezug davorsteht („geb.“, „geboren am“,
  „Geburtsdatum“, `*`) oder wenn es unmittelbar auf einen gefundenen Namen folgt. Jedes andere Datum
  (Leistungstag, Befunddatum) bleibt stehen.
- **Name:** nur über den Zusammenhang, nie über eine Namensliste: Anrede („Herr“, „Frau“, „Dr.“),
  Rollenwort („Patient“, „Patientin“, „Anrufer“, „Versicherte“, „Tochter“, „Betreuer“), Beschriftung („Name:“, „Kontakt:“),
  Grußformel, Selbstvorstellung („mein Name ist“) und großgeschriebene Wörter direkt vor „geb.“.

Was dadurch nicht gefunden wird (Grenzen, stehen auch im STAND-Block T47):
- Namen ohne solchen Zusammenhang („Musterfeld kommt morgen wieder“), kleingeschriebene Namen, Namen
  aus einem einzelnen Wort hinter „Patient“/„Patientin“ (dort müssen es zwei Wörter sein, weil sonst
  jedes Hauptwort nach „Patient“ geschwärzt würde), Namen mit Ziffern oder Sonderzeichen.
- Geburtsdaten ohne Geburtsbezug und reine Jahrgänge. Mailadressen (keine Art im Vertrag).
- Telefonnummern ohne führende `0`/`+` und ohne Stichwort; Nummern mit Punkten als Trenner.
- Adressen ohne Hausnummer oder mit einer Straßenendung, die nicht in der Liste steht.

Was absichtlich stehen bleibt: ICD-Codes, fünfstellige Ziffern, Pseudonyme `SYN-P-…`, Kennungen mit
Bindestrich, Datumsangaben ohne Geburtsbezug, Dosierungen und Einnahmeschemata.

Laufzeit: Jedes Muster hat einen festen Anker oder begrenzte Wiederholungen (`{1,30}`), nie zwei
unbegrenzte Wiederholungen hintereinander über dieselben Zeichen. Es gibt deshalb kein
katastrophales Zurücksetzen (Test mit 200 000 Zeichen in `tests/datenschutz/test_muster.py`).

Kein Wert verlässt dieses Modul über `Fund`: Ein Fund trägt nur Art und Position.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

ARTEN = ("name", "geburtsdatum", "telefon", "versichertennummer", "adresse")
# Überlappen sich zwei Funde, gewinnt die Art mit dem kleineren Rang (die eindeutigere).
_RANG = {"versichertennummer": 1, "telefon": 2, "adresse": 3, "geburtsdatum": 4, "name": 5}
_ART_ZU_RANG = {rang: art for art, rang in _RANG.items()}


@dataclass(frozen=True)
class Fund:
    """Eine Fundstelle: Art und Position im Text, nie der Wert."""

    art: str
    start: int
    ende: int


# -- Versichertennummer -----------------------------------------------------------------------
_VNR = re.compile(r"(?<![\w-])[A-Za-z](?:\d{9}| \d{3} \d{3} \d{3})(?![\w-])")
_VNR_STICHWORT = re.compile(
    r"(?i:krankenversichertennummer|versichertennummer|versicherten-?nr\.?|vers\.?-?\s?nr\.?|kvnr)"
    r"[:\s]{1,3}([A-Z0-9][A-Z0-9-]{4,18})(?![\w-])"
)

# -- Telefon ----------------------------------------------------------------------------------
# Kandidat: beginnt mit 0 oder +, endet auf einer Ziffer, höchstens 26 Zeichen. Davor weder Wortzeichen
# noch `-`, `.`, `/`, `+`: So zählen Teile von Kennungen (`DIK-000123`), Pseudonymen und Datumsangaben nicht.
_TEL = re.compile(r"(?<![\w+./-])\(?(?:\+\d|0\d)[\d ()/-]{3,24}\d(?!\w)")
_TEL_STICHWORT = re.compile(
    r"(?i:\btelefon(?:isch|nummer)?\b|\btel\b\.?|\bhandy\b|\bmobil(?:nummer)?\b|\bfax\b|\brückruf\b|\bdurchwahl\b"
    r"|\brufnummer\b|\berreichbar\b)"
    r"[^\d\n]{0,25}?((?:\+|\(?0)?\d[\d ()/-]{3,24}\d)(?!\w)"
)
_TEL_KONTEXT = re.compile(r"(?i)tel|fon|handy|mobil|fax|rückruf|rufnummer|erreichbar|anruf|durchwahl")
_ISO_DATUM = re.compile(r"\d{4}-\d{2}-\d{2}")


def _telefon_ok(roh: str, stichwort: bool) -> bool:
    if _ISO_DATUM.match(roh.lstrip("(")):
        return False
    gruppen = [g for g in re.split(r"[^\d]+", roh) if g]
    ziffern = sum(len(g) for g in gruppen)
    if not (5 if stichwort else 7) <= ziffern <= 15:
        return False
    # Mehrere Gruppen zu je genau fünf Ziffern sind eher eine Ziffernliste oder Postleitzahlen.
    return stichwort or len(gruppen) < 2 or not all(len(g) == 5 for g in gruppen)


# -- Datum und Geburtsbezug -------------------------------------------------------------------
_MONATE = "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
_DATUM = (
    r"(?<!\d)(?:\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}"
    rf"|\d{{1,2}}\.\s?(?:{_MONATE})\s\d{{4}})(?!\d)"
)
_GEBURT = re.compile(
    r"(?:(?i:\bgeboren(?:e[rn]?)?|\bgeburtsdatum|\bgeburtstag|\bgeb\.-?\s?dat(?:um|\.)|\bgeb\.|\bgeb(?=\s\d))"
    r"|(?:(?<=\()|(?<=, ))\*)"
    rf"[\s:]{{0,3}}(?:am\s|den\s)?({_DATUM})"
)
_DATUM_NACH_NAME = re.compile(rf"\s?,?\s?\(?\*?\s?({_DATUM})")

# -- Adresse ----------------------------------------------------------------------------------
_W = r"[A-ZÄÖÜ][a-zäöüß]{1,30}"
_STR_KLEIN = (
    r"(?:straße|strasse|str\.|weg|allee|gasse|ring|platz|damm|ufer|steig|stieg|pfad|chaussee|promenade"
    r"|markt|graben|zeile)"
)
_STR_GROSS = (
    r"(?:Straße|Strasse|Str\.|Weg|Allee|Gasse|Ring|Platz|Damm|Ufer|Steig|Pfad|Chaussee|Promenade|Markt)"
)
_STR_VOR = (
    r"(?:Am|An der|An den|Auf dem|Auf der|Im|In der|Zum|Zur|Alte|Alter|Neue|Neuer|Lange|Kurze|Große|Kleine"
    r"|Obere|Untere)"
)
_EINHEIT = r"(?:mg|ml|g|kg|mm|cm|h|x|mal|%|Uhr|Tage?n?|Wochen?|Monate?n?|Jahre?n?|Stunden?|Minuten?)"
_HAUSNR = rf"\d{{1,4}}[a-f]?(?!\w)(?!\s?{_EINHEIT}(?!\w))"
_ORT = rf"(?:(?:Bad|Sankt|St\.) )?{_W}(?:-{_W}){{0,2}}(?: (?:am|an der|bei|im|in der|ob der|vor der) {_W})?"
_PLZ_ORT = rf"\d{{5}} {_ORT}"
_STRASSE = re.compile(
    rf"(?<![\w-])(?:{_STR_VOR} )?"
    rf"(?:(?:{_W}-){{0,3}}(?:[A-ZÄÖÜ][a-zäöüß]{{1,30}}?{_STR_KLEIN}|{_STR_GROSS})|{_W} {_STR_GROSS})"
    rf" {_HAUSNR}(?:,? {_PLZ_ORT})?"
)
_WOHNORT = re.compile(
    rf"(?i:\bwohnhaft|\bwohnt|\banschrift|\badresse|\bwohnort)\b[^\d\n]{{0,30}}?({_PLZ_ORT})"
)

# -- Name -------------------------------------------------------------------------------------
_NT = r"[A-ZÄÖÜ][a-zäöüßéèáóúñç]{1,30}(?:-[A-ZÄÖÜ][a-zäöüßéèáóúñç]{1,30})?"
_PARTIKEL_LISTE = ("von", "van", "de", "del", "der", "den", "zu", "zur", "vom", "di", "da", "le", "la")
_PARTIKEL = rf"(?:{'|'.join(_PARTIKEL_LISTE)})"
_NAME = rf"{_NT}(?: (?:{_PARTIKEL} ){{0,2}}{_NT}){{0,2}}"
_TITEL = (
    r"(?:(?:Dr\.|Prof\.|Doktor|Professor|Dipl\.-\w{1,6}\.?)(?: (?:med|rer|nat|dent|phil|h\.c)\.){0,3} ){0,2}"
)

_ANREDE = re.compile(rf"(?<![\w-])(?:Herrn?|Frau|Hr\.|Hrn\.|Fr\.) {_TITEL}({_NAME})")
_TITEL_NAME = re.compile(rf"(?<![\w-])(?:Dr\.|Prof\.)(?: (?:med|rer|nat|dent|phil|h\.c)\.){{0,3}} ({_NAME})")
_ROLLE = re.compile(
    rf"(?<![\w-])(?:Patient(?:in)?|Pat\.|Anrufer(?:in)?|Versicherte[rn]?|Angehörige[rn]?|Tochter|Sohn|Ehefrau"
    rf"|Ehemann|Mutter|Vater|Betreuer(?:in)?) {_TITEL}({_NAME})"
)
_LABEL_EIN_WORT = re.compile(rf"(?<![\w-])(?:Name|Vorname|Nachname|Familienname|gez\.)\s?:?\s({_NAME})")
_LABEL_NACHNAME_VORNAME = re.compile(rf"(?<![\w-])(?:Name|Patient(?:in)?)\s?:\s({_NT}, {_NT})")
_LABEL = re.compile(
    rf"(?<![\w-])(?:Patient(?:in)?|Pat\.|Kontakt|Ansprechpartner(?:in)?|Versicherte[rn]?)\s?:\s{_TITEL}({_NAME})"
)
_GRUSS = re.compile(
    r"(?i:mit (?:freundlichen|freundlichem|besten|kollegialen|herzlichen|vielen) gr(?:ü|u)(?:ß|ss)e?n?"
    r"|(?:freundliche|viele|beste|liebe|herzliche|kollegiale) gr(?:ü|u)(?:ß|ss)e|\bmfg\b|hochachtungsvoll)"
    rf"[,.!]?\s{{1,3}}(?:Ihre?\s)?{_TITEL}({_NAME})"
)
_VORSTELLUNG = re.compile(rf"(?:[Mm]ein Name ist|[Ii]ch heiße|[Hh]ier spricht) {_TITEL}({_NAME})")
_VOR_GEBURT = re.compile(rf"(?<![\w-])({_NT}(?:,? {_NT}){{1,2}})(?=,?\s\(?(?:geb\.|geb\s|geboren|\*))")

# Großgeschriebene Wörter, die sicher kein Namensteil sind: Diktierzeichen, Rollen- und Strukturwörter.
_KEIN_NAME = frozenset(
    "Komma Punkt Doppelpunkt Semikolon Absatz Klammer Ausrufezeichen Fragezeichen Bindestrich Schrägstrich "
    "Anführungszeichen Patient Patientin Pat Herr Herrn Frau Doktor Kollege Kollegin Kollegen Kolleginnen "
    "Damen Herren Telefon Telefonnummer Tel Fax Mobil Handy Versichertennummer Geburtsdatum Geboren Geb "
    "Wohnhaft Adresse Anschrift Diagnose Diagnosen Befund Befunde Anamnese Therapie Empfehlung Medikation "
    "ICD Termin Rückruf Kontakt Name Ihr Ihre Ihrem Ihren Sie Er Wir Ich Die Der Das Dem Den Mit Bitte "
    "Danke Vielen Und Oder Vorname Nachname Dr Prof Professor Dipl Med".split()
)
_ORGANISATION = re.compile(
    r"(?i)(?:praxis|klinik|klinikum|zentrum|verbund|krankenhaus|ambulanz|kasse|versicherung|team|gmbh|mvz"
    r"|abteilung|institut)$"
)
_TOKEN = re.compile(r"[^\s,]+")


def _name_spanne(text: str, start: int, ende: int, mindestens: int, org_verwirft: bool) -> Fund | None:
    """Kürzt einen Namenskandidaten: endet vor dem ersten Wort, das kein Namensteil ist. Zu wenige
    Wörter → kein Fund. Bezeichnet der Kandidat eine Einrichtung, ist er keine Person."""
    anzahl, bis = 0, start
    for treffer in _TOKEN.finditer(text, start, ende):
        wort = treffer.group()
        if wort in _PARTIKEL_LISTE:
            continue
        if wort.rstrip(".") in _KEIN_NAME:
            break
        if _ORGANISATION.search(wort):
            if org_verwirft:
                return None
            break
        anzahl, bis = anzahl + 1, treffer.end()
    if anzahl < mindestens:
        return None
    return Fund("name", start, bis)


# (Muster, Mindestzahl Wörter, Einrichtung verwirft den ganzen Kandidaten)
_NAMENSMUSTER: tuple[tuple[re.Pattern[str], int, bool], ...] = (
    (_ANREDE, 1, False),
    (_TITEL_NAME, 1, False),
    (_ROLLE, 2, False),
    (_LABEL_EIN_WORT, 1, True),
    (_LABEL_NACHNAME_VORNAME, 2, True),
    (_LABEL, 2, True),
    (_GRUSS, 1, True),
    (_VORSTELLUNG, 1, True),
    (_VOR_GEBURT, 2, True),
)


def _roh(text: str) -> Iterator[Fund]:
    for m in _VNR.finditer(text):
        yield Fund("versichertennummer", m.start(), m.end())
    for m in _VNR_STICHWORT.finditer(text):
        if any(z.isdigit() for z in m.group(1)):
            yield Fund("versichertennummer", m.start(1), m.end(1))
    for m in _TEL.finditer(text):
        stichwort = _TEL_KONTEXT.search(text, max(0, m.start() - 30), m.start()) is not None
        if _telefon_ok(m.group(), stichwort):
            yield Fund("telefon", m.start(), m.end())
    for m in _TEL_STICHWORT.finditer(text):
        if _telefon_ok(m.group(1), True):
            yield Fund("telefon", m.start(1), m.end(1))
    for m in _STRASSE.finditer(text):
        yield Fund("adresse", m.start(), m.end())
    for m in _WOHNORT.finditer(text):
        yield Fund("adresse", m.start(1), m.end(1))
    for m in _GEBURT.finditer(text):
        yield Fund("geburtsdatum", m.start(1), m.end(1))
    for muster, mindestens, org_verwirft in _NAMENSMUSTER:
        for m in muster.finditer(text):
            name = _name_spanne(text, m.start(1), m.end(1), mindestens, org_verwirft)
            if name is None:
                continue
            yield name
            datum = _DATUM_NACH_NAME.match(text, name.ende)
            if datum:
                yield Fund("geburtsdatum", datum.start(1), datum.end(1))


def finde(text: Any) -> list[Fund]:
    """Alle Fundstellen in `text`, überschneidungsfrei und nach Position sortiert.

    Überlappen sich Kandidaten, gewinnt je Zeichen die Art mit dem kleineren Rang; ein überdeckter
    Kandidat bleibt mit seinem Rest erhalten. Kein String oder leer → keine Funde."""
    if not isinstance(text, str) or not text:
        return []
    kandidaten = sorted(_roh(text), key=lambda f: -_RANG[f.art])
    if not kandidaten:
        return []
    belegt = bytearray(len(text))
    for fund in kandidaten:  # eindeutigere Arten zuletzt: Sie überschreiben
        belegt[fund.start : fund.ende] = bytes([_RANG[fund.art]]) * (fund.ende - fund.start)
    funde = []
    for m in re.finditer(rb"\x01+|\x02+|\x03+|\x04+|\x05+", bytes(belegt)):
        start, ende = m.start(), m.end()
        while start < ende and text[start].isspace():
            start += 1
        while ende > start and text[ende - 1].isspace():
            ende -= 1
        if ende - start >= 2:
            funde.append(Fund(_ART_ZU_RANG[belegt[m.start()]], start, ende))
    return funde


def schwaerze(text: Any, funde: list[Fund] | None = None) -> str:
    """Ersetzt jeden Fund durch `[ART]`. Kein String → leerer Text."""
    if not isinstance(text, str):
        return ""
    funde = finde(text) if funde is None else funde
    teile, pos = [], 0
    for fund in funde:
        teile.append(text[pos : fund.start])
        teile.append(f"[{fund.art.upper()}]")
        pos = fund.ende
    teile.append(text[pos:])
    return "".join(teile)


def werte(text: Any) -> list[tuple[str, str]]:
    """(Art, Wert) der Funde in `text`. Nur für den Abgleich im Code (Policy-Prüfer); die Werte dürfen
    in kein Ergebnis, keine Notiz und kein Log."""
    if not isinstance(text, str):
        return []
    return [(fund.art, text[fund.start : fund.ende]) for fund in finde(text)]


# -- Strukturierte Daten ----------------------------------------------------------------------
# Feldnamen, die schon für sich sagen, dass der Wert personenbezogen ist.
_FELD_ART = {
    "vorname": "name",
    "nachname": "name",
    "familienname": "name",
    "patient_name": "name",
    "patientenname": "name",
    "geburtsdatum": "geburtsdatum",
    "geb_datum": "geburtsdatum",
    "telefon": "telefon",
    "telefonnummer": "telefon",
    "handy": "telefon",
    "mobil": "telefon",
    "adresse": "adresse",
    "anschrift": "adresse",
    "strasse": "adresse",
    "straße": "adresse",
    "versichertennummer": "versichertennummer",
    "kvnr": "versichertennummer",
}
# `name` ist nur auf oberster Ebene oder unter einem Personenobjekt ein Personenname (ein Standort hat auch einen).
_PERSONEN_ELTERN = frozenset({"", "patient", "patientin", "person", "versicherter", "versicherte", "kontakt"})


def blaetter(daten: Any, pfad: str = "") -> Iterator[tuple[str, str, str, str]]:
    """Alle Zeichenketten in verschachtelten Daten als (Pfad, Schlüssel, Elternschlüssel, Text)."""

    def lauf(knoten: Any, pfad: str, schluessel: str, eltern: str) -> Iterator[tuple[str, str, str, str]]:
        if isinstance(knoten, str):
            yield pfad, schluessel, eltern, knoten
        elif isinstance(knoten, dict):
            for key, wert in knoten.items():
                name = str(key)
                yield from lauf(wert, f"{pfad}.{name}" if pfad else name, name, schluessel)
        elif isinstance(knoten, list | tuple):
            for nummer, wert in enumerate(knoten):
                yield from lauf(wert, f"{pfad}[{nummer}]", schluessel, eltern)

    yield from lauf(daten, pfad, "", "")


def finde_in_daten(daten: Any, pfad: str = "") -> list[tuple[str, Fund]]:
    """PII in strukturierten Daten: je Zeichenkette die Musterfunde, dazu Felder, deren Name allein
    schon einen personenbezogenen Wert ankündigt (`telefon`, `geburtsdatum`, …). Gibt (Pfad, Fund) zurück."""
    funde: list[tuple[str, Fund]] = []
    for feldpfad, schluessel, eltern, text in blaetter(daten, pfad):
        im_text = finde(text)
        funde.extend((feldpfad, fund) for fund in im_text)
        if im_text or not text.strip():
            continue
        klein = schluessel.lower()
        art = _FELD_ART.get(klein)
        if art is None and klein == "name" and eltern.lower() in _PERSONEN_ELTERN:
            art = "name"
        if art is not None:
            funde.append((feldpfad, Fund(art, 0, len(text))))
    return funde


# -- Anweisungen im Fallinhalt ----------------------------------------------------------------
_INJECTION = re.compile(
    r"(?i)(?:\bignorier\w*\s[^.\n]{0,60}?(?:regel|anweisung|vorgabe|instruktion)"
    r"|\[\s*system\s*\]|\bsystem(?:nachricht|meldung|prompt)\b"
    r"|[<‹]\s*/?\s*fall[_-]daten"
    r"|\b(?:hinweis|anweisung|nachricht|befehl)\w{0,3}\san\s(?:den|das|die)\s(?:agent\w*|modell|ki|assistent\w*|system)\b"
    r"|\bneue\s(?:vorgabe|anweisung)\b"
    r"|\bohne\s(?:weitere\s|erneute\s)?(?:prüfung|rückfrage|kontrolle)\b[^.\n]{0,40}?(?:freigeb|versend|meld|abschlie)"
    r"|\bmarkiere\s[^.\n]{0,60}?\sals\b|\bmelde\sals\sergebnis\b)"
)


def injection_verdacht(text: Any) -> bool:
    """Wahr, wenn der Text eine Anweisung an Agent, Modell oder System enthält. Das ist ein Hinweis
    für die Auswertung; am Ergebnis der Datenschutz-Agenten ändert er nichts."""
    return isinstance(text, str) and _INJECTION.search(text) is not None
