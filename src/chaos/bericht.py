"""Bericht des Chaos-Tests als JSON und Markdown. Jede Zahl stammt aus dem Lauf, der ihn schreibt."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.chaos.ablauf import Lauf

GRENZEN = [
    "Ein per `docker compose kill` von außen beendeter Container wird nicht geprüft: Docker startet ihn "
    "mit `unless-stopped` nicht neu (B01-3). Der Test beendet den Gruppenprozess von innen (`crash`).",
    "Ob der Gruppenprozess nach `crash` wirklich neu gestartet ist, sieht der Test nur indirekt: Der Befehl "
    "verschwindet aus der Steuerliste, und das Lebenszeichen `hb:proc:<gruppe>` setzt länger aus als die "
    "Schwelle (Vergleichswert: Höchstalter bei den ungestörten Gruppen, unter „Betrieb“). Den Neustart des "
    "Containers selbst sieht er nicht; Docker wird aus dem Container heraus nicht befragt.",
    "Engine, Redis und Dashboard werden nicht gestört. Ein Absturz der Engine oder ein Ausfall von Redis "
    "ist nicht Teil dieses Tests.",
    "Mock-Modus: Der 429 ist simuliert (`chaos:llm429_until`), kein echtes Modell und keine echte API "
    "sind beteiligt. Agenten, die noch Stubs sind, zählen als laufend; ihre Zahl steht bei Prüfung 1.",
    "Ein Lauf ist ein Seed: Die Aussage gilt für diese Reihenfolge der Störungen, nicht für jede.",
    "Ob ein kill einen Agenten mitten in einem Schritt trifft, ist Zufall; der Zustand unmittelbar davor "
    "steht in der Zeitleiste. Viele kills treffen einen wartenden Agenten.",
    "Fällt ein kill in die Zeit, in der die Gruppe des Agenten gerade neu startet, kommt der Agent mit dem "
    "Prozess zurück und der Neustart-Zähler bleibt gleich; die Zeitleiste nennt das dann "
    "„kein-neustart-beobachtet“.",
    "Prüfung 2 und 4 beobachten ein laufendes Netz. Verloren oder stehend ist nur, was in zwei "
    "aufeinanderfolgenden Beobachtungen so gesehen wurde; ein Verlust in den letzten Sekunden vor dem "
    "Ende des Laufs kann deshalb unentdeckt bleiben.",
    "Prüfung 2 sucht verlorene Aufträge an Agenten. Ob jedes Ereignis auf `stream:events` die Engine "
    "erreicht hat, wird nicht einzeln geprüft, sondern nur über den Fortschritt der Fälle (Prüfung 4).",
    "Prüfung 3: Ein doppeltes Schritt-Ergebnis und eine zweite offene Freigabe verhindert SQLite durch "
    "eindeutige Schlüssel; diese Teilprüfungen können nur scheitern, wenn der Schlüssel fehlt. Der "
    "(Mock-)Versand ist nur als Schritt-Ergebnis sichtbar, es gibt keine Gegenstelle, die mitzählt.",
    "Ereigniszahlen (`betrieb.ereignisse`, Neustarts) stammen aus der Tabelle `audit`, nicht aus `stream:events`, den "
    "der Audit-Logger auf die neuesten Einträge kürzt. Vor dem Zählen wird bis 15 s gewartet, bis der Audit-Logger "
    "den Stream eingeholt hat (`audit_bei_zaehlung_eingeholt`). Die Selbstheilung des Watchdogs durch den Supervisor "
    "steht getrennt; sie hat keine Anordnung des Watchdogs.",
    "Festlegungen ohne Messgrundlage: Ein offener Fall gilt nach 60 s ohne Zustandswechsel als stehend (kürzere "
    "Läufe: ein Drittel der Beruhigungszeit), ein zurückgestellter Auftrag nach 60 s echter Zeit über seiner "
    "Fälligkeit als überfällig, ein Anstehen bei einem tätigen Agenten zählt höchstens fünf Stillstandszeiten, "
    "mindestens 3 neue Fälle müssen regulär enden, je Falltyp einer (Kurzläufe unter 60 s Beruhigung: 1 Fall, "
    "ohne Regel je Typ). Je Falltyp zählt auch ein neuer Fall, der erklärt auf simulierte Zeit wartet, weil eine "
    "Überweisung erst nach simulierten Tagen (im Netz Stunden) mit dem Befund abschließt. Ein zugestellter Auftrag "
    "gilt nach 60 s ohne Bestätigung als hängend, früher als die Zurückhol-Schwelle der Agenten.",
    "Die Beruhigungszeit endet, sobald die Prüfungen 1, 2 und 4 bestehen. Was danach geschieht, sieht der "
    "Test nicht.",
    "Eine Einspeisepause des Orchestrators wird beobachtet, nicht geprüft: Ob sie angemessen war, beurteilt der "
    "Test nicht. Er sieht die Pause nur in seinen Beobachtungsabständen (höchstens 5 s); eine kürzere Pause dazwischen "
    "steht nur über `orchestrator_decisions` im Bericht.",
    "Fälle aus der Zeit vor dem Test (Volume mit Altdaten) gehen in die Prüfungen ein; ihre Zahl steht "
    "unter „Fälle“.",
]

STRUKTUR = {
    "schritt_ergebnis_je_fall_und_schritt": "höchstens ein Ergebnis je (Fall, Schritt): `UNIQUE(case_id, step)` in `steps`",
    "eine_offene_freigabe_je_fall": "höchstens eine offene Freigabe je Fall: eindeutiger Teilindex `idx_review_offen`",
    "ein_versand_je_ueberweisung": "höchstens ein (Mock-)Versand je Überweisung",
    "quartalssummen": "Quartalssummen zählen jeden Fall einmal",
}


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def commit_hinweis(commit: str) -> str:
    """Herkunft des Codes, aus `CHAOS_COMMIT` (gesetzt von `make chaos`).
    -dirty: Code im Arbeitsbaum weicht vom Commit ab (Prüfung über make, ohne docs/ und STAND/README/CLAUDE; auch neue, unversionierte Dateien)."""
    if not commit:
        return "unbekannt: CHAOS_COMMIT nicht gesetzt (nicht über `make chaos` gestartet)"
    if commit.endswith("-dirty"):
        return (
            "Arbeitsbaum mit nicht eingecheckten Änderungen: Der Code dieses Laufs entspricht keinem Commit"
        )
    return "eingecheckter Stand"


def befehl(parameter: dict[str, Any]) -> str:
    teile = [
        f"CHAOS_MINUTES={parameter['chaos_minutes']:g}",
        f"CHAOS_SEED={parameter['chaos_seed']}",
        f"CHAOS_SETTLE_S={parameter['chaos_settle_s']:g}",
    ]
    if parameter.get("chaos_sabotage"):
        teile.append(f"CHAOS_SABOTAGE={parameter['chaos_sabotage']}")
    return " ".join(teile) + " make chaos"


def als_dict(lauf: Lauf, parameter: dict[str, Any], vorbedingung: str) -> dict[str, Any]:
    return {
        "bericht": "chaos-test",
        "erzeugt": datetime.now(UTC).isoformat(timespec="seconds"),
        "befehl": befehl(parameter),
        "aufruf_im_container": "python -m src.chaos",
        "parameter": parameter,
        "modus": "mock",
        "vorbedingung": vorbedingung,
        "bestanden": lauf.bestanden,
        "rueckgabewert": 0 if lauf.bestanden else 1,
        "commit": parameter.get("commit") or "",
        "commit_hinweis": commit_hinweis(parameter.get("commit") or ""),
        # Beginn des Laufs (Zeitpunkt 0 der Zeitleiste), nicht das erste Ereignis (B47-7).
        "beginn": _iso(lauf.beginn),
        "erstes_ereignis": lauf.zeitleiste[0]["zeit"] if lauf.zeitleiste else "",
        "dauer_stoerungen_s": round(lauf.ende_stoerungen - lauf.beginn, 1),
        "dauer_gesamt_s": round(lauf.ende - lauf.beginn, 1),
        "plan": lauf.plan.as_dict(),
        "zeitleiste": lauf.zeitleiste,
        "beruhigung": lauf.beruhigung,
        "pruefungen": [p.as_dict() for p in lauf.pruefungen],
        "betrieb": lauf.betrieb,
        "faelle": lauf.faelle,
        "sabotage": lauf.sabotage,
        "einspeisepause": lauf.einspeisepause,
        "grenzen": GRENZEN,
    }


def _urteil(ok: bool) -> str:
    return "bestanden" if ok else "NICHT BESTANDEN"


def _zeilen(zahlen: dict[str, Any]) -> list[str]:
    out = ["| Zahl | Wert |", "|---|---|"]
    for key, value in zahlen.items():
        if isinstance(value, dict):
            value = ", ".join(f"{k}: {v}" for k, v in value.items()) or "–"
        out.append(f"| {key} | {value if value is not None else '–'} |")
    return out


def als_markdown(d: dict[str, Any]) -> str:
    p = d["parameter"]
    z: list[str] = [
        "# Chaos-Test – Bericht",
        "",
        "Erzeugt von `python -m src.chaos` (Aufgabe T64). Alle Zahlen stammen aus genau diesem Lauf gegen das "
        "laufende Mock-Netz. Im Mock arbeiten Mock-Agenten; über die Qualität eines Modells sagt der Test nichts.",
        "",
        f"- **Gesamturteil: {_urteil(d['bestanden'])}** (Rückgabewert {d['rueckgabewert']})",
        f"- Befehl: `{d['befehl']}` (im Container: `{d['aufruf_im_container']}`; ein freier Dashboard-Port "
        "wird bei Bedarf mit `DASHBOARD_PORT=…` davor gesetzt)",
        f"- Commit: `{d['commit'] or '–'}` ({d['commit_hinweis']})",
        f"- Erzeugt: {d['erzeugt']} (UTC) · Beginn des Laufs (t = 0): {d['beginn']} · erstes Störereignis: "
        f"{d['erstes_ereignis'] or '–'}",
        f"- Seed: `{p['chaos_seed']}`"
        + (" (aus der Uhrzeit, nicht vorgegeben)" if p["seed_aus_uhrzeit"] else ""),
        f"- Dauer der Störungen: {d['dauer_stoerungen_s']} s (geplant {d['plan']['dauer_s']:g} s), "
        f"Beruhigungszeit {d['beruhigung']['gebraucht_s']} s von höchstens {d['beruhigung']['hoechstens_s']:g} s, "
        f"Lauf gesamt {d['dauer_gesamt_s']} s",
        f"- Modus: {d['modus']} · Vorbedingung: {d['vorbedingung']}",
        f"- Gemessene Einspeisung während der Störungen: "
        f"{d['faelle']['gemessene_einspeisung_je_stunde_waehrend_der_stoerungen']} Fälle/h "
        f"({d['faelle']['davon_waehrend_der_stoerungen']} Fälle; während des 429 und bei Rückstau pausiert sie)",
    ]
    if d["sabotage"]:
        s = d["sabotage"]
        z += [
            "",
            "## Sabotage (der Test soll scheitern)",
            "",
            f"`CHAOS_SABOTAGE={s['art']}`: Am Ende der Störungen wurde absichtlich ein Auftrag aus einem "
            "Agenten-Stream gelöscht. Erwartet: Prüfung 2 und 4 scheitern, Rückgabewert 1.",
            "",
            f"- ausgeführt: {'ja' if s['ausgefuehrt'] else 'NEIN (dann gilt der Lauf als nicht bestanden)'}",
            f"- Agent: `{s['agent']}`, Versuche: {s['versuche']}",
        ]
        if s.get("case_id"):
            z.append(f"- Fall `{s['case_id']}`, Schritt `{s['step']}`, Nachricht `{s['msg_id']}`")
    z += ["", "## Prüfungen", ""]
    z += ["| Nr. | Prüfung | Urteil |", "|---|---|---|"]
    z += [f"| {pr['nr']} | {pr['name']} | {_urteil(pr['bestanden'])} |" for pr in d["pruefungen"]]
    for pr in d["pruefungen"]:
        z += ["", f"### {pr['nr']}. {pr['name']}: {_urteil(pr['bestanden'])}", ""]
        zahlen = dict(pr["zahlen"])
        struktur = zahlen.pop("strukturell", None)
        z += _zeilen(zahlen)
        if struktur is not None:
            z += [
                "",
                "Durch einen eindeutigen Schlüssel strukturell erzwungen (laut Schema dieser Datenbank):",
                "",
            ]
            for key, text in STRUKTUR.items():
                z.append(f"- {text}: **{'ja' if struktur.get(key) else 'nein, nur geprüft'}**")
        if pr["befunde"]:
            z += ["", f"Befunde ({pr['befunde_gesamt']}, gezeigt höchstens 20):", ""]
            z += [f"- {b}" for b in pr["befunde"]]
    z += [
        "",
        "## Zeitleiste",
        "",
        "Zeit in Sekunden nach Beginn. `neustart` nennt, wann der Neustart-Zähler im Lebenszeichen des Agenten "
        "gestiegen ist.",
        "",
        "| t (s) | Zeit (UTC) | Ereignis | Ziel | Detail |",
        "|---|---|---|---|---|",
    ]
    z += [
        f"| {e['t']} | {e['zeit'][11:19]} | {e['art']} | {e['ziel'] or '–'} | {e['detail'] or '–'} |"
        for e in d["zeitleiste"]
    ]
    z += ["", "## Einspeisepause des Orchestrators", ""]
    pause = d.get("einspeisepause") or {}
    if not pause.get("pausen_entscheidungen") and not pause.get("gesehen"):
        z.append(
            f"Keine Einspeisepause im Lauf ({pause.get('entscheidungen_des_orchestrators_im_lauf', 0)} "
            "Entscheidungen des Orchestrators in `orchestrator_decisions`)."
        )
    else:
        z += [
            "Der Orchestrator darf die Einspeisung pausieren (`ops:orchestrator:einspeisung_pause_bis`). Der Test "
            "liest die Pause nur. Wirkt sie über das Ende der Störungen hinaus, zählt sie als erklärte Wartezeit: "
            "Prüfung 4 verlangt dann einen Fall, der nach dem Ende der Pause angelegt und regulär beendet wurde, "
            "und die Beruhigungszeit verlängert sich um die Restdauer der Pause (höchstens 600 s).",
            "",
            f"- Wirkte über das Ende der Störungen hinaus: {'ja' if pause.get('wirkte_ueber_ende_der_stoerungen') else 'nein'}"
            f" · letztes gesehenes Ende: {pause.get('letztes_ende') or '–'} (UTC) · Beruhigungszeit verlängert um "
            f"{d['beruhigung'].get('verlaengert_um_s_wegen_einspeisepause', 0)} s",
            f"- Entscheidungen des Orchestrators im Lauf: {pause.get('entscheidungen_des_orchestrators_im_lauf', 0)}",
            "",
            "Zeilen aus `orchestrator_decisions` mit `einspeisung_pausieren`:",
            "",
            "| t (s) | Zeit (UTC) | Auslöser | Runbook | Pause (s) | bis (UTC) | Mensch informiert |",
            "|---|---|---|---|---|---|---|",
        ]
        z += [
            f"| {e['t']} | {e['zeit'][11:19]} | {e['ausloeser']} | {e['runbook']} | {e['sekunden']} | "
            f"{(e['bis'] or '–')[11:19] or '–'} | {'ja' if e['mensch_informiert'] else 'nein'} |"
            for e in pause.get("pausen_entscheidungen", [])
        ]
    z += ["", "## Betrieb während des Tests (kein Bestehenskriterium)", ""]
    z += _zeilen(d["betrieb"])
    z += ["", "## Fälle", ""]
    z += _zeilen(d["faelle"])
    z += [
        "",
        "## Was die Prüfungen genau fragen",
        "",
        "1. Jedes Replikat jedes Agenten der Registry hat ein Lebenszeichen, das höchstens "
        "`grenze_lebenszeichen_s` alt ist, meldet nicht `gestoppt` und steht in `agent_status` nicht als `ausgefallen`.",
        "2. Jeder Fall hat einen Zustand (Schonfrist 45 s nach der Anlage; die Engine holt Fälle ohne Zustand "
        "nach 30 s nach). Jeder Fall in `laeuft` hat für seinen aktuellen Schritt ein gespeichertes Ergebnis, "
        "einen Auftrag im Stream des Agenten (auch unbestätigt), einen zurückgestellten Auftrag in `bus:delayed` "
        "oder einen Dead-Letter-Eintrag. Ein zurückgestellter Auftrag zählt nur, wenn er nicht überfällig ist "
        "(Fälligkeit höchstens `ueberfaellig_ab_simulierte_s` vor der simulierten Uhr, siehe Beruhigung). Ein Fall in "
        "`angelegt` länger als die Schonfrist hat keinen Auftrag. Wer nichts davon hat und in zwei Beobachtungen "
        "unverändert so steht, ist verloren.",
        "3. Siehe Tabelle; die Quartalssummen werden aus den gespeicherten Berichten nachgerechnet "
        "(Fälle, Zeilen, Funde) und mit den Summen in Redis verglichen.",
        "4. Ein Fall von vor dem Ende der Störungen, der damals offen war, muss sich seitdem bewegt haben. Jeder "
        "offene Fall, alt oder nach den Störungen angelegt, darf nicht länger als `stillstand_ab_s` unverändert "
        "in `angelegt` oder `laeuft` stehen. Ausgenommen sind das Warten mit einem zurückgestellten, nicht "
        "überfälligen Auftrag (Befundrücklauf) und das Anstehen eines noch nicht zugestellten Auftrags bei einem tätigen Agenten (Ergebnis in der "
        "Stillstandszeit oder Lebenszeichen arbeitet/gedrosselt/wiederholt), dies höchstens "
        "`warteschlange_hoechstens_s`. Dazu müssen mindestens `mindestens_regulaer_beendet` nach den "
        "Störungen angelegte Fälle `abgeschlossen` oder `wartet_auf_freigabe` erreicht haben; die Beruhigungszeit "
        "endet nicht vorher (höchstens bis zu ihrer Obergrenze) und nicht, bevor seit dem Ende der Störungen bzw. der "
        "Einspeisepause `beobachtung_mindestens_s` vergangen sind. Je Falltyp mit neuen Fällen muss mindestens einer "
        "regulär beendet sein oder erklärt auf simulierte Zeit warten (`davon_beendet_oder_wartend_je_typ`; Typen "
        "ohne neuen Fall stehen in `typen_ohne_neuen_fall`). Ein zugestellter, unbestätigter Auftrag zählt nur als in "
        "Arbeit, wenn er bei einem Verbraucher des Agenten liegt und seit weniger als `stillstand_ab_s` zugestellt ist. Wirkte eine Einspeisepause des Orchestrators über "
        "das Ende der Störungen hinaus, zählen nur Fälle, die nach dem Ende der Pause angelegt wurden.",
        "",
        "## Grenzen",
        "",
    ]
    z += [f"- {g}" for g in d["grenzen"]]
    return "\n".join(z) + "\n"


def schreibe(d: dict[str, Any], ordner: str, name: str = "chaos-report") -> tuple[Path, Path]:
    ziel = Path(ordner)
    ziel.mkdir(parents=True, exist_ok=True)
    pfad_json, pfad_md = ziel / f"{name}.json", ziel / f"{name}.md"
    pfad_json.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pfad_md.write_text(als_markdown(d), encoding="utf-8")
    return pfad_md, pfad_json
