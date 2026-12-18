"""Die vier Prüfungen des Chaos-Tests gegen gebaute Zustände: Jede muss einzeln scheitern können
(verlorener Auftrag, fehlendes Lebenszeichen, stehender Fall, zweite offene Freigabe) und im
unauffälligen Zustand bestehen. Kein Netz, nur Store und Redis."""

from __future__ import annotations

import json
import time

from src.chaos.pruefungen import (
    einspeisepause_bis,
    pruefe_agenten,
    pruefe_dubletten,
    pruefe_fortschritt,
    pruefe_verlust,
    zustandsmarken,
)
from src.core.agent import INTAKE_PAUSE_KEY, INTAKE_PAUSE_MAX_S, hb_key
from src.core.bus import agent_stream, group_name
from src.core.messages import Task

INTAKE = "intake-klassifizierer"
SCHRITT = f"0:{INTAKE}"


def fall(
    ctx, case_id: str, status: str | None = "laeuft", step: str = SCHRITT, agent: str = INTAKE, typ="termin"
):
    ctx.store.create_case(case_id, typ, f"trace-{case_id}", {"synthetisch": True}, 0.0, "test")
    if status is not None:
        ctx.store.set_case_state(
            case_id,
            now_sim=0.0,
            playbook="termin_standard",
            status=status,
            step_index=0,
            step_id=step,
            agent=agent,
        )


def auftrag(case_id: str, step: str = SCHRITT, agent: str = INTAKE) -> Task:
    return Task(
        case_id=case_id, trace_id=f"trace-{case_id}", playbook="termin_standard", step=step, agent=agent
    )


async def alle_melden(ctx, now: float, **abweichend) -> None:
    for spec in ctx.registry.agents:
        beat = {"ts": now, "agent": spec.name, "status": "bereit", "stub": False, "restarts": 0}
        beat.update(abweichend.get(spec.name.replace("-", "_"), {}))
        await ctx.redis.set(hb_key(spec.name), json.dumps(beat))


# -- 1. Alle Agenten laufen --------------------------------------------------------------------
async def test_pruefung_1_besteht_mit_40_frischen_lebenszeichen(ctx):
    now = time.time()
    await alle_melden(ctx, now)
    p = await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, 8.0, now=now + 1)
    assert p.bestanden and p.zahlen["erwartet"] == 40 and p.zahlen["frisch_und_laufend"] == 40
    assert p.befunde == []


async def test_pruefung_1_erkennt_fehlendes_lebenszeichen(ctx):
    now = time.time()
    await alle_melden(ctx, now)
    await ctx.redis.delete(hb_key("ueb-parser"))
    p = await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, 8.0, now=now)
    assert not p.bestanden and p.zahlen["frisch_und_laufend"] == 39 and p.zahlen["nicht_in_ordnung"] == 1
    assert p.befunde == ["ueb-parser: kein Lebenszeichen"]


async def test_pruefung_1_erkennt_altes_lebenszeichen_gestoppt_und_ausgefallen(ctx):
    now = time.time()
    await alle_melden(ctx, now, ueb_parser={"ts": now - 30}, brief_plausi={"status": "gestoppt"})
    ctx.store.set_agent_status("abr-bericht", "abrechnung", "ausgefallen")
    p = await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, 8.0, now=now)
    assert not p.bestanden and p.zahlen["frisch_und_laufend"] == 37
    text = " | ".join(p.befunde)
    assert "ueb-parser: Lebenszeichen 30.0 s alt" in text
    assert "brief-plausi: Lebenszeichen meldet gestoppt" in text
    assert "abr-bericht: agent_status meldet ausgefallen" in text


async def test_pruefung_1_ohne_ein_einziges_lebenszeichen_scheitert(ctx):
    p = await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, 8.0)
    assert not p.bestanden and p.zahlen["frisch_und_laufend"] == 0 and len(p.befunde) == 40


# -- 2. Keine Nachricht verloren ---------------------------------------------------------------
async def test_pruefung_2_besteht_wenn_jeder_laufende_fall_einen_nachweis_hat(ctx):
    fall(ctx, "A-stream")
    await ctx.bus.send_task(auftrag("A-stream"))
    fall(ctx, "B-ergebnis")
    ctx.store.save_step("B-ergebnis", SCHRITT, INTAKE, "ok", {}, finished_sim=0.0)
    fall(ctx, "C-zurueck", step="9:ueb-befund-ruecklauf", agent="ueb-befund-ruecklauf")
    await ctx.bus.schedule(auftrag("C-zurueck", "9:ueb-befund-ruecklauf", "ueb-befund-ruecklauf"), 1e12)
    fall(ctx, "D-deadletter")
    ctx.store.add_dead_letter("stream:agent:x", "1-0", INTAKE, "3 Versuche", "{}", "D-deadletter", SCHRITT)
    fall(ctx, "E-fertig", status="abgeschlossen")
    fall(ctx, "F-neu", status=None)  # eben angelegt, die Engine hat ihn noch nicht übernommen
    p = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    assert p.bestanden and p.befunde == []
    assert p.zahlen == {
        "faelle_gesamt": 6,
        "ohne_zustand": 0,
        "ohne_zustand_in_schonfrist": 1,
        "in_laeuft": 4,
        "mit_ergebnis": 1,
        "auftrag_im_stream": 1,
        "auftrag_zurueckgestellt": 1,
        "zurueckgestellt_ueberfaellig": 0,
        "in_angelegt_ueber_schonfrist": 0,
        "im_dead_letter": 1,
        "ohne_auftrag_beobachtet": 0,
        "verloren": 0,
    }


async def test_pruefung_2_erkennt_verlorenen_auftrag(ctx):
    fall(ctx, "A-stream")
    await ctx.bus.send_task(auftrag("A-stream"))
    fall(ctx, "V-verloren")
    msg_id = await ctx.bus.send_task(auftrag("V-verloren"))
    assert (await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)).bestanden
    await ctx.redis.xdel("stream:agent:intake-klassifizierer", msg_id)  # der Auftrag geht verloren
    p = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    assert not p.bestanden and p.zahlen["verloren"] == 1 and p.zahlen["auftrag_im_stream"] == 1
    assert len(p.befunde) == 1 and p.befunde[0].startswith("V-verloren: steht seit")
    assert "ohne Ergebnis und ohne Auftrag" in p.befunde[0]


async def test_pruefung_2_auftrag_fuer_anderen_schritt_zaehlt_nicht(ctx):
    fall(ctx, "V", step="2:ueb-parser", agent="ueb-parser")
    await ctx.bus.send_task(auftrag("V", SCHRITT, INTAKE))  # alter Auftrag eines früheren Schritts
    p = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    assert not p.bestanden and p.zahlen["verloren"] == 1


async def test_pruefung_2_zweite_beobachtung_nur_unveraendert_gilt_als_verloren(ctx):
    fall(ctx, "V1")
    fall(ctx, "V2")
    erste = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    assert set(erste.merkmale) == {"V1", "V2"}
    # V2 bewegt sich zwischen den Beobachtungen (neuer Schritt, wieder kurz ohne Auftrag gesehen)
    ctx.store.set_case_state("V2", now_sim=1.0, step_id="1:ds-pii-scanner", agent="ds-pii-scanner")
    zweite = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, frueher=erste.merkmale)
    assert not zweite.bestanden and zweite.zahlen["ohne_auftrag_beobachtet"] == 2
    assert zweite.zahlen["verloren"] == 1 and zweite.befunde[0].startswith("V1:")


async def test_pruefung_2_fall_ohne_zustand_nach_der_schonfrist_ist_verlust(ctx):
    fall(ctx, "O-ohne", status=None)
    innerhalb = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, schonfrist_s=45.0)
    assert innerhalb.bestanden and innerhalb.zahlen["ohne_zustand_in_schonfrist"] == 1
    p = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, schonfrist_s=45.0, now=time.time() + 100)
    assert not p.bestanden and p.zahlen["ohne_zustand"] == 1 and "Fall ohne Zustand" in p.befunde[0]


# -- 3. Kein Ergebnis doppelt ------------------------------------------------------------------
async def _saubere_abrechnung(ctx, case_id: str, zeilen: int = 4, fehler: int = 1) -> None:
    fall(ctx, case_id, status="wartet_auf_freigabe", typ="abrechnung")
    ctx.store.save_step(
        case_id, "8:abr-bericht", "abr-bericht", "ok", {"kennzahlen": {"zeilen": zeilen, "fehler_gesamt": fehler}},
        finished_sim=0.0,
    )  # fmt: skip
    await ctx.redis.sadd("abr:quartale", "2026-Q1")
    await ctx.redis.sadd("abr:quartal-faelle:2026-Q1", case_id)
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "faelle", 1)
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "zeilen", zeilen)
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "fehler_gesamt", fehler)


def _versand(ctx, case_id: str, step: str, nachricht: str) -> None:
    ctx.store.save_step(
        case_id, step, "ueb-versand-kim-mock", "ok", {"versendet": True, "mock": True, "nachricht_id": nachricht},
        finished_sim=0.0,
    )  # fmt: skip


async def test_pruefung_3_besteht_im_sauberen_zustand_und_nennt_die_schluessel(ctx):
    await _saubere_abrechnung(ctx, "ABR-1")
    await _saubere_abrechnung(ctx, "ABR-2", zeilen=7, fehler=0)
    ctx.store.add_human_review("ABR-1", reason="Freigabe laut Playbook", created_sim=0.0)
    fall(ctx, "UEB-1", typ="ueberweisung")
    _versand(ctx, "UEB-1", "8:ueb-versand-kim-mock", "KIM-MOCK-1")
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert p.bestanden and p.befunde == []
    assert p.zahlen["offene_freigaben"] == 1 and p.zahlen["ueberweisungen_mit_versand"] == 1
    assert p.zahlen["quartale"] == 1 and p.zahlen["in_quartalssummen_gezaehlte_faelle"] == 2
    assert p.zahlen["strukturell"] == {
        "schritt_ergebnis_je_fall_und_schritt": True,
        "eine_offene_freigabe_je_fall": True,
        "ein_versand_je_ueberweisung": False,
        "quartalssummen": False,
    }


async def test_pruefung_3_erkennt_zweite_offene_freigabe(ctx):
    fall(ctx, "ABR-1", status="wartet_auf_freigabe")
    assert ctx.store.add_human_review("ABR-1", reason="Freigabe laut Playbook", created_sim=0.0)
    # Mit dem eindeutigen Teilindex nimmt der Speicher die zweite nicht an: strukturell erzwungen.
    assert not ctx.store.add_human_review("ABR-1", reason="Freigabe laut Playbook", created_sim=1.0)
    assert (await pruefe_dubletten(ctx.store, ctx.redis)).bestanden
    # Gebauter Zustand ohne den Schlüssel: Die Prüfung muss die zweite offene Freigabe selbst sehen.
    ctx.store.db.execute("DROP INDEX idx_review_offen")
    assert ctx.store.add_human_review("ABR-1", reason="Freigabe laut Playbook", created_sim=1.0)
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert not p.bestanden and p.zahlen["faelle_mit_mehreren_offenen_freigaben"] == 1
    assert p.befunde == ["ABR-1: 2 offene Freigaben"]
    assert p.zahlen["strukturell"]["eine_offene_freigabe_je_fall"] is False


async def test_pruefung_3_erkennt_doppeltes_schritt_ergebnis_wenn_der_schluessel_fehlt(ctx):
    ctx.store.db.executescript(
        "DROP TABLE steps; CREATE TABLE steps (id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, step TEXT,"
        " agent TEXT, outcome TEXT, result TEXT, note TEXT DEFAULT '', attempts INTEGER DEFAULT 1,"
        " trace_id TEXT DEFAULT '', duration_ms INTEGER DEFAULT 0, finished_sim REAL, finished_real REAL);"
    )
    fall(ctx, "T-1")
    assert ctx.store.save_step("T-1", SCHRITT, INTAKE, "ok", {}, finished_sim=0.0)
    assert ctx.store.save_step("T-1", SCHRITT, INTAKE, "ok", {}, finished_sim=1.0)
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert not p.bestanden and p.zahlen["doppelte_schritt_ergebnisse"] == 1
    assert p.befunde == [f"T-1: Schritt {SCHRITT} hat 2 Ergebnisse"]
    assert p.zahlen["strukturell"]["schritt_ergebnis_je_fall_und_schritt"] is False


async def test_pruefung_3_erkennt_zweiten_versand_derselben_ueberweisung(ctx):
    fall(ctx, "UEB-1", typ="ueberweisung")
    _versand(ctx, "UEB-1", "8:ueb-versand-kim-mock", "KIM-MOCK-1")
    _versand(ctx, "UEB-1", "8:ueb-versand-kim-mock#2", "KIM-MOCK-2")  # Wiederholung mit eigener Kennung
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert not p.bestanden and p.zahlen["ueberweisungen_mit_mehrfachem_versand"] == 1
    assert "UEB-1: 2 Versandergebnisse" in p.befunde[0]


async def test_pruefung_3_erkennt_dieselbe_nachricht_in_zwei_faellen(ctx):
    for case_id in ("UEB-1", "UEB-2"):
        fall(ctx, case_id, typ="ueberweisung")
        _versand(ctx, case_id, "8:ueb-versand-kim-mock", "KIM-MOCK-1")
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert not p.bestanden and p.zahlen["nachricht_kennungen_in_mehreren_faellen"] == 1


async def test_pruefung_3_erkennt_doppelt_gezaehlten_fall_in_der_quartalssumme(ctx):
    await _saubere_abrechnung(ctx, "ABR-1", zeilen=4, fehler=1)
    assert (await pruefe_dubletten(ctx.store, ctx.redis)).bestanden
    # Derselbe Fall ein zweites Mal in die Summen gezählt (die Menge kennt ihn nur einmal).
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "faelle", 1)
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "zeilen", 4)
    await ctx.redis.hincrby("abr:quartal:2026-Q1", "fehler_gesamt", 1)
    p = await pruefe_dubletten(ctx.store, ctx.redis)
    assert not p.bestanden and p.zahlen["quartale_mit_abweichung"] == 1
    assert "Quartal 2026-Q1: Summen {'faelle': 2, 'zeilen': 8, 'fehler_gesamt': 2}" in p.befunde[0]


# -- 4. Jeder Fall läuft im Playbook weiter ------------------------------------------------------
# Die meisten Tests prüfen eine Regel mit einem einzigen neuen Fall; die Mindestzahl hat eigene Tests.
EINER = {"mindest_neu_beendet": 1, "beobachtung_ab_s": 0.0, "je_typ": False}
SOFORT = {"beobachtung_ab_s": 0.0}  # Mindestbeobachtung nach dem Störungsende hat eigene Tests


async def _nach_den_stoerungen(ctx) -> tuple[dict, float]:
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    fall(ctx, "NEU-fertig", status="abgeschlossen")  # nach den Störungen angelegt und regulär beendet
    return vorher, t_ende


def _alt(ctx, case_id: str, sekunden: float) -> None:
    """Zustand des Falls seit `sekunden` echten Sekunden unverändert."""
    ctx.store.db.execute(
        "UPDATE case_state SET updated_real=? WHERE case_id=?", (time.time() - sekunden, case_id)
    )


async def test_pruefung_4_besteht_wenn_alles_sich_bewegt_oder_auf_simulierte_zeit_wartet(ctx):
    fall(ctx, "A-bewegt")
    fall(ctx, "B-wartet", step="9:ueb-befund-ruecklauf", agent="ueb-befund-ruecklauf")
    await ctx.bus.schedule(auftrag("B-wartet", "9:ueb-befund-ruecklauf", "ueb-befund-ruecklauf"), 1e12)
    fall(ctx, "C-freigabe", status="wartet_auf_freigabe")
    fall(ctx, "D-angelegt", status="angelegt")
    fall(ctx, "E-ohne", status=None)
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    ctx.store.set_case_state("A-bewegt", now_sim=1.0, step_id="1:ds-pii-scanner", agent="ds-pii-scanner")
    ctx.store.set_case_state("D-angelegt", now_sim=1.0, status="laeuft")
    ctx.store.set_case_state(
        "E-ohne", now_sim=1.0, playbook="termin_standard", status="laeuft", step_id=SCHRITT
    )
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert p.bestanden and p.befunde == []
    assert p.zahlen.pop("beobachtet_seit_ende_s") < 5
    assert p.zahlen == {
        "faelle_vor_ende_der_stoerungen": 5,
        "davon_bei_ende_offen": 4,
        "seitdem_bewegt": 3,
        "wartet_auf_simulierte_zeit": 1,
        "zurueckgestellt_ueberfaellig": 0,
        "neue_faelle_nach_den_stoerungen": 1,
        "davon_offen": 0,
        "davon_regulaer_beendet": 1,
        "stehend_beobachtet": 0,
        "stehend": 0,
        "davon_neue_faelle": 0,
        "mindestens_regulaer_beendet": 1,
        "stillstand_ab_s": 60.0,
        "in_warteschlange_eines_taetigen_agenten": 0,
        "warteschlange_hoechstens_s": 300.0,
        "in_arbeit_zugestellt": 0,
        "zustellung_haengt": 0,
        "beobachtung_mindestens_s": 0.0,
        "neue_faelle_je_typ": {"termin": 1},
        "davon_beendet_oder_wartend_je_typ": {"termin": 1},
        "typen_ohne_neuen_fall": [],
    }


async def test_pruefung_4_erkennt_stehenden_fall(ctx):
    fall(ctx, "S-steht")
    await ctx.bus.send_task(auftrag("S-steht"))  # Auftrag liegt bereit, aber niemand bearbeitet ihn
    fall(ctx, "A-bewegt")
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    ctx.store.set_case_state("A-bewegt", now_sim=1.0, step_id="1:ds-pii-scanner", agent="ds-pii-scanner")
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert not p.bestanden and p.zahlen["stehend"] == 1 and p.zahlen["seitdem_bewegt"] == 1
    assert len(p.befunde) == 1
    assert p.befunde[0].startswith(
        f"S-steht: ohne Fortschritt in laeuft auf Schritt {SCHRITT} (Agent {INTAKE})"
    )


async def test_pruefung_4_erkennt_unveraendert_angelegt_und_fall_ohne_zustand(ctx):
    fall(ctx, "G-angelegt", status="angelegt")
    fall(ctx, "O-ohne", status=None)
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert not p.bestanden and p.zahlen["stehend"] == 2
    assert p.befunde[0].startswith("G-angelegt: steht in angelegt seit")
    assert p.befunde[1] == "O-ohne: hat nach der Beruhigungszeit keinen Zustand"


async def test_pruefung_4_fall_ohne_zustand_der_danach_in_angelegt_bleibt(ctx):
    """B47-5: am Ende der Störungen ohne Zustand, danach in angelegt – das ist kein Fortschritt."""
    fall(ctx, "O-dann-angelegt", status=None)
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    ctx.store.set_case_state(
        "O-dann-angelegt", now_sim=1.0, playbook="termin_standard", status="angelegt", step_id=""
    )
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert not p.bestanden and p.zahlen["stehend"] == 1
    assert p.befunde[0].startswith("O-dann-angelegt: steht in angelegt")


async def test_pruefung_4_ueberfaelliger_zurueckgestellter_auftrag_ist_kein_warten(ctx):
    """B47-4: Fälligkeit vor der simulierten Uhr minus Toleranz → kein erklärtes Warten."""
    schritt = "9:ueb-befund-ruecklauf"
    fall(ctx, "U-ueberfaellig", step=schritt, agent="ueb-befund-ruecklauf")
    fall(ctx, "W-wartet", step=schritt, agent="ueb-befund-ruecklauf")
    jetzt = 1_000_000.0
    await ctx.bus.schedule(auftrag("U-ueberfaellig", schritt, "ueb-befund-ruecklauf"), jetzt - 2 * 86400)
    await ctx.bus.schedule(auftrag("W-wartet", schritt, "ueb-befund-ruecklauf"), jetzt - 10)  # knapp fällig
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    kw = {"now_sim": jetzt, "ueberfaellig_ab_s": 86400.0}
    p4 = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER, **kw)
    assert not p4.bestanden and p4.zahlen["wartet_auf_simulierte_zeit"] == 1
    assert p4.zahlen["zurueckgestellt_ueberfaellig"] == 1 and "überfällig" in p4.befunde[0]
    p2 = await pruefe_verlust(ctx.store, ctx.redis, ctx.registry, **kw)
    assert not p2.bestanden and p2.zahlen["auftrag_zurueckgestellt"] == 1
    assert p2.zahlen["zurueckgestellt_ueberfaellig"] == 1 and p2.befunde[0].startswith("U-ueberfaellig")


async def test_pruefung_4_neuer_fall_ohne_fortschritt_steht(ctx):
    """B47-6: Auch nach den Störungen angelegte Fälle müssen sich bewegen."""
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time() - 120
    for i in range(3):
        fall(ctx, f"N-fertig-{i}", status="abgeschlossen")
    fall(ctx, "N-steht")
    await ctx.bus.send_task(auftrag("N-steht"))
    fall(ctx, "N-frisch")  # eben erst auf diesen Schritt gekommen
    await ctx.bus.send_task(auftrag("N-frisch"))
    _alt(ctx, "N-steht", 90)
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende)
    assert not p.bestanden and p.zahlen["stehend"] == 1 and p.zahlen["davon_neue_faelle"] == 1
    assert (
        p.befunde[0].startswith("N-steht: ohne Fortschritt") and "nach den Störungen angelegt" in p.befunde[0]
    )
    assert p.zahlen["davon_offen"] == 2 and p.zahlen["davon_regulaer_beendet"] == 3
    _alt(ctx, "N-steht", 1)  # bewegt
    assert (await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende)).bestanden


async def test_pruefung_4_anstehen_bei_taetigem_agenten_ist_warteschlange_mit_obergrenze(ctx):
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time() - 120
    fall(ctx, "N-fertig", status="abgeschlossen")
    fall(ctx, "Q-wartet")
    await ctx.bus.send_task(auftrag("Q-wartet"))
    _alt(ctx, "Q-wartet", 90)
    kw = {**EINER, "stillstand_s": 60.0, "warteschlange_max_s": 300.0}
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["stehend"] == 1  # Agent ohne Lebenszeichen und ohne Ergebnis
    hb = {"ts": time.time(), "agent": INTAKE, "status": "gedrosselt"}
    await ctx.redis.set(hb_key(INTAKE), json.dumps(hb))
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert p.bestanden and p.zahlen["in_warteschlange_eines_taetigen_agenten"] == 1
    _alt(ctx, "Q-wartet", 400)  # länger als die Obergrenze: steht trotz tätigem Agenten
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.befunde[0].startswith("Q-wartet: ohne Fortschritt")
    await ctx.redis.set(hb_key(INTAKE), json.dumps({**hb, "status": "bereit"}))  # bereit, aber holt nichts ab
    _alt(ctx, "Q-wartet", 90)
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["stehend"] == 1


async def test_pruefung_4_besteht_erst_nach_der_mindestbeobachtung(ctx):
    """B47-10: Vor Ablauf der Stillstandsgrenze nach dem Störungsende kann kein neuer Fall als stehend gelten."""
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time() - 10
    for i in range(3):
        fall(ctx, f"N-{i}", status="abgeschlossen")
    kw = {"stillstand_s": 60.0}
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["beobachtung_mindestens_s"] == 60.0
    assert p.befunde[0].startswith("Seit dem Ende der Störungen erst 10 s beobachtet (mindestens 60 s")
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende - 55, **kw)
    assert p.bestanden and p.zahlen["beobachtet_seit_ende_s"] >= 60
    # Nach einer Einspeisepause zählt deren Ende.
    p = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende - 55, pause_ende=time.time() - 5, **kw
    )
    assert any(b.startswith("Seit dem Ende der Einspeisepause erst 5 s") for b in p.befunde)


async def test_pruefung_4_je_falltyp_ein_beendeter_oder_wartender_neuer_fall(ctx):
    fall(ctx, "ALT-arztbrief", status="abgeschlossen", typ="arztbrief")  # vor dem Ende: Typ ohne neuen Fall
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    for i in range(3):
        fall(ctx, f"T-{i}", status="abgeschlossen")
    fall(ctx, "U-offen", typ="ueberweisung")
    await ctx.bus.send_task(auftrag("U-offen"))
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **SOFORT)
    assert not p.bestanden and p.zahlen["neue_faelle_je_typ"] == {"termin": 3, "ueberweisung": 1}
    assert p.zahlen["davon_beendet_oder_wartend_je_typ"] == {"termin": 3, "ueberweisung": 0}
    assert p.zahlen["typen_ohne_neuen_fall"] == ["arztbrief"]
    assert p.befunde == ["Falltyp ueberweisung: 1 neue Fälle, keiner regulär beendet oder erklärt wartend"]
    # Wartet die Überweisung auf den Befundrücklauf (simulierte Tage), zählt das für ihren Typ.
    schritt = "9:ueb-befund-ruecklauf"
    fall(ctx, "U-wartet", step=schritt, agent="ueb-befund-ruecklauf", typ="ueberweisung")
    await ctx.bus.schedule(auftrag("U-wartet", schritt, "ueb-befund-ruecklauf"), 1e12)
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **SOFORT)
    assert p.bestanden and p.zahlen["davon_beendet_oder_wartend_je_typ"]["ueberweisung"] == 1
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, je_typ=False, **SOFORT)
    assert p.bestanden


async def _zugestellt(ctx, case_id: str, verbraucher: str) -> None:
    await ctx.bus.ensure_group(agent_stream(INTAKE), group_name(INTAKE))
    await ctx.bus.send_task(auftrag(case_id))
    await ctx.redis.xreadgroup(group_name(INTAKE), verbraucher, {agent_stream(INTAKE): ">"}, count=1)


async def test_pruefung_4_zugestellter_auftrag_haengt_bei_fremdem_verbraucher(ctx):
    """B47-11: Ein zugestellter, unbestätigter Auftrag ist keine Warteschlange, auch wenn der Agent tätig ist."""
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time() - 120
    fall(ctx, "N-fertig", status="abgeschlossen")
    fall(ctx, "P-tot")
    await _zugestellt(ctx, "P-tot", "verschwunden-0")
    _alt(ctx, "P-tot", 90)
    await ctx.redis.set(hb_key(INTAKE), json.dumps({"ts": time.time(), "status": "arbeitet"}))
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert not p.bestanden and p.zahlen["zustellung_haengt"] == 1
    assert p.zahlen["in_warteschlange_eines_taetigen_agenten"] == 0
    assert "zugestellt an verschwunden-0" in p.befunde[0]


async def test_pruefung_4_zugestellter_auftrag_beim_eigenen_verbraucher(ctx):
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time() - 120
    fall(ctx, "N-fertig", status="abgeschlossen")
    fall(ctx, "P-arbeit")
    await _zugestellt(ctx, "P-arbeit", f"{INTAKE}-0")
    _alt(ctx, "P-arbeit", 90)
    kw = {**EINER, "stillstand_s": 60.0}
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert p.bestanden and p.zahlen["in_arbeit_zugestellt"] == 1  # eben zugestellt: in Arbeit
    kw["stillstand_s"] = 0.0  # Leerlauf seit der Zustellung über der Grenze: hängt
    kw["warteschlange_max_s"] = 300.0
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["zustellung_haengt"] == 1


async def test_pruefung_4_verlangt_mindestens_drei_neue_beendete_faelle(ctx):
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    for i in range(2):
        fall(ctx, f"N-{i}", status="wartet_auf_freigabe")
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **SOFORT)
    assert not p.bestanden and p.zahlen["mindestens_regulaer_beendet"] == 3
    assert p.befunde == ["Nach den Störungen wurden 2 neu angelegte Fälle regulär beendet (mindestens 3)"]
    fall(ctx, "N-2", status="abgeschlossen")
    assert (await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **SOFORT)).bestanden


async def test_pruefung_4_scheitert_wenn_kein_neuer_fall_beendet_wird(ctx):
    fall(ctx, "C-freigabe", status="wartet_auf_freigabe")
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    fall(ctx, "NEU-haengt")  # nach den Störungen angelegt, aber nicht beendet
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert not p.bestanden and p.zahlen["stehend"] == 0
    assert p.zahlen["neue_faelle_nach_den_stoerungen"] == 1 and p.zahlen["davon_regulaer_beendet"] == 0
    assert p.befunde == ["Nach den Störungen wurden 0 neu angelegte Fälle regulär beendet (mindestens 1)"]


async def test_pruefung_4_zweite_beobachtung_zaehlt_nur_wer_in_beiden_steht(ctx):
    fall(ctx, "S1")
    fall(ctx, "S2")
    vorher, t_ende = await _nach_den_stoerungen(ctx)
    erste = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **EINER)
    assert erste.zahlen["stehend"] == 2
    zweite = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende, frueher={"S1"}, **EINER
    )
    assert not zweite.bestanden and zweite.zahlen["stehend_beobachtet"] == 2 and zweite.zahlen["stehend"] == 1


# -- 4 mit Einspeisepause des Orchestrators ----------------------------------------------------
def _neu(ctx, case_id: str, created_real: float, status: str = "abgeschlossen") -> None:
    fall(ctx, case_id, status=status)
    ctx.store.db.execute("UPDATE cases SET created_real=? WHERE case_id=?", (created_real, case_id))


async def test_pruefung_4_bei_pause_zaehlt_nur_ein_fall_nach_ende_der_pause(ctx):
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    pause_ende = t_ende + 30.0
    kw = {"pause_ende": pause_ende, "now": pause_ende + 5, **EINER}  # beobachtet nach dem Ende der Pause
    _neu(ctx, "VOR-PAUSE", t_ende + 1.0)  # zwischen Störungsende und Pausenende angelegt und beendet
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["davon_regulaer_beendet"] == 1
    assert p.zahlen["neue_faelle_nach_ende_der_pause"] == 0
    assert p.befunde == [
        "Nach dem Ende der Einspeisepause des Orchestrators wurden 0 neu angelegte Fälle regulär beendet "
        "(mindestens 1)"
    ]
    _neu(ctx, "NACH-PAUSE-OFFEN", pause_ende + 1.0, status="laeuft")  # nach der Pause, aber nicht fertig
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert not p.bestanden and p.zahlen["neue_faelle_nach_ende_der_pause"] == 1
    assert p.zahlen["davon_regulaer_beendet_nach_ende_der_pause"] == 0
    _neu(ctx, "NACH-PAUSE-FERTIG", pause_ende + 2.0)
    p = await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, t_ende, **kw)
    assert p.bestanden and p.befunde == []
    assert p.zahlen["davon_regulaer_beendet_nach_ende_der_pause"] == 1
    assert p.zahlen["einspeisepause_bis"] == round(pause_ende, 1)


async def test_pruefung_4_pause_vor_dem_ende_der_stoerungen_aendert_nichts(ctx):
    vorher = zustandsmarken(ctx.store)
    t_ende = time.time()
    _neu(ctx, "NEU", t_ende + 1.0)
    p = await pruefe_fortschritt(
        ctx.store, ctx.redis, ctx.registry, vorher, t_ende, pause_ende=t_ende - 5, **EINER
    )
    assert p.bestanden and "einspeisepause_bis" not in p.zahlen


async def test_einspeisepause_bis_liest_wie_der_kern(ctx):
    now = time.time()
    assert await einspeisepause_bis(ctx.redis, now) is None
    await ctx.redis.set(INTAKE_PAUSE_KEY, now + 60)
    assert await einspeisepause_bis(ctx.redis, now) == now + 60
    await ctx.redis.set(INTAKE_PAUSE_KEY, now - 1)  # abgelaufen
    assert await einspeisepause_bis(ctx.redis, now) is None
    await ctx.redis.set(INTAKE_PAUSE_KEY, now + INTAKE_PAUSE_MAX_S + 10)  # wirkt laut Kern nicht
    assert await einspeisepause_bis(ctx.redis, now) is None
    await ctx.redis.set(INTAKE_PAUSE_KEY, "kaputt")
    assert await einspeisepause_bis(ctx.redis, now) is None
    assert await ctx.redis.get(INTAKE_PAUSE_KEY) == "kaputt"  # gelesen, nicht verändert


# -- Die Prüfungen lesen nur ---------------------------------------------------------------------
async def test_pruefungen_aendern_weder_speicher_noch_redis(ctx):
    now = time.time()
    await alle_melden(ctx, now)
    fall(ctx, "A-stream")
    await ctx.bus.send_task(auftrag("A-stream"))
    fall(ctx, "V-verloren")
    await _saubere_abrechnung(ctx, "ABR-1")
    vorher = zustandsmarken(ctx.store)

    async def abbild() -> dict:
        out = {}
        for key in sorted([k async for k in ctx.redis.scan_iter("*")]):
            art = await ctx.redis.type(key)
            if art == "string":
                out[key] = await ctx.redis.get(key)
            elif art == "stream":
                out[key] = (await ctx.redis.xrange(key), await ctx.redis.xinfo_groups(key))
            elif art == "set":
                out[key] = sorted(await ctx.redis.smembers(key))
            elif art == "hash":
                out[key] = await ctx.redis.hgetall(key)
            else:
                out[key] = await ctx.redis.zrange(key, 0, -1, withscores=True)
        return out

    redis_vorher, aenderungen = await abbild(), ctx.store.db.total_changes
    await pruefe_agenten(ctx.store, ctx.redis, ctx.registry, 8.0)
    await pruefe_verlust(ctx.store, ctx.redis, ctx.registry)
    await pruefe_dubletten(ctx.store, ctx.redis)
    await pruefe_fortschritt(ctx.store, ctx.redis, ctx.registry, vorher, now)
    assert ctx.store.db.total_changes == aenderungen
    assert await abbild() == redis_vorher
