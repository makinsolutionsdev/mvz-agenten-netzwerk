"""gen-abrechnung: erzeugt synthetische Abrechnungsfälle für das Vorquartal der simulierten Uhr (Auftrag T29).

Ein Fall ist ein Behandlungsfall eines Pseudonym-Patienten in einem Quartal: Fachrichtung, Standort,
Alter, Geschlecht, abgerechnete Leistungen (Ziffer, Datum, Anzahl), Diagnosen und eine kurze
Dokumentationsnotiz. Etwa 60 % der Fälle sind fehlerfrei, die übrigen enthalten eine oder zwei der
sechs Fehlerarten aus dem Vertrag (Abschnitt 2).

Aufbau:
- `wissen()` ist der einzige Zugang zu den Regeldaten. Die Funktion liest einmal je Prozess aus der
  Wissensbasis (`src.knowledge.schema.connect()`). Im Modul selbst stehen nur die absichtlich
  unbekannten Ziffern für `fehler:unbekannte_ziffer`.
- `_baue()` legt Fakten und Soll im Code fest, allein aus `rng`. `pruefe_fall()` rechnet die Regeln
  getrennt davon nach; `erzeuge_fakten()` gibt nur Fälle heraus, bei denen beides übereinstimmt.
- Das Modell formuliert ausschließlich die Dokumentationsnotiz. Es bekommt die Fakten, nicht das
  Soll. Ungeeigneter Text wird durch Bausteintext ersetzt (Marker `freitext:ersatz`).

Vereinfachungen (Annahme A05, kein Anspruch auf fachliche Richtigkeit):
- Alter = Jahr des Quartals − Geburtsjahr.
- Abgerechnet wird das abgeschlossene Vorquartal; Leistungstage liegen in dessen ersten 90 Tagen. So
  liegt keine Leistung nach dem Eingang, und Fall n hängt nur in den Zeitfeldern am Quartal.
- Ausschluss gilt je Behandlungstag (Vertrag, Nachtrag). Der Generator setzt ein Ausschlusspaar nur
  als Fehler ein; ein Paar an zwei verschiedenen Tagen (zulässig) kommt in seinen Fällen nicht vor.
- Jede Ziffer eines Falls gehört zur Fachrichtung des Falls oder ist fachübergreifend, auch die
  fehlerhaften. Jede Diagnose passt zu Alter und Geschlecht der Person.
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
from src.knowledge.schema import connect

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

# Absichtlich unbekannte Ziffern für `fehler:unbekannte_ziffer`. Keine davon steht in der Wissensbasis
# (per Test abgesichert); `fehler_unbekannte_ziffer` prüft das zusätzlich bei jeder Verwendung.
UNBEKANNTE_ZIFFERN: tuple[str, ...] = (
    "99001", "99007", "99013", "99104", "99118", "99226", "99305", "99342", "99417", "99560", "99731", "99899",
)  # fmt: skip
TABELLEN = (
    ("fachrichtung", "code"),
    ("standort", "code"),
    ("standort_fachrichtung", "standort_code, fachrichtung_code"),
    ("ebm", "code"),
    ("ebm_ausschluss", "code_a, code_b"),
    ("ebm_diagnose", "ebm_code, icd_praefix"),
    ("icd", "code"),
)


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
    """Einziger Zugang des Generators zu den Regeldaten: liest die Wissensbasis einmal je Prozess.
    Jede Tabelle wird nach ihrem Schlüssel sortiert gelesen, damit die Zufallsfolge nicht an der
    Reihenfolge der Quelldateien hängt."""
    conn = connect()
    tabellen = {}
    for tabelle, schluessel in TABELLEN:
        cursor = conn.execute(f"SELECT * FROM {tabelle} ORDER BY {schluessel}")  # noqa: S608 - feste Namen
        spalten = [spalte[0] for spalte in cursor.description]
        tabellen[tabelle] = [dict(zip(spalten, zeile, strict=True)) for zeile in cursor.fetchall()]
    return wissen_aus_tabellen(tabellen)


# -- Unabhängige Prüfung ---------------------------------------------------------------------
def quartal_tage(quartal: str) -> tuple[date, int]:
    """'2026-Q1' → (erster Tag, Anzahl Tage)."""
    jahr, nummer = int(quartal[:4]), int(quartal[-1])
    start = date(jahr, 3 * (nummer - 1) + 1, 1)
    ende = date(jahr + 1, 1, 1) if nummer == 4 else date(jahr, 3 * nummer + 1, 1)
    return start, (ende - start).days


# Leistungstage liegen in den ersten 90 Tagen des abgerechneten Quartals. 90 ist die Länge des kürzesten
# Quartals; mit einem festen Fenster hängt Fall n nicht daran, wie lang das Quartal gerade ist (B13-7).
# Die letzten ein bis zwei Tage längerer Quartale kommen deshalb in keinem Fall vor.
FENSTER_TAGE = 90


def vorquartal(quartal: str) -> str:
    """'2026-Q1' → '2025-Q4'. Abgerechnet wird das abgeschlossene Quartal vor dem der Uhr: So liegt
    kein Leistungstag nach dem Eingang des Falls (B13-3)."""
    jahr, nummer = int(quartal[:4]), int(quartal[-1])
    return f"{jahr - 1}-Q4" if nummer == 1 else f"{jahr}-Q{nummer - 1}"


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
        frei = [c for c in UNBEKANNTE_ZIFFERN if c not in self.w.ebm and c not in self.ziffern()]
        if not frei:
            return None
        code = self.rng.choice(frei)
        self.zeile(code, self.rng.choice(self.tage))
        return [code]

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
            and self.im_fach(regel)
            and not passt_nicht(regel)
            and passt(regel)
            and self.vertraeglich(code)
            and self.diagnose_moeglich(code)
        )
        if not kandidaten:
            return None
        code = self.rng.choice(kandidaten)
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


def _faecher(w: Wissen, alter: int, geschlecht: str, geplant: list[str]) -> list[str]:
    """Fachrichtungen, die für die Person in Frage kommen. Üblich: Fächer, deren eigene Ziffern nicht
    alle dem anderen Geschlecht vorbehalten sind. Ist ein Geschlechts- oder Altersfehler geplant,
    kommen nur Fächer in Frage, in denen es eine dafür geeignete Ziffer gibt (eigene oder
    fachübergreifende). So gehört auch die fehlerhafte Ziffer zur Fachrichtung des Falls."""

    def alter_ok(regel: dict[str, Any]) -> bool:
        return (regel["min_alter"] is None or alter >= regel["min_alter"]) and (
            regel["max_alter"] is None or alter <= regel["max_alter"]
        )

    ueblich, fremdes_geschlecht, fremdes_alter = [], [], []
    for code in sorted(w.fachrichtung):
        if not w.standorte_je_fach.get(code):
            continue
        eigene = [regel for regel in w.ebm.values() if regel["fachrichtung_code"] == code]
        nutzbar = [regel for regel in w.ebm.values() if regel["fachrichtung_code"] in (None, code)]
        if any(regel["geschlecht"] not in (None, geschlecht) and alter_ok(regel) for regel in nutzbar):
            fremdes_geschlecht.append(code)
        if not eigene or any(regel["geschlecht"] in (None, geschlecht) for regel in eigene):
            ueblich.append(code)
            passend = [regel for regel in nutzbar if regel["geschlecht"] in (None, geschlecht)]
            if any(not alter_ok(regel) and not regel["diagnose_pflicht"] for regel in passend):
                fremdes_alter.append(code)
    if "geschlecht" in geplant and fremdes_geschlecht:
        return fremdes_geschlecht
    if "alter" in geplant and fremdes_alter:
        return fremdes_alter
    return ueblich


def _baue(rng: random.Random, quartal: str, w: Wissen) -> Fakten:
    """Ein Versuch: legt Fakten und Soll fest. Zufall nur aus `rng`."""
    start, tage_im_quartal = quartal_tage(quartal)[0], FENSTER_TAGE
    alter = rng.randint(3, 92)
    geschlecht = rng.choice(["w", "m"])
    wurf = rng.random()
    gewuenscht = 0 if wurf < ANTEIL_FEHLERFREI else (2 if wurf >= 1.0 - ANTEIL_ZWEI_FEHLER else 1)
    arten = list(ARTEN)
    rng.shuffle(arten)
    fach = rng.choice(_faecher(w, alter, geschlecht, arten[:gewuenscht]))
    standort = rng.choice(w.standorte_je_fach[fach])

    bau = _Bau(w, rng, start, tage_im_quartal, alter, geschlecht, fach)
    bau.grundfall()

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
        # Vertrag (Nachtrag nach Prüfung B13): Jede beanstandete Ziffer fehlt ganz, also beide Ziffern
        # eines Ausschlusspaars und die doppelt abgerechnete Ziffer.
        "korrekt_abrechenbar": sorted(bau.ziffern() - beanstandet),
        "pii": [],  # Abrechnungsfälle tragen nur ein Pseudonym
    }
    marker = [f"fehler:{eintrag['art']}" for eintrag in fehler] or ["ohne_besonderheit"]
    return Fakten(payload=payload, soll=soll, marker=marker)


def erzeuge_fakten(rng: random.Random, quartal: str, w: Wissen | None = None, versuche: int = 25) -> Fakten:
    """Fakten und Soll für einen Fall. Ein Entwurf wird nur herausgegeben, wenn die unabhängige
    Prüfung genau die gewollten Fehler findet; sonst folgt der nächste Versuch aus demselben `rng`.
    Mit dem Stand der Wissensbasis vom 2026-12-17 trifft schon der erste Versuch (per Test belegt).
    Das Netz ist für spätere Änderungen der Regeldaten gedacht: Neue Zeilen können Regeln so koppeln,
    dass ein Entwurf mehr Fehler enthält als gewollt."""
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
            {"code": code, "bezeichnung": _kern(w.icd[code]["bezeichnung"])} for code in payload["diagnosen"]
        ],
    }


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


def _kern(bezeichnung: str) -> str:
    """Bezeichnung aus der Wissensbasis ohne die Kennzeichnung „Beispiel:“ am Anfang."""
    return bezeichnung.strip().removeprefix("Beispiel:").strip()


_WORT = re.compile(r"[a-zäöüß]+")
_MIN_WORT = 6  # kürzere Wörter sind zu allgemein, um eine Diagnose daran zu erkennen
_MIN_KURZ = 4  # Notbehelf für Bezeichnungen ganz ohne langes Wort („Stein in der Niere“)
_ZU_HAEUFIG = 3  # ein Wort, das in so vielen Bezeichnungen steht, kennzeichnet keine einzelne


def _woerter(text: str, ab: int = _MIN_WORT) -> set[str]:
    return {wort for wort in _WORT.findall(text.lower()) if len(wort) >= ab}


def _wie(wort: str, anderes: str) -> bool:
    """Gleiches Wort bis auf eine kurze Endung („kopfschmerz“ und „kopfschmerzen“)."""
    kurz, lang = sorted((wort, anderes), key=len)
    return lang.startswith(kurz) and len(lang) - len(kurz) <= 2


def kennwoerter(w: Wissen | None = None) -> dict[str, frozenset[str]]:
    """Je ICD-Code die Wörter seiner Bezeichnung, an denen man ihn im Freitext erkennen kann: ab sechs
    Buchstaben und nur, wenn sie in weniger als drei Bezeichnungen vorkommen. Bleibt so für einen Code
    kein Wort übrig, gelten seine Wörter ab vier Buchstaben. Die Liste entsteht aus der Wissensbasis
    und hängt nicht an deren Wortlaut."""
    w = w or wissen()
    je_code = {code: _woerter(_kern(zeile["bezeichnung"]), _MIN_KURZ) for code, zeile in w.icd.items()}
    haeufigkeit = Counter(wort for woerter in je_code.values() for wort in woerter)
    kenn = {}
    for code, woerter in je_code.items():
        selten = {wort for wort in woerter if haeufigkeit[wort] < _ZU_HAEUFIG}
        lang = {wort for wort in selten if len(wort) >= _MIN_WORT}
        kenn[code] = frozenset(lang or selten)
    return kenn


def notiz_geeignet(text: str, payload: dict[str, Any], w: Wissen | None = None) -> bool:
    """Prüft den Freitext gegen die Fakten: Er darf dem Soll nicht widersprechen (keine fremden
    Ziffern oder Diagnosen) und nichts über Fehler verraten. Die Prüfung ist bewusst grob und
    streng; im Zweifel wird der Text ersetzt.

    Eine fremde Diagnose erkennt sie am ICD-Code, an der ganzen Bezeichnung aus der Wissensbasis oder
    an einem kennzeichnenden Wort daraus (`kennwoerter`). Grenze: Nennt ein Text eine Krankheit mit
    einem Wort, das in keiner Bezeichnung der Wissensbasis steht, fällt das hier nicht auf."""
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
    eigene_namen = [_kern(w.icd[code]["bezeichnung"]).lower() for code in eigene if code in w.icd]
    eigene_woerter = {wort for name in eigene_namen for wort in _woerter(name, _MIN_KURZ)}
    im_text = _woerter(klein, _MIN_KURZ)
    kenn = kennwoerter(w)
    for code, zeile in w.icd.items():
        if code in eigene:
            continue
        name = _kern(zeile["bezeichnung"]).lower()
        if name in klein and not any(name in eigener for eigener in eigene_namen):
            return False
        for kennwort in kenn[code]:
            if any(_wie(kennwort, eigenes) for eigenes in eigene_woerter):
                continue  # steht auch in einer Diagnose des Falls
            if any(_wie(kennwort, wort) for wort in im_text):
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
        # Abgerechnet wird das Vorquartal der simulierten Uhr. Das Soll steht vor dem Modellaufruf fest.
        fakten = erzeuge_fakten(rng, vorquartal(self.ctx.clock.quarter()), w)
        payload = {**fakten.payload, "pseudonym": f"SYN-P-ABR-{index:06d}"}
        text, ersetzt = await self._notiz(index, payload, w)
        payload["freitext"] = text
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


def verteilung(anzahl: int = 600, quartal: str = "2026-Q1") -> dict[str, Any]:
    """Zählt Fehlerarten über die Fallnummern 1 bis `anzahl`, mit derselben Zufallsfolge wie im Betrieb."""
    je_art: Counter[str] = Counter()
    je_anzahl: Counter[int] = Counter()
    for index in range(1, anzahl + 1):
        rng = random.Random(f"{GenAbrechnung.seed}:{AGENT_NAME}:{index}")  # noqa: S311 - wie Generator.rng_for
        fehler = erzeuge_fakten(rng, quartal).soll["fehler"]
        je_anzahl[len(fehler)] += 1
        je_art.update(eintrag["art"] for eintrag in fehler)
    return {
        "faelle": anzahl,
        "fehlerfrei": je_anzahl[0],
        "ein_fehler": je_anzahl[1],
        "zwei_fehler": je_anzahl[2],
        "je_art": {art: je_art[art] for art in ARTEN},
    }


if __name__ == "__main__":  # python -m src.agents.fallstrom.gen_abrechnung [anzahl]
    import sys

    print(json.dumps(verteilung(int(sys.argv[1]) if len(sys.argv) > 1 else 600), ensure_ascii=False))
