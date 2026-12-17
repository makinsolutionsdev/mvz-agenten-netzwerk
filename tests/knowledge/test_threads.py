"""NP06-1: Die Lookup-Tools liefern aus vielen Threads dasselbe wie aus einem.

Die Wissensbasis ist eine Verbindung je Prozess (`schema.connect()`), offen für fremde Threads. Ohne die
Sperre um Ausführen und Abholen (`lookups.ABFRAGE_SPERRE`, benutzt in `lookups._zeilen`) kamen bei
gleichzeitigen Aufrufen Ausnahmen und, schlimmer, still falsche Ergebnisse zurück. Der Test ist ein
Wettlauf: Er belegt den Fehler nur mit hoher Wahrscheinlichkeit, deshalb viele Threads und Durchläufe.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest

from src.knowledge import tools as t
from src.knowledge.tools import lookups
from tests.knowledge.conftest import baue_testdb

THREADS = 16  # Auftrag: mindestens 8
DURCHLAEUFE = 300


def _im_wettlauf(
    aufrufe: dict[str, Callable[[], Any]],
) -> tuple[list[BaseException], list[dict[str, Any]], int]:
    """Ruft alle `aufrufe` aus `THREADS` Threads gleichzeitig auf und vergleicht mit dem Ergebnis aus einem."""
    erwartet = {name: aufruf() for name, aufruf in aufrufe.items()}
    ausnahmen: list[BaseException] = []
    falsch: list[dict[str, Any]] = []
    fertig: list[int] = []
    start = threading.Barrier(THREADS)

    def arbeit() -> None:
        start.wait(timeout=30)
        for _ in range(DURCHLAEUFE):
            for name, aufruf in aufrufe.items():
                try:
                    ergebnis = aufruf()
                except Exception as exc:  # noqa: BLE001 - jede Ausnahme ist hier der Befund
                    ausnahmen.append(exc)
                    continue
                if ergebnis != erwartet[name]:
                    falsch.append({"aufruf": name, "erhalten": ergebnis})
        fertig.append(1)

    threads = [threading.Thread(target=arbeit, daemon=True) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not any(thread.is_alive() for thread in threads), "Threads hängen (Sperre nicht freigegeben?)"
    return ausnahmen, falsch, len(fertig)


def _bericht(ausnahmen: list[BaseException], falsch: list[dict[str, Any]]) -> str:
    return (
        f"{len(ausnahmen)} Ausnahmen, {len(falsch)} falsche Ergebnisse ohne Ausnahme; "
        f"erste Ausnahme: {ausnahmen[:1]!r}; erstes falsches Ergebnis: {falsch[:1]!r}"
    )


def test_lookups_aus_vielen_threads_auf_der_gemeinsamen_verbindung():
    """Echte Beispieldaten, gemeinsame Verbindung aus `connect()`, alle neun Tools."""
    assert THREADS >= 8
    bezeichnung = t.icd_lookup("Z34.9")["bezeichnung"]
    aufrufe = {
        "ebm_lookup": lambda: t.ebm_lookup("96020"),
        "icd_lookup": lambda: t.icd_lookup("Z34.9"),
        "ausschluss_pruefen": lambda: t.ausschluss_pruefen(["90100", "90101", "90102"]),
        "alter_geschlecht_pruefen": lambda: t.alter_geschlecht_pruefen("Z34.9", 30, "m"),
        "diagnose_pruefen": lambda: t.diagnose_pruefen("91020", ["I25.9", "I48.9", "X"]),
        "fachrichtung_suchen": lambda: t.fachrichtung_suchen("gynäkologie"),
        "standort_suchen": lambda: t.standort_suchen("URO", "Nord"),
        "ueberweisungsregel": lambda: t.ueberweisungsregel("KARD"),
        "icd_suchen": lambda: t.icd_suchen(f"Diagnose: V. a. {bezeichnung.upper()}. Sonst ohne Befund."),
        "icd_suchen_ohne_treffer": lambda: t.icd_suchen(
            "In diesem Satz steht keine hinterlegte Bezeichnung."
        ),
        "icd_lookup_unbekannt": lambda: t.icd_lookup("X99.9"),
    }
    # Die Erwartung soll etwas aussagen: Treffer sind Treffer, der unbekannte Code ist nicht gefunden.
    assert t.ebm_lookup("96020")["gefunden"] and t.icd_lookup("Z34.9")["gefunden"]
    assert t.icd_lookup("X99.9") == {"gefunden": False, "code": "X99.9"}
    assert [x["code"] for x in aufrufe["icd_suchen"]()["treffer"]] == ["Z34.9"]
    assert aufrufe["icd_suchen_ohne_treffer"]() == {"gefunden": False, "treffer": [], "abgeschnitten": False}

    ausnahmen, falsch, fertig = _im_wettlauf(aufrufe)

    assert not ausnahmen and not falsch, _bericht(ausnahmen, falsch)
    assert fertig == THREADS


def test_lookups_aus_vielen_threads_auf_einer_uebergebenen_verbindung():
    """Dasselbe mit einer von außen übergebenen Verbindung (Testdaten): Die Sperre gilt auch dort."""
    conn = baue_testdb()
    try:
        aufrufe = {
            "ebm_lookup": lambda: t.ebm_lookup("90004", conn=conn),
            "icd_lookup": lambda: t.icd_lookup("N99.1", conn=conn),
            "ausschluss_pruefen": lambda: t.ausschluss_pruefen(["90001", "90002", "90004"], conn=conn),
            "diagnose_pruefen": lambda: t.diagnose_pruefen("90004", ["I10.9", "E11.9", "X"], conn=conn),
            "fachrichtung_suchen": lambda: t.fachrichtung_suchen("testfach ägide", conn=conn),
            "standort_suchen": lambda: t.standort_suchen("TFA", "Nord", conn=conn),
            "icd_suchen": lambda: t.icd_suchen("Testdiagnose nur w, 12 bis 50", conn=conn),
        }
        ausnahmen, falsch, fertig = _im_wettlauf(aufrufe)
    finally:
        conn.close()

    assert not ausnahmen and not falsch, _bericht(ausnahmen, falsch)
    assert fertig == THREADS


def test_sperre_erlaubt_wiedereintritt_und_wird_freigegeben():
    """Ein Aufrufer darf mehrere Lookups unter der Sperre bündeln; nach einem Fehler ist sie wieder frei."""
    with lookups.ABFRAGE_SPERRE:
        assert t.icd_lookup("Z34.9")["gefunden"]

    kaputt = baue_testdb(nur_lesen=False)
    kaputt.execute("DROP TABLE icd")
    try:
        with pytest.raises(Exception, match="icd"):
            t.icd_lookup("I10", conn=kaputt)
    finally:
        kaputt.close()

    frei: list[bool] = []

    def pruefen() -> None:
        erhalten = lookups.ABFRAGE_SPERRE.acquire(timeout=5)
        frei.append(erhalten)
        if erhalten:
            lookups.ABFRAGE_SPERRE.release()

    faden = threading.Thread(target=pruefen)
    faden.start()
    faden.join(timeout=10)
    assert frei == [True]
