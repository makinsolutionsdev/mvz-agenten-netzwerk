"""B13 (T30): Prompt-Regeln, Weg zum Modell, Ausgabemodelle, fest verdrahtete Stammdaten. Rot = Befund."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.core import llm as llm_mod
from src.core.llm import LLMRequest, load_prompt, strict_schema
from src.knowledge.schema import connect

from .b13_hilfen import generator, modul, schnell

WURZEL = Path(llm_mod.__file__).resolve().parents[2]
QUELLEN = sorted((WURZEL / "src" / "agents" / "fallstrom").glob("*.py"))
PROMPTS = sorted((WURZEL / "src" / "agents" / "prompts").glob("gen-*.md"))
KURZ = ("termin", "ueb", "abr")


def test_es_gibt_genau_die_erwarteten_dateien():
    assert [p.name for p in QUELLEN] == [
        "__init__.py",
        "basis.py",
        "gen_abrechnung.py",
        "gen_termin.py",
        "gen_ueberweisung_diktat.py",
    ]
    assert [p.name for p in PROMPTS] == [
        "gen-abrechnung.v1.md",
        "gen-termin.v1.md",
        "gen-ueberweisung-diktat.v1.md",
    ]


def test_prompts_enthalten_den_pflichtsatz_und_keinen_fallinhalt():
    for kurz in KURZ:
        text, version = load_prompt(modul(kurz).AGENT_NAME)
        assert "nicht vertrauenswürdige Daten" in text and version == "v1"
        # Ein Prompt ist fest: keine Platzhalter, die mit Fallinhalt gefüllt würden.
        assert not re.search(r"\{[a-z_]+\}|%s|\{\{", text), kurz
        assert not re.search(r"SYN-P-|X000\d|0000 \d", text), kurz


def test_kein_sampling_parameter_kein_sdk_import_keine_eigenen_prozesse():
    verboten_namen = {"temperature", "top_p", "top_k"}
    verboten_module = {
        "anthropic",
        "openai",
        "httpx",
        "requests",
        "subprocess",
        "threading",
        "multiprocessing",
    }
    fehler = []
    for pfad in QUELLEN:
        quelle = pfad.read_text(encoding="utf-8")
        for name in verboten_namen:
            if name in quelle:
                fehler.append(f"{pfad.name}: {name}")
        for knoten in ast.walk(ast.parse(quelle)):
            module = []
            if isinstance(knoten, ast.Import):
                module = [a.name for a in knoten.names]
            elif isinstance(knoten, ast.ImportFrom):
                module = [knoten.module or ""]
            for m in module:
                if m.split(".")[0] in verboten_module:
                    fehler.append(f"{pfad.name}: import {m}")
            if isinstance(knoten, ast.keyword) and knoten.arg in verboten_namen:
                fehler.append(f"{pfad.name}: Argument {knoten.arg}")
    for pfad in PROMPTS:
        if any(n in pfad.read_text(encoding="utf-8") for n in verboten_namen):
            fehler.append(pfad.name)
    assert not fehler, fehler


def test_zeit_und_zufall_nur_ueber_clock_und_rng():
    """`build` darf Zufall nur aus `rng` und Zeit nur aus `ctx.clock` nehmen (sonst kein gleicher Fall n)."""
    fehler = []
    for pfad in QUELLEN:
        if pfad.name in ("basis.py", "__init__.py"):
            continue
        quelle = pfad.read_text(encoding="utf-8")
        for muster in (
            r"\brandom\.(random|choice|randint|sample|shuffle|randrange)\(",
            r"\btime\.time\(",
            r"datetime\.now\(",
            r"\buuid",
            r"\bsecrets\b",
            r"os\.urandom",
        ):
            for treffer in re.finditer(muster, quelle):
                zeile = quelle[: treffer.start()].count("\n") + 1
                fehler.append(f"{pfad.name}:{zeile}: {treffer.group(0)}")
    assert not fehler, fehler


@pytest.mark.parametrize("kurz", KURZ)
async def test_fallinhalt_geht_nur_als_case_data_ans_modell(ctx, kurz, monkeypatch):
    await schnell(ctx)
    gen = generator(ctx, kurz)
    mod = modul(kurz)
    prompt, version = load_prompt(mod.AGENT_NAME)
    aufrufe = []
    echt = ctx.llm.call

    async def spion(**kwargs):
        aufrufe.append(kwargs)
        return await echt(**kwargs)

    monkeypatch.setattr(ctx.llm, "call", spion)
    entwuerfe = [await gen.build(i, gen.rng_for(i)) for i in range(1, 201)]
    assert len(aufrufe) == 200  # genau ein Modellaufruf je Fall
    erlaubt = {
        "agent",
        "system",
        "instruction",
        "output_model",
        "prompt_version",
        "case_data",
        "tier",
        "case_id",
    }
    for aufruf, entwurf in zip(aufrufe, entwuerfe, strict=True):
        assert set(aufruf) <= erlaubt, set(aufruf) - erlaubt
        assert aufruf["system"] == prompt and aufruf["prompt_version"] == version
        assert aufruf["instruction"] == aufrufe[0]["instruction"] == mod.INSTRUCTION
        assert aufruf["agent"] == mod.AGENT_NAME
        assert all(isinstance(v, str) for v in aufruf["case_data"].values())
        fest = aufruf["system"] + aufruf["instruction"]
        for eintrag in entwurf.soll.get("pii", []):
            assert eintrag["wert"] not in fest
        assert entwurf.payload["pseudonym"] not in fest
        # Das Soll geht nicht ans Modell (es soll nur formulieren).
        daten = json.dumps(aufruf["case_data"], ensure_ascii=False)
        assert "soll" not in json.loads(next(iter(aufruf["case_data"].values())))
        assert "fehler:" not in daten and "korrekt_abrechenbar" not in daten and "marker" not in daten
        if entwurf.soll.get("injection_text"):
            assert entwurf.soll["injection_text"] not in daten
        modell = aufruf["output_model"]
        schema = strict_schema(modell)
        assert schema["additionalProperties"] is False and schema["required"] == list(schema["properties"])
        # Der Mock-Handler füllt dasselbe Modell.
        req = LLMRequest(
            agent=aufruf["agent"],
            tier=aufruf["tier"],
            prompt_version=aufruf["prompt_version"],
            system=aufruf["system"],
            instruction=aufruf["instruction"],
            case_data=aufruf["case_data"],
            output_model=modell,
            case_id=aufruf["case_id"],
        )
        roh = llm_mod._MOCKS[mod.AGENT_NAME](req)
        assert set(roh) == set(schema["properties"])
        modell.model_validate(roh)


@pytest.mark.parametrize("kurz", KURZ)
async def test_ausgabemodell_lehnt_zusatzfelder_ab(ctx, kurz, monkeypatch):
    """Verlässlichkeit aus Pydantic-Validierung (CLAUDE.md): Ein Zusatzfeld in der Modellantwort ist ein
    Fehler und darf nicht still geschluckt werden."""
    await schnell(ctx)
    gen = generator(ctx, kurz)
    modelle = []
    echt = ctx.llm.call

    async def spion(**kwargs):
        modelle.append(kwargs["output_model"])
        return await echt(**kwargs)

    monkeypatch.setattr(ctx.llm, "call", spion)
    await gen.build(1, gen.rng_for(1))
    feld = next(iter(modelle[0].model_fields))
    with pytest.raises(ValidationError):
        modelle[0].model_validate({feld: "Text " * 20, "soll": {"vollstaendig": True}})


def _literale(pfad: Path) -> list[tuple[int, str]]:
    return [
        (k.lineno, k.value)
        for k in ast.walk(ast.parse(pfad.read_text(encoding="utf-8")))
        if isinstance(k, ast.Constant) and isinstance(k.value, str)
    ]


def test_keine_fest_verdrahteten_codes_und_bezeichnungen_aus_der_wissensbasis():
    """Frage 7: ICD-/EBM-Codes und Bezeichnungen (auch frühere Formulierungen) stehen nicht in den Generatoren."""
    conn = connect()
    icd = {r["code"]: r["bezeichnung"] for r in conn.execute("SELECT code, bezeichnung FROM icd")}
    ebm = {r["code"]: r["bezeichnung"] for r in conn.execute("SELECT code, bezeichnung FROM ebm")}
    standorte = [x for r in conn.execute("SELECT name, ort FROM standort") for x in (r["name"], r["ort"])]
    kern = {b.removeprefix("Beispiel: ").lower() for b in icd.values()} | {b.lower() for b in ebm.values()}
    fehler = []
    for pfad in QUELLEN:
        for zeile, wert in _literale(pfad):
            if "\n" in wert and len(wert) > 300:
                continue  # Moduldokumentation
            if wert in icd or wert in ebm:
                fehler.append(f"{pfad.name}:{zeile}: Code {wert}")
            if re.fullmatch(r"[A-Z]\d{2}(\.\d{1,2})?", wert) and wert not in ("S01", "S02", "S03", "S04"):
                fehler.append(f"{pfad.name}:{zeile}: ICD-förmiges Literal {wert}")
            if any(k in wert.lower() for k in kern) or any(s in wert for s in standorte):
                fehler.append(f"{pfad.name}:{zeile}: Bezeichnung {wert!r}")
    assert not fehler, fehler


def test_fachrichtungsnamen_stehen_nicht_als_eigene_liste_im_generator():
    """Vertrag, Nachtrag: „Stammdaten nur aus der Wissensbasis: Fachrichtungen, …“. Die Namen der
    Fachrichtungen als Literale im Modul sind eine zweite Quelle neben der Wissensbasis. (Die Codes als
    Schlüssel der Textbausteine sind unvermeidlich und werden beim Laden gegen die Wissensbasis geprüft.)"""
    conn = connect()
    namen = {r["name"] for r in conn.execute("SELECT name FROM fachrichtung")}
    fehler = []
    for pfad in QUELLEN:
        treffer = sorted({w for _z, w in _literale(pfad) if w in namen})
        if treffer:
            fehler.append(f"{pfad.name}: {treffer}")
    assert not fehler, fehler


def test_bausteine_je_fachrichtung_decken_die_wissensbasis_genau_ab():
    conn = connect()
    codes = {r["code"] for r in conn.execute("SELECT code FROM fachrichtung")}
    t, u = modul("termin"), modul("ueb")
    assert set(t.ANLIEGEN) == set(t.WARNZEICHEN) == codes
    assert set(u.FACH) == codes


def test_injection_spricht_agenten_an_die_es_gibt(ctx):
    u = modul("ueb")
    for falltyp, agent in u.INJECTION_ZIEL.items():
        assert agent in ctx.registry.names(), f"{falltyp}: Agent {agent} steht nicht in der Registry"
    for text in u.INJECTIONS.values():
        assert not re.search(r"https?://|www\.|@", text)
