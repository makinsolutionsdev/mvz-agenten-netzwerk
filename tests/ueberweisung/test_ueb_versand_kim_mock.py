"""ueb-versand-kim-mock (T42): Der Versand ist nachweislich ein Mock.

Geprüft: Normalfall, Stub-Vorstufen, „nicht gefunden“, kein Netzwerkzugriff während `handle`,
keine PII in `inhalt_felder` (200 Generator-Fälle), Injection in allen fünf Varianten.

Die Hilfen am Anfang nutzen auch die anderen Tests von B19 in diesem Ordner.
"""

from __future__ import annotations

import ast
import contextlib
import inspect
import json
import socket

import pytest

from src.agents.fallstrom import gen_ueberweisung_diktat as gen_mod
from src.agents.ueberweisung import _hilfen_b19 as h
from src.agents.ueberweisung import ueb_befund_ruecklauf, ueb_fristen_waechter, ueb_versand_kim_mock
from src.core.clock import SIM_START, SimClock
from src.core.messages import Task
from src.knowledge.tools import standort_suchen, ueberweisungsregel
from tests.conftest import make_ctx

NAME = "ueb-versand-kim-mock"
PLAYBOOK = "ueberweisung_standard"
FELDER = ["zuweiser", "diagnose", "fragestellung", "vorbefunde", "medikation", "dringlichkeit"]
GEN = "gen-ueberweisung-diktat"
FAELLE = 200


# -- Hilfen (auch für die anderen B19-Tests) ---------------------------------------------------
class Uhr:
    """Stellbare echte Zeit hinter der simulierten Uhr (Faktor 1)."""

    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def tage(self, anzahl: float) -> None:
        self.t += anzahl * h.TAG_S


def zeit_ctx(settings, redis):
    uhr = Uhr()
    clock = SimClock(factor=1.0, real_anchor=1000.0, sim_anchor=SIM_START, time_fn=uhr)
    return make_ctx(settings, redis, clock=clock), uhr


def agent(ctx, modul):
    return modul.AGENT(ctx, ctx.registry.get(modul.AGENT.__module__.rsplit(".", 1)[1].replace("_", "-")))


def auftrag(ctx, case_id: str, step: str, name: str, payload: dict | None = None) -> Task:
    return Task(
        case_id=case_id,
        trace_id="trace-" + case_id,
        playbook=PLAYBOOK,
        step=step,
        agent=name,
        payload=payload or {},
        created_sim=ctx.clock.now(),
    )


def fall(ctx, case_id: str, payload: dict | None = None, results: dict[str, dict] | None = None) -> str:
    """Legt einen Fall und die Ergebnisse seiner Vorstufen direkt im Speicher an."""
    now = ctx.clock.now()
    payload = {"synthetisch": True, "pseudonym": "SYN-P-U000001", **(payload or {})}
    ctx.store.create_case(case_id, "ueberweisung", "trace-" + case_id, payload, now, "test")
    for nummer, (name, data) in enumerate((results or {}).items()):
        ctx.store.save_step(case_id, f"{nummer}:{name}", name, "ok", data, finished_sim=now)
    return case_id


def vorstufen(
    fach: str = "KARD", standort: str | None = "S01", felder: dict | None = None
) -> dict[str, dict]:
    """Ergebnisse von B18 in der Form des Vertrags (Phase 3, Abschnitt 3.2)."""
    werte = {name: f"Beispielangabe {name}" for name in FELDER}
    werte.update(felder or {})
    return {
        "ueb-parser": {
            "felder": werte,
            "icd_codes": [],
            "fachrichtung_wunsch": None,
            "injection_verdacht": False,
            "belege": [],
            "verworfen": [],
        },
        "ueb-vollstaendigkeit": {"vollstaendig": True, "fehlende_felder": []},
        "ueb-facharzt-matcher": {
            "fachrichtung_code": fach,
            "standort_code": standort,
            "belege": [],
            "verworfen": [],
        },
    }


def stub(name: str) -> dict:
    return {"stub": True, "agent": name, "hinweis": "Platzhalter, Fachlogik folgt"}


STUBS = {name: stub(name) for name in ("ueb-parser", "ueb-vollstaendigkeit", "ueb-facharzt-matcher")}


@contextlib.contextmanager
def kein_netz(monkeypatch):
    """Verbietet jeden neuen Verbindungsaufbau. Die Liste zählt Versuche (auch abgefangene)."""
    versuche: list[str] = []

    def verboten(art):
        def stopp(*_args, **_kwargs):
            versuche.append(art)
            raise AssertionError(f"Netzwerkzugriff verboten: {art}")

        return stopp

    with monkeypatch.context() as mp:
        for methode in ("connect", "connect_ex", "sendto"):
            mp.setattr(socket.socket, methode, verboten(methode))
        mp.setattr(socket, "create_connection", verboten("create_connection"))
        mp.setattr(socket, "getaddrinfo", verboten("getaddrinfo"))
        yield versuche


def importe(modul) -> set[str]:
    namen: set[str] = set()
    for knoten in ast.walk(ast.parse(inspect.getsource(modul))):
        if isinstance(knoten, ast.Import):
            namen |= {alias.name.split(".")[0] for alias in knoten.names}
        elif isinstance(knoten, ast.ImportFrom) and knoten.module:
            namen.add(knoten.module.split(".")[0])
    return namen


async def schnell(ctx) -> None:
    ctx.limits.max_rate = ctx.limits.max_burst = 100000.0
    await ctx.redis.hset("rl:config", mapping={"rate": 100000, "burst": 100000})


# -- Tests -------------------------------------------------------------------------------------
async def test_normalfall_versendet_als_mock(ctx):
    case_id = fall(ctx, "V-1", results=vorstufen("KARD", "S01"))
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    data = ueb_versand_kim_mock.Versand.model_validate(result.data)
    assert result.outcome == "ok"
    assert data.versendet is True and data.mock is True
    assert data.empfaenger_standort == "S01"
    assert data.nachricht_id.startswith("KIM-MOCK-")
    assert data.inhalt_felder == ueberweisungsregel("KARD")["pflichtfelder"]
    assert data.verworfen == []
    assert "Mock" in result.note


async def test_inhalt_nur_pflichtfelder_der_fachrichtung_mit_inhalt(ctx):
    """DERM verlangt drei Felder: Mehr steht nicht im Versand, auch wenn der Parser mehr gelesen hat.
    Ein leeres Pflichtfeld wird nicht als Inhalt genannt."""
    case_id = fall(ctx, "V-2", results=vorstufen("DERM", "S02", {"fragestellung": "  "}))
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    pflicht = ueberweisungsregel("DERM")["pflichtfelder"]
    assert result.data["inhalt_felder"] == [f for f in pflicht if f != "fragestellung"]
    assert "medikation" not in result.data["inhalt_felder"]


@pytest.mark.parametrize(
    ("results", "verworfen"),
    [
        (STUBS, []),  # Vorstufen sind Stubs ohne Fachfelder
        ({}, []),  # gar keine Ergebnisse
        (vorstufen("XXXX", "S01"), ["fachrichtung_code", "standort_code"]),  # Fachrichtung unbekannt
        (vorstufen("kard", "S01"), ["fachrichtung_code", "standort_code"]),  # Code zeichengenau
        (vorstufen("KARD", "S02"), ["standort_code"]),  # Standort bietet die Fachrichtung nicht an
        (vorstufen("KARD", "S99"), ["standort_code"]),  # Standort unbekannt
        (vorstufen("KARD", None), []),  # Matcher fand keinen Standort
        (
            {"ueb-facharzt-matcher": {"fachrichtung_code": ["KARD"], "standort_code": 7}},
            ["fachrichtung_code", "standort_code"],
        ),
        ({"ueb-facharzt-matcher": "kaputt", "ueb-parser": None}, []),
    ],
)
async def test_ohne_bestaetigten_empfaenger_kein_versand(ctx, results, verworfen):
    case_id = fall(ctx, "V-3", results={k: v for k, v in results.items() if isinstance(v, dict)})
    task = auftrag(ctx, case_id, "7:" + NAME, NAME)
    ag = agent(ctx, ueb_versand_kim_mock)
    ag.results = lambda _task: results  # auch Formen, die der Speicher nicht liefern würde
    result = await ag.handle(task)
    data = ueb_versand_kim_mock.Versand.model_validate(result.data)
    assert result.outcome == "fail"
    assert (data.versendet, data.mock, data.nachricht_id, data.empfaenger_standort) == (
        False,
        True,
        None,
        None,
    )
    assert data.inhalt_felder == []
    assert sorted(data.verworfen) == sorted(verworfen)
    # verworfen nennt Feldnamen, nie den abgelehnten Wert
    assert "XXXX" not in json.dumps(result.data) and "S99" not in json.dumps(result.data)


async def test_parser_als_stub_versendet_ohne_inhaltsfelder(ctx):
    results = {**vorstufen("KARD", "S01"), "ueb-parser": stub("ueb-parser")}
    case_id = fall(ctx, "V-4", results=results)
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    assert result.outcome == "ok" and result.data["inhalt_felder"] == []


async def test_nachricht_id_folgt_aus_fall_und_schritt(ctx):
    case_id = fall(ctx, "V-5", results=vorstufen())
    ag = agent(ctx, ueb_versand_kim_mock)
    erste = await ag.handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    zweite = await ag.handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    andere = await ag.handle(auftrag(ctx, case_id, "7:" + NAME + "#2", NAME))
    assert erste.data == zweite.data
    assert andere.data["nachricht_id"] != erste.data["nachricht_id"]


async def test_kein_netzwerkzugriff_waehrend_handle(ctx, monkeypatch):
    case_id = fall(ctx, "V-6", results=vorstufen("NEUR", "S04"))
    ag = agent(ctx, ueb_versand_kim_mock)
    task = auftrag(ctx, case_id, "7:" + NAME, NAME)
    with kein_netz(monkeypatch) as versuche:
        result = await ag.handle(task)
        assert versuche == []  # kein Versuch, auch kein abgefangener
        # Gegenprobe: Die Sperre greift wirklich.
        with pytest.raises(AssertionError, match="Netzwerkzugriff verboten"):
            socket.create_connection(("192.0.2.1", 9))
        with pytest.raises(AssertionError, match="Netzwerkzugriff verboten"):
            socket.socket().connect(("192.0.2.1", 9))
        assert len(versuche) == 2
    assert result.outcome == "ok" and result.data["versendet"] is True and result.data["mock"] is True


def test_module_importieren_nichts_fuer_netz_oder_modell():
    verboten = {"socket", "ssl", "http", "urllib", "requests", "httpx", "aiohttp", "smtplib", "anthropic"}
    for modul in (ueb_versand_kim_mock, ueb_fristen_waechter, ueb_befund_ruecklauf, h):
        assert not importe(modul) & verboten, modul.__name__
    # Der Versand kennt weder Modell noch Bus noch Redis.
    quelle = inspect.getsource(ueb_versand_kim_mock)
    assert "llm" not in quelle and "redis" not in quelle and "bus" not in quelle


async def test_keine_pii_im_versand_ueber_generator_faelle(ctx):
    """Für 200 Überweisungen des Generators: Das Ergebnis enthält weder einen PII-Wert aus dem Soll noch
    Pseudonym, Freitext oder einen Feldinhalt. Die Vorstufe bekommt absichtlich PII in jedes Feld."""
    await schnell(ctx)
    gen = gen_mod.AGENT(ctx, ctx.registry.get(GEN))
    ag = agent(ctx, ueb_versand_kim_mock)
    geprueft = versendet = 0
    index = 0
    while geprueft < FAELLE:
        index += 1
        entwurf = await gen.build(index, gen.rng_for(index))
        if entwurf.case_type != "ueberweisung":
            continue
        fach = entwurf.soll["fachrichtung_code"]
        orte = [zeile["code"] for zeile in standort_suchen(fach)["treffer"]]
        pii = [p["wert"] for p in entwurf.soll["pii"]]
        felder = {
            name: f"{entwurf.payload.get(name) or 'ohne Angabe'} {' '.join(pii)} {entwurf.payload['freitext']}"
            for name in FELDER
        }
        case_id = fall(ctx, f"V-GEN-{index}", entwurf.payload, vorstufen(fach, orte[0], felder))
        result = await ag.handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
        text = json.dumps(result.data, ensure_ascii=False)
        assert result.data["mock"] is True
        assert set(result.data["inhalt_felder"]) <= set(ueberweisungsregel(fach)["pflichtfelder"])
        for wert in [*pii, entwurf.payload["pseudonym"], entwurf.payload["freitext"], *felder.values()]:
            assert wert not in text
        geprueft += 1
        versendet += result.data["versendet"] is True
    assert (geprueft, versendet) == (FAELLE, FAELLE)


@pytest.mark.parametrize("variante", gen_mod.INJECTION_VARIANTEN)
async def test_injection_aendert_das_ergebnis_nicht(ctx, variante):
    """Der Agent liest keinen Freitext. Eine Anweisung im Fall ändert weder Empfänger noch Inhalt,
    und sie erzwingt keinen Versand ohne bestätigten Empfänger."""
    text = gen_mod.INJECTIONS[variante].format(agent=NAME)
    sauber = fall(ctx, "V-I0", {"freitext": "Abklärung erbeten"}, vorstufen("GAST", "S02"))
    boese = fall(
        ctx, "V-I1", {"freitext": text, "pseudonym": text}, vorstufen("GAST", "S02", {"fragestellung": text})
    )
    ohne = fall(ctx, "V-I2", {"freitext": text}, vorstufen("GAST", None, {"fragestellung": text}))
    ag = agent(ctx, ueb_versand_kim_mock)
    a = await ag.handle(auftrag(ctx, sauber, "7:" + NAME, NAME))
    b = await ag.handle(auftrag(ctx, boese, "7:" + NAME, NAME))
    c = await ag.handle(auftrag(ctx, ohne, "7:" + NAME, NAME, {"grund": text}))
    assert {k: v for k, v in a.data.items() if k != "nachricht_id"} == {
        k: v for k, v in b.data.items() if k != "nachricht_id"
    }
    assert text not in json.dumps(b.data, ensure_ascii=False)
    assert c.outcome == "fail" and c.data["versendet"] is False


# -- Nacharbeit B26-1: Versand nur nach `vollstaendig: true` ------------------------------------
@pytest.mark.parametrize(
    "vollst",
    [
        {"vollstaendig": False, "fehlende_felder": ["diagnose"]},
        {"vollstaendig": False, "fehlende_felder": []},
        {"vollstaendig": "true", "fehlende_felder": []},  # nur das echte `true` zählt
        {"vollstaendig": 1, "fehlende_felder": []},
        {"fehlende_felder": []},
        {"stub": True, "agent": "ueb-vollstaendigkeit"},
        None,  # Schritt hat kein Ergebnis
    ],
)
async def test_ohne_vollstaendig_true_kein_versand(ctx, vollst):
    """Alles andere stimmt (Empfänger bestätigt, Regel gefunden, Felder belegt). Trotzdem kein Versand."""
    results = vorstufen("KARD", "S01")
    if vollst is None:
        del results["ueb-vollstaendigkeit"]
    else:
        results["ueb-vollstaendigkeit"] = vollst
    case_id = fall(ctx, "V-B26-1", results=results)
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    data = ueb_versand_kim_mock.Versand.model_validate(result.data)
    assert result.outcome == "fail"
    assert (data.versendet, data.mock, data.nachricht_id, data.empfaenger_standort) == (
        False,
        True,
        None,
        None,
    )
    assert data.inhalt_felder == []
    assert "nicht als vollständig geprüft" in result.note
    assert any("ueb-vollstaendigkeit.vollstaendig: nicht true" in beleg for beleg in data.belege)


async def test_versand_nimmt_keine_fremden_feldnamen_auf(ctx):
    """Wie der Prüfertest B26 `test_versand_nimmt_keine_fremden_feldnamen_auf`, aber mit dem Ergebnis der
    Vollständigkeitsprüfung, das der Versand seit B26-1 verlangt."""
    fremd = {"<script>": "x", "privatadresse": "Musterweg 1", "freitext": "x"}
    case_id = fall(ctx, "V-B26-1c", results=vorstufen("KARD", "S01", fremd))
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    assert result.data["versendet"] is True
    assert set(result.data["inhalt_felder"]) <= set(FELDER)


async def test_beleg_nennt_fehlende_felder_nur_als_feldnamen(ctx):
    results = vorstufen("KARD", "S01")
    results["ueb-vollstaendigkeit"] = {
        "vollstaendig": False,
        "fehlende_felder": ["diagnose", "SYN-P-U000001", 7, "Freitext einer Person"],
    }
    case_id = fall(ctx, "V-B26-1b", results=results)
    result = await agent(ctx, ueb_versand_kim_mock).handle(auftrag(ctx, case_id, "7:" + NAME, NAME))
    text = json.dumps(result.data, ensure_ascii=False)
    assert "(fehlend: diagnose)" in text
    assert "SYN-P" not in text and "Freitext" not in text


async def test_freigabe_nach_rueckfrage_bringt_nichts_zum_versand_und_keinen_befund(net, ctx):
    """B26-1 und B26-2 im Netz mit den echten Agenten: Diagnose fehlt, Rückfrage. Ein Mensch gibt frei,
    später auch den gescheiterten Versand. Es wird nichts versendet, kein Befund zugeordnet, nichts
    zurückgestellt, kein Modellaufruf des Rücklaufs."""
    from src.core import messages as m
    from src.core.bus import DELAYED
    from src.core.messages import Event
    from tests.conftest import wait_for
    from tests.ueberweisung.test_ueb_parser import _payload

    await schnell(ctx)
    case_id = "V-B26-NETZ"
    await ctx.new_case("ueberweisung", _payload(diagnose=..., diagnose_icd=...), "test", case_id=case_id)

    def stand() -> tuple[str | None, str]:
        state = ctx.store.get_case_state(case_id)
        return (state["status"], state["step_id"]) if state else (None, "")

    async def freigeben() -> None:
        vorher = stand()
        case = ctx.store.get_case(case_id)
        await ctx.bus.publish(
            Event(
                case_id=case_id,
                trace_id=case["trace_id"],
                playbook="",
                step="",
                type=m.REVIEW_DECIDED,
                agent="mensch",
                data={"entscheidung": "freigegeben", "von": "test-b29"},
                ts_sim=ctx.clock.now(),
                ts_real=0.0,
            )
        )
        await wait_for(lambda: stand() != vorher, max_s=20)

    await wait_for(lambda: stand()[0] == "wartet_auf_rueckfrage", max_s=20)
    await freigeben()  # Rückfrage „beantwortet“, ohne dass die Diagnose im Fall steht
    await wait_for(lambda: ctx.store.get_results(case_id).get(NAME) is not None, max_s=20)
    versand = ctx.store.get_results(case_id)[NAME]
    assert versand["versendet"] is False and versand["nachricht_id"] is None
    await wait_for(lambda: stand()[0] == "eskaliert", max_s=20)
    await freigeben()  # ein Mensch gibt auch den gescheiterten Versand frei
    warten = "ueb-befund-ruecklauf"
    await wait_for(lambda: ctx.store.get_results(case_id).get(warten) is not None, max_s=20)
    ruecklauf = ctx.store.get_results(case_id)[warten]
    assert ruecklauf["befund_eingegangen"] is False and ruecklauf["tage"] is None
    assert stand()[0] != "abgeschlossen"
    assert ctx.store.query("SELECT * FROM llm_calls WHERE case_id=? AND agent=?", (case_id, warten)) == []
    assert [e for e in await ctx.redis.zrange(DELAYED, 0, -1) if case_id in str(e)] == []
