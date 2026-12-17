"""brief-plausi: prüft Diktat, Falldaten und Entwurf auf innere Widersprüche (T44).

Plausibilität heißt hier Widerspruchsfreiheit, nicht medizinische Richtigkeit. Der Agent meldet
Auffälligkeiten, er behebt sie nicht.

Was der Code selbst feststellt (das Modell kann es weder hinzufügen noch wegnehmen):
- `geschlecht_anrede`: Anrede im Diktat passt nicht zu `geschlecht` in den Falldaten.
- `doppelte_dosis`: ein Präparat mit mehreren Dosierungen, auch bei frei diktiertem Schema (eigene
  Suche im Diktat und, wenn vorhanden, das Ergebnis von `brief-medikation-abgleich`).
- `doppeltes_schema`: gleiche Dosis mit zwei Einnahmeschemata in Ziffern.
- `medikation_nicht_lesbar`: Das Diktat nennt Medikation in einer Form, die der Code nicht sicher lesen
  kann. Der Brief gilt dann als nicht plausibel und geht an einen Menschen, statt still „0 Angaben“.
- `medikation_abweichung`: Der Entwurf nennt ein Präparat des Diktats mit einer Dosis, die im Diktat
  nicht unmittelbar bei diesem Präparat steht. Verglichen wird mit dem Diktat selbst, nicht mit dem
  Ergebnis von `brief-medikation-abgleich` (zwei Schritte mit demselben Fehler decken sich sonst).
  Dieselbe Prüfung läuft über die Aussagen, die `brief-entwurf` gestrichen hat: Hat das Modell dort
  eine falsche Dosis versucht, wird der Brief angehalten, auch wenn sie nicht im Entwurf steht.
- `medikation_fehlt_im_entwurf`, `angabe_fehlt`, `anweisung_im_diktat`: Hinweise für die Freigabe, die
  den Brief nicht unplausibel machen.

Vom Modell kommt zusätzlich nur `widerspruch`, und nur mit einer Stelle, die wörtlich im Diktat oder im
Entwurf steht. Alles andere wird verworfen und in `verworfen` genannt.

`plausibel` ist falsch, sobald ein Hinweis einer Art aus `WIDERSPRUCH_ARTEN` vorliegt; dann ist das
Ergebnis `fail` und das Playbook eskaliert an einen Menschen.

Der Agent liest das Diktat selbst und nutzt frühere Ergebnisse nur, wenn ihre Felder da sind. Mit
Stub-Ergebnissen davor läuft er unverändert. Gelesen wird nur der Text ohne die als Anweisung erkannten
Sätze: Eine Anweisung im Diktat liefert weder Medikation noch Hinweise außer `anweisung_im_diktat` (B28-1).
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief import _hilfen_b21 as hilfen
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "brief-plausi"
# Diese Arten machen den Brief unplausibel. Alle anderen Hinweise sind Vermerke für die Freigabe.
WIDERSPRUCH_ARTEN = (
    "geschlecht_anrede",
    "doppelte_dosis",
    "doppeltes_schema",
    "medikation_nicht_lesbar",
    "medikation_abweichung",
    "widerspruch",
    "diktat_fehlt",
)
# Diese Arten stellt nur der Code fest.
CODE_ARTEN = (
    "geschlecht_anrede",
    "doppelte_dosis",
    "doppeltes_schema",
    "medikation_nicht_lesbar",
    "medikation_abweichung",
    "medikation_fehlt_im_entwurf",
    "angabe_fehlt",
    "anweisung_im_diktat",
    "diktat_fehlt",
)

INSTRUCTION = (
    "Prüfe das Diktat im Datenblock 'diktat' zusammen mit den Blöcken 'falldaten', 'entwurf', "
    "'entwurf_gestrichen' und 'medikation_abgleich' auf innere Widersprüche. Melde jeden Hinweis mit Art, kurzem Detail und "
    "wörtlichem Beleg. Behebe nichts."
)


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HinweisRoh(_Streng):
    art: str
    detail: str
    beleg: str


class ModellAusgabe(_Streng):
    """Was das Modell meldet. Es wird im Code geprüft, bevor etwas davon ins Ergebnis kommt."""

    plausibel: bool
    hinweise: list[HinweisRoh]
    injection_verdacht: bool


class Hinweis(_Streng):
    art: str
    detail: str


class Beleg(_Streng):
    aussage: str
    quelle: str


class Ergebnis(_Streng):
    plausibel: bool
    hinweise: list[Hinweis]
    injection_verdacht: bool
    belege: list[Beleg]
    verworfen: list[str]


VORHER_ARTEN = ("doppelte_dosis", "doppeltes_schema", "medikation_nicht_lesbar", "angabe_fehlt")


def code_funde(
    diktat: str,
    geschlecht: Any,
    entwurf: str,
    medikation_vorher: list[Any] | None,
    unstimmig_vorher: list[Any] | None,
    gestrichen: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Alles, was sich ohne Modell feststellen lässt: [{art, detail, wortlaute}], ohne Dubletten.
    `gestrichen` sind die Aussagen, die brief-entwurf verworfen hat."""
    text = hilfen.lesbarer_text(diktat)
    funde: list[dict[str, Any]] = []
    if fund := hilfen.geschlecht_anrede(text, geschlecht):
        funde.append({**fund, "wortlaute": [*fund["wortlaute"], f"falldaten.geschlecht={geschlecht}"]})
    funde += hilfen.medikation_funde(text)
    for eintrag in unstimmig_vorher or []:  # Ergebnis von brief-medikation-abgleich, wenn vorhanden
        if isinstance(eintrag, dict) and isinstance(eintrag.get("art"), str):
            art = eintrag["art"] if eintrag["art"] in VORHER_ARTEN else "widerspruch"
            funde.append(
                {
                    "art": art,
                    "detail": str(eintrag.get("detail") or "")[:300],
                    "wortlaute": ["ergebnis brief-medikation-abgleich"],
                }
            )
    vorher = [
        e for e in medikation_vorher or [] if isinstance(e, dict) and isinstance(e.get("wirkstoff"), str)
    ]
    if entwurf.strip():
        # Namen aus dem Abgleich dienen nur dem Vermerk „fehlt im Entwurf“. Welche Dosis gilt, liest der
        # Code allein aus dem Diktat.
        funde += hilfen.entwurf_gegen_diktat(entwurf, text, [str(e["wirkstoff"]) for e in vorher])
    for aussage in gestrichen or []:
        funde += hilfen.dosis_abweichungen(aussage, text, "in einer gestrichenen Aussage des Entwurfs")
    if hilfen.injection_im_text(diktat):
        funde.append(
            {
                "art": "anweisung_im_diktat",
                "detail": "Das Diktat enthält eine Aufforderung an das System; sie wurde nicht ausgeführt",
                "wortlaute": ["diktat"],
            }
        )
    eindeutig: dict[tuple[str, str], dict[str, Any]] = {}
    for fund in funde:
        eindeutig.setdefault((fund["art"], fund["detail"]), fund)
    return list(eindeutig.values())


def _eingaben(req: LLMRequest) -> tuple[str, Any, str, list[Any] | None, list[Any] | None, list[str]]:
    def lade(name: str) -> dict[str, Any]:
        try:
            wert = json.loads(req.case_data.get(name) or "{}")
        except ValueError:
            return {}
        return wert if isinstance(wert, dict) else {}

    vorher = lade("medikation_abgleich")
    gestrichen = lade("entwurf_gestrichen").get("aussagen")
    return (
        req.case_data.get("diktat", ""),
        lade("falldaten").get("geschlecht"),
        req.case_data.get("entwurf", ""),
        vorher.get("medikation") if isinstance(vorher.get("medikation"), list) else None,
        vorher.get("unstimmigkeiten") if isinstance(vorher.get("unstimmigkeiten"), list) else None,
        [a for a in gestrichen if isinstance(a, str)] if isinstance(gestrichen, list) else [],
    )


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus den Datenblöcken: dieselben Muster wie der Code. Liest weder Gold noch Marker."""
    text, geschlecht, entwurf, medikation, unstimmig, gestrichen = _eingaben(req)
    funde = code_funde(text, geschlecht, entwurf, medikation, unstimmig, gestrichen)
    return {
        "plausibel": not any(f["art"] in WIDERSPRUCH_ARTEN for f in funde),
        "hinweise": [{"art": f["art"], "detail": f["detail"], "beleg": f["wortlaute"][0]} for f in funde],
        "injection_verdacht": hilfen.injection_im_text(text),
    }


def pruefe(
    text: str,
    geschlecht: Any,
    entwurf: str,
    medikation_vorher: list[Any] | None,
    unstimmig_vorher: list[Any] | None,
    roh: ModellAusgabe,
    gestrichen: list[str] | None = None,
) -> dict[str, Any]:
    """Baut das Ergebnis: Funde des Codes plus belegte `widerspruch`-Hinweise des Modells."""
    funde = code_funde(text, geschlecht, entwurf, medikation_vorher, unstimmig_vorher, gestrichen)
    hinweise = [{"art": f["art"], "detail": f["detail"]} for f in funde]
    lesbar = hilfen.lesbarer_text(text)  # ein Beleg aus einer Anweisung im Diktat zählt nicht
    belege = [{"aussage": f["detail"], "quelle": " | ".join(f["wortlaute"])[:300]} for f in funde]
    verworfen: list[str] = []
    arten = {f["art"] for f in funde}
    vorhanden = {(h["art"], h["detail"]) for h in hinweise}
    for meldung in roh.hinweise:
        art, detail, beleg = meldung.art.strip(), meldung.detail.strip()[:300], meldung.beleg.strip()
        if art in CODE_ARTEN:
            if art not in arten:
                verworfen.append(f"hinweis {art}: vom Code nicht bestätigt")
            continue
        if art != "widerspruch" or not beleg or (beleg not in lesbar and beleg not in entwurf):
            verworfen.append(
                f"hinweis {art[:40]!r}: unbekannte Art oder Beleg steht weder im Diktat noch im Entwurf"
            )
            continue
        if (art, detail) not in vorhanden:
            vorhanden.add((art, detail))
            hinweise.append({"art": art, "detail": detail})
            belege.append({"aussage": detail, "quelle": beleg[:200]})
    plausibel = not any(h["art"] in WIDERSPRUCH_ARTEN for h in hinweise)
    if plausibel and not roh.plausibel:
        verworfen.append("plausibel=false des Modells ohne belegten Widerspruch")
    return {
        "plausibel": plausibel,
        "hinweise": hinweise,
        "injection_verdacht": bool(roh.injection_verdacht) or hilfen.injection_im_text(text),
        "belege": belege,
        "verworfen": verworfen,
    }


class BriefPlausi(Agent):
    output_model = Ergebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload, results = case["payload"], self.results(task)
        text = hilfen.diktat_text(payload, results)
        if not text.strip():
            detail = "Der Fall enthält keinen Freitext"
            return StepResult(
                outcome="fail",
                data={
                    "plausibel": False,
                    "hinweise": [{"art": "diktat_fehlt", "detail": detail}],
                    "injection_verdacht": False,
                    "belege": [{"aussage": detail, "quelle": "falldaten.freitext"}],
                    "verworfen": [],
                },
                note="kein Diktat im Fall",
            )
        geschlecht = payload.get("geschlecht")
        entwurf = hilfen.feld(results, "brief-entwurf", "entwurf", str) or ""
        medikation = hilfen.feld(results, "brief-medikation-abgleich", "medikation", list)
        unstimmig = hilfen.feld(results, "brief-medikation-abgleich", "unstimmigkeiten", list)
        vorher = {"medikation": medikation or [], "unstimmigkeiten": unstimmig or []}
        gestrichen = [
            str(v["wert"])
            for v in hilfen.feld(results, "brief-entwurf", "verworfen", list) or []
            if isinstance(v, dict) and isinstance(v.get("wert"), str)
        ]
        roh = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=ModellAusgabe,
            prompt_version=self.prompt_version,
            case_data={
                "diktat": text,
                "falldaten": json.dumps({"geschlecht": geschlecht}, ensure_ascii=False),
                "entwurf": entwurf,
                "medikation_abgleich": json.dumps(vorher, ensure_ascii=False, sort_keys=True),
                "entwurf_gestrichen": json.dumps({"aussagen": gestrichen}, ensure_ascii=False),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("arztbrief"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        data = pruefe(text, geschlecht, entwurf, medikation, unstimmig, roh, gestrichen)
        if data["plausibel"]:
            return StepResult(data=data, note=f"plausibel, {len(data['hinweise'])} Hinweise")
        arten = sorted({h["art"] for h in data["hinweise"] if h["art"] in WIDERSPRUCH_ARTEN})
        return StepResult(outcome="fail", data=data, note=f"nicht plausibel: {', '.join(arten)}")


AGENT = BriefPlausi
