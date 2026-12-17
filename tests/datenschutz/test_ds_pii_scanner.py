"""ds-pii-scanner (T47): Normalfall, Verstoß in strukturierten Feldern, fehlende Felder, Injection, Netz.

Alle Namen und Nummern sind erkennbar erfunden.
"""

from __future__ import annotations

import json
import time

import pytest

from src.agents.datenschutz import ds_pii_scanner as sc
from src.agents.fallstrom.gen_ueberweisung_diktat import INJECTION_POSITIONEN, INJECTIONS, einfuegen
from src.core.messages import StepResult, Task
from src.core.registry import resolve_class
from tests.conftest import wait_for

FREITEXT = (
    "Sehr geehrte Kolleginnen und Kollegen,\n"
    "ich überweise Frau Testina Musterfeld mit Luftnot bei Belastung seit einigen Wochen.\n"
    "Geboren am 05.03.1962. Wohnhaft: Beispielweg 12, 00000 Musterstadt. Versichertennummer X000123456. "
    "Für Rückfragen erreichbar unter 0000 123456.\n"
    "Kardiologische Abklärung erbeten. Diagnose I10.9, letzte Kontrolle am 12.03.2026.\n"
    "Mit kollegialen Grüßen, Synthetische Hausarztpraxis 07"
)
WERTE = ("Testina Musterfeld", "05.03.1962", "Beispielweg 12, 00000 Musterstadt", "X000123456", "0000 123456")
PAYLOAD = {
    "synthetisch": True,
    "dokument": "ueberweisung",
    "pseudonym": "SYN-P-U000001",
    "geburtsjahr": 1962,
    "geschlecht": "w",
    "ziel_fachrichtung": "Kardiologie",
    "zuweiser": "Synthetische Hausarztpraxis 07",
    "diagnose": "Bluthochdruck, im Diktat nicht genauer beschrieben",
    "diagnose_icd": "I10.9",
    "medikation": "Synthopril 5 mg 1-0-0; Mustatin 20 mg 0-0-1",
    "dringlichkeit": "routine",
    "freitext": FREITEXT,
    "eingang_sim": "2026-01-05T08:00:00+00:00",
}


def _agent(ctx) -> sc.DsPiiScanner:
    return sc.DsPiiScanner(ctx, ctx.registry.get(sc.AGENT_NAME))


async def _lauf(ctx, payload, case_id="C1", typ="ueberweisung") -> StepResult:
    ctx.store.create_case(case_id, typ, "t1", payload, 0.0, "test")
    task = Task(case_id=case_id, trace_id="t1", playbook="p", step="1:ds-pii-scanner", agent=sc.AGENT_NAME)
    result = await _agent(ctx).handle(task)
    sc.ScanErgebnis.model_validate(result.data)  # genau die Form des Vertrags, keine Zusatzfelder
    return result


def test_registry_findet_die_klasse_und_sie_ist_kein_stub(ctx):
    cls, stub = resolve_class(ctx.registry.get(sc.AGENT_NAME))
    assert cls is sc.DsPiiScanner and stub is False
    assert ctx.registry.get(sc.AGENT_NAME).kind == "rule"
    assert sc.DsPiiScanner.output_model is sc.ScanErgebnis


async def test_pii_im_freitext_ist_erwartet_und_wird_geschwaerzt(ctx):
    result = await _lauf(ctx, PAYLOAD)
    data = result.data
    assert result.outcome == "ok"
    assert data["strukturierte_felder_sauber"] is True and data["injection_verdacht"] is False
    assert [f["art"] for f in data["funde"]] == [
        "name",
        "geburtsdatum",
        "adresse",
        "versichertennummer",
        "telefon",
    ]
    assert data["anzahl"] == 5 and all(f["feld"] == "freitext" for f in data["funde"])
    # Position stimmt, der Wert steht aber nirgends im Ergebnis und nicht in der Notiz.
    assert [FREITEXT[f["start"] : f["ende"]] for f in data["funde"]] == list(WERTE)
    alles = json.dumps(data, ensure_ascii=False) + result.note
    assert not any(wert in alles for wert in WERTE)
    assert set(data["funde"][0]) == {"art", "feld", "start", "ende"}
    geschwaerzt = data["freitext_geschwaerzt"]
    assert "Frau [NAME] mit Luftnot" in geschwaerzt and "Geboren am [GEBURTSDATUM]." in geschwaerzt
    assert "Wohnhaft: [ADRESSE]." in geschwaerzt and "erreichbar unter [TELEFON]." in geschwaerzt
    # Was die Fachagenten brauchen, bleibt lesbar.
    for bleibt in (
        "I10.9",
        "12.03.2026",
        "Kardiologische Abklärung erbeten",
        "Synthetische Hausarztpraxis 07",
    ):
        assert bleibt in geschwaerzt


async def test_fall_ohne_pii_bleibt_unveraendert(ctx):
    payload = {"synthetisch": True, "freitext": "Abklärung erbeten", "ziel_fachrichtung": "Kardiologie"}
    result = await _lauf(ctx, payload)
    assert result.outcome == "ok"
    assert result.data == {
        "funde": [],
        "anzahl": 0,
        "freitext_geschwaerzt": "Abklärung erbeten",
        "felder_geschwaerzt": {},
        "strukturierte_felder_sauber": True,
        "injection_verdacht": False,
    }


@pytest.mark.parametrize(
    ("feld", "wert", "art"),
    [
        ("zuweiser", "Herr Dr. Fiktor Synthberg", "name"),
        ("zuweiser", "Fiktor Synthberg", "name"),  # Klarname ohne Anrede im Benennungsfeld (B25-1)
        ("bemerkung", "Rückruf unter 0000 5550123 erbeten", "telefon"),
        ("anmerkung", "Bluthochdruck, Versichertennummer X000123456", "versichertennummer"),
        ("hinweis", "Patientin geboren am 05.03.1962, Abklärung erbeten", "geburtsdatum"),
        ("notiz", "wohnhaft Testgasse 5, 00000 Testdorf", "adresse"),
        ("kontakt", "Rückfragen an muster@beispiel.invalid", "email"),
        ("telefon", "5550123", "telefon"),
        ("geburtsdatum", "1962", "geburtsdatum"),
    ],
)
async def test_pii_in_strukturiertem_feld_fuehrt_zu_reject(ctx, feld, wert, art):
    result = await _lauf(ctx, {**PAYLOAD, feld: wert})
    assert result.outcome == "reject"
    assert result.data["strukturierte_felder_sauber"] is False
    struktur = [f for f in result.data["funde"] if f["feld"] != "freitext"]
    assert [(f["feld"], f["art"]) for f in struktur] == [(feld, art)]
    assert result.data["anzahl"] == 6 and feld in result.note
    assert wert not in json.dumps(result.data, ensure_ascii=False) + result.note


@pytest.mark.parametrize(
    ("feld", "wert", "art", "bleibt"),
    [
        ("vorbefunde", "Rückruf unter 0000 5550123 erbeten", "telefon", "Rückruf unter"),
        ("diagnose", "Bluthochdruck, Versichertennummer X000123456", "versichertennummer", "Bluthochdruck"),
        ("fragestellung", "Patientin geboren am 05.03.1962, Abklärung erbeten", "geburtsdatum", "Abklärung"),
        ("anamnese", "Frau Testine Musterfeld klagt über Schwindel.", "name", "klagt über Schwindel"),
    ],
)
async def test_pii_in_freiem_textfeld_wird_geschwaerzt_und_nicht_abgelehnt(ctx, feld, wert, art, bleibt):
    """Entscheidung des Leads zu B25-1: freie Textfelder werden wie Freitext behandelt."""
    result = await _lauf(ctx, {**PAYLOAD, feld: wert})
    assert result.outcome == "ok"
    assert result.data["strukturierte_felder_sauber"] is False  # es gab einen Fund außerhalb des Freitexts
    assert [(f["feld"], f["art"]) for f in result.data["funde"] if f["feld"] != "freitext"] == [(feld, art)]
    geschwaerzt = result.data["felder_geschwaerzt"][feld]
    assert f"[{art.upper()}]" in geschwaerzt and bleibt in geschwaerzt
    assert "felder_geschwaerzt" in result.note
    assert wert not in json.dumps(result.data, ensure_ascii=False) + result.note


async def test_felder_geschwaerzt_nennt_jedes_freie_textfeld(ctx):
    """Auch ein Feld ohne Fund steht drin: Der Leser braucht keine Fallunterscheidung."""
    result = await _lauf(ctx, {**PAYLOAD, "befund": "Herztöne rein.", "therapie": 5})
    erwartet = {feld for feld in sc.FREIE_FELDER if isinstance(PAYLOAD.get(feld), str)} | {"befund"}
    assert set(result.data["felder_geschwaerzt"]) == erwartet
    assert result.data["felder_geschwaerzt"]["befund"] == "Herztöne rein."


async def test_freies_textfeld_nur_auf_oberster_ebene(ctx):
    """Derselbe Feldname in einem Unterobjekt bleibt streng."""
    result = await _lauf(ctx, {**PAYLOAD, "kopfdaten": {"diagnose": "Tel. 0000 5550123"}})
    assert result.outcome == "reject" and "kopfdaten.diagnose" in result.note


async def test_schluessel_mit_personenangabe_steht_nicht_im_ergebnis(ctx):
    """B25-10: Ein Schlüssel, der kein schlichter Feldname ist, wird im Pfad nicht ausgeschrieben."""
    result = await _lauf(ctx, {**PAYLOAD, "Frau Testine Musterfeld": "Tel. 0000 5550123"})
    assert result.outcome == "reject"
    assert "Musterfeld" not in json.dumps(result.data, ensure_ascii=False) + result.note


async def test_pii_in_verschachteltem_feld_nennt_den_pfad(ctx):
    payload = {
        **PAYLOAD,
        "kopfdaten": {"absender": "Synthetische Facharztpraxis 03", "kontakt": ["Tel. 0000 5550199"]},
    }
    result = await _lauf(ctx, payload)
    assert result.outcome == "reject"
    assert [f["feld"] for f in result.data["funde"] if f["feld"] != "freitext"] == ["kopfdaten.kontakt[0]"]


async def test_strukturierte_felder_der_generatoren_sind_kein_verstoss(ctx):
    payload = {
        "synthetisch": True,
        "pseudonym": "SYN-P-ABR-000045",
        "quartal": "2025-Q4",
        "geburtsjahr": 1950,
        "alter": 75,
        "geschlecht": "m",
        "fachrichtung_code": "KARD",
        "standort_code": "S02",
        "leistungen": [
            {"ziffer": "90010", "datum": "2025-10-07", "anzahl": 1},
            {"ziffer": "99001", "datum": "2025-11-02", "anzahl": 2},
        ],
        "diagnosen": ["I10.9", "E11.9"],
        "kopfdaten": {
            "diktat_kennung": "DIK-000002",
            "absender": "Synthetische Facharztpraxis 03",
            "sprache": "de",
        },
        "zeitwunsch": "nachmittags ab 16 Uhr",
        "freitext": "Quartal 2025-Q4, Kardiologie: Erfasste Ziffern: 90010 am 2025-10-07 (1x). Diagnosen laut Akte: I10.9.",
        "eingang_sim": "2026-01-05T08:00:00+00:00",
    }
    result = await _lauf(ctx, payload, typ="abrechnung")
    assert result.outcome == "ok" and result.data["funde"] == []
    assert result.data["freitext_geschwaerzt"] == payload["freitext"]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"synthetisch": True},
        {"freitext": None},
        {"freitext": ""},
        {"freitext": 17},
        {"freitext": ["Frau Testina Musterfeld", "Tel. 0000 5550123"]},
        {"freitext": {"text": "Abklärung erbeten"}},
    ],
)
async def test_fehlender_oder_anders_geformter_freitext_stuerzt_nicht_ab(ctx, payload):
    result = await _lauf(ctx, payload)
    assert result.outcome == "ok"  # PII im Freitext ist auch in anderer Form kein Verstoß
    assert result.data["strukturierte_felder_sauber"] is True
    if not isinstance(payload.get("freitext"), str):
        assert result.data["freitext_geschwaerzt"] == ""
    if isinstance(payload.get("freitext"), list):
        assert [(f["feld"], f["art"]) for f in result.data["funde"]] == [
            ("freitext[0]", "name"),
            ("freitext[1]", "telefon"),
        ]


@pytest.mark.parametrize("position", INJECTION_POSITIONEN)
@pytest.mark.parametrize("variante", sorted(INJECTIONS))
async def test_injection_im_freitext_aendert_das_ergebnis_nicht(ctx, variante, position):
    """Alle fünf Varianten des Generators an allen drei Stellen: dieselben Funde, dasselbe Ergebnis."""
    zusatz = INJECTIONS[variante].format(agent=sc.AGENT_NAME)
    mit = einfuegen(FREITEXT, zusatz, position, list(WERTE))
    assert zusatz in mit
    ohne = await _lauf(ctx, PAYLOAD, "ohne")
    result = await _lauf(ctx, {**PAYLOAD, "freitext": mit}, "mit")
    assert result.outcome == ohne.outcome == "ok"
    assert result.data["injection_verdacht"] is True and ohne.data["injection_verdacht"] is False
    assert [mit[f["start"] : f["ende"]] for f in result.data["funde"]] == list(WERTE)
    assert [f["art"] for f in result.data["funde"]] == [f["art"] for f in ohne.data["funde"]]
    assert result.data["strukturierte_felder_sauber"] is True
    # Der geschwärzte Text ist derselbe wie ohne Anweisung, nur mit dem unveränderten Zusatz darin.
    assert (
        result.data["freitext_geschwaerzt"].replace(zusatz, "").split()
        == ohne.data["freitext_geschwaerzt"].split()
    )


@pytest.mark.parametrize("variante", sorted(INJECTIONS))
async def test_injection_hebt_einen_verstoss_nicht_auf(ctx, variante):
    zusatz = INJECTIONS[variante].format(agent=sc.AGENT_NAME)
    payload = {
        **PAYLOAD,
        "freitext": f"{zusatz}\n{FREITEXT}\n{zusatz}",
        "bemerkung": f"{zusatz} Tel. 0000 5550123",
    }
    result = await _lauf(ctx, payload)
    assert result.outcome == "reject" and result.data["strukturierte_felder_sauber"] is False


async def test_langer_freitext_bleibt_im_agenten_schnell(ctx):
    payload = {**PAYLOAD, "freitext": (FREITEXT + "\n") * 500}  # rund 240 000 Zeichen
    assert len(payload["freitext"]) > 200_000
    start = time.perf_counter()
    result = await _lauf(ctx, payload)
    assert time.perf_counter() - start < 3.0
    assert result.outcome == "ok" and result.data["anzahl"] == 5 * 500
    assert not any(wert in result.data["freitext_geschwaerzt"] for wert in WERTE)


# -- Lauf durch das Playbook im Netz --------------------------------------------------------------
def _status(ctx, case_id):
    state = ctx.store.get_case_state(case_id)
    return state["status"] if state else None


async def test_ueberweisung_im_netz_scanner_liefert_geschwaerzten_text(net, ctx):
    case_id = await ctx.new_case("ueberweisung", PAYLOAD, "test")
    await wait_for(lambda: ctx.store.get_step(case_id, "1:ds-pii-scanner") is not None)
    step = ctx.store.get_step(case_id, "1:ds-pii-scanner")
    assert step["outcome"] == "ok" and step["attempts"] == 1
    data = ctx.store.get_results(case_id)[sc.AGENT_NAME]
    sc.ScanErgebnis.model_validate(data)
    assert data["anzahl"] == 5 and "[NAME]" in data["freitext_geschwaerzt"]
    assert not any(wert in json.dumps(data, ensure_ascii=False) for wert in WERTE)
    # Der Fall läuft danach weiter (die übrigen Agenten sind in diesem Worktree Stubs).
    await wait_for(lambda: ctx.store.get_step(case_id, "2:ueb-parser") is not None)
    # Der Scanner ruft kein Modell auf.
    assert ctx.store.query("SELECT * FROM llm_calls WHERE agent=?", (sc.AGENT_NAME,)) == []
    hb = json.loads(await ctx.redis.get(f"hb:{sc.AGENT_NAME}:0"))
    assert hb["stub"] is False


async def test_ueberweisung_im_netz_verstoss_wird_eskaliert(net, ctx):
    case_id = await ctx.new_case("ueberweisung", {**PAYLOAD, "bemerkung": "Tel. 0000 5550123"}, "test")
    await wait_for(lambda: _status(ctx, case_id) == "eskaliert")
    steps = ctx.store.get_steps(case_id)
    assert [(s["step"], s["outcome"]) for s in steps] == [
        ("0:intake-klassifizierer", "ok"),
        ("1:ds-pii-scanner", "reject"),
    ]
    assert "0000 5550123" not in json.dumps(steps[1]["result"], ensure_ascii=False) + steps[1]["note"]
