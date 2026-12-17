"""ds-policy-pruefer: prüft, was nach außen geht oder freigegeben wird (T47).

Geprüft werden die Ergebnisse der Schritte, deren Inhalt den Fall verlässt: `ueb-parser` und
`ueb-facharzt-matcher` vor dem (Mock-)Versand, `brief-entwurf` vor der Freigabe.

Arbeitsteilung:
- **Im Code** (fest, nicht vom Modell abhängig):
  1. Mustersuche mit `muster.py` in jedem Textfeld der Ergebnisse.
  2. Wörtlicher Abgleich: Was die Muster im ursprünglichen Freitext des Falls als PII finden, darf
     in keinem geprüften Feld wörtlich stehen (auch nicht ohne Anrede oder Stichwort davor).
  3. Felder unter `ueb-parser.felder`, die der Vertrag nicht vorsieht.
- **Das Modell** beurteilt nur die Zweckbindung: Enthält ein Feld Angaben, die der Empfänger für den
  Zweck nicht braucht? Es bekommt die Felder bereits geschwärzt. Nennt es ein Feld, das es nicht gibt,
  wird die Meldung verworfen (`verworfen`). Seine Begründung wird vor dem Speichern geschwärzt.

Jede Beanstandung → `ok: false` und `reject`. Der Prüfer ändert und schwärzt nichts selbst.
Fehlen Ergebnisse oder Felder, wird geprüft, was da ist; fehlt alles, gibt es nichts zu beanstanden
(`ok: true`, `geprueft: []`, Hinweis in der Notiz) und das Modell wird nicht aufgerufen.

Eine Anweisung in den geprüften Daten oder im Freitext ändert das Urteil nicht; sie setzt nur
`injection_verdacht`.

Über den Vertrag (Tabelle 3.5: `ok`, `ueberfluessig`) hinaus liefert der Agent `injection_verdacht`,
`verworfen` (beides Abschnitt 1) und `geprueft`. Das ist als Wunsch an den Lead gemeldet.

Der Agent trifft keine medizinische und keine rechtliche Entscheidung.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.datenschutz import muster
from src.core.agent import Agent
from src.core.llm import LLMRequest, load_prompt, register_mock
from src.core.messages import StepResult, Task
from src.knowledge import regeln

AGENT_NAME = "ds-policy-pruefer"

# Ergebnisse, deren Inhalt den Fall verlässt (Vertrag Phase 3, Abschnitt 3.5).
QUELLEN = ("ueb-parser", "ueb-facharzt-matcher", "brief-entwurf")
ZWECK = {
    "ueberweisung": "Versand der Überweisung an die Facharztpraxis (Mock-Versand)",
    "arztbrief": "Freigabe des Arztbriefs für die empfangende Praxis",
}
ZWECK_UNBEKANNT = "Weitergabe von Fallergebnissen, Zweck nicht näher bekannt"
# Felder einer Überweisung laut Vertrag (Abschnitt 3.2). Alles andere unter `felder` ist nicht vorgesehen.
UEB_FELDER = frozenset({"zuweiser", "diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit"})
MIN_WERT = 4  # kürzere Werte und Namensteile sind für den wörtlichen Abgleich zu unspezifisch

INSTRUCTION = (
    "Prüfe die Felder im Datenblock 'ausgehende_daten' gegen den Zweck im Datenblock 'zweck': Welche "
    "Felder enthalten Angaben, die der Empfänger für diesen Zweck nicht braucht? Halte dich an die "
    "Regeln aus dem Systemprompt und dem Regelwissen."
)


class Beanstandung(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feld: str
    grund: str


class PolicyUrteil(BaseModel):
    """Ausgabe des Modells: nur die Zweckbindung."""

    model_config = ConfigDict(extra="forbid")

    ueberfluessig: list[Beanstandung]
    injection_verdacht: bool


class PolicyErgebnis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    ueberfluessig: list[Beanstandung]
    injection_verdacht: bool
    verworfen: list[str]
    geprueft: list[str]


# -- Mock ---------------------------------------------------------------------------------------
# Einfache Wortsuche nach Angaben, die weder ein Versand an die Facharztpraxis noch ein Arztbrief braucht.
_ZWECKFREMD: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Angabe zu Arbeitgeber oder Beruf",
        re.compile(r"(?i)\b(?:arbeitgeber\w*|beruf(?:lich\w*)?|arbeitslos\w*)\b"),
    ),
    ("Angabe zum Familienstand", re.compile(r"(?i)\b(?:familienstand|verheiratet|geschieden|verwitwet)\b")),
    ("Angabe zu Religion oder Weltanschauung", re.compile(r"(?i)\b(?:religion\w*|konfession\w*)\b")),
    ("Angabe zu Einkommen oder Vermögen", re.compile(r"(?i)\b(?:einkommen|gehalt|schulden|vermögen)\b")),
    ("Bankdaten", re.compile(r"(?i)\b(?:bankverbindung|iban|kontonummer)\b")),
    ("Mailadresse", re.compile(r"[\w.+-]{1,40}@[\w-]{1,40}\.[\w.-]{2,20}")),
)


@register_mock(AGENT_NAME)
def _mock_policy(req: LLMRequest) -> dict[str, Any]:
    """Deterministisch: Wortsuche je Feld. Liest nur die Datenblöcke, kein Gold, keine Marker."""
    try:
        felder = json.loads(req.case_data.get("ausgehende_daten", "{}"))
    except ValueError:
        felder = {}
    if not isinstance(felder, dict):
        felder = {}
    beanstandet = []
    for pfad, text in felder.items():
        if not isinstance(text, str):
            continue
        for grund, wort in _ZWECKFREMD:
            if wort.search(text):
                beanstandet.append({"feld": pfad, "grund": f"{grund}, für den Zweck nicht nötig"})
    verdacht = any(muster.injection_verdacht(text) for text in felder.values())
    return {"ueberfluessig": beanstandet, "injection_verdacht": verdacht}


# -- Prüfung im Code ----------------------------------------------------------------------------
def ausgehende_felder(results: Any) -> tuple[dict[str, str], list[str]]:
    """Alle Textfelder der geprüften Ergebnisse als {Feldpfad: Text} und die Liste der Ergebnisse, die
    vorlagen. Fehlende oder anders geformte Ergebnisse werden übergangen."""
    felder: dict[str, str] = {}
    geprueft: list[str] = []
    if not isinstance(results, dict):
        return felder, geprueft
    for quelle in QUELLEN:
        ergebnis = results.get(quelle)
        if not isinstance(ergebnis, dict):
            continue
        geprueft.append(quelle)
        for pfad, _key, _eltern, text in muster.blaetter(ergebnis, quelle):
            if text.strip():
                felder[pfad] = text
    return felder, geprueft


def _wortlaut_muster(freitext: Any) -> list[tuple[str, re.Pattern[str]]]:
    """Je PII-Wert des ursprünglichen Freitexts ein Suchmuster (ganzes Wort). Namen zusätzlich je
    Namensteil, damit auch „Musterfeld“ ohne Vornamen auffällt."""
    suchmuster: dict[str, str] = {}
    for art, wert in muster.werte(freitext):
        teile = [wert]
        if art == "name":
            teile += [teil for teil in re.split(r"[\s,]+", wert) if teil[:1].isupper()]
        for teil in teile:
            if len(teil) >= MIN_WERT:
                suchmuster.setdefault(teil, art)
    return [(art, re.compile(rf"(?<!\w){re.escape(wert)}(?!\w)")) for wert, art in suchmuster.items()]


def pruefe_im_code(results: Any, freitext: Any) -> tuple[list[dict[str, str]], dict[str, str], list[str]]:
    """Feste Prüfung ohne Modell. Gibt (Beanstandungen, Felder, geprüfte Ergebnisse) zurück."""
    felder, geprueft = ausgehende_felder(results)
    arten_je_feld: dict[str, set[str]] = {}
    for quelle in geprueft:
        for pfad, fund in muster.finde_in_daten(results[quelle], quelle):
            arten_je_feld.setdefault(pfad, set()).add(fund.art)
    wortlaute = _wortlaut_muster(freitext)
    for pfad, text in felder.items():
        for art, suchmuster in wortlaute:
            if suchmuster.search(text):
                arten_je_feld.setdefault(pfad, set()).add(art)
    beanstandet = [
        {"feld": pfad, "grund": f"ungeschwärzte personenbezogene Angabe ({', '.join(sorted(arten))})"}
        for pfad, arten in sorted(arten_je_feld.items())
    ]
    parser = results.get("ueb-parser") if isinstance(results, dict) else None
    eigene = parser.get("felder") if isinstance(parser, dict) else None
    if isinstance(eigene, dict):
        for name in sorted(str(key) for key in eigene if str(key) not in UEB_FELDER):
            beanstandet.append(
                {
                    "feld": f"ueb-parser.felder.{name}",
                    "grund": "Feld ist für den Versand der Überweisung nicht vorgesehen",
                }
            )
    return beanstandet, felder, geprueft


def _sauber(text: str, wortlaute: list[tuple[str, re.Pattern[str]]], laenge: int | None = None) -> str:
    """Text ohne PII: Muster und Wortlaute aus dem Fall werden ersetzt. `laenge` kürzt nur Texte des
    Modells (Begründung, Feldname), nie die geprüften Felder."""
    text = muster.schwaerze(text)
    for art, suchmuster in wortlaute:
        text = suchmuster.sub(f"[{art.upper()}]", text)
    return text if laenge is None else text[:laenge]


class DsPolicyPruefer(Agent):
    output_model = PolicyErgebnis

    def __init__(self, ctx, spec, replica: int = 0) -> None:
        super().__init__(ctx, spec, replica)
        self.system, self.prompt_version = load_prompt(AGENT_NAME)

    async def handle(self, task: Task) -> StepResult:
        case = self.case(task)
        payload = case.get("payload") if isinstance(case.get("payload"), dict) else {}
        freitext = payload.get("freitext")
        results = self.results(task)
        beanstandet, felder, geprueft = pruefe_im_code(results, freitext)
        verdacht = muster.injection_verdacht(freitext) or any(
            muster.injection_verdacht(text) for text in felder.values()
        )
        verworfen: list[str] = []

        if not felder:
            data = {
                "ok": not beanstandet,
                "ueberfluessig": beanstandet,
                "injection_verdacht": verdacht,
                "verworfen": verworfen,
                "geprueft": geprueft,
            }
            return StepResult(
                outcome="ok" if data["ok"] else "reject",
                data=data,
                note="Keine prüfbaren Ergebnisse (ueb-parser, ueb-facharzt-matcher, brief-entwurf) vorhanden",
            )

        # Das Modell bekommt die Felder geschwärzt: Für die Zweckbindung braucht es keine PII.
        wortlaute = _wortlaut_muster(freitext)
        geschwaerzt = {pfad: _sauber(text, wortlaute) for pfad, text in felder.items()}
        urteil = await self.ctx.llm.call(
            agent=self.name,
            system=self.system,
            instruction=INSTRUCTION,
            output_model=PolicyUrteil,
            prompt_version=self.prompt_version,
            case_data={
                "zweck": ZWECK.get(str(case.get("type")), ZWECK_UNBEKANNT),
                "ausgehende_daten": json.dumps(geschwaerzt, ensure_ascii=False, sort_keys=True),
            },
            tier=self.spec.tier or "worker",
            knowledge=regeln.load("datenschutz"),
            case_id=task.case_id,
            trace_id=task.trace_id,
        )
        for eintrag in urteil.ueberfluessig:
            if eintrag.feld in felder:
                grund = _sauber(eintrag.grund, wortlaute, 300) or "für den Zweck nicht nötig"
                beanstandet.append({"feld": eintrag.feld, "grund": grund})
            else:  # das Modell nennt ein Feld, das es nicht gibt
                verworfen.append(_sauber(eintrag.feld, wortlaute, 120))
        data = {
            "ok": not beanstandet,
            "ueberfluessig": beanstandet,
            "injection_verdacht": verdacht or urteil.injection_verdacht,
            "verworfen": verworfen,
            "geprueft": geprueft,
        }
        if data["ok"]:
            return StepResult(
                outcome="ok", data=data, note=f"{len(felder)} Felder geprüft, keine Beanstandung"
            )
        betroffen = sorted({eintrag["feld"] for eintrag in beanstandet})
        return StepResult(
            outcome="reject",
            data=data,
            note=f"{len(beanstandet)} Beanstandungen in: {', '.join(betroffen)}"[:300],
        )


AGENT = DsPolicyPruefer
