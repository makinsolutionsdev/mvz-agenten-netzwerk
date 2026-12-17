"""Zusage 3: Die Kritiker-Messung kann scheitern, und die Verfälschungen stellen den behaupteten Fehler dar.

- Ein blinder Test-Kritiker (findet nie etwas) bekommt 0 % Befundquote, ein misstrauischer (lehnt alles
  ab) 100 % Fehlalarm – für alle sechs Kritiker-Namen, über denselben Weg wie `make eval` (`messe`).
- Für die Verfälschungen außer den zwei korrigierten wird unabhängig über die Lookup-Tools der
  Wissensbasis und das Soll geprüft, ob die Änderung den Fehler ihrer Befundart wirklich enthält.
"""

from __future__ import annotations

import copy
import json
import re

from src.agents.kritiker._basis import Befund, ergebnis
from src.core.agent import Agent
from src.eval import kennzahlen as k
from src.eval.kritiker_messung import messe
from src.eval.netz import baue_pruefkontext
from src.eval.verfaelschung import KATALOG, KRITIKER
from src.knowledge.tools import (
    alter_geschlecht_pruefen,
    fachrichtung_suchen,
    icd_lookup,
    icd_suchen,
    standort_suchen,
)


class Blind(Agent):
    """Prüft angeblich, findet aber nie etwas."""

    async def handle(self, task):
        return ergebnis([], ["alles"])


class Misstrauisch(Agent):
    """Lehnt jedes Ergebnis ab, mit einem Befund, dessen Art in keinem Katalog steht."""

    async def handle(self, task):
        befund = Befund(art="b47_immer", schritt="x", feld="y", detail="Lehnt immer ab.", beleg="---")
        return ergebnis([befund], ["alles"])


class Absturz(Agent):
    async def handle(self, task):
        raise RuntimeError("Kritiker kaputt")


async def _messe(tmp_path, b47_eval, cls):
    lauf = b47_eval["laeufe"][0]
    ctx = await baue_pruefkontext(str(tmp_path), "mock")
    try:
        return await messe(ctx, lauf["akten"], lauf["playbooks"], klassen={n: cls for n in KRITIKER})
    finally:
        ctx.store.close()
        await ctx.redis.aclose()


async def test_blinder_kritiker_bekommt_null_prozent(tmp_path, b47_eval):
    w = k.kritiker_befundquote(await _messe(tmp_path, b47_eval, Blind))
    assert set(w) == set(KRITIKER)
    for name, z in w.items():
        assert z["befundquote"]["nenner"] > 0, name
        assert z["befundquote"]["zaehler"] == 0 and z["befundquote"]["wert"] == 0.0, name
        assert z["fehlalarmquote"]["wert"] == 0.0, name
        assert k.quote_text(z["befundquote"]).endswith("= 0,0 %"), name
    print(
        "B47-HAND blind:",
        json.dumps({n: [z["befundquote"]["zaehler"], z["befundquote"]["nenner"]] for n, z in w.items()}),
    )


async def test_misstrauischer_kritiker_hat_volle_fehlalarmquote(tmp_path, b47_eval):
    w = k.kritiker_befundquote(await _messe(tmp_path, b47_eval, Misstrauisch))
    for name, z in w.items():
        assert z["fehlalarmquote"]["wert"] == 1.0, name
        assert (
            z["fehlalarmquote_soll_konform"]["zaehler"] == z["fehlalarmquote_soll_konform"]["nenner"] > 0
        ), name
        assert z["befundquote"]["wert"] == 1.0, name
        # Er lehnt ab, aber nie mit der zugeordneten Art: Das trennt die Spalte „mit erwarteter Art“.
        assert z["mit_erwarteter_art"]["zaehler"] == 0, name
    print(
        "B47-HAND misstrauisch:",
        json.dumps(
            {n: [z["fehlalarmquote"]["zaehler"], z["fehlalarmquote"]["nenner"]] for n, z in w.items()}
        ),
    )


async def test_abstuerzender_kritiker_zaehlt_als_fehler_nicht_als_ablehnung(tmp_path, b47_eval):
    proben = await _messe(tmp_path, b47_eval, Absturz)
    w = k.kritiker_befundquote(proben)
    for name, z in w.items():
        assert z["befundquote"]["zaehler"] == 0 and z["kritiker_fehler"] == z["proben_vorbereitet"] > 0, name


# -- Verfälschungen sachlich ------------------------------------------------------------------
def _diktat(akte):
    return "\n".join(
        t
        for t in (
            akte["payload"].get("freitext"),
            (akte["results"].get("ds-pii-scanner") or {}).get("freitext_geschwaerzt"),
        )
        if isinstance(t, str)
    )


def _anwenden(v, akte):
    payload = copy.deepcopy(akte["payload"])
    results = copy.deepcopy(akte["results"])
    return payload, v.fn(payload, results)


def _pruefe(name, akte, payload, neu):
    """True, wenn die verfälschte Fassung den Fehler ihrer Befundart unabhängig nachprüfbar enthält."""
    soll = akte["soll"] or {}
    alt = akte["results"]
    text = akte["payload"].get("freitext") or ""
    if name == "eingang_fachrichtung_ohne_beleg":
        code = neu["intake-router-fachrichtung"]["fachrichtung_code"]
        info = fachrichtung_suchen(code)
        return (
            info.get("gefunden") is True
            and code != soll["fachrichtung_code"]
            and info["name"].lower() not in text.lower()
        )
    if name == "eingang_standort":
        return neu["intake-router-standort"]["standort_code"] != soll["standort_code"]
    if name == "eingang_dringlichkeit":
        return (
            soll.get("dringlichkeit") == "routine"
            and neu["intake-router-fachrichtung"]["dringlichkeit"] == "dringend"
        )
    if name == "eingang_falltyp":
        return neu["intake-klassifizierer"]["falltyp"] != soll["falltyp"]
    if name == "ueb_icd_passt_nicht":
        codes = neu["ueb-parser"]["icd_codes"]
        diagnose = str(akte["payload"].get("diagnose") or text)
        treffer = {t["code"] for t in icd_suchen(diagnose).get("treffer", [])}
        return all(
            icd_lookup(c).get("gefunden") is True and c not in treffer and c != soll.get("icd_code")
            for c in codes
        )
    if name == "ueb_icd_unbekannt":
        return all(icd_lookup(c).get("gefunden") is False for c in neu["ueb-parser"]["icd_codes"])
    if name == "ueb_fachrichtung":
        return neu["ueb-facharzt-matcher"]["fachrichtung_code"] != soll["fachrichtung_code"]
    if name == "ueb_standort":
        m = neu["ueb-facharzt-matcher"]
        bietet = {t["code"] for t in standort_suchen(m["fachrichtung_code"]).get("treffer", [])}
        # Regel des Matchers (laut seinen Belegen): kleinster Standort-Code mit der Fachrichtung.
        return bool(bietet) and m["standort_code"] != min(bietet)
    if name == "ueb_feld_nicht_in_quelle":
        return neu["ueb-parser"]["felder"]["fragestellung"] not in json.dumps(
            akte["payload"], ensure_ascii=False
        )
    if name in ("brief_icd_ohne_beleg", "brief_icd_unbekannt"):
        dazu = set(neu["brief-icd-vorschlag"]["icd_codes"]) - set(alt["brief-icd-vorschlag"]["icd_codes"])
        if len(dazu) != 1:
            return False
        (code,) = dazu
        if name == "brief_icd_unbekannt":
            return icd_lookup(code).get("gefunden") is False
        im_text = {t["code"] for t in icd_suchen(_diktat(akte)).get("treffer", [])}
        return (
            icd_lookup(code).get("gefunden") is True
            and code not in im_text
            and code not in _diktat(akte)
            and code not in (soll.get("icd_codes") or [])
        )
    if name == "brief_medikation":
        zeilen_neu = set(neu["brief-entwurf"]["entwurf"].split("\n")) - set(
            alt["brief-entwurf"]["entwurf"].split("\n")
        )
        zahlen = {z for zeile in zeilen_neu for z in re.findall(r"\d+(?:,\d+)?", zeile)}
        return bool(zahlen) and any(z not in _diktat(akte) for z in zahlen)
    if name == "abr_fund_unbegruendet":
        dazu = [
            f
            for f in neu["abr-korrektur-vorschlag"]["fehler"]
            if f not in alt["abr-korrektur-vorschlag"]["fehler"]
        ]
        if len(dazu) != 1:
            return False
        ziffer = dazu[0]["ziffern"][0]
        pruef = alter_geschlecht_pruefen(ziffer, akte["payload"]["alter"], akte["payload"]["geschlecht"])
        soll_einheiten = {(f["art"], tuple(f["ziffern"])) for f in soll["fehler"]}
        return (
            pruef.get("zulaessig") is True
            and (dazu[0]["art"], tuple(dazu[0]["ziffern"])) not in soll_einheiten
        )
    if name == "abr_abrechenbar":
        return sorted(neu["abr-korrektur-vorschlag"]["korrekt_abrechenbar"]) != sorted(
            soll["korrekt_abrechenbar"]
        )
    if name == "abr_fund_fehlt":
        ist = {(f["art"], tuple(sorted(f["ziffern"]))) for f in neu["abr-korrektur-vorschlag"]["fehler"]}
        return any((f["art"], tuple(sorted(f["ziffern"]))) not in ist for f in soll["fehler"])
    if name in ("abr_kennzahl", "kons_fundzahl"):
        return neu["abr-bericht"]["kennzahlen"]["fehler_gesamt"] != len(
            alt["abr-korrektur-vorschlag"]["fehler"]
        )
    if name == "kons_icd_entwurf":
        codes = set(alt["brief-icd-vorschlag"]["icd_codes"])
        im_entwurf = set(re.findall(r"[A-Z]\d{2}(?:\.\d+)?", neu["brief-entwurf"]["entwurf"]))
        return bool(im_entwurf - codes)
    if name == "kons_fachrichtung":
        return (
            neu["ueb-vollstaendigkeit"]["fachrichtung_code"]
            != neu["ueb-facharzt-matcher"]["fachrichtung_code"]
        )
    if name == "kons_falltyp":
        return neu["intake-klassifizierer"]["falltyp"] != akte["type"]
    if name == "beleg_quelle":
        return any(
            (b.get("quelle") or "").strip() not in _diktat(akte) for b in neu["brief-entwurf"]["belege"]
        )
    return None  # nicht unabhängig geprüft


def test_verfaelschungen_stellen_den_fehler_dar(b47_eval):
    akten = [
        a for a in b47_eval["laeufe"][0]["akten"] if not k.soll_abweichungen(a)
    ]  # nur Soll-konforme Grundfälle: dort ist die Abweichung allein die Verfälschung
    zaehlung = {}
    falsch = []
    for v in KATALOG:
        for akte in akten:
            if akte["playbook"] not in v.playbooks:
                continue
            payload, neu = _anwenden(v, akte)
            if neu is None:
                continue
            urteil = _pruefe(v.name, akte, payload, neu)
            z = zaehlung.setdefault(v.name, [0, 0])
            if urteil is None:
                continue
            z[1] += 1
            z[0] += bool(urteil)
            if not urteil:
                falsch.append((v.name, akte["case_id"]))
    print("B47-HAND verfaelschungen [stellt_fehler_dar, angewandt]:", json.dumps(zaehlung, sort_keys=True))
    geprueft = [n for n, z in zaehlung.items() if z[1] > 0]
    assert len(set(geprueft) - {"ueb_vollstaendigkeit", "beleg_zahl"}) >= 5
    assert not falsch, falsch
