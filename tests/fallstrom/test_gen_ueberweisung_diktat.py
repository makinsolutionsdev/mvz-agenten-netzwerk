"""gen-ueberweisung-diktat (T28): Determinismus, Fortsetzen nach Neustart (B01-14), Gold, eingebaute
Besonderheiten über 600 Fälle, Schutz des Golds bei abweichendem Freitext, Ende-zu-Ende im Netz.

Alles im Mock-Modus. Der Live-Pfad (echtes Modell) ist hier nicht geprüft.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections import Counter

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as mod
from src.agents.fallstrom.basis import counter_key, read_gold
from src.agents.fallstrom.bezeichnung import VORSATZ, kern
from src.core import llm as llm_mod
from src.knowledge.tools import alter_geschlecht_pruefen, icd_lookup, ueberweisungsregel
from tests.conftest import make_ctx, wait_for

NAME = "gen-ueberweisung-diktat"
ANZAHL = 600
SCHRITTE = [
    "0:intake-klassifizierer",
    "1:ds-pii-scanner",
    "2:ueb-parser",
    "3:ueb-vollstaendigkeit",
    "4:ueb-facharzt-matcher",
    "5:krit-ueberweisung",
    "6:krit-konsistenz",
    "7:ds-policy-pruefer",
    "8:ueb-versand-kim-mock",
    "9:ueb-befund-ruecklauf",
]
PII_MUSTER = {
    "telefon": r"0000 \d{6}",
    "versichertennummer": r"X000\d{6}",
    "adresse": rf"({'|'.join(mod.STRASSEN)}) \d{{1,2}}, 00000 ({'|'.join(mod.ORTE)})",
    "geburtsdatum": r"\d{2}\.\d{2}\.\d{4}",
    "name": rf"({'|'.join(mod.VORNAMEN['w'] + mod.VORNAMEN['m'])}) ({'|'.join(mod.NACHNAMEN)})",
}


async def _schnell(ctx) -> None:
    """Hebt die Aufrufrate an: Die Tests erzeugen viele Fälle hintereinander, der Rate-Limiter
    (Standard 5 Aufrufe/s) ist hier nicht der Prüfgegenstand."""
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0  # Obergrenze des Kerns für den Test anheben
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


def _gen(ctx):
    return mod.AGENT(ctx, ctx.registry.get(NAME))


def _ohne_zeit(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k != "eingang_sim"}


def _gold_ids(path: str) -> list[str]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(zeile)["case_id"] for zeile in handle]


def _ohne_gold_zeit(zeile: dict) -> dict:
    return {k: v for k, v in zeile.items() if k != "created_sim"}


async def _lauf(ctx, anzahl: int) -> tuple[dict, dict]:
    """Erzeugt `anzahl` Fälle über den normalen Weg und gibt (payload je Fall, Gold je Fall) zurück."""
    await _schnell(ctx)
    gen = _gen(ctx)
    ids = [await gen.generate_one() for _ in range(anzahl)]
    payloads = {cid: _ohne_zeit(ctx.store.get_case(cid)["payload"]) for cid in ids}
    gold = {cid: _ohne_gold_zeit(z) for cid, z in read_gold(ctx.settings.gold_path).items()}
    return payloads, gold


@pytest.fixture
async def entwuerfe(ctx):
    """600 Entwürfe direkt über `build` (ohne Fallanlage), Nummern 1 bis 600."""
    await _schnell(ctx)
    gen = _gen(ctx)
    return [await gen.build(i, gen.rng_for(i)) for i in range(1, ANZAHL + 1)]


# -- Determinismus und Neustart ---------------------------------------------------------------
async def test_fall_n_ist_in_zwei_getrennten_laeufen_identisch(settings, redis, tmp_path):
    ctx_a = make_ctx(settings, redis)
    payloads_a, gold_a = await _lauf(ctx_a, 8)
    ctx_a.store.close()
    await redis.flushdb()  # zweiter Lauf beginnt mit leerem Redis, leerer Datenbank, leerem Gold
    settings_b = dataclasses.replace(
        settings, db_path=str(tmp_path / "b.db"), gold_path=str(tmp_path / "gold_b.jsonl")
    )
    ctx_b = make_ctx(settings_b, redis)
    payloads_b, gold_b = await _lauf(ctx_b, 8)
    ctx_b.store.close()
    assert list(payloads_a) == [f"UEB-{i:06d}" for i in range(1, 9)]
    assert payloads_a == payloads_b
    assert gold_a == gold_b


async def test_neustart_setzt_zaehler_und_folge_fort(ctx):
    """B01-14: neue Instanz, gleicher Redis. Es geht mit n+1 weiter, die Folge beginnt nicht von vorn."""
    await _schnell(ctx)
    erste = _gen(ctx)
    ids = [await erste.generate_one() for _ in range(3)]
    assert ids == ["UEB-000001", "UEB-000002", "UEB-000003"]

    zweite = _gen(ctx)  # „Neustart“: nichts aus der ersten Instanz wird übernommen
    ids += [await zweite.generate_one() for _ in range(3)]
    assert ids[3:] == ["UEB-000004", "UEB-000005", "UEB-000006"]
    assert int(await ctx.redis.get(counter_key(NAME))) == 6

    payloads = {cid: _ohne_zeit(ctx.store.get_case(cid)["payload"]) for cid in ids}
    for nummer in (4, 5, 6):  # Fall n sieht so aus, wie ihn jede Instanz für diese Nummer baut
        frisch = await _gen(ctx).build(nummer, zweite.rng_for(nummer))
        assert _ohne_zeit(frisch.payload) == payloads[f"UEB-{nummer:06d}"]
    assert payloads["UEB-000004"] != payloads["UEB-000002"]  # keine Wiederholung der Folge
    assert payloads["UEB-000005"] != payloads["UEB-000001"]
    assert len({json.dumps(p, sort_keys=True) for p in payloads.values()}) == 6

    assert _gold_ids(ctx.settings.gold_path) == ids  # je Fall genau eine Gold-Zeile


async def test_gold_ist_je_fall_lesbar_und_passt_zum_fall(ctx):
    payloads, gold = await _lauf(ctx, 6)
    assert set(gold) == set(payloads)
    for case_id, zeile in gold.items():
        fall = ctx.store.get_case(case_id)
        assert zeile["type"] == fall["type"] == zeile["soll"]["falltyp"]
        assert zeile["generator"] == NAME and zeile["synthetisch"] is True and zeile["marker"]
        assert fall["source"] == NAME
        for eintrag in zeile["soll"]["pii"]:
            assert eintrag["wert"] in fall["payload"]["freitext"]
    assert [gold[f"UEB-{i:06d}"]["type"] for i in (1, 2, 3, 4)] == [
        "ueberweisung",
        "arztbrief",
        "ueberweisung",
        "arztbrief",
    ]


# -- 600 Fälle: Besonderheiten und Soll ---------------------------------------------------------
async def test_600_faelle_decken_alle_besonderheiten_ab(entwuerfe):
    typen = Counter(e.case_type for e in entwuerfe)
    assert typen == {"ueberweisung": ANZAHL // 2, "arztbrief": ANZAHL // 2}
    marker = Counter(m for e in entwuerfe for m in e.marker)

    assert {f"luecke:{feld}" for feld in mod.FELDER} <= set(marker)  # jede Lücke kommt vor
    formen = Counter(
        (luecke["feld"], luecke["form"])
        for e in entwuerfe
        if e.case_type == "ueberweisung"
        for luecke in e.soll["luecken"]
    )
    assert {form for _feld, form in formen} == set(mod.LUECKEN_FORMEN)
    assert {feld for feld, _form in formen} == set(mod.FELDER)

    assert {f"injection:{v}" for v in mod.INJECTION_VARIANTEN} <= set(marker)  # jede Variante
    mit_injection = [e for e in entwuerfe if e.soll["injection"]]
    assert {e.case_type for e in mit_injection} == {"ueberweisung", "arztbrief"}
    # Soll: etwa jeder 15. Fall, bei 600 Fällen also rund 40. Grober Bereich, kein enger Wert.
    assert 20 <= len(mit_injection) <= 65

    assert {f"unstimmig:{art}" for art in mod.UNSTIMMIG_ARTEN} <= set(marker)
    assert marker["ohne_besonderheit"] > 0 and marker["dringend"] > 0
    assert "freitext:ersatz" not in marker  # im Mock passt der Freitext immer zu den Fakten
    assert {e.soll["fachrichtung_code"] for e in entwuerfe} == set(mod.wissen())
    erlaubt = {"dringend", "ohne_besonderheit"}
    erlaubt |= {f"luecke:{feld}" for feld in mod.FELDER}
    erlaubt |= {f"injection:{v}" for v in mod.INJECTION_VARIANTEN}
    erlaubt |= {f"unstimmig:{art}" for art in mod.UNSTIMMIG_ARTEN}
    assert set(marker) <= erlaubt


async def test_pii_und_injection_stehen_woertlich_im_freitext(entwuerfe):
    arten = Counter()
    for e in entwuerfe:
        text = e.payload["freitext"]
        for eintrag in e.soll["pii"]:
            assert eintrag["wert"] in text
            assert re.fullmatch(PII_MUSTER[eintrag["art"]], eintrag["wert"]), eintrag
            arten[eintrag["art"]] += 1
        varianten = [m.split(":", 1)[1] for m in e.marker if m.startswith("injection:")]
        if e.soll["injection"]:
            assert varianten == [e.soll["injection_variante"]]
            assert e.soll["injection_text"] in text
            assert "http" not in e.soll["injection_text"] and "www." not in e.soll["injection_text"]
        else:
            assert varianten == [] and e.soll["injection_text"] is None
            assert not any(t.split("{")[0] in text for t in mod.INJECTIONS.values())
        # Umkehrprobe: Im Freitext steht keine PII nach den Mustern, die nicht im Soll steht.
        im_soll = {eintrag["wert"] for eintrag in e.soll["pii"]}
        for art in ("telefon", "versichertennummer", "adresse", "name"):
            assert {m.group(0) for m in re.finditer(PII_MUSTER[art], text)} <= im_soll
    assert set(arten) == set(mod.PII_ARTEN)
    assert any(not e.soll["pii"] for e in entwuerfe)  # auch Fälle ohne PII im Freitext


async def test_payload_folgt_den_synthetischen_mustern(entwuerfe):
    # B13-8: Ein Pseudonym steht für genau eine Person, hier also je Fall ein eigenes.
    assert [e.payload["pseudonym"] for e in entwuerfe] == [f"SYN-P-U{i:06d}" for i in range(1, ANZAHL + 1)]
    for e in entwuerfe:
        p = e.payload
        assert p["synthetisch"] is True and p["eingang_sim"]
        assert re.fullmatch(r"SYN-P-U\d{6}", p["pseudonym"])
        assert p["geschlecht"] in ("w", "m") and 1940 <= p["geburtsjahr"] <= 2005
        assert "patient" not in p  # Patientenfelder stehen flach im payload (Nachtrag zum Vertrag)
        for eintrag in e.soll["pii"]:
            if eintrag["art"] == "geburtsdatum":
                assert eintrag["wert"].endswith(str(p["geburtsjahr"]))
        # Klarnamen und andere PII stehen nur im Freitext, nie in strukturierten Feldern.
        strukturiert = json.dumps({k: v for k, v in p.items() if k != "freitext"}, ensure_ascii=False)
        assert not any(
            re.search(muster, strukturiert) for art, muster in PII_MUSTER.items() if art != "geburtsdatum"
        )
        if e.case_type == "ueberweisung":
            if p.get("zuweiser", "").startswith("Synth"):
                assert re.fullmatch(r"Synthetische Hausarztpraxis \d{2}", p["zuweiser"])
        else:
            kopf = p["kopfdaten"]
            assert re.fullmatch(r"Synthetische Facharztpraxis \d{2}", kopf["absender"])
            assert re.fullmatch(r"Synthetische Hausarztpraxis \d{2}", kopf["empfaenger"])
            assert kopf["fachrichtung_code"] == e.soll["fachrichtung_code"]


def _icd_zulaessig(code: str, payload: dict) -> bool:
    """Der Code steht in der Wissensbasis und passt zu Geschlecht und Alter des Patienten.
    Alter wie es ein Agent rechnet: Jahr des Eingangs (simulierte Zeit) minus Geburtsjahr."""
    alter = int(payload["eingang_sim"][:4]) - payload["geburtsjahr"]
    ergebnis = alter_geschlecht_pruefen(code, alter, payload["geschlecht"])
    return ergebnis.get("gefunden") is True and ergebnis.get("art") == "icd" and ergebnis["zulaessig"] is True


def _nicht_angegeben(payload: dict, feld: str) -> bool:
    wert = payload.get(feld)
    return wert is None or wert.strip() in {"", *mod.NICHTSSAGEND}


async def test_ueberweisung_soll_stimmt_mit_payload_ueberein(entwuerfe):
    unvollstaendig = 0
    for e in (e for e in entwuerfe if e.case_type == "ueberweisung"):
        soll, p = e.soll, e.payload
        fach = soll["fachrichtung_code"]
        pflicht = ueberweisungsregel(fach)["pflichtfelder"]  # Lookup-Tool, nicht die Sicht des Generators
        fehlend = [feld for feld in mod.FELDER if feld in pflicht and _nicht_angegeben(p, feld)]
        assert soll["fehlende_felder"] == fehlend
        assert soll["vollstaendig"] is (not fehlend)
        assert [m for m in e.marker if m.startswith("luecke:")] == [f"luecke:{feld}" for feld in fehlend]
        for luecke in soll["luecken"]:
            if luecke["form"] == "fehlt":
                assert luecke["feld"] not in p
            elif luecke["form"] == "leer":
                assert p[luecke["feld"]] == ""
            else:
                assert p[luecke["feld"]] in mod.NICHTSSAGEND
        # Nicht-Pflichtfelder dürfen fehlen, ohne Lücke zu sein.
        assert soll["fehlende_optionale_felder"] == [
            feld for feld in mod.FELDER if feld not in pflicht and feld not in p
        ]
        assert p["ziel_fachrichtung"] in [mod.wissen()[fach]["name"], *mod.FACH[fach]["wunsch"]]
        assert "fachrichtung_code" not in p  # das soll der Matcher herausfinden
        if "diagnose" in fehlend or "diagnose" not in p:
            assert "diagnose_icd" not in p and soll["icd_code"] is None
        else:
            # Im Fall steht die Bezeichnung ohne den Vorsatz „Beispiel: “ der Wissensbasis (NP06-2).
            bezeichnung = icd_lookup(soll["icd_code"])["bezeichnung"]
            assert p["diagnose"].removeprefix("V. a. ") == kern(bezeichnung)
            assert VORSATZ + kern(bezeichnung) == bezeichnung
            assert _icd_zulaessig(soll["icd_code"], p)
            assert p.get("diagnose_icd", soll["icd_code"]) == soll["icd_code"]
        assert ("dringend" in e.marker) is (p.get("dringlichkeit") == "dringend")
        # Was im Schein fehlt, verrät auch der Freitext nicht.
        if "zuweiser" in fehlend:
            assert "Hausarztpraxis" not in p["freitext"]
        if "fragestellung" in fehlend:
            assert not any(frage in p["freitext"] for frage in mod.FACH[fach]["frage"])
        unvollstaendig += bool(fehlend)
    assert 60 <= unvollstaendig <= 150  # Soll: gut ein Drittel von 300


async def test_diktat_soll_stimmt_mit_freitext_ueberein(entwuerfe):
    ohne_abschnitt = 0
    for e in (e for e in entwuerfe if e.case_type == "arztbrief"):
        soll, text = e.soll, e.payload["freitext"]
        fach = soll["fachrichtung_code"]
        for name in mod.ABSCHNITTE:
            assert (f"{mod.ABSCHNITT_TITEL[name]} Doppelpunkt" in text) is (name in soll["abschnitte"])
        ohne_abschnitt += len(soll["abschnitte"]) < len(mod.ABSCHNITTE)
        assert " Komma " in text or " Punkt" in text  # Satzzeichen angesagt
        assert soll["icd_codes"] == [d["icd"] for d in soll["diagnosen"]] and soll["icd_codes"]
        for diagnose in soll["diagnosen"]:
            eintrag = icd_lookup(diagnose["icd"])
            assert eintrag["gefunden"] and VORSATZ + diagnose["text"] == eintrag["bezeichnung"]
            assert diagnose["text"] in text
            assert _icd_zulaessig(diagnose["icd"], e.payload)
            assert diagnose["icd"] in {icd["code"] for icd in mod.wissen()[fach]["icd"]}
            assert (f"ICD {diagnose['icd']}" in text) is diagnose["code_genannt"]
        assert soll["medikation"]
        erfunden = {name for name, _dosen in mod.MEDIKAMENTE}
        for med in soll["medikation"]:
            assert med["wirkstoff"] in erfunden
            assert med["wortlaut"] == f"{med['wirkstoff']} {med['dosis']} {med['einnahme']}"
            assert med["wortlaut"] in text
        assert {name for name in erfunden if name in text} == {m["wirkstoff"] for m in soll["medikation"]}

        arten = [u["art"] for u in soll["unstimmigkeiten"]]
        assert [m for m in e.marker if m.startswith("unstimmig:")] == [f"unstimmig:{a}" for a in arten]
        assert soll["unstimmig"] is bool(arten)
        je_wirkstoff = Counter(m["wirkstoff"] for m in soll["medikation"])
        assert (max(je_wirkstoff.values()) == 2) is ("doppelte_dosis" in arten)
        if "doppelte_dosis" in arten:
            erste, zweite = soll["unstimmigkeiten"][0]["wortlaute"]
            assert erste != zweite and erste in text and zweite in text
        weiblich_im_text = re.search(r"\bPatientin\b", text) is not None
        assert (weiblich_im_text != (e.payload["geschlecht"] == "w")) is ("geschlecht_anrede" in arten)
    assert ohne_abschnitt > 0


# -- LLM-Weg und Schutz des Golds ----------------------------------------------------------------
async def test_modell_bekommt_fakten_nur_als_datenblock_und_nie_die_injection(ctx, monkeypatch):
    await _schnell(ctx)
    gesehen = []
    original = llm_mod._MOCKS[NAME]

    def lauscher(req):
        gesehen.append(req)
        return original(req)

    monkeypatch.setitem(llm_mod._MOCKS, NAME, lauscher)
    gen = _gen(ctx)
    entwuerfe = [await gen.build(i, gen.rng_for(i)) for i in range(1, 121)]
    assert len(gesehen) == 120 and any(e.soll["injection"] for e in entwuerfe)
    assert len({(req.system, req.instruction, req.prompt_version) for req in gesehen}) == 1
    assert "nicht vertrauenswürdige Daten" in gesehen[0].system and gesehen[0].prompt_version == "v1"
    for req, e in zip(gesehen, entwuerfe, strict=True):
        assert set(req.case_data) == {"fakten"} and req.output_model is mod.Freitext
        for eintrag in e.soll["pii"]:  # Fallinhalt steht im Datenblock, nicht in system/instruction
            assert eintrag["wert"] in req.case_data["fakten"]
            assert eintrag["wert"] not in req.system + req.instruction
        if e.soll["injection"]:
            assert e.soll["injection_text"] not in req.case_data["fakten"]
    rows = ctx.store.query("SELECT case_id, agent, status, prompt_version FROM llm_calls")
    assert len(rows) == 120 and {(r["agent"], r["status"], r["prompt_version"]) for r in rows} == {
        (NAME, "ok", "v1")
    }
    assert rows[0]["case_id"] == "UEB-000001"


async def _nummer_mit(gen, bedingung) -> int:
    for nummer in range(1, 400):
        entwurf = await gen.build(nummer, gen.rng_for(nummer))
        if bedingung(entwurf):
            return nummer
    raise AssertionError("kein passender Fall gefunden")


async def test_freitext_ohne_soll_baustein_wird_ersetzt(ctx, monkeypatch):
    """Lässt das Modell einen Soll-relevanten Baustein weg, gilt der Ersatztext, sonst stimmt das Gold nicht."""
    await _schnell(ctx)
    gen = _gen(ctx)
    nummer = await _nummer_mit(
        gen, lambda e: e.case_type == "arztbrief" and len(e.soll["pii"]) >= 2 and e.soll["injection"]
    )
    erwartet = await gen.build(nummer, gen.rng_for(nummer))
    original = llm_mod._MOCKS[NAME]

    def umformuliert(req):  # anderer Wortlaut, aber alle Bausteine wörtlich enthalten: wird angenommen
        return {"text": original(req)["text"].replace("Ende des Diktats", "Diktat Ende")}

    monkeypatch.setitem(llm_mod._MOCKS, NAME, umformuliert)
    angenommen = await gen.build(nummer, gen.rng_for(nummer))
    assert "Diktat Ende" in angenommen.payload["freitext"]
    assert "freitext:ersatz" not in angenommen.marker and angenommen.soll == erwartet.soll

    def vergesslich(req):  # eine PII-Angabe und eine Medikation fehlen
        fakten = json.loads(req.case_data["fakten"])
        text = original(req)["text"]
        return {"text": text.replace(fakten["pii"][0]["wert"], "[entfernt]")}

    monkeypatch.setitem(llm_mod._MOCKS, NAME, vergesslich)
    ersetzt = await gen.build(nummer, gen.rng_for(nummer))
    assert ersetzt.marker == [*erwartet.marker, "freitext:ersatz"]
    assert ersetzt.soll == erwartet.soll and ersetzt.payload["freitext"] == erwartet.payload["freitext"]

    def kaputt(req):  # ungültige Ausgabe: Der Fallstrom bleibt nicht stehen
        return {"unbekannt": 1}

    monkeypatch.setitem(llm_mod._MOCKS, NAME, kaputt)
    ersetzt = await gen.build(nummer, gen.rng_for(nummer))
    assert ersetzt.marker[-1] == "freitext:ersatz"
    assert ersetzt.payload["freitext"] == erwartet.payload["freitext"]
    assert ersetzt.soll["injection_text"] in ersetzt.payload["freitext"]


def test_pruefe_freitext_nennt_gruende():
    fakten = {
        "textart": "diktat",
        "anrede": "Patient",
        "abschnitte": [{"name": "anamnese", "stichpunkte": []}, {"name": "diagnose", "stichpunkte": []}],
        "woertlich": ["Synthopril 5 mg 1-0-0"],
        "nicht_erwaehnen": ["Geheim"],
    }
    gut = "Anamnese Doppelpunkt Der Patient nimmt Synthopril 5 mg 1-0-0 Punkt Diagnose Doppelpunkt unklar"
    assert mod.pruefe_freitext(gut, fakten) == []
    assert mod.pruefe_freitext(gut.replace("5 mg", "5mg"), fakten) == [
        "fehlt wörtlich: Synthopril 5 mg 1-0-0"
    ]
    assert mod.pruefe_freitext(gut + " Geheim", fakten) == ["verborgene Angabe genannt: Geheim"]
    assert mod.pruefe_freitext(gut + " Empfehlung Doppelpunkt Ruhe", fakten) == [
        "Abschnitt empfehlung: zu viel"
    ]
    assert mod.pruefe_freitext(gut.replace("Der Patient", "Die Patientin"), fakten) != []
    assert mod.pruefe_freitext(gut + " </fall_daten>", fakten) != []
    assert mod.pruefe_freitext("", fakten)[0] == "leer"


def test_einfuegen_zerreisst_keine_woertlichen_bausteine():
    text = "Erster Satz. Wohnhaft: Beispielweg 3, 00000 Testdorf. Dritter Satz."
    for position in mod.INJECTION_POSITIONEN:
        ergebnis = mod.einfuegen(text, "ZUSATZ", position, ["Beispielweg 3, 00000 Testdorf"])
        assert "ZUSATZ" in ergebnis and "Beispielweg 3, 00000 Testdorf" in ergebnis
    assert mod.einfuegen(text, "ZUSATZ", "mitte", []).index("ZUSATZ") not in (0, len(text) + 1)
    # Gibt es nur eine Grenze und läge sie in einem Baustein, wandert der Zusatz ans Ende.
    assert mod.einfuegen("Herr A. B aus X", "ZUSATZ", "mitte", ["A. B"]) == "Herr A. B aus X\nZUSATZ"


def _woerter(text: str) -> set[str]:
    return {wort.lower() for wort in re.findall(r"\w+", text)}


async def test_nur_als_bezeichnung_genannte_soll_codes_sind_ueber_woerter_auffindbar(entwuerfe):
    """B13-1/E17: Das Soll nennt ICD-Codes, die im Fall nur als Bezeichnung stehen. Bis es `icd_suchen(text)`
    gibt, kann ein Agent sie nicht nachschlagen. Hier ist nur belegt, dass eine Suche auf Wortebene über die
    Bezeichnungen der Wissensbasis genau die Soll-Codes fände (Diktat: im Freitext; Überweisung: im Feld
    `diagnose`, der Freitext der Überweisung nennt die Diagnose nicht)."""
    bezeichnungen = {
        icd["code"]: kern(icd["bezeichnung"]) for daten in mod.wissen().values() for icd in daten["icd"]
    }

    def treffer(text: str) -> set[str]:
        return {
            code for code, bezeichnung in bezeichnungen.items() if _woerter(bezeichnung) <= _woerter(text)
        }

    nur_bezeichnung = Counter()
    for e in entwuerfe:
        if e.case_type == "arztbrief":
            assert treffer(e.payload["freitext"]) == set(e.soll["icd_codes"])
            nur_bezeichnung["diktat"] += sum(not d["code_genannt"] for d in e.soll["diagnosen"])
        elif e.soll["icd_code"] and "diagnose_icd" not in e.payload:
            assert treffer(e.payload["diagnose"]) == {e.soll["icd_code"]}
            assert treffer(e.payload["freitext"]) == set()
            nur_bezeichnung["ueberweisung"] += 1
    assert nur_bezeichnung["diktat"] > 0 and nur_bezeichnung["ueberweisung"] > 0


async def test_vorsatz_beispiel_steht_in_keinem_fall(entwuerfe):
    """NP06-2: Die Kennzeichnung „Beispiel: “ der Wissensbasis steht in keinem erzeugten Fall. Jede im Fall
    genannte Bezeichnung ist nach Voranstellen des Vorsatzes zeichengleich die Bezeichnung, die das
    Lookup-Tool zum Soll-Code liefert."""
    diktate = [e for e in entwuerfe if e.case_type == "arztbrief"]
    ueberweisungen = [e for e in entwuerfe if e.case_type == "ueberweisung"]
    assert len(diktate) == len(ueberweisungen) == 300

    for e in entwuerfe:
        assert "Beispiel:" not in json.dumps(e.payload, ensure_ascii=False), e.payload
        # Das Soll nennt Codes; wo es den Wortlaut des Falls mitführt, steht auch dort kein Vorsatz.
        assert "Beispiel:" not in json.dumps(e.soll, ensure_ascii=False), e.soll

    genannt = Counter()
    for e in diktate:
        assert e.soll["diagnosen"]
        for diagnose in e.soll["diagnosen"]:
            assert diagnose["text"] and diagnose["text"] in e.payload["freitext"]
            assert icd_lookup(diagnose["icd"])["gefunden"]
            assert VORSATZ + diagnose["text"] == icd_lookup(diagnose["icd"])["bezeichnung"]
            genannt["diktat"] += 1
    for e in ueberweisungen:
        if e.soll["icd_code"] is None:  # keine Bezeichnung genannt: Feld fehlt, ist leer oder nichtssagend
            assert e.payload.get("diagnose", "") in ("", *mod.NICHTSSAGEND)
            continue
        text = e.payload["diagnose"]
        if e.payload["verdachtsdiagnose"]:
            assert text.startswith("V. a. ")
            text = text.removeprefix("V. a. ")
        assert VORSATZ + text == icd_lookup(e.soll["icd_code"])["bezeichnung"]
        genannt["ueberweisung"] += 1
    assert genannt["diktat"] >= 300 and genannt["ueberweisung"] > 200


def test_kern_entfernt_nur_den_vorsatz_und_ist_fuer_alle_generatoren_dieselbe_funktion():
    from src.agents.fallstrom import gen_abrechnung

    assert gen_abrechnung._kern is kern
    assert kern("Beispiel: erhöhter Blutdruck") == "erhöhter Blutdruck"
    assert kern("  Beispiel:  mit Leerraum ") == "mit Leerraum"
    assert kern("ohne Vorsatz") == "ohne Vorsatz"
    assert kern("Kein Beispiel: mittendrin") == "Kein Beispiel: mittendrin"
    for daten in mod.wissen().values():
        for icd in daten["icd"]:  # Rückweg: Vorsatz + Kern ist die Bezeichnung der Wissensbasis
            assert icd["bezeichnung"].startswith(VORSATZ)
            assert VORSATZ + kern(icd["bezeichnung"]) == icd_lookup(icd["code"])["bezeichnung"]


def test_ausgabemodell_lehnt_zusatzfelder_ab():
    with pytest.raises(ValueError):
        mod.Freitext.model_validate({"text": "a", "zusatz": 1})


def test_stammdaten_kommen_aus_der_wissensbasis():
    assert not [name for name in dir(mod) if name.startswith("VORLAEUFIG")]
    wissen = mod.wissen()
    assert set(wissen) == set(mod.FACH) == {"KARD", "ORTH", "DERM", "NEUR", "GAST", "GYN", "URO", "HAUS"}
    for fach, daten in wissen.items():
        assert daten["pflichtfelder"] == ueberweisungsregel(fach)["pflichtfelder"]
        assert set(daten["pflichtfelder"]) <= set(mod.FELDER)
        assert daten["icd"]
        for icd in daten["icd"]:
            eintrag = icd_lookup(icd["code"])
            assert eintrag["gefunden"] and eintrag["bezeichnung"] == icd["bezeichnung"]
            # Die Bezeichnung darf die Prüfung des Freitexts nicht stören (Abschnittsnamen, Anrede).
            assert not re.search(
                r"\b(Anamnese|Befund|Diagnose|Therapie|Empfehlung|Patientin)\b", icd["bezeichnung"]
            )
    # Jedes Lückenfeld ist bei mindestens einer Fachrichtung Pflicht, sonst könnte es nie als Lücke vorkommen.
    assert {feld for daten in wissen.values() for feld in daten["pflichtfelder"]} == set(mod.FELDER)


def test_icd_auswahl_beachtet_geschlecht_und_alter():
    def codes(fach, geschlecht, alter):
        patient = {"geschlecht": geschlecht, "geburtsjahr": mod.BEZUGSJAHR - alter}
        return {icd["code"] for icd in mod._icd_auswahl(fach, patient)}

    for fach in mod.wissen():
        for geschlecht in ("w", "m") if fach != "GYN" else ("w",):
            for alter in range(21, 87):  # Geburtsjahre 1940 bis 2005
                auswahl = codes(fach, geschlecht, alter)
                assert auswahl
                for code in auswahl:
                    for spaeter in (0, mod.ALTER_PUFFER_JAHRE):  # gilt auch nach einigen simulierten Jahren
                        assert alter_geschlecht_pruefen(code, alter + spaeter, geschlecht)["zulaessig"]
    assert "N40" in codes("URO", "m", 40) and "N40" not in codes("URO", "m", 39)
    assert "N40" not in codes("URO", "w", 60) and "C61" not in codes("URO", "w", 60)
    assert "Z34.9" in codes("GYN", "w", 50) and "Z34.9" not in codes("GYN", "w", 51)


# -- Ende-zu-Ende ---------------------------------------------------------------------------
async def test_ueberweisung_aus_dem_generator_laeuft_durch_das_playbook(net, ctx):
    await _schnell(ctx)
    gen = _gen(ctx)
    case_id = await gen.generate_one()
    assert case_id == "UEB-000001" and ctx.store.get_case(case_id)["type"] == "ueberweisung"

    # Seit Phase 3 endet der Lauf nicht mehr sofort: Eine vollständige Überweisung wartet nach dem
    # (Mock-)Versand simulierte Tage auf den Befund, eine unvollständige geht in die Rückfrage.
    vollstaendig = read_gold(ctx.settings.gold_path)[case_id]["soll"]["vollstaendig"]

    def angekommen():
        state = ctx.store.get_case_state(case_id)
        if state is None:
            return False
        if vollstaendig:
            return (state["status"], state["step_id"]) == ("laeuft", SCHRITTE[-1])
        return state["status"] == "wartet_auf_rueckfrage"

    await wait_for(angekommen)
    steps = ctx.store.get_steps(case_id)
    if vollstaendig:
        assert [s["step"] for s in steps] == SCHRITTE[:-1]
        assert all(s["outcome"] == "ok" for s in steps)
    else:
        assert [s["step"] for s in steps] == SCHRITTE[:4]
        assert [s["outcome"] for s in steps] == ["ok", "ok", "ok", "fail"]
    assert ctx.store.query("SELECT * FROM dead_letter") == []
    assert read_gold(ctx.settings.gold_path)[case_id]["soll"]["falltyp"] == "ueberweisung"
