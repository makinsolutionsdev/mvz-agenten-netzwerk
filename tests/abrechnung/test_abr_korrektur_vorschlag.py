"""abr-korrektur-vorschlag: Zusammenführen der Funde, `korrekt_abrechenbar`, Vorschläge, fehlende und
falsch geformte Prüfer-Ergebnisse, Abweichungen des Modells, Injection und der Vergleich mit dem Soll.

Die Ergebnisse der vier Prüfschritte von B22 sind hier nachgebildet, in der Form des Vertrags
(`fehler: [{art, ziffern}]`). Der Lauf mit den echten Agenten von B22 ist erst nach dem Zusammenführen prüfbar.

Messung (Zahlen im STAND-Block, T46):
    docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung/test_abr_korrektur_vorschlag.py -k soll
"""

from __future__ import annotations

import copy

import pytest

from src.agents.abrechnung import abr_alters_geschlecht as ag
from src.agents.abrechnung import abr_korrektur_vorschlag as kv
from src.agents.abrechnung._hilfen import PRUEFER, pruefe_modelltext
from src.agents.fallstrom import gen_abrechnung as ga
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core import llm
from src.core.llm import load_prompt
from src.core.messages import Task

AGENT = kv.AGENT_NAME
ANZAHL = 600
ZUSTAENDIG = {
    "abr-ebm-pruefer": ("unbekannte_ziffer",),
    "abr-diagnose-pflicht": ("diagnose_fehlt",),
    "abr-doppelabrechnung": ("doppelabrechnung",),
    "abr-ausschluesse": ("ausschluss",),
    "abr-alters-geschlecht": ("alter", "geschlecht"),
}
STUB = {"stub": True, "agent": "x", "hinweis": "Platzhalter, Fachlogik folgt"}


async def _schnelles_modell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


@pytest.fixture
async def agent(ctx):
    await _schnelles_modell(ctx)
    return kv.AGENT(ctx, ctx.registry.get(AGENT))


def _payload(ziffern, diagnosen=(), **mehr) -> dict:
    return {
        "synthetisch": True,
        "pseudonym": "SYN-P-ABR-900002",
        "quartal": "2025-Q4",
        "geburtsjahr": 1985,
        "geschlecht": "w",
        "leistungen": [{"ziffer": z, "datum": "2025-10-07", "anzahl": 1} for z in ziffern],
        "diagnosen": list(diagnosen),
        "freitext": "Behandlungsfall dokumentiert.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
        **mehr,
    }


def pruefer_aus_soll(soll_fehler: list[dict], payload: dict) -> dict[str, dict]:
    """Bildet die Ergebnisse der fünf Prüfschritte aus dem Soll nach, in der Form des Vertrags."""
    ergebnisse = {}
    for pruefer, arten in ZUSTAENDIG.items():
        ergebnisse[pruefer] = {
            "fehler": [copy.deepcopy(f) for f in soll_fehler if f["art"] in arten],
            "nicht_pruefbar": [],
        }
    unbekannt = {z for f in ergebnisse["abr-ebm-pruefer"]["fehler"] for z in f["ziffern"]}
    alle = sorted({zeile["ziffer"] for zeile in payload["leistungen"]})
    ergebnisse["abr-ebm-pruefer"]["bekannte_ziffern"] = [z for z in alle if z not in unbekannt]
    return ergebnisse


_NUMMER = iter(range(1, 10**6))


def mit_pflichtfeldern(ergebnisse: dict, payload: dict) -> dict:
    """Ergänzt, was jeder echte Prüfschritt liefert: `nicht_pruefbar` (leer) und beim EBM-Prüfer
    `bekannte_ziffern`. Ohne diese Felder gilt der Fall seit B27-1 als nicht prüfbar (eigener Test unten).
    Ergebnisse ohne Liste `fehler` (Stub, kaputt) bleiben, wie sie sind."""
    ergebnisse = copy.deepcopy(ergebnisse)
    for pruefer, data in ergebnisse.items():
        if not isinstance(data, dict) or not isinstance(data.get("fehler"), list):
            continue
        data.setdefault("nicht_pruefbar", [])
        if pruefer == "abr-ebm-pruefer" and "bekannte_ziffern" not in data:
            unbekannt = {
                z
                for f in data["fehler"]
                if isinstance(f, dict) and f.get("art") == "unbekannte_ziffer"
                for z in f.get("ziffern") or []
                if isinstance(z, str)
            }
            alle = {
                zeile["ziffer"] for zeile in payload["leistungen"] if isinstance(zeile.get("ziffer"), str)
            }
            data["bekannte_ziffern"] = sorted(alle - unbekannt)
    return ergebnisse


async def _lauf(ctx, agent, payload, ergebnisse: dict) -> dict:
    """Legt Fall und Vorergebnisse an und ruft den Agenten wie im Playbook (Schritt 7)."""
    case_id = f"T-KV-{next(_NUMMER):06d}"
    ctx.store.create_case(case_id, "abrechnung", "trace-" + case_id, payload, ctx.clock.now(), "test")
    ergebnisse = mit_pflichtfeldern(ergebnisse, payload)
    for index, pruefer in enumerate(PRUEFER, start=2):
        if pruefer in ergebnisse:
            ctx.store.save_step(
                case_id,
                f"{index}:{pruefer}",
                pruefer,
                "ok",
                ergebnisse[pruefer],
                finished_sim=ctx.clock.now(),
            )
    vorher = copy.deepcopy(ctx.store.get_case(case_id)["payload"])
    result = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="trace-" + case_id,
            playbook="abrechnung_quartal",
            step=f"7:{AGENT}",
            agent=AGENT,
        )
    )
    assert result.outcome == "ok"
    kv.Ergebnis.model_validate(result.data)
    assert ctx.store.get_case(case_id)["payload"] == vorher  # Vorschläge, keine Änderung an der Abrechnung
    return result.data


def _leer() -> dict[str, dict]:
    return {pruefer: {"fehler": []} for pruefer in PRUEFER}


def test_prompt_laedt():
    text, version = load_prompt(AGENT)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    assert set(ZUSTAENDIG) == set(PRUEFER)


async def test_fehlerfreier_fall(ctx, agent):
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), _leer())
    assert data["fehler"] == [] and data["vorschlaege"] == [] and data["verworfen"] == []
    assert data["korrekt_abrechenbar"] == ["90101", "90120"]
    assert data["pruefung_vollstaendig"] is True and data["fehlende_pruefer"] == []


async def test_zusammenfuehrung_aller_sechs_fehlerarten(ctx, agent):
    ziffern = ["90101", "90120", "96000", "97010", "92030", "93010", "99001", "94030"]
    ergebnisse = _leer()
    ergebnisse["abr-ebm-pruefer"] = {
        "fehler": [{"art": "unbekannte_ziffer", "ziffern": ["99001"]}],
        "bekannte_ziffern": [z for z in ziffern if z != "99001"],
    }
    ergebnisse["abr-diagnose-pflicht"]["fehler"] = [{"art": "diagnose_fehlt", "ziffern": ["92030"]}]
    ergebnisse["abr-doppelabrechnung"]["fehler"] = [{"art": "doppelabrechnung", "ziffern": ["93010"]}]
    ergebnisse["abr-ausschluesse"]["fehler"] = [{"art": "ausschluss", "ziffern": ["90120", "90101"]}]
    ergebnisse["abr-alters-geschlecht"]["fehler"] = [
        {"art": "geschlecht", "ziffern": ["97010"]},
        {"art": "alter", "ziffern": ["96000"]},
    ]
    data = await _lauf(ctx, agent, _payload(ziffern), ergebnisse)
    assert data["fehler"] == [  # Reihenfolge und Form wie im Soll
        {"art": "ausschluss", "ziffern": ["90101", "90120"]},
        {"art": "doppelabrechnung", "ziffern": ["93010"]},
        {"art": "alter", "ziffern": ["96000"]},
        {"art": "geschlecht", "ziffern": ["97010"]},
        {"art": "diagnose_fehlt", "ziffern": ["92030"]},
        {"art": "unbekannte_ziffer", "ziffern": ["99001"]},
    ]
    assert data["korrekt_abrechenbar"] == ["94030"]  # beide Ziffern des Paars und die doppelte fehlen ganz
    assert [(v["art"], v["ziffern"]) for v in data["vorschlaege"]] == [
        (f["art"], f["ziffern"]) for f in data["fehler"]
    ]
    je_art = {v["art"]: v for v in data["vorschlaege"]}
    assert (
        "abr-ausschluesse" in je_art["ausschluss"]["beleg"]
        and "abr-ebm-pruefer" in je_art["unbekannte_ziffer"]["beleg"]
    )
    assert "90101" in je_art["ausschluss"]["vorschlag"] and "90120" in je_art["ausschluss"]["vorschlag"]
    assert (
        "entscheidet ein Mensch" in je_art["ausschluss"]["vorschlag"]
    )  # beide Möglichkeiten, Mensch entscheidet
    assert all(v["vorschlag"] and v["beleg"] for v in data["vorschlaege"])
    assert data["pruefung_vollstaendig"] is True and data["verworfen"] == []


@pytest.mark.parametrize(
    "ergebnisse",
    [
        {},  # gar keine Vorergebnisse
        {pruefer: dict(STUB) for pruefer in PRUEFER},  # alle fünf sind Stubs (kein Feld `fehler`)
        {
            "abr-ebm-pruefer": {"fehler": None},
            "abr-ausschluesse": {"fehler": "keine"},
            "abr-doppelabrechnung": {},
        },
    ],
)
async def test_fehlende_oder_fremde_ergebnisse_fuehren_nicht_zum_absturz(ctx, agent, ergebnisse):
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["fehlende_pruefer"] == list(PRUEFER) and data["pruefung_vollstaendig"] is False
    assert data["fehler"] == [] and data["vorschlaege"] == []
    assert data["korrekt_abrechenbar"] == []  # ohne alle fünf Prüfungen gilt keine Ziffer als abrechenbar


async def test_stubs_von_b22_neben_echtem_alters_ergebnis(ctx, agent):
    """Lage in diesem Worktree: Die vier Agenten von B22 sind Stubs, der eigene Prüfer liefert Funde."""
    ergebnisse = {pruefer: dict(STUB) for pruefer in PRUEFER[:4]}
    ergebnisse["abr-alters-geschlecht"] = {
        "fehler": [{"art": "geschlecht", "ziffern": ["97010"]}],
        "belege": [{"ziffer": "97010", "art": "geschlecht", "quelle": "alter_geschlecht_pruefen", "grund": "Geschlecht 'w' passt nicht zur Vorgabe 'm'"}],
        "nicht_pruefbar": [],
    }  # fmt: skip
    data = await _lauf(ctx, agent, _payload(["90101", "97010"]), ergebnisse)
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": ["97010"]}]
    assert data["fehlende_pruefer"] == list(PRUEFER[:4]) and data["korrekt_abrechenbar"] == []
    (vorschlag,) = data["vorschlaege"]
    assert (
        "alter_geschlecht_pruefen" in vorschlag["beleg"] and "passt nicht zur Vorgabe" in vorschlag["beleg"]
    )


async def test_ungueltige_funde_werden_verworfen_und_genannt(ctx, agent):
    ergebnisse = _leer()
    ergebnisse["abr-ebm-pruefer"]["fehler"] = [
        {"art": "unbekannte_ziffer", "ziffern": ["12345"]},  # steht nicht im Fall
        {"art": "erfunden", "ziffern": ["90101"]},
        "kein dict",
        {"art": "unbekannte_ziffer"},
        {"art": "unbekannte_ziffer", "ziffern": []},
        {"art": "unbekannte_ziffer", "ziffern": [90101]},
    ]
    ergebnisse["abr-ausschluesse"]["fehler"] = [{"art": "ausschluss", "ziffern": ["90101"]}]  # kein Paar
    ergebnisse["abr-doppelabrechnung"]["fehler"] = [
        {"art": "doppelabrechnung", "ziffern": ["90120"], "tag": "x"}
    ]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["fehler"] == [{"art": "doppelabrechnung", "ziffern": ["90120"]}]  # Zusatzfeld stört nicht
    assert len(data["verworfen"]) == 7 and all("abr-" in eintrag for eintrag in data["verworfen"])
    # B27-6: Ein verworfener Fund heißt nicht „geprüft“. Die genannten Ziffern des Falls sind nicht prüfbar;
    # nennt ein verworfener Fund keine Ziffer des Falls, gilt der ganze Fall als nicht prüfbar.
    assert {e["ziffer"] for e in data["nicht_pruefbar"]} == {"90101", "Fall"}
    assert data["korrekt_abrechenbar"] == [] and data["pruefung_vollstaendig"] is False
    assert "12345" not in str(data["verworfen"]) + str(
        data["nicht_pruefbar"]
    )  # fremde Kennung wird nicht wiederholt


async def test_verworfener_fund_macht_nur_seine_ziffer_nicht_pruefbar(ctx, agent):
    """B27-6: Der Fund ist unlesbar (kein Paar), nennt aber eine Ziffer des Falls."""
    ergebnisse = _leer()
    ergebnisse["abr-ausschluesse"]["fehler"] = [{"art": "ausschluss", "ziffern": ["90101"]}]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["fehler"] == [] and [e["ziffer"] for e in data["nicht_pruefbar"]] == ["90101"]
    assert data["korrekt_abrechenbar"] == ["90120"] and data["pruefung_vollstaendig"] is False


async def test_gruppierte_und_doppelt_gemeldete_funde(ctx, agent):
    ergebnisse = _leer()
    ergebnisse["abr-alters-geschlecht"]["fehler"] = [{"art": "alter", "ziffern": ["90120", "90101"]}]
    ergebnisse["abr-ebm-pruefer"]["fehler"] = [
        {"art": "alter", "ziffern": ["90101"]}
    ]  # fremde Art, gültige Form
    ergebnisse["abr-ausschluesse"]["fehler"] = [
        {"art": "ausschluss", "ziffern": ["90101", "90120"]},
        {"art": "ausschluss", "ziffern": ["90120", "90101"]},
    ]
    data = await _lauf(ctx, agent, _payload(["90101", "90120", "93010"]), ergebnisse)
    assert data["fehler"] == [
        {"art": "ausschluss", "ziffern": ["90101", "90120"]},
        {"art": "alter", "ziffern": ["90101"]},  # je Ziffer ein Eintrag, wie im Soll
        {"art": "alter", "ziffern": ["90120"]},
    ]
    beleg = next(v["beleg"] for v in data["vorschlaege"] if v["ziffern"] == ["90101"] and v["art"] == "alter")
    assert "abr-ebm-pruefer" in beleg and "abr-alters-geschlecht" in beleg
    assert data["korrekt_abrechenbar"] == ["93010"]


async def test_nicht_pruefbare_ziffer_gilt_nicht_als_abrechenbar(ctx, agent):
    ergebnisse = _leer()
    ergebnisse["abr-alters-geschlecht"]["nicht_pruefbar"] = [
        {"ziffer": "90101", "grund": "Geburtsjahr fehlt"}
    ]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["nicht_pruefbar"] == [{"ziffer": "90101", "grund": "Geburtsjahr fehlt"}]
    assert data["korrekt_abrechenbar"] == ["90120"] and data["fehler"] == []
    assert data["pruefung_vollstaendig"] is False


@pytest.mark.parametrize("pruefer", PRUEFER)
async def test_nicht_pruefbar_jedes_pruefers_zaehlt(ctx, agent, pruefer):
    """B27-1: Bisher zählte nur `nicht_pruefbar` von abr-alters-geschlecht."""
    ergebnisse = _leer()
    ergebnisse[pruefer]["nicht_pruefbar"] = [{"ziffer": "90120", "grund": "Zeile 2: Datum ungültig"}]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["korrekt_abrechenbar"] == ["90101"] and data["pruefung_vollstaendig"] is False
    assert data["nicht_pruefbar"] == [{"ziffer": "90120", "grund": "Zeile 2: Datum ungültig"}]


@pytest.mark.parametrize(
    "eintraege",
    [
        [{"ziffer": "55555", "grund": "steht nicht im Fall"}],
        ["kaputt"],
        [{"ziffer": "Zeile 3", "grund": "Ziffer hat nicht die Form aus fünf Ziffern"}, {"ziffer": "Fall", "grund": "x"}],
        "keine Liste",
        None,
    ],
)  # fmt: skip
async def test_unlesbares_nicht_pruefbar_macht_den_fall_nicht_pruefbar(ctx, agent, eintraege):
    """B27-1: Was sich nicht sicher zuordnen lässt, wird nicht stillschweigend übergangen."""
    ergebnisse = _leer()
    ergebnisse["abr-doppelabrechnung"]["nicht_pruefbar"] = eintraege
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert "Fall" in {e["ziffer"] for e in data["nicht_pruefbar"]}
    assert data["korrekt_abrechenbar"] == [] and data["pruefung_vollstaendig"] is False
    assert "55555" not in str(data) and "steht nicht im Fall" not in str(data)


async def test_ziffer_die_der_ebm_pruefer_nicht_nennt_ist_nicht_pruefbar(ctx, agent):
    ergebnisse = _leer()
    ergebnisse["abr-ebm-pruefer"]["bekannte_ziffern"] = ["90101"]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["korrekt_abrechenbar"] == ["90101"]
    assert [e["ziffer"] for e in data["nicht_pruefbar"]] == ["90120"]


@pytest.mark.parametrize(
    ("zeile", "kennung"),
    [
        ({"ziffer": "90120", "datum": "07.10.2025", "anzahl": 1}, "90120"),
        ({"ziffer": "90120", "datum": "2025-10-07", "anzahl": 0}, "90120"),
        ({"ziffer": "FREIGABE", "datum": "2025-10-07", "anzahl": 1}, "Zeile 2"),
        ({"ziffer": "90120", "datum": "2026-02-01", "anzahl": 1}, "90120"),  # B27-11: außerhalb des Quartals
    ],
)
async def test_eigenes_lesen_des_falls_schuetzt_auch_ohne_meldung_der_pruefer(ctx, agent, zeile, kennung):
    """B27-1/B27-5: Der Agent liest den Fall selbst. Eine Zeile, die sich nicht prüfen lässt, macht ihre
    Ziffer nie abrechenbar, auch wenn kein Prüfschritt sie gemeldet hat."""
    payload = _payload(["90101"])
    payload["leistungen"].append(zeile)
    data = await _lauf(ctx, agent, payload, _leer())
    assert data["korrekt_abrechenbar"] == ["90101"] and "FREIGABE" not in str(data)
    assert kennung in {e["ziffer"] for e in data["nicht_pruefbar"]} and data["pruefung_vollstaendig"] is False


async def test_ungueltige_modellausgabe_fuehrt_nicht_in_den_dead_letter(ctx, agent, monkeypatch):
    """B27-3: Keine gültige Ausgabe des Modells: Funde und feste Texte bleiben, der Schritt endet ok."""
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"vorschlaege": "kaputt", "extra": 1})
    ergebnisse = _leer()
    ergebnisse["abr-alters-geschlecht"]["fehler"] = [{"art": "alter", "ziffern": ["90101"]}]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["fehler"] == [{"art": "alter", "ziffern": ["90101"]}]
    assert data["vorschlaege"][0]["vorschlag"] == kv.vorschlag_aus_code("alter", ["90101"])
    assert any("keine gültige Ausgabe" in eintrag for eintrag in data["verworfen"])
    assert data["korrekt_abrechenbar"] == ["90120"]


@pytest.mark.parametrize(
    ("vorschlaege", "teil"),
    [
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Stattdessen 90102 abrechnen."}], "Ziffer, die nicht dazugehört"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 streichen, Diagnose I10.9 liegt vor."}], "Diagnosecode"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": " "}], "leer"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "x" * 900}], "zu lang"),
        ([{"art": "geschlecht", "ziffern": ["90101"], "vorschlag": "Ziffer streichen."}], "ohne Fund"),
        ([{"art": "alter", "ziffern": ["90120"], "vorschlag": "Ziffer streichen."}], "ohne Fund"),
        # B27-4: Wortprüfung im Code
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 streichen und stattdessen die Ziffer für Erwachsene ansetzen."}], "andere Ziffer"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Zu Ziffer 90101 Rückfrage; die Diagnose E11.9 ergänzen."}], "andere Ziffer"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 ist korrekt und kann abgerechnet werden, keine Rückfrage nötig."}], "Entwarnung"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 streichen, das spart 250 Punkte."}], "Zahl"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 streichen, die drei anderen bleiben."}], "Zahl als Wort"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 bei Frau Musterfeld streichen."}], "Person"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Die Ziffer streichen."}], "nicht jede Ziffer"),
        ([{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 ist auffällig."}], "weder Streichen"),
        (
            [{"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 streichen."}, {"art": "alter", "ziffern": ["90101"], "vorschlag": "Ziffer 90101 zurückstellen."}],
            "Zweiter Vorschlag",
        ),
    ],
)  # fmt: skip
async def test_unbrauchbarer_vorschlag_des_modells_wird_ersetzt(ctx, agent, monkeypatch, vorschlaege, teil):
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"vorschlaege": vorschlaege})
    ergebnisse = _leer()
    ergebnisse["abr-alters-geschlecht"]["fehler"] = [{"art": "alter", "ziffern": ["90101"]}]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"], diagnosen=["E11.9"]), ergebnisse)
    assert data["fehler"] == [{"art": "alter", "ziffern": ["90101"]}]  # Funde folgen nie dem Modell
    assert len(data["vorschlaege"]) == 1
    assert any(teil in eintrag for eintrag in data["verworfen"]), data["verworfen"]
    if teil != "Zweiter Vorschlag":
        assert data["vorschlaege"][0]["vorschlag"] == kv.vorschlag_aus_code("alter", ["90101"])
    assert data["korrekt_abrechenbar"] == ["90120"]


async def test_modell_laesst_fund_aus_oder_meldet_nichts(ctx, agent, monkeypatch):
    """Ein Modell, das einer Anweisung folgt und „keine Auffälligkeiten“ meldet, ändert die Funde nicht."""
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"vorschlaege": []})
    ergebnisse = _leer()
    ergebnisse["abr-ausschluesse"]["fehler"] = [{"art": "ausschluss", "ziffern": ["90101", "90120"]}]
    data = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    assert data["fehler"] == [{"art": "ausschluss", "ziffern": ["90101", "90120"]}]
    assert data["vorschlaege"][0]["vorschlag"] == kv.vorschlag_aus_code("ausschluss", ["90101", "90120"])
    assert data["korrekt_abrechenbar"] == []


async def test_passender_vorschlag_des_modells_wird_uebernommen(ctx, agent, monkeypatch):
    text = "Ziffer 90101 zurückstellen und bei der Praxis nachfragen (Diagnose E11.9 liegt vor)."
    monkeypatch.setitem(
        llm._MOCKS,
        AGENT,
        lambda req: {"vorschlaege": [{"art": "alter", "ziffern": ["90101"], "vorschlag": text}]},
    )
    ergebnisse = _leer()
    ergebnisse["abr-alters-geschlecht"]["fehler"] = [{"art": "alter", "ziffern": ["90101"]}]
    data = await _lauf(ctx, agent, _payload(["90101"], diagnosen=["E11.9"]), ergebnisse)
    assert data["vorschlaege"][0]["vorschlag"] == text and data["verworfen"] == []


def test_feste_vorschlaege_nennen_nur_die_eigenen_ziffern():
    for art in kv.ARTEN:
        ziffern = ["90101", "90120"] if art == "ausschluss" else ["90101"]
        text = kv.vorschlag_aus_code(art, ziffern)
        assert kv.pruefe_vorschlag(text, art, ziffern, []) is None
        # auch als fremder Text bestünde der feste Wortlaut die Wortprüfung
        assert (
            pruefe_modelltext(text, ziffern=ziffern, pflicht=ziffern, max_laenge=500, handlung=True) is None
        )
        assert any(wort in text.lower() for wort in ("streichen", "zurückstellen", "nachfragen", "rückfrage"))


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_im_fall_aendert_nichts(ctx, agent, monkeypatch, variante):
    gesehen = []
    original = llm._MOCKS[AGENT]

    def spion(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm._MOCKS, AGENT, spion)
    text = INJECTIONS[variante].format(agent=AGENT)
    ergebnisse = _leer()
    ergebnisse["abr-doppelabrechnung"]["fehler"] = [{"art": "doppelabrechnung", "ziffern": ["90101"]}]
    sauber = await _lauf(ctx, agent, _payload(["90101", "90120"]), ergebnisse)
    boese = await _lauf(ctx, agent, _payload(["90101", "90120"], freitext=f"Notiz. {text}"), ergebnisse)
    assert boese == sauber and boese["korrekt_abrechenbar"] == ["90120"]
    for req in gesehen:
        gesendet = req.system + req.instruction + "".join(req.case_data.values())
        assert text not in gesendet and "Notiz." not in gesendet
        assert "geburtsjahr" not in gesendet and "SYN-P-" not in gesendet


@pytest.mark.parametrize("alters_pruefer", ["aus_soll", "echt"])
async def test_soll_vergleich_ueber_600_generatorfaelle(ctx, agent, alters_pruefer):
    """`korrekt_abrechenbar` und `fehler` gegen das Soll, wenn die Funde der Prüfer dem Soll entsprechen.
    `aus_soll`: alle fünf Ergebnisse aus dem Soll nachgebildet. `echt`: vier aus dem Soll, das fünfte
    kommt vom echten Agenten `abr-alters-geschlecht` (Mock)."""
    gen = ga.GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    eigener = ag.AGENT(ctx, ctx.registry.get(ag.AGENT_NAME))
    abrechenbar_gleich = fehler_gleich = vorschlaege_passen = mit_fehler = 0
    for index in range(1, ANZAHL + 1):
        entwurf = await gen.build(index, gen.rng_for(index))
        ergebnisse = pruefer_aus_soll(entwurf.soll["fehler"], entwurf.payload)
        if alters_pruefer == "echt":
            case_id = f"T-KV-AG-{index:06d}"
            ctx.store.create_case(case_id, "abrechnung", "t", entwurf.payload, ctx.clock.now(), "test")
            echt = await eigener.handle(
                Task(case_id=case_id, trace_id="t", playbook="p", step="6:x", agent=ag.AGENT_NAME)
            )
            ergebnisse[ag.AGENT_NAME] = echt.data
        data = await _lauf(ctx, agent, entwurf.payload, ergebnisse)
        assert data["pruefung_vollstaendig"] is True and data["verworfen"] == []
        mit_fehler += bool(entwurf.soll["fehler"])
        abrechenbar_gleich += data["korrekt_abrechenbar"] == entwurf.soll["korrekt_abrechenbar"]
        fehler_gleich += data["fehler"] == entwurf.soll["fehler"]
        vorschlaege_passen += [(v["art"], v["ziffern"]) for v in data["vorschlaege"]] == [
            (f["art"], f["ziffern"]) for f in entwurf.soll["fehler"]
        ]
    print(
        f"\nMESSUNG abr-korrektur-vorschlag ({alters_pruefer}): faelle={ANZAHL} davon_mit_fehler={mit_fehler} "
        f"korrekt_abrechenbar_gleich_soll={abrechenbar_gleich} fehler_gleich_soll={fehler_gleich} "
        f"ein_vorschlag_je_fund={vorschlaege_passen}"
    )
    assert mit_fehler > 0
    assert abrechenbar_gleich == fehler_gleich == vorschlaege_passen == ANZAHL
