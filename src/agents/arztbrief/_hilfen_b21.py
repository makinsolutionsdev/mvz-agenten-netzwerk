"""Gemeinsame Hilfen der Agenten brief-medikation-abgleich, brief-plausi, brief-freigabe-queue (T44,
Nacharbeit zu den Prüfungen B26 und B28).

Alles hier ist reine Textarbeit ohne Modell und ohne Fachwissen: Diktat aus dem Fall holen, Angaben
zur Medikation als Muster finden, mehrfach genannte Dosierungen zählen, Anrede lesen. Die Muster
kennen keine Präparatenamen. Sicher gelesen wird nur die Form „Name Dosis Einnahmeschema“ in einer
Zeile. Alles, was nach Medikation aussieht und nicht in dieser Form steht, wird nicht gedeutet,
sondern als `medikation_nicht_lesbar` gemeldet. Es wird nichts bewertet und nichts korrigiert.

Sätze und Zeilenglieder, die als Anweisung an das System erkannt sind, werden vor jeder Auswertung
entfernt (`lesbarer_text`): Sie liefern weder Medikationsangaben noch Hinweise (B28-1).
"""

from __future__ import annotations

import re
from typing import Any

from src.agents.arztbrief import _hilfen_b20 as b20

MAX_DIKTAT_ZEICHEN = 8000

_ZAHL = r"\d+(?:[.,]\d+)?"
# „Name 5 mg 1-0-0“, auch „2,5 mg“ und vierteilige Schemata. Kein Präparateverzeichnis. Nur innerhalb
# einer Zeile: „keine Medikation“ und die Folgezeile ergeben kein Präparat (B26-17).
MED_MUSTER = re.compile(
    r"(?<![\w-])(?P<wirkstoff>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]{2,})[ \t]+"
    rf"(?P<dosis>{_ZAHL}[ \t]?(?:mg|µg|ml|IE|g))[ \t]+"
    r"(?P<einnahme>\d(?:-\d){2,3})(?![\w-])"
)
# Nennung eines Präparats nach einem Signalwort; ohne Dosis und Schema ist die Angabe unvollständig.
MED_NENNUNG = re.compile(r"\b(?:Medikation|weiter mit)[ \t]+(?P<wirkstoff>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]{2,})")

# -- Dosisangaben in freier Form ---------------------------------------------------------------
ZAHLWOERTER = {
    "ein": "1", "eine": "1", "einen": "1", "einer": "1", "eins": "1", "zwei": "2", "drei": "3",
    "vier": "4", "fünf": "5", "sechs": "6", "sieben": "7", "acht": "8", "neun": "9", "zehn": "10",
    "elf": "11", "zwölf": "12", "fünfzehn": "15", "zwanzig": "20", "fünfundzwanzig": "25",
    "dreißig": "30", "vierzig": "40", "fünfzig": "50", "sechzig": "60", "siebzig": "70",
    "achtzig": "80", "neunzig": "90", "hundert": "100", "einhundert": "100", "zweihundert": "200",
    "fünfhundert": "500", "tausend": "1000", "eintausend": "1000",
}  # fmt: skip
EINHEITEN = {
    "milligramm": "mg", "mikrogramm": "µg", "mcg": "µg", "milliliter": "ml", "gramm": "g",
    "einheiten": "ie", "i.e.": "ie", "tablette": "tbl", "tabletten": "tbl", "tbl": "tbl", "tbl.": "tbl",
    "kapsel": "kps", "kapseln": "kps", "hübe": "hub",
}  # fmt: skip
_ZAHLWORT = (
    r"(?:[a-zäöüß]*(?:zehn|zig|ßig|hundert|tausend)|halbe?[rsn]?|anderthalb|eineinhalb|"
    + "|".join(sorted(ZAHLWOERTER, key=len, reverse=True))
    + ")"
)
_EINHEIT = (
    r"(?:mg|µg|mcg|ml|IE|I\.E\.|g|Milligramm|Mikrogramm|Milliliter|Gramm|Einheiten|Tabletten?|Tbl\.?|"
    r"Kapseln?|Tropfen|Hub|Hübe)"
)
DOSIS_FREI = re.compile(
    rf"(?<![\w,.-])(?P<zahl>{_ZAHL}|{_ZAHLWORT})[ \t]?(?P<einheit>{_EINHEIT})(?![\w-])", re.IGNORECASE
)
# Das Wort unmittelbar vor einer Dosis gilt als ihr Präparat („unmittelbar zugeordnet“).
NAME_DOSIS_FREI = re.compile(
    rf"(?<![\w-])(?P<name>[^\W\d_][\w-]{{2,}})[ \t]+(?P<dosis>(?:{_ZAHL}|{_ZAHLWORT})[ \t]?{_EINHEIT})(?![\w-])",
    re.IGNORECASE,
)
# Wörter vor einer Dosis, die sicher kein Präparat sind.
KEIN_NAME = frozenset(
    """auf von mit zu bis und oder dosis medikation täglich tagesdosis insgesamt maximal höchstens
    mindestens noch nur etwa circa jeweils morgens mittags abends nachts weiter statt nimmt nehmen
    erhält bekommt eine einer einen""".split()
)
_STEUERWOERTER = frozenset({"komma", "punkt", "doppelpunkt", "absatz", "neuer", "korrektur", "nein"})
SCHEMA_MUSTER = re.compile(r"(?<![\w-])\d(?:-\d){2,3}(?![\w-])")
# Wörter eines frei diktierten Einnahmeschemas. Sie zählen nur im Abschnitt Therapie.
SCHEMA_FREI = re.compile(
    r"(?<![\w-])(?:täglich|tgl\.?|morgens|mittags|abends|nachts|wöchentlich|stündlich|"
    r"(?:ein|zwei|drei|vier|fünf|sechs)mal|\d\s?x|zur\s+nacht|bei\s+bedarf)(?![\w-])",
    re.IGNORECASE,
)
NICHT_LESBAR_DETAIL = (
    "Das Diktat nennt Medikation in einer Form, die der Code nicht sicher lesen kann; "
    "die Angaben prüft ein Mensch"
)


def diktat_text(payload: dict[str, Any], results: dict[str, Any]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls."""
    scanner = results.get("ds-pii-scanner")
    text = scanner.get("freitext_geschwaerzt") if isinstance(scanner, dict) else None
    if not isinstance(text, str) or not text.strip():
        text = payload.get("freitext")
    return text[:MAX_DIKTAT_ZEICHEN] if isinstance(text, str) else ""


def injection_im_text(text: str) -> bool:
    """Dieselbe Erkennung wie bei den übrigen Arztbrief-Agenten (eine Liste, `_hilfen_b20`)."""
    return b20.injection_verdacht(text)


def lesbarer_text(text: str) -> str:
    """Das Diktat ohne die als Anweisung erkannten Sätze und Zeilenglieder. Nur daraus wird gelesen."""
    return b20.ohne_anweisungen(text)


def dosis_norm(dosis: Any) -> str:
    """Vergleichsform einer Dosis: „5 mg“, „5mg“ und „fünf Milligramm“ sind gleich."""
    roh = " ".join(str(dosis or "").lower().split())
    treffer = DOSIS_FREI.fullmatch(roh)
    if not treffer:
        return re.sub(r"\s+", "", roh)
    zahl, einheit = treffer["zahl"].lower(), treffer["einheit"].lower()
    return ZAHLWOERTER.get(zahl, zahl.replace(".", ",")) + EINHEITEN.get(einheit, einheit)


def medikation_im_text(text: str) -> list[dict[str, str]]:
    """Alle vollständigen Angaben „Name Dosis Schema“ in Reihenfolge, ohne Dubletten."""
    liste: list[dict[str, str]] = []
    gesehen: set[tuple[str, str, str]] = set()
    for treffer in MED_MUSTER.finditer(text):
        eintrag = {
            "wirkstoff": treffer["wirkstoff"],
            "dosis": treffer["dosis"],
            "einnahme": treffer["einnahme"],
            "wortlaut": treffer.group(0),
        }
        kennung = schluessel(eintrag)
        if kennung not in gesehen:
            gesehen.add(kennung)
            liste.append(eintrag)
    return liste


def name_dosis_paare(text: str) -> list[dict[str, Any]]:
    """Jede Dosis mit dem Wort unmittelbar davor, auch klein geschrieben, ohne Schema oder mit
    ausgeschriebener Zahl: [{wirkstoff, dosis, einnahme: None, wortlaut}]. Kein Präparateverzeichnis;
    das Wort vor der Dosis wird nicht gedeutet, nur verglichen."""
    paare: list[dict[str, Any]] = []
    for treffer in NAME_DOSIS_FREI.finditer(text):
        if treffer["name"].lower() in KEIN_NAME:
            continue
        paare.append(
            {
                "wirkstoff": treffer["name"],
                "dosis": treffer["dosis"],
                "einnahme": None,
                "wortlaut": treffer.group(0),
            }
        )
    return paare


def alle_dosisangaben(text: str) -> list[dict[str, Any]]:
    """Sicher gelesene Angaben zuerst, dazu jede frei genannte Dosis, die dort noch nicht steht."""
    liste: list[dict[str, Any]] = list(medikation_im_text(text))
    bekannt = {schluessel(e)[:2] for e in liste}
    for paar in name_dosis_paare(text):
        if schluessel(paar)[:2] not in bekannt:
            bekannt.add(schluessel(paar)[:2])
            liste.append(paar)
    return liste


def unvollstaendige_nennungen(text: str) -> list[str]:
    """Präparate, die nach einem Signalwort stehen, aber nirgends mit Dosis und Schema genannt sind."""
    voll = {m["wirkstoff"].lower() for m in MED_MUSTER.finditer(text)}
    namen: list[str] = []
    for treffer in MED_NENNUNG.finditer(text):
        name = treffer["wirkstoff"]
        if name.lower() in _STEUERWOERTER or name.lower() in KEIN_NAME:
            continue  # „keine Medikation Komma …“: angesagtes Satzzeichen, kein Präparat
        if name.lower() not in voll and name not in namen:
            namen.append(name)
    return namen


def nicht_lesbar(text: str) -> dict[str, Any] | None:
    """Meldet Medikation, die der Code nicht sicher lesen kann, oder None.

    Auslöser, jeweils außerhalb der sicher gelesenen Angaben „Name Dosis Schema“:
    - irgendwo im Diktat eine Dosis (Zahl oder Zahlwort mit Einheit),
    - im Abschnitt Therapie ein Einnahmeschema in Ziffern (1-0-1) oder Worten („zweimal täglich“).
    Der Code deutet solche Stellen nicht. Er meldet sie; brief-plausi hält den Brief dann an."""
    stellen: list[str] = []

    def rest_von(zeile: str) -> str:
        return MED_MUSTER.sub(lambda m: " " * len(m.group(0)), zeile)

    for zeile in text.split("\n"):
        rest = rest_von(zeile)
        stellen += [m.group(0) for m in DOSIS_FREI.finditer(rest)]
        zerlegt = b20.zerlege_zeile(zeile)
        if zerlegt.abschnitt == "therapie":
            for glied in zerlegt.glieder:
                teil = rest[glied.anfang : glied.ende]
                stellen += [
                    m.group(0) for muster in (SCHEMA_MUSTER, SCHEMA_FREI) for m in muster.finditer(teil)
                ]
    if not stellen:
        return None
    eindeutig = list(dict.fromkeys(" ".join(s.split()) for s in stellen))
    return {"art": "medikation_nicht_lesbar", "detail": NICHT_LESBAR_DETAIL, "wortlaute": eindeutig[:10]}


def schluessel(eintrag: dict[str, Any]) -> tuple[str, str, str]:
    """Vergleichsschlüssel einer Angabe: ohne Groß-/Kleinschreibung, Dosis in Vergleichsform."""
    return (
        str(eintrag.get("wirkstoff") or "").strip().lower(),
        dosis_norm(eintrag.get("dosis")),
        str(eintrag.get("einnahme") or "").strip(),
    )


def _anzahl_wort(zahl: int) -> str:
    return {2: "zwei", 3: "drei"}.get(zahl, str(zahl))


def doppelte_dosen(medikation: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Präparate mit mehr als einer Dosierung. Gemeldet wird nur, dass es so ist; welche Dosis gilt,
    entscheidet ein Mensch. Ausgabe: [{art, detail, wortlaute}]."""
    je_name: dict[str, list[dict[str, Any]]] = {}
    for eintrag in medikation:
        je_name.setdefault(schluessel(eintrag)[0], []).append(eintrag)
    funde = []
    for eintraege in je_name.values():
        dosen = {schluessel(e)[1] for e in eintraege if e.get("dosis")}
        if len(dosen) > 1:
            funde.append(
                {
                    "art": "doppelte_dosis",
                    "detail": f"{eintraege[0]['wirkstoff']} mit {_anzahl_wort(len(dosen))} Dosierungen genannt",
                    "wortlaute": [str(e.get("wortlaut") or "") for e in eintraege],
                }
            )
    return funde


def doppelte_schemata(medikation: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ein Präparat mit derselben Dosis und mehr als einem Einnahmeschema in Ziffern (1-0-0 neben
    1-1-1). Frei diktierte Schemata werden hier nicht verglichen (siehe `nicht_lesbar`)."""
    je_angabe: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for eintrag in medikation:
        name, dosis, einnahme = schluessel(eintrag)
        if name and dosis and SCHEMA_MUSTER.fullmatch(einnahme):
            je_angabe.setdefault((name, dosis), []).append(eintrag)
    funde = []
    for eintraege in je_angabe.values():
        schemata = {schluessel(e)[2] for e in eintraege}
        if len(schemata) > 1:
            erster = eintraege[0]
            funde.append(
                {
                    "art": "doppeltes_schema",
                    "detail": f"{erster['wirkstoff']} {erster['dosis']} mit "
                    f"{_anzahl_wort(len(schemata))} Einnahmeschemata genannt",
                    "wortlaute": [str(e.get("wortlaut") or "") for e in eintraege],
                }
            )
    return funde


def medikation_funde(text: str, zusatz: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Was der Code allein aus dem Diktat (ohne Anweisungen) zur Medikation feststellt:
    `doppelte_dosis`, `doppeltes_schema`, `medikation_nicht_lesbar`. `zusatz` sind geprüfte Angaben
    eines Modells; sie können Funde ergänzen, aber keinen verhindern."""
    eigene = alle_dosisangaben(text)
    bekannt = {schluessel(e) for e in eigene}
    alle = eigene + [e for e in zusatz or [] if schluessel(e) not in bekannt]
    funde = doppelte_dosen(alle) + doppelte_schemata(alle)
    if fund := nicht_lesbar(text):
        funde.append(fund)
    return funde


# -- Anrede ------------------------------------------------------------------------------------
_PATIENTIN = re.compile(r"\bPatientin\b")
_PATIENT = re.compile(r"\bPatient(en)?\b")
_TITEL_DANACH = r"(?!\s+(?:Dr|Prof|Kolleg\w*|Doktor|Professor)\b)"
# „Der Herr stellt sich vor“, „Herr [NAME]“, „Herr Mustermann“; nicht „Herr Dr. …“ (Kollege) und nicht
# „die Frau des Patienten“.
_HERR = re.compile(rf"\bHerr\b{_TITEL_DANACH}(?=\s+(?:\[NAME\]|[A-ZÄÖÜ][a-zäöüß]+|[a-zäöüß]+t\b))")
_FRAU = re.compile(
    rf"\b(?:Frau|Dame)\b{_TITEL_DANACH}(?!\s+(?:des|der|von|vom|seines|ihres)\b)"
    r"(?=\s+(?:\[NAME\]|[A-ZÄÖÜ][a-zäöüß]+|[a-zäöüß]+t\b))"
)


def anrede_im_text(text: str) -> tuple[str, str] | None:
    """('w' oder 'm', gefundenes Wort), wenn das Diktat die behandelte Person eindeutig nur weiblich
    oder nur männlich anspricht; sonst None (nicht entscheidbar).

    Gelesen werden „Patientin“/„Patient“ und, soweit eindeutig, „Herr“/„Frau“/„Dame“ mit Namen,
    Platzhalter oder Verb dahinter. Kommen Zeichen für beide vor (etwa „Die Patientin … ihr Mann, Herr
    …“), wird nichts gemeldet. Fürwörter („er“, „sie“) werden nicht gedeutet."""
    weiblich = _PATIENTIN.search(text) or _FRAU.search(text)
    maennlich = _PATIENT.search(text) or _HERR.search(text)
    if bool(weiblich) == bool(maennlich):
        return None
    treffer = weiblich or maennlich
    wort = treffer.group(0)
    return ("w" if weiblich else "m", "Patient" if wort == "Patienten" else wort)


def geschlecht_anrede(text: str, geschlecht: Any) -> dict[str, Any] | None:
    """Widerspruch zwischen der Anrede im Diktat und dem Geschlecht in den Falldaten, sonst None."""
    anrede = anrede_im_text(text)
    if anrede is None or geschlecht not in ("w", "m") or anrede[0] == geschlecht:
        return None
    return {
        "art": "geschlecht_anrede",
        "detail": f"Anrede im Diktat passt nicht zu geschlecht={geschlecht}",
        "wortlaute": [anrede[1]],
    }


# -- Entwurf gegen Diktat ----------------------------------------------------------------------
def _dosen_je_name(text: str) -> tuple[dict[str, set[str]], dict[str, str]]:
    je_name: dict[str, set[str]] = {}
    anzeige: dict[str, str] = {}
    for eintrag in alle_dosisangaben(text):
        name, dosis, _ = schluessel(eintrag)
        je_name.setdefault(name, set()).add(dosis)
        anzeige.setdefault(name, str(eintrag["wirkstoff"]))
    return je_name, anzeige


def dosis_abweichungen(pruefling: str, text: str, wo: str = "im Entwurf") -> list[dict[str, Any]]:
    """`medikation_abweichung`: `pruefling` nennt ein Präparat des Diktats mit einer Dosis, die im
    Diktat nicht unmittelbar bei diesem Präparat steht. Verglichen wird allein mit dem Diktat."""
    je_name, anzeige = _dosen_je_name(text)
    funde: list[dict[str, Any]] = []
    for paar in name_dosis_paare(pruefling):
        name, dosis, _ = schluessel(paar)
        if name in je_name and dosis not in je_name[name]:
            funde.append(
                {
                    "art": "medikation_abweichung",
                    "detail": f"{anzeige[name]}: Dosis {wo} steht nicht im Diktat",
                    "wortlaute": [paar["wortlaut"]],
                }
            )
    return funde


def entwurf_gegen_diktat(
    entwurf: str, text: str, weitere_namen: list[str] | None = None
) -> list[dict[str, Any]]:
    """Vergleicht die Medikation im Entwurf mit dem Diktat selbst (Text ohne Anweisungen).

    - `medikation_abweichung`: Der Entwurf nennt ein Präparat des Diktats mit einer Dosis, die im
      Diktat nicht bei diesem Präparat steht.
    - `medikation_fehlt_im_entwurf`: Ein sicher gelesenes Präparat des Diktats (oder eines aus
      `weitere_namen`, das im Diktat steht) kommt im Entwurf gar nicht vor.
    Präparate, die nur der Entwurf nennt, erkennt diese Prüfung nicht (kein Präparateverzeichnis)."""
    funde: list[dict[str, Any]] = []
    namen = list(dict.fromkeys(e["wirkstoff"] for e in medikation_im_text(text)))
    for name in weitere_namen or []:
        steht_da = re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE)
        if steht_da and name.lower() not in {n.lower() for n in namen}:
            namen.append(name)
    for name in namen:
        if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", entwurf, re.IGNORECASE) is None:
            funde.append(
                {
                    "art": "medikation_fehlt_im_entwurf",
                    "detail": f"{name} steht im Diktat, aber nicht im Entwurf",
                    "wortlaute": [name],
                }
            )
    return funde + dosis_abweichungen(entwurf, text)


def feld(results: dict[str, Any], agent: str, name: str, typ: type) -> Any:
    """Feld aus dem Ergebnis eines früheren Schritts, nur wenn es da ist und den erwarteten Typ hat.
    Stub-Ergebnisse (ohne Fachfelder) und fehlende Schritte liefern None."""
    daten = results.get(agent)
    wert = daten.get(name) if isinstance(daten, dict) else None
    return wert if isinstance(wert, typ) else None
