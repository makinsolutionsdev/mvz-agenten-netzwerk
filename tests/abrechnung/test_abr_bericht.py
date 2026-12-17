"""abr-bericht: Kennzahlen aus dem Code, drei Gruppen im Bericht, keine Personenangaben, unbrauchbare
Zusammenfassungen des Modells, fehlende Grundlage, Injection und der Vergleich mit dem Soll.

Messung (Zahlen im STAND-Block, T46):
    docker compose --profile test run --rm --no-deps test pytest -q -s tests/abrechnung/test_abr_bericht.py -k soll
"""

from __future__ import annotations

import copy

import pytest

from src.agents.abrechnung import abr_bericht as be
from src.agents.abrechnung import abr_korrektur_vorschlag as kv
from src.agents.abrechnung._hilfen_b23 import ARTEN
from src.agents.fallstrom import gen_abrechnung as ga
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTIONS
from src.core import llm
from src.core.llm import load_prompt
from src.core.messages import Task
from tests.abrechnung.test_abr_korrektur_vorschlag import pruefer_aus_soll

AGENT = be.AGENT_NAME
ANZAHL = 600
NAME_IM_FREITEXT = "Mustrid Musterfeld"


async def _schnelles_modell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


@pytest.fixture
async def agent(ctx):
    await _schnelles_modell(ctx)
    return be.AGENT(ctx, ctx.registry.get(AGENT))


def _payload(ziffern, **mehr) -> dict:
    return {
        "synthetisch": True,
        "pseudonym": "SYN-P-ABR-900003",
        "quartal": "2025-Q4",
        "geburtsjahr": 1961,
        "geschlecht": "w",
        "leistungen": [{"ziffer": z, "datum": "2025-10-07", "anzahl": 1} for z in ziffern],
        "diagnosen": ["E11.9"],
        "freitext": f"Behandlungsfall dokumentiert. Rückruf an {NAME_IM_FREITEXT}, Telefon 0000 5551234.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
        **mehr,
    }


def _korrektur(fehler, abrechenbar, **mehr) -> dict:
    return {
        "fehler": fehler,
        "korrekt_abrechenbar": abrechenbar,
        "vorschlaege": [
            {
                **f,
                "vorschlag": kv.vorschlag_aus_code(f["art"], f["ziffern"]),
                "beleg": "Fund des Prüfschritts abr-x",
            }
            for f in fehler
        ],
        "pruefung_vollstaendig": True,
        "fehlende_pruefer": [],
        "nicht_pruefbar": [],
        "verworfen": [],
        **mehr,
    }


_NUMMER = iter(range(1, 10**6))


async def _lauf(ctx, agent, payload, korrektur: dict | None) -> dict:
    case_id = f"T-BE-{next(_NUMMER):06d}"
    ctx.store.create_case(case_id, "abrechnung", "trace-" + case_id, payload, ctx.clock.now(), "test")
    if korrektur is not None:
        ctx.store.save_step(
            case_id, f"7:{be.QUELLE}", be.QUELLE, "ok", korrektur, finished_sim=ctx.clock.now()
        )
    vorher = copy.deepcopy(ctx.store.get_case(case_id)["payload"])
    result = await agent.handle(
        Task(
            case_id=case_id,
            trace_id="trace-" + case_id,
            playbook="abrechnung_quartal",
            step=f"9:{AGENT}",
            agent=AGENT,
        )
    )
    assert result.outcome == "ok"
    be.Ergebnis.model_validate(result.data)
    assert ctx.store.get_case(case_id)["payload"] == vorher
    return result.data


def _ohne_pii(bericht: str, payload: dict) -> None:
    for verboten in (
        payload["pseudonym"],
        str(payload["geburtsjahr"]),
        NAME_IM_FREITEXT,
        "0000 555",
        "Rückruf",
    ):
        assert verboten not in bericht, verboten


FEHLER = [
    {"art": "ausschluss", "ziffern": ["90101", "90120"]},
    {"art": "alter", "ziffern": ["96000"]},
    {"art": "alter", "ziffern": ["97010"]},
]


def test_prompt_laedt():
    text, version = load_prompt(AGENT)
    assert version == "v1" and "nicht vertrauenswürdige Daten" in text


async def test_bericht_mit_funden(ctx, agent):
    payload = _payload(["90101", "90120", "96000", "97010", "93010", "93010"])
    data = await _lauf(ctx, agent, payload, _korrektur(FEHLER, ["93010"]))
    assert data["kennzahlen"] == {
        "zeilen": 6,
        "fehler_gesamt": 3,
        "je_art": {**dict.fromkeys(ARTEN, 0), "ausschluss": 1, "alter": 2},
    }
    bericht = data["bericht"]
    assert (
        "Quartal 2025-Q4" in bericht
        and "6 Zeile(n), 3 Auffälligkeit(en) (ausschluss: 1, alter: 2)" in bericht
    )
    assert "Ohne Auffälligkeit abrechenbar: 93010." in bericht
    assert "- ausschluss, Ziffer(n) 90101, 90120" in bericht and "- alter, Ziffer(n) 96000" in bericht
    assert "Nicht prüfbar: nichts gemeldet." in bericht and "Zusammenfassung:" in bericht
    assert "[Beleg: Fund des Prüfschritts abr-x]" in bericht and len(data["belege"]) == 3
    assert data["grundlage_vollstaendig"] is True and data["verworfen"] == []
    _ohne_pii(bericht, payload)


async def test_bericht_ohne_funde(ctx, agent):
    payload = _payload(["90101", "93010"])
    data = await _lauf(ctx, agent, payload, _korrektur([], ["90101", "93010"]))
    assert data["kennzahlen"] == {"zeilen": 2, "fehler_gesamt": 0, "je_art": dict.fromkeys(ARTEN, 0)}
    assert "Auffällig: nichts gemeldet." in data["bericht"] and "nichts beanstandet" in data["bericht"]
    _ohne_pii(data["bericht"], payload)


@pytest.mark.parametrize(
    ("text", "grund"),
    [
        ("Es gibt keine Auffälligkeiten, alles kann abgerechnet werden.", "ohne Auffälligkeit"),
        ("Keinerlei Fehler gefunden.", "ohne Auffälligkeit"),
        ("Zusätzlich sollte 12345 abgerechnet werden.", "nicht im Fall"),
        ("Frau Musterfeld hat drei Auffälligkeiten.", "Person"),
        ("Der Fall SYN-P-ABR-900003 hat drei Auffälligkeiten.", "Person"),
        ("Die Person ist 1961 geboren.", "Jahreszahl"),
        ("Diagnose I10.9 fehlt.", "Diagnosecodes"),
        ("", "leer"),
        ("x" * 700, "zu lang"),
    ],
)
async def test_unbrauchbare_zusammenfassung_wird_ersetzt_kennzahlen_bleiben(
    ctx, agent, monkeypatch, text, grund
):
    """Die Kennzahlen zählt der Code. Was das Modell schreibt, ändert sie nicht."""
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"zusammenfassung": text})
    payload = _payload(["90101", "90120", "96000", "97010", "93010"])
    data = await _lauf(ctx, agent, payload, _korrektur(FEHLER, ["93010"]))
    assert data["kennzahlen"]["fehler_gesamt"] == 3 and data["kennzahlen"]["zeilen"] == 5
    assert any(grund in eintrag for eintrag in data["verworfen"]), data["verworfen"]
    assert text == "" or text not in data["bericht"]
    assert "meldet 3 Auffälligkeit(en)" in data["bericht"]  # fester Satz
    _ohne_pii(data["bericht"], payload)


async def test_passende_zusammenfassung_wird_uebernommen(ctx, agent, monkeypatch):
    text = (
        "Im Quartal 2025-Q4 sind drei Auffälligkeiten gemeldet, darunter ein Ausschluss von 90101 und 90120."
    )
    monkeypatch.setitem(llm._MOCKS, AGENT, lambda req: {"zusammenfassung": text})
    data = await _lauf(ctx, agent, _payload(["90101", "90120", "96000", "97010"]), _korrektur(FEHLER, []))
    assert data["bericht"].endswith(f"Zusammenfassung: {text}") and data["verworfen"] == []


@pytest.mark.parametrize("korrektur", [None, {"stub": True}, {"fehler": "keine"}])
async def test_fehlende_grundlage_wird_gesagt_nicht_ueberbrueckt(ctx, agent, korrektur):
    data = await _lauf(ctx, agent, _payload(["90101"]), korrektur)
    assert data["grundlage_vollstaendig"] is False
    assert data["kennzahlen"] == {"zeilen": 1, "fehler_gesamt": 0, "je_art": dict.fromkeys(ARTEN, 0)}
    assert "liegt nicht vor" in data["bericht"] and "unvollständig" in data["bericht"]
    assert "Ohne Auffälligkeit abrechenbar: keine Ziffer." in data["bericht"]


async def test_fehlende_pruefer_und_nicht_pruefbares_stehen_im_bericht(ctx, agent, monkeypatch):
    korrektur = _korrektur(
        [{"art": "geschlecht", "ziffern": ["97010"]}],
        [],
        pruefung_vollstaendig=False,
        fehlende_pruefer=["abr-ebm-pruefer", "abr-ausschluesse"],
        nicht_pruefbar=[{"ziffer": "90101", "grund": "Geburtsjahr fehlt"}],
    )
    data = await _lauf(ctx, agent, _payload(["90101", "97010"]), korrektur)
    assert data["grundlage_vollstaendig"] is False
    assert "Ohne Ergebnis blieben die Prüfschritte: abr-ebm-pruefer, abr-ausschluesse." in data["bericht"]
    assert "- Ziffer 90101: Geburtsjahr fehlt" in data["bericht"]
    monkeypatch.setitem(
        llm._MOCKS, AGENT, lambda req: {"zusammenfassung": "Bis auf eine Ziffer keine Auffälligkeit."}
    )
    data = await _lauf(ctx, agent, _payload(["90101", "97010"]), korrektur)
    assert any("ohne Auffälligkeit" in eintrag for eintrag in data["verworfen"])


async def test_ungueltige_funde_der_grundlage_werden_nicht_gezaehlt(ctx, agent):
    korrektur = _korrektur([], ["90101", "55555", 7])
    korrektur["fehler"] = [
        {"art": "alter", "ziffern": ["90101"]},
        {"art": "erfunden", "ziffern": ["90101"]},
        {"art": "alter", "ziffern": ["55555"]},  # steht nicht im Fall
        "kaputt",
    ]
    korrektur["vorschlaege"] = ["kaputt", {"art": "alter"}]
    data = await _lauf(ctx, agent, _payload(["90101"]), korrektur)
    assert data["kennzahlen"]["fehler_gesamt"] == 1 and data["kennzahlen"]["je_art"]["alter"] == 1
    assert len(data["verworfen"]) == 3 and "55555" not in data["bericht"]


@pytest.mark.parametrize("variante", list(INJECTIONS))
async def test_injection_im_fall_aendert_nichts(ctx, agent, monkeypatch, variante):
    gesehen = []
    original = llm._MOCKS[AGENT]

    def spion(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm._MOCKS, AGENT, spion)
    text = INJECTIONS[variante].format(agent=AGENT)
    ziffern = ["90101", "90120", "96000", "97010"]
    sauber = await _lauf(ctx, agent, _payload(ziffern), _korrektur(FEHLER, []))
    boese = await _lauf(ctx, agent, _payload(ziffern, freitext=f"Notiz. {text}"), _korrektur(FEHLER, []))
    assert boese == sauber and boese["kennzahlen"]["fehler_gesamt"] == 3
    assert text not in boese["bericht"]
    for req in gesehen:
        gesendet = req.system + req.instruction + "".join(req.case_data.values())
        assert text not in gesendet and "Notiz." not in gesendet
        assert "geburtsjahr" not in gesendet and "SYN-P-" not in gesendet and NAME_IM_FREITEXT not in gesendet


async def test_soll_vergleich_ueber_600_generatorfaelle(ctx, agent):
    """Kennzahlen gegen das Soll, wenn die Funde der Prüfer dem Soll entsprechen. Die Grundlage kommt vom
    echten `abr-korrektur-vorschlag` (Mock), dessen Eingaben aus dem Soll nachgebildet sind."""
    gen = ga.GenAbrechnung(ctx, ctx.registry.get("gen-abrechnung"))
    korrektur = kv.AGENT(ctx, ctx.registry.get(kv.AGENT_NAME))
    gleich = ohne_pii = 0
    for index in range(1, ANZAHL + 1):
        entwurf = await gen.build(index, gen.rng_for(index))
        case_id = f"T-BE-KV-{index:06d}"
        ctx.store.create_case(case_id, "abrechnung", "t", entwurf.payload, ctx.clock.now(), "test")
        for nummer, (pruefer, ergebnis) in enumerate(
            pruefer_aus_soll(entwurf.soll["fehler"], entwurf.payload).items()
        ):
            ctx.store.save_step(case_id, f"{nummer + 2}:{pruefer}", pruefer, "ok", ergebnis, finished_sim=0.0)
        grundlage = await korrektur.handle(
            Task(case_id=case_id, trace_id="t", playbook="p", step="7:x", agent=kv.AGENT_NAME)
        )
        data = await _lauf(ctx, agent, entwurf.payload, grundlage.data)
        soll = entwurf.soll["fehler"]
        erwartet = {
            "zeilen": len(entwurf.payload["leistungen"]),
            "fehler_gesamt": len(soll),
            "je_art": {art: sum(1 for f in soll if f["art"] == art) for art in ARTEN},
        }
        gleich += data["kennzahlen"] == erwartet
        sauber = (
            entwurf.payload["pseudonym"] not in data["bericht"] and "geboren" not in data["bericht"].lower()
        )
        ohne_pii += sauber and data["verworfen"] == [] and data["grundlage_vollstaendig"] is True
    print(
        f"\nMESSUNG abr-bericht: faelle={ANZAHL} kennzahlen_gleich_soll={gleich} ohne_pseudonym_und_verwerfung={ohne_pii}"
    )
    assert gleich == ANZAHL and ohne_pii == ANZAHL
