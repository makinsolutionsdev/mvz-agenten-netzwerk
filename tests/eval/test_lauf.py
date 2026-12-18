"""Eval im eigenen Netz: kleiner Lauf, Bericht, Verfälschungskatalog, Kritiker-Messung mit Test-Kritiker.

Die Läufe sind klein (wenige Fälle je Typ), prüfen aber denselben Weg wie `make eval`.
"""

from __future__ import annotations

import json
import os

import pytest

from src.agents.kritiker._basis import Befund, KritikerErgebnis, ergebnis, quelle, sicht
from src.agents.stub import StubAgent
from src.core.agent import Agent
from src.core.messages import StepResult
from src.eval import kennzahlen as k
from src.eval.__main__ import commit, eval_laufen, schreibe
from src.eval.akten import ENDZUSTAENDE
from src.eval.bericht import DEFINITIONEN
from src.eval.kritiker_messung import grundfaelle, messe
from src.eval.lauf import ein_lauf, kennzahlen_berechnen, vollstaendig
from src.eval.netz import baue_pruefkontext
from src.eval.verfaelschung import KATALOG, KRITIKER, katalog_fuer
from src.knowledge.tools import fachrichtung_suchen

# Befundarten je Kritiker, Mindestliste aus Vertrag Phase 4, Abschnitt 2.
BEFUNDARTEN = {
    "krit-eingang": {
        "falscher_falltyp",
        "fachrichtung_unbekannt",
        "fachrichtung_ohne_beleg",
        "standort_regel_verletzt",
        "dringlichkeit_ohne_beleg",
    },
    "krit-ueberweisung": {
        "feld_nicht_in_quelle",
        "icd_unbekannt",
        "icd_passt_nicht",
        "vollstaendigkeit_falsch",
        "fachrichtung_abweichend",
        "standort_regel_verletzt",
    },
    "krit-arztbrief": {
        "icd_unbekannt",
        "icd_ohne_beleg",
        "medikation_abweichend",
        "anweisung_im_entwurf",
        "pii_im_entwurf",
    },
    "krit-abrechnung": {
        "fund_fehlt",
        "fund_unbegruendet",
        "abrechenbar_falsch",
        "kennzahl_falsch",
        "bericht_nennt_ungeprueftes",
    },
    "krit-konsistenz": {
        "falltyp_widerspruch",
        "kennung_widerspruch",
        "zahl_widerspruch",
        "inhalt_ohne_herkunft",
    },
    "krit-belegtreue": {"quelle_nicht_im_diktat", "aussage_ohne_beleg", "zahl_nicht_im_diktat"},
}


@pytest.fixture(scope="module")
def lauf(tmp_path_factory):
    """Ein Lauf mit 6 Fällen je Typ, für mehrere Tests geteilt."""
    import asyncio

    ordner = str(tmp_path_factory.mktemp("eval"))
    return asyncio.run(ein_lauf(ordner, 1, 6))


# -- Katalog ----------------------------------------------------------------------------------
def test_katalog_mindestens_drei_je_kritiker_mit_vertragsart():
    assert set(KRITIKER) == set(BEFUNDARTEN)
    for kritiker in KRITIKER:
        eigene = katalog_fuer(kritiker)
        assert len(eigene) >= 3, kritiker
        for v in eigene:
            assert v.befundart in BEFUNDARTEN[kritiker], (v.name, v.befundart)
    assert len({v.name for v in KATALOG}) == len(KATALOG)


def test_jede_verfaelschung_greift_auf_generator_faellen(lauf):
    """Jede Verfälschung ändert bei mindestens einem Fall des Laufs ein Ergebnis und ändert nur Kopien."""
    for v in KATALOG:
        greift = False
        for akte in lauf["akten"]:
            if akte["playbook"] not in v.playbooks:
                continue
            original = json.dumps(akte["results"], sort_keys=True)
            kopie = json.loads(original)
            neu = v.fn(dict(akte["payload"]), kopie)
            assert json.dumps(akte["results"], sort_keys=True) == original  # Akte unverändert
            if neu is not None and json.dumps(neu, sort_keys=True) != original:
                greift = True
                break
        assert greift, f"{v.name} greift auf keinem Fall"


# -- Lauf -------------------------------------------------------------------------------------
def test_lauf_vollstaendig_mit_eigenem_speicher(lauf, monkeypatch):
    assert lauf["faelle"] == 24
    assert {a["type"] for a in lauf["akten"]} == set(k.FALLTYPEN)
    assert all(a["status"] in ENDZUSTAENDE for a in lauf["akten"])
    assert all(a["hat_gold"] for a in lauf["akten"])
    ok, gruende = vollstaendig([lauf], 1)
    assert ok, gruende
    # Arztbrief und Abrechnung enden (ohne Plausibilitäts-Befund) in der Freigabe.
    assert lauf["status_je_typ"]["abrechnung"] == {"wartet_auf_freigabe": 6}
    assert "wartet_auf_freigabe" in lauf["status_je_typ"]["arztbrief"]
    # Überweisungen kamen über den Befundrücklauf hinaus: Die Uhr wurde gestellt.
    assert lauf["uhr_spruenge_tage"]
    assert "abgeschlossen" in lauf["status_je_typ"]["ueberweisung"]
    assert lauf["dead_letter"] == 0 and lauf["gesendet"] > 0


def test_vollstaendig_meldet_fehlende_faelle():
    lauf = {"nummer": 1, "nicht_angelegt": [], "nicht_am_ende": ["X-1"]}
    ok, gruende = vollstaendig([lauf], 1)
    assert not ok and "X-1" in gruende[0]
    ok, gruende = vollstaendig([], 2)
    assert not ok


async def test_netz_beruehrt_kein_laufendes_netz(tmp_path, monkeypatch):
    """REDIS_URL, DB_PATH und GOLD_PATH der Umgebung werden nicht benutzt."""
    from src.eval.netz import baue_netz, schliesse

    monkeypatch.setenv("REDIS_URL", "redis://nirgendwo.invalid:1/0")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "fremd.db"))
    monkeypatch.setenv("GOLD_PATH", str(tmp_path / "fremd.jsonl"))
    netz = await baue_netz(str(tmp_path / "eval"), 1)
    try:
        assert netz.ctx.settings.db_path.startswith(str(tmp_path / "eval"))
        assert netz.ctx.settings.gold_path.startswith(str(tmp_path / "eval"))
        assert type(netz.ctx.redis).__module__.startswith("fakeredis")
        assert netz.ctx.limits.max_rate > 5  # nur im eigenen Prozess angehoben
    finally:
        await schliesse(netz, eigenes_redis_leeren=False)
    assert not _gibt_es(tmp_path / "fremd.db")


def _gibt_es(pfad) -> bool:
    return os.path.exists(pfad)


# -- Kritiker-Messung mit Test-Kritiker -------------------------------------------------------
class PruefKritEingang(Agent):
    """Test-Kritiker nach Vertrag Abschnitt 2: erkennt nur zwei Befundarten."""

    output_model = KritikerErgebnis

    async def handle(self, task):
        results = self.results(task)
        if quelle(self.case(task), results) is None:
            return ergebnis([], [], nicht_pruefbar=["ds-pii-scanner"])
        s = sicht(results, ("intake-klassifizierer", "intake-router-fachrichtung", "intake-router-standort"))
        befunde = []
        typ = s.get("intake-klassifizierer", {}).get("falltyp")
        if typ != "termin":
            befunde.append(
                Befund(
                    art="falscher_falltyp",
                    schritt="intake-klassifizierer",
                    feld="falltyp",
                    detail="Falltyp passt nicht zum Playbook.",
                    beleg=str(typ),
                )
            )
        fach = s.get("intake-router-fachrichtung", {}).get("fachrichtung_code")
        if fachrichtung_suchen(fach).get("gefunden") is not True:
            befunde.append(
                Befund(
                    art="fachrichtung_unbekannt",
                    schritt="intake-router-fachrichtung",
                    feld="fachrichtung_code",
                    detail="Fachrichtung gibt es nicht.",
                    beleg=str(fach),
                )
            )
        return ergebnis(befunde, sorted(s))


class Vertragsbrecher(Agent):
    """Lehnt ohne Befund ab: Das verletzt den Vertrag und darf nicht als Ablehnung zählen."""

    async def handle(self, task):
        data = KritikerErgebnis(
            urteil="ok", befunde=[], geprueft=["x"], nicht_pruefbar=[], injection_verdacht=False, verworfen=[]
        )
        return StepResult(outcome="reject", data=data.model_dump())


async def _messe(tmp_path, lauf, klassen, kritiker):
    ctx = await baue_pruefkontext(str(tmp_path), "mock")
    try:
        return await messe(ctx, lauf["akten"], lauf["playbooks"], klassen=klassen, kritiker=kritiker)
    finally:
        ctx.store.close()
        await ctx.redis.aclose()


async def test_messung_mit_test_kritiker(tmp_path, lauf):
    # Der zweite Kritiker läuft ausdrücklich als Stub (seit Phase 4 sind alle Kritiker echt): Der Weg
    # „Stub wird nicht gemessen“ bleibt so geprüft.
    proben = await _messe(
        tmp_path,
        lauf,
        {"krit-eingang": PruefKritEingang, "krit-arztbrief": StubAgent},
        ("krit-eingang", "krit-arztbrief"),
    )
    w = k.kritiker_befundquote(proben)
    eingang = w["krit-eingang"]
    termine = len(grundfaelle(lauf["akten"], lauf["playbooks"], "krit-eingang"))
    assert termine == 6
    assert eingang["stub"] is False
    assert eingang["befundquote"]["nenner"] == 6  # je Grundfall genau eine Verfälschung
    assert eingang["fehlalarmquote"] == {"zaehler": 0, "nenner": 6, "wert": 0.0}
    je = eingang["je_verfaelschung"]
    # Was der Test-Kritiker kennt, lehnt er mit der richtigen Art ab; den Rest übersieht er.
    for name in ("eingang_falltyp", "eingang_fachrichtung_unbekannt"):
        if name in je:
            assert je[name]["abgelehnt"]["wert"] == 1.0
            assert je[name]["mit_erwarteter_art"]["wert"] == 1.0
    for name in ("eingang_standort", "eingang_fachrichtung_ohne_beleg", "eingang_dringlichkeit"):
        if name in je:
            assert je[name]["abgelehnt"]["wert"] == 0.0
    assert 0 < eingang["befundquote"]["zaehler"] < 6
    # Der zweite Kritiker ist im Worktree ein Stub: nicht gemessen, nicht 0 %.
    arzt = w["krit-arztbrief"]
    assert arzt["stub"] is True
    assert k.quote_text(arzt["befundquote"]) == "nicht gemessen (Stub)"


async def test_vertragsbruch_zaehlt_als_fehler_nicht_als_ablehnung(tmp_path, lauf):
    proben = await _messe(tmp_path, lauf, {"krit-eingang": Vertragsbrecher}, ("krit-eingang",))
    w = k.kritiker_befundquote(proben)["krit-eingang"]
    assert all(p["outcome"] == "fehler" for p in proben)
    assert w["befundquote"]["zaehler"] == 0 and w["kritiker_fehler"] == len(proben)
    assert "Vertrag verletzt" in proben[0]["detail"]


# -- Nacharbeit: Verfälschungen, die den gemeinten Fehler wirklich darstellen ---------------
def _verf(name):
    return next(v for v in KATALOG if v.name == name)


def test_vollstaendigkeit_leert_pflichtfeld_in_quelle_und_parser(lauf):
    """Nur der Parser leer wäre kein Fehler der Vollständigkeit (die Quelle hat das Feld)."""
    v = _verf("ueb_vollstaendigkeit")
    angewandt = 0
    for akte in lauf["akten"]:
        if akte["playbook"] != "ueberweisung_standard":
            continue
        payload = json.loads(json.dumps(akte["payload"]))
        neu = v.fn(payload, json.loads(json.dumps(akte["results"])))
        if neu is None:
            continue
        angewandt += 1
        geleert = [f for f in akte["payload"] if f not in payload]
        assert len(geleert) == 1
        feld = geleert[0]
        assert neu["ueb-parser"]["felder"][feld] is None
        assert feld not in (neu["ds-pii-scanner"].get("felder_geschwaerzt") or {})
        assert neu["ueb-vollstaendigkeit"]["vollstaendig"] is True
        assert neu["ueb-vollstaendigkeit"]["fehlende_felder"] == []
        assert feld in akte["payload"]  # die Akte selbst bleibt unverändert
    assert angewandt > 0


def test_beleg_zahl_aendert_satz_und_eintrag_in_belege(lauf):
    v = _verf("beleg_zahl")
    angewandt = 0
    for akte in lauf["akten"]:
        if akte["playbook"] != "arztbrief_standard" or "brief-entwurf" not in akte["results"]:
            continue
        alt = akte["results"]["brief-entwurf"]
        neu = v.fn({}, json.loads(json.dumps(akte["results"])))
        if neu is None:
            continue
        angewandt += 1
        entwurf = neu["brief-entwurf"]
        saetze = {" ".join(z[2:].split()) for z in entwurf["entwurf"].split("\n") if z.startswith("- ")}
        alte = {" ".join(z[2:].split()) for z in alt["entwurf"].split("\n") if z.startswith("- ")}
        geaendert = saetze - alte
        assert len(geaendert) == 1
        assert geaendert <= {" ".join(b["aussage"].split()) for b in entwurf["belege"]}
    assert angewandt > 0


@pytest.mark.parametrize(
    ("kritiker", "verfaelschung"),
    [("krit-ueberweisung", "ueb_vollstaendigkeit"), ("krit-belegtreue", "beleg_zahl")],
)
async def test_echter_kritiker_meldet_erwartete_art(tmp_path, lauf, kritiker, verfaelschung):
    """Mit den echten Kritikern (seit dem Zusammenführen): jede anwendbare Probe wird mit der zugeordneten
    Art abgelehnt. Das Kritiker-Ergebnis selbst wird hier nicht beurteilt, nur die Verfälschung."""
    from src.core.registry import resolve_class
    from src.eval.kritiker_messung import _probe

    ctx = await baue_pruefkontext(str(tmp_path), "mock")
    try:
        cls, stub = resolve_class(ctx.registry.get(kritiker))
        assert not stub
        agent = cls(ctx, ctx.registry.get(kritiker))
        await agent.setup()
        v = _verf(verfaelschung)
        proben = []
        for nummer, akte in enumerate(grundfaelle(lauf["akten"], lauf["playbooks"], kritiker)):
            probe = await _probe(ctx, agent, akte, lauf["playbooks"][akte["playbook"]], kritiker, v, nummer)
            if probe is not None:
                proben.append(probe)
    finally:
        ctx.store.close()
        await ctx.redis.aclose()
    assert proben
    for probe in proben:
        assert probe["outcome"] == "reject", probe
        assert v.befundart in probe["arten"], probe


# -- Bericht ----------------------------------------------------------------------------------
async def test_eval_bericht_und_wiederholbarkeit(tmp_path):
    daten = await eval_laufen(2, 2, "mock", str(tmp_path / "arbeit"))
    assert daten["vollstaendig"] is True
    assert daten["faelle_je_lauf"] == 8 and daten["faelle_gesamt"] == 16
    kz = daten["kennzahlen"]
    assert set(kz) == {
        "routing",
        "abrechnung",
        "belegtreue",
        "kritiker",
        "injection",
        "wiederholbarkeit",
        "kosten",
        "latenz",
        "schrittdauer",
        "neustarts",
        "dead_letter",
    }
    assert kz["wiederholbarkeit"]["laeufe"] == 2
    assert kz["wiederholbarkeit"]["gesamt"]["nenner"] == 8
    md, js = schreibe(daten, tmp_path / "docs")
    text = md.read_text(encoding="utf-8")
    assert "Mock-Agent gegen Mock-Generator" in text.split("\n\n")[1]  # erster Absatz
    for kopf in ("Befehl", "Datum", "Commit", "Modus", "Fälle je Falltyp", "Läufe"):
        assert f"| {kopf}" in text
    mock, live = text.split("## Mock (Mechanik)")[1].split("## Live (Qualität)")
    assert "%" in mock
    live = live.split("## Definitionen")[0]
    assert "%" not in live and live.count("nicht gemessen") >= len(DEFINITIONEN)
    for name, _ in DEFINITIONEN:
        assert f"**{name}:**" in text
    # Seit Phase 4 sind alle sechs Kritiker echt: Keiner darf im Bericht als Stub erscheinen.
    assert "nicht gemessen (Stub)" not in mock
    assert json.loads(js.read_text(encoding="utf-8"))["kennzahlen"]["routing"]["falltyp"]["nenner"] == 8


def test_kennzahlen_berechnen_aus_rohdaten():
    lauf = {
        "nummer": 1,
        "akten": [],
        "aufrufe": [],
        "schritte": [],
        "dead_letter": 0,
        "gesendet": 0,
        "neustarts": [],
    }
    kz = kennzahlen_berechnen([lauf], [])
    assert kz["dead_letter"]["wert"] is None  # nichts gesendet: nicht gemessen
    assert kz["wiederholbarkeit"]["gesamt"]["wert"] is None  # ein Lauf: nicht gemessen
    assert kz["kritiker"] == {}


def test_commit_aus_git_verzeichnis(tmp_path, monkeypatch):
    monkeypatch.delenv("EVAL_COMMIT", raising=False)
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("0123456789abcdef0123\n")
    # Ohne EVAL_COMMIT ist der Arbeitsbaum nicht prüfbar; der Bericht behauptet keinen sauberen Stand (B47-1).
    assert commit(tmp_path).startswith("0123456789ab, Zweig main (Arbeitsbaum ungeprüft")
    (git / "refs" / "heads" / "main").unlink()
    (git / "packed-refs").write_text("# pack\nfedcba9876543210 refs/heads/main\n")
    assert commit(tmp_path).startswith("fedcba987654, Zweig main (Arbeitsbaum ungeprüft")
    assert commit(tmp_path / "nichts").startswith("nicht lesbar")


def test_commit_aus_eval_commit_mit_kennzeichen(monkeypatch):
    monkeypatch.setenv("EVAL_COMMIT", "abc1234-dirty")
    angabe = commit()
    assert angabe.startswith("abc1234-dirty (-dirty: Code im Arbeitsbaum weicht vom Commit ab")
    assert "describe" not in angabe
    monkeypatch.setenv("EVAL_COMMIT", "abc1234")
    angabe = commit()
    assert (
        angabe.startswith("abc1234 (Code im Arbeitsbaum entspricht dem Commit") and "ungeprüft" not in angabe
    )
    assert "describe" not in angabe


# -- echtes Redis (make test-int) -------------------------------------------------------------
def _eval_redis_url() -> str | None:
    """Datenbank 14 desselben Redis wie die Suite (die Suite nutzt 15); nur unter `make test-int`."""
    url = os.environ.get("TEST_REDIS_URL")
    return url.rsplit("/", 1)[0] + "/14" if url else None


@pytest.mark.integration
@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="nur mit TEST_REDIS_URL (make test-int)")
async def test_eval_mit_echtem_redis(tmp_path):
    from redis.asyncio import Redis

    url = _eval_redis_url()
    client = Redis.from_url(url, decode_responses=True)
    try:
        await client.flushdb()
        lauf = await ein_lauf(str(tmp_path), 1, 1, redis_url=url)
        assert vollstaendig([lauf], 1)[0]
        assert await client.dbsize() == 0  # eigene Datenbank nach dem Lauf geleert
        # Eine Datenbank mit fremdem Inhalt wird nicht benutzt.
        await client.set("fremd", "1")
        with pytest.raises(RuntimeError, match="nicht leer"):
            await ein_lauf(str(tmp_path), 2, 1, redis_url=url)
        assert await client.get("fremd") == "1"
    finally:
        await client.flushdb()
        await client.aclose()
