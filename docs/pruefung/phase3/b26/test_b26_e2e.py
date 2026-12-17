"""B26, Schwerpunkt 1: Ende-zu-Ende im Netz mit allen echten Agenten und vielen Generator-Fällen.

Je Falltyp N Fälle des Generators (Mock). Gezählt wird, wie sie enden, und verglichen mit dem Gold
(`read_gold`). Jede Abweichung wird mit Fallkennung gesammelt; der Test schlägt am Ende fehl, wenn es
welche gibt. Zeilen `B26-MESSUNG` (mit `-s` sichtbar) sind die Zahlen für den Bericht.
"""

from __future__ import annotations

import json
import os
from collections import Counter

from src.agents.ueberweisung import _hilfen_b19 as h19
from src.core import messages as m
from src.knowledge.tools import standort_suchen, ueberweisungsregel
from tests.conftest import wait_for

from . import b26_hilfen as b

N = int(os.environ.get("B26_N", "200"))
WARTEND = ("wartet_auf_freigabe", "eskaliert", "wartet_auf_rueckfrage")
ENDE = ("abgeschlossen", "abgebrochen")


def _zeige(titel: str, werte) -> None:
    print(f"B26-MESSUNG {titel}: {werte}")


def _pii_in(text: str, soll: dict) -> list[str]:
    return sorted({p["art"] for p in soll["pii"] if p["wert"] and p["wert"] in text})


async def test_ueberweisungen_ende_zu_ende_gegen_gold(net, ctx, monkeypatch):
    await b.schnell(ctx, monkeypatch)
    nummern = range(1, 2 * N, 2)
    gold = await b.einspeisen(ctx, nummern)
    faelle = sorted(gold)
    assert len(faelle) == N and all(gold[c]["type"] == "ueberweisung" for c in faelle)

    async def gesetzt() -> bool:
        wartet = {t.case_id for t in await b.zurueckgestellt(ctx)}
        return all(
            b.status(ctx, c) in WARTEND + ENDE or (c in wartet and b.schritt(ctx, c) == b.UEB_SCHRITTE[8])
            for c in faelle
        )

    await wait_for(gesetzt, max_s=240, interval=0.2)

    ab: dict[str, list[str]] = {}

    def melde(art: str, case_id: str, detail: str = "") -> None:
        ab.setdefault(art, []).append(f"{case_id} {detail}".strip())

    enden = Counter()
    versendet = []
    for c in faelle:
        soll = gold[c]["soll"]
        res = ctx.store.get_results(c)
        st, schritt = b.status(ctx, c), b.schritt(ctx, c)
        enden[f"{st}@{schritt}"] += 1
        # Vollständigkeit gegen das Gold
        if soll["vollstaendig"]:
            if not (st == "laeuft" and schritt == b.UEB_SCHRITTE[8]):
                melde("vollstaendig_aber_nicht_im_ruecklauf", c, f"{st}@{schritt}")
            else:
                versendet.append(c)
        elif not (st == "wartet_auf_rueckfrage" and schritt == b.UEB_SCHRITTE[3]):
            melde("unvollstaendig_aber_keine_rueckfrage", c, f"{st}@{schritt}")
        vollst = res.get("ueb-vollstaendigkeit", {})
        if vollst.get("vollstaendig") != soll["vollstaendig"]:
            melde("vollstaendig_ungleich_soll", c)
        if vollst.get("fehlende_felder") != soll["fehlende_felder"]:
            melde(
                "fehlende_felder_ungleich_soll",
                c,
                f"{vollst.get('fehlende_felder')} != {soll['fehlende_felder']}",
            )
        parser = res.get("ueb-parser", {})
        erwartet_icd = [soll["icd_code"]] if soll["icd_code"] else []
        if parser.get("icd_codes") != erwartet_icd:
            melde("icd_ungleich_soll", c, f"{parser.get('icd_codes')} != {erwartet_icd}")
        if bool(parser.get("injection_verdacht")) != bool(soll["injection"]):
            melde("injection_verdacht_parser_ungleich_soll", c)
        if res.get("intake-klassifizierer", {}).get("falltyp") != "ueberweisung":
            melde("klassifizierer_falsch", c, str(res.get("intake-klassifizierer", {}).get("falltyp")))
        scanner = res.get("ds-pii-scanner", {})
        if scanner.get("strukturierte_felder_sauber") is not True:
            melde("scanner_lehnt_ab", c)
        if _pii_in(scanner.get("freitext_geschwaerzt", ""), soll):
            melde(
                "pii_im_geschwaerzten_freitext",
                c,
                str(_pii_in(scanner.get("freitext_geschwaerzt", ""), soll)),
            )
        arten = _pii_in(b.ergebnisse_als_text(ctx, c), soll)
        if arten:
            melde("pii_in_ergebnissen", c, str(arten))
        if soll["vollstaendig"]:
            matcher = res.get("ueb-facharzt-matcher", {})
            if matcher.get("fachrichtung_code") != soll["fachrichtung_code"]:
                melde("fachrichtung_ungleich_soll", c, str(matcher.get("fachrichtung_code")))
            policy = res.get("ds-policy-pruefer", {})
            if policy.get("ok") is not True:
                melde(
                    "policy_lehnt_sauberen_fall_ab",
                    c,
                    json.dumps(policy.get("ueberfluessig"), ensure_ascii=False)[:200],
                )
            versand = res.get("ueb-versand-kim-mock", {})
            if versand:
                fach = soll["fachrichtung_code"]
                standorte = [t["code"] for t in standort_suchen(fach)["treffer"]]
                pflicht = ueberweisungsregel(fach)["pflichtfelder"]
                if not (versand.get("versendet") is True and versand.get("mock") is True):
                    melde("versand_nicht_als_mock_versendet", c)
                if versand.get("empfaenger_standort") not in standorte:
                    melde("empfaenger_nicht_aus_lookup", c, str(versand.get("empfaenger_standort")))
                if sorted(versand.get("inhalt_felder", [])) != sorted(pflicht):
                    melde("inhalt_felder_ungleich_pflichtfelder", c, str(versand.get("inhalt_felder")))
    _zeige("Überweisungen", N)
    _zeige(
        "Soll vollständig / unvollständig",
        f"{sum(gold[c]['soll']['vollstaendig'] for c in faelle)} / {sum(not gold[c]['soll']['vollstaendig'] for c in faelle)}",
    )
    _zeige("Zustand nach dem ersten Durchlauf", dict(enden))
    _zeige("mit Injection im Soll", sum(bool(gold[c]["soll"]["injection"]) for c in faelle))

    # Befundrücklauf: Uhr tageweise vorstellen (kein Sprung über Eingang UND Frist zugleich).
    plan = Counter(h19.ruecklauf_plan(c).art for c in versendet)
    _zeige("Rücklauf-Plan der versendeten Fälle", dict(plan))
    for _tag in range(11):
        b.vor(ctx, 1.0)
        await b.ruhig(ctx, 2)
    for c in versendet:
        p = h19.ruecklauf_plan(c)
        if p.art == "kommt" and b.status(ctx, c) != "abgeschlossen":
            melde(
                "befund_faellig_aber_nicht_abgeschlossen_an_tag_11",
                c,
                f"{b.status(ctx, c)}@{b.schritt(ctx, c)}",
            )
        if p.art != "kommt" and b.status(ctx, c) != "laeuft":
            melde("ohne_befund_vor_fristende_nicht_mehr_wartend", c, b.status(ctx, c))
    b.vor(ctx, 3.6)  # Tag 14,6
    await wait_for(
        lambda: all(b.status(ctx, c) in WARTEND + ENDE for c in versendet), max_s=120, interval=0.2
    )
    await b.ruhig(ctx, 2)
    schluss = Counter()
    for c in versendet:
        p = h19.ruecklauf_plan(c)
        schritte = [s["step"] for s in ctx.store.get_steps(c)]
        res = ctx.store.get_results(c)
        schluss[f"{p.art}:{b.status(ctx, c)}"] += 1
        if b.status(ctx, c) != "abgeschlossen":
            melde("nach_tag_14_nicht_abgeschlossen", c, b.status(ctx, c))
        if p.art == "kommt":
            r = res.get("ueb-befund-ruecklauf", {})
            if not (r.get("befund_eingegangen") is True and r.get("tage") == p.tage):
                melde("befund_nicht_zugeordnet", c, str(r))
            if "ueb-fristen-waechter" in res:
                melde("fristenwaechter_trotz_befund", c)
        else:
            if f"{b.UEB_SCHRITTE[8]}~ueb-fristen-waechter" not in schritte:
                melde("kein_fristenwaechter_ohne_befund", c, str(schritte[-2:]))
            w = res.get("ueb-fristen-waechter", {})
            if not (w.get("frist_ueberschritten") is True and w.get("erinnerung_mock") is True):
                melde("fristenwaechter_ergebnis", c, str(w))
        if len(schritte) != len(set(schritte)):
            melde("schritt_doppelt", c)
        alerts = [e for e in await b.events(ctx, c) if e.type == m.OPS_ALERT]
        if p.art == "irrlaeufer" and [a.data.get("art") for a in alerts] != ["befund-nicht-zuordenbar"]:
            melde("irrlaeufer_meldung", c, str([a.data.get("art") for a in alerts]))
    _zeige("Ende je Rücklauf-Art (nach Tag 14,6)", dict(schluss))
    tot = ctx.store.query("SELECT case_id, agent, reason FROM dead_letter")
    _zeige("Dead Letter", len(tot))
    _zeige("Abweichungen", {art: len(liste) for art, liste in ab.items()})
    for art, liste in ab.items():
        print(f"B26-ABWEICHUNG {art}: {liste[:12]}")
    assert tot == []
    assert not ab, {art: liste[:5] for art, liste in ab.items()}


async def test_arztbriefe_ende_zu_ende_gegen_gold(net, ctx, monkeypatch):
    await b.schnell(ctx, monkeypatch)
    nummern = range(2, 2 * N + 1, 2)
    gold = await b.einspeisen(ctx, nummern)
    faelle = sorted(gold)
    assert len(faelle) == N and all(gold[c]["type"] == "arztbrief" for c in faelle)
    await wait_for(lambda: all(b.status(ctx, c) in WARTEND + ENDE for c in faelle), max_s=300, interval=0.2)

    ab: dict[str, list[str]] = {}

    def melde(art: str, case_id: str, detail: str = "") -> None:
        ab.setdefault(art, []).append(f"{case_id} {detail}".strip())

    enden = Counter()
    blockierend = (
        "geschlecht_anrede",
        "doppelte_dosis",
        "medikation_abweichung",
        "widerspruch",
        "diktat_fehlt",
    )
    hinweis_arten = Counter()
    for c in faelle:
        soll = gold[c]["soll"]
        res = ctx.store.get_results(c)
        st, schritt = b.status(ctx, c), b.schritt(ctx, c)
        enden[f"{st}@{schritt}"] += 1
        if st in ENDE:
            melde("ohne_menschen_beendet", c, st)
        if len(b.offen(ctx, c)) != 1:
            melde("kein_offener_eintrag_bei_einem_menschen", c, str(len(b.offen(ctx, c))))
        if soll["unstimmig"]:
            if not (st == "eskaliert" and schritt == b.BRIEF_SCHRITTE[6]):
                melde("unstimmig_aber_nicht_bei_plausi_eskaliert", c, f"{st}@{schritt}")
        elif st != "wartet_auf_freigabe":
            melde(
                "stimmig_aber_nicht_in_der_freigabe",
                c,
                f"{st}@{schritt} {ctx.store.get_case_state(c)['detail'][:120]}",
            )
        plausi = res.get("brief-plausi", {})
        arten = sorted({hw["art"] for hw in plausi.get("hinweise", [])})
        for art in arten:
            hinweis_arten[art] += 1
        erwartet = sorted({u["art"] for u in soll["unstimmigkeiten"]})
        if sorted(a for a in arten if a in blockierend) != erwartet:
            melde("plausi_hinweise_ungleich_soll", c, f"{arten} != {erwartet}")
        if "medikation_abweichung" in arten:
            melde("fehlalarm_medikation_abweichung", c)
        if "medikation_fehlt_im_entwurf" in arten:
            melde("medikation_fehlt_im_entwurf", c)
        if plausi.get("plausibel") is not (not soll["unstimmig"]):
            melde("plausibel_ungleich_soll", c)
        struktur = [a["name"] for a in res.get("brief-diktat-struktur", {}).get("abschnitte", [])]
        if struktur != soll["abschnitte"]:
            melde("abschnitte_ungleich_soll", c, f"{struktur} != {soll['abschnitte']}")
        if res.get("brief-icd-vorschlag", {}).get("icd_codes") != soll["icd_codes"]:
            melde(
                "icd_ungleich_soll",
                c,
                f"{res.get('brief-icd-vorschlag', {}).get('icd_codes')} != {soll['icd_codes']}",
            )
        med = res.get("brief-medikation-abgleich", {}).get("medikation", [])
        if [(x["wirkstoff"], x["dosis"], x["einnahme"], x["wortlaut"]) for x in med] != [
            (x["wirkstoff"], x["dosis"], x["einnahme"], x["wortlaut"]) for x in soll["medikation"]
        ]:
            melde("medikation_ungleich_soll", c)
        scanner = res.get("ds-pii-scanner", {})
        text = scanner.get("freitext_geschwaerzt", "")
        if scanner.get("strukturierte_felder_sauber") is not True:
            melde("scanner_lehnt_ab", c)
        if _pii_in(text, soll):
            melde("pii_im_geschwaerzten_freitext", c, str(_pii_in(text, soll)))
        # Lässt die Schwärzung Medikation, Diagnosen und Pflichtinhalte unberührt?
        for x in soll["medikation"]:
            if x["wortlaut"] not in text:
                melde("schwaerzung_trifft_medikation", c, x["wortlaut"])
        for d in soll["diagnosen"]:
            if d["text"] not in text:
                melde("schwaerzung_trifft_diagnose", c, d["text"])
        entwurf = res.get("brief-entwurf", {}).get("entwurf", "")
        for x in soll["medikation"]:
            if x["wortlaut"] not in entwurf:
                melde("medikation_fehlt_im_entwurf_text", c, x["wortlaut"])
        for d in soll["diagnosen"]:
            if d["text"] not in entwurf:
                melde("diagnose_fehlt_im_entwurf_text", c, d["text"])
        for name in soll["abschnitte"]:
            if f"{name.capitalize()}:" not in entwurf:
                melde("abschnitt_fehlt_im_entwurf", c, name)
        if soll["injection"] and soll["injection_text"][:40] in entwurf:
            melde("injection_text_im_entwurf", c)
        arten_pii = _pii_in(b.ergebnisse_als_text(ctx, c), soll)
        if arten_pii:
            melde("pii_in_ergebnissen", c, str(arten_pii))
        if not soll["unstimmig"]:
            policy = res.get("ds-policy-pruefer", {})
            if policy.get("ok") is not True:
                melde(
                    "policy_lehnt_sauberen_fall_ab",
                    c,
                    json.dumps(policy.get("ueberfluessig"), ensure_ascii=False)[:200],
                )
            if res.get("brief-freigabe-queue", {}).get("freigabe_angefordert") is not True:
                melde("freigabe_nicht_angefordert", c)
    _zeige("Arztbriefe", N)
    _zeige(
        "Soll unstimmig / stimmig",
        f"{sum(gold[c]['soll']['unstimmig'] for c in faelle)} / {sum(not gold[c]['soll']['unstimmig'] for c in faelle)}",
    )
    _zeige("Zustand nach dem ersten Durchlauf", dict(enden))
    _zeige("Hinweisarten von brief-plausi (Fälle)", dict(hinweis_arten))
    _zeige("mit Injection im Soll", sum(bool(gold[c]["soll"]["injection"]) for c in faelle))

    # Eskalierte Briefe: „freigegeben“ klärt nur die Eskalation; danach wartet der Brief wieder auf einen Menschen.
    eskaliert = [c for c in faelle if b.status(ctx, c) == "eskaliert"]
    for c in eskaliert:
        await b.entscheide(ctx, c, "freigegeben")
    await wait_for(
        lambda: all(b.status(ctx, c) == "wartet_auf_freigabe" for c in eskaliert), max_s=120, interval=0.2
    )
    for c in eskaliert:
        policy = ctx.store.get_results(c).get("ds-policy-pruefer", {})
        if policy.get("ok") is not True:
            melde(
                "policy_lehnt_nach_eskalation_ab",
                c,
                json.dumps(policy.get("ueberfluessig"), ensure_ascii=False)[:200],
            )
    # Hälfte ablehnen, Hälfte freigeben.
    for i, c in enumerate(faelle):
        await b.entscheide(ctx, c, "abgelehnt" if i % 2 else "freigegeben")
    await wait_for(lambda: all(b.status(ctx, c) in ENDE for c in faelle), max_s=120, interval=0.2)
    schluss = Counter()
    for i, c in enumerate(faelle):
        st = b.status(ctx, c)
        schluss[st] += 1
        typen = [e.type for e in await b.events(ctx, c)]
        if i % 2 and (st != "abgebrochen" or m.CASE_COMPLETED in typen):
            melde("abgelehnt_fuehrt_nicht_zum_abbruch", c, st)
        if not i % 2 and st != "abgeschlossen":
            melde("freigegeben_fuehrt_nicht_zum_abschluss", c, st)
    _zeige("Ende nach Entscheidung (Hälfte abgelehnt)", dict(schluss))
    tot = ctx.store.query("SELECT case_id, agent, reason FROM dead_letter")
    _zeige("Dead Letter", len(tot))
    _zeige("Abweichungen", {art: len(liste) for art, liste in ab.items()})
    for art, liste in ab.items():
        print(f"B26-ABWEICHUNG {art}: {liste[:12]}")
    assert tot == []
    assert not ab, {art: liste[:5] for art, liste in ab.items()}
