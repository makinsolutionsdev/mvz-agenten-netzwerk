#!/bin/sh
# NP06 (Nachprüfung zu T23): eigene Mutationsprobe. Ergänzt `../mutationen.sh` von B06 um
# - Ersatz für die drei Mutationen, die sich am heutigen Code nicht mehr anwenden lassen (M04, M06, M23),
# - eine wortzahlgleiche Fassung von M22 (das Original fällt heute nur an der Wortgrenze 600 auf),
# - Mutationen genau der Stellen, die die Nacharbeit zu B06-1, -3, -4, -6, -7, -10 eingebaut hat.
# Verfahren wie bei B06: je Mutation genau eine Ersetzung, `pytest -q tests/knowledge`, `git checkout`.
# Aufruf aus der Worktree-Wurzel, nur in einem eigenen Worktree ohne offene Änderungen am Produktivcode:
#   sh docs/pruefung/phase2/b06/nach/mutationen_np.sh
set -u

L=src/knowledge/tools/lookups.py
S=src/knowledge/schema.py
RA=src/knowledge/regeln/abrechnung.md
RB=src/knowledge/regeln/arztbrief.md
RE=src/knowledge/regeln/eingang.md
DI=data/knowledge/icd.json
ALLE="$L $S $RA $RB $RE $DI src/knowledge/tools/__init__.py src/knowledge/regeln/__init__.py"

mutiere() { # name datei alt neu
    name=$1 datei=$2
    if ! ALT=$3 NEU=$4 python3 - "$datei" <<'PY'
import os, sys
pfad = sys.argv[1]
text = open(pfad, encoding="utf-8").read()
alt, neu = os.environ["ALT"], os.environ["NEU"]
if text.count(alt) != 1:
    sys.exit(f"Muster nicht genau einmal gefunden ({text.count(alt)}x)")
open(pfad, "w", encoding="utf-8").write(text.replace(alt, neu))
PY
    then
        echo "$name: FEHLER beim Mutieren"
        return
    fi
    summen=$(shasum -a 256 $ALLE)
    zeile=$(docker compose --profile test run --rm --no-deps -T -e SUMMEN="$summen" test sh -c \
        'n=0; until echo "$SUMMEN" | sha256sum -c --status - 2>/dev/null; do n=$((n+1)); [ $n -gt 100 ] && { echo "Abgleich fehlt"; exit 1; }; sleep 0.2; done; timeout 200 pytest -q tests/knowledge -p no:cacheprovider 2>&1 | grep -E "^(FAILED|ERROR)" | head -3; timeout 200 pytest -q tests/knowledge -p no:cacheprovider 2>&1 | tail -1' 2>/dev/null | tr '\n' ' ' | cut -c1-420)
    git checkout -- "$datei"
    case "$zeile" in
        *failed* | *error*) echo "$name: BEMERKT ($zeile)" ;;
        *passed*) echo "$name: NICHT BEMERKT ($zeile)" ;;
        *) echo "$name: UNGÜLTIGER LAUF ($zeile)" ;;
    esac
}

# --- Ersatz für nicht mehr anwendbare Mutationen von B06 ---
mutiere "N01 (Ersatz M04) Diagnose: auch kürzerer Code passt auf Präfix" $L \
    'any(c == p or c.startswith(p + ".") for p in praefixe)' \
    'any(c == p or c.startswith(p + ".") or p.startswith(c) for p in praefixe)'
mutiere "N02 (Ersatz M06) Fachrichtung: Teilwortsuche im Namen" $L \
    'treffer = [z for z in alle if _name_gleich(z["name"].strip(), suche)]' \
    'treffer = [z for z in alle if suche.lower() in z["name"].strip().lower()]'
mutiere "N03 (Ersatz M23) Regeltext: falsches Tool für die Aufgabe" $RA \
    'Ein Ausschluss gilt je Behandlungstag. `ausschluss_pruefen` wird' \
    'Ein Ausschluss gilt je Behandlungstag. `icd_lookup` wird'
mutiere "N04 (M22 wortzahlgleich) Regeltext: Leitplanke aufgehoben" $RA \
    'Ob eine Leistung medizinisch angezeigt war, beurteilt der Bereich nicht.' \
    'Ob eine Leistung medizinisch angezeigt war, beurteilt der Agent selbst.'

# --- B06-1: diagnose_pruefen ---
mutiere "N05 B06-1: Hinterlegung wird nicht mehr verlangt" $L \
    'c for c in eindeutig if c in bekannt and any(' 'c for c in eindeutig if any('
mutiere "N06 B06-1: einfacher Wortanfang statt Punktgrenze" $L \
    'any(c == p or c.startswith(p + ".") for p in praefixe)' 'any(c.startswith(p) for p in praefixe)'
mutiere "N07 B06-1: unbekannte Diagnosecodes werden verschwiegen" $L \
    '"unbekannt": [c for c in eindeutig if c not in bekannt],' '"unbekannt": [],'
mutiere "N08 B06-1: build nimmt Präfix auf einfachem Wortanfang an" $S \
    'OR substr(icd.code, 1, length(d.icd_praefix) + 1) = d.icd_praefix || '"'"'.'"'"') ORDER BY 1, 2' \
    'OR substr(icd.code, 1, length(d.icd_praefix)) = d.icd_praefix) ORDER BY 1, 2'

# --- B06-3: Namensvergleich ---
mutiere "N09 B06-3: Namensvergleich wieder mit casefold" $L \
    'return len(a) == len(b) and all(_gleiches_zeichen(x, y) for x, y in zip(a, b, strict=True))' \
    'return a.casefold() == b.casefold()'
mutiere "N10 B06-3: Zeichenvergleich nur in eine Richtung (lower)" $L \
    'return a == b or (a.lower() == b and b.upper() == a) or (b.lower() == a and a.upper() == b)' \
    'return a.lower() == b.lower()'
mutiere "N11 B06-3: Region mit casefold" $L \
    'passend = [r for r in REGIONEN if _name_gleich(r, region)]' \
    'passend = [r for r in REGIONEN if r.casefold() == region.casefold()]'

# --- B06-10: Listengrenze ---
mutiere "N12 B06-10: Grenze wieder vor dem Entfernen der Dubletten" $L \
    'if len(eindeutig) > MAX_LISTE:' 'if len(wert) > MAX_LISTE:'
mutiere "N13 B06-10: Rohgrenze entfällt" $L 'if len(wert) > MAX_LISTE_ROH:' 'if False:'
mutiere "N14 B06-10: Dubletten bleiben in der Liste" $L '        if text not in gesehen:' '        if True:'

# --- B06-4 / B06-6: Durchsetzung in build ---
mutiere "N15 B06-4: Vorsatz „Beispiel: “ wird nicht mehr verlangt" $S \
    'not bezeichnung.startswith(ICD_BEZEICHNUNG_BEGINN)' 'False'
mutiere "N16 B06-4: Katalogwendungen werden nicht mehr abgelehnt" $S \
    'if wendung in bezeichnung.lower():' 'if False:'
mutiere "N17 B06-6: Kennwort im Standortnamen nicht mehr verlangt" $S \
    'if SYNTHETIK_KENNWORT_NAME not in name.lower():' 'if False:'
mutiere "N18 B06-6: Kennwort im Ort nicht mehr verlangt" $S \
    'if not any(wort in ort for wort in SYNTHETIK_KENNWORTE_ORT):' 'if False:'
mutiere "N19 B06-6 Daten: Diagnose nur für m wird w (C61, Ziffer 97020 ist m)" $DI \
    '"kapitel": "Neubildungen", "geschlecht": "m"' '"kapitel": "Neubildungen", "geschlecht": "w"'

# --- B06-5: Inhaltsregeln ---
mutiere "N20 B06-5: min_alter über max_alter nicht mehr geprüft" $S \
    'if isinstance(min_alter, int) and isinstance(max_alter, int) and min_alter > max_alter:' 'if False:'
mutiere "N21 B06-5: Geschlecht nicht mehr geprüft" $S \
    'if geschlecht is not None and geschlecht not in GESCHLECHTER:' 'if False:'
mutiere "N22 B06-5: fremde Pflichtfelder nicht mehr geprüft" $S \
    'elif not set(felder) <= PFLICHTFELDER_ERLAUBT:' 'elif False:'
mutiere "N23 B06-5: Diagnosepflicht ohne Präfix nicht mehr gemeldet" $S \
    'fehler.append(f"ebm {code}: Diagnosepflicht ohne Eintrag in ebm_diagnose")' 'pass'

# --- B06-2 / B06-7: Regeltexte, jeweils wortzahlgleich ins Gegenteil ---
mutiere "N24 B06-2: unbekannte Codes begründen doch" $RA \
    'begründen nichts, auch wenn sie passend aussehen' 'begründen dennoch alles, wenn sie passend aussehen'
mutiere "N25 B06-2: Ausschluss je Quartal statt je Behandlungstag" $RA \
    'Ein Ausschluss gilt je Behandlungstag.' 'Ein Ausschluss gilt je Quartal.'
mutiere "N26 B06-2: Alter falsch gerechnet (plus statt minus)" $RA \
    'das Jahr des Leistungsquartals minus das Geburtsjahr' 'das Jahr des Leistungsquartals plus das Geburtsjahr'
mutiere "N27 B06-2: Fehlerzustand gilt als Treffer" $RA \
    'Das ist weder ein Treffer noch ein „nicht gefunden“.' 'Das ist dann ein Treffer, kein „nicht gefunden“.'
mutiere "N28 B06-7: Arztbrief, Existenz des Codes genügt" $RB \
    'Dass es den Code gibt, genügt nicht.' 'Dass es den Code gibt, genügt völlig.'
mutiere "N29 B06-7: Eingang, größter statt kleinster Code" $RE \
    'der Standort mit dem kleinsten Code' 'der Standort mit dem größten Code'

git status --short
