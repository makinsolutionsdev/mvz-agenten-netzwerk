"""Gemeinsamer Eval-Lauf der Prüfung B47: ein eigener kleiner Lauf (5 Fälle je Typ, 2 Wiederholungen)
mit denselben Bausteinen wie `make eval`, in einem eigenen Arbeitsordner. Die SQLite-Dateien und das Gold
bleiben liegen, damit die Handrechnung sie unabhängig vom Eval-Code direkt lesen kann."""

from __future__ import annotations

import asyncio

import pytest

from src.eval.lauf import ein_lauf, kennzahlen_berechnen, kritiker_proben

JE_TYP = 5
LAEUFE = 2


@pytest.fixture(scope="session")
def b47_eval(tmp_path_factory):
    ordner = str(tmp_path_factory.mktemp("b47eval"))

    async def laufen():
        laeufe = [await ein_lauf(ordner, n, JE_TYP) for n in range(1, LAEUFE + 1)]
        proben = await kritiker_proben(ordner, laeufe[0])
        return laeufe, proben

    laeufe, proben = asyncio.run(laufen())
    return {
        "ordner": ordner,
        "laeufe": laeufe,
        "proben": proben,
        "code": kennzahlen_berechnen(laeufe, proben),
    }
