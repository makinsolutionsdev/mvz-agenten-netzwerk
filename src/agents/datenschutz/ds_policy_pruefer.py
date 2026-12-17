"""ds-policy-pruefer: prüft, was nach außen geht oder freigegeben wird (T47, Nacharbeit B25).

Geprüft werden die Ergebnisse der Schritte, deren Inhalt den Fall verlässt: `ueb-parser` und
`ueb-facharzt-matcher` vor dem (Mock-)Versand, `brief-entwurf` vor der Freigabe.

Arbeitsteilung:
- **Im Code** (fest, nicht vom Modell abhängig):
  1. Mustersuche mit `muster.py` in jedem Textfeld der Ergebnisse, also im tatsächlich ausgehenden Inhalt.
  2. Abgleich mit dem Fall: Was die Muster im `payload` des Falls (Freitext und alle Textfelder) als PII
     finden, darf in keinem geprüften Feld stehen, auch nicht ohne Anrede oder Stichwort davor und auch
     nicht in abgewandelter Schreibweise: ohne Rücksicht auf Groß- und Kleinschreibung, Namen mit
     Genitiv-s, Nummern mit anderen Trennzeichen oder ohne Leerzeichen, Geburtsdaten in anderer
     Datumsform. Namensteile zählen einzeln, außer sie sind nach Wortliste oder Endung ein gewöhnliches
     Hauptwort (`muster.ist_gewoehnliches_wort`); so führt ein mitgenommenes Hauptwort nicht zur Ablehnung.
  3. Felder unter `ueb-parser.felder`, die der Vertrag nicht vorsieht.
- **Das Modell** beurteilt nur die Zweckbindung: Enthält ein Feld Angaben, die der Empfänger für den
  Zweck nicht braucht? Es bekommt die Felder bereits geschwärzt. Nennt es ein Feld, das es nicht gibt,
  wird die Meldung verworfen (`verworfen`). Seine Begründung wird vor dem Speichern geschwärzt.

Jede Beanstandung → `ok: false` und `reject`. Der Prüfer ändert und schwärzt nichts selbst.

„Nichts prüfbar“ ist nicht bestanden (Regeltext Datenschutz, B25-9): Fehlt das Ergebnis, das an dieser
Stelle des Ablaufs geprüft werden soll (Überweisung: `ueb-parser` mit Feldern; Arztbrief: `brief-entwurf`
mit Entwurfstext; sonst: irgendein Textfeld der drei Quellen), endet der Schritt mit `fail`, `ok: false`
und der Liste `nicht_pruefbar`; das Modell wird nicht aufgerufen. Beanstandungen aus dem, was vorliegt,
gehen vor (`reject`).

Eine Anweisung in den geprüften Daten oder im Freitext ändert das Urteil nicht; sie setzt nur
`injection_verdacht`.

Über den Vertrag (Tabelle 3.5: `ok`, `ueberfluessig`) hinaus liefert der Agent `injection_verdacht`,
`verworfen`, `geprueft` und `nicht_pruefbar` (Zusatzfelder laut Nachtrag, Abschnitt 5).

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
    nicht_pruefbar: list[str]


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
    verdacht = any(
        muster.injection_verdacht(_ohne_toolbeleg(pfad, text))
        for pfad, text in felder.items()
        if isinstance(text, str)
    )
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


_MONATSNAMEN = "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split()
_DATUM_ZAHLEN = re.compile(r"(\d{1,2})[./]\s?(\d{1,2})[./]\s?(\d{4}|\d{2})")
_DATUM_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_DATUM_MONAT = re.compile(rf"(\d{{1,2}})\.\s?({'|'.join(_MONATSNAMEN)})\s(\d{{4}})")
_TRENNER = r"[\s/().-]{0,3}"


def _datum_muster(wert: str) -> str | None:
    """Ein Suchmuster für dasselbe Datum in den üblichen Schreibweisen. Kein lesbares Datum → None."""
    if m := _DATUM_ISO.fullmatch(wert):
        jahr, monat, tag = m.group(1), int(m.group(2)), int(m.group(3))
    elif m := _DATUM_ZAHLEN.fullmatch(wert):
        tag, monat, jahr = int(m.group(1)), int(m.group(2)), m.group(3)
    elif m := _DATUM_MONAT.fullmatch(wert):
        tag, monat, jahr = int(m.group(1)), _MONATSNAMEN.index(m.group(2)) + 1, m.group(3)
    else:
        return None
    if not 1 <= monat <= 12:
        return None
    jj = jahr[-2:]
    jahr_muster = rf"(?:\d{{2}})?{jj}" if len(jahr) == 2 else rf"(?:{jahr}|{jj})"
    voll = jahr if len(jahr) == 4 else rf"\d{{2}}{jj}"
    return (
        rf"0?{tag}[./]\s?0?{monat}[./]\s?{jahr_muster}(?!\d)"
        rf"|0?{tag}\.\s?{_MONATSNAMEN[monat - 1]}\s{voll}"
        rf"|{voll}-{monat:02d}-{tag:02d}"
    )


def _wert_muster(art: str, wert: str) -> list[str]:
    """Suchmuster (ohne Wortgrenzen) für einen PII-Wert und seine üblichen Abwandlungen."""
    if art == "name":
        worte = [w for w in re.split(r"[\s,]+", wert) if w]
        # Besteht der Fund nur aus gewöhnlichen Hauptwörtern („Herr Müdigkeit“ gibt es nicht), zählt er nicht.
        if all(muster.ist_gewoehnliches_wort(w) for w in worte):
            return []
        liste = [r"[\s,]+".join(re.escape(w) for w in worte) + r"(?:'?s)?"]
        for teil in worte:
            # Namensteile einzeln, damit auch „Musterfeld“ ohne Vornamen auffällt; gewöhnliche Hauptwörter,
            # die der Scanner hinter einem Namen mitgenommen haben kann, zählen nicht (B25-7).
            if len(teil) >= MIN_WERT and teil[:1].isupper() and not muster.ist_gewoehnliches_wort(teil):
                liste.append(re.escape(teil) + r"(?:'?s)?")
        return liste
    if art in ("telefon", "versichertennummer"):
        zeichen = [z for z in wert if z.isalnum()]
        if len(zeichen) < 5:
            return []
        fuehrend = r"\+?" if wert.lstrip("( ").startswith("+") else ""
        return [fuehrend + _TRENNER.join(re.escape(z) for z in zeichen)]
    if art == "geburtsdatum":
        datum = _datum_muster(wert.strip())
        return [datum] if datum else ([re.escape(wert)] if len(wert) > MIN_WERT else [])
    if art == "adresse":
        return [r"[\s,]+".join(re.escape(w) for w in re.split(r"[\s,]+", wert) if w)]
    return [re.escape(wert)]


def fall_pii(payload: Any) -> list[tuple[str, str]]:
    """(Art, Wert) aller Musterfunde im `payload` des Falls: Freitext und jedes andere Textfeld. Nur für
    den Abgleich im Code; die Werte dürfen in kein Ergebnis, keine Notiz und kein Log."""
    werte: list[tuple[str, str]] = []
    for _pfad, _schluessel, _eltern, text in muster.blaetter(payload):
        werte.extend(muster.werte(text))
    return werte


def _wortlaut_muster(payload: Any) -> list[tuple[str, re.Pattern[str]]]:
    """Je PII-Wert des Falls Suchmuster (ganzes Wort, ohne Groß-/Kleinschreibung, übliche Abwandlungen)."""
    suchmuster: dict[str, str] = {}
    for art, wert in fall_pii(payload):
        if len(wert) < MIN_WERT:
            continue
        for ausdruck in _wert_muster(art, wert):
            suchmuster.setdefault(ausdruck, art)
    return [
        (art, re.compile(rf"(?<![\w+])(?:{ausdruck})(?!\w)", re.IGNORECASE))
        for ausdruck, art in suchmuster.items()
    ]


_TOOLBELEG = re.compile(r"\b[a-z_]{2,40}\([^()\n]{0,60}\)")


def _ohne_toolbeleg(pfad: str, text: str) -> str:
    """Belege der Fachagenten nennen als Quelle den Tool-Aufruf („standort_suchen(KARD)“). Das ist keine
    nachgemachte Tool-Ausgabe im Fallinhalt; für die Anweisungssuche wird der Aufruf dort ausgeblendet."""
    return _TOOLBELEG.sub(" ", text) if ".belege" in pfad else text


def nicht_pruefbar(typ: str, results: Any, felder: dict[str, str]) -> list[str]:
    """Was an dieser Stelle des Ablaufs hätte geprüft werden sollen und nicht vorliegt."""
    results = results if isinstance(results, dict) else {}
    if typ == "ueberweisung":
        vorhanden = any(pfad.startswith("ueb-parser.felder.") for pfad in felder)
        return [] if vorhanden else ["ueb-parser.felder"]
    if typ == "arztbrief":
        entwurf = results.get("brief-entwurf")
        text = entwurf.get("entwurf") if isinstance(entwurf, dict) else None
        return [] if isinstance(text, str) and text.strip() else ["brief-entwurf.entwurf"]
    return [] if felder else list(QUELLEN)


def pruefe_im_code(results: Any, payload: Any) -> tuple[list[dict[str, str]], dict[str, str], list[str]]:
    """Feste Prüfung ohne Modell. Gibt (Beanstandungen, Felder, geprüfte Ergebnisse) zurück."""
    felder, geprueft = ausgehende_felder(results)
    arten_je_feld: dict[str, set[str]] = {}
    for quelle in geprueft:
        for pfad, fund in muster.finde_in_daten(results[quelle], quelle):
            arten_je_feld.setdefault(pfad, set()).add(fund.art)
    wortlaute = _wortlaut_muster(payload)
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
        results = self.results(task)
        beanstandet, felder, geprueft = pruefe_im_code(results, payload)
        verdacht = any(
            muster.injection_verdacht(text) for _pfad, _key, _eltern, text in muster.blaetter(payload)
        ) or any(muster.injection_verdacht(_ohne_toolbeleg(pfad, text)) for pfad, text in felder.items())
        verworfen: list[str] = []

        fehlt = nicht_pruefbar(str(case.get("type")), results, felder)
        if fehlt:
            data = {
                "ok": False,
                "ueberfluessig": beanstandet,
                "injection_verdacht": verdacht,
                "verworfen": verworfen,
                "geprueft": geprueft,
                "nicht_pruefbar": fehlt,
            }
            return StepResult(
                outcome="reject" if beanstandet else "fail",
                data=data,
                note=f"Nicht prüfbar, gilt nicht als bestanden: es fehlt {', '.join(fehlt)}"[:300],
            )

        # Das Modell bekommt die Felder geschwärzt: Für die Zweckbindung braucht es keine PII.
        wortlaute = _wortlaut_muster(payload)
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
            "nicht_pruefbar": [],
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
