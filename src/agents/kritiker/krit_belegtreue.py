"""krit-belegtreue: prüft, ob jede Aussage des Arztbrief-Entwurfs im Diktat belegt ist (T61).

Geprüft wird das Ergebnis von `brief-entwurf` gegen das geschwärzte Diktat. Feste Prüfungen im Code:
- `quelle_nicht_im_diktat`: Eine `belege[].quelle` steht nicht wörtlich im Diktat (nur Leerraum wird
  vereinheitlicht).
- `aussage_ohne_beleg`: Ein Satz des Entwurfs hat keinen Eintrag in `belege`, oder er enthält Wörter, die
  in seiner Quelle nicht stehen (erlaubt sind nur Füge- und Berichtswörter).
- `zahl_nicht_im_diktat`: Eine Zahl oder Dosierung des Satzes steht nicht wörtlich in seiner Quelle, oder
  sie steht dort bei einem anderen Wort (eine Dosis gilt nur für die Angabe, bei der sie diktiert wurde).
Der Befund nennt den Satz des Entwurfs in `beleg`.

Als Satz gilt jede Zeile des Entwurfs außer der Kopfzeile und den Abschnittstiteln. Das Modell darf
weitere Befunde vorschlagen (z. B. eine verlorene Verneinung); der Code bestätigt sie nur mit wörtlichem
Beleg. Der Kritiker entscheidet nichts Medizinisches und importiert nichts aus der Gruppe `arztbrief`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.agents.datenschutz import muster
from src.agents.kritiker._b42_hilfen import befund, block, frage_modell, geschwaerzt, uebernehme, verdacht
from src.agents.kritiker._basis import Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.core.agent import Agent
from src.core.llm import LLMRequest, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "krit-belegtreue"
ENTWURF = "brief-entwurf"
ARTEN = ("quelle_nicht_im_diktat", "aussage_ohne_beleg", "zahl_nicht_im_diktat")
MAX_BEFUNDE = 40
# Frühere Längengrenze der Quelle (2 × Aussage + 80 Zeichen). Seit B46-11 nicht mehr angewandt: Es gilt die
# Regel des Vertrags (Quelle innerhalb einer Sinneinheit, `sinneinheiten`). Die Konstanten bleiben nur, weil
# der Prüftest von B46 (`test_b46_nach_kritiker.py`) sie für seine Voraussetzung liest.
MAX_QUELLE_FAKTOR, MAX_QUELLE_ZUSATZ = 2, 80
INSTRUCTION = (
    "Prüfe, ob jede Aussage im Datenblock 'entwurf' durch ihre Quelle aus dem Datenblock 'belege' und durch "
    "das Diktat im Datenblock 'diktat' gedeckt ist. Schlage nur Befunde vor, deren Satz wörtlich im Entwurf steht."
)

_WORT = re.compile(r"[^\W_]+(?:[.,\-/][^\W_]+)*")
_TITEL = re.compile(r"(?:Anamnese|Befund|Diagnose|Therapie|Empfehlung):")
_KOPF = re.compile(r"Arztbrief-Entwurf\b[^\n]{0,100}")
# Satzgrenze im Diktat: Satzzeichen nach einem Wort aus mindestens zwei Kleinbuchstaben oder Ziffern (nicht
# „V. a.“, „Dr.“), dann ein Großbuchstabe; oder das diktierte Wort „Punkt“ (auch „Punkt neuer Absatz“).
_SATZGRENZE = re.compile(r"(?<=[a-zäöüß0-9\]]{2}[.!?])\s+(?=[A-ZÄÖÜ\[])|\s+Punkt(?:\s+neuer\s+Absatz)?\s+")
_VERDACHT = re.compile(r"(?<!\w)V\.\s*a\.|\bverdacht\w*", re.IGNORECASE)
# Wörter, die ein Satz über seine Quelle hinaus enthalten darf: Artikel, Verhältnis- und Bindewörter,
# Hilfsverben, Fürwörter und neutrale Wörter des Berichtens. Keine Verneinung, keine Zahl, kein Wort für
# Verdacht, Diagnose, Behandlung oder Empfehlung.
FUEGEWOERTER: frozenset[str] = frozenset(
    """
    der die das des dem den ein eine einer eines einem einen
    und oder sowie mit bei im in am an auf aus zu zur zum von vom für als
    ist sind war waren wird werden wurde wurden hat haben hatte hatten
    er sie es sich ihr ihre ihm ihn sein seine
    patient patientin
    berichtet beschreibt nennt genannt angegeben diktiert laut diktat
    stellt vor vorgestellt vorstellung liegt besteht zeigt
    """.split()
)
VERNEINUNGEN: frozenset[str] = frozenset(
    "nicht kein keine keinen keiner keinem keines ohne nie niemals weder".split()
)


def glatt(text: Any) -> str:
    return " ".join(text.split()) if isinstance(text, str) else ""


def woerter(text: str) -> list[str]:
    """Wörter und zusammenhängende Angaben („2,5“, „1-0-1“), kleingeschrieben."""
    return [w.lower() for w in _WORT.findall(text)]


def ist_zahl(wort: str) -> bool:
    return any(z.isdigit() for z in wort)


def saetze(entwurf: str) -> list[str]:
    """Die Sätze des Entwurfs: jede Zeile außer der Kopfzeile (erste Zeile) und den Abschnittstiteln."""
    ergebnis_liste: list[str] = []
    zeilen = [glatt(z) for z in entwurf.split("\n")]
    erste = next((i for i, z in enumerate(zeilen) if z), None)
    for nummer, zeile in enumerate(zeilen):
        if not zeile or _TITEL.fullmatch(zeile) or (nummer == erste and _KOPF.fullmatch(zeile)):
            continue
        ergebnis_liste.append(zeile[2:].strip() if zeile.startswith("- ") else zeile)
    return [s for s in ergebnis_liste if s]


def deckung(satz: str, stelle: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """Was der Satz über seine Quelle hinaus sagt: (fremde Wörter, fremde oder falsch zugeordnete Zahlen,
    Verneinungen, die nicht an derselben Stelle stehen, Wörter außerhalb der Reihenfolge der Quelle).

    Reihenfolge (B46-10): Die Wörter des Satzes, die in der Quelle stehen (ohne Fügewörter), kommen in der
    Reihenfolge der Quelle vor. So gilt „links … rechts“ nicht als Beleg für „rechts … links“.

    Eine Verneinung gilt nur mit dem Wort, vor dem sie steht: „keine Schmerzen“ im Satz braucht „keine
    Schmerzen“ in der Quelle (eine Verneinung irgendwo sonst in der Quelle deckt sie nicht). Umgekehrt
    darf ein Wort, das in der Quelle verneint ist, im Satz nicht ohne seine Verneinung stehen."""
    folge_quelle = woerter(stelle)
    in_quelle = set(folge_quelle)
    if _VERDACHT.search(stelle):  # „V. a.“ darf als „Verdacht auf“ ausgeschrieben sein
        in_quelle |= {"verdacht", "v", "a"}
    paare = set(zip(folge_quelle, folge_quelle[1:], strict=False))
    folge_satz = woerter(satz)
    paare_satz = set(zip(folge_satz, folge_satz[1:], strict=False))
    fremd: list[str] = []
    zahlen: list[str] = []
    verneinung: list[str] = []
    davor: str | None = None  # letztes Wort des Satzes, das kein Fügewort ist
    for nummer, wort in enumerate(folge_satz):
        if wort in VERNEINUNGEN:
            danach = folge_satz[nummer + 1] if nummer + 1 < len(folge_satz) else None
            if wort not in in_quelle or (danach is not None and (wort, danach) not in paare):
                verneinung.append(wort)
        if ist_zahl(wort):
            if wort not in in_quelle or (davor is not None and (davor, wort) not in paare):
                zahlen.append(wort)
        elif wort not in in_quelle:
            if wort in FUEGEWOERTER:
                continue
            fremd.append(wort)
        davor = wort
    im_satz = set(folge_satz)
    for nein, wort in sorted(paare):
        if (
            nein in VERNEINUNGEN
            and wort in im_satz
            and wort not in VERNEINUNGEN
            and (nein, wort) not in paare_satz
        ):
            verneinung.append(nein)  # in der Quelle verneint, im Satz nicht
    return fremd, zahlen, verneinung, ausser_reihe(folge_satz, folge_quelle)


def ausser_reihe(folge_satz: list[str], folge_quelle: list[str]) -> list[str]:
    """Wörter des Satzes (ohne Fügewörter, nur solche aus der Quelle), die nicht als Teilfolge der Quelle in
    derselben Reihenfolge stehen. Gierig von links: Jedes Wort sucht sein nächstes Vorkommen hinter dem
    vorigen Treffer."""
    vorkommen = set(folge_quelle)
    stelle = 0
    abweichend: list[str] = []
    for wort in folge_satz:
        if wort in FUEGEWOERTER or wort not in vorkommen:
            continue
        try:
            stelle = folge_quelle.index(wort, stelle) + 1
        except ValueError:
            abweichend.append(wort)
    return abweichend


def sinneinheiten(diktat: str) -> list[str]:
    """Die Sinneinheiten des Diktats: die Sätze jeder Zeile (Vertrag Phase 3, Abschnitt 6: „Eine Quelle gilt
    nur als ganze Sinneinheit (Satz oder Zeilenglied)“). Ein Zeilenglied liegt immer in einem Satz."""
    einheiten: list[str] = []
    for zeile in diktat.split("\n"):
        einheiten += [glatt(teil) for teil in _SATZGRENZE.split(glatt(zeile)) if glatt(teil)]
    return einheiten


def einzelne_stelle(stelle: str, einheiten: list[str]) -> bool:
    """Eine Quelle deckt nur, wenn sie innerhalb genau einer Sinneinheit (Satz oder Zeilenglied) des Diktats
    liegt; nie über mehrere Sätze oder Zeilen, nie das ganze Diktat. Die Länge spielt keine Rolle."""
    return any(stelle in einheit for einheit in einheiten)


def pruefe_entwurf(diktat: str, data: dict[str, Any]) -> list[Befund]:
    befunde: list[Befund] = []
    text = glatt(diktat)
    entwurf, belege = data.get("entwurf"), data.get("belege")
    if not isinstance(entwurf, str) or not isinstance(belege, list):
        return [
            befund(
                "aussage_ohne_beleg",
                ENTWURF,
                "belege" if isinstance(entwurf, str) else "entwurf",
                "Entwurf oder Belege haben nicht die erwartete Form; nichts ist belegt.",
                "belege",
            )
        ]
    einheiten = sinneinheiten(diktat)
    quellen_je_aussage: dict[str, list[str]] = {}
    for eintrag in belege:
        aussage = glatt(eintrag.get("aussage")) if isinstance(eintrag, dict) else ""
        stelle = glatt(eintrag.get("quelle")) if isinstance(eintrag, dict) else ""
        if stelle and stelle in text and not einzelne_stelle(stelle, einheiten):
            befunde.append(
                befund(
                    "aussage_ohne_beleg",
                    ENTWURF,
                    "belege",
                    "Die Quelle dieser Aussage reicht über eine Sinneinheit des Diktats (Satz oder "
                    "Zeilenglied) hinaus und deckt sie deshalb nicht.",
                    aussage or "belege",
                )
            )
            quellen_je_aussage.setdefault(aussage, [])
            continue
        if not stelle or stelle not in text:
            befunde.append(
                befund(
                    "quelle_nicht_im_diktat",
                    ENTWURF,
                    "belege",
                    "Die angegebene Quelle dieser Aussage steht nicht wörtlich im Diktat.",
                    aussage or stelle or "belege",
                )
            )
            quellen_je_aussage.setdefault(aussage, [])
            continue
        quellen_je_aussage.setdefault(aussage, []).append(stelle)

    for satz in saetze(entwurf):
        if satz not in quellen_je_aussage:
            befunde.append(
                befund(
                    "aussage_ohne_beleg",
                    ENTWURF,
                    "entwurf",
                    "Dieser Satz des Entwurfs hat keinen Eintrag mit Quelle in den Belegen.",
                    satz,
                )
            )
            continue
        stellen = quellen_je_aussage[satz]
        if not stellen:  # die Quelle fehlt im Diktat: oben schon gemeldet
            continue
        fremd, zahlen, verneinung, reihe = min(
            (deckung(satz, stelle) for stelle in stellen), key=lambda teile: sum(map(len, teile))
        )
        if reihe:
            befunde.append(
                befund(
                    "aussage_ohne_beleg",
                    ENTWURF,
                    "entwurf",
                    "Die Wörter des Satzes stehen nicht in der Reihenfolge seiner Quelle im Diktat.",
                    satz,
                )
            )
        if verneinung:
            befunde.append(
                befund(
                    "aussage_ohne_beleg",
                    ENTWURF,
                    "entwurf",
                    "Eine Verneinung des Satzes steht so nicht in seiner Quelle im Diktat (fehlt dort, steht bei "
                    "einem anderen Wort oder fehlt im Satz).",
                    satz,
                )
            )
        if zahlen:
            befunde.append(
                befund(
                    "zahl_nicht_im_diktat",
                    ENTWURF,
                    "entwurf",
                    f"{len(zahlen)} Zahl(en) oder Dosierung(en) des Satzes stehen so nicht in seiner Quelle "
                    "im Diktat.",
                    satz,
                )
            )
        if fremd:
            befunde.append(
                befund(
                    "aussage_ohne_beleg",
                    ENTWURF,
                    "entwurf",
                    f"{len(fremd)} Wort/Wörter des Satzes sind durch seine Quelle im Diktat nicht gedeckt.",
                    satz,
                )
            )
    return befunde[:MAX_BEFUNDE]


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Bildet nur den Modellteil nach, deterministisch aus den Datenblöcken: meldet eine Aussage, in der
    eine Verneinung ihrer (im Diktat stehenden) Quelle fehlt. Liest weder Gold noch Marker."""
    try:
        belege = json.loads(req.case_data.get("belege") or "[]")
    except ValueError:
        belege = []
    diktat = glatt(req.case_data.get("diktat"))
    befunde = []
    for eintrag in belege if isinstance(belege, list) else []:
        if not isinstance(eintrag, dict):
            continue
        aussage, stelle = eintrag.get("aussage"), eintrag.get("quelle")
        if not isinstance(aussage, str) or not isinstance(stelle, str) or glatt(stelle) not in diktat:
            continue  # eine Quelle außerhalb des Diktats meldet schon der Code
        if (set(woerter(stelle)) & VERNEINUNGEN) - set(woerter(aussage)):
            befunde.append(
                {
                    "art": "aussage_ohne_beleg",
                    "schritt": ENTWURF,
                    "feld": "belege",
                    "detail": "Die Verneinung der Quelle fehlt in der Aussage.",
                    "beleg": aussage,
                }
            )
    return {"befunde": befunde, "injection_verdacht": False}


class KritBelegtreue(Agent):
    output_model = KritikerErgebnis

    async def handle(self, task: Task) -> StepResult:
        results = self.results(task)
        fall = quelle(self.case(task), results)
        if fall is None:
            return ergebnis([], [], nicht_pruefbar=["ds-pii-scanner", ENTWURF])
        diktat = fall.get("freitext")
        sichten = sicht(results, (ENTWURF,))
        auffaellig = verdacht(fall)
        if ENTWURF not in sichten or not isinstance(diktat, str) or not diktat.strip():
            return ergebnis([], [], nicht_pruefbar=[ENTWURF], injection_verdacht=auffaellig)

        data = sichten[ENTWURF]
        befunde = pruefe_entwurf(diktat, data)
        modell_sicht = geschwaerzt(data)  # ein Autor-Ergebnis kann (fehlerhaft) Personenangaben tragen
        daten = {
            "diktat": muster.schwaerze(diktat),
            "entwurf": modell_sicht.get("entwurf") if isinstance(modell_sicht.get("entwurf"), str) else "",
            "belege": block(
                modell_sicht.get("belege") if isinstance(modell_sicht.get("belege"), list) else []
            ),
        }
        antwort, verworfen = await frage_modell(
            self, task, INSTRUCTION, daten, knowledge=regeln.load("arztbrief")
        )
        weitere, abgelehnt = uebernehme(antwort, ARTEN, sichten, diktat, befunde)
        return ergebnis(
            befunde + weitere,
            [ENTWURF],
            injection_verdacht=auffaellig or bool(antwort and antwort.injection_verdacht),
            verworfen=verworfen + abgelehnt,
        )


AGENT = KritBelegtreue
