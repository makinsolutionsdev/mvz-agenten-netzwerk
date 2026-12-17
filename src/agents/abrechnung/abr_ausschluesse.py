"""abr-ausschluesse: prüft die Ziffern jedes Behandlungstags auf hinterlegte Ausschlusspaare (T45).

Regel (im Code; Vertrag Phase 2, Nachtrag): Ein Ausschluss gilt je Behandlungstag. `ausschluss_pruefen`
wird deshalb für jeden Tag einzeln mit den Ziffern dieses Tages aufgerufen. Dasselbe Paar an zwei
verschiedenen Tagen ist kein Fund. Ein Paar, das an mehreren Tagen zusammen vorkommt, ist ein Fund
(Form des Solls: `ziffern: [a, b]`, sortiert); die Belege nennen jeden Tag mit dem Grund aus dem Tool.
Ziffern, die das Tool unter `unbekannt` nennt, wurden nicht geprüft und stehen in `nicht_gefunden`.

Was sich nicht sicher prüfen lässt, steht in `nicht_pruefbar`:
- Lehnt das Tool die Ziffern eines Tages ab (zu viele verschiedene Ziffern), ist der ganze Fall nicht
  prüfbar; kein Paar dieses Tages gilt als geprüft.
- Hat eine Ziffer eine Zeile ohne prüfbares Datum, kann sie am selben Tag wie jede andere Ziffer stehen.
  Der Code fragt das Tool deshalb zusätzlich mit allen Ziffern des Falls. Jedes hinterlegte Paar, an dem
  eine solche Ziffer beteiligt ist und das nicht schon als Fund gemeldet ist, steht mit beiden Ziffern
  in `nicht_pruefbar`.

Welche der beiden Ziffern bleibt, entscheidet ein Mensch. Das Modell formuliert nur die Begründung
(`_hilfen.py`). Vereinfachtes Beispiel, keine amtliche Regel.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from src.agents.abrechnung._hilfen import PLATZ_FALL, Abrechnung, AbrPruefer, Pruefung, Treffer, mock_antwort
from src.core.llm import LLMRequest, register_mock
from src.knowledge.tools import ausschluss_pruefen

AGENT_NAME = "abr-ausschluesse"
ART = "ausschluss"
TOOL = "ausschluss_pruefen"


def pruefe_ausschluesse(fall: Abrechnung) -> Pruefung:
    pruefung = Pruefung()
    je_tag: dict[str, set[str]] = defaultdict(set)
    for zeile in fall.zeilen:
        je_tag[zeile.datum].add(zeile.ziffer)
    tage_je_paar: dict[tuple[str, str], list[str]] = defaultdict(list)
    unbekannt: set[str] = set()
    for tag in sorted(je_tag):
        codes = sorted(je_tag[tag])
        ergebnis = ausschluss_pruefen(codes)
        if not pruefung.tool(TOOL, {"tag": tag, "codes": codes}, ergebnis, [PLATZ_FALL]):
            continue
        unbekannt.update(ergebnis["unbekannt"])
        for konflikt in ergebnis["konflikte"]:
            paar = tuple(sorted((konflikt["code_a"], konflikt["code_b"])))
            tage_je_paar[paar].append(tag)
            pruefung.beleg(f"{TOOL}({', '.join(codes)}) für den {tag}", f"Konflikt: {konflikt['grund']}")
    for paar in sorted(tage_je_paar):
        pruefung.treffer.append(
            Treffer(
                paar,
                f"Ziffern {paar[0]} und {paar[1]} schließen sich am selben Behandlungstag aus "
                f"({', '.join(tage_je_paar[paar])}; {TOOL}).",
            )
        )
    pruefung.nicht_gefunden.extend(sorted(unbekannt))
    _pruefe_ohne_tag(fall, pruefung, set(tage_je_paar))
    return pruefung


def _pruefe_ohne_tag(fall: Abrechnung, pruefung: Pruefung, funde: set[tuple[str, str]]) -> None:
    """Ziffern mit einer Zeile ohne prüfbares Datum: Jedes hinterlegte Paar mit einer solchen Ziffer, das
    nicht schon ein Fund ist, lässt sich nicht ausschließen und wird als nicht prüfbar gemeldet."""
    offen = set(fall.offen)
    codes = fall.alle_ziffern()
    if not offen or len(codes) < 2:
        return
    ergebnis = ausschluss_pruefen(codes)
    if not pruefung.tool(TOOL, {"tag": None, "codes": codes}, ergebnis, [PLATZ_FALL]):
        return
    for konflikt in ergebnis["konflikte"]:
        paar = tuple(sorted((konflikt["code_a"], konflikt["code_b"])))
        if paar in funde or not offen & set(paar):
            continue
        for ziffer, andere in (paar, paar[::-1]):
            pruefung.offen(
                ziffer,
                f"Ausschluss mit Ziffer {andere} nicht prüfbar: mindestens eine Zeile ohne prüfbares Datum",
            )


@register_mock(AGENT_NAME)
def _mock(req: LLMRequest) -> dict[str, Any]:
    return mock_antwort(ART, TOOL, pruefe_ausschluesse, req)


class AbrAusschluesse(AbrPruefer):
    art = ART
    tool = TOOL
    instruction = (
        "Begründe das Ergebnis der Ausschlussprüfung. Die Zeilen stehen im Datenblock 'abrechnung', die "
        "Ergebnisse von ausschluss_pruefen je Behandlungstag im Datenblock 'tool_ergebnisse'. Melde genau "
        "die Paare als ausschluss, die das Tool als Konflikt liefert, je Paar ein Eintrag mit beiden "
        "Ziffern. Entscheide nicht, welche Ziffer bleibt."
    )
    regel = staticmethod(pruefe_ausschluesse)


AGENT = AbrAusschluesse
