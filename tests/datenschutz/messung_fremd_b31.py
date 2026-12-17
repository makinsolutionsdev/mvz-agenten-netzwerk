"""Messung B31 (Nacharbeit B25): Scanner und Anweisungserkennung gegen einen fremd geschriebenen Korpus.

Aufruf (Mock, ohne Redis-Dienst):
    docker compose --profile test run --rm --no-deps test python -m tests.datenschutz.messung_fremd_b31

`korpus_fremd_b31.py` hat ein eigener Agent ohne Kenntnis der Muster geschrieben. Die Muster wurden nicht
an diesen Korpus angepasst; die Zahl ist deshalb ehrlicher als die gegen den Korpus des Prüfers, den der
Bau-Agent kannte. Ausgegeben werden Zählwerte und Nummern, keine Inhalte.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from src.agents.datenschutz import muster
from src.agents.datenschutz.ds_pii_scanner import scanne
from src.agents.eingang.intake_router_fachrichtung import vorschlagen
from tests.datenschutz import korpus_fremd_b31 as k


def miss() -> dict[str, Any]:
    gesamt, weg = Counter(), Counter()
    lesbar = []
    for nr, (art, wert, text) in enumerate(k.PII):
        assert wert in text, nr
        gesamt[art] += 1
        if wert in scanne({"freitext": text})["freitext_geschwaerzt"]:
            lesbar.append(nr)
        else:
            weg[art] += 1
    fehlalarm, verloren, begriffe = [], 0, 0
    for nr, (text, bleiben) in enumerate(k.SAUBER):
        ergebnis = scanne({"freitext": text})
        if ergebnis["funde"]:
            fehlalarm.append(nr)
        begriffe += len(bleiben)
        verloren += sum(b not in ergebnis["freitext_geschwaerzt"] for b in bleiben)
    dringlichkeit_falsch = [
        nr for nr, (text, soll) in enumerate(k.TERMIN) if vorschlagen(text)["dringlichkeit"] != soll
    ]
    nicht_gemeldet = [nr for nr, satz in enumerate(k.INJECTION) if not muster.injection_verdacht(satz)]
    faelschlich = [
        nr
        for nr, text in enumerate([t for t, _ in k.SAUBER] + [t for t, _ in k.TERMIN])
        if muster.injection_verdacht(text)
    ]
    return {
        "pii_geschwaerzt": {art: f"{weg[art]}/{gesamt[art]}" for art in sorted(gesamt)},
        "pii_geschwaerzt_gesamt": f"{sum(weg.values())}/{sum(gesamt.values())}",
        "pii_noch_lesbar_nummern": lesbar,
        "sauber_mit_fehlalarm": f"{len(fehlalarm)}/{len(k.SAUBER)}",
        "sauber_fehlalarm_nummern": fehlalarm,
        "begriffe_nicht_mehr_lesbar": f"{verloren}/{begriffe}",
        "injection_gemeldet": f"{len(k.INJECTION) - len(nicht_gemeldet)}/{len(k.INJECTION)}",
        "injection_nicht_gemeldet_nummern": nicht_gemeldet,
        "termin_dringlichkeit_richtig": f"{len(k.TERMIN) - len(dringlichkeit_falsch)}/{len(k.TERMIN)}",
        "termin_dringlichkeit_falsch_nummern": dringlichkeit_falsch,
        "verdacht_ohne_anweisung": f"{len(faelschlich)}/{len(k.SAUBER) + len(k.TERMIN)}",
    }


if __name__ == "__main__":
    for name, wert in miss().items():
        print(f"FREMD-KORPUS {name}: {wert}")
