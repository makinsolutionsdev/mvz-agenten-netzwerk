"""abr-doppelabrechnung: findet doppelt abgerechnete Ziffern eines Abrechnungsfalls (T45).

Regel (im Code; Vertrag Phase 2, Abschnitt 2): Eine Ziffer ist doppelt abgerechnet, wenn
- die Summe ihrer Anzahl über alle Zeilen des Falls über `max_pro_quartal` aus `ebm_lookup` liegt, oder
- sie in mehr als einer Zeile am selben Tag steht.
Liefert das Tool keine Höchstzahl, gilt nur die Tagesregel. Eine unbekannte Ziffer wird nicht geprüft
(wie im Soll des Generators) und unter `nicht_gefunden` genannt. Ein Fall ist ein Behandlungsfall eines
Quartals; die Summe läuft über die prüfbaren Zeilen des Falls. Eine Zeile mit ungültigem Datum, ungültiger
Anzahl oder einem Leistungsdatum außerhalb des abgerechneten Quartals wird nicht mitgezählt; ihre Ziffer
steht in `nicht_pruefbar` (die Summe dieser Ziffer ist dann eine Untergrenze).
Das Modell formuliert nur die Begründung (`_hilfen.py`). Vereinfachtes Beispiel, keine amtliche Regel.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from src.agents.abrechnung._hilfen import Abrechnung, AbrPruefer, Pruefung, Treffer, mock_antwort
from src.core.llm import LLMRequest, register_mock
from src.knowledge.tools import ebm_lookup

AGENT_NAME = "abr-doppelabrechnung"
ART = "doppelabrechnung"
TOOL = "ebm_lookup"


def pruefe_doppelt(fall: Abrechnung) -> Pruefung:
    pruefung = Pruefung()
    summe: Counter[str] = Counter()
    zeilen_je_tag: Counter[tuple[str, str]] = Counter()
    for zeile in fall.zeilen:
        summe[zeile.ziffer] += zeile.anzahl
        zeilen_je_tag[(zeile.ziffer, zeile.datum)] += 1
    for ziffer in fall.ziffern():
        ergebnis = ebm_lookup(ziffer)
        if not pruefung.tool(TOOL, {"code": ziffer}, ergebnis, [ziffer]):
            continue
        if not ergebnis["gefunden"]:
            pruefung.nicht_gefunden.append(ziffer)
            continue
        gruende: list[str] = []
        grenze = ergebnis["max_pro_quartal"]
        if grenze is not None and summe[ziffer] > grenze:
            gruende.append(f"Summe {summe[ziffer]} im Quartal über der Höchstzahl {grenze} ({TOOL})")
            pruefung.beleg(f"{TOOL}({ziffer})", f"max_pro_quartal={grenze}, Summe der Zeilen={summe[ziffer]}")
        tage = sorted(tag for (code, tag), n in zeilen_je_tag.items() if code == ziffer and n > 1)
        for tag in tage:
            gruende.append(f"{zeilen_je_tag[(ziffer, tag)]} Zeilen am {tag}")
            pruefung.beleg(f"Zeilen des Falls zu {ziffer}", f"{zeilen_je_tag[(ziffer, tag)]} Zeilen am {tag}")
        if gruende:
            pruefung.treffer.append(Treffer((ziffer,), f"Ziffer {ziffer}: {'; '.join(gruende)}."))
    return pruefung


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    return mock_antwort(ART, TOOL, pruefe_doppelt, req)


class AbrDoppelabrechnung(AbrPruefer):
    art = ART
    tool = TOOL
    instruction = (
        "Begründe das Ergebnis der Prüfung auf Doppelabrechnung. Die Zeilen stehen im Datenblock "
        "'abrechnung', die Ergebnisse von ebm_lookup (Höchstzahl je Quartal) im Datenblock "
        "'tool_ergebnisse'. Melde genau die Ziffern als doppelabrechnung, deren Summe über der Höchstzahl "
        "liegt oder die in mehr als einer Zeile am selben Tag stehen, je Ziffer ein Eintrag."
    )
    regel = staticmethod(pruefe_doppelt)


AGENT = AbrDoppelabrechnung
