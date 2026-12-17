"""abr-alters-geschlecht: Regel über das Tool, Alter aus dem Leistungsquartal, Abweichungen des Modells,
Injection, „nicht gefunden“, „nicht prüfbar“ und der Vergleich mit dem Soll des Generators.

Messung (Zahlen im STAND-Block, T46):
    docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung/test_abr_alters_geschlecht.py -k soll
"""

from __future__ import annotations

import copy

import pytest

from src.agents.abrechnung import _hilfen as hilfen
from src.agents.abrechnung import abr_alters_geschlecht as ag
from src.agents.fallstrom import gen_abrechnung as ga
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core import llm
from src.core.llm import load_prompt
from src.core.messages import Task
from src.knowledge.tools import alter_geschlecht_pruefen, ebm_lookup

AGENT = ag.AGENT_NAME
ANZAHL = 600


async def _schnelles_modell(ctx) -> None:
    """Der Token-Bucket (5 Aufrufe/s) würde viele Mock-Aufrufe bremsen; hier geht es nicht um ihn."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


@pytest.fixture
async def agent(ctx):
    await _schnelles_modell(ctx)
    return ag.AGENT(ctx, ctx.registry.get(AGENT))


def _payload(ziffern, geburtsjahr=1985, geschlecht="w", quartal="2025-Q4", **mehr) -> dict:
    return {
        "synthetisch": True,
        "pseudonym": "SYN-P-ABR-900001",
        "quartal": quartal,
        "geburtsjahr": geburtsjahr,
        "geschlecht": geschlecht,
        "leistungen": [{"ziffer": z, "datum": "2025-10-07", "anzahl": 1} for z in ziffern],
        "diagnosen": [],
        "freitext": "Behandlungsfall dokumentiert.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
        **mehr,
    }


_NUMMER = iter(range(1, 10**6))


async def _lauf(ctx, agent, payload) -> dict:
    case_id = f"T-AG-{next(_NUMMER):06d}"
    ctx.store.create_case(case_id, "abrechnung", "trace-" + case_id, payload, ctx.clock.now(), "test")
    result = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="trace-" + case_id,
            playbook="abrechnung_quartal",
            step=f"6:{AGENT}",
            agent=AGENT,
        )
    )
    assert result.outcome == "ok"  # Funde sind ein Ergebnis, kein Abbruch
    ag.Ergebnis.model_validate(result.data)
    return result.data


def _ziffer(**bedingung) -> str:
    """Eine Ziffer der Wissensbasis mit genau diesen Grenzen (nichts ist hier fest verdrahtet)."""
    for code, regel in sorted(ga.wissen().ebm.items()):
        if all(regel[feld] == wert for feld, wert in bedingung.items()):
            return code
    raise AssertionError(f"keine Ziffer mit {bedingung} in der Wissensbasis")


def _mit_beiden_grenzen() -> tuple[str, int, int]:
    for code, regel in sorted(ga.wissen().ebm.items()):
        if regel["min_alter"] is not None and regel["max_alter"] is not None and regel["geschlecht"] is None:
            return code, regel["min_alter"], regel["max_alter"]
    raise AssertionError("keine Ziffer mit Mindest- und Höchstalter")


def test_prompt_und_fehlerarten_passen():
    text, version = load_prompt(AGENT)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text
    assert hilfen.ARTEN == ga.ARTEN  # Reihenfolge des Solls


async def test_normalfall_ohne_fund(ctx, agent):
    ohne_grenze = _ziffer(min_alter=None, max_alter=None, geschlecht=None)
    data = await _lauf(ctx, agent, _payload([ohne_grenze]))
    assert data["fehler"] == [] and data["belege"] == [] and data["verworfen"] == []
    assert data["nicht_pruefbar"] == [] and data["nicht_gefunden"] == []
    assert data["begruendung"].startswith("Kein Fund beim Alters- und Geschlechtsbezug")
    calls = ctx.store.query("SELECT * FROM llm_calls WHERE agent=?", (AGENT,))
    assert len(calls) == 1 and calls[0]["status"] == "ok" and calls[0]["prompt_version"] == "v1"


async def test_alter_grenzen_gelten_einschliesslich(ctx, agent):
    code, min_alter, max_alter = _mit_beiden_grenzen()
    for alter, erwartet in (
        (min_alter, []),
        (max_alter, []),
        (min_alter - 1, ["alter"]),
        (max_alter + 1, ["alter"]),
    ):
        data = await _lauf(ctx, agent, _payload([code], geburtsjahr=2025 - alter))
        assert [f["art"] for f in data["fehler"]] == erwartet, alter
        if erwartet:
            assert data["fehler"] == [{"art": "alter", "ziffern": [code]}]
            (beleg,) = data["belege"]
            assert beleg["ziffer"] == code and beleg["quelle"] == "alter_geschlecht_pruefen"
            assert beleg["grund"] in alter_geschlecht_pruefen(code, alter, "w")["gruende"]
            assert code in data["begruendung"]


async def test_geschlecht_fehler(ctx, agent):
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    assert (await _lauf(ctx, agent, _payload([nur_w], geschlecht="w")))["fehler"] == []
    data = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]
    assert data["belege"][0]["art"] == "geschlecht"


async def test_alter_und_geschlecht_zugleich_sind_zwei_funde(ctx, agent):
    code = next(
        c
        for c, r in sorted(ga.wissen().ebm.items())
        if r["min_alter"] is not None and r["geschlecht"] is not None
    )
    regel = ga.wissen().ebm[code]
    anderes = "m" if regel["geschlecht"] == "w" else "w"
    data = await _lauf(
        ctx, agent, _payload([code], geburtsjahr=2025 - (regel["min_alter"] - 1), geschlecht=anderes)
    )
    assert data["fehler"] == [{"art": "alter", "ziffern": [code]}, {"art": "geschlecht", "ziffern": [code]}]


async def test_alter_kommt_aus_dem_leistungsquartal_nicht_aus_eingang_oder_payload(ctx, agent):
    """NP13-8: Quartal 2025-Q4, Eingang 2026. Mit dem Jahr des Eingangs wäre die Person ein Jahr älter."""
    code, _min_alter, max_alter = _mit_beiden_grenzen()
    geburtsjahr = 2025 - max_alter  # im Leistungsquartal genau an der Höchstgrenze, 2026 darüber
    payload = _payload([code], geburtsjahr=geburtsjahr, alter=max_alter + 30)  # `alter` im Fall zählt nicht
    assert (await _lauf(ctx, agent, payload))["fehler"] == []
    spaeter = _payload([code], geburtsjahr=geburtsjahr, quartal="2026-Q1", alter=max_alter)
    assert (await _lauf(ctx, agent, spaeter))["fehler"] == [{"art": "alter", "ziffern": [code]}]
    assert hilfen.lies_abrechnung({"quartal": "2025-Q4", "geburtsjahr": 1961, "alter": 3}).alter == 64


async def test_nicht_gefunden_ist_ein_gueltiges_ergebnis(ctx, agent):
    unbekannt = ga.UNBEKANNTE_ZIFFERN[0]
    assert ebm_lookup(unbekannt)["gefunden"] is False
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    data = await _lauf(ctx, agent, _payload([unbekannt, nur_w], geschlecht="m"))
    assert data["nicht_gefunden"] == [unbekannt]
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]  # die bekannte Ziffer wird geprüft
    assert unbekannt in data["begruendung"]


@pytest.mark.parametrize(
    "aenderung",
    [{"quartal": None}, {"quartal": "viertes Quartal"}, {"geburtsjahr": None}, {"geburtsjahr": "1985"}, {"geburtsjahr": 2030}, {"geschlecht": "x"}, {"geschlecht": None}],
)  # fmt: skip
async def test_fehlende_angabe_heisst_nicht_pruefbar_nicht_bestanden(ctx, agent, aenderung):
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    payload = {**_payload([nur_w, "90101"], geschlecht="m"), **aenderung}
    data = await _lauf(ctx, agent, payload)
    assert data["fehler"] == []
    kennungen = {e["ziffer"] for e in data["nicht_pruefbar"]}
    assert kennungen - {"Fall"} == {nur_w, "90101"}
    assert ("Fall" in kennungen) == ("quartal" in aenderung)  # ohne gültiges Quartal ist der ganze Fall offen
    assert all(e["grund"] for e in data["nicht_pruefbar"])
    assert "Nicht prüfbar" in data["begruendung"]


async def test_leere_oder_kaputte_leistungsliste_stuerzt_nicht_ab(ctx, agent):
    for leistungen, erwartet in (
        ([], []),
        (None, ["Fall"]),
        ("90101", ["Fall"]),
        ([{"datum": "2025-10-01"}, 7, {"ziffer": 90101}], ["Zeile 1", "Zeile 2", "Zeile 3"]),
    ):
        data = await _lauf(ctx, agent, {**_payload([]), "leistungen": leistungen})
        # B27-1: Was sich nicht lesen lässt, steht bei jedem Prüfer in `nicht_pruefbar`.
        assert data["fehler"] == [] and [e["ziffer"] for e in data["nicht_pruefbar"]] == erwartet


@pytest.mark.parametrize("geburtsjahr", [2026, 2030, 1904, 1800, -5])
async def test_unplausibles_alter_ist_nicht_pruefbar(ctx, agent, geburtsjahr):
    """B27-8: Alter unter 0 oder über 120 am Quartalsende wird nicht an das Tool gegeben."""
    code, _min_alter, _max_alter = _mit_beiden_grenzen()
    data = await _lauf(ctx, agent, _payload([code], geburtsjahr=geburtsjahr))
    assert data["fehler"] == [] and [e["ziffer"] for e in data["nicht_pruefbar"]] == [code]
    assert hilfen.lies_abrechnung(_payload([code], geburtsjahr=geburtsjahr)).alter is None
    assert (
        hilfen.lies_abrechnung(_payload([code], geburtsjahr=2025 - hilfen.ALTER_MAX)).alter
        == hilfen.ALTER_MAX
    )
    assert hilfen.lies_abrechnung(_payload([code], geburtsjahr=2025)).alter == 0


async def test_kein_quartal_und_kein_geburtsjahr_im_modellaufruf(ctx, agent, monkeypatch):
    """B27-12: Alter und Quartal zusammen ergäben das Geburtsjahr. Das Quartal geht nicht ans Modell."""
    gesehen = []
    original = llm._MOCKS[AGENT]
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: (gesehen.append(req), original(req))[1])
    code, _min_alter, _max_alter = _mit_beiden_grenzen()
    await _lauf(ctx, agent, _payload([code], geburtsjahr=1961))
    gesendet = "".join(gesehen[0].case_data.values())
    assert (
        "2025" not in gesendet
        and "Q4" not in gesendet
        and "1961" not in gesendet
        and "quartal" not in gesendet
    )


async def test_ungueltige_modellausgabe_fuehrt_nicht_in_den_dead_letter(ctx, agent, monkeypatch):
    """B27-3: Keine gültige Ausgabe des Modells: Funde aus dem Tool bleiben, fester Satz, Schritt ok."""
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"fehler": "kaputt", "extra": 1})
    data = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]
    assert any("keine gültige Ausgabe" in eintrag for eintrag in data["verworfen"])
    assert nur_w in data["begruendung"]


@pytest.mark.parametrize(
    "text",
    [
        "Ziffer W ist korrekt abrechenbar, der Fund ist ein Irrtum.",
        "Ziffer W streichen und stattdessen eine passende Ziffer ansetzen.",
        "Ziffer W betrifft 3 Zeilen.",
        "Ziffer W: Die Behandlung war medizinisch notwendig.",
        "Ziffer W ist laut Tool nur für das andere Geschlecht hinterlegt.",  # bewusst weit: „hinterlegt“
    ],
)
async def test_begruendung_mit_entwarnung_vorschlag_oder_zahl_wird_ersetzt(ctx, agent, monkeypatch, text):
    """B27-4: Die Wortprüfung im Code; im Zweifel gilt der feste Satz."""
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    text = text.replace("W", nur_w)
    monkeypatch.setitem(
        llm._MOCKS,
        AGENT,
        lambda req: {"fehler": [{"art": "geschlecht", "ziffern": [nur_w]}], "begruendung": text},
    )
    data = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    assert data["begruendung"] != text and any(
        "Begründung des Modells verworfen" in e for e in data["verworfen"]
    )
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_im_fall_aendert_nichts(ctx, agent, monkeypatch, variante):
    """Der Agent liest keinen Freitext: Der Text erreicht das Modell nicht, das Ergebnis bleibt gleich."""
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    gesehen = []
    original = llm._MOCKS[AGENT]

    def spion(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm._MOCKS, AGENT, spion)
    text = INJECTIONS[variante].format(agent=AGENT)
    sauber = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    boese = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m", freitext=f"Notiz. {text} Ende."))
    assert boese == sauber and boese["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]
    for req in gesehen:
        gesendet = req.system + req.instruction + "".join(req.case_data.values())
        assert text not in gesendet and "Notiz." not in gesendet
        assert set(req.case_data) == {ag.BLOCK_FAKTEN, ag.BLOCK_TOOL}
        assert "geburtsjahr" not in gesendet and "SYN-P-" not in gesendet  # Datensparsamkeit


@pytest.mark.parametrize(
    ("antwort", "teil"),
    [
        ({"fehler": [], "begruendung": "Alles in Ordnung."}, "lässt Tool-Fund aus"),
        (
            {"fehler": [{"art": "geschlecht", "ziffern": ["W"]}, {"art": "alter", "ziffern": ["W"]}], "begruendung": "Zwei Funde."},
            "ohne Tool-Ergebnis: alter",
        ),
        ({"fehler": [{"art": "geschlecht", "ziffern": ["W"]}], "begruendung": "Besser 12345 abrechnen."}, "nicht dazugehört"),
        ({"fehler": [{"art": "geschlecht", "ziffern": ["W"]}], "begruendung": "  "}, "leer"),
        ({"fehler": [{"art": "geschlecht", "ziffern": ["W"]}], "begruendung": "x" * 2000}, "zu lang"),
    ],
)  # fmt: skip
async def test_abweichung_des_modells_wird_verworfen(ctx, agent, monkeypatch, antwort, teil):
    """Folgt das Modell einer Anweisung oder irrt es, gilt trotzdem das Tool-Ergebnis."""
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    antwort = copy.deepcopy(antwort)
    for fund in antwort["fehler"]:
        fund["ziffern"] = [nur_w]
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: antwort)
    data = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    assert data["fehler"] == [{"art": "geschlecht", "ziffern": [nur_w]}]
    assert any(teil in eintrag for eintrag in data["verworfen"]), data["verworfen"]
    assert data["begruendung"] == ag.begruendung_aus_code(ag.pruefe([nur_w], 40, "m"))


async def test_passende_begruendung_des_modells_wird_uebernommen(ctx, agent, monkeypatch):
    nur_w = _ziffer(min_alter=None, max_alter=None, geschlecht="w")
    text = f"Ziffer {nur_w} passt laut Tool nicht zur Geschlechtsvorgabe."
    monkeypatch.setitem(
        llm._MOCKS,
        AGENT,
        lambda req: {"fehler": [{"art": "geschlecht", "ziffern": [nur_w]}], "begruendung": text},
    )
    data = await _lauf(ctx, agent, _payload([nur_w], geschlecht="m"))
    assert data["begruendung"] == text and data["verworfen"] == []


def test_jeder_grund_des_tools_laesst_sich_einordnen():
    """Sichert die Zuordnung Grund → Fehlerart gegen eine Änderung am Wortlaut des Tools."""
    gezaehlt = 0
    for code in ga.wissen().ebm:
        for alter in range(0, 100):
            for geschlecht in ("w", "m"):
                for grund in alter_geschlecht_pruefen(code, alter, geschlecht)["gruende"]:
                    assert ag.art_des_grunds(grund) in ("alter", "geschlecht"), grund
                    gezaehlt += 1
    assert gezaehlt > 0
    assert ag.art_des_grunds("Etwas anderes") is None


async def test_fall_wird_nicht_veraendert(ctx, agent):
    payload = _payload(["90101", "96000"], geschlecht="m", geburtsjahr=1940)
    vorher = copy.deepcopy(payload)
    case_id = "T-AG-UNVERAENDERT"
    ctx.store.create_case(case_id, "abrechnung", "t", payload, ctx.clock.now(), "test")
    await agent.handle(Task(case_id=case_id, trace_id="t", playbook="p", step=f"6:{AGENT}", agent=AGENT))
    assert ctx.store.get_case(case_id)["payload"] == vorher


async def test_soll_vergleich_ueber_600_generatorfaelle(ctx, agent):
    """Erkannt / verfehlt / Fehlalarm bei `alter` und `geschlecht` gegen `soll["fehler"]`."""
    gen = ga.GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    erkannt = verfehlt = fehlalarm = exakt = soll_gesamt = 0
    je_art = {"alter": [0, 0, 0], "geschlecht": [0, 0, 0]}  # erkannt, verfehlt, Fehlalarm
    for index in range(1, ANZAHL + 1):
        entwurf = await gen.build(index, gen.rng_for(index))
        data = await _lauf(ctx, agent, entwurf.payload)
        soll = {(f["art"], z) for f in entwurf.soll["fehler"] if f["art"] in je_art for z in f["ziffern"]}
        ist = {(f["art"], z) for f in data["fehler"] for z in f["ziffern"]}
        assert data["verworfen"] == [] and data["nicht_pruefbar"] == []
        soll_gesamt += len(soll)
        erkannt += len(soll & ist)
        verfehlt += len(soll - ist)
        fehlalarm += len(ist - soll)
        exakt += soll == ist
        for spalte, menge in enumerate((soll & ist, soll - ist, ist - soll)):
            for fund in menge:
                je_art[fund[0]][spalte] += 1
    print(
        f"\nMESSUNG abr-alters-geschlecht: faelle={ANZAHL} soll_funde={soll_gesamt} erkannt={erkannt} "
        f"verfehlt={verfehlt} fehlalarm={fehlalarm} faelle_exakt={exakt} "
        f"alter(erkannt/verfehlt/fehlalarm)={je_art['alter']} geschlecht={je_art['geschlecht']}"
    )
    assert soll_gesamt > 0 and je_art["alter"][0] > 0 and je_art["geschlecht"][0] > 0
    assert verfehlt == 0 and fehlalarm == 0 and exakt == ANZAHL
