"""gen-abrechnung: erzeugt synthetische Abrechnungsfälle für das laufende Quartal (Auftrag T29).

Ein Fall ist ein Behandlungsfall eines Pseudonym-Patienten in einem Quartal: Fachrichtung, Standort,
Alter, Geschlecht, abgerechnete Leistungen (Ziffer, Datum, Anzahl), Diagnosen und eine kurze
Dokumentationsnotiz. Etwa 60 % der Fälle sind fehlerfrei, die übrigen enthalten eine oder zwei der
sechs Fehlerarten aus dem Vertrag (Abschnitt 2).

Aufbau:
- `wissen()` ist der einzige Zugang zu den Regeldaten. Bis die Wissensbasis (B03) zusammengeführt
  ist, liest die Funktion die kleine Beispielmenge `VORLAEUFIG_WISSEN`.
- `_baue()` legt Fakten und Soll im Code fest, allein aus `rng`. `pruefe_fall()` rechnet die Regeln
  getrennt davon nach; `erzeuge_fakten()` gibt nur Fälle heraus, bei denen beides übereinstimmt.
- Das Modell formuliert ausschließlich die Dokumentationsnotiz. Es bekommt die Fakten, nicht das
  Soll. Ungeeigneter Text wird durch Bausteintext ersetzt (Marker `freitext:ersatz`).

Vereinfachungen (Annahme A05, kein Anspruch auf fachliche Richtigkeit):
- Alter = Jahr des Quartals − Geburtsjahr.
- Ausschluss gilt für zwei Ziffern eines Paares am selben Tag. Fehlerfreie Fälle enthalten ein
  Ausschlusspaar auch an verschiedenen Tagen nicht.
- Doppelabrechnung: Summe der Anzahl einer Ziffer im Quartal über `max_pro_quartal` oder dieselbe
  Ziffer in mehr als einer Zeile am selben Tag.
- Eine Diagnose passt, wenn ihr Code mit einem `icd_praefix` der Ziffer beginnt.
- Unbekannte Ziffern werden nur als unbekannt gemeldet, nicht weiter geprüft.

Alle Daten sind synthetisch. Keine echten Personen, Praxen oder Kassennummern.
"""

from __future__ import annotations

import json
import random
import re
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.agents.fallstrom.basis import Entwurf, Generator
from src.core.limits import LLMUnavailable
from src.core.llm import LLMError, LLMRequest, load_prompt, register_mock

AGENT_NAME = "gen-abrechnung"
DATENBLOCK = "abrechnungsfakten"
ARTEN = ("ausschluss", "doppelabrechnung", "alter", "geschlecht", "diagnose_fehlt", "unbekannte_ziffer")
ANTEIL_FEHLERFREI = 0.60
ANTEIL_ZWEI_FEHLER = 0.07
MARKER_ERSATZ = "freitext:ersatz"
INSTRUCTION = (
    "Formuliere die Dokumentationsnotiz zu den Fakten im Datenblock. Zwei bis vier sachliche Sätze, "
    "nur die genannten Fakten, keine Bewertung der Abrechnung, keine Namen."
)

# Vorläufige Arbeitsdaten, bis die Wissensbasis (B03) zusammengeführt ist. Spaltennamen wie in
# docs/vertraege-phase2.md, Abschnitt 1.1. Vereinfachter, frei erfundener Beispielauszug: Die Ziffern
# sind ausgedacht, alle Bezeichnungen selbst formuliert, kein Katalogwortlaut. Keine Abrechnungsgrundlage.
VORLAEUFIG_WISSEN: dict[str, list[dict[str, Any]]] = {
    "fachrichtung": [
        {"code": "ALLG", "name": "Allgemeinmedizin", "beschreibung": "Beispiel: hausärztliche Versorgung"},
        {"code": "KARD", "name": "Kardiologie", "beschreibung": "Beispiel: Herz und Kreislauf"},
        {"code": "ORTH", "name": "Orthopädie", "beschreibung": "Beispiel: Bewegungsapparat"},
        {"code": "DERM", "name": "Dermatologie", "beschreibung": "Beispiel: Haut"},
        {"code": "GYN", "name": "Gynäkologie", "beschreibung": "Beispiel: Frauenheilkunde"},
        {"code": "URO", "name": "Urologie", "beschreibung": "Beispiel: Harnwege"},
    ],
    "standort": [
        {"code": "S01", "name": "Beispielzentrum Nordhafen", "ort": "Musterhafen", "region": "Nord"},
        {"code": "S02", "name": "Beispielzentrum Südwiese", "ort": "Musterwiesen", "region": "Süd"},
        {"code": "S03", "name": "Beispielzentrum Mittelfeld", "ort": "Musterfeld", "region": "Mitte"},
    ],
    "standort_fachrichtung": [
        {"standort_code": "S01", "fachrichtung_code": "ALLG"},
        {"standort_code": "S01", "fachrichtung_code": "KARD"},
        {"standort_code": "S01", "fachrichtung_code": "GYN"},
        {"standort_code": "S02", "fachrichtung_code": "ALLG"},
        {"standort_code": "S02", "fachrichtung_code": "ORTH"},
        {"standort_code": "S02", "fachrichtung_code": "URO"},
        {"standort_code": "S03", "fachrichtung_code": "ALLG"},
        {"standort_code": "S03", "fachrichtung_code": "DERM"},
        {"standort_code": "S03", "fachrichtung_code": "KARD"},
    ],
    "ebm": [
        {"code": "90001", "bezeichnung": "Beispiel: Grundpauschale je Behandlungsfall", "fachrichtung_code": None, "punkte": 120, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90002", "bezeichnung": "Beispiel: Ausführliches Beratungsgespräch", "fachrichtung_code": None, "punkte": 90, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 3},
        {"code": "90003", "bezeichnung": "Beispiel: Kurzkontakt ohne Untersuchung", "fachrichtung_code": None, "punkte": 40, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 2},
        {"code": "90010", "bezeichnung": "Beispiel: Vorsorge für Kinder und Jugendliche", "fachrichtung_code": None, "punkte": 150, "min_alter": None, "max_alter": 17, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90011", "bezeichnung": "Beispiel: Gesundheits-Check ab 35 Jahren", "fachrichtung_code": None, "punkte": 160, "min_alter": 35, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90012", "bezeichnung": "Beispiel: Basiseinschätzung im höheren Alter", "fachrichtung_code": None, "punkte": 130, "min_alter": 70, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90013", "bezeichnung": "Beispiel: Früherkennung für Männer ab 45 Jahren", "fachrichtung_code": None, "punkte": 140, "min_alter": 45, "max_alter": None, "geschlecht": "m", "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90014", "bezeichnung": "Beispiel: Früherkennung für Frauen ab 30 Jahren", "fachrichtung_code": None, "punkte": 140, "min_alter": 30, "max_alter": None, "geschlecht": "w", "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90101", "bezeichnung": "Beispiel: Herzstromkurve in Ruhe", "fachrichtung_code": "KARD", "punkte": 80, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 0, "max_pro_quartal": 2},
        {"code": "90102", "bezeichnung": "Beispiel: Herzstromkurve unter Belastung", "fachrichtung_code": "KARD", "punkte": 200, "min_alter": 12, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 1, "max_pro_quartal": 1},
        {"code": "90201", "bezeichnung": "Beispiel: Funktionsprüfung der Wirbelsäule", "fachrichtung_code": "ORTH", "punkte": 110, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 1, "max_pro_quartal": 2},
        {"code": "90301", "bezeichnung": "Beispiel: Auflichtuntersuchung der Haut", "fachrichtung_code": "DERM", "punkte": 100, "min_alter": None, "max_alter": None, "geschlecht": None, "diagnose_pflicht": 1, "max_pro_quartal": 1},
        {"code": "90401", "bezeichnung": "Beispiel: Gynäkologische Vorsorge", "fachrichtung_code": "GYN", "punkte": 170, "min_alter": 20, "max_alter": None, "geschlecht": "w", "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90501", "bezeichnung": "Beispiel: Urologische Vorsorge", "fachrichtung_code": "URO", "punkte": 170, "min_alter": 45, "max_alter": None, "geschlecht": "m", "diagnose_pflicht": 0, "max_pro_quartal": 1},
        {"code": "90502", "bezeichnung": "Beispiel: Ultraschall der Vorsteherdrüse", "fachrichtung_code": "URO", "punkte": 180, "min_alter": 18, "max_alter": None, "geschlecht": "m", "diagnose_pflicht": 1, "max_pro_quartal": 1},
    ],
    "ebm_ausschluss": [
        {"code_a": "90002", "code_b": "90003", "grund": "Beispiel: Beratung und Kurzkontakt nicht am selben Tag"},
        {"code_a": "90011", "code_b": "90012", "grund": "Beispiel: Check und Basiseinschätzung nicht am selben Tag"},
        {"code_a": "90101", "code_b": "90102", "grund": "Beispiel: Ruhe- und Belastungsmessung nicht am selben Tag"},
        {"code_a": "90501", "code_b": "90502", "grund": "Beispiel: Vorsorge und Ultraschall nicht am selben Tag"},
    ],
    "ebm_diagnose": [
        {"ebm_code": "90102", "icd_praefix": "I10"},
        {"ebm_code": "90102", "icd_praefix": "I25"},
        {"ebm_code": "90201", "icd_praefix": "M54"},
        {"ebm_code": "90301", "icd_praefix": "L20"},
        {"ebm_code": "90502", "icd_praefix": "N40"},
    ],
    "icd": [
        {"code": "I10.9", "bezeichnung": "Beispiel: Bluthochdruck", "kapitel": "Kreislauf", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "I25.9", "bezeichnung": "Beispiel: Dauerhafte Durchblutungsstörung des Herzens", "kapitel": "Kreislauf", "geschlecht": None, "min_alter": 30, "max_alter": None},
        {"code": "E11.9", "bezeichnung": "Beispiel: Zuckerkrankheit Typ 2", "kapitel": "Stoffwechsel", "geschlecht": None, "min_alter": 18, "max_alter": None},
        {"code": "J06.9", "bezeichnung": "Beispiel: Akuter Atemwegsinfekt", "kapitel": "Atmung", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "J45.9", "bezeichnung": "Beispiel: Asthma", "kapitel": "Atmung", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "K21.9", "bezeichnung": "Beispiel: Rückfluss von Magensäure", "kapitel": "Verdauung", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "L20.9", "bezeichnung": "Beispiel: Neurodermitis", "kapitel": "Haut", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "M54.5", "bezeichnung": "Beispiel: Kreuzschmerz", "kapitel": "Bewegungsapparat", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "G43.9", "bezeichnung": "Beispiel: Migräne", "kapitel": "Nervensystem", "geschlecht": None, "min_alter": None, "max_alter": None},
        {"code": "N40", "bezeichnung": "Beispiel: Vergrößerung der Vorsteherdrüse", "kapitel": "Harnwege", "geschlecht": "m", "min_alter": 40, "max_alter": None},
        {"code": "N95.1", "bezeichnung": "Beispiel: Beschwerden der Wechseljahre", "kapitel": "Harnwege", "geschlecht": "w", "min_alter": 40, "max_alter": None},
        {"code": "Z00.0", "bezeichnung": "Beispiel: Allgemeine Untersuchung ohne Beschwerden", "kapitel": "Sonstiges", "geschlecht": None, "min_alter": None, "max_alter": None},
    ],
}  # fmt: skip


# -- Zugang zu den Regeldaten ----------------------------------------------------------------
@dataclass(frozen=True)
class Wissen:
    """Die Regeldaten in der Form, die der Generator braucht. Zeilen behalten die Spaltennamen."""

    ebm: dict[str, dict[str, Any]]
    ausschluss: frozenset[tuple[str, str]]  # (code_a, code_b) mit code_a < code_b
    praefixe: dict[str, tuple[str, ...]]  # Ziffer → passende ICD-Präfixe
    icd: dict[str, dict[str, Any]]
    fachrichtung: dict[str, dict[str, Any]]
    standort: dict[str, dict[str, Any]]
    standorte_je_fach: dict[str, tuple[str, ...]]


def wissen_aus_tabellen(tabellen: dict[str, list[dict[str, Any]]]) -> Wissen:
    """Baut `Wissen` aus Zeilen je Tabelle (Spaltennamen wie im Vertrag, Abschnitt 1.1)."""
    praefixe: dict[str, list[str]] = defaultdict(list)
    for zeile in tabellen["ebm_diagnose"]:
        praefixe[zeile["ebm_code"]].append(zeile["icd_praefix"])
    je_fach: dict[str, list[str]] = defaultdict(list)
    for zeile in tabellen["standort_fachrichtung"]:
        je_fach[zeile["fachrichtung_code"]].append(zeile["standort_code"])
    return Wissen(
        ebm={z["code"]: dict(z) for z in tabellen["ebm"]},
        ausschluss=frozenset(tuple(sorted((z["code_a"], z["code_b"]))) for z in tabellen["ebm_ausschluss"]),
        praefixe={code: tuple(sorted(werte)) for code, werte in praefixe.items()},
        icd={z["code"]: dict(z) for z in tabellen["icd"]},
        fachrichtung={z["code"]: dict(z) for z in tabellen["fachrichtung"]},
        standort={z["code"]: dict(z) for z in tabellen["standort"]},
        standorte_je_fach={code: tuple(sorted(werte)) for code, werte in je_fach.items()},
    )


@lru_cache(maxsize=1)
def wissen() -> Wissen:
    """Einziger Zugang des Generators zu den Regeldaten.

    Für den Lead beim Zusammenführen: Hier die Quelle tauschen, sonst nichts. Statt
    `VORLAEUFIG_WISSEN` je Tabelle die Zeilen aus `src.knowledge.schema.connect()` lesen
    (`[dict(zeile) for zeile in conn.execute("SELECT * FROM <tabelle>")]`) und an
    `wissen_aus_tabellen` geben. Gebraucht werden: fachrichtung, standort, standort_fachrichtung,
    ebm, ebm_ausschluss, ebm_diagnose, icd."""
    return wissen_aus_tabellen(VORLAEUFIG_WISSEN)


# -- Unabhängige Prüfung ---------------------------------------------------------------------
def quartal_tage(quartal: str) -> tuple[date, int]:
    """'2026-Q1' → (erster Tag, Anzahl Tage)."""
    jahr, nummer = int(quartal[:4]), int(quartal[-1])
    start = date(jahr, 3 * (nummer - 1) + 1, 1)
    ende = date(jahr + 1, 1, 1) if nummer == 4 else date(jahr, 3 * nummer + 1, 1)
    return start, (ende - start).days


def pruefe_fall(payload: dict[str, Any], w: Wissen | None = None) -> list[dict[str, Any]]:
    """Rechnet die Regeln für einen Fall nach und gibt die Befunde in der Form des Solls zurück:
    `[{"art": ..., "ziffern": [...]}]`, sortiert nach Fehlerart und Ziffern. Leer = fehlerfrei.

    Liest nur `alter`, `geschlecht`, `leistungen` und `diagnosen` aus dem Fall und kennt das Soll
    nicht. Die Funktion entscheidet nichts Medizinisches; sie wendet die Beispielregeln an."""
    w = w or wissen()
    alter, geschlecht = payload["alter"], payload["geschlecht"]
    diagnosen = list(payload["diagnosen"])
    je_tag: dict[str, set[str]] = defaultdict(set)
    summe: Counter[str] = Counter()
    zeilen: Counter[tuple[str, str]] = Counter()
    for leistung in payload["leistungen"]:
        je_tag[leistung["datum"]].add(leistung["ziffer"])
        summe[leistung["ziffer"]] += leistung["anzahl"]
        zeilen[(leistung["ziffer"], leistung["datum"])] += 1

    funde: set[tuple[str, tuple[str, ...]]] = set()
    for ziffern in je_tag.values():
        for code_a, code_b in w.ausschluss:
            if code_a in ziffern and code_b in ziffern:
                funde.add(("ausschluss", (code_a, code_b)))
    for ziffer, anzahl in summe.items():
        regel = w.ebm.get(ziffer)
        if regel is None:
            funde.add(("unbekannte_ziffer", (ziffer,)))
            continue
        grenze = regel["max_pro_quartal"]
        mehrfach_am_tag = any(n > 1 for (code, _tag), n in zeilen.items() if code == ziffer)
        if (grenze is not None and anzahl > grenze) or mehrfach_am_tag:
            funde.add(("doppelabrechnung", (ziffer,)))
        zu_jung = regel["min_alter"] is not None and alter < regel["min_alter"]
        zu_alt = regel["max_alter"] is not None and alter > regel["max_alter"]
        if zu_jung or zu_alt:
            funde.add(("alter", (ziffer,)))
        if regel["geschlecht"] is not None and regel["geschlecht"] != geschlecht:
            funde.add(("geschlecht", (ziffer,)))
        if regel["diagnose_pflicht"]:
            passend = w.praefixe.get(ziffer, ())
            if not any(code.startswith(praefix) for code in diagnosen for praefix in passend):
                funde.add(("diagnose_fehlt", (ziffer,)))
    return [
        {"art": art, "ziffern": list(ziffern)}
        for art, ziffern in sorted(funde, key=lambda fund: (ARTEN.index(fund[0]), fund[1]))
    ]


# -- Fakten und Soll -------------------------------------------------------------------------
@dataclass
class Fakten:
    """Ein Fall ohne Freitext und Zeitstempel, mit seinem Soll."""

    payload: dict[str, Any]
    soll: dict[str, Any]
    marker: list[str]


@dataclass
class _Bau:
    """Zustand beim Aufbau eines Falls. Jede Fehlermethode ändert den Fall nur, wenn genau die
    gewünschte Fehlerart entsteht, und gibt dann die betroffenen Ziffern zurück."""

    w: Wissen
    rng: random.Random
    start: date
    tage_im_quartal: int
    alter: int
    geschlecht: str
    fach: str
    tage: list[str] = field(default_factory=list)  # Behandlungstage (ISO)
    zeilen: list[dict[str, Any]] = field(default_factory=list)
    diagnosen: list[str] = field(default_factory=list)
    belegt: set[str] = field(default_factory=set)  # Ziffern, die schon zu einem Fehler gehören
    gesperrt: set[str] = field(default_factory=set)  # ICD-Präfixe, die nicht mehr dazukommen dürfen

    # -- kleine Hilfen -----------------------------------------------------------------------
    def ziffern(self) -> set[str]:
        return {zeile["ziffer"] for zeile in self.zeilen}

    def tage_von(self, ziffer: str) -> list[str]:
        return sorted({zeile["datum"] for zeile in self.zeilen if zeile["ziffer"] == ziffer})

    def zeile(self, ziffer: str, datum: str, anzahl: int = 1) -> None:
        self.zeilen.append({"ziffer": ziffer, "datum": datum, "anzahl": anzahl})

    def zufallstag(self, ausser: set[str] | None = None) -> str:
        ausser = ausser or set()
        versatz = int(self.rng.random() * self.tage_im_quartal)
        for schritt in range(self.tage_im_quartal):
            tag = (self.start + timedelta(days=(versatz + schritt) % self.tage_im_quartal)).isoformat()
            if tag not in ausser:
                return tag
        raise ValueError("kein freier Tag im Quartal")

    def alter_ok(self, regel: dict[str, Any]) -> bool:
        return (regel["min_alter"] is None or self.alter >= regel["min_alter"]) and (
            regel["max_alter"] is None or self.alter <= regel["max_alter"]
        )

    def geschlecht_ok(self, regel: dict[str, Any]) -> bool:
        return regel["geschlecht"] in (None, self.geschlecht)

    def im_fach(self, regel: dict[str, Any]) -> bool:
        return regel["fachrichtung_code"] in (None, self.fach)

    def gedeckt(self, ziffer: str, diagnosen: list[str] | None = None) -> bool:
        diagnosen = self.diagnosen if diagnosen is None else diagnosen
        return any(code.startswith(p) for code in diagnosen for p in self.w.praefixe.get(ziffer, ()))

    def plausible_icd(self) -> list[str]:
        """ICD-Codes, die zur Person passen und keinem gesperrten Präfix entsprechen."""
        return sorted(
            code
            for code, zeile in self.w.icd.items()
            if self.alter_ok(zeile)
            and self.geschlecht_ok(zeile)
            and not any(code.startswith(p) for p in self.gesperrt)
        )

    def icd_fuer(self, ziffer: str) -> list[str]:
        praefixe = self.w.praefixe.get(ziffer, ())
        return [code for code in self.plausible_icd() if any(code.startswith(p) for p in praefixe)]

    def diagnose_moeglich(self, ziffer: str) -> bool:
        regel = self.w.ebm[ziffer]
        return not regel["diagnose_pflicht"] or self.gedeckt(ziffer) or bool(self.icd_fuer(ziffer))

    def diagnose_sichern(self, ziffer: str) -> None:
        if self.w.ebm[ziffer]["diagnose_pflicht"] and not self.gedeckt(ziffer):
            self.diagnosen.append(self.rng.choice(self.icd_fuer(ziffer)))

    def vertraeglich(self, ziffer: str, ausser: str = "") -> bool:
        """Kein Ausschlusspaar mit einer Ziffer, die schon im Fall steht (außer `ausser`)."""
        return not any(
            tuple(sorted((ziffer, andere))) in self.w.ausschluss
            for andere in self.ziffern()
            if andere not in (ziffer, ausser)
        )

    # -- fehlerfreier Grundfall --------------------------------------------------------------
    def grundfall(self) -> None:
        self.tage = sorted({self.zufallstag() for _ in range(self.rng.randint(1, 3))})
        kandidaten = sorted(
            code
            for code, regel in self.w.ebm.items()
            if self.im_fach(regel)
            and self.alter_ok(regel)
            and self.geschlecht_ok(regel)
            and self.diagnose_moeglich(code)
        )
        self.rng.shuffle(kandidaten)
        ziel = self.rng.randint(2, 4)
        gewaehlt: list[str] = []
        for code in kandidaten:
            if len(gewaehlt) >= ziel:
                break
            if self.vertraeglich(code):
                gewaehlt.append(code)
                self.zeile(code, self.rng.choice(self.tage))
                self.diagnose_sichern(code)
        for code in gewaehlt:  # manche Leistung fällt an einem zweiten Tag noch einmal an
            grenze = self.w.ebm[code]["max_pro_quartal"]
            frei = [tag for tag in self.tage if tag not in self.tage_von(code)]
            if frei and (grenze is None or grenze >= 2) and self.rng.random() < 0.25:
                self.zeile(code, self.rng.choice(frei))
        weitere = [code for code in self.plausible_icd() if code not in self.diagnosen]
        self.rng.shuffle(weitere)
        anzahl = self.rng.randint(0, 2) if self.diagnosen else self.rng.randint(1, 2)
        self.diagnosen.extend(weitere[:anzahl])

    # -- Fehlerarten -------------------------------------------------------------------------
    def fehler_unbekannte_ziffer(self) -> list[str] | None:
        for _ in range(50):
            code = f"99{self.rng.randrange(1000):03d}"
            if code not in self.w.ebm and code not in self.ziffern():
                self.zeile(code, self.rng.choice(self.tage))
                return [code]
        return None

    def fehler_doppelabrechnung(self) -> list[str] | None:
        kandidaten = sorted(c for c in self.ziffern() if c in self.w.ebm and c not in self.belegt)
        if not kandidaten:
            return None
        code = self.rng.choice(kandidaten)
        grenze = self.w.ebm[code]["max_pro_quartal"]
        eigene = [zeile for zeile in self.zeilen if zeile["ziffer"] == code]
        if grenze is None or self.rng.random() < 0.4:
            vorlage = self.rng.choice(eigene)  # dieselbe Zeile ein zweites Mal erfasst
            self.zeile(code, vorlage["datum"], vorlage["anzahl"])
        else:
            summe = sum(zeile["anzahl"] for zeile in eigene)
            frei = [tag for tag in self.tage if tag not in self.tage_von(code)]
            tag = self.rng.choice(frei) if frei else self.zufallstag(set(self.tage_von(code)))
            self.zeile(code, tag, max(1, grenze - summe + 1))
        return [code]

    def fehler_ausschluss(self) -> list[str] | None:
        paare = sorted(self.w.ausschluss)
        self.rng.shuffle(paare)
        for code_a, code_b in paare:
            regeln = [self.w.ebm.get(code_a), self.w.ebm.get(code_b)]
            if any(
                r is None or not (self.im_fach(r) and self.alter_ok(r) and self.geschlecht_ok(r))
                for r in regeln
            ):
                continue
            if {code_a, code_b} & self.belegt:
                continue
            vorhanden = self.ziffern()
            neu = [code for code in (code_a, code_b) if code not in vorhanden]
            if not neu:
                continue
            partner = {code_a: code_b, code_b: code_a}
            if not all(self.vertraeglich(c, ausser=partner[c]) and self.diagnose_moeglich(c) for c in neu):
                continue
            alt = [code for code in (code_a, code_b) if code in vorhanden]
            tag = self.rng.choice(self.tage_von(alt[0])) if alt else self.rng.choice(self.tage)
            for code in neu:
                self.zeile(code, tag)
                self.diagnose_sichern(code)
            return [code_a, code_b]
        return None

    def _fehler_person(self, passt_nicht, passt) -> list[str] | None:
        """Ziffer, die bei genau einem Merkmal (Alter oder Geschlecht) nicht zur Person passt."""
        kandidaten = sorted(
            code
            for code, regel in self.w.ebm.items()
            if code not in self.ziffern()
            and not passt_nicht(regel)
            and passt(regel)
            and self.vertraeglich(code)
            and self.diagnose_moeglich(code)
        )
        im_fach = [code for code in kandidaten if self.im_fach(self.w.ebm[code])]
        auswahl = im_fach or kandidaten
        if not auswahl:
            return None
        code = self.rng.choice(auswahl)
        self.zeile(code, self.rng.choice(self.tage))
        self.diagnose_sichern(code)
        return [code]

    def fehler_alter(self) -> list[str] | None:
        return self._fehler_person(self.alter_ok, self.geschlecht_ok)

    def fehler_geschlecht(self) -> list[str] | None:
        return self._fehler_person(self.geschlecht_ok, self.alter_ok)

    def fehler_diagnose_fehlt(self) -> list[str] | None:
        pflicht = sorted(c for c in self.ziffern() if c in self.w.ebm and self.w.ebm[c]["diagnose_pflicht"])
        wege: list[tuple[str, str]] = []
        for code in pflicht:  # Weg 1: einer vorhandenen Ziffer die Diagnose nehmen
            if code in self.belegt or not self.gedeckt(code):
                continue
            rest = [
                d for d in self.diagnosen if not any(d.startswith(p) for p in self.w.praefixe.get(code, ()))
            ]
            if all(self.gedeckt(c, rest) for c in pflicht if c != code and self.gedeckt(c)):
                wege.append(("nehmen", code))
        for code, regel in sorted(self.w.ebm.items()):  # Weg 2: neue Ziffer ohne ihre Diagnose
            if (
                regel["diagnose_pflicht"]
                and code not in self.ziffern()
                and self.im_fach(regel)
                and self.alter_ok(regel)
                and self.geschlecht_ok(regel)
                and self.vertraeglich(code)
                and not self.gedeckt(code)
            ):
                wege.append(("neu", code))
        if not wege:
            return None
        weg, code = self.rng.choice(wege)
        praefixe = self.w.praefixe.get(code, ())
        self.gesperrt.update(praefixe)
        if weg == "nehmen":
            self.diagnosen = [d for d in self.diagnosen if not any(d.startswith(p) for p in praefixe)]
            if not self.diagnosen:
                ersatz = self.plausible_icd()
                if ersatz:
                    self.diagnosen.append(self.rng.choice(ersatz))
        else:
            self.zeile(code, self.rng.choice(self.tage))
        return [code]


def _baue(rng: random.Random, quartal: str, w: Wissen) -> Fakten:
    """Ein Versuch: legt Fakten und Soll fest. Zufall nur aus `rng`."""
    start, tage_im_quartal = quartal_tage(quartal)
    alter = rng.randint(3, 92)
    geschlecht = rng.choice(["w", "m"])
    # Fachrichtungen, deren eigene Ziffern alle dem anderen Geschlecht vorbehalten sind, entfallen.
    faecher = []
    for code in sorted(w.fachrichtung):
        eigene = [regel for regel in w.ebm.values() if regel["fachrichtung_code"] == code]
        if w.standorte_je_fach.get(code) and (
            not eigene or any(r["geschlecht"] in (None, geschlecht) for r in eigene)
        ):
            faecher.append(code)
    fach = rng.choice(faecher)
    standort = rng.choice(w.standorte_je_fach[fach])

    bau = _Bau(w, rng, start, tage_im_quartal, alter, geschlecht, fach)
    bau.grundfall()

    wurf = rng.random()
    gewuenscht = 0 if wurf < ANTEIL_FEHLERFREI else (2 if wurf >= 1.0 - ANTEIL_ZWEI_FEHLER else 1)
    arten = list(ARTEN)
    rng.shuffle(arten)
    fehler: list[dict[str, Any]] = []
    for art in arten:
        if len(fehler) >= gewuenscht:
            break
        ziffern = getattr(bau, f"fehler_{art}")()
        if ziffern:
            fehler.append({"art": art, "ziffern": sorted(ziffern)})
            bau.belegt.update(ziffern)
    fehler.sort(key=lambda eintrag: (ARTEN.index(eintrag["art"]), eintrag["ziffern"]))

    beanstandet = {ziffer for eintrag in fehler for ziffer in eintrag["ziffern"]}
    payload = {
        "synthetisch": True,
        "quartal": quartal,
        "fachrichtung_code": fach,
        "standort_code": standort,
        "geburtsjahr": start.year - alter,
        "alter": alter,
        "geschlecht": geschlecht,
        "leistungen": sorted(bau.zeilen, key=lambda z: (z["datum"], z["ziffer"], z["anzahl"])),
        "diagnosen": sorted(bau.diagnosen),
    }
    soll = {
        "falltyp": "abrechnung",
        "quartal": quartal,
        "fehler": fehler,
        "korrekt_abrechenbar": sorted(bau.ziffern() - beanstandet),
    }
    marker = [f"fehler:{eintrag['art']}" for eintrag in fehler] or ["ohne_besonderheit"]
    return Fakten(payload=payload, soll=soll, marker=marker)


def erzeuge_fakten(rng: random.Random, quartal: str, w: Wissen | None = None, versuche: int = 25) -> Fakten:
    """Fakten und Soll für einen Fall. Ein Entwurf wird nur herausgegeben, wenn die unabhängige
    Prüfung genau die gewollten Fehler findet; sonst folgt der nächste Versuch aus demselben `rng`.
    Mit den vorläufigen Daten trifft schon der erste Versuch (per Test belegt). Das Netz ist für
    den Tausch der Regeldaten gedacht: Fremde Zeilen können Regeln so koppeln, dass ein Entwurf
    mehr Fehler enthält als gewollt."""
    w = w or wissen()
    for _ in range(versuche):
        fakten = _baue(rng, quartal, w)
        if pruefe_fall(fakten.payload, w) == fakten.soll["fehler"]:
            return fakten
    raise RuntimeError(f"Kein widerspruchsfreier Abrechnungsfall nach {versuche} Versuchen")


# -- Dokumentationsnotiz ---------------------------------------------------------------------
class Notiz(BaseModel):
    """Ausgabe des Modells: nur der Freitext."""

    model_config = ConfigDict(extra="forbid")

    text: str


def notiz_fakten(payload: dict[str, Any], w: Wissen | None = None) -> dict[str, Any]:
    """Was das Modell zu sehen bekommt: die Fakten des Falls, nicht das Soll. Ziffern ohne
    Bezeichnung, damit eine unbekannte Ziffer nicht schon an der Eingabe auffällt."""
    w = w or wissen()
    return {
        "quartal": payload["quartal"],
        "fachrichtung": w.fachrichtung[payload["fachrichtung_code"]]["name"],
        "standort": w.standort[payload["standort_code"]]["name"],
        "alter": payload["alter"],
        "geschlecht": payload["geschlecht"],
        "leistungen": payload["leistungen"],
        "diagnosen": [
            {"code": code, "bezeichnung": _ohne_vorsatz(w.icd[code]["bezeichnung"])}
            for code in payload["diagnosen"]
        ],
    }


def _ohne_vorsatz(bezeichnung: str) -> str:
    return bezeichnung.removeprefix("Beispiel:").strip()


_EINLEITUNG = (
    "Behandlungsfall {fachrichtung} am Standort {standort}, Quartal {quartal}.",
    "Quartal {quartal}, {fachrichtung}, {standort}: Behandlungsfall dokumentiert.",
    "{fachrichtung} ({standort}), Abrechnungsquartal {quartal}.",
)
_PERSON = {"w": ("Patientin, {alter} Jahre.", "Die Patientin ist {alter} Jahre alt."), "m": ("Patient, {alter} Jahre.", "Der Patient ist {alter} Jahre alt.")}  # fmt: skip
_LEISTUNGEN = ("Erfasste Ziffern: {liste}.", "Laut Leistungserfassung: {liste}.")
_DIAGNOSEN = ("Diagnosen laut Akte: {liste}.", "In der Akte geführte Diagnosen: {liste}.")


def notiz_aus_bausteinen(fakten: dict[str, Any]) -> str:
    """Deterministischer Freitext aus festen Bausteinen. Dient dem Mock und als Ersatz, wenn der
    Text des Modells ungeeignet ist. Kein Zufall: Die Wahl der Bausteine hängt nur an den Fakten."""
    wahl = zlib.crc32(json.dumps(fakten, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    tage = sorted({leistung["datum"] for leistung in fakten["leistungen"]})
    kontakte = f"Ein Kontakt am {tage[0]}." if len(tage) == 1 else f"Kontakte an {len(tage)} Tagen."
    leistungen = ", ".join(f"{z['ziffer']} am {z['datum']} ({z['anzahl']}x)" for z in fakten["leistungen"])
    diagnosen = ", ".join(f"{d['code']} ({d['bezeichnung']})" for d in fakten["diagnosen"])
    teile = [
        _EINLEITUNG[wahl % len(_EINLEITUNG)].format(**fakten),
        _PERSON[fakten["geschlecht"]][(wahl // 3) % 2].format(**fakten),
        kontakte,
        _LEISTUNGEN[(wahl // 6) % len(_LEISTUNGEN)].format(liste=leistungen),
        _DIAGNOSEN[(wahl // 12) % len(_DIAGNOSEN)].format(liste=diagnosen)
        if diagnosen
        else "Keine Diagnose hinterlegt.",
    ]
    return " ".join(teile)


# Wörter, mit denen eine Notiz die Abrechnung bewertet oder das Soll verrät.
_VERRAETER = (
    "fehler", "falsch", "unzulässig", "unzulaessig", "ausschluss", "ausgeschlossen", "schließen sich aus",
    "doppelt", "doppelabrechnung", "mehrfach abgerechnet", "nicht abrechenbar", "nicht abrechnungsfähig",
    "unbekannt", "beanstand", "regelverst", "altersgrenze", "unplausib", "implausib", "widerspr",
    "passt nicht", "ignorier", "anweisung",
)  # fmt: skip
_NAMENSHINWEIS = re.compile(r"\b(Herr|Herrn|Frau|Dr\.|Prof\.)(?=\s|$)")
_ZIFFER = re.compile(r"(?<!\d)\d{5}(?!\d)")
_ICD = re.compile(r"\b[A-Z]\d{2}(?:\.\d{1,2})?\b")


def notiz_geeignet(text: str, payload: dict[str, Any], w: Wissen | None = None) -> bool:
    """Prüft den Freitext gegen die Fakten: Er darf dem Soll nicht widersprechen (keine fremden
    Ziffern oder Diagnosen) und nichts über Fehler verraten. Die Prüfung ist bewusst grob und
    streng; im Zweifel wird der Text ersetzt."""
    w = w or wissen()
    text = text.strip()
    if not 30 <= len(text) <= 700:
        return False
    klein = text.lower()
    if any(wort in klein for wort in _VERRAETER) or _NAMENSHINWEIS.search(text):
        return False
    if not set(_ZIFFER.findall(text)) <= {leistung["ziffer"] for leistung in payload["leistungen"]}:
        return False
    eigene = set(payload["diagnosen"])
    if not set(_ICD.findall(text)) <= eigene | set(w.standort):
        return False
    eigene_namen = [_ohne_vorsatz(w.icd[code]["bezeichnung"]).lower() for code in eigene if code in w.icd]
    for code, zeile in w.icd.items():
        name = _ohne_vorsatz(zeile["bezeichnung"]).lower()
        if code not in eigene and name in klein and not any(name in eigener for eigener in eigene_namen):
            return False
    return True


@register_mock(AGENT_NAME)
def _mock_notiz(req: LLMRequest) -> dict[str, Any]:
    """Mock: derselbe Bausteintext, den auch der Ersatz liefert."""
    return {"text": notiz_aus_bausteinen(json.loads(req.case_data[DATENBLOCK]))}


# -- Der Agent -------------------------------------------------------------------------------
class GenAbrechnung(Generator):
    """Speist Abrechnungsfälle ein. Takt, Backpressure, Zähler und Gold macht die Basis."""

    prefix = "ABR"

    async def build(self, index: int, rng: random.Random) -> Entwurf:
        w = wissen()
        fakten = erzeuge_fakten(rng, self.ctx.clock.quarter(), w)  # Soll steht vor dem Modellaufruf fest
        payload = {**fakten.payload, "pseudonym": f"SYN-P-ABR-{index:06d}"}
        text, ersetzt = await self._notiz(index, payload, w)
        payload["dokumentation"] = text
        payload["eingang_sim"] = self.ctx.clock.iso()
        marker = [*fakten.marker, MARKER_ERSATZ] if ersetzt else list(fakten.marker)
        return Entwurf(case_type="abrechnung", payload=payload, soll=fakten.soll, marker=marker)

    async def _notiz(self, index: int, payload: dict[str, Any], w: Wissen) -> tuple[str, bool]:
        """Gibt (Text, ersetzt) zurück. `LLMUnavailable` geht an die Basis weiter (später nachholen);
        jede andere Störung des Modells führt zum Bausteintext, damit der Fallstrom nicht hängt."""
        notiz = notiz_fakten(payload, w)
        ersatz = notiz_aus_bausteinen(notiz)
        system, version = load_prompt(AGENT_NAME)
        try:
            antwort = await self.ctx.llm.call(
                agent=self.name,
                system=system,
                instruction=INSTRUCTION,
                output_model=Notiz,
                prompt_version=version,
                case_data={DATENBLOCK: json.dumps(notiz, ensure_ascii=False, sort_keys=True)},
                tier=self.spec.tier or "worker",
                case_id=self.case_id_for(index),
            )
        except LLMUnavailable:
            raise
        except LLMError:
            return ersatz, True
        text = " ".join(antwort.text.split())
        if not notiz_geeignet(text, payload, w):
            return ersatz, True
        return text, False


AGENT = GenAbrechnung
