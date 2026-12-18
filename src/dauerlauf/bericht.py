"""Bericht des Dauerlaufs als JSON und Markdown. Jede Zahl stammt aus dem Lauf, der ihn schreibt."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.chaos.bericht import STRUKTUR
from src.dauerlauf.ablauf import ERWARTETES_ENDE, PLAYBOOKS, Lauf

NAME = "dauerlauf-report"
MAX_ZEILEN = 13  # so viele Stichproben zeigt die Tabelle höchstens; alle stehen im JSON

NICHT_GEZEIGT = [
    "Mock gegen Mock: Alle Agenten antworten im Mock-Modus deterministisch, kein Modell und keine API sind "
    "beteiligt. Über Qualität, Laufzeit oder Kosten im Live-Modus sagt der Lauf nichts. Die Kosten im Bericht sind "
    "vom Mock simuliert (Preise der Modelle `mock-*` in `config/preise.yaml`), nicht bezahlt.",
    "Simulierte Zeit: Fachliche Fristen laufen nach TIME_FACTOR (Wert unter „Parameter“). Eine Stunde echter Zeit "
    "ist bei TIME_FACTOR 168 eine simulierte Woche; eine Überweisung schließt nach bis zu 14 simulierten Tagen ab "
    "und zählt deshalb schon als erreicht, wenn sie nach dem (Mock-)Versand auf den Befund wartet.",
    "Arztbrief und Abrechnung enden in `wartet_auf_freigabe`. Freigeben kann nur ein Mensch; das wäre ein Eingriff "
    "und kommt im Lauf nicht vor. Was nach einer Freigabe geschieht, zeigt dieser Lauf nicht.",
    "Die Last ist die eingestellte Fallrate (CASES_PER_HOUR); die gemessene Einspeisung steht unter „Fälle“. Höhere "
    "Last, längere Läufe oder ein Netz mit Altdaten aus vielen Stunden sind damit nicht belegt.",
    "Kein Eingriff heißt: Dieser Lauf schreibt nichts. Ob jemand anderes während des Laufs eingegriffen hat, sieht "
    "er nur teilweise: Freigaben durch Menschen und Modellaufrufe außerhalb des Mock (Prüfung 7). Befehle über die "
    "Steuerlisten `control:` und Eingriffe direkt in Redis oder die Datenbank sieht er nicht.",
    "Neustarts durch den Watchdog gehören zum Netz und sind kein Eingriff; sie werden gezählt, nicht bewertet. Ein "
    "Neustart eines Containers durch Docker ist nur sichtbar, wenn danach Agenten fehlen (Stichproben).",
    "Stichproben sind Momentaufnahmen im Abstand DAUERLAUF_INTERVALL_S. Was zwischen zwei Stichproben geschieht "
    "(kurzer Ausfall, kurzer Rückstau), sieht der Lauf nur, wenn es Spuren hinterlässt (Neustart-Zähler, Dead Letter, "
    "Ereignisse im Audit).",
    "Prüfung 2 und 4 beobachten ein laufendes Netz. Verloren oder stehend ist nur, was in zwei aufeinanderfolgenden "
    "Beobachtungen der Endprüfung so gesehen wurde; ein Verlust in den letzten Sekunden kann unentdeckt bleiben.",
    "Engine, Redis und Dashboard werden nur über ihre Wirkung beobachtet (Fälle bewegen sich, Lebenszeichen). Ob das "
    "Dashboard 40 aktive Agenten zeigt, prüft dieser Lauf nicht (Definition of Done 1).",
    "Festlegungen ohne Messgrundlage, übernommen aus dem Chaos-Test: Stillstand ab 60 s ohne Zustandswechsel (kürzere "
    "Beruhigung: ein Drittel davon), überfällig 60 s echter Zeit nach der Fälligkeit, mindestens 3 im Lauf angelegte "
    "Fälle regulär beendet.",
]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def commit_hinweis(commit: str) -> str:
    """Herkunft des Codes, aus `DAUERLAUF_COMMIT` (gesetzt vom Make-Ziel)."""
    if not commit:
        return "unbekannt: DAUERLAUF_COMMIT nicht gesetzt (nicht über `make dauerlauf` gestartet)"
    if commit.endswith("-dirty"):
        return (
            "Arbeitsbaum mit nicht eingecheckten Änderungen: Der Code dieses Laufs entspricht keinem Commit"
        )
    return "eingecheckter Stand"


def befehl(parameter: dict[str, Any]) -> str:
    return (
        f"DAUERLAUF_MINUTES={parameter['dauerlauf_minutes']:g} "
        f"DAUERLAUF_INTERVALL_S={parameter['dauerlauf_intervall_s']:g} "
        f"DAUERLAUF_SETTLE_S={parameter['dauerlauf_settle_s']:g} make dauerlauf"
    )


def als_dict(lauf: Lauf, parameter: dict[str, Any], vorbedingung: str, settings=None) -> dict[str, Any]:
    netz = {}
    if settings is not None:
        netz = {
            "llm_mode": settings.llm_mode,
            "time_factor": settings.time_factor,
            "cases_per_hour": settings.cases_per_hour,
            "stale_after_s": settings.stale_after_s,
            "backpressure_max_len": settings.backpressure_max_len,
        }
    return {
        "bericht": "dauerlauf",
        "erzeugt": datetime.now(UTC).isoformat(timespec="seconds"),
        "befehl": befehl(parameter),
        "aufruf_im_container": "python -m src.dauerlauf",
        "parameter": parameter,
        "einstellungen_des_netzes": netz,
        "vorbedingung": vorbedingung,
        "bestanden": lauf.bestanden,
        "rueckgabewert": 0 if lauf.bestanden else 1,
        "commit": parameter.get("commit") or "",
        "commit_hinweis": commit_hinweis(parameter.get("commit") or ""),
        "beginn": _iso(lauf.beginn),
        "ende_fenster": _iso(lauf.ende_fenster),
        "ende": _iso(lauf.ende),
        "dauer_fenster_s": round(lauf.ende_fenster - lauf.beginn, 1),
        "dauer_gesamt_s": round(lauf.ende - lauf.beginn, 1),
        "beruhigung": lauf.beruhigung,
        "pruefungen": [p.as_dict() for p in lauf.pruefungen],
        "playbooks": lauf.playbooks,
        "stichproben": lauf.stichproben,
        "stichproben_zusammenfassung": zusammenfassung(lauf.stichproben),
        "einspeisepausen": lauf.einspeisepausen,
        "betrieb": lauf.betrieb,
        "faelle": lauf.faelle,
        "nicht_gezeigt": NICHT_GEZEIGT,
    }


def zusammenfassung(proben: list[dict[str, Any]]) -> dict[str, Any]:
    if not proben:
        return {}
    return {
        "stichproben": len(proben),
        "agenten_frisch_min": min(p["agenten_frisch"] for p in proben),
        "agenten_erwartet": proben[-1]["agenten_erwartet"],
        "stichproben_mit_fehlenden_agenten": sum(
            1 for p in proben if p["agenten_frisch"] < p["agenten_erwartet"]
        ),
        "rueckstau_summe_max": max(p["queues"]["summe_agenten"] for p in proben),
        "rueckstau_einzelagent_max": max(p["queues"]["groesster_rueckstau"] for p in proben),
        "ereignisse_engine_max": max(p["queues"]["ereignisse_engine"] for p in proben),
        "stichproben_mit_rueckstau_ueber_grenze": sum(1 for p in proben if p["rueckstau"]),
        "stichproben_mit_einspeisepause": sum(1 for p in proben if p["einspeisepause_bis"]),
        "faelle_offen_max": max(p["faelle_offen_gesamt"] for p in proben),
        "dead_letter_am_ende": proben[-1]["dead_letter"],
        "neustarts_watchdog_am_ende": proben[-1]["neustarts_watchdog"],
        "eskalationen_am_ende": proben[-1]["eskalationen"],
        "simulierte_kosten_usd_am_ende": proben[-1]["simulierte_kosten_usd"],
    }


def verdichte(proben: list[dict[str, Any]], max_zeilen: int = MAX_ZEILEN) -> list[dict[str, Any]]:
    """Höchstens `max_zeilen` Stichproben, gleichmäßig verteilt, erste und letzte immer dabei."""
    if len(proben) <= max_zeilen:
        return list(proben)
    schritt = (len(proben) - 1) / (max_zeilen - 1)
    indizes = sorted({round(i * schritt) for i in range(max_zeilen)})
    return [proben[i] for i in indizes]


def _urteil(ok: bool) -> str:
    return "bestanden" if ok else "NICHT BESTANDEN"


def _zeilen(zahlen: dict[str, Any]) -> list[str]:
    out = ["| Zahl | Wert |", "|---|---|"]
    for key, value in zahlen.items():
        if isinstance(value, dict):
            value = ", ".join(f"{k}: {v}" for k, v in value.items()) or "–"
        out.append(f"| {key} | {value if value is not None else '–'} |")
    return out


KURZ = {
    "termin_standard": "T",
    "ueberweisung_standard": "Ü",
    "arztbrief_standard": "A",
    "abrechnung_quartal": "R",
}


def _neu_kurz(je: dict[str, dict[str, int]]) -> str:
    return " ".join(f"{KURZ[pb]} {sum(je.get(pb, {}).values())}" for pb in PLAYBOOKS)


def als_markdown(d: dict[str, Any]) -> str:
    p = d["parameter"]
    netz = d.get("einstellungen_des_netzes") or {}
    z: list[str] = [
        "# Dauerlauf ohne Eingriff – Bericht",
        "",
        "Erzeugt von `python -m src.dauerlauf` (Aufgabe T72). Belegt die Definition of Done 2 des Auftrags: „Alle 4 "
        "Playbooks laufen im Mock-Modus 1 h ohne Eingriff“. Der Lauf beobachtet das laufende Netz nur, er schreibt "
        "nichts in Redis oder die Datenbank. Alle Zahlen stammen aus genau diesem Lauf; im Mock arbeiten Mock-Agenten.",
        "",
        f"- **Gesamturteil: {_urteil(d['bestanden'])}** (Rückgabewert {d['rueckgabewert']})",
        f"- Befehl: `{d['befehl']}` (im Container: `{d['aufruf_im_container']}`)",
        f"- Commit: `{d['commit'] or '–'}` ({d['commit_hinweis']})",
        f"- Zeitraum (UTC): Beginn {d['beginn']}, Ende des Fensters {d['ende_fenster']}, Ende {d['ende']}",
        f"- Fenster {d['dauer_fenster_s']} s (eingestellt {p['dauerlauf_minutes']:g} min), Stichproben alle "
        f"{p['dauerlauf_intervall_s']:g} s, Endprüfung {d['beruhigung']['gebraucht_s']} s von höchstens "
        f"{d['beruhigung']['hoechstens_s']:g} s, Lauf gesamt {d['dauer_gesamt_s']} s",
        f"- Netz: LLM_MODE={netz.get('llm_mode', '–')}, TIME_FACTOR={netz.get('time_factor', '–')}, "
        f"CASES_PER_HOUR={netz.get('cases_per_hour', '–')}, Grenze Lebenszeichen {netz.get('stale_after_s', '–')} s, "
        f"BACKPRESSURE_MAX_LEN={netz.get('backpressure_max_len', '–')} (Einstellungen des Prozesses, der beobachtet)",
        f"- Vorbedingung: {d['vorbedingung']}",
        f"- Gemessene Einspeisung im Fenster: {d['faelle']['gemessene_einspeisung_je_stunde_im_fenster']} Fälle/h "
        f"({d['faelle']['davon_im_fenster']} Fälle)",
        "",
        "## Prüfungen",
        "",
        "| Nr. | Prüfung | Urteil |",
        "|---|---|---|",
    ]
    z += [f"| {pr['nr']} | {pr['name']} | {_urteil(pr['bestanden'])} |" for pr in d["pruefungen"]]
    z += ["", "## Zahlen je Playbook", ""]
    z += [
        "Fälle, die im Lauf angelegt wurden (Fenster und Endprüfung), mit ihrem Zustand am Ende. „erreicht“ zählt die "
        "Fälle im erwarteten Ende oder gültigen Wartezustand.",
        "",
        "| Playbook | erwartet | neu | erreicht | Zustände am Ende |",
        "|---|---|---|---|---|",
    ]
    for pb in PLAYBOOKS:
        e = d["playbooks"].get(pb) or {"neu": 0, "erreicht": 0, "zustaende": {}}
        zustaende = ", ".join(f"{k}: {v}" for k, v in e["zustaende"].items()) or "–"
        z.append(
            f"| {pb} | {' oder '.join(ERWARTETES_ENDE[pb])} | {e['neu']} | {e['erreicht']} | {zustaende} |"
        )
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
    proben = d["stichproben"]
    gezeigt = verdichte(proben)
    z += [
        "",
        "## Stichproben",
        "",
        f"{len(gezeigt)} von {len(proben)} Stichproben gezeigt (gleichmäßig verteilt, erste und letzte immer); alle "
        "stehen im JSON. Neue Fälle seit Beginn je Playbook: T Termin, Ü Überweisung, A Arztbrief, R Abrechnung. "
        "Rückstau: Summe über die Agenten-Streams (nicht zugestellt plus unbestätigt), dazu der größte einzelne.",
        "",
        "| t (s) | Zeit (UTC) | Agenten | Rückstau Summe / größter | Engine | zurückgestellt | neue Fälle | offen | "
        "Dead Letter | Neustarts | Eskalationen | Pause / Rückstau über Grenze | simulierte Kosten (USD) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in gezeigt:
        q = s["queues"]
        groesster = f"{q['groesster_rueckstau']} ({q['groesster_agent']})" if q["groesster_agent"] else "0"
        pause = "Pause" if s["einspeisepause_bis"] else "–"
        pause += " / ja" if s["rueckstau"] else " / nein"
        z.append(
            f"| {s['t']} | {s['zeit'][11:19]} | {s['agenten_frisch']}/{s['agenten_erwartet']} | "
            f"{q['summe_agenten']} / {groesster} | {q['ereignisse_engine']} | {q['zurueckgestellt']} | "
            f"{_neu_kurz(s['faelle_neu_je_playbook'])} | {s['faelle_offen_gesamt']} | {s['dead_letter']} | "
            f"{s['neustarts_watchdog']} | {s['eskalationen']} | {pause} | {s['simulierte_kosten_usd']} |"
        )
    z += ["", "Über alle Stichproben:", ""]
    z += _zeilen(d["stichproben_zusammenfassung"])
    z += ["", "## Einspeisepause des Orchestrators", ""]
    if d["einspeisepausen"]:
        z += ["Gesehen (nur gelesen, nie verändert):", ""]
        z += [f"- gesehen {e['gesehen']}, wirkt bis {e['bis']}" for e in d["einspeisepausen"]]
    else:
        z.append("In keiner Stichprobe wirkte eine Einspeisepause.")
    z += ["", "## Betrieb (kein Bestehenskriterium außer Dead Letter)", ""]
    z += _zeilen(d["betrieb"])
    z += ["", "## Fälle", ""]
    z += _zeilen(d["faelle"])
    z += [
        "",
        "## Was die Prüfungen genau fragen",
        "",
        "1. bis 4. sind die Prüfungen des Chaos-Tests (`src/chaos/pruefungen.py`, Bedeutung im Chaos-Bericht). "
        "Bezugspunkt ist hier der Beginn des Laufs: Wo die Zahlen von „Störungen“ sprechen, ist der Beginn des "
        "Fensters gemeint. Prüfung 4: Jeder Fall, der bei Beginn offen war, hat sich seitdem bewegt oder wartet "
        "erklärt; kein offener Fall steht länger als `stillstand_ab_s` unverändert; mindestens "
        f"{d['beruhigung'].get('mindestens_neu_regulaer_beendet', '–')} im Lauf angelegte Fälle sind regulär beendet.",
        "5. Jedes der vier Playbooks hat im Lauf angelegte Fälle, und mindestens einer davon hat das erwartete Ende "
        "erreicht: Termin `abgeschlossen`; Überweisung `abgeschlossen` oder nach dem (Mock-)Versand wartend "
        "(`laeuft` mit gespeichertem Versandergebnis `versendet: true`); Arztbrief und Abrechnung "
        "`wartet_auf_freigabe`. Eskalierte Fälle zählen nicht als erreicht, sind aber kein Fehler; ihre Zahl steht "
        "bei der Prüfung.",
        "6. Kein Eintrag in `dead_letter` seit Beginn des Laufs.",
        "7. Alle Modellaufrufe seit Beginn im Mock (mindestens einer), keine Freigabe durch einen Menschen im Lauf "
        "entschieden. Kosten sind kein Kriterium: Der Mock bucht simulierte Kosten nach `config/preise.yaml` "
        "(Modelle `mock-*`), es fließt kein Geld.",
        "",
        "Die Endprüfung wiederholt 1, 2, 4 und 5, bis alle bestehen (mindestens zwei Beobachtungen) oder die "
        "Beruhigungszeit vorbei ist; 3, 6 und 7 folgen danach einmal.",
        "",
        "## Was dieser Lauf nicht zeigt",
        "",
    ]
    z += [f"- {g}" for g in d["nicht_gezeigt"]]
    return "\n".join(z) + "\n"


def schreibe(d: dict[str, Any], ordner: str, name: str = NAME) -> tuple[Path, Path]:
    ziel = Path(ordner)
    ziel.mkdir(parents=True, exist_ok=True)
    pfad_json, pfad_md = ziel / f"{name}.json", ziel / f"{name}.md"
    pfad_json.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pfad_md.write_text(als_markdown(d), encoding="utf-8")
    return pfad_md, pfad_json
