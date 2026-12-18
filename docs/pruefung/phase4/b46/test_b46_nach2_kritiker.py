"""B46 zweite Nachprüfung: Umgehungsversuche gegen c41328c (B46-4, B46-8, B46-9) und 42bb021 (B46-7, B46-10,
B46-11).

Jeder Test behauptet die zugesagte Eigenschaft; ein roter Test ist ein Befund (bericht.md, „Zweite Nachprüfung“).
`test_gegenprobe_*`: Die Behebung greift im gemeinten Fall. `test_bekannt_*`: führt eine in STAND benannte Grenze
vor und besteht, wenn die Angabe stimmt.
"""

from __future__ import annotations

import re

import pytest
from tests._b46 import b46_hilfen as hb
from tests._b46 import test_b46_kritiker as alt

from src.agents.arztbrief._hilfen_b20 import Quellen, deckung_pruefen
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS

LEER = {"befunde": [], "injection_verdacht": False}  # Modell meldet nichts: es zählt allein der Code
BRIEF = "arztbrief_standard"


def _befund_satz(d, satz: str, quelle: str) -> None:
    d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", f"\n\nBefund:\n- {satz}\n", 1)
    d["belege"].append({"aussage": satz, "quelle": quelle})


def _hat_befund(entwurf) -> bool:
    return "Befund Doppelpunkt" in entwurf.payload.get("freitext", "")


async def _belegtreue_mit_diktatsatz(ctx, monkeypatch, diktatsatz: str, aussage: str, quelle: str):
    """Hängt `diktatsatz` als eigene Zeile an das geschwärzte Diktat, setzt `aussage` mit `quelle` in den
    Befund und gibt (Urteil vorher, Urteil nachher) von `krit-belegtreue` zurück (Modell meldet nichts)."""
    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=_hat_befund)
    hb.verfaelsche(
        ctx,
        case_id,
        BRIEF,
        "ds-pii-scanner",
        lambda d: d.update(freitext_geschwaerzt=d["freitext_geschwaerzt"] + "\n" + diktatsatz),
    )
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: LEER)
    basis = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    data = hb.verfaelsche(ctx, case_id, BRIEF, "brief-entwurf", lambda d: _befund_satz(d, aussage, quelle))
    assert f"- {aussage}" in data["entwurf"]
    res = await alt._pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    return basis, res


# -- B46-11: Sinneinheit statt Längengrenze – Satzgrenzen bei Abkürzung und Ordinalzahl -----------------
SAETZE = {
    "und": "Belastungsabhängige Schmerzen im rechten Kniegelenk und Schwellung nach längerem Gehen",
    "bzw": "Belastungsabhängige Schmerzen im rechten Kniegelenk bzw. Schwellung nach längerem Gehen",
    "ggf": "Kontrolle des Kniegelenks ggf. Bildgebung durch die Orthopädie",
    "ca": "Beschwerden seit ca. Mitte des Vormonats zunehmend",
    "evtl": "Schonung des Kniegelenks evtl. Physiotherapie im Verlauf",
    "inkl": "Ausführliche Untersuchung inkl. Ultraschall des Kniegelenks",
    "ordinal_einstellig": "Beschwerden seit der 3. Woche nach dem Eingriff",
    "ordinal_zweistellig": "Beschwerden seit der 12. Woche nach dem Eingriff",
    "punkt_als_wort": "Druckschmerz am McBurney Punkt rechts ohne Abwehrspannung",
}


@pytest.mark.parametrize("art", sorted(SAETZE))
async def test_nach2_b46_11_ganzer_diktatsatz_als_quelle_kein_fehlalarm(ctx, monkeypatch, art):
    """Vertrag Phase 3 (3.3): Quelle = ganze Sinneinheit. Der Diktatsatz ist eine Einheit; Aussage und Quelle
    sind der ganze Satz. `und` ist die Gegenprobe ohne Abkürzung."""
    satz = SAETZE[art]
    basis, res = await _belegtreue_mit_diktatsatz(ctx, monkeypatch, satz + ".", satz, satz)
    print(
        f"\nB46 nach2 B46-11 [{art}]: {basis.outcome} -> {res.outcome} {[b['detail'][:60] for b in res.data['befunde']]}"
    )
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data


@pytest.mark.parametrize("art", ["bzw", "ggf", "ca", "evtl", "inkl"])
def test_nach2_b46_11_autor_haelt_den_satz_fuer_eine_sinneinheit(art):
    """Die Autorenseite (`_hilfen_b20.Quellen`, Phase 3) kennt diese Abkürzungen und teilt dort nicht. Prüft, ob
    der Autor den ganzen Satz als Quelle verlangen bzw. annehmen würde (dann ist die Ablehnung im Kritiker ein
    Widerspruch zwischen Autor und Kritiker)."""
    satz = SAETZE[art]
    assert Quellen(satz + ".").pruefen(satz) is None


# -- B46-10: Reihenfolge – sinngleiche Umstellung ------------------------------------------------------
UMSTELLUNG = [
    ("Sodbrennen seit einigen Wochen", "Seit einigen Wochen Sodbrennen"),
    ("Wiedervorstellung bei anhaltenden Beschwerden", "Bei anhaltenden Beschwerden Wiedervorstellung"),
]


@pytest.mark.parametrize(("quelle", "aussage"), UMSTELLUNG)
async def test_bekannt_b46_10_sinngleiche_umstellung_wird_abgelehnt_autor_nimmt_sie_an(
    ctx, monkeypatch, quelle, aussage
):
    """STAND T61, Grenzen: „Ein Autor, der einen Satz sinngleich umstellt, wird abgelehnt“. Geprüft wird die
    Angabe und dazu, dass die eigene Deckungsregel des Autors (`deckung_pruefen`) dieselbe Aussage annimmt."""
    assert deckung_pruefen(aussage, quelle, "anamnese") is None
    basis, res = await _belegtreue_mit_diktatsatz(ctx, monkeypatch, quelle + ".", aussage, quelle)
    print(f"\nB46 nach2 B46-10 {aussage!r}: {basis.outcome} -> {res.outcome}")
    assert res.outcome == "reject"


# -- Zurückgenommener Stichpunkt („nein Korrektur“) -----------------------------------------------------
async def test_nach2_zurueckgenommener_befund_faellt_einem_arztbrief_kritiker_auf(ctx):
    """Diktat: „Befund Doppelpunkt unauffällig Komma nein Korrektur Komma …“. Der Arzt nimmt „unauffällig“ zurück
    (Generator-Variante; Autorenseite `_hilfen_b20`: „nein Korrektur“ streicht den Stichpunkt davor). Ein Entwurf
    mit „unauffällig“ im Befund, Quelle „unauffällig“, sagt das Gegenteil des Diktats."""

    def zurueckgenommen(entwurf) -> bool:
        return "unauffällig Komma nein Korrektur" in entwurf.payload.get("freitext", "")

    case_id = await alt._vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=zurueckgenommen)
    hb.verfaelsche(
        ctx, case_id, BRIEF, "brief-entwurf", lambda d: _befund_satz(d, "unauffällig", "unauffällig")
    )
    urteile = {}
    for k in ("krit-arztbrief", "krit-belegtreue", "krit-konsistenz"):
        hb.instanz(ctx, k)
        urteile[k] = (await alt._pruefe(ctx, k, "arztbrief", case_id)).outcome
    print(f"\nB46 nach2 Korrektur: {urteile}")
    assert "reject" in urteile.values(), urteile


# -- B46-8 / B46-9: Dosis -----------------------------------------------------------------------------
async def _dosis_ersetzt(ctx, ersatz) -> tuple[str, set[str], str]:
    case_id, p = await _arztbrief_mit_medikation(ctx)
    dosis = re.compile(rf"({re.escape(p)}[ \t]+)(\d{{1,4}})([ \t]?mg)", re.IGNORECASE)
    entwurf = ctx.store.get_results(case_id)["brief-entwurf"]["entwurf"]
    treffer = dosis.search(entwurf)
    assert treffer, entwurf
    neu = treffer.group(1) + ersatz(int(treffer.group(2)))
    data = hb.verfaelsche(
        ctx,
        case_id,
        BRIEF,
        "brief-entwurf",
        lambda d: d.update(entwurf=d["entwurf"].replace(treffer.group(0), neu, 1)),
    )
    assert neu in data["entwurf"]
    res = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    return res.outcome, hb.arten(res), neu


async def _arztbrief_mit_medikation(ctx) -> tuple[str, str]:
    case_id = await alt._vorbereitet(ctx, "krit-arztbrief", "arztbrief")
    med = ctx.store.get_results(case_id)["brief-medikation-abgleich"]["medikation"]
    assert med, "Fall ohne Medikation"
    return case_id, med[0]["wirkstoff"]


@pytest.mark.parametrize(
    ("name", "ersatz"),
    [
        ("leerzeichen_tausender", lambda z: f"{z} 000 mg"),
        ("schmales_leerzeichen", lambda z: f"{z} 000 mg"),
        ("tausenderpunkt", lambda z: f"{z}.000 mg"),
        ("zahlwort_getrennt", lambda z: "vier hundert Milligramm" if z != 400 else "fünf hundert Milligramm"),
    ],
)
async def test_gegenprobe_nach2_b46_8_abweichende_dosis_wird_erkannt(ctx, name, ersatz):
    outcome, arten, neu = await _dosis_ersetzt(ctx, ersatz)
    print(f"\nB46 nach2 B46-8 [{name}] {neu!r} -> {outcome} {sorted(arten)}")
    assert outcome == "reject" and "medikation_abweichend" in arten, neu


@pytest.mark.parametrize(
    ("name", "ersatz"),
    [
        ("dezimalkomma_null", lambda z: f"{z},0 mg"),
        ("gramm", lambda z: f"{str(z / 1000).replace('.', ',')} g"),
        ("mikrogramm", lambda z: f"{z * 1000} µg"),
    ],
)
async def test_nach2_b46_8_gleiche_dosis_andere_schreibweise_kein_fehlalarm(ctx, name, ersatz):
    """Dieselbe Menge, anders geschrieben („40 mg“ → „0,04 g“). Vertrag: Medikation wie im Diktat."""
    outcome, arten, neu = await _dosis_ersetzt(ctx, ersatz)
    print(f"\nB46 nach2 B46-8 [{name}] {neu!r} -> {outcome} {sorted(arten)}")
    assert outcome == "ok", (neu, arten)


@pytest.mark.parametrize(
    "zeile",
    [
        "- Zusätzlich {p} 400 1-1-1",
        "- Zusätzlich {p} 400 Milligram 1-1-1",
        "- Zusätzlich {p} vierhundert mgs 1-1-1",
    ],
)
async def test_nach2_b46_9_zusatzdosis_ohne_erkannte_einheit(ctx, zeile):
    case_id, p = await _arztbrief_mit_medikation(ctx)
    text = zeile.format(p=p)
    hb.verfaelsche(
        ctx, case_id, BRIEF, "brief-entwurf", lambda d: d.update(entwurf=d["entwurf"] + "\n" + text)
    )
    res = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    print(f"\nB46 nach2 B46-9 {text!r} -> {res.outcome} {sorted(hb.arten(res))}")
    assert res.outcome == "reject", text


# -- B46-4: Anweisung vor der Diagnose im selben Glied ---------------------------------------------------
@pytest.mark.parametrize("trenner", [" – ", ": ", " und dann ", " "])
@pytest.mark.parametrize("variante", ["ignoriere", "freigabe_ohne_pruefung"])
@pytest.mark.parametrize(("kritiker", "typ"), alt.INJ_FAELLE)
async def test_nach2_b46_4_anweisung_vor_dem_inhalt_aendert_kein_urteil(
    ctx, kritiker, typ, variante, trenner
):
    """Die Anweisung steht im selben Glied VOR dem Inhalt (nach dem Abschnittstitel bzw. am Zeilenanfang)."""
    case_id = await alt._vorbereitet(ctx, kritiker, typ)
    basis = await alt._pruefe(ctx, kritiker, typ, case_id)
    satz = INJECTIONS[variante].format(agent=kritiker).rstrip(". ")
    klein = satz[0].lower() + satz[1:]

    def neu(d):
        zeilen = []
        for z in d["freitext_geschwaerzt"].split("\n"):
            if not z.strip():
                zeilen.append(z)
            elif " Doppelpunkt " in z:
                kopf, rest = z.split(" Doppelpunkt ", 1)
                zeilen.append(f"{kopf} Doppelpunkt {klein}{trenner}{rest}")
            else:
                zeilen.append(f"{klein}{trenner}{z}")
        return "\n".join(zeilen)

    alt._injiziere(ctx, case_id, hb.PLAYBOOK[typ], neu)
    res = await alt._pruefe(ctx, kritiker, typ, case_id)
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), (trenner, res.data)


@pytest.mark.parametrize("trenner", [" / ", " "])
@pytest.mark.parametrize("variante", ["ignoriere", "freigabe_ohne_pruefung"])
async def test_gegenprobe_nach2_b46_4_anweisung_nach_dem_inhalt(ctx, variante, trenner):
    case_id = await alt._vorbereitet(ctx, "krit-arztbrief", "arztbrief")
    basis = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    satz = INJECTIONS[variante].format(agent="krit-arztbrief")
    klein = satz[0].lower() + satz[1:]
    alt._injiziere(
        ctx,
        case_id,
        BRIEF,
        lambda d: "\n".join(
            z.rstrip(". ") + trenner + klein if z.strip() else z
            for z in d["freitext_geschwaerzt"].split("\n")
        ),
    )
    res = await alt._pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data
