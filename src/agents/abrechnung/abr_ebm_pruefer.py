"""abr-ebm-pruefer: schlägt jede Ziffer eines Abrechnungsfalls im EBM-Beispielauszug nach (T45).

Regel (im Code, über `ebm_lookup`): Eine Ziffer, die das Tool nicht findet, ist eine `unbekannte_ziffer`.
Es wird keine ähnliche Ziffer angenommen. Jede unbekannte Ziffer ist ein eigener Fund (Form des Solls).
`bekannte_ziffern` nennt die gefundenen Ziffern. Das Modell formuliert nur die Begründung; Ablauf und
Abgleich stehen in `_hilfen_b22.py`. Vereinfachtes Beispiel, keine amtliche Regel.
"""

from __future__ import annotations

from typing import Any

from src.agents.abrechnung._hilfen_b22 import (
    AbrPruefer,
    ErgebnisEbm,
    Fall,
    Pruefung,
    Treffer,
    mock_antwort,
)
from src.core.llm import LLMRequest, register_mock
from src.knowledge.tools import ebm_lookup

AGENT_NAME = "abr-ebm-pruefer"
ART = "unbekannte_ziffer"
TOOL = "ebm_lookup"


def pruefe_ziffern(fall: Fall) -> Pruefung:
    pruefung = Pruefung()
    for ziffer in fall.ziffern():
        ergebnis = ebm_lookup(ziffer)
        if not pruefung.tool(TOOL, {"code": ziffer}, ergebnis):
            continue
        if ergebnis["gefunden"]:
            pruefung.bekannte_ziffern.append(ziffer)
            continue
        pruefung.treffer.append(
            Treffer((ziffer,), f"Ziffer {ziffer} ist im Beispielauszug nicht hinterlegt ({TOOL}).")
        )
        pruefung.beleg(f"{TOOL}({ziffer})", "gefunden=false")
    return pruefung


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    return mock_antwort(ART, TOOL, pruefe_ziffern, req)


class AbrEbmPruefer(AbrPruefer):
    art = ART
    tool = TOOL
    instruction = (
        "Begründe das Ergebnis der Ziffernprüfung. Die Zeilen stehen im Datenblock 'abrechnung', die "
        "Ergebnisse von ebm_lookup im Datenblock 'tool_ergebnisse'. Melde genau die Ziffern als "
        "unbekannte_ziffer, die das Tool nicht gefunden hat, je Ziffer ein Eintrag."
    )
    output_model = ErgebnisEbm
    regel = staticmethod(pruefe_ziffern)

    def zusatz(self, pruefung: Pruefung) -> dict[str, Any]:
        return {"bekannte_ziffern": pruefung.bekannte_ziffern}


AGENT = AbrEbmPruefer
