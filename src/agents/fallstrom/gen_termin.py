"""gen-termin: speist synthetische Terminanfragen mit bekanntem Soll ein (Auftrag T27).

Ablauf je Fall (`build`):
1. Alle Fakten und das Soll entstehen im Code aus `rng`: Besonderheiten, Fachrichtung, Anliegen,
   Wunschregion, Soll-Standort, Kanal, Zeitwunsch, erfundene Kontaktdaten.
2. Das Modell formuliert daraus nur den Freitext der Anfrage (`self.ctx.llm.call`). Der Mock baut
   denselben Text deterministisch aus Bausteinen.
3. Der Freitext wird geprüft (`pruefe_freitext`). Bei Verstoß gilt der Bausteintext und der Fall
   bekommt den Marker `freitext:ersatz`.

Das Soll (`fachrichtung_code`, `standort_code`, `dringlichkeit`) steht nur im Gold, nie im payload.
Die Anliegen nennen die Fachrichtung nicht beim Namen; die Zuordnung ist Aufgabe der Agenten in Phase 3.

Fachrichtungen, Standorte (mit Region) und ihre Zuordnung kommen aus der Wissensbasis
(`src.knowledge.schema.connect()`), einmal je Prozess gelesen und nach Code sortiert (`stammdaten()`).

Standortregel (Soll, Vertrag Abschnitt 2, Nachtrag):
- Der Wunschstandort ist der Standort der Wunschregion (jede Region hat genau einen Standort;
  `stammdaten()` schlägt fehl, wenn das nicht mehr gilt).
- Bietet er die Fachrichtung an, ist er der Soll-Standort.
- Sonst gilt der Standort mit dem kleinsten Code, der die Fachrichtung anbietet; der Fall trägt
  den Marker `falscher_standort`.

Häufigkeiten (fest, aus `rng`): `dringend` mit P_DRINGEND, `falscher_standort` mit
P_FALSCHER_STANDORT, unabhängig voneinander; trifft keines zu, `ohne_besonderheit`.

Vereinfachung: Anliegen und Warnzeichen sind selbst formulierte Beispieltexte. Welche Fachrichtung
und welche Dringlichkeit dazugehört, ist ein Etikett für die Messung und keine medizinische Bewertung.
Alle Daten sind synthetisch. Keine echten Personen, Praxen oder Kassennummern.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.fallstrom.basis import Entwurf, Generator
from src.core.llm import LLMOutputError, LLMRequest, load_prompt, register_mock
from src.knowledge import schema

AGENT_NAME = "gen-termin"


# -- Stammdaten aus der Wissensbasis ----------------------------------------------------------
@dataclass(frozen=True)
class Stammdaten:
    """Fachrichtungen, Standorte und ihre Zuordnung, sortiert nach Code (stabile Zufallsfolge)."""

    fachrichtungen: dict[str, str]  # Code → Name
    standorte: dict[str, str]  # Code → Region
    standort_fach: dict[str, tuple[str, ...]]  # Standort → Fachrichtungen


@lru_cache(maxsize=1)
def stammdaten() -> Stammdaten:
    """Liest die Wissensbasis einmal je Prozess. Schlägt mit klarer Meldung fehl, wenn sie nicht zu
    den Annahmen dieses Generators passt (Bausteine je Fachrichtung, ein Standort je Region)."""
    conn = schema.connect()
    fachrichtungen = {
        r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM fachrichtung ORDER BY code")
    }
    standorte = {
        r["code"]: r["region"] for r in conn.execute("SELECT code, region FROM standort ORDER BY code")
    }
    standort_fach = {
        code: tuple(
            r["fachrichtung_code"]
            for r in conn.execute(
                "SELECT fachrichtung_code FROM standort_fachrichtung WHERE standort_code = ? "
                "ORDER BY fachrichtung_code",
                (code,),
            )
        )
        for code in standorte
    }
    ohne_baustein = sorted(set(fachrichtungen) - (set(ANLIEGEN) & set(WARNZEICHEN)))
    if ohne_baustein:
        raise ValueError(f"gen-termin: keine Anliegen-Bausteine für Fachrichtung(en) {ohne_baustein}")
    regionen = list(standorte.values())
    doppelt = sorted({region for region in regionen if regionen.count(region) > 1})
    if doppelt:
        raise ValueError(
            f"gen-termin: mehrere Standorte in Region(en) {doppelt}; die Standortregel setzt einen je Region voraus"
        )
    return Stammdaten(fachrichtungen, standorte, standort_fach)


P_DRINGEND = 0.15
P_FALSCHER_STANDORT = 0.20
MAX_FREITEXT = 1200  # Zeichen
MIN_FREITEXT = 40

KANAELE = ("telefonnotiz", "online_formular", "email")
ZEITWUENSCHE = (
    "vormittags",
    "nachmittags ab 16 Uhr",
    "montags oder mittwochs",
    "in den nächsten zwei Wochen",
    "zeitlich flexibel",
)

# Erkennbar erfundene Namen (Futter für den PII-Scanner der Phase 3).
# Auch die Vornamen sind Kunstwörter (Befund B13-11). Reihenfolge und Anzahl bestimmen die Zufallsfolge mit.
VORNAMEN_W = ("Mustrid", "Beispia", "Testine", "Synthara", "Fiktoria", "Probela")
VORNAMEN_M = ("Mustolf", "Beispio", "Testian", "Synthor", "Fiktus", "Probolf")
NACHNAMEN = (
    "Musterfeld",
    "Beispielmann",
    "Testhagen",
    "Platzhalter",
    "Erdachtner",
    "Synthberg",
    "Fiktivius",
    "Probedorf",
)
TELEFON_VORSATZ = "0000 555"  # Vorwahl 0000 gibt es nicht


class Anliegen(BaseModel):
    """Ein Baustein in Patientensprache. `geschlecht` schränkt ein, wenn der Text nur zu einem passt."""

    model_config = ConfigDict(frozen=True)

    text: str
    geschlecht: str | None = None


def _a(text: str, geschlecht: str | None = None) -> Anliegen:
    return Anliegen(text=text, geschlecht=geschlecht)


# Selbst formulierte Beispiele. Kein Text nennt eine Fachrichtung, einen Standort oder ein Wort
# aus ROUTINE_VERBOTEN (per Test abgesichert).
ANLIEGEN: dict[str, tuple[Anliegen, ...]] = {
    "KARD": (
        _a("Ich habe seit einigen Wochen immer wieder Herzstolpern und Herzrasen, vor allem abends in Ruhe."),
        _a(
            "Beim Treppensteigen bekomme ich ein Druckgefühl hinter dem Brustbein, das nach ein paar Minuten Pause wieder weggeht."
        ),
        _a(
            "Mein Blutdruck ist zu Hause trotz Tabletten oft zu hoch, dazu habe ich häufig starkes Herzklopfen."
        ),
    ),
    "ORTH": (
        _a("Mein rechtes Knie schmerzt seit Wochen nach dem Joggen und wird abends dick."),
        _a(
            "Ich kann den linken Arm kaum noch über den Kopf heben, die Schulter schmerzt bei jeder Bewegung."
        ),
        _a(
            "Meine Hüfte tut beim Gehen weh, morgens brauche ich einige Schritte, bis das Gelenk in Gang kommt."
        ),
    ),
    "DERM": (
        _a("Ein Muttermal auf meinem Rücken hat sich verändert, es ist dunkler und unregelmäßiger geworden."),
        _a("Ich habe seit Monaten schuppige, juckende Stellen an den Ellenbogen und am Haaransatz."),
        _a("Ich habe seit längerem entzündete Pickel im Gesicht und am Rücken, Cremes haben nicht geholfen."),
    ),
    "NEUR": (
        _a(
            "Ich habe mehrmals im Monat halbseitige, pochende Kopfschmerzen, davor flimmert es mir vor den Augen."
        ),
        _a("Meine Füße kribbeln seit Monaten und fühlen sich taub an, wie eingeschlafen."),
        _a("Meine rechte Hand zittert seit einiger Zeit, vor allem wenn sie ruhig auf dem Tisch liegt."),
    ),
    "GAST": (
        _a("Ich habe fast täglich Sodbrennen und saures Aufstoßen, besonders nachts im Liegen."),
        _a("Ich habe seit Monaten abwechselnd Durchfall und Verstopfung mit Bauchkrämpfen."),
        _a("Ich möchte eine Darmspiegelung zur Vorsorge machen lassen."),
    ),
    "GYN": (
        _a("Meine Regelblutung kommt seit einem halben Jahr sehr unregelmäßig.", "w"),
        _a("Ich möchte die jährliche Krebsvorsorge mit Abstrich machen lassen.", "w"),
        _a("Ich habe starke Hitzewallungen und schlafe schlecht, ich vermute die Wechseljahre.", "w"),
    ),
    "URO": (
        _a(
            "Ich muss nachts mehrmals zum Wasserlassen aufstehen und der Harnstrahl ist deutlich schwächer geworden.",
            "m",
        ),
        _a("Ich möchte die Vorsorgeuntersuchung der Prostata machen lassen.", "m"),
        _a(
            "Ich hatte schon zweimal Nierensteine und möchte kontrollieren lassen, ob sich neue gebildet haben."
        ),
    ),
    "HAUS": (
        _a("Ich bin seit zwei Wochen erkältet, der Husten und der Schnupfen gehen einfach nicht weg."),
        _a(
            "Ich möchte einen allgemeinen Gesundheits-Check machen lassen und meinen Impfpass durchsehen lassen."
        ),
        _a(
            "Ich brauche ein Folgerezept für meine Dauermedikamente und möchte die Blutwerte kontrollieren lassen."
        ),
    ),
}

WARNZEICHEN: dict[str, tuple[str, ...]] = {
    "KARD": (
        "Seit gestern ist das Engegefühl in der Brust auch in Ruhe da und zieht in den linken Arm.",
        "In den letzten Tagen bin ich zweimal kurz ohnmächtig geworden, direkt davor hatte ich Herzrasen.",
    ),
    "ORTH": (
        "Seit einem Sturz gestern ist das Gelenk stark geschwollen und ich kann es nicht mehr belasten.",
        "Seit heute früh ist das Gelenk blockiert und lässt sich gar nicht mehr bewegen.",
    ),
    "DERM": (
        "Die Stelle blutet seit ein paar Tagen von selbst und ist in kurzer Zeit deutlich größer geworden.",
        "Seit zwei Tagen breitet sich die Hautveränderung rasch über den ganzen Körper aus und es bilden sich Blasen.",
    ),
    "NEUR": (
        "Seit heute Morgen hängt außerdem ein Mundwinkel herunter und das Sprechen fällt mir schwer.",
        "Seit gestern sehe ich Doppelbilder und der rechte Arm ist plötzlich taub.",
    ),
    "GAST": (
        "Seit drei Tagen habe ich außerdem Blut im Stuhl.",
        "Seit gestern ist der Stuhl schwarz wie Teer und ich fühle mich sehr schwach.",
    ),
    "GYN": (
        "Seit gestern habe ich eine sehr starke Blutung außerhalb der Regel und heftige Schmerzen im Unterbauch.",
        "Ich habe einen Knoten in der Brust getastet, der in kurzer Zeit größer geworden ist.",
    ),
    "URO": (
        "Seit gestern ist der Urin sichtbar blutig.",
        "Seit heute früh kann ich kaum noch Wasser lassen und habe starken Druck im Unterbauch.",
    ),
    "HAUS": (
        "Seit drei Tagen habe ich über 39,5 Grad Fieber, das trotz Fiebermittel nicht sinkt.",
        "Seit gestern habe ich Fieber mit Schüttelfrost und fühle mich von Stunde zu Stunde schlechter.",
    ),
}

# -- Prüfung des Freitexts -------------------------------------------------------------------
# Wortstämme, die eine Fachrichtung beim Namen nennen (auch umgangssprachlich).
_FACH_STAEMME = (
    "kardiolog",
    "orthopäd",
    "dermatolog",
    "neurolog",
    "gastroenterolog",
    "gynäkolog",
    "urolog",
    "allgemeinmedizin",
    "allgemeinarzt",
    "allgemeinärzt",
    "hausarzt",
    "hausärzt",
    "hautarzt",
    "hautärzt",
    "frauenarzt",
    "frauenärzt",
    "nervenarzt",
    "nervenärzt",
    "herzspezialist",
    "fachrichtung",
)
# In einer Routine-Anfrage darf kein Wort stehen, das Dringlichkeit behauptet.
ROUTINE_VERBOTEN = ("dringend", "dringlich", "notfall", "sofort", "akut", "eilig", "eilt")


@lru_cache(maxsize=1)
def _code_muster() -> re.Pattern[str]:
    daten = stammdaten()
    codes = sorted(set(daten.fachrichtungen) | set(daten.standorte))
    return re.compile(r"\b(" + "|".join(re.escape(code) for code in codes) + r")\b")


@lru_cache(maxsize=1)
def verbotene_begriffe() -> tuple[str, ...]:
    """Fachrichtungsnamen und -stämme, kleingeschrieben."""
    return tuple(sorted({name.lower() for name in stammdaten().fachrichtungen.values()} | set(_FACH_STAEMME)))


def pruefe_freitext(text: str, fakten: dict[str, Any]) -> str | None:
    """Gibt den Grund zurück, warum der Freitext nicht verwendet wird, oder None, wenn er passt."""
    if not isinstance(text, str) or not text.strip():
        return "leer"
    if len(text) < MIN_FREITEXT:
        return "zu kurz"
    if len(text) > MAX_FREITEXT:
        return "zu lang"
    klein = text.lower()
    for begriff in verbotene_begriffe():
        if begriff in klein:
            return f"nennt Fachrichtung ({begriff})"
    treffer = _code_muster().search(text)
    if treffer:
        return f"nennt Code ({treffer.group(1)})"
    if not fakten.get("warnzeichen"):
        for wort in ROUTINE_VERBOTEN:
            if wort in klein:
                return f"Routine-Anfrage behauptet Dringlichkeit ({wort})"
    # Was im Soll unter `pii` steht, muss wörtlich im Text stehen.
    for feld in ("name", "telefon"):
        if str(fakten.get(feld, "")) not in text:
            return f"{feld} fehlt"
    return None


# -- Freitext aus Bausteinen (Mock und Ersatz) -----------------------------------------------
def baue_freitext(fakten: dict[str, Any]) -> str:
    """Deterministischer Freitext; hängt nur von den übergebenen Fakten ab."""
    kern = fakten["anliegen"]
    if fakten.get("warnzeichen"):
        kern = f"{kern} {fakten['warnzeichen']}"
    name, telefon = fakten["name"], fakten["telefon"]
    region, zeit = fakten["wunschregion"], fakten["zeitwunsch"]
    kanal = fakten["kanal"]
    if kanal == "telefonnotiz":
        person = "Anruferin" if fakten.get("geschlecht") == "w" else "Anrufer"
        return (
            f"Telefonnotiz: {person} {name} bittet um einen Termin. Wörtlich: „{kern}“ "
            f"Wohnt in der Region {region} und möchte möglichst dort behandelt werden. "
            f"Zeitwunsch: {zeit}. Rückruf erbeten unter {telefon}."
        )
    if kanal == "email":
        return (
            f"Betreff: Terminanfrage\n\nGuten Tag,\n\nich bitte um einen Termin. {kern} "
            f"Ich wohne in der Region {region} und würde gern dort zu Ihnen kommen. "
            f"Am besten passt es mir {zeit}. Sie erreichen mich unter {telefon}.\n\n"
            f"Mit freundlichen Grüßen\n{name}"
        )
    return (
        f"Anliegen: {kern} Gewünschte Region: {region}. Terminwunsch: {zeit}. "
        f"Kontakt: {name}, Telefon {telefon}."
    )


class Freitext(BaseModel):
    """Ausgabe des Modells: nur der Wortlaut der Anfrage."""

    model_config = ConfigDict(extra="forbid")

    freitext: str


INSTRUCTION = (
    "Formuliere den Freitext einer Terminanfrage. Die feststehenden Angaben stehen im Datenblock "
    "'fakten'. Halte dich an die Regeln aus dem Systemprompt."
)


@register_mock(AGENT_NAME)
def _mock_gen_termin(req: LLMRequest) -> dict[str, Any]:
    return {"freitext": baue_freitext(json.loads(req.case_data["fakten"]))}


# -- Soll aus den Stammdaten -----------------------------------------------------------------
def soll_standort(fach: str, wunsch_standort: str) -> str:
    """Standortregel aus dem Modulkopf."""
    if fach in stammdaten().standort_fach[wunsch_standort]:
        return wunsch_standort
    return min(_standorte_mit(fach))


def _standorte_mit(fach: str) -> list[str]:
    return sorted(code for code, faecher in stammdaten().standort_fach.items() if fach in faecher)


def _standorte_ohne(fach: str) -> list[str]:
    return sorted(code for code, faecher in stammdaten().standort_fach.items() if fach not in faecher)


class GenTermin(Generator):
    prefix = "TRM"

    async def build(self, index: int, rng: random.Random) -> Entwurf:
        # 1. Fakten und Soll, vollständig aus rng und in fester Reihenfolge.
        dringend = rng.random() < P_DRINGEND
        falscher_standort = rng.random() < P_FALSCHER_STANDORT
        daten = stammdaten()
        faecher = sorted(daten.fachrichtungen)
        if falscher_standort:  # nur Fachrichtungen, die an mindestens einem Standort fehlen
            faecher = [fach for fach in faecher if _standorte_ohne(fach)]
        fach = rng.choice(faecher)
        anliegen = rng.choice(ANLIEGEN[fach])
        warnzeichen = rng.choice(WARNZEICHEN[fach]) if dringend else ""
        wunsch_standort = rng.choice(_standorte_ohne(fach) if falscher_standort else _standorte_mit(fach))
        region = daten.standorte[wunsch_standort]
        kanal = rng.choice(KANAELE)
        zeitwunsch = rng.choice(ZEITWUENSCHE)
        geschlecht = anliegen.geschlecht or rng.choice(("w", "m"))
        geburtsjahr = rng.randint(1940, 2006)
        vorname = rng.choice(VORNAMEN_W if geschlecht == "w" else VORNAMEN_M)
        name = f"{vorname} {rng.choice(NACHNAMEN)}"
        telefon = f"{TELEFON_VORSATZ}{rng.randint(0, 9999):04d}"

        soll = {
            "falltyp": "termin",
            "fachrichtung_code": fach,
            "standort_code": soll_standort(fach, wunsch_standort),
            "dringlichkeit": "dringend" if dringend else "routine",
            "wunsch_standort_code": wunsch_standort,
            "pii": [{"art": "name", "wert": name}, {"art": "telefon", "wert": telefon}],
        }
        marker = [
            m for m, aktiv in (("dringend", dringend), ("falscher_standort", falscher_standort)) if aktiv
        ]
        marker = marker or ["ohne_besonderheit"]

        # 2. Das Modell formuliert nur. Es erfährt weder Fachrichtung noch Standort.
        fakten = {
            "kanal": kanal,
            "anliegen": anliegen.text,
            "warnzeichen": warnzeichen,
            "wunschregion": region,
            "zeitwunsch": zeitwunsch,
            "name": name,
            "telefon": telefon,
            "geschlecht": geschlecht,
        }
        system, version = load_prompt(AGENT_NAME)
        try:
            antwort = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=INSTRUCTION,
                output_model=Freitext,
                prompt_version=version,
                case_data={"fakten": json.dumps(fakten, ensure_ascii=False, sort_keys=True)},
                tier=self.spec.tier or "worker",
                case_id=self.case_id_for(index),
            )
            freitext = antwort.freitext.strip()
        except LLMOutputError:  # keine gültige Ausgabe: wie ein unbrauchbarer Text behandeln
            freitext = ""

        # 3. Schutz gegen Modellabweichung.
        if pruefe_freitext(freitext, fakten) is not None:
            freitext = baue_freitext(fakten)
            marker.append("freitext:ersatz")

        payload = {
            "synthetisch": True,
            "pseudonym": f"SYN-P-T{index:06d}",
            "geburtsjahr": geburtsjahr,
            "geschlecht": geschlecht,
            "kanal": kanal,
            "freitext": freitext,
            "wunschregion": region,
            "zeitwunsch": zeitwunsch,
            "eingang_sim": self.ctx.clock.iso(),
        }
        return Entwurf(case_type="termin", payload=payload, soll=soll, marker=marker)


AGENT = GenTermin
