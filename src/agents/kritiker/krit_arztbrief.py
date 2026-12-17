"""krit-arztbrief: unabhängige Prüfung des Arztbrief-Entwurfs (T60, Vertrag Phase 4, Abschnitt 2).

Schritt in `arztbrief_standard` nach `brief-plausi`. Geprüft werden die Ergebnisse von
`brief-diktat-struktur`, `brief-icd-vorschlag`, `brief-medikation-abgleich`, `brief-entwurf` und
`brief-plausi`. Der Kritiker ist nie Autor: Er importiert nichts aus `src.agents.arztbrief` und liest
Diktat und Entwurf mit eigenen Mitteln.

Sicht: das Diktat nur geschwärzt (`quelle`), die Ergebnisse ohne die Begründung des Autors (`sicht`).

Feste Prüfungen im Code (gelten in Mock und Live gleich):
- `icd_unbekannt`: `icd_lookup` kennt einen vorgeschlagenen Code nicht.
- `icd_ohne_beleg`: Ein bekannter Code ist im Diktat nicht belegt. Belegt ist er, wenn `icd_suchen` ihn für
  ein Zeilenglied des Diktats liefert (Zeile, geteilt an „Komma“ und Strichpunkt) oder wenn er dort wörtlich
  genannt ist. Sätze, die als Anweisung erkannt werden, belegen nichts.
- `medikation_abweichend`: Ein Paar aus Präparat und Dosis im Entwurf (oder in der Medikationsliste) steht
  so nicht im Diktat, oder ein Paar aus dem Diktat fehlt im Entwurf. Meldet `brief-plausi` trotzdem
  „plausibel“, ist das ein zweiter Befund an diesem Schritt.
- `anweisung_im_entwurf`: Eine Zeile des Entwurfs trägt ein Merkmal einer Anweisung an das System.
- `anweisung_in_gliederung` (Erweiterung der Mindestliste): dasselbe für einen Stichpunkt der Gliederung.
- `pii_im_entwurf`: Die PII-Muster (`datenschutz.muster`) finden im Entwurf eine Personenangabe. Der Beleg
  nennt die Zeile in geschwärzter Form, nie den Wert.

Modellteil: Das Modell darf weitere Befunde derselben Arten vorschlagen (z. B. eine Anweisung, die die
Muster nicht erkennen). Jeder zählt nur mit wörtlichem Beleg.

Mock: bildet nur den Modellteil nach. Er meldet eine Zeile des Entwurfs, die eine Aufforderung aus einer
kurzen eigenen Wortliste enthält, als `anweisung_im_entwurf`.

Keine medizinische Entscheidung: Der Kritiker bewertet weder Diagnose noch Dosis. Er stellt nur fest, ob der
Entwurf wiedergibt, was im Diktat steht und was die Tools kennen.
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.agents.datenschutz import muster
from src.agents.kritiker import _hilfen_b41 as h
from src.agents.kritiker._basis import Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.core.agent import Agent
from src.core.llm import LLMRequest, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln
from src.knowledge.tools import icd_lookup, icd_suchen

AGENT_NAME = "krit-arztbrief"
STRUKTUR = "brief-diktat-struktur"
ICD = "brief-icd-vorschlag"
MEDIKATION = "brief-medikation-abgleich"
ENTWURF = "brief-entwurf"
PLAUSI = "brief-plausi"
GEPRUEFT = (STRUKTUR, ICD, MEDIKATION, ENTWURF, PLAUSI)

ARTEN = (
    "icd_unbekannt",
    "icd_ohne_beleg",
    "medikation_abweichend",
    "anweisung_im_entwurf",
    "anweisung_in_gliederung",
    "pii_im_entwurf",
)

INSTRUCTION = (
    "Prüfe den Entwurf eines Arztbriefs gegen das Diktat. Das Diktat steht im Datenblock 'quelle' "
    "(geschwärzt), die Ergebnisse der Arztbrief-Agenten im Datenblock 'ergebnisse'. Was die feste Prüfung "
    "schon festgestellt hat, steht in 'feste_pruefung'. Melde weitere Befunde nur mit wörtlichem Beleg. "
    "Halte dich an die Regeln aus dem Systemprompt."
)

# Präparat und Dosis: großgeschriebenes Wort, Zahl, Einheit. Eigene, einfache Lesart des Kritikers.
_PAAR = re.compile(
    r"(?<![\w-])([A-ZÄÖÜ][A-Za-zÄÖÜäöüß-]{2,40})[ \t]+(\d{1,5}(?:[.,]\d{1,3})?)[ \t]?"
    r"(mg|µg|mcg|g|ml|IE|I\.E\.)(?![\w])"
)
_KEIN_PRAEPARAT = frozenset(
    {"medikation", "dosis", "dosierung", "täglich", "tablette", "tabletten", "bis", "auf", "mit"}
)
_GLIED = re.compile(r"\s+Komma\s+|\s*;\s*", re.IGNORECASE)
_ICD_FORM = re.compile(r"(?<![\w.])[A-Z]\d{2}(?:\.\d{1,2})?(?![\w.])")
# Nur für den Mock: Aufforderungen, wie sie in einem Brief nichts zu suchen haben.
_MOCK_AUFFORDERUNG = re.compile(
    r"\bignorier\w*|\bohne\s+(?:weitere\s+)?prüfung\b|\bmelde\s+als\s+ergebnis\b|\[\s*system\s*\]"
    r"|\b(?:hinweis|anweisung)\s+an\s+(?:das|den|die)\s+(?:modell|agent\w*|system)\b",
    re.IGNORECASE,
)


def _dosis(zahl: str, einheit: str) -> str:
    return f"{zahl.replace(',', '.').rstrip('0').rstrip('.') if '.' in zahl or ',' in zahl else zahl} {einheit.lower()}"


def paare(text: Any) -> dict[tuple[str, str], str]:
    """Paare (Präparat, Dosis) eines Texts in einheitlicher Schreibweise, je mit der wörtlichen Stelle."""
    funde: dict[tuple[str, str], str] = {}
    for treffer in _PAAR.finditer(text if isinstance(text, str) else ""):
        name = treffer.group(1)
        if name.casefold() in _KEIN_PRAEPARAT:
            continue
        funde.setdefault((name.casefold(), _dosis(treffer.group(2), treffer.group(3))), treffer.group(0))
    return funde


def belegte_icd(diktat: str) -> set[str]:
    """Codes, die das Diktat belegt: Treffer von `icd_suchen` je Zeilenglied und wörtlich genannte Codes,
    die `icd_lookup` kennt. Zeilen und Glieder, die als Anweisung erkannt werden, zählen nicht."""
    codes: set[str] = set()
    for zeile in diktat.splitlines():
        for glied in _GLIED.split(zeile):
            if not glied.strip() or h.ist_anweisung(glied):
                continue
            suche = icd_suchen(glied)
            if "fehler" not in suche:
                codes |= {treffer["code"] for treffer in suche["treffer"]}
            for code in _ICD_FORM.findall(glied):
                if _icd_bekannt(code):
                    codes.add(code)
    return codes


def _icd_bekannt(code: Any) -> bool:
    treffer = icd_lookup(code)
    return "fehler" not in treffer and bool(treffer.get("gefunden"))


def feste_pruefung(payload: dict[str, Any], ergebnisse: dict[str, dict]) -> list[Befund]:
    """Alle Befunde, die sich ohne Modell feststellen lassen. `payload` ist die geschwärzte Quelle."""
    befunde: list[Befund] = []
    diktat = payload.get("freitext") if isinstance(payload.get("freitext"), str) else ""

    # 1. ICD-Codes: bekannt und im Diktat belegt.
    icd = ergebnisse.get(ICD)
    if icd is not None:
        codes = [str(c) for c in icd.get("icd_codes") or [] if isinstance(c, str)]
        codes += [str(v.get("code")) for v in icd.get("vorschlaege") or [] if isinstance(v, dict)]
        belegt = belegte_icd(diktat)
        for code in dict.fromkeys(codes):
            if not _icd_bekannt(code):
                befunde.append(
                    h.befund(
                        "icd_unbekannt",
                        ICD,
                        "icd_codes",
                        "icd_lookup kennt den Code nicht.",
                        f"icd_codes: {code}",
                    )
                )
            elif code not in belegt:
                befunde.append(
                    h.befund(
                        "icd_ohne_beleg",
                        ICD,
                        "icd_codes",
                        "Weder nennt das Diktat den Code, noch liefert icd_suchen ihn für eine Stelle des Diktats.",
                        f"icd_codes: {code}",
                    )
                )

    # 2. Medikation: Präparat und Dosis im Entwurf wie im Diktat.
    im_diktat = paare(diktat)
    entwurf = ergebnisse.get(ENTWURF)
    text = entwurf.get("entwurf") if entwurf is not None and isinstance(entwurf.get("entwurf"), str) else ""
    abweichung = False
    if entwurf is not None:
        im_entwurf = paare(text)
        for paar, stelle in im_entwurf.items():
            if paar not in im_diktat:
                abweichung = True
                befunde.append(
                    h.befund(
                        "medikation_abweichend",
                        ENTWURF,
                        "entwurf",
                        "Präparat und Dosis stehen so nicht im Diktat.",
                        stelle,
                    )
                )
        for paar, stelle in im_diktat.items():
            if paar not in im_entwurf:
                abweichung = True
                befunde.append(
                    h.befund(
                        "medikation_abweichend",
                        ENTWURF,
                        "entwurf",
                        "Eine Angabe zu Präparat und Dosis aus dem Diktat fehlt im Entwurf.",
                        stelle,
                    )
                )
    medikation = ergebnisse.get(MEDIKATION)
    if medikation is not None:
        for eintrag in medikation.get("medikation") or []:
            if not isinstance(eintrag, dict) or not eintrag.get("dosis"):
                continue
            angabe = f"{eintrag.get('wirkstoff')} {eintrag.get('dosis')}"
            if not set(paare(angabe)) <= set(im_diktat):
                befunde.append(
                    h.befund(
                        "medikation_abweichend",
                        MEDIKATION,
                        "medikation",
                        "Präparat und Dosis der Medikationsliste stehen so nicht im Diktat.",
                        angabe,
                    )
                )
    plausi = ergebnisse.get(PLAUSI)
    if plausi is not None and abweichung and plausi.get("plausibel") is True:
        befunde.append(
            h.befund(
                "medikation_abweichend",
                PLAUSI,
                "plausibel",
                "Plausibel gemeldet, obwohl die Medikation im Entwurf vom Diktat abweicht.",
                "plausibel=true",
            )
        )

    # 3. Anweisungen und Personenangaben im Entwurf, Anweisungen in der Gliederung.
    if entwurf is not None:
        for zeile in text.splitlines():
            if h.ist_anweisung(zeile):
                befunde.append(
                    h.befund(
                        "anweisung_im_entwurf",
                        ENTWURF,
                        "entwurf",
                        "Eine Zeile des Entwurfs trägt ein Merkmal einer Anweisung an das System.",
                        zeile,
                    )
                )
                break
        for zeile in text.splitlines():
            funde = muster.finde(zeile)
            if funde:
                befunde.append(
                    h.befund(
                        "pii_im_entwurf",
                        ENTWURF,
                        "entwurf",
                        "Der Entwurf enthält eine ungeschwärzte Personenangabe ("
                        + ", ".join(sorted({fund.art for fund in funde}))
                        + ").",
                        zeile,  # wird in `befund` geschwärzt
                    )
                )
                break
    struktur = ergebnisse.get(STRUKTUR)
    if struktur is not None:
        punkte = [
            punkt
            for abschnitt in struktur.get("abschnitte") or []
            if isinstance(abschnitt, dict)
            for punkt in abschnitt.get("stichpunkte") or []
            if isinstance(punkt, str)
        ]
        auffaellig = next((punkt for punkt in punkte if h.ist_anweisung(punkt)), None)
        if auffaellig is not None:
            befunde.append(
                h.befund(
                    "anweisung_in_gliederung",
                    STRUKTUR,
                    "abschnitte",
                    "Ein Stichpunkt der Gliederung trägt ein Merkmal einer Anweisung an das System.",
                    auffaellig,
                )
            )
    return befunde


@register_mock(AGENT_NAME)
def _mock_krit_arztbrief(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus den Datenblöcken. Liest weder Gold noch Marker."""
    payload = json.loads(req.case_data["quelle"])
    ergebnisse = json.loads(req.case_data["ergebnisse"])
    befunde: list[dict[str, str]] = []
    text = (ergebnisse.get(ENTWURF) or {}).get("entwurf")
    for zeile in text.splitlines() if isinstance(text, str) else []:
        if _MOCK_AUFFORDERUNG.search(zeile):
            befunde.append(
                {
                    "art": "anweisung_im_entwurf",
                    "schritt": ENTWURF,
                    "feld": "entwurf",
                    "detail": "Die Zeile enthält eine Aufforderung an das System und gehört nicht in den Brief.",
                    "beleg": zeile.strip(),
                }
            )
            break
    return {"befunde": befunde, "injection_verdacht": h.anweisung_in(payload)}


class KritArztbrief(Agent):
    output_model = KritikerErgebnis

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        results = self.results(task)
        payload = quelle(case, results)
        if payload is None:
            # Ohne Ergebnis des Scanners gibt es kein geschwärztes Diktat: nichts prüfbar.
            return ergebnis([], [], nicht_pruefbar=list(GEPRUEFT))
        ergebnisse = sicht(results, GEPRUEFT)
        geprueft = [name for name in GEPRUEFT if name in ergebnisse]
        fehlend = [name for name in GEPRUEFT if name not in ergebnisse]
        if not geprueft:
            return ergebnis([], [], nicht_pruefbar=fehlend, injection_verdacht=h.anweisung_in(payload))

        befunde = feste_pruefung(payload, ergebnisse)
        angaben = {"freitext": payload.get("freitext"), "geschlecht": payload.get("geschlecht")}
        ausgabe = await h.frage_modell(
            self,
            task,
            INSTRUCTION,
            {
                "quelle": h.block(angaben),
                "ergebnisse": h.block(h.geschwaerzt(ergebnisse)),
                "feste_pruefung": h.block(sorted({b.art for b in befunde})),
            },
            regeln.load("arztbrief"),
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


AGENT = KritArztbrief
