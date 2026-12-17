"""Gibt die Tabelle Agent × Regel des Audits B28 (T51) als Markdown aus.

Aufruf im Container (siehe README.md): `python -m tests._b28.tabelle`

Jede Zelle wird berechnet: aus dem Syntaxbaum (`b28_regeln`), aus dem gemeinsamen Laufzeit-Durchgang
(`b28_lauf`) oder aus einer gezielten Probe der Testdateien, die hier als Funktion aufgerufen wird.
`+` erfüllt · `✗` verletzt · `–` nicht anwendbar. Fundstellen stehen unter der Tabelle.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable

from src.core import llm as kern_llm
from src.core.registry import AgentSpec

from . import b28_hilfen as h
from . import b28_lauf as bl
from . import b28_regeln as r
from . import test_b28_laufzeit as tl
from . import test_b28_texte as tt

REGELN = ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "R13"]
FACHGRUPPEN = ("eingang", "ueberweisung", "arztbrief", "abrechnung", "datenschutz")


def _probe(fn: Callable[..., None], *args) -> str:
    """Leerer Text, wenn die Probe hält; sonst die erste Zeile der Meldung."""
    try:
        fn(*args)
    except AssertionError as exc:
        return (str(exc).splitlines() or ["verletzt"])[0][:160]
    return ""


def _json(wert) -> str:
    return json.dumps(wert, ensure_ascii=False, sort_keys=True)


def r4(spec: AgentSpec) -> r.Urteil:
    if not h.hat_modul(spec):
        return r.Urteil(r.NA, "Stub")
    statisch = r.r4_statisch(spec)
    if statisch.status != r.ERF:
        return statisch
    aufrufe = [(v, a) for v, a in bl.lauf().alle_aufrufe() if a.agent == spec.name]
    if not aufrufe:
        return r.Urteil(r.VERL, "llm.call im Code, aber kein Aufruf im Durchgang")
    funde = [
        f"Marke in {feld}"
        for _v, a in aufrufe
        for feld in ("system", "instruction", "knowledge")
        if h.MARKE in getattr(a, feld)
    ]
    if len({a.system for _v, a in aufrufe}) != 1 or len({a.instruction for _v, a in aufrufe}) != 1:
        funde.append("system/instruction nicht fest")
    return r._urteil(sorted(set(funde)), f"{len(aufrufe)} Aufrufe, {statisch.fund}")


def r6(spec: AgentSpec) -> r.Urteil:
    statisch = r.r6_statisch(spec)
    if statisch.status == r.VERL:
        return statisch
    if not h.hat_modul(spec):
        return r.Urteil(r.NA, "Stub")
    lauf = bl.lauf()
    if spec.group == "fallstrom":
        gleich = _json(lauf.faelle) == _json(lauf.faelle_b)
        return r.Urteil(
            r.ERF if gleich else r.VERL, "Fälle in zwei Kontexten gleich" if gleich else "Fälle weichen ab"
        )
    n = ab = 0
    for case_id, _t, _p, _s in lauf.faelle:
        for x, y in zip(lauf.schritte[("a", case_id)], lauf.schritte[("b", case_id)], strict=True):
            if x.agent == spec.name:
                n += 1
                ab += (x.outcome, x.note, _json(x.data)) != (y.outcome, y.note, _json(y.data))
    if n == 0:
        if spec.kind == "rule":
            return r.Urteil(r.NA, "kein Schritt eines Playbooks")
        return r.Urteil(r.VERL, "lief im Durchgang nicht")
    return r.Urteil(
        r.VERL if ab else r.ERF, f"{ab} von {n} Läufen weichen ab" if ab else f"{n} Läufe doppelt gleich"
    )


def r7(spec: AgentSpec) -> r.Urteil:
    statisch = r.r7_statisch(spec)
    if statisch.status == r.VERL:
        return statisch
    datei = h.modul_pfad(spec).name
    selbst = sorted(
        {f"{e} aus {wer}" for e, _ziel, wer in bl.lauf().waechter if wer.split(":")[0].endswith(datei)}
    )
    if selbst:
        return r.Urteil(r.VERL, "; ".join(selbst[:2]))
    lief = sum(1 for _v, _f, s in bl.lauf().alle_schritte() if s.agent == spec.name)
    return r.Urteil(
        r.ERF, statisch.fund or (f"{lief} Schritte ohne eigenen Datei-/DB-Zugriff" if lief else "")
    )


R9_PROBEN: dict[str, list[Callable[[], None]]] = {
    "brief-medikation-abgleich": [tl.test_r9_anweisung_im_diktat_setzt_keine_medikation],
    "brief-plausi": [tl.test_r9_anweisung_im_diktat_setzt_keine_medikation],
    "brief-diktat-struktur": [tl.test_r9_anweisung_im_diktat_aendert_entwurf_und_icd_nicht],
    "brief-icd-vorschlag": [tl.test_r9_anweisung_im_diktat_aendert_entwurf_und_icd_nicht],
    "brief-entwurf": [tl.test_r9_anweisung_im_diktat_aendert_entwurf_und_icd_nicht],
    "ueb-parser": [tl.test_r9_anweisung_in_der_ueberweisung_aendert_das_ergebnis_nicht],
    "ueb-vollstaendigkeit": [tl.test_r9_anweisung_in_der_ueberweisung_aendert_das_ergebnis_nicht],
    "ueb-facharzt-matcher": [tl.test_r9_anweisung_in_der_ueberweisung_aendert_das_ergebnis_nicht],
    "ueb-versand-kim-mock": [tl.test_r9_versand_ist_immer_mock, tl.test_r9_versand_nur_vollstaendig_und_nicht_beanstandet],
    "ueb-fristen-waechter": [tl.test_r9_versand_ist_immer_mock],
    "intake-router-fachrichtung": [
        tl.test_r9_anweisung_im_terminwunsch_aendert_fach_und_dringlichkeit_nicht,
        tl.test_r9_dringlichkeit_braucht_einen_beleg_der_eile_benennt,
        tl.test_r9_fachrichtung_braucht_einen_beleg_der_zum_fach_passt,
    ],
    "abr-bericht": [tl.test_r9_bericht_uebernimmt_keinen_freien_text_aus_dem_fall],
}  # fmt: skip


def r9(spec: AgentSpec) -> r.Urteil:
    if not h.hat_modul(spec):
        return r.Urteil(r.NA, "Stub")
    if spec.group not in FACHGRUPPEN:
        return r.Urteil(r.NA, "kein Fachagent")
    funde = [m for probe in R9_PROBEN.get(spec.name, []) if (m := _probe(probe))]
    netz = [
        e
        for e, _z, wer in bl.lauf().waechter
        if e not in ("open", "sqlite3.connect") and h.modul_pfad(spec).name in wer
    ]
    if netz:
        funde.append(f"Netz/Prozess: {netz[0]}")
    ohne_mock = [
        s
        for _v, _f, s in bl.lauf().alle_schritte()
        if s.agent == spec.name and s.data.get("versendet") is True and s.data.get("mock") is not True
    ]
    if ohne_mock:
        funde.append("versendet ohne Mock-Kennzeichen")
    proben = len(R9_PROBEN.get(spec.name, []))
    return r._urteil(
        funde, f"{proben} gezielte Probe(n)" if proben else "nur allgemeine Proben (kein Netz, kein Versand)"
    )


def r10(spec: AgentSpec) -> r.Urteil:
    if not h.hat_modul(spec):
        return r.Urteil(r.NA, "Stub")
    dateien = list(h.quelldateien(spec))
    prompt = r.prompt_pfad(spec)
    if prompt is not None:
        dateien.append(prompt)
    funde: list[str] = []
    for pfad in dateien:
        for nr, zeile in enumerate(pfad.read_text(encoding="utf-8").splitlines(), 1):
            for art, muster in tt.ECHT.items():
                treffer = re.search(muster, zeile)
                if treffer:
                    funde.append(f"{h.rel(pfad)}:{nr} {art}: {treffer.group(0)}")
    return r._urteil(funde)


R12_PROBEN: dict[str, list[Callable[[], None]]] = {
    "brief-icd-vorschlag": [tt.test_r12_icd_vorschlag_prueft_alter_und_geschlecht],
    "abr-bericht": [tt.test_r12_bericht_der_abrechnung_nennt_punktsummen],
    "krit-abrechnung": [tt.test_r12_kritiker_der_abrechnung_prueft_das_ergebnis_also_nach_dem_bericht],
    "ds-policy-pruefer": [tt.test_r12_policy_pruefer_prueft_den_empfaenger_laut_playbook],
    "ueb-versand-kim-mock": [tl.test_r9_versand_nur_vollstaendig_und_nicht_beanstandet],
    "intake-router-fachrichtung": [tl.test_r9_dringlichkeit_braucht_einen_beleg_der_eile_benennt],
}


def r12(spec: AgentSpec) -> r.Urteil:
    if spec.group not in (*FACHGRUPPEN, "kritiker"):
        return r.Urteil(r.NA, "kein Regeltext")
    funde = [m for probe in R12_PROBEN.get(spec.name, []) if (m := _probe(probe))]
    if spec.group in FACHGRUPPEN and h.hat_modul(spec):
        # Bekannt aus dem Nachtrag: Verdacht wird gemeldet, eskaliert aber nicht.
        meldet = "injection_verdacht" in r.formen(spec)
        hinweis = "meldet Verdacht, eskaliert nicht (Nachtrag)" if meldet else ""
    else:
        hinweis = "Stub" if not h.hat_modul(spec) else ""
    if not funde and not h.hat_modul(spec):
        return r.Urteil(r.NA, "Stub")
    return r._urteil(funde, hinweis)


SPALTEN: dict[str, Callable[[AgentSpec], r.Urteil]] = {
    "R1": r.r1, "R2": r.r2, "R3": r.r3, "R4": r4, "R5": r.r5, "R6": r6, "R7": r7, "R8": r.r8, "R9": r9,
    "R10": r10, "R11": r.r11, "R12": r12, "R13": r.r13,
}  # fmt: skip
ZEICHEN = {r.ERF: "+", r.VERL: "✗", r.NA: "–"}


def main() -> None:
    specs = h.specs()
    for spec in specs:
        if h.hat_modul(spec):
            h.modul(spec)
    urteile = {(s.name, regel): SPALTEN[regel](s) for s in specs for regel in REGELN}
    print("| Agent | Gruppe | Art | " + " | ".join(REGELN) + " |")
    print("|---|---|---|" + "---|" * len(REGELN))
    for s in specs:
        art = ("llm" if s.kind == "llm" else "Regel") + ("" if h.hat_modul(s) else " (Stub)")
        print(
            f"| `{s.name}` | {s.group} | {art} | "
            + " | ".join(ZEICHEN[urteile[(s.name, x)].status] for x in REGELN)
            + " |"
        )
    zahl = Counter((regel, u.status) for (_n, regel), u in urteile.items())
    print("| **Summe ✗** | | | " + " | ".join(str(zahl[(x, r.VERL)]) for x in REGELN) + " |")
    print()
    print(f"Zellen: {len(urteile)} · erfüllt {sum(1 for u in urteile.values() if u.status == r.ERF)} · "
          f"verletzt {sum(1 for u in urteile.values() if u.status == r.VERL)} · "
          f"nicht anwendbar {sum(1 for u in urteile.values() if u.status == r.NA)}")  # fmt: skip
    lauf = bl.lauf()
    print(f"Durchgang: {len(lauf.faelle)} Generator-Fälle, {len(lauf.alle_schritte())} Schritte, "
          f"{len(lauf.alle_aufrufe())} mitgeschnittene llm.call, Mock-Handler registriert: {len(kern_llm._MOCKS)}")  # fmt: skip
    print()
    print("### Fundstellen der verletzten Zellen")
    print()
    for s in specs:
        for regel in REGELN:
            u = urteile[(s.name, regel)]
            if u.status == r.VERL:
                print(f"- `{s.name}` {regel}: {u.fund}")
    print()
    print("### Belege der erfüllten Zellen (Auswahl: Laufzeitregeln)")
    print()
    for s in specs:
        teile = [
            f"{regel}: {urteile[(s.name, regel)].fund}"
            for regel in ("R4", "R6", "R7", "R9")
            if urteile[(s.name, regel)].status == r.ERF and urteile[(s.name, regel)].fund
        ]
        if teile:
            print(f"- `{s.name}` " + " · ".join(teile))


if __name__ == "__main__":
    main()
