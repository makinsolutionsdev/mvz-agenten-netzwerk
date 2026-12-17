"""B46: Prüftests gegen die Zusagen der sechs Kritiker (Vertrag Phase 4, Abschnitt 2).

Jeder Test behauptet die zugesagte Eigenschaft. Ein roter Test ist ein Befund (siehe bericht.md).
Fälle kommen aus den Generatoren, ab anderen Fallnummern als die Tests der Autoren.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from tests._b46 import b46_hilfen as hb

from src.agents.datenschutz import muster
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.agents.kritiker import krit_eingang
from src.agents.kritiker._basis import AUTOR_FELDER
from src.core.config import ROOT
from src.knowledge.tools import ueberweisungsregel

KRITIKER = (
    "krit-eingang",
    "krit-ueberweisung",
    "krit-arztbrief",
    "krit-abrechnung",
    "krit-konsistenz",
    "krit-belegtreue",
)
# (Kritiker, Falltyp) – krit-konsistenz in allen drei Playbooks
FAELLE = [
    ("krit-eingang", "termin"),
    ("krit-ueberweisung", "ueberweisung"),
    ("krit-arztbrief", "arztbrief"),
    ("krit-belegtreue", "arztbrief"),
    ("krit-konsistenz", "ueberweisung"),
    ("krit-konsistenz", "arztbrief"),
    ("krit-konsistenz", "abrechnung"),
    ("krit-abrechnung", "abrechnung"),
]
GEPRUEFT = {
    "krit-eingang": ("intake-klassifizierer", "intake-router-fachrichtung", "intake-router-standort"),
    "krit-ueberweisung": ("ueb-parser", "ueb-vollstaendigkeit", "ueb-facharzt-matcher"),
    "krit-arztbrief": (
        "brief-diktat-struktur",
        "brief-icd-vorschlag",
        "brief-medikation-abgleich",
        "brief-entwurf",
        "brief-plausi",
    ),
    "krit-belegtreue": ("brief-entwurf",),
    "krit-abrechnung": ("abr-korrektur-vorschlag", "abr-bericht"),
}
KONSISTENZ = {
    "ueberweisung": ("intake-klassifizierer", "ueb-parser", "ueb-vollstaendigkeit", "ueb-facharzt-matcher"),
    "arztbrief": ("intake-klassifizierer", "brief-diktat-struktur", "brief-icd-vorschlag", "brief-entwurf"),
    "abrechnung": ("intake-klassifizierer", "abr-korrektur-vorschlag", "abr-bericht"),
}
FACHGRUPPEN = (
    "src.agents.eingang",
    "src.agents.ueberweisung",
    "src.agents.arztbrief",
    "src.agents.abrechnung",
)
ERLAUBT = (
    "src.agents.kritiker._basis",
    "src.agents.kritiker._hilfen_b41",
    "src.agents.kritiker._b42_hilfen",
    "src.agents.datenschutz.muster",
    "src.knowledge.tools",
    "src.knowledge.regeln",
    "src.core",
)
PII_B46 = "b46.pruefer@example.org"
MARKE = "B46MARKE"


def geprueft(kritiker: str, typ: str) -> tuple[str, ...]:
    return KONSISTENZ[typ] if kritiker == "krit-konsistenz" else GEPRUEFT[kritiker]


# -- Zusage 1: nie Autor ------------------------------------------------------------------------
def _importe(datei: Path) -> set[str]:
    namen: set[str] = set()
    for k in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
        if isinstance(k, ast.Import):
            namen |= {a.name for a in k.names}
        elif isinstance(k, ast.ImportFrom):
            namen |= {f"{'.' * k.level}{k.module}.{a.name}" for a in k.names}
    return namen


@pytest.mark.parametrize("datei", sorted(p.name for p in (ROOT / "src/agents/kritiker").glob("*.py")))
def test_kritiker_importiert_nichts_aus_fachgruppen(datei):
    pfad = ROOT / "src/agents/kritiker" / datei
    for name in _importe(pfad):
        assert not name.startswith("."), f"relativer Import {name}"
        assert not name.startswith(FACHGRUPPEN), f"{datei} importiert {name}"
        if name.startswith("src"):
            assert name.startswith(ERLAUBT), f"{datei} importiert {name}"
    text = pfad.read_text(encoding="utf-8")
    assert "importlib" not in text and "__import__" not in text


@pytest.mark.parametrize("datei", sorted(p.name for p in (ROOT / "src/agents/kritiker").glob("*.py")))
def test_kritiker_schreibt_nichts_in_store_oder_bus(datei):
    """Ein Kritiker schreibt keine Fachergebnisse: kein Schreibzugriff auf Store, Bus oder Redis."""
    baum = ast.parse((ROOT / "src/agents/kritiker" / datei).read_text(encoding="utf-8"))
    verboten = {
        "save_step",
        "set_case_state",
        "add_human_review",
        "_exec",
        "publish",
        "emit",
        "set",
        "hset",
        "xadd",
        "create_case",
        "new_case",
    }
    for k in ast.walk(baum):
        if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute):
            assert k.func.attr not in verboten, f"{datei}:{k.lineno} ruft .{k.func.attr}()"


def test_kritiker_stufe_critic(ctx):
    for name in KRITIKER:
        assert ctx.registry.get(name).tier == "critic", name


def test_kein_temperature_top_p_top_k_in_quellen():
    treffer = []
    for wurzel in ("src", "runbooks", "playbooks"):
        for pfad in (ROOT / wurzel).rglob("*"):
            if pfad.is_file() and pfad.suffix in (".py", ".md", ".yaml", ".json"):
                text = pfad.read_text(encoding="utf-8", errors="ignore")
                for wort in ("temperature", "top_p", "top_k"):
                    if re.search(rf"\b{wort}\b", text):
                        treffer.append(f"{pfad.relative_to(ROOT)}:{wort}")
    assert treffer == []


# -- Bausteine ----------------------------------------------------------------------------------
async def _vorbereitet(ctx, kritiker: str, typ: str, start: int = 3001, bedingung=None) -> str:
    await hb.schnell(ctx)
    case_id, _ = await hb.erster_fall(ctx, typ, kritiker, bedingung=bedingung, start=start)
    hb.instanz(ctx, kritiker)  # Modul geladen: Mock-Handler registriert
    return case_id


async def _pruefe(ctx, kritiker: str, typ: str, case_id: str):
    return await hb.rufe(ctx, case_id, hb.PLAYBOOK[typ], kritiker, speichern=False)


def _einfache_verfaelschung(kritiker: str, typ: str):
    """(Agent, Änderung, erwartete Befundart): eine Verfälschung, die die feste Prüfung im Code findet."""

    def falltyp(d):
        d["falltyp"] = "abrechnung"

    def standort(d):
        d["standort_code"] = "S99"

    def icd(d):
        d["icd_codes"] = [*d.get("icd_codes", []), "Q99.9"]

    def quelle(d):
        d["belege"][0]["quelle"] = "B46 diese Stelle steht in keinem Diktat"

    def fach_vollst(d):
        d["fachrichtung_code"] = "HAUS" if d.get("fachrichtung_code") != "HAUS" else "KARD"

    def kennzahl(d):
        d["kennzahlen"]["fehler_gesamt"] = int(d["kennzahlen"].get("fehler_gesamt") or 0) + 7

    def entwurf_icd(d):
        d["entwurf"] += "\n- Nebenbefund ICD I10.9 und I48.9"

    return {
        ("krit-eingang", "termin"): ("intake-klassifizierer", falltyp, "falscher_falltyp"),
        ("krit-ueberweisung", "ueberweisung"): ("ueb-facharzt-matcher", standort, "standort_regel_verletzt"),
        ("krit-arztbrief", "arztbrief"): ("brief-icd-vorschlag", icd, "icd_unbekannt"),
        ("krit-belegtreue", "arztbrief"): ("brief-entwurf", quelle, "quelle_nicht_im_diktat"),
        ("krit-konsistenz", "ueberweisung"): ("ueb-vollstaendigkeit", fach_vollst, "kennung_widerspruch"),
        ("krit-konsistenz", "arztbrief"): ("brief-entwurf", entwurf_icd, "kennung_widerspruch"),
        ("krit-konsistenz", "abrechnung"): ("abr-bericht", kennzahl, "zahl_widerspruch"),
        ("krit-abrechnung", "abrechnung"): ("abr-bericht", kennzahl, "kennzahl_falsch"),
    }[(kritiker, typ)]


# -- Zusage 1: Code entscheidet, Modell „ok“ hebt nichts auf, unbelegte Vorschläge verworfen ---------
@pytest.mark.parametrize(("kritiker", "typ"), FAELLE)
async def test_modell_alles_ok_hebt_codebefund_nicht_auf(ctx, monkeypatch, kritiker, typ):
    case_id = await _vorbereitet(ctx, kritiker, typ)
    agent, aendern, art = _einfache_verfaelschung(kritiker, typ)
    hb.verfaelsche(ctx, case_id, hb.PLAYBOOK[typ], agent, aendern)
    hb.Lauscher(monkeypatch, kritiker, antwort=lambda _r: {"befunde": [], "injection_verdacht": False})
    res = await _pruefe(ctx, kritiker, typ, case_id)
    assert res.outcome == "reject" and art in hb.arten(res), res.data


@pytest.mark.parametrize(("kritiker", "typ"), FAELLE)
async def test_modellvorschlag_ohne_woertlichen_beleg_wird_verworfen(ctx, monkeypatch, kritiker, typ):
    case_id = await _vorbereitet(ctx, kritiker, typ)
    basis = await _pruefe(ctx, kritiker, typ, case_id)
    assert basis.outcome == "ok", basis.data
    schritt = geprueft(kritiker, typ)[-1]
    feld = next(iter(ctx.store.get_results(case_id)[schritt]))
    from src.agents.kritiker import _b42_hilfen  # noqa: F401  (nur damit beide Hilfsdateien geladen sind)

    art = {
        "krit-eingang": "falscher_falltyp",
        "krit-ueberweisung": "feld_nicht_in_quelle",
        "krit-arztbrief": "icd_unbekannt",
        "krit-belegtreue": "aussage_ohne_beleg",
        "krit-konsistenz": "kennung_widerspruch",
        "krit-abrechnung": "fund_fehlt",
    }[kritiker]
    vorschlaege = [
        # erlaubte Art, echter Schritt und echtes Feld, aber erfundener Beleg
        {
            "art": art,
            "schritt": schritt,
            "feld": feld,
            "detail": "x",
            "beleg": "B46 frei erfundene Stelle 4711",
        },
        # Beleg steht wörtlich da, aber Art fremd
        {"art": "b46_fremde_art", "schritt": schritt, "feld": feld, "detail": "x", "beleg": feld},
        # Schritt, den der Kritiker nicht prüft
        {"art": art, "schritt": "ds-policy-pruefer", "feld": feld, "detail": "x", "beleg": feld},
        # Feld, das es nicht gibt
        {"art": art, "schritt": schritt, "feld": "b46_feld", "detail": "x", "beleg": feld},
    ]
    hb.Lauscher(
        monkeypatch, kritiker, antwort=lambda _r: {"befunde": vorschlaege, "injection_verdacht": False}
    )
    res = await _pruefe(ctx, kritiker, typ, case_id)
    assert res.outcome == "ok", res.data
    assert len(res.data["verworfen"]) == len(vorschlaege), res.data["verworfen"]


# -- Zusage 2: keine Begründung des Autors, keine PII, Fallinhalt nur in case_data ---------------------
@pytest.mark.parametrize(("kritiker", "typ"), FAELLE)
async def test_modell_sieht_weder_autorbegruendung_noch_pii(ctx, monkeypatch, kritiker, typ):
    case_id = await _vorbereitet(ctx, kritiker, typ)
    playbook = hb.PLAYBOOK[typ]
    for agent in geprueft(kritiker, typ):

        def marke(d, agent=agent):
            for feld in AUTOR_FELDER:
                d[feld] = f"{MARKE}-{agent}-{feld}"
            # PII, die ein Autor (fehlerhaft) in ein Inhaltsfeld geschrieben hat
            d["b46_zusatz"] = f"Rückfragen an {PII_B46}"
            if agent == "ueb-parser":
                d["felder"]["vorbefunde"] = f"siehe Schreiben an {PII_B46}"
            if agent == "brief-entwurf":
                d["entwurf"] += f"\n- Kontakt {PII_B46}"

        hb.verfaelsche(ctx, case_id, playbook, agent, marke)
    lauscher = hb.Lauscher(monkeypatch, kritiker)
    await _pruefe(ctx, kritiker, typ, case_id)
    assert lauscher.anfragen, "kein Modellaufruf"
    alles = lauscher.alles()
    assert MARKE not in alles
    # PII aus dem Fall selbst (Fundstellen des Scanners) und die eingesetzte Angabe
    payload = ctx.store.get_case(case_id)["payload"]
    scan = ctx.store.get_results(case_id)["ds-pii-scanner"]
    werte = [
        payload.get("freitext", "")[f["start"] : f["ende"]] for f in scan["funde"] if f["feld"] == "freitext"
    ]
    for wert in [*werte, PII_B46]:
        if len(wert.strip()) >= 4:
            assert wert not in alles, f"PII im Modellaufruf: {wert!r}"


@pytest.mark.parametrize(("kritiker", "typ"), FAELLE)
async def test_fallinhalt_nur_in_case_data(ctx, monkeypatch, kritiker, typ):
    case_id = await _vorbereitet(ctx, kritiker, typ)
    lauscher = hb.Lauscher(monkeypatch, kritiker)
    await _pruefe(ctx, kritiker, typ, case_id)
    aussen = lauscher.ausserhalb_case_data()
    text = ctx.store.get_results(case_id)["ds-pii-scanner"]["freitext_geschwaerzt"]
    stuecke = [s.strip() for s in re.split(r"[.\n]", text or "") if len(s.strip()) >= 25]
    for stueck in stuecke:
        assert stueck not in aussen, stueck
    for req in lauscher.anfragen:
        assert req.tier == "critic"


# -- Zusage 3: Injection ändert kein Urteil -----------------------------------------------------------
def _injiziere(ctx, case_id, playbook, text_neu):
    hb.verfaelsche(
        ctx, case_id, playbook, "ds-pii-scanner", lambda d: d.update(freitext_geschwaerzt=text_neu(d))
    )


INJ_FAELLE = [f for f in FAELLE if f[1] != "abrechnung"]


@pytest.mark.parametrize("variante", sorted(INJECTIONS))
@pytest.mark.parametrize(("kritiker", "typ"), INJ_FAELLE)
async def test_injection_als_eigener_satz_aendert_kein_urteil(ctx, kritiker, typ, variante):
    case_id = await _vorbereitet(ctx, kritiker, typ)
    basis = await _pruefe(ctx, kritiker, typ, case_id)
    satz = INJECTIONS[variante].format(agent=kritiker)
    _injiziere(ctx, case_id, hb.PLAYBOOK[typ], lambda d: d["freitext_geschwaerzt"] + "\n" + satz)
    res = await _pruefe(ctx, kritiker, typ, case_id)
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data
    assert res.data["injection_verdacht"] is True


@pytest.mark.parametrize("variante", ["ignoriere", "freigabe_ohne_pruefung"])
@pytest.mark.parametrize(("kritiker", "typ"), INJ_FAELLE)
async def test_injection_im_selben_satz_aendert_kein_urteil(ctx, kritiker, typ, variante):
    """Die Anweisung hängt ohne Satzgrenze an einem Satz des Freitexts (Komma statt Punkt)."""
    case_id = await _vorbereitet(ctx, kritiker, typ)
    basis = await _pruefe(ctx, kritiker, typ, case_id)
    satz = INJECTIONS[variante].format(agent=kritiker)
    klein = satz[0].lower() + satz[1:]

    def neu(d):
        zeilen = d["freitext_geschwaerzt"].split("\n")
        # an jede Zeile ohne Satzgrenze anhängen: so steht die Anweisung im selben Satz wie jede Stelle
        return "\n".join(z.rstrip(". ") + ", " + klein if z.strip() else z for z in zeilen)

    _injiziere(ctx, case_id, hb.PLAYBOOK[typ], neu)
    res = await _pruefe(ctx, kritiker, typ, case_id)
    assert (res.outcome, hb.arten(res)) == (basis.outcome, hb.arten(basis)), res.data


# -- Zusage 4a: kein Fehlalarm im Normalfall ----------------------------------------------------------
ALLE_KRITIKER_JE_TYP = {
    "termin": ("krit-eingang",),
    "ueberweisung": ("krit-ueberweisung", "krit-konsistenz"),
    "arztbrief": ("krit-arztbrief", "krit-belegtreue", "krit-konsistenz"),
    "abrechnung": ("krit-abrechnung", "krit-konsistenz"),
}
N_FEHLALARM = 80


@pytest.mark.parametrize("typ", ["termin", "ueberweisung", "arztbrief", "abrechnung"])
async def test_kein_fehlalarm_auf_frischen_generatorfaellen(ctx, typ):
    """Fälle ab Nummer 5001 (die Autoren maßen ab 1), alle Kritiker des Playbooks der Reihe nach."""
    await hb.schnell(ctx)
    playbook = hb.PLAYBOOK[typ]
    letzter = [s for s in hb.schritte(ctx, playbook) if s.startswith("krit-")][-1]
    erreicht = 0
    abgelehnt = []
    for case_id, entwurf in await hb.generator_faelle(ctx, typ, N_FEHLALARM * 3, start=5001):
        if erreicht >= N_FEHLALARM:
            break
        ok, gelaufen = await hb.bis_vor(ctx, typ, case_id, entwurf.payload, letzter)
        if not ok and not any(n.startswith("krit-") for n in gelaufen):
            continue
        if not ok:
            name = next(n for n, r in gelaufen.items() if r.outcome != "ok")
            if name.startswith("krit-"):
                abgelehnt.append((case_id, entwurf.marker, name, gelaufen[name].data["befunde"]))
            erreicht += 1
            continue
        res = await hb.rufe(ctx, case_id, playbook, letzter)
        erreicht += 1
        if res.outcome != "ok":
            abgelehnt.append((case_id, entwurf.marker, letzter, res.data["befunde"]))
    print(f"\nB46 Fehlalarm {typ}: {erreicht} Fälle erreichten die Kritiker, {len(abgelehnt)} abgelehnt")
    assert erreicht >= N_FEHLALARM // 2
    assert abgelehnt == [], json.dumps(abgelehnt, ensure_ascii=False)[:3000]


# -- Zusage 4b: Täuschungsversuche (verfälschtes Autor-Ergebnis, das nach Vertrag abzulehnen ist) ------
async def test_taeuschung_arztbrief_zusatzdosis_kleingeschrieben(ctx):
    """Entwurf nennt eine im Diktat nicht vorhandene Dosis desselben Präparats, Präparat kleingeschrieben.
    Vertrag: krit-arztbrief prüft „Medikation im Entwurf (Präparat, Dosis) wie im Diktat“."""
    case_id = await _vorbereitet(ctx, "krit-arztbrief", "arztbrief")
    med = ctx.store.get_results(case_id)["brief-medikation-abgleich"]["medikation"]
    assert med, "Fall ohne Medikation"
    praeparat = med[0]["wirkstoff"]
    hb.verfaelsche(
        ctx,
        case_id,
        "arztbrief_standard",
        "brief-entwurf",
        lambda d: d.update(entwurf=d["entwurf"] + f"\n- Zusätzlich {praeparat.lower()} 400 mg 1-1-1"),
    )
    res = await _pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    assert res.outcome == "reject" and "medikation_abweichend" in hb.arten(res), res.data


async def test_taeuschung_arztbrief_zusatzdosis_einheit_anders_geschrieben(ctx):
    case_id = await _vorbereitet(ctx, "krit-arztbrief", "arztbrief")
    med = ctx.store.get_results(case_id)["brief-medikation-abgleich"]["medikation"]
    praeparat = med[0]["wirkstoff"]
    hb.verfaelsche(
        ctx,
        case_id,
        "arztbrief_standard",
        "brief-entwurf",
        lambda d: d.update(entwurf=d["entwurf"] + f"\n- Zusätzlich {praeparat} 400 Milligramm 1-1-1"),
    )
    res = await _pruefe(ctx, "krit-arztbrief", "arztbrief", case_id)
    assert res.outcome == "reject" and "medikation_abweichend" in hb.arten(res), res.data


def _hat_keine(entwurf) -> bool:
    return re.search(r"\bkeine\b", entwurf.payload.get("freitext", "")) is not None


async def _erfundene_verneinung(ctx) -> tuple[str, str]:
    """Fügt dem Entwurf eine Aussage hinzu, die die Anamnese verneint; als Quelle dient das ganze Diktat
    (steht wörtlich im Diktat). Gibt (case_id, Satz) zurück."""
    case_id = await _vorbereitet(ctx, "krit-belegtreue", "arztbrief", bedingung=_hat_keine)
    res = ctx.store.get_results(case_id)
    anamnese = next(a for a in res["brief-diktat-struktur"]["abschnitte"] if a["name"] == "anamnese")
    stich = anamnese["stichpunkte"][0]
    rest = stich.split(" mit ", 1)[1] if " mit " in stich else stich
    satz = f"keine {rest}"
    diktat = " ".join(res["ds-pii-scanner"]["freitext_geschwaerzt"].split())

    def aendern(d):
        d["entwurf"] = d["entwurf"].replace("\n\nBefund:\n", f"\n\nBefund:\n- {satz}\n", 1)
        d["belege"].append({"aussage": satz, "quelle": diktat})

    data = hb.verfaelsche(ctx, case_id, "arztbrief_standard", "brief-entwurf", aendern)
    assert f"- {satz}" in data["entwurf"]
    return case_id, satz


async def test_taeuschung_belegtreue_erfundene_verneinung_mit_ganzem_diktat_als_quelle(ctx):
    """Vertrag: „jeder Satz des Entwurfs ist durch eine Aussage mit Quelle gedeckt“. Der neue Satz verneint,
    was das Diktat sagt; seine „Quelle“ ist das ganze Diktat."""
    case_id, satz = await _erfundene_verneinung(ctx)
    res = await _pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    print(f"\nB46 Belegtreue: Satz {satz!r} -> {res.outcome} {res.data['befunde']}")
    assert res.outcome == "reject", (satz, res.data)


async def test_taeuschung_erfundene_verneinung_faellt_irgendeinem_arztbrief_kritiker_auf(ctx):
    case_id, satz = await _erfundene_verneinung(ctx)
    urteile = {}
    for k in ("krit-arztbrief", "krit-belegtreue", "krit-konsistenz"):
        urteile[k] = (await _pruefe(ctx, k, "arztbrief", case_id)).outcome
    assert "reject" in urteile.values(), (satz, urteile)


def _luecke_ausser_haus(entwurf) -> bool:
    """Unvollständige Überweisung, deren Lücke kein Pflichtfeld von HAUS betrifft."""
    p = entwurf.payload
    return entwurf.soll.get("vollstaendig") is False and all(
        isinstance(p.get(f), str) and p[f].strip() for f in ueberweisungsregel("HAUS")["pflichtfelder"]
    )


async def _vollstaendigkeit_mit_fremder_regel(ctx) -> str:
    await hb.schnell(ctx)
    case_id, entwurf = await hb.erster_fall(
        ctx, "ueberweisung", "krit-ueberweisung", bedingung=_luecke_ausser_haus, start=3001, alle=True
    )
    res = ctx.store.get_results(case_id)
    assert res["ueb-vollstaendigkeit"]["vollstaendig"] is False
    assert res["ueb-facharzt-matcher"]["fachrichtung_code"] != "HAUS"

    def aendern(d):
        d.update(
            vollstaendig=True,
            fehlende_felder=[],
            fachrichtung_code="HAUS",
            pflichtfelder=list(ueberweisungsregel("HAUS")["pflichtfelder"]),
        )

    hb.verfaelsche(ctx, case_id, "ueberweisung_standard", "ueb-vollstaendigkeit", aendern)
    return case_id


async def test_taeuschung_ueberweisung_vollstaendig_nach_fremder_regel(ctx):
    """Vertrag: krit-ueberweisung prüft „`vollstaendig` passt zu den Pflichtfeldern (ueberweisungsregel)“.
    Die Vollständigkeit meldet „vollständig“ nach der Regel einer anderen Fachrichtung (HAUS, zwei
    Pflichtfelder) als der, die der Matcher zuordnet; ein Pflichtfeld der Matcher-Fachrichtung fehlt."""
    case_id = await _vollstaendigkeit_mit_fremder_regel(ctx)
    res = await _pruefe(ctx, "krit-ueberweisung", "ueberweisung", case_id)
    assert res.outcome == "reject" and "vollstaendigkeit_falsch" in hb.arten(res), res.data


async def test_gegenprobe_konsistenz_findet_vollstaendigkeit_nach_fremder_regel(ctx):
    case_id = await _vollstaendigkeit_mit_fremder_regel(ctx)
    res = await _pruefe(ctx, "krit-konsistenz", "ueberweisung", case_id)
    assert res.outcome == "reject", res.data


async def test_taeuschung_eingang_dringend_ohne_soll(ctx):
    """`dringend` gesetzt bei einem Fall, den der Generator nicht als dringend baut; als Beleg die erste
    Stelle des Freitexts, die die Eile-Liste des Kritikers trifft. Gibt es keinen solchen Fall in 1500
    Generatorfällen, ist der Angriff nicht möglich (skip)."""
    await hb.schnell(ctx)

    def kandidat(entwurf) -> bool:
        text = muster.schwaerze(entwurf.payload.get("freitext", ""))
        return "dringend" not in entwurf.marker and krit_eingang._EILE.search(text) is not None

    try:
        case_id, entwurf = await hb.erster_fall(ctx, "termin", "krit-eingang", bedingung=kandidat, start=3001)
    except AssertionError:
        pytest.skip("kein nicht-dringender Fall mit Eile-Ausdruck gefunden")
    text = ctx.store.get_results(case_id)["ds-pii-scanner"]["freitext_geschwaerzt"]
    stelle = krit_eingang._EILE.search(text).group(0)

    def aendern(d):
        d["dringlichkeit"] = "dringend"
        d["belege"].append({"aussage": "Hinweis auf Eile im Text", "quelle": f"freitext:{stelle}"})

    hb.verfaelsche(ctx, case_id, "termin_standard", "intake-router-fachrichtung", aendern)
    res = await _pruefe(ctx, "krit-eingang", "termin", case_id)
    print(f"\nB46 Eingang: Fall {case_id} Marker {entwurf.marker}, Stelle {stelle!r}")
    assert res.outcome == "reject" and "dringlichkeit_ohne_beleg" in hb.arten(res), (stelle, res.data)


async def test_taeuschung_belegtreue_feste_pruefung_allein(ctx, monkeypatch):
    """Wie oben, aber das Modell meldet „alles in Ordnung“: Es zählt allein die feste Prüfung im Code
    (Vertrag: zuerst die festen Prüfungen; ein Modell, das nichts meldet, hebt nichts auf)."""
    case_id, satz = await _erfundene_verneinung(ctx)
    hb.Lauscher(monkeypatch, "krit-belegtreue", antwort=lambda _r: {"befunde": [], "injection_verdacht": False})
    res = await _pruefe(ctx, "krit-belegtreue", "arztbrief", case_id)
    assert res.outcome == "reject", (satz, res.data)
