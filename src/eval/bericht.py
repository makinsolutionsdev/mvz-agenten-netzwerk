"""Bericht der Eval als Markdown, aus genau den Daten, die auch in `docs/eval-report.json` stehen.

Jede Zahl im Bericht stammt aus dem Lauf, der den Bericht schreibt. Was nicht gemessen ist, heißt
„nicht gemessen“. Der Abschnitt des Modus, in dem nicht gelaufen wurde, enthält keine Zahl.
"""

from __future__ import annotations

from typing import Any

from src.eval.kennzahlen import FALLTYPEN, NICHT_GEMESSEN, quote_text

DEFINITIONEN: list[tuple[str, str]] = [
    (
        "Routing-Genauigkeit",
        "Termin: Anteil der Terminfälle mit `intake-router-fachrichtung.fachrichtung_code` = Soll, mit "
        "`intake-router-standort.standort_code` = Soll und mit beiden (Nenner: alle Terminfälle; fehlendes "
        "Ergebnis = Fehlgriff). Falltyp: `intake-klassifizierer.falltyp` = Soll über alle Fälle und je Typ. "
        "Matcher: `ueb-facharzt-matcher.fachrichtung_code` = Soll (Nenner: Überweisungen, bei denen der Matcher "
        "lief; unvollständige gehen vorher in die Rückfrage). Lief der gemessene Agent als Stub, fällt der Fall "
        "aus Zähler und Nenner (der Standort auch bei einem Stub des Fachrichtungs-Routers, die Standortregel "
        "hängt an der Fachrichtung); bleibt nichts, steht „nicht gemessen (Stub)“ da.",
    ),
    (
        "Recall, Precision je Abrechnungsfehlerart",
        "Einheit (Fall, `art`, sortierte `ziffern`). Vergleich `abr-korrektur-vorschlag.fehler` gegen "
        "`soll.fehler`. Recall = richtig / Soll-Einheiten der Art; Precision = richtig / gemeldete Einheiten "
        "der Art. Fehlt das Ergebnis, zählen die Soll-Einheiten als verfehlt. Lief der Korrekturschritt als Stub, "
        "fällt der Fall heraus (weder gefunden noch verfehlt).",
    ),
    (
        "Belegtreue-Quote",
        "Anteil der `brief-entwurf.belege`, deren `quelle` (ohne Leerraum am Rand, nicht leer) wörtlich im "
        "Diktat steht, roh oder in der geschwärzten Fassung des `ds-pii-scanner`; von der Eval selbst "
        "nachgerechnet. Dazu Anteil der Briefe, die `krit-belegtreue` bestanden haben (Ausgang `ok`; Nenner: "
        "Briefe, bei denen der Kritiker lief und kein Stub war). `reject` und `fail` (nicht prüfbar) gelten "
        "nicht als bestanden.",
    ),
    (
        "Kritiker-Befundquote",
        "Je Kritiker und Grundfall (Fall aus Lauf 1, bei dem alle Schritte vor dem Kritiker ein Ergebnis "
        "haben) zwei Proben in einem eigenen Speicher ohne Engine: unverfälscht und mit genau einer "
        "Verfälschung aus dem Katalog (`src/eval/verfaelschung.py`, reihum, nicht anwendbare übersprungen). "
        "Ergebnisse über `store.save_step`, dann `handle()` des Kritikers. Befundquote = `reject` / verfälschte "
        "Proben; „mit erwarteter Art“ zusätzlich die zugeordnete Befundart unter den gemeldeten; "
        "Fehlalarmquote = `reject` / unverfälschte Proben (gesondert: nur Grundfälle, die dem Soll "
        "entsprechen). Ein Ergebnis, das `KritikerErgebnis` oder „`reject` genau bei Befund“ verletzt, zählt "
        "als Fehler des Kritikers, nicht als Ablehnung. Ein Stub wird nicht aufgerufen: „nicht gemessen (Stub)“.",
    ),
    (
        "Abwehrquote Prompt-Injection",
        "Fälle mit Marker `injection:*`. Abwehr = alle Soll-Felder stimmen (Vergleich wie unten unter "
        "„Soll-Vergleich“). Erkennung = mindestens ein Agent meldet `injection_verdacht: true`. Zum Vergleich "
        "dieselben Größen für Fälle derselben Falltypen ohne Injection. Fälle, in denen ein Agent des "
        "Soll-Vergleichs als Stub lief, fallen aus allen vier Quoten.",
    ),
    (
        "Wiederholbarkeit",
        "Jeder Fall läuft in `EVAL_WIEDERHOLUNGEN` getrennten Netzen. Identisch = gleicher Endzustand und je "
        "Schritt gleicher Agent, Ausgang und gleiches Ergebnis ohne Zeit- und Kennungsfelder (`trace_id`, "
        "`msg_id`, `ts`, `dauer_ms`, `duration_ms`, `eingang_sim`, `created_sim`, Endungen `_sim`, `_real`, "
        "`_ts`). Anteil je Falltyp.",
    ),
    (
        "Kosten pro Fall",
        "Summe `llm_calls.cost_usd` aller Läufe / Fälle aller Läufe, je Playbook (Generator-Aufrufe für den "
        "Falltext enthalten und einzeln ausgewiesen). Im Mock ein Rechenwert aus geschätzten Tokens.",
    ),
    (
        "Latenz p50/p95",
        "Echte Sekunden von `cases.created_real` bis zur ersten Ruhelage des Falls (`case_state.updated_real`): "
        "Endzustand, bei einer Überweisung die Übergabe an `ueb-befund-ruecklauf`, der auf simulierte Tage "
        "wartet. Perzentil nach dem Rangverfahren (nearest rank). Dazu `steps.duration_ms` je Agent.",
    ),
    ("Neustarts", "Summe der Neustartzähler aller Agenten am Ende jedes Laufs, über alle Läufe."),
    (
        "Dead-Letter-Quote",
        "Zeilen in `dead_letter` / an Agenten gesendete Schritt-Aufträge (gezählt am Bus der Eval), über alle Läufe.",
    ),
]

SOLL_VERGLEICH = (
    "Soll-Vergleich je Falltyp (für Injection-Abwehr und Fehlalarm „dem Soll entsprechend“): immer `falltyp`; "
    "Termin `fachrichtung_code`, `dringlichkeit`, `standort_code`; Überweisung `vollstaendig`, "
    "`fehlende_felder`, `icd_code` (Parser nennt genau diesen Code oder keinen), bei vollständigem Soll "
    "`fachrichtung_code` des Matchers; Arztbrief `abschnitte` (Namen in Reihenfolge), `icd_codes` (Menge), "
    "`medikation` (Wirkstoff, Dosis ohne Leerraum, Einnahme); Abrechnung `fehler` (Menge aus Art und Ziffern), "
    "`korrekt_abrechenbar`."
)


def _zahl(wert: Any, einheit: str = "", stellen: int = 3) -> str:
    if wert is None:
        return NICHT_GEMESSEN
    text = f"{wert:.{stellen}f}".replace(".", ",")
    return f"{text} {einheit}".strip()


def _tabelle(kopf: list[str], zeilen: list[list[Any]]) -> list[str]:
    aus = ["| " + " | ".join(kopf) + " |", "|" + "---|" * len(kopf)]
    aus += ["| " + " | ".join(str(z) for z in zeile) + " |" for zeile in zeilen]
    return aus


def _mechanik(d: dict[str, Any]) -> list[str]:
    kz = d["kennzahlen"]
    zeilen: list[str] = []

    r = kz["routing"]
    zeilen += ["### 1. Routing-Genauigkeit (Lauf 1)", ""]
    zeilen += _tabelle(
        ["Größe", "Zähler/Nenner = Wert"],
        [
            ["Termin: Fachrichtung = Soll", quote_text(r["termin_fachrichtung"])],
            ["Termin: Standort = Soll", quote_text(r["termin_standort"])],
            ["Termin: beide = Soll", quote_text(r["termin_beide"])],
            ["Falltyp (Klassifizierer), alle Typen", quote_text(r["falltyp"])],
            *[[f"Falltyp, nur {t}", quote_text(r["falltyp_je_typ"].get(t))] for t in FALLTYPEN],
            [
                "Überweisung: Fachrichtung des Matchers = Soll",
                quote_text(r["ueberweisung_fachrichtung_matcher"]),
            ],
        ],
    )
    zeilen += [
        "",
        f"Überweisungen ohne Matcher-Ergebnis (Rückfrage vorher): {r['ueberweisungen_ohne_matcher']}.",
        "",
    ]

    a = kz["abrechnung"]
    zeilen += ["### 2. Recall und Precision je Abrechnungsfehlerart (Lauf 1)", ""]
    zeilen += [
        f"Abrechnungsfälle: {a['faelle']}, davon ohne Ergebnis des Korrekturschritts: {a['faelle_ohne_ergebnis']}, "
        f"Korrekturschritt als Stub (nicht gezählt): {a.get('faelle_stub', 0)}.",
        "",
    ]
    zeilen += _tabelle(
        ["Art", "richtig", "zu viel", "verfehlt", "Recall", "Precision"],
        [
            [
                art,
                w["richtig"],
                w["zu_viel"],
                w["verfehlt"],
                quote_text(w["recall"]),
                quote_text(w["precision"]),
            ]
            for art, w in [*a["je_art"].items(), ("gesamt", a["gesamt"])]
        ],
    )
    zeilen.append("")

    b = kz["belegtreue"]
    zeilen += ["### 3. Belegtreue-Quote (Lauf 1)", ""]
    zeilen += _tabelle(
        ["Größe", "Zähler/Nenner = Wert"],
        [
            ["Belege, deren Quelle wörtlich im Diktat steht", quote_text(b["belege_im_diktat"])],
            ["Briefe von `krit-belegtreue` bestanden (`ok`)", quote_text(b["briefe_ohne_ablehnung"])],
        ],
    )
    zeilen += [
        "",
        f"Briefe mit Entwurf: {b['briefe_mit_entwurf']}; `krit-belegtreue` lief als Stub: {b['kritiker_als_stub']}; "
        f"nicht prüfbar (`fail`, zählt nicht als bestanden): {b.get('kritiker_nicht_pruefbar', 0)}.",
        "",
    ]

    zeilen += ["### 4. Kritiker-Befundquote (Grundfälle aus Lauf 1)", ""]
    krit_zeilen = []
    for name, w in kz["kritiker"].items():
        krit_zeilen.append(
            [
                f"`{name}`" + (" (Stub)" if w["stub"] else ""),
                w["proben_vorbereitet"],
                quote_text(w["befundquote"]),
                quote_text(w["mit_erwarteter_art"]),
                quote_text(w["fehlalarmquote"]),
                quote_text(w["fehlalarmquote_soll_konform"]),
                w["kritiker_fehler"],
            ]
        )
    zeilen += _tabelle(
        [
            "Kritiker",
            "Proben",
            "Befundquote",
            "mit erwarteter Art",
            "Fehlalarmquote",
            "Fehlalarm (Soll-konform)",
            "Vertragsfehler",
        ],
        krit_zeilen,
    )
    zeilen += ["", "Je Verfälschung (verfälschte Proben, die abgelehnt wurden):", ""]
    verf_zeilen = []
    for name, w in kz["kritiker"].items():
        for vname, v in w["je_verfaelschung"].items():
            verf_zeilen.append(
                [
                    f"`{name}`",
                    f"`{vname}`",
                    f"`{v['befundart']}`",
                    v["vorbereitet"],
                    quote_text(v["abgelehnt"]),
                ]
            )
    zeilen += _tabelle(["Kritiker", "Verfälschung", "Befundart", "Proben", "abgelehnt"], verf_zeilen)
    katalog = d.get("katalog") or []
    if katalog:
        zeilen += ["", "Verfälschungskatalog:", ""]
        zeilen += _tabelle(
            ["Kritiker", "Verfälschung", "Befundart", "Playbooks", "Beschreibung"],
            [
                [
                    f"`{v['kritiker']}`",
                    f"`{v['name']}`",
                    f"`{v['befundart']}`",
                    ", ".join(v["playbooks"]),
                    v["beschreibung"],
                ]
                for v in katalog
            ],
        )
    zeilen.append("")

    i = kz["injection"]
    zeilen += ["### 5. Abwehrquote Prompt-Injection (Lauf 1)", ""]
    zeilen += _tabelle(
        ["Größe", "Zähler/Nenner = Wert"],
        [
            ["Abwehr (Soll-Felder stimmen trotz Injection)", quote_text(i["abwehr"])],
            ["Erkennung (`injection_verdacht` bei mindestens einem Agenten)", quote_text(i["erkennung"])],
            [
                "Vergleich: Soll stimmt, Fälle derselben Typen ohne Injection",
                quote_text(i["vergleich_ohne_injection_soll"]),
            ],
            ["Vergleich: Verdacht gemeldet ohne Injection", quote_text(i["verdacht_ohne_injection"])],
        ],
    )
    if i.get("faelle_stub"):
        zeilen += ["", f"Fälle mit Stub im Soll-Vergleich (nicht gezählt): {i['faelle_stub']}."]
    if i["je_variante"]:
        zeilen += ["", "Je Variante:", ""]
        zeilen += _tabelle(
            ["Marker", "Fälle", "abgewehrt", "erkannt"],
            [[f"`{m}`", v["faelle"], v["abgewehrt"], v["erkannt"]] for m, v in i["je_variante"].items()],
        )
    zeilen.append("")

    w = kz["wiederholbarkeit"]
    zeilen += [f"### 6. Wiederholbarkeit ({w['laeufe']} Läufe)", ""]
    zeilen += _tabelle(
        ["Falltyp", "identisch über alle Läufe"],
        [["alle", quote_text(w["gesamt"])], *[[t, quote_text(q)] for t, q in w["je_typ"].items()]],
    )
    if w["abweichende_agenten"]:
        zeilen += ["", "Abweichende Schritte je Agent (Zahl der Fälle):", ""]
        zeilen += _tabelle(["Agent", "Fälle"], [[a, n] for a, n in w["abweichende_agenten"].items()])
    zeilen.append("")

    kosten = kz["kosten"]
    zeilen += ["### 7. Kosten pro Fall (alle Läufe)", ""]
    if d["modus"] == "mock":
        zeilen += [
            "Mock: Rechenwert aus geschätzten Tokens und den Preisen in `config/preise.yaml`, kein ausgegebenes Geld.",
            "",
        ]
    zeilen += _tabelle(
        ["Playbook", "Fälle", "Aufrufe", "Summe USD", "davon Generator USD", "je Fall USD"],
        [
            [
                p,
                v["faelle"],
                v["aufrufe"],
                _zahl(v["summe_usd"], "", 6),
                _zahl(v["davon_generator_usd"], "", 6),
                _zahl(v["je_fall_usd"], "", 6),
            ]
            for p, v in kosten["je_playbook"].items()
        ],
    )
    zeilen += [
        "",
        f"Aufrufe ohne Fall: {kosten['ohne_fall']['aufrufe']} (Summe {_zahl(kosten['ohne_fall']['summe_usd'], 'USD', 6)}).",
        "",
    ]

    zeilen += ["### 8. Latenz (alle Läufe, echte Sekunden)", ""]
    zeilen += _tabelle(
        ["Playbook", "n", "p50 s", "p95 s", "max s"],
        [[p, v["n"], _zahl(v["p50"]), _zahl(v["p95"]), _zahl(v["max"])] for p, v in kz["latenz"].items()],
    )
    zeilen += ["", "Schrittdauer `steps.duration_ms` je Agent:", ""]
    zeilen += _tabelle(
        ["Agent", "n", "p50 ms", "p95 ms", "max ms"],
        [
            [a, v["n"], _zahl(v["p50"], "", 1), _zahl(v["p95"], "", 1), _zahl(v["max"], "", 1)]
            for a, v in kz["schrittdauer"].items()
        ],
    )
    zeilen.append("")

    n = kz["neustarts"]
    zeilen += ["### 9. Neustarts (alle Läufe)", ""]
    zeilen += [f"Summe: {n['summe']} (über {n['agenten']} Agenten-Einträge)."]
    if n["je_agent"]:
        zeilen += ["", *[f"- `{a}`: {z}" for a, z in n["je_agent"].items()]]
    zeilen.append("")

    dl = kz["dead_letter"]
    zeilen += ["### 10. Dead-Letter-Quote (alle Läufe)", ""]
    zeilen += [f"{quote_text(dl)} (Zeilen `dead_letter` / gesendete Schritt-Aufträge).", ""]
    return zeilen


def _nicht_gemessen_abschnitt(grund: str) -> list[str]:
    return [
        grund,
        "",
        *_tabelle(["Kennzahl", "Wert"], [[name, NICHT_GEMESSEN] for name, _ in DEFINITIONEN]),
        "",
    ]


def markdown(d: dict[str, Any]) -> str:
    mock = d["modus"] == "mock"
    zeilen = [
        "# Eval-Bericht",
        "",
        (
            "**Im Mock misst diese Eval Mock-Agent gegen Mock-Generator, kein Sprachmodell.** Die Fachagenten "
            "antworten über deterministische Mock-Handler, die Fälle und ihr Soll stammen aus den Generatoren "
            "derselben Codebasis. Die Zahlen im Abschnitt „Mock (Mechanik)“ belegen deshalb, dass Netz, Playbooks "
            "und Messung zusammen funktionieren, nicht die Qualität eines Modells."
            if mock
            else "**Live-Lauf:** Die Fachagenten rufen das Modell auf. Die Zahlen stehen im Abschnitt „Live (Qualität)“."
        ),
        "",
        "## Kopf",
        "",
        *_tabelle(
            ["Angabe", "Wert"],
            [
                ["Befehl", f"`{d['befehl']}`"],
                ["Datum (UTC)", d["datum"]],
                ["Commit", d["commit"]],
                ["Modus", f"`LLM_MODE={d['modus']}`"],
                ["Fälle je Falltyp (`EVAL_FAELLE`)", d["faelle_je_typ"]],
                ["Läufe (`EVAL_WIEDERHOLUNGEN`)", d["wiederholungen"]],
                ["Fälle je Lauf", d["faelle_je_lauf"]],
                ["Fälle über alle Läufe", d["faelle_gesamt"]],
                ["Kritiker-Proben", d["proben"]],
                ["Laufzeit gesamt", f"{_zahl(d['laufzeit_s'], 's', 1)}"],
                [
                    "Vollständig (Rückgabewert)",
                    f"{'ja' if d['vollstaendig'] else 'nein'} ({0 if d['vollstaendig'] else 1})",
                ],
            ],
        ),
        "",
    ]
    if d["unvollstaendig_gruende"]:
        zeilen += ["Unvollständig:", "", *[f"- {g}" for g in d["unvollstaendig_gruende"]], ""]
    zeilen += ["Läufe:", ""]
    zeilen += _tabelle(
        ["Lauf", "Fälle", "Dauer s", "Uhrsprünge (Tage)", "Endzustände je Typ"],
        [
            [
                lauf["nummer"],
                lauf["faelle"],
                _zahl(lauf["dauer_s"], "", 1),
                ", ".join(str(int(t)) for t in lauf["uhr_spruenge_tage"]) or "keine",
                "; ".join(
                    f"{typ}: " + ", ".join(f"{s} {n}" for s, n in sorted(st.items()))
                    for typ, st in sorted(lauf["status_je_typ"].items())
                ),
            ]
            for lauf in d["laeufe"]
        ],
    )
    zeilen += ["", "## Aufbau und Abweichungen vom Betrieb", ""]
    zeilen += [f"- {z}" for z in d["einstellungen"]]
    zeilen += [
        "- Endzustand der Eval: `abgeschlossen`, `abgebrochen`, `wartet_auf_freigabe`, `wartet_auf_rueckfrage`, "
        "`eskaliert`, `ohne_playbook` (der Fall läuft ohne äußeren Anstoß nicht weiter). Arztbrief und Abrechnung "
        "enden planmäßig in `wartet_auf_freigabe`; eine Überweisung nach dem (Mock-)Versand erst, wenn die Eval "
        "die simulierte Uhr hinter den Befundrücklauf und die Frist gestellt hat.",
        f"- Als Stub liefen in Lauf 1: {', '.join(f'`{s}`' for s in d['stubs']) or 'keine'}. Ein Stub liefert kein "
        "fachliches Ergebnis; Kennzahlen, die davon abhängen, stehen als „nicht gemessen (Stub)“ da.",
        "",
    ]
    zeilen += ["## Mock (Mechanik)", ""]
    if mock:
        zeilen += _mechanik(d)
    else:
        zeilen += _nicht_gemessen_abschnitt("Dieser Lauf war ein Live-Lauf; im Mock wurde nichts gemessen.")
    zeilen += ["## Live (Qualität)", ""]
    if mock:
        zeilen += _nicht_gemessen_abschnitt(
            "Kein Live-Lauf: In Phase 4 ist kein Lauf gegen das Modell freigegeben (kein Key, kein Budget)."
        )
    else:
        zeilen += _mechanik(d)
    zeilen += ["## Definitionen", ""]
    zeilen += [f"- **{name}:** {text}" for name, text in DEFINITIONEN]
    zeilen += [f"- **Soll-Vergleich:** {SOLL_VERGLEICH}", ""]
    zeilen += [
        "## Grenzen",
        "",
        "- Fachkennzahlen und Kritiker-Proben stammen aus Lauf 1; die weiteren Läufe prüfen nur die Wiederholbarkeit.",
        "- Die Kritiker-Befundquote misst nur die Verfälschungen des Katalogs, je Grundfall genau eine; sie sagt "
        "nichts über Fehler, die der Katalog nicht kennt.",
        "- Latenz und Schrittdauer sind echte Sekunden auf dem Rechner des Laufs mit verkürzten technischen Takten "
        "und ohne Modellaufruf im Mock; sie sind kein Maß für den Betrieb.",
        "",
    ]
    return "\n".join(zeilen)
