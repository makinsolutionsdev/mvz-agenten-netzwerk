"""brief-medikation-abgleich: liest die Medikation aus dem Diktat und meldet Unstimmigkeiten (T44).

Ablauf:
1. Diktat holen (geschwärzter Freitext des PII-Scanners, sonst der Freitext des Falls).
2. Das Modell nennt über `llm.call` jede Angabe zur Medikation mit ihrem Wortlaut im Diktat.
3. Prüfung im Code: Eine Angabe gilt nur, wenn ihr Wortlaut zeichengenau und an Wortgrenzen im Diktat
   steht, genau ein Präparat umfasst und Präparat, Dosis und Schema darin unmittelbar aufeinander
   folgen. Alles andere wird verworfen und in `verworfen` genannt.
4. Unstimmigkeiten rechnet der Code aus dem Diktat und den geprüften Angaben: `doppelte_dosis` (ein
   Präparat mit mehreren Dosierungen, auch bei frei diktiertem Schema), `doppeltes_schema` (gleiche
   Dosis, zwei Schemata in Ziffern), `angabe_fehlt` (Dosis oder Schema fehlt) und
   `medikation_nicht_lesbar`: Das Diktat nennt Medikation in einer Form, die der Code nicht sicher
   lesen kann („zweimal täglich“, klein geschriebene Namen, ausgeschriebene Zahlen). Der Code deutet
   solche Stellen nicht; brief-plausi hält den Brief dann für einen Menschen an. Eine Unstimmigkeit
   dieser Arten, die nur das Modell behauptet, wird verworfen; eine, die das Modell übersieht, steht
   trotzdem im Ergebnis.

Gelesen wird nur der Text ohne die als Anweisung erkannten Sätze: Eine Anweisung im Diktat liefert
weder eine Medikationsangabe noch einen Hinweis; `injection_verdacht` bleibt gesetzt (B28-1).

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
CODE_ARTEN = ("doppelte_dosis", "doppeltes_schema", "medikation_nicht_lesbar")  # stellt nur der Code fest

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
    roh = req.case_data.get("diktat", "")
    text = hilfen.lesbarer_text(roh)
    medikation: list[dict[str, Any]] = hilfen.medikation_im_text(text)
    unstimmig = [
        {"art": f["art"], "detail": f["detail"], "beleg": f["wortlaute"][0]}
        for f in hilfen.medikation_funde(text)
    ]
    for name in hilfen.unvollstaendige_nennungen(text):
        medikation.append({"wirkstoff": name, "dosis": None, "einnahme": None, "wortlaut": name})
    return {
        "medikation": medikation,
        "unstimmigkeiten": unstimmig,
        "injection_verdacht": hilfen.injection_im_text(roh),
    }


def _steht_an_wortgrenzen(text: str, wortlaut: str) -> bool:
    return re.search(rf"(?<![\w,.-]){re.escape(wortlaut)}(?![\w-]|[.,]\d)", text) is not None


def wortlaut_pruefen(text: str, daten: dict[str, Any]) -> str | None:
    """Grund, aus dem eine Angabe des Modells nicht gilt, oder None. `text` ist das Diktat ohne
    Anweisungen. Der Wortlaut umfasst genau ein Präparat; Dosis und Schema folgen direkt auf den Namen."""
    wortlaut = daten["wortlaut"].strip()
    name = daten["wirkstoff"].strip()
    if not wortlaut or not name or "\n" in wortlaut or not _steht_an_wortgrenzen(text, wortlaut):
        return "Wortlaut steht nicht im Diktat"
    teile = [name] + [t.strip() for t in (daten["dosis"], daten["einnahme"]) if t is not None and t.strip()]
    folge = r"\s+".join(re.escape(teil) for teil in teile)
    if re.search(rf"(?<![\w,.-]){folge}(?![\w-]|[.,]\d)", wortlaut) is None:
        return "Angabe passt nicht zum Wortlaut (Dosis und Schema folgen nicht direkt auf das Präparat)"
    if len(hilfen.DOSIS_FREI.findall(wortlaut)) > 1 or len(hilfen.SCHEMA_MUSTER.findall(wortlaut)) > 1:
        return "Wortlaut umfasst mehr als ein Präparat"
    if re.search(r"(?<![\w-])(?:und|sowie|oder|plus)(?![\w-])|\s+Komma\s+|[;,]\s", wortlaut, re.IGNORECASE):
        return "Wortlaut umfasst mehr als eine Angabe"
    return None


def pruefe(diktat: str, roh: ModellAusgabe) -> dict[str, Any]:
    """Prüft die Ausgabe des Modells gegen das Diktat und baut das Ergebnis (ohne Modell, ohne Zufall).
    Gelesen wird nur der Text ohne die als Anweisung erkannten Sätze und Zeilenglieder."""
    text = hilfen.lesbarer_text(diktat)
    medikation: list[dict[str, Any]] = []
    belege: list[dict[str, str]] = []
    verworfen: list[str] = []
    unstimmig: list[dict[str, str]] = []
    gesehen: set[tuple[str, str, str]] = set()
    for eintrag in roh.medikation:
        daten = eintrag.model_dump()
        wortlaut = daten["wortlaut"].strip()
        grund = wortlaut_pruefen(text, daten)
        if grund:
            verworfen.append(f"medikation {daten['wirkstoff']!r}: {grund}")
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

    for fund in hilfen.medikation_funde(text, medikation):
        unstimmig.append({"art": fund["art"], "detail": fund["detail"]})
        belege.append({"aussage": fund["detail"], "quelle": " | ".join(fund["wortlaute"])[:300]})

    vorhanden = {(u["art"], u["detail"]) for u in unstimmig}
    for meldung in roh.unstimmigkeiten:
        art, detail, beleg = meldung.art.strip(), meldung.detail.strip(), meldung.beleg.strip()
        if art in CODE_ARTEN:
            # Zählt nur, was der Code aus dem Diktat und den geprüften Angaben selbst findet.
            if not any(u["art"] == art for u in unstimmig):
                verworfen.append(f"unstimmigkeit {art}: im Diktat nicht belegt")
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
        "injection_verdacht": bool(roh.injection_verdacht) or hilfen.injection_im_text(diktat),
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
