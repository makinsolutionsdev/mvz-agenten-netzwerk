"""abr-diagnose-pflicht: prüft, ob zu jeder Ziffer mit Diagnosepflicht eine passende Diagnose vorliegt (T45).

Regel (im Code, über `diagnose_pruefen` je Ziffer mit den Diagnosecodes des Falls): Meldet das Tool
`pflicht=true` und `erfuellt=false`, ist das ein Fund `diagnose_fehlt`. Es zählen nur Diagnosecodes, die
in der Wissensbasis hinterlegt sind (Vertrag Phase 2, Nachtrag zu 1.3). Eine unbekannte Ziffer wird nicht
geprüft und unter `nicht_pruefbar` genannt; die übrigen Ziffern werden trotzdem geprüft. Der Agent schlägt
keine Diagnose vor. Das Modell formuliert nur die Begründung (`_hilfen_b22.py`).
Vereinfachtes Beispiel, keine amtliche Regel, keine medizinische Bewertung.
"""

from __future__ import annotations

from typing import Any

from src.agents.abrechnung._hilfen_b22 import AbrPruefer, Fall, Pruefung, Treffer, mock_antwort
from src.core.llm import LLMRequest, register_mock
from src.knowledge.tools import diagnose_pruefen

AGENT_NAME = "abr-diagnose-pflicht"
ART = "diagnose_fehlt"
TOOL = "diagnose_pruefen"


def pruefe_diagnosen(fall: Fall) -> Pruefung:
    pruefung = Pruefung()
    for ziffer in fall.ziffern():
        ergebnis = diagnose_pruefen(ziffer, list(fall.diagnosen))
        if not pruefung.tool(TOOL, {"ebm_code": ziffer, "icd_codes": list(fall.diagnosen)}, ergebnis):
            continue
        if not ergebnis["gefunden"]:
            pruefung.nicht_pruefbar.append(f"Ziffer {ziffer} unbekannt: Diagnosepflicht nicht geprüft")
            continue
        if ergebnis["pflicht"] and not ergebnis["erfuellt"]:
            pruefung.treffer.append(
                Treffer(
                    (ziffer,),
                    f"Ziffer {ziffer} verlangt eine begründende Diagnose; kein hinterlegter Diagnosecode "
                    f"des Falls passt ({TOOL}).",
                )
            )
            pruefung.beleg(f"{TOOL}({ziffer})", "pflicht=true, erfuellt=false, passende=[]")
    return pruefung


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    return mock_antwort(ART, TOOL, pruefe_diagnosen, req)


class AbrDiagnosePflicht(AbrPruefer):
    art = ART
    tool = TOOL
    mit_diagnosen = True
    instruction = (
        "Begründe das Ergebnis der Prüfung auf Diagnosepflicht. Zeilen und Diagnosecodes stehen im "
        "Datenblock 'abrechnung', die Ergebnisse von diagnose_pruefen im Datenblock 'tool_ergebnisse'. "
        "Melde genau die Ziffern als diagnose_fehlt, für die das Tool pflicht=true und erfuellt=false "
        "liefert, je Ziffer ein Eintrag. Schlage keine Diagnose vor."
    )
    regel = staticmethod(pruefe_diagnosen)


AGENT = AbrDiagnosePflicht
