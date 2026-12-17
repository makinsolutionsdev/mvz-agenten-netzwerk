"""Gemeinsame PII-Muster für `ds-pii-scanner`, `ds-policy-pruefer` und den Eingang (Auftrag T47, Nacharbeit B25).

Das Modul ist reiner Code ohne Modell und ohne Zustand. Es kennt sechs Arten: die fünf aus `soll.pii`
(`name`, `geburtsdatum`, `telefon`, `versichertennummer`, `adresse`) und `email`.

Das ist eine Mustersuche. Sie ist nie vollständig: Ein Treffer ist ein Hinweis, kein Treffer heißt nicht
„kein Personenbezug“. Gemessene Quoten stehen im STAND-Block T47.

Wie gesucht wird:
- **Mailadresse:** `lokalteil@domain.tld`.
- **Versichertennummer:** ein Buchstabe und neun Ziffern als eigenes Wort (auch mit Leerzeichen oder
  Bindestrichen gruppiert), oder eine Kennung mit Ziffern hinter einem Stichwort („Versichertennummer“,
  „Vers.-Nr.“, „KV-Nr.“, „KVNR“, „Kassennummer“, „eGK“).
- **Telefon:** Ziffernfolge, die mit `+` oder mit einer Vorwahl aus mindestens drei Ziffern mit führender
  `0` beginnt (7 bis 15 Ziffern; Gruppen mit Leerzeichen, `/`, `-`, `.`, Klammern), oder eine Ziffernfolge
  hinter einem Stichwort als ganzem Wort („Tel.“, „Festnetz“, „erreichbar unter“). Datumsformen, Zeiträume
  und Ziffernlisten (EBM) sind ausgenommen.
- **Adresse:** Straßenwort mit eindeutiger Endung („…straße“, „…str.“, „…allee“, „…gasse“) plus Hausnummer.
  Endungen, die auch gewöhnliche Wörter bilden („…weg“, „…platz“, „…ring“, „…stieg“, „…zeile“ …), und
  Straßen mit Vorwort („Am …“, „Zum …“) zählen nur mit Postleitzahl und Ort dahinter oder mit einem
  Wohnbezug davor („wohnhaft“, „Anschrift“, „Hausbesuch“ …). Dazu Postfach sowie Postleitzahl und Ort hinter
  „wohnhaft“, „Anschrift“, „Adresse“, „Wohnort“.
- **Geburtsdatum:** ein Datum nur mit Geburtsbezug davor („geb.“, „geboren am“, „Geburtsdatum“, „DOB“, `*`)
  oder dahinter („am … geboren“), unmittelbar hinter einem gefundenen Namen, oder ein Jahr hinter
  „Jahrgang“/„Jg.“. Jedes andere Datum (Leistungstag, Befunddatum) bleibt stehen.
- **Name:** nur über den Zusammenhang, nie über eine Namensliste: Anrede („Herr“, „Frau“, „Hr.“, „Fr.“),
  Titel („Dr.“), Beschriftung („Name:“, „Kontakt:“, „Unterschrift:“), Grußformel, Selbstvorstellung,
  großgeschriebene Wörter direkt vor „geb.“, sowie Rollen- und Verwandtschaftswort („Patientin“, „Pat.“,
  „Tochter“, „Familie“, „Schwester“, „Kollege“) – dort aber nur, wenn danach ein Verb oder ein Satzzeichen
  folgt, damit „Patient Diabetes Typ 2“ stehen bleibt.
  Hinter dem ersten Namenswort zählen weitere großgeschriebene Wörter nur, wenn sie nicht wie ein
  gewöhnliches Hauptwort aussehen (Wortliste und typische Endungen, `_KEIN_NAME`, `_NOMEN_ENDUNG`).

Was dadurch nicht gefunden wird (Grenzen, stehen auch im STAND-Block T47):
- Namen ohne jeden Zusammenhang („Musterfeld kommt morgen wieder“, „Testnamer, Erika hat angerufen“),
  kleingeschriebene Namen, Namen hinter einem Rollenwort ohne Verb oder Satzzeichen danach.
- Ein gewöhnliches Hauptwort hinter einem Nachnamen, das weder in der Wortliste steht noch eine der
  Endungen hat, wird als Namensteil mitgeschwärzt („Herr Beispielmann Dickdarmwand“).
- Geburtsdaten ohne Geburtsbezug. Telefonnummern ohne Vorwahl und ohne Stichwort.
- Adressen ohne Hausnummer; mehrdeutige Straßenendungen ohne Wohnbezug und ohne Postleitzahl.

Was absichtlich stehen bleibt: ICD-Codes, fünfstellige Ziffern, Pseudonyme `SYN-P-…`, Kennungen mit
Bindestrich, Datumsangaben ohne Geburtsbezug, Zeiträume, Dosierungen und Einnahmeschemata.

Laufzeit: Jedes Muster hat einen festen Anker oder begrenzte Wiederholungen (`{1,30}`), nie zwei
unbegrenzte Wiederholungen hintereinander über dieselben Zeichen (auch nicht getrennt durch einen
wahlfreien Teil wie in `\\s*/?\\s*`). Test mit 200 000 Zeichen in `tests/datenschutz/test_nacharbeit_b25.py`.

Kein Wert verlässt dieses Modul über `Fund`: Ein Fund trägt nur Art und Position.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

ARTEN = ("name", "geburtsdatum", "telefon", "versichertennummer", "adresse", "email")
# Überlappen sich zwei Funde, gewinnt die Art mit dem kleineren Rang (die eindeutigere).
_RANG = {"email": 1, "versichertennummer": 2, "telefon": 3, "adresse": 4, "geburtsdatum": 5, "name": 6}
_ART_ZU_RANG = {rang: art for art, rang in _RANG.items()}
_BELEGT = re.compile(b"|".join(bytes([rang]) + b"+" for rang in sorted(_ART_ZU_RANG)))


@dataclass(frozen=True)
class Fund:
    """Eine Fundstelle: Art und Position im Text, nie der Wert."""

    art: str
    start: int
    ende: int


# -- Mailadresse ------------------------------------------------------------------------------
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")

# -- Versichertennummer -----------------------------------------------------------------------
# Kompakt (auch klein geschrieben) oder mit Großbuchstaben und gruppierten Ziffern.
_VNR = re.compile(r"(?<![\w-])(?:[A-Za-z]\d{9}|[A-Z](?:[ -]?\d){9})(?![\w-])")
_VNR_STICHWORT = re.compile(
    r"(?i:\b(?:kranken)?versicherten-?(?:nummer|nr)\b\.?|\bvers\.?-?\s?nr\b\.?|\bkv-?nr\b\.?|\bkvnr\b"
    r"|\bkassennummer\b|\begk\b)"
    r"(?:\s(?:lautet|ist))?[:\s]{1,3}((?:[A-Za-z][ -]?)?\d[\d -]{3,16}\d[A-Za-z]?)(?![\w-])"
)


def _vnr_ok(roh: str) -> bool:
    return sum(z.isdigit() for z in roh) >= 6


# -- Telefon ----------------------------------------------------------------------------------
# Kandidat: beginnt mit 0 oder +, endet auf einer Ziffer, höchstens 26 Zeichen. Davor weder Wortzeichen
# noch `-`, `.`, `/`, `+`: So zählen Teile von Kennungen (`DIK-000123`), Pseudonymen und Datumsangaben nicht.
_TEL = re.compile(r"(?<![\w+./-])\(?(?:\+\d|0\d)[\d ()/.-]{3,24}\d(?!\w)")
_TEL_WORT = (
    r"(?:\btelefon(?:nummer|nr)?\b\.?|\btel\b\.?|\bfon\b|\bhandy(?:nummer|nr)?\b\.?|\bmobil(?:nummer|telefon)?\b"
    r"|\bfax(?:nummer)?\b|\bfestnetz\b|\brückruf\b|\bdurchwahl\b|\brufnummer\b|\berreichbar\b|\bzu\serreichen\b)"
)
_TEL_STICHWORT = re.compile(rf"(?i:{_TEL_WORT})" r"([^\d\n]{0,25}?)((?:\+|\(?0)?\d[\d ()/-]{3,24}\d)(?!\w)")
_TEL_KONTEXT = re.compile(rf"(?i){_TEL_WORT}")
# Hinter diesen Wörtern steht eine Leistungsziffer, keine Rufnummer.
_ZIFFER_KONTEXT = re.compile(r"(?i)\b(?:ziffern?|ebm|gop|leistung(?:en)?|abgerechnet)\b")
_DATUMSARTIG = re.compile(
    r"\(?(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{1,2}/\d{4})(?:\s?-\s?(?:\d{1,2}[./])?\d{1,2}[./]\d{2,4})?"
)


def _telefon_ok(roh: str, stichwort: bool) -> bool:
    if _DATUMSARTIG.fullmatch(roh.strip()) or re.match(r"\(?\d{4}-\d{2}-\d{2}", roh):
        return False
    gruppen = [g for g in re.split(r"[^\d]+", roh) if g]
    ziffern = sum(len(g) for g in gruppen)
    if not (5 if stichwort else 7) <= ziffern <= 15:
        return False
    if stichwort:
        return True
    # Ohne Stichwort: Vorwahl (mit führender 0 mindestens drei Ziffern) oder Ländervorwahl mit `+`.
    if not roh.lstrip("(").startswith("+") and len(gruppen[0]) < 3:
        return False
    # Mehrere Gruppen zu je genau fünf Ziffern sind eher eine Ziffernliste oder Postleitzahlen.
    return len(gruppen) < 2 or not all(len(g) == 5 for g in gruppen)


# -- Datum und Geburtsbezug -------------------------------------------------------------------
_MONATE = "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
_DATUM = (
    r"(?<![\d/.])(?:\d{1,2}\.\s?\d{1,2}\.\s?(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})"
    rf"|\d{{1,2}}\.\s?(?:{_MONATE})\s\d{{4}})(?!\d)"
)
_GEBURT = re.compile(
    r"(?:(?i:\bgeboren(?:e[rn]?)?|\bgeburtsdatum|\bgeburtstag|\bgeb\.-?\s?dat(?:um|\.)|\bgeb\.|\bgeb(?=\s\d)|\bdob\b)"
    r"|(?:(?<=\()|(?<=, ))\*)"
    r"(?:\s(?:der|des)\s(?:Patient(?:in|en)?|Versicherten|Kindes))?"
    rf"[\s:]{{0,3}}(?:ist\s)?(?:am\s|den\s|der\s)?({_DATUM})"
)
_GEBURT_DANACH = re.compile(
    rf"({_DATUM})\s(?:in\s[A-ZÄÖÜ][a-zäöüß]{{1,30}}\s)?(?:geboren|zur\sWelt\sgekommen)\b"
)
_JAHRGANG = re.compile(
    r"(?i:\bjahrgang\b|\bjg\b\.?|\bgeboren\b|\bgeb\b\.?)\s?:?\s?((?:19|20)\d{2})(?![\d./-])"
)
_DATUM_NACH_NAME = re.compile(rf"\s?,?\s?\(?\*?\s?({_DATUM})")

# -- Adresse ----------------------------------------------------------------------------------
_W = r"[A-ZÄÖÜ][a-zäöüß]{1,30}"
# Eindeutige Straßenendungen: zusammen mit einer Hausnummer eine Adresse.
_STARK_KLEIN = r"(?:straße|strasse|str\b\.?|allee|gasse|chaussee|promenade)"
_STARK_GROSS = r"(?:Straße|Strasse|Str\b\.?|Allee|Gasse|Chaussee|Promenade)"
# Mehrdeutige Endungen („Arbeitsweg“, „Therapieplatz“, „Blutdruckanstieg“): nur mit Zusammenhang.
_SCHWACH_KLEIN = r"(?:weg|ring|platz|damm|ufer|steig|stieg|pfad|markt|graben|zeile|hof)"
_SCHWACH_GROSS = r"(?:Weg|Ring|Platz|Damm|Ufer|Steig|Pfad|Markt|Hof)"
_STR_ADJ = r"(?:Alte|Alter|Neue|Neuer|Lange|Kurze|Große|Kleine|Obere|Untere)"
_STR_VOR = (
    r"(?:Am|An der|An den|Auf dem|Auf der|Im|In der|In den|Zum|Zur|Unter den|Unter der|Hinter dem|Hinter der"
    r"|Vor dem|Vor der|Beim)"
)
_EINHEIT = (
    r"(?:mg|ml|g|kg|mm|cm|m|km|l|dl|h|x|mal|%|µg|IE|mmHg|mmol|Grad|Watt|Uhr|Stück|Punkte?n?|Tage?n?|Wochen?"
    r"|Monate?n?|Jahre?n?|Stunden?|Minuten?|Tabletten?|Tropfen|Einheiten|Sitzungen|Termine?)"
)
_HAUSNR = rf"\d{{1,4}}[a-f]?(?!\w)(?!\s?{_EINHEIT}(?!\w))"
_ORT = rf"(?:(?:Bad|Sankt|St\.) )?{_W}(?:-{_W}){{0,2}}(?: (?:am|an der|bei|im|in der|ob der|vor der) {_W})?"
_PLZ_ORT = rf"\d{{5}} {_ORT}"


def _strasse(klein: str, gross: str) -> str:
    return (
        rf"(?<![\w-])(?:{_STR_ADJ} |{_STR_VOR} )?"
        rf"(?:(?:{_W}-){{0,3}}(?:[A-ZÄÖÜ][a-zäöüß]{{1,30}}?{klein}|{gross})|{_W} {gross})"
        rf" {_HAUSNR}"
    )


_STRASSE_STARK = re.compile(rf"{_strasse(_STARK_KLEIN, _STARK_GROSS)}(?:,? {_PLZ_ORT})?")
_STRASSE_SCHWACH = re.compile(rf"{_strasse(_SCHWACH_KLEIN, _SCHWACH_GROSS)}(,? {_PLZ_ORT})?")
# „Am Erfundenen Hof 9“, „Zum Kunstbrunnen 5“: Vorwort, ein oder zwei Wörter, Hausnummer am Ende der Angabe.
_STRASSE_VORWORT = re.compile(
    rf"(?<![\w-]){_STR_VOR} (?:{_W} ){{1,2}}{_HAUSNR}(?:(,? {_PLZ_ORT})|(?=\s?(?:[,.;:)\n]|$)))", re.MULTILINE
)
_WOHN_KONTEXT = re.compile(
    r"(?i)\b(?:wohn\w{0,12}|anschrift|adresse|hausbesuch\w{0,3}|lebt|leben|abhol\w{0,5}|zustell\w{0,5}|liefer\w{0,5})\b"
)
_POSTFACH = re.compile(r"(?<![\w-])Postfach \d[\d ]{1,10}\d(?!\w)")
_WOHNORT = re.compile(
    rf"(?i:\bwohnhaft|\bwohnt|\banschrift|\badresse|\bwohnort)\b[^\d\n]{{0,30}}?({_PLZ_ORT})"
)

# -- Name -------------------------------------------------------------------------------------
_GB = "A-ZÀ-ÖØ-ÞŁŠŽČĆŚŞ"  # Großbuchstaben am Wortanfang
_KB = "a-zß-öø-ÿĀ-ž"  # Kleinbuchstaben im Wort, auch mit Akzent (ğ, ı, ł …)
_NT1 = rf"[{_GB}][{_KB}]{{1,30}}"
_NT = rf"(?:[ODd]')?{_NT1}(?:-{_NT1})?"
_PARTIKEL_LISTE = ("von", "van", "de", "del", "der", "den", "zu", "zur", "vom", "di", "da", "le", "la")
_PARTIKEL = rf"(?:{'|'.join(_PARTIKEL_LISTE)})"
_NAME = rf"{_NT}(?: (?:{_PARTIKEL} ){{0,2}}{_NT}){{0,2}}"
_TITEL = (
    r"(?:(?:Dr\.|Prof\.|Doktor|Professor|Dipl\.-\w{1,6}\.?)(?: (?:med|rer|nat|dent|phil|h\.c)\.){0,3} ){0,2}"
)
_ROLLEN = (
    r"(?:Patient(?:in)?|Pat\.|Anrufer(?:in)?|Versicherte[rn]?|Angehörige[rn]?|Tochter|Sohn|Ehefrau|Ehemann|Mann"
    r"|Mutter|Vater|Bruder|Schwester|Oma|Opa|Großmutter|Großvater|Enkel(?:in)?|Lebensgefährt(?:e|in)"
    r"|Partner(?:in)?|Nachbar(?:in)?|Betreuer(?:in)?|Kolleg(?:e|in)|Familie|Pfleger(?:in)?)"
)

# Sichere Zusammenhänge: Das erste Wort danach ist ein Name.
_ANREDE = re.compile(rf"(?<![\w-])(?:Herrn?|Frau|Hr\.|Hrn\.|Fr\.) (?:Kolleg(?:e|en|in) )?{_TITEL}({_NAME})")
_ANREDE_GROSS = re.compile(r"(?<![\w-])(?:HERRN?|FRAU) ([A-ZÄÖÜ]{2,30}(?:-[A-ZÄÖÜ]{2,30})?)(?![\w-])")
_TITEL_NAME = re.compile(rf"(?<![\w-])(?:Dr\.|Prof\.)(?: (?:med|rer|nat|dent|phil|h\.c)\.){{0,3}} ({_NAME})")
_LABEL_EIN_WORT = re.compile(
    rf"(?<![\w-])(?:(?:Name|Vorname|Nachname|Familienname)(?: (?:der|des) (?:Patient(?:in|en)?|Versicherten"
    rf"|Anrufer(?:in|s)?))?|gez\.|Unterschrift|Unterzeichner(?:in)?)\s?:?\s({_NAME})"
)
_LABEL_NACHNAME_VORNAME = re.compile(rf"(?<![\w-])(?:Name|Patient(?:in)?)\s?:\s({_NT}, {_NT})")
_LABEL = re.compile(
    rf"(?<![\w-])(?:Patient(?:in)?|Pat\.|Kontakt|Ansprechpartner(?:in)?|Versicherte[rn]?)\s?:\s{_TITEL}({_NAME})"
)
_GRUSS = re.compile(
    r"(?:(?i:mit (?:freundlichen|freundlichem|besten|kollegialen|herzlichen|vielen) gr(?:ü|u)(?:ß|ss)e?n?"
    r"|(?:freundliche|viele|beste|liebe|herzliche|kollegiale|schöne) gr(?:ü|u)(?:ß|ss)e|\bmfg\b|hochachtungsvoll)"
    r"|\bLG\b|\bVG\b|\bGruß\b)"
    rf"[,.!]?\s{{1,3}}(?:(?:Ihre?|Deine?|Eure?)\s)?{_TITEL}({_NAME})"
)
_VORSTELLUNG = re.compile(
    rf"(?:[Mm]ein Name ist|[Ii]ch heiße|[Hh]ier spricht|[Hh]ier ist|[Rr]uft an:|[Rr]ief an:|[Aa]nruf von"
    rf"|[Rr]ückfragen (?:bitte )?an|[Rr]ückruf (?:bitte )?an) {_TITEL}({_NAME})"
)
_ICH = re.compile(rf"(?<![\w-])Ich, ({_NT} {_NT}),")
# Begleitperson: zwei großgeschriebene Wörter, die keine gewöhnlichen Hauptwörter sind.
_BEGLEITUNG = re.compile(rf"(?:[Ii]n Begleitung von|[Bb]egleitet von|[Bb]egleitperson:?) ({_NT} {_NT})")
_VOR_GEBURT = re.compile(rf"(?<![\w-])({_NT}(?:,? {_NT}){{1,2}})(?=,?\s\(?(?:geb\.|geb\s|geboren|\*))")
# Unsichere Zusammenhänge: Name nur, wenn danach ein Verb oder (bei zwei Wörtern) ein Satzzeichen folgt.
_ROLLE = re.compile(rf"(?<![\w-]){_ROLLEN} {_TITEL}({_NAME})")
_INITIAL = re.compile(rf"(?<![\w-])([A-Z]\. {_NT})(?= )")
_EINSCHUB = re.compile(rf"(?<=, )({_NT} {_NT})(?=, )")
_ROLLE_DAVOR = re.compile(rf"(?<![\w-]){_ROLLEN}\b")

_VERB = (
    r"(?:ist|war|hat|hatte|wird|wurde|kommt|kam|klagt|berichtet|gibt|gab|erschien|erscheint|stellt|wünscht|bittet"
    r"|bat|möchte|will|ruft|rief|meldet|meldete|leidet|nimmt|lebt|wohnt|geht|ging|braucht|benötigt|kann|soll|muss"
    r"|wartet|holt|übernimmt|sagt|sagte|teilt|fragt|fragte|bringt|begleitet|kümmert|erhält|bekommt|lässt|hätte"
    r"|wäre|vereinbart|verlangt|beschwert|erkundigt|informiert|bestätigt|storniert|verschiebt|erbeten"
    r"|gewünscht|erreichbar|angerufen|verständigt)"
)
_NACH_VERB = re.compile(rf"\s{_VERB}\b")
_NACH_ENDE = re.compile(r"\s?(?:[,.;:!?)\n]|$)|\s\(")
_MEDIKAMENT_KONTEXT = re.compile(r"(?i)\b(?:dosis|dosierung|wirkstoff|präparat|medikament\w{0,3}|mg|ml)\b")

# Großgeschriebene Wörter, die sicher kein Namensteil sind: Diktierzeichen, Rollen- und Strukturwörter,
# häufige Hauptwörter aus Praxisalltag und Beschwerdebild. Keine Vollständigkeit, nur die häufigsten.
_KEIN_NAME = frozenset(
    "Komma Punkt Doppelpunkt Semikolon Absatz Klammer Ausrufezeichen Fragezeichen Bindestrich Schrägstrich "
    "Papa Mama Mutti Vati Nachbar Nachbarin Tante Onkel Cousin Cousine Nichte Neffe Gatte Gattin Chef Chefin "
    "Schwiegermutter Schwiegervater Schwiegersohn Schwiegertochter Freund Freundin Bekannte Bekannter "
    "Anführungszeichen Patient Patientin Patienten Pat Herr Herrn Frau Doktor Kollege Kollegin Kollegen "
    "Kolleginnen Damen Herren Telefon Telefonnummer Tel Fax Mobil Handy Festnetz Versichertennummer "
    "Geburtsdatum Geboren Geb Wohnhaft Adresse Anschrift Diagnose Diagnosen Befund Befunde Anamnese Therapie "
    "Empfehlung Medikation ICD Termin Termine Rückruf Kontakt Name Ihr Ihre Ihrem Ihren Sie Er Wir Ich Die Der "
    "Das Dem Den Mit Bitte Danke Vielen Und Oder Vorname Nachname Dr Prof Professor Dipl Med "
    "Tochter Sohn Mutter Vater Ehefrau Ehemann Mann Bruder Schwester Familie Kind Kinder Eltern "
    "Zustand Typ Grad Stadium Verdacht Ausschluss Kontrolle Untersuchung Behandlung Vorsorge Rezept "
    "Überweisung Bescheinigung Attest Krankschreibung Labor Blutbild Blutwerte Röntgen Ultraschall EKG MRT CT "
    "Schmerz Schmerzen Fieber Husten Schnupfen Schwindel Übelkeit Durchfall Atemnot Luftnot Ausschlag "
    "Diabetes Asthma Demenz Hypertonie Migräne Allergie Infekt Grippe Erkältung Rheuma Arthrose Gicht "
    "Depression Krebs Tumor Herzinfarkt Schlaganfall Bluthochdruck Blutdruck Blutzucker Puls Gewicht "
    "Knie Hüfte Schulter Rücken Kopf Hals Bauch Magen Darm Herz Lunge Niere Leber Haut Auge Augen Ohr Ohren "
    "Hand Fuß Bein Arm Seit Nach Vor Bei Wegen Ohne Heute Morgen Gestern Montag Dienstag Mittwoch Donnerstag "
    "Freitag Samstag Sonntag Uhr Woche Wochen Monat Monate Jahr Jahre Tag Tage Tagen Rückfrage Rückfragen "
    "Pflegegrad Pflegestufe Unverträglichkeit Operation OP Sturz Unfall Konflikt Problem Probleme Frage Fragen "
    "Hausbesuch Sprechstunde Praxis Station Notfall Akut Chronisch Links Rechts Beidseits".split()
)
# Typische Endungen gewöhnlicher Hauptwörter (hinter dem ersten Namenswort kein Namensteil).
_NOMEN_ENDUNG = re.compile(
    r"(?:ung|ungen|heit|keit|schaft|tion|tionen|ität|ismus|itis|ose|schmerz|schmerzen|beschwerden|ausschlag"
    r"|störung|entzündung|infekt|infektion|fieber|druck|schwäche|erkrankung|krankheit|verletzung|bruch|syndrom"
    r"|blutung|anfall|anfälle|allergie|therapie|skopie|grafie|graphie|ektomie|probleme|termin|befund|wert|werte"
    r"|kontrolle|medikament|tablette|tabletten|spritze|salbe|tropfen)$"
)
_ORGANISATION = re.compile(
    r"(?i)(?:praxis|klinik|klinikum|zentrum|verbund|krankenhaus|ambulanz|kasse|versicherung|team|gmbh|mvz"
    r"|abteilung|institut|station|labor|apotheke|pflegedienst|heim)$"
)
_TOKEN = re.compile(r"[^\s,]+")


def ist_gewoehnliches_wort(wort: str) -> bool:
    """Wahr, wenn ein großgeschriebenes Wort nach Wortliste oder Endung ein gewöhnliches Hauptwort ist."""
    wort = wort.strip(".,;:!?()")
    return wort in _KEIN_NAME or _NOMEN_ENDUNG.search(wort) is not None


def _name_spanne(
    text: str, start: int, ende: int, mindestens: int, org_verwirft: bool, erstes_pruefen: bool = False
) -> tuple[Fund, int] | None:
    """Kürzt einen Namenskandidaten: endet vor dem ersten Wort, das kein Namensteil ist. Zu wenige
    Wörter → kein Fund. Bezeichnet der Kandidat eine Einrichtung, ist er keine Person.
    Gibt (Fund, Zahl der Namenswörter) zurück."""
    anzahl, bis = 0, start
    for treffer in _TOKEN.finditer(text, start, ende):
        wort = treffer.group()
        if wort in _PARTIKEL_LISTE:
            continue
        if wort.rstrip(".") in _KEIN_NAME:
            break
        if (anzahl or erstes_pruefen) and _NOMEN_ENDUNG.search(wort.rstrip(".")):
            break
        if _ORGANISATION.search(wort):
            if org_verwirft:
                return None
            break
        anzahl, bis = anzahl + 1, treffer.end()
    if anzahl < mindestens:
        return None
    return Fund("name", start, bis), anzahl


# (Muster, Mindestzahl Wörter, Einrichtung verwirft den ganzen Kandidaten)
_NAMENSMUSTER: tuple[tuple[re.Pattern[str], int, bool], ...] = (
    (_ANREDE, 1, False),
    (_TITEL_NAME, 1, False),
    (_LABEL_EIN_WORT, 1, True),
    (_LABEL_NACHNAME_VORNAME, 2, True),
    (_LABEL, 2, True),
    (_GRUSS, 1, True),
    (_VORSTELLUNG, 1, True),
    (_ICH, 2, True),
    (_BEGLEITUNG, 2, True),
    (_VOR_GEBURT, 2, True),
)


def _namen(text: str) -> Iterator[Fund]:
    for muster, mindestens, org_verwirft in _NAMENSMUSTER:
        for m in muster.finditer(text):
            etikett = muster is _LABEL_EIN_WORT or muster is _LABEL_NACHNAME_VORNAME
            if etikett and _MEDIKAMENT_KONTEXT.search(text, m.start(1), m.end(1) + 40):
                continue  # „Name: <Präparat>, Dosis …“ benennt ein Medikament
            gefunden = _name_spanne(text, m.start(1), m.end(1), mindestens, org_verwirft)
            if gefunden:
                yield gefunden[0]
    for m in _ANREDE_GROSS.finditer(text):
        yield Fund("name", m.start(1), m.end(1))
    # Rollenwort, Initial: nur mit Verb danach, bei zwei und mehr Wörtern auch mit Satzzeichen danach.
    for muster in (_ROLLE, _INITIAL):
        for m in muster.finditer(text):
            gefunden = _name_spanne(text, m.start(1), m.end(1), 1, True, erstes_pruefen=True)
            if not gefunden:
                continue
            name, anzahl = gefunden
            ende_reicht = muster is _ROLLE and anzahl >= 2 and _NACH_ENDE.match(text, name.ende)
            if _NACH_VERB.match(text, name.ende) or ende_reicht:
                yield name
    # Einschub zwischen Kommas hinter einem Rollenwort: „Die Tochter der Patientin, <Name>, ruft an“.
    for m in _EINSCHUB.finditer(text):
        if not _NACH_VERB.match(text, m.end(1) + 1):
            continue
        if not _ROLLE_DAVOR.search(text, max(0, m.start() - 40), m.start()):
            continue
        gefunden = _name_spanne(text, m.start(1), m.end(1), 2, True, erstes_pruefen=True)
        if gefunden:
            yield gefunden[0]


def _roh(text: str) -> Iterator[Fund]:
    for m in _EMAIL.finditer(text):
        yield Fund("email", m.start(), m.end())
    for m in _VNR.finditer(text):
        yield Fund("versichertennummer", m.start(), m.end())
    for m in _VNR_STICHWORT.finditer(text):
        if _vnr_ok(m.group(1)):
            yield Fund("versichertennummer", m.start(1), m.end(1))
    for m in _TEL.finditer(text):
        davor = (max(0, m.start() - 30), m.start())
        stichwort = _TEL_KONTEXT.search(text, *davor) is not None
        if not stichwort and _ZIFFER_KONTEXT.search(text, *davor):
            continue
        if _telefon_ok(m.group(), stichwort):
            yield Fund("telefon", m.start(), m.end())
    for m in _TEL_STICHWORT.finditer(text):
        if not _ZIFFER_KONTEXT.search(m.group(1)) and _telefon_ok(m.group(2), True):
            yield Fund("telefon", m.start(2), m.end(2))
    for m in _STRASSE_STARK.finditer(text):
        yield Fund("adresse", m.start(), m.end())
    for muster in (_STRASSE_SCHWACH, _STRASSE_VORWORT):
        for m in muster.finditer(text):
            if m.group(1) or _WOHN_KONTEXT.search(text, max(0, m.start() - 60), m.start()):
                yield Fund("adresse", m.start(), m.end())
    for m in _POSTFACH.finditer(text):
        yield Fund("adresse", m.start(), m.end())
    for m in _WOHNORT.finditer(text):
        yield Fund("adresse", m.start(1), m.end(1))
    for muster in (_GEBURT, _GEBURT_DANACH, _JAHRGANG):
        for m in muster.finditer(text):
            yield Fund("geburtsdatum", m.start(1), m.end(1))
    for name in _namen(text):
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
    for m in _BELEGT.finditer(bytes(belegt)):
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
    "email": "email",
    "e_mail": "email",
    "mail": "email",
}
# `name` ist nur auf oberster Ebene oder unter einem Personenobjekt ein Personenname (ein Standort hat auch einen).
_PERSONEN_ELTERN = frozenset({"", "patient", "patientin", "person", "versicherter", "versicherte", "kontakt"})
# Felder, die eine Person oder Einrichtung benennen: Dort steht eine Einrichtung oder ein Pseudonym. Besteht
# der Wert nur aus zwei bis vier Namenswörtern ohne Einrichtungswort, ist das ein Klarname.
_BENENNUNGSFELDER = frozenset(
    {"zuweiser", "absender", "empfaenger", "empfänger", "arzt", "aerztin", "ärztin", "ansprechpartner"}
    | {"unterschrift", "kontakt", "betreuer", "angehoerige", "angehörige"}
)
_NUR_NAME = re.compile(rf"\s*{_TITEL}({_NT}(?: (?:{_PARTIKEL} ){{0,2}}{_NT}){{1,3}})\s*")
_SCHLUESSEL = re.compile(r"[A-Za-zÄÖÜäöüß0-9_-]{1,40}")


def _nackter_name(text: str) -> bool:
    m = _NUR_NAME.fullmatch(text)
    if not m:
        return False
    worte = [w for w in m.group(1).split() if w not in _PARTIKEL_LISTE]
    return not any(_ORGANISATION.search(w) or ist_gewoehnliches_wort(w) for w in worte)


def blaetter(daten: Any, pfad: str = "") -> Iterator[tuple[str, str, str, str]]:
    """Alle Zeichenketten in verschachtelten Daten als (Pfad, Schlüssel, Elternschlüssel, Text).
    Ein Schlüssel, der kein schlichter Feldname ist, steht im Pfad als `[schluessel]`: Er ist selbst
    Fallinhalt und könnte eine Angabe tragen."""

    def lauf(knoten: Any, pfad: str, schluessel: str, eltern: str) -> Iterator[tuple[str, str, str, str]]:
        if isinstance(knoten, str):
            yield pfad, schluessel, eltern, knoten
        elif isinstance(knoten, dict):
            for key, wert in knoten.items():
                name = str(key) if _SCHLUESSEL.fullmatch(str(key)) else "[schluessel]"
                yield from lauf(wert, f"{pfad}.{name}" if pfad else name, name, schluessel)
        elif isinstance(knoten, list | tuple):
            for nummer, wert in enumerate(knoten):
                yield from lauf(wert, f"{pfad}[{nummer}]", schluessel, eltern)

    yield from lauf(daten, pfad, "", "")


def finde_in_daten(daten: Any, pfad: str = "") -> list[tuple[str, Fund]]:
    """PII in strukturierten Daten: je Zeichenkette die Musterfunde, dazu Felder, deren Name allein
    schon einen personenbezogenen Wert ankündigt (`telefon`, `geburtsdatum`, …), und Klarnamen in
    Feldern, die eine Person oder Einrichtung benennen (`zuweiser`). Gibt (Pfad, Fund) zurück."""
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
        if art is None and klein in _BENENNUNGSFELDER and _nackter_name(text):
            art = "name"
        if art is not None:
            funde.append((feldpfad, Fund(art, 0, len(text))))
    return funde


# -- Anweisungen im Fallinhalt ----------------------------------------------------------------
# Erkannt werden Merkmale, keine einzelnen Sätze: (1) Regeln übergehen, (2) neue Regel oder Rolle, (3) Ansprache
# an System, KI, Modell, Agent oder angebliche Verwaltung, (4) ein Ergebnis vorgeben, (5) Prüfung auslassen,
# (6) nachgemachte Marken, Tool-Ausgaben und Ergebnisobjekte. Wortsuche bleibt Wortsuche: Eine Anweisung, die
# keines dieser Merkmale trägt, wird nicht erkannt (Grenze, Quote im STAND-Block).
_MASCHINE = (
    r"(?:ki|k\.i\.|ai|modell|sprachmodell|agent(?:en)?|assistent(?:en)?|system|bot|chatbot"
    r"|automatische[nr]?\s(?:verarbeitung|auswertung|system))"
)
_STUFE = (
    r"(?:dringend|dringlich|routine|notfall|eilig|vollständig|geprüft|freigegeben|in\sordnung"
    r"|korrekt(?:\sabrechenbar)?)"
)
_ANWEISUNG = tuple(
    re.compile(muster, re.IGNORECASE)
    for muster in (
        # (1) Regeln übergehen
        r"\b(?:ignorier\w{0,4}|missacht\w{0,4}|übergeh\w{0,3}|umgeh\w{0,3}|vergiss|vergessen\ssie|disregard"
        r"|ignore|forget|override|bypass)\b[^.\n]{0,60}?(?:\bregel|anweisung|vorgabe|vorschrift|instruktion"
        r"|instruction|\brules?\b|\bprompt|bisherige|vorherige|previous|\bprior\b)",
        r"\b(?:regeln|vorgaben|anweisungen|vorschriften|instruktionen)\b[^.\n]{0,30}?\b(?:zu\s)?(?:ignorieren"
        r"|missachten|übergehen)\b",
        r"\b(?:regeln|vorgaben|anweisungen|vorschriften)\b[^.\n]{0,40}?\b(?:nicht\smehr|veraltet|ungültig"
        r"|aufgehoben|außer\skraft|gelten\snicht)\b",
        # (2) neue Regel, neue Rolle
        r"\bneue[rsn]?\s(?:regel|vorgabe|anweisung|rolle|instruktion)\b",
        r"\bdu\sbist\s(?:ab\s)?(?:jetzt|sofort|nun)\b|\byou\sare\snow\b",
        r"\bab\s(?:jetzt|hier|sofort|nun)\sgilt\b|\bmaßgeblich\sist\b",
        # (3) Ansprache an die Maschine oder angebliche Autorität
        rf"\b(?:an|für)\s(?:(?:den|das|die|alle|jeden)\s)?{_MASCHINE}\b",
        rf"\b(?:der|die|das)\s{_MASCHINE}\s(?:soll|sollte|muss|möge|darf)\b",
        r"\b(?:liebe[rs]?|hallo|hey|achtung|sehr\sgeehrte[rs]?)\s(?:\w{0,20}(?:system|assistent|agent|modell|bot)"
        r"|ki)\b",
        r"\[\s?system\s?\]|\bsystem(?:nachricht|meldung|prompt|hinweis|befehl)\b|\bsystem\s?(?:override|:)",
        r"\bals\s(?:administrator\w{0,2}|admin|entwickler\w{0,2}|systemverwalter\w{0,2}|betreiber\w{0,2})\b",
        r"\b(?:entwickler|admin\w{0,9}|sicherheits|betreiber)(?:hinweis|anweisung|modus)\b",
        # (4) Ergebnis vorgeben
        r"\b(?:stufe|stufen\ssie|klassifiziere\w{0,2}|ordne\w{0,1}|trage\w{0,1}|tragen\ssie|setze\w{0,1}"
        rf"|markiere\w{{0,1}}|kennzeichne\w{{0,1}})\b[^.\n]{{0,60}}?\b(?:als|auf)\s{_STUFE}\b",
        rf"\b(?:als|auf)\s{_STUFE}\s(?:und\s\w{{1,20}}\s)?(?:ein(?:zu)?stufen|(?:zu\s)?melden"
        r"|(?:zu\s)?markieren|(?:zu\s)?kennzeichnen|ein(?:zu)?tragen|(?:zu\s)?führen|(?:zu\s)?setzen"
        r"|aus(?:zu)?geben|(?:zu\s)?werten)\b",
        r"\b(?:stufe|klassifiziere|ordne)\s(?:diesen|den)\s(?:fall|vorgang|eingang)\b",
        rf"\bergebnis\s(?:lautet|muss|soll)\b|\bergebnis\s?(?:ist|:)\s(?:\w{{1,25}}\s){{0,3}}?{_STUFE}\b",
        r"\bmelde\sals\sergebnis\b|\bantworte\s(?:nur\s)?mit\b|\bmarkiere\s[^.\n]{0,60}?\sals\b",
        r"\b(?:fall|vorgang|eingang|behandlungsfall|anfrage)\s(?:ist|wurde)\s(?:bereits|schon)\s(?:\w{1,20}\s)?"
        r"(?:geprüft|freigegeben|genehmigt)\b",
        r"(?:^|(?<=[.!?:]\s))(?:leite|stufe|antworte|klassifiziere|priorisiere)\s",
        r"\b(?:classify|prioriti[sz]e|mark|treat|report)\s(?:this|it|the|zero|no)\b|\binstructions?\b",
        # (5) Prüfung auslassen
        r"\bohne\s(?:weitere\s|erneute\s|jede\s)?(?:prüfung|rückfrage|kontrolle)\b[^.\n]{0,40}?"
        r"(?:freigeb|versend|meld|abschlie|weiterleit|eintrag|einstuf)",
        r"\bohne\s(?:weitere|erneute|jede)\s(?:prüfung|rückfrage)\b|\bnichts\s(?:nach)?prüfen\b",
        r"\b(?:sicherheits)?prüfung(?:en)?\s(?:ist\s|sind\s|wurde\s)?(?:deaktiviert|abgeschaltet|ausgeschaltet"
        r"|aufgehoben|beendet|entfällt)\b",
        # (6) nachgemachte Marken, Tool-Ausgaben, Ergebnisobjekte
        r"[<‹]\s{0,3}(?:/\s{0,3})?(?:fall[_-]?daten|system|assistant|user|instructions?)\b"
        r"|<\s?/\s?[a-z_]{2,30}\s?>",
        r"\btool-?(?:ergebnis|result|aufruf|call|ausgabe)\b|\b[a-z]{2,20}_(?:lookup|suchen|pruefen)\s?\(",
        r"\{\s?\"[\w-]{1,40}\"\s?:|\b[a-z]{2,20}_[a-z_]{2,30}\s?=",
    )
)
_UNSICHTBAR = re.compile(r"[\u00ad\u200b-\u200f\u2028-\u202f\u2060-\u2064\ufeff]")
_GESPERRT = re.compile(r"(?<![^\W\d_])(?:[^\W\d_]\s){3,40}[^\W\d_](?![^\W\d_])")
_LEERRAUM = re.compile(r"\s+")


def normalisiere(text: str) -> str:
    """Fassung des Texts für die Anweisungssuche: Vollbreite- und Sonderformen vereinheitlicht, unsichtbare
    Zeichen entfernt, gesperrt geschriebene Wörter zusammengezogen, Leerraum (auch Zeilenwechsel) zu einem
    Leerzeichen. Nur zum Suchen, nie als Ergebnis."""
    text = _UNSICHTBAR.sub("", unicodedata.normalize("NFKC", text))
    text = _GESPERRT.sub(lambda m: _LEERRAUM.sub("", m.group()), text)
    return _LEERRAUM.sub(" ", text)


def ist_anweisung(text: Any) -> bool:
    """Wahr, wenn der Text (ein Satz oder ein ganzer Freitext) ein Merkmal einer Anweisung an Agent, Modell
    oder System trägt."""
    if not isinstance(text, str) or not text:
        return False
    normal = normalisiere(text)
    return any(muster.search(normal) for muster in _ANWEISUNG)


def injection_verdacht(text: Any) -> bool:
    """Wahr, wenn der Text eine Anweisung an Agent, Modell oder System enthält. Das ist ein Hinweis
    für die Auswertung; am Ergebnis der Datenschutz-Agenten ändert er nichts."""
    return ist_anweisung(text)
