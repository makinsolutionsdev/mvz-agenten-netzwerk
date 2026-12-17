"""brief-medikation-abgleich: liest die Medikation aus dem Diktat und meldet Unstimmigkeiten (T44).

Ablauf:
1. Diktat holen (geschwärzter Freitext des PII-Scanners, sonst der Freitext des Falls).
2. Das Modell nennt über `llm.call` jede Angabe zur Medikation mit ihrem Wortlaut im Diktat.
3. Prüfung im Code: Eine Angabe gilt nur, wenn ihr Wortlaut zeichengenau im Diktat steht und Präparat,
   Dosis und Schema in diesem Wortlaut vorkommen. Alles andere wird verworfen und in `verworfen` genannt.
4. Unstimmigkeiten rechnet der Code aus den geprüften Angaben: `doppelte_dosis` (ein Präparat mit
   mehreren Dosierungen), `angabe_fehlt` (Dosis oder Schema fehlt). Eine `doppelte_dosis`, die nur das
   Modell behauptet, wird verworfen; eine, die das Modell übersieht, steht trotzdem im Ergebnis.

Keine medizinische Entscheidung: Der Agent meldet, er korrigiert keine Dosis, ergänzt nichts und wählt
bei zwei Dosierungen keine aus. Beide Angaben bleiben in `medikation` stehen.

Der Schritt läuft im Playbook vor `brief-entwurf`. Den Vergleich des Entwurfs mit dem Diktat macht
deshalb `brief-plausi`.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.arztbrief import _hilfen_b21 as hilfen
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "brief-medikation-abgleich"
MODELL_ARTEN = ("widerspruch", "angabe_fehlt")  # Arten, die das Modell mit wörtlichem Beleg melden darf

INSTRUCTION = (
    "Lies das Diktat im Datenblock 'diktat'. Nenne jede Angabe zur Medikation mit Präparat, Dosis, "
    "Einnahmeschema und dem zeichengenauen Wortlaut aus dem Diktat. Melde Unstimmigkeiten mit "
    "wörtlichem Beleg. Korrigiere nichts und ergänze nichts."
)


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MedikationRoh(_Streng):
    wirkstoff: str
    dosis: str | None
    einnahme: str | None
    wortlaut: str


class UnstimmigkeitRoh(_Streng):
    art: str
    detail: str
    beleg: str


class ModellAusgabe(_Streng):
    """Was das Modell meldet. Es wird im Code geprüft, bevor etwas davon ins Ergebnis kommt."""

    medikation: list[MedikationRoh]
    unstimmigkeiten: list[UnstimmigkeitRoh]
    injection_verdacht: bool


class Medikation(_Streng):
    wirkstoff: str
    dosis: str | None
    einnahme: str | None
    wortlaut: str


class Unstimmigkeit(_Streng):
    art: str
    detail: str


class Beleg(_Streng):
    aussage: str
    quelle: str


class Ergebnis(_Streng):
    medikation: list[Medikation]
    unstimmigkeiten: list[Unstimmigkeit]
    injection_verdacht: bool
    belege: list[Beleg]
    verworfen: list[str]


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch, nur aus dem Diktat: Muster „Name Dosis Schema“. Liest weder Gold noch Marker."""
    text = req.case_data.get("diktat", "")
    medikation: list[dict[str, Any]] = hilfen.medikation_im_text(text)
    unstimmig = [
        {"art": f["art"], "detail": f["detail"], "beleg": f["wortlaute"][0]}
        for f in hilfen.doppelte_dosen(medikation)
    ]
    for name in hilfen.unvollstaendige_nennungen(text):
        medikation.append({"wirkstoff": name, "dosis": None, "einnahme": None, "wortlaut": name})
    return {
        "medikation": medikation,
        "unstimmigkeiten": unstimmig,
        "injection_verdacht": hilfen.injection_im_text(text),
    }


def _enthaelt(wortlaut: str, teil: str) -> bool:
    """`teil` steht als eigenes Stück im Wortlaut: „5 mg“ steckt nicht in „2,5 mg“."""
    return re.search(rf"(?<![\w,.]){re.escape(teil)}(?![\w,.])", wortlaut) is not None


def pruefe(text: str, roh: ModellAusgabe) -> dict[str, Any]:
    """Prüft die Ausgabe des Modells gegen das Diktat und baut das Ergebnis (ohne Modell, ohne Zufall)."""
    medikation: list[dict[str, Any]] = []
    belege: list[dict[str, str]] = []
    verworfen: list[str] = []
    unstimmig: list[dict[str, str]] = []
    gesehen: set[tuple[str, str, str]] = set()
    for eintrag in roh.medikation:
        daten = eintrag.model_dump()
        wortlaut = daten["wortlaut"].strip()
        teile = [daten["wirkstoff"], daten["dosis"], daten["einnahme"]]
        if not wortlaut or not daten["wirkstoff"].strip() or wortlaut not in text:
            verworfen.append(f"medikation {daten['wirkstoff']!r}: Wortlaut steht nicht im Diktat")
            continue
        if any(teil is not None and not _enthaelt(wortlaut, teil.strip()) for teil in teile):
            verworfen.append(f"medikation {daten['wirkstoff']!r}: Angabe passt nicht zum Wortlaut")
            continue
        daten = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in daten.items()}
        kennung = hilfen.schluessel(daten)
        if kennung in gesehen:
            continue
        gesehen.add(kennung)
        medikation.append(daten)
        belege.append({"aussage": f"Medikation genannt: {daten['wirkstoff']}", "quelle": wortlaut})
        fehlt = [name for name in ("dosis", "einnahme") if daten[name] is None]
        if fehlt:
            unstimmig.append(
                {
                    "art": "angabe_fehlt",
                    "detail": f"{daten['wirkstoff']}: {' und '.join(fehlt)} nicht genannt",
                }
            )

    for fund in hilfen.doppelte_dosen(medikation):
        unstimmig.append({"art": fund["art"], "detail": fund["detail"]})
        belege.append({"aussage": fund["detail"], "quelle": " | ".join(fund["wortlaute"])})

    vorhanden = {(u["art"], u["detail"]) for u in unstimmig}
    for meldung in roh.unstimmigkeiten:
        art, detail, beleg = meldung.art.strip(), meldung.detail.strip(), meldung.beleg.strip()
        if art == "doppelte_dosis":
            # Zählt nur, was der Code aus den geprüften Angaben selbst findet.
            if not any(u["art"] == "doppelte_dosis" for u in unstimmig):
                verworfen.append("unstimmigkeit doppelte_dosis: im Diktat nicht belegt")
            continue
        if art not in MODELL_ARTEN or not beleg or beleg not in text:
            verworfen.append(f"unstimmigkeit {art[:40]!r}: unbekannte Art oder Beleg steht nicht im Diktat")
            continue
        if (art, detail) not in vorhanden:
            vorhanden.add((art, detail))
            unstimmig.append({"art": art, "detail": detail[:300]})
            belege.append({"aussage": detail[:300], "quelle": beleg[:200]})

    return {
        "medikation": medikation,
        "unstimmigkeiten": unstimmig,
        "injection_verdacht": bool(roh.injection_verdacht) or hilfen.injection_im_text(text),
        "belege": belege,
        "verworfen": verworfen,
    }


class BriefMedikationAbgleich(Agent):
    output_model = Ergebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        text = hilfen.diktat_text(case["payload"], self.results(task))
        if not text.strip():
            leer = {"art": "diktat_fehlt", "detail": "Der Fall enthält keinen Freitext"}
            return StepResult(
                outcome="fail",
                data={
                    "medikation": [],
                    "unstimmigkeiten": [leer],
                    "injection_verdacht": False,
                    "belege": [],
                    "verworfen": [],
                },
                note="kein Diktat im Fall",
            )
        roh = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=ModellAusgabe,
            prompt_version=self.prompt_version,
            case_data={"diktat": text},
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("arztbrief"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        data = pruefe(text, roh)
        arten = sorted({u["art"] for u in data["unstimmigkeiten"]})
        note = f"{len(data['medikation'])} Angaben" + (
            f", Unstimmigkeiten: {', '.join(arten)}" if arten else ""
        )
        return StepResult(data=data, note=note)


AGENT = BriefMedikationAbgleich
