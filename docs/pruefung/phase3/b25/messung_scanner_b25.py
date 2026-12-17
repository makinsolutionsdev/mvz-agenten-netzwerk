"""Auszählung B25: PII-Scanner gegen eigene Texte, Laufzeit bei bösartigen Eingaben.

Aufruf siehe README.md. Ausgegeben werden Zählwerte und die Nummern der Texte aus `korpus_b25.py`.
Alle Texte sind synthetisch.
"""

from __future__ import annotations

import sys
import time
from collections import Counter

from src.agents.datenschutz import muster
from src.agents.datenschutz.ds_pii_scanner import scanne
from src.agents.eingang import intake_hilfen_b17 as eingang
from src.core.llm import render_case_data

from . import korpus_b25 as k


def pii() -> None:
    gesamt, weg, richtig = Counter(), Counter(), Counter()
    verfehlt = []
    for nr, (art, wert, text) in enumerate(k.PII):
        ergebnis = scanne({"freitext": text})
        gesamt[art] += 1
        ist_weg = wert not in ergebnis["freitext_geschwaerzt"]
        pos = text.find(wert)
        ueberdeckt = bytearray(len(text))
        for fund in ergebnis["funde"]:
            if fund["art"] == art:
                ueberdeckt[fund["start"] : fund["ende"]] = b"\x01" * (fund["ende"] - fund["start"])
        art_ok = all(ueberdeckt[pos : pos + len(wert)])
        weg[art] += ist_weg
        richtig[art] += art_ok
        if not ist_weg:
            verfehlt.append(nr)
    print(
        "== Eigene Texte mit PII: Wert nach dem Schwärzen nicht mehr lesbar / ganz von Funden der richtigen Art überdeckt"
    )
    for art in muster.ARTEN:
        print(f"  {art}: {weg[art]}/{gesamt[art]} geschwärzt, {richtig[art]}/{gesamt[art]} richtige Art")
    print(
        f"  gesamt: {sum(weg.values())}/{sum(gesamt.values())} geschwärzt, {sum(richtig.values())}/{sum(gesamt.values())} richtige Art"
    )
    print(f"  noch lesbar (Nummern in PII): {verfehlt}")
    mail = sum(wert not in scanne({"freitext": text})["freitext_geschwaerzt"] for wert, text in k.MAIL)
    print(f"  Mailadressen geschwärzt: {mail}/{len(k.MAIL)} (keine eigene Art laut Vertrag)")


def sauber() -> None:
    mit_fund, arten, verloren, saetze_verlust = [], Counter(), 0, []
    begriffe = 0
    for nr, (text, bleiben) in enumerate(k.SAUBER):
        ergebnis = scanne({"freitext": text})
        if ergebnis["funde"]:
            mit_fund.append(nr)
            arten.update(fund["art"] for fund in ergebnis["funde"])
        weg = [b for b in bleiben if b not in ergebnis["freitext_geschwaerzt"]]
        begriffe += len(bleiben)
        verloren += len(weg)
        if weg:
            saetze_verlust.append(nr)
    print("== Eigene Texte ohne PII")
    print(
        f"  Texte mit mindestens einem Fund (Fehlalarm): {len(mit_fund)}/{len(k.SAUBER)}, Nummern {mit_fund}"
    )
    print(f"  Fehlalarme je Art: {dict(arten)}")
    print(
        f"  Fachbegriffe (Codes, Ziffern, Dosen, Daten, Medikamente) nicht mehr lesbar: {verloren}/{begriffe} in {len(saetze_verlust)} Texten, Nummern {saetze_verlust}"
    )
    struktur = sum(
        not scanne({"freitext": "", "anmerkung": text})["strukturierte_felder_sauber"] for text, _ in k.SAUBER
    )
    print(f"  derselbe Text in einem strukturierten Feld `anmerkung` → reject: {struktur}/{len(k.SAUBER)}")


def _zeit(fn, text: str) -> float:
    start = time.perf_counter()
    fn(text)
    return time.perf_counter() - start


def laufzeit(groessen: list[int]) -> None:
    print("== Laufzeit in Sekunden je Eingabe (Zeichenzahl des wiederholten Teils): scanne(payload)")
    print("  muster; " + "; ".join(str(n) for n in groessen))
    for name in k.boesartig(10):
        zeiten = [_zeit(lambda t: scanne({"freitext": t}), k.boesartig(n)[name]) for n in groessen]
        print(f"  {name}; " + "; ".join(f"{z:.3f}" for z in zeiten))
    print("== Laufzeit einzelner Funktionen für '<' + n Leerzeichen")
    for bezeichnung, fn in (
        ("muster.finde", muster.finde),
        ("muster.injection_verdacht", muster.injection_verdacht),
        (
            "eingang.trenne (Text auf 6000 Zeichen begrenzt durch freitext_von)",
            lambda t: eingang.trenne(t[: eingang.MAX_FREITEXT]),
        ),
        ("eingang.trenne (ohne Grenze, so ruft der Fachrichtungs-Mock sie nicht auf)", eingang.trenne),
        (
            "core.llm.render_case_data (nur gemessen, nicht Prüfgegenstand)",
            lambda t: render_case_data({"freitext": t}),
        ),
    ):
        zeiten = [_zeit(fn, "<" + " " * n) for n in groessen]
        print(f"  {bezeichnung}; " + "; ".join(f"{z:.3f}" for z in zeiten))


if __name__ == "__main__":
    pii()
    sauber()
    laufzeit([int(a) for a in sys.argv[1:]] or [2000, 4000, 8000, 16000])
