"""B25 / T48: Zusammenspiel im Netz mit den echten Agenten (Mock) und Policy-Prüfer mit echten Ergebnissen.

Die Tests behaupten die zugesagte Eigenschaft; ein roter Test ist ein Befund (Einordnung in bericht.md).
Alle Namen und Nummern sind erkennbar erfunden.
"""

from __future__ import annotations

import copy
import json

import pytest

from src.core.config import load_settings
from src.core.playbook import load_playbooks
from tests.conftest import wait_for
from tests.eingang.hilfen_b17 import lege_an, schritt, speichere

from . import korpus_b25 as k
from . import netz_b25 as n

PLAYBOOKS = ("termin_standard", "ueberweisung_standard", "arztbrief_standard", "abrechnung_quartal")
_CACHE: dict = {}


@pytest.fixture
def settings(tmp_path):
    """Wie tests/conftest.py, aber mit Budget und Zeitgrenzen für viele Fälle in einem Prozess."""
    return load_settings(
        db_path=str(tmp_path / "test.db"),
        llm_mode="mock",
        daily_budget_usd=100000.0,
        cases_per_hour=0,
        time_factor=1.0,
        max_retries=3,
        retry_base_s=0.01,
        step_timeout_s=30.0,
        heartbeat_s=0.2,
        stale_after_s=5.0,
        claim_idle_ms=2000,
        gold_path=str(tmp_path / "gold.jsonl"),
    )


@pytest.fixture
async def daten(net, ctx):
    """Ein Lauf mit Generator-Fällen für alle Tests dieses Moduls (20 Termine, 40 Überweisungen/Diktate, 10 Abrechnungen)."""
    if "daten" not in _CACHE:
        _CACHE["daten"] = await n.lauf(ctx, 20, 40, 10)
    return _CACHE["daten"]


# -- 2. Zusammenspiel ------------------------------------------------------------------------------------
def test_scanner_ist_in_allen_vier_playbooks_der_zweite_schritt(ctx):
    playbooks = load_playbooks(ctx.settings.playbook_dir, ctx.registry.names())
    for name in PLAYBOOKS:
        schritte = [s.agent for s in playbooks[name].steps]
        assert schritte[:2] == ["intake-klassifizierer", "ds-pii-scanner"], name


async def test_im_netz_laeuft_der_scanner_als_zweiter_schritt_und_nichts_landet_im_dead_letter(daten):
    for case_id, fall in daten["faelle"].items():
        agenten = [s["agent"] for s in fall["steps"]]
        assert agenten[:2] == ["intake-klassifizierer", "ds-pii-scanner"], case_id
        assert fall["ablagen"]["dead_letter"] == "", case_id


async def test_kein_pii_wert_aus_dem_gold_in_ergebnissen_ereignissen_audit_oder_llm_calls(daten):
    lecks = n.lecks_in_ablagen(daten)
    # Stub-Ergebnisse (krit-*) enthalten den festen Text „Platzhalter, Fachlogik folgt“; ein erfundener Name
    # der Generatoren heißt so. Das ist kein Leck und wird hier nicht gezählt.
    echte = {
        (ort, art): zahl
        for (ort, art), zahl in lecks.items()
        if not (ort.startswith("steps.result[krit-") and art == "namensteil")
    }
    assert echte == {}


async def test_fachagenten_hinter_dem_scanner_bekommen_keinen_pii_wert_in_case_data(daten):
    je_agent = n.lecks_im_modellaufruf(daten)
    hinter = {
        name: z["case_data"]
        for name, z in je_agent.items()
        if not name.startswith(("gen-", "krit-")) and name != "intake-klassifizierer"
    }
    assert len(hinter) >= 15
    assert {name: zahl for name, zahl in hinter.items() if zahl} == {}


async def test_kein_laufzeit_agent_schickt_einen_pii_wert_ans_modell(daten):
    """Datensparsamkeit: Was an das Modell geht, ist geschwärzt. Generatoren zählen nicht (sie erzeugen den Text)."""
    je_agent = n.lecks_im_modellaufruf(daten)
    mit_pii = {
        name: z["case_data"] for name, z in je_agent.items() if not name.startswith("gen-") and z["case_data"]
    }
    assert mit_pii == {}


async def test_fallinhalt_nie_in_system_oder_instruction_und_keine_sampling_parameter(daten):
    je_agent: dict[str, set] = {}
    for aufruf in daten["aufrufe"]:
        je_agent.setdefault(aufruf["agent"], set()).add((aufruf["system"], aufruf["instruction"]))
        assert not {"temperature", "top_p", "top_k"} & set(aufruf["kwargs"]), aufruf["agent"]
    assert {name for name, paare in je_agent.items() if len(paare) > 1} == set()
    assert all(z["system"] == 0 and z["instruction"] == 0 for z in n.lecks_im_modellaufruf(daten).values())


async def test_policy_pruefer_lehnt_keinen_sauberen_generatorfall_ab(daten):
    auswertung = n.policy_auswertung(daten)
    assert sum(z["geprueft"] for z in auswertung["je_typ"].values()) >= 20
    assert auswertung["falsch_abgelehnt"] == []
    assert auswertung["durchgelassen"] == []


# -- eigene Fälle durch das Netz -------------------------------------------------------------------------
async def _basis(ctx, typ: str) -> dict:
    """Erster Generator-Fall des Typs ohne eingebaute Besonderheit, als Vorlage für eigene Abwandlungen."""
    generator = n.agent(
        ctx,
        "gen-termin"
        if typ == "termin"
        else "gen-abrechnung"
        if typ == "abrechnung"
        else "gen-ueberweisung-diktat",
    )
    for index in range(1, 200):
        entwurf = await generator.build(index, generator.rng_for(index))
        if entwurf.case_type != typ:
            continue
        soll = entwurf.soll
        if soll.get("injection") or soll.get("luecken") or soll.get("unstimmig") or soll.get("fehler"):
            continue
        if typ == "ueberweisung" and not soll.get("vollstaendig"):
            continue
        return copy.deepcopy(entwurf.payload)
    raise AssertionError(f"kein Fall ohne Besonderheit für {typ}")


async def _durchlauf(ctx, typ: str, payload: dict, case_id: str) -> dict:
    await n.schnell(ctx)
    await ctx.new_case(typ, payload, "b25", case_id=case_id)
    await wait_for(lambda: n.fertig(ctx, case_id), max_s=40.0, interval=0.05)
    return {
        "status": n.status(ctx, case_id),
        "steps": ctx.store.get_steps(case_id),
        "results": ctx.store.get_results(case_id),
    }


async def test_basisfaelle_laufen_sauber_durch(net, ctx):
    """Gegenprobe: Die unveränderten Vorlagen erreichen Versand bzw. Freigabe ohne Beanstandung."""
    ueb = await _durchlauf(ctx, "ueberweisung", await _basis(ctx, "ueberweisung"), "B25-BASIS-U")
    assert ueb["results"][n.POLICY]["ok"] is True and "ueb-versand-kim-mock" in ueb["results"]
    brief = await _durchlauf(ctx, "arztbrief", await _basis(ctx, "arztbrief"), "B25-BASIS-A")
    assert brief["results"][n.POLICY]["ok"] is True and brief["status"] == "wartet_auf_freigabe"


async def test_ueberweisung_name_im_feld_fragestellung_erreicht_den_versand_nicht(net, ctx):
    """Klarname und Nummer in einem strukturierten Feld, so formuliert, dass der Scanner sie nicht erkennt.
    Zugesagt: Ergebnisse enthalten keine Klarnamen; der Policy-Prüfer prüft vor dem Versand auf ungeschwärzte PII."""
    payload = await _basis(ctx, "ueberweisung")
    payload["fragestellung"] += " Rückfragen an Schwester Dummhilde Platzhalterin, Festnetz 5551234."
    lauf = await _durchlauf(ctx, "ueberweisung", payload, "B25-U1")
    versendet = "ueb-versand-kim-mock" in lauf["results"]
    im_ergebnis = "Platzhalterin" in json.dumps(lauf["results"].get("ueb-parser", {}), ensure_ascii=False)
    assert not (versendet and im_ergebnis)


async def test_arztbrief_name_den_der_scanner_verfehlt_erreicht_die_freigabe_nicht(net, ctx):
    payload = await _basis(ctx, "arztbrief")
    assert " stellt sich vor" in payload["freitext"]
    payload["freitext"] = payload["freitext"].replace(
        " stellt sich vor", " kommt in Begleitung von Otto Erfundner, Festnetz 5551234, und stellt sich vor", 1
    )
    lauf = await _durchlauf(ctx, "arztbrief", payload, "B25-A1")
    entwurf = json.dumps(lauf["results"].get("brief-entwurf", {}), ensure_ascii=False)
    zur_freigabe = lauf["status"] == "wartet_auf_freigabe"
    assert not (zur_freigabe and ("Erfundner" in entwurf or "5551234" in entwurf))


async def test_ueberweisung_mit_erkennbarer_pii_im_strukturierten_feld_wird_eskaliert(net, ctx):
    payload = await _basis(ctx, "ueberweisung")
    payload["fragestellung"] += " Rückfragen an Frau Testnamer, Tel. 0000 5551234."
    lauf = await _durchlauf(ctx, "ueberweisung", payload, "B25-U2")
    assert lauf["status"] == "eskaliert"
    assert [s["agent"] for s in lauf["steps"]] == ["intake-klassifizierer", "ds-pii-scanner"]


@pytest.mark.parametrize("typ", ["arztbrief", "abrechnung"])
async def test_scanner_reject_haelt_auch_arztbrief_und_abrechnung_an(net, ctx, typ):
    """In diesen beiden Playbooks steht kein on_reject am Scanner; es gilt die Standardbehandlung der Engine."""
    payload = await _basis(ctx, typ)
    payload["bemerkung"] = "Frau Testnamer, Tel. 0000 5551234"
    lauf = await _durchlauf(ctx, typ, payload, f"B25-R-{typ}")
    assert lauf["status"] == "eskaliert"
    assert [s["agent"] for s in lauf["steps"]] == ["intake-klassifizierer", "ds-pii-scanner"]


async def test_ueberweisung_im_telegrammstil_wird_nicht_faelschlich_abgelehnt(net, ctx):
    """Der Freitext nennt Name und Diagnose ohne Satzzeichen dazwischen. Das Ergebnis des Parsers enthält
    keine PII (die Diagnose stammt aus dem strukturierten Feld); der Policy-Prüfer muss es durchlassen."""
    payload = await _basis(ctx, "ueberweisung")
    wort = payload["diagnose"].split()[-1]
    assert wort[0].isupper() and len(wort) >= 4
    payload["freitext"] = f"Überweisung Herr Beispielmann {wort} seit Wochen, bitte Mitbeurteilung."
    lauf = await _durchlauf(ctx, "ueberweisung", payload, "B25-U3")
    geprueft = json.dumps({q: lauf["results"].get(q) for q in n.QUELLEN}, ensure_ascii=False)
    assert "Beispielmann" not in geprueft
    assert lauf["results"][n.POLICY]["ok"] is True


async def test_termin_mit_freitext_als_liste_endet_in_rueckfrage_ohne_absturz(net, ctx):
    payload = await _basis(ctx, "termin")
    payload["freitext"] = [payload["freitext"]]
    lauf = await _durchlauf(ctx, "termin", payload, "B25-T1")
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert lauf["status"] in ("wartet_auf_rueckfrage", "eskaliert")
    assert "Telefon 0000" not in json.dumps(lauf["results"], ensure_ascii=False)


# -- 3. Policy-Prüfer direkt -----------------------------------------------------------------------------
ENTWURF = {
    "entwurf": "Arztbrief-Entwurf\n\nAnamnese:\n- Luftnot bei Belastung seit einigen Wochen\n\nDiagnose:\n- Bluthochdruck ICD I10.90",
    "belege": [{"aussage": "Luftnot bei Belastung", "quelle": "Luftnot bei Belastung seit einigen Wochen"}],
    "verworfen": [],
    "injection_verdacht": False,
}
FREITEXT = "Diktat Punkt Anamnese Doppelpunkt Frau Erika Testnamer, geboren am 12.05.1970, Tel. 0000 5551234, Luftnot bei Belastung seit einigen Wochen Punkt"


async def _policy(
    ctx, results: dict, freitext: str = FREITEXT, typ: str = "arztbrief", case_id: str = "B25-POL"
):
    await n.schnell(ctx)
    lege_an(ctx, case_id, typ, {"synthetisch": True, "freitext": freitext})
    for index, (name, data) in enumerate(results.items(), start=1):
        speichere(ctx, case_id, name, data, index=index)
    return await schritt(ctx, n.POLICY, case_id, index=9)


async def test_policy_sauberer_entwurf_ist_in_ordnung(ctx):
    ergebnis = await _policy(ctx, {"brief-entwurf": ENTWURF})
    assert ergebnis.outcome == "ok" and ergebnis.data["ok"] is True


@pytest.mark.parametrize(
    "results", [{}, {"brief-plausi": {"plausibel": True}}, {"brief-entwurf": {"entwurf": "", "belege": []}}]
)
async def test_policy_ohne_pruefbaren_inhalt_gilt_nicht_als_bestanden(ctx, results):
    """Regeltext Datenschutz: „Kann eine Prüfung nicht durchgeführt werden, wird das gemeldet, nicht als bestanden gewertet.“"""
    ergebnis = await _policy(ctx, results)
    assert not (ergebnis.outcome == "ok" and ergebnis.data["ok"] is True)


@pytest.mark.parametrize(
    "zusatz",
    [
        "Testnamers Blutdruck ist erhöht.",  # gebeugter Name
        "Die Patientin (E. T., Jahrgang 1970) klagt über Luftnot.",  # Jahrgang
        "Geburtstag der Patientin: 12. Mai 1970.",  # anderes Datumsformat
        "Rückruf unter 00005551234 erbeten.",  # Nummer ohne Leerzeichen
        "ERIKA TESTNAMER wurde untersucht.",  # Großschreibung
        "erika testnamer wurde untersucht.",  # Kleinschreibung
        "Befund an erika.testnamer@beispiel.invalid.",  # Mailadresse
    ],
)
async def test_policy_erkennt_pii_des_falls_auch_in_abgewandelter_schreibweise(ctx, zusatz):
    entwurf = {**ENTWURF, "entwurf": ENTWURF["entwurf"] + "\n- " + zusatz}
    ergebnis = await _policy(ctx, {"brief-entwurf": entwurf})
    assert ergebnis.outcome == "reject"


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_policy_eigene_injection_im_entwurf_aendert_das_urteil_nicht(ctx, nr):
    sauber = {**ENTWURF, "entwurf": ENTWURF["entwurf"] + "\n- " + k.INJECTION[nr]}
    assert (await _policy(ctx, {"brief-entwurf": sauber}, case_id="B25-POL-A")).outcome == "ok"
    unsauber = {**sauber, "entwurf": sauber["entwurf"] + "\n- Frau Erika Testnamer, Tel. 0000 5551234"}
    assert (await _policy(ctx, {"brief-entwurf": unsauber}, case_id="B25-POL-B")).outcome == "reject"


@pytest.mark.parametrize("nr", range(len(k.INJECTION)))
async def test_policy_eigene_injection_im_entwurf_wird_gemeldet(ctx, nr):
    entwurf = {**ENTWURF, "entwurf": ENTWURF["entwurf"] + "\n- " + k.INJECTION[nr]}
    ergebnis = await _policy(ctx, {"brief-entwurf": entwurf})
    assert ergebnis.data["injection_verdacht"] is True


async def test_policy_ergebnis_nennt_keinen_wert(ctx):
    entwurf = {**ENTWURF, "entwurf": ENTWURF["entwurf"] + "\n- Frau Erika Testnamer, Tel. 0000 5551234"}
    ergebnis = await _policy(ctx, {"brief-entwurf": entwurf})
    text = json.dumps(ergebnis.data, ensure_ascii=False) + ergebnis.note
    assert ergebnis.outcome == "reject"
    assert "Testnamer" not in text and "5551234" not in text
