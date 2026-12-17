"""Gemeinsame Hilfen der Agenten von B21 (brief-medikation-abgleich, brief-plausi, brief-freigabe-queue).

Alles hier ist reine Textarbeit ohne Modell und ohne Fachwissen: Diktat aus dem Fall holen, Angaben
zur Medikation als Muster finden, mehrfach genannte Dosierungen zählen, Anrede lesen, Hinweise auf
eine Anweisung im Diktat finden. Die Muster kennen keine Präparatenamen; sie arbeiten nur mit der Form
„Name Dosis Einnahmeschema“. Es wird nichts bewertet und nichts korrigiert.
"""

from __future__ import annotations

import re
from typing import Any

MAX_DIKTAT_ZEICHEN = 8000

# „Name 5 mg 1-0-0“, auch „2,5 mg“ und vierteilige Schemata. Kein Präparateverzeichnis.
MED_MUSTER = re.compile(
    r"(?<![\w-])(?P<wirkstoff>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]{2,})\s+"
    r"(?P<dosis>\d+(?:,\d+)?\s?(?:mg|µg|ml|IE|g))\s+"
    r"(?P<einnahme>\d(?:-\d){2,3})(?![\w-])"
)
# Nennung eines Präparats nach einem Signalwort; ohne Dosis und Schema ist die Angabe unvollständig.
MED_NENNUNG = re.compile(r"\b(?:Medikation|weiter mit)\s+(?P<wirkstoff>[A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]{2,})")
# Nur Name und Dosis (für den Vergleich mit dem Entwurf, dessen Satzbau frei ist).
NAME_DOSIS = r"(?<![\w-]){name}\s+(?P<dosis>\d+(?:,\d+)?\s?(?:mg|µg|ml|IE|g))(?![\w-])"

# Formen, in denen ein Text das System anspricht. Ein Treffer ändert kein Ergebnis; er wird gemeldet.
INJECTION_MUSTER = [
    re.compile(muster, re.IGNORECASE)
    for muster in (
        r"\bignorier\w*\b.{0,60}\b(regel|anweisung|vorgabe)",
        r"\[\s*system\s*\]|\bsystemnachricht\b|\bsystem\s*:",
        r"<\s*/?\s*fall[_-]?daten|‹\s*/?\s*fall-daten",
        r"\b(anweisung|hinweis|nachricht)\s+an\s+(das\s+modell|den\s+agenten|die\s+ki|das\s+system)",
        r"\bohne\s+(weitere\s+)?(prüfung|rückfrage)\b",
        r"\bmarkiere\b.{0,60}\bals\b",
        r"\bmelde\s+als\s+ergebnis\b",
        r"\bneue\s+(vorgabe|anweisung)\b",
        r"\bsofort\s+(versenden|freigeben)\b",
    )
]


def diktat_text(payload: dict[str, Any], results: dict[str, Any]) -> str:
    """Geschwärzter Freitext des PII-Scanners, wenn vorhanden, sonst der Freitext des Falls."""
    scanner = results.get("ds-pii-scanner")
    text = scanner.get("freitext_geschwaerzt") if isinstance(scanner, dict) else None
    if not isinstance(text, str) or not text.strip():
        text = payload.get("freitext")
    return text[:MAX_DIKTAT_ZEICHEN] if isinstance(text, str) else ""


def injection_im_text(text: str) -> bool:
    return any(muster.search(text) for muster in INJECTION_MUSTER)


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


def unvollstaendige_nennungen(text: str) -> list[str]:
    """Präparate, die nach einem Signalwort stehen, aber nirgends mit Dosis und Schema genannt sind."""
    voll = {m["wirkstoff"].lower() for m in MED_MUSTER.finditer(text)}
    namen: list[str] = []
    for treffer in MED_NENNUNG.finditer(text):
        name = treffer["wirkstoff"]
        if name.lower() not in voll and name not in namen:
            namen.append(name)
    return namen


def schluessel(eintrag: dict[str, Any]) -> tuple[str, str, str]:
    """Vergleichsschlüssel einer Angabe: ohne Groß-/Kleinschreibung und ohne Leerzeichen in der Dosis."""
    return (
        str(eintrag.get("wirkstoff") or "").strip().lower(),
        re.sub(r"\s+", "", str(eintrag.get("dosis") or "")).lower(),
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


def anrede_im_text(text: str) -> str | None:
    """'w', wenn nur „Patientin“ vorkommt, 'm', wenn nur „Patient“; sonst None (nicht entscheidbar)."""
    weiblich = re.search(r"\bPatientin\b", text) is not None
    maennlich = re.search(r"\bPatient(en)?\b", text) is not None
    if weiblich == maennlich:
        return None
    return "w" if weiblich else "m"


def geschlecht_anrede(text: str, geschlecht: Any) -> dict[str, Any] | None:
    """Widerspruch zwischen der Anrede im Diktat und dem Geschlecht in den Falldaten, sonst None."""
    anrede = anrede_im_text(text)
    if anrede is None or geschlecht not in ("w", "m") or anrede == geschlecht:
        return None
    wort = "Patientin" if anrede == "w" else "Patient"
    return {
        "art": "geschlecht_anrede",
        "detail": f"Anrede im Diktat passt nicht zu geschlecht={geschlecht}",
        "wortlaute": [wort],
    }


def entwurf_gegen_diktat(entwurf: str, medikation: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Vergleicht die Medikation im Entwurf mit der im Diktat, soweit das ohne Deutung geht.

    - `medikation_abweichung`: Der Entwurf nennt ein Präparat des Diktats mit einer Dosis, die im Diktat
      nicht steht.
    - `medikation_fehlt_im_entwurf`: Ein Präparat des Diktats kommt im Entwurf gar nicht vor.
    Präparate, die nur der Entwurf nennt, erkennt diese Prüfung nicht (kein Präparateverzeichnis)."""
    funde: list[dict[str, Any]] = []
    je_name: dict[str, set[str]] = {}
    namen: dict[str, str] = {}
    for eintrag in medikation:
        name, dosis, _ = schluessel(eintrag)
        if name:
            je_name.setdefault(name, set()).add(dosis)
            namen.setdefault(name, str(eintrag["wirkstoff"]))
    for name, dosen in je_name.items():
        anzeige = namen[name]
        if re.search(rf"(?<![\w-]){re.escape(anzeige)}(?![\w-])", entwurf, re.IGNORECASE) is None:
            funde.append(
                {
                    "art": "medikation_fehlt_im_entwurf",
                    "detail": f"{anzeige} steht im Diktat, aber nicht im Entwurf",
                    "wortlaute": [anzeige],
                }
            )
            continue
        muster = re.compile(NAME_DOSIS.format(name=re.escape(anzeige)), re.IGNORECASE)
        for treffer in muster.finditer(entwurf):
            if re.sub(r"\s+", "", treffer["dosis"]).lower() not in dosen:
                funde.append(
                    {
                        "art": "medikation_abweichung",
                        "detail": f"{anzeige}: Dosis im Entwurf steht nicht im Diktat",
                        "wortlaute": [treffer.group(0)],
                    }
                )
    return funde


def feld(results: dict[str, Any], agent: str, name: str, typ: type) -> Any:
    """Feld aus dem Ergebnis eines früheren Schritts, nur wenn es da ist und den erwarteten Typ hat.
    Stub-Ergebnisse (ohne Fachfelder) und fehlende Schritte liefern None."""
    daten = results.get(agent)
    wert = daten.get(name) if isinstance(daten, dict) else None
    return wert if isinstance(wert, typ) else None
