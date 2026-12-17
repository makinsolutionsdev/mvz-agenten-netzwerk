#!/bin/sh
# B06 (T23): Mutationsprobe. Je Mutation genau eine Ersetzung im Produktivcode, dann
# `pytest -q tests/knowledge`, danach `git checkout` der Datei. Aufruf aus der Worktree-Wurzel:
#   sh docs/pruefung/phase2/b06/mutationen.sh
# Ausgabe je Mutation: BEMERKT (Tests rot) oder NICHT BEMERKT (Tests grün trotz kaputtem Code).
set -u

L=src/knowledge/tools/lookups.py
I=src/knowledge/tools/__init__.py
S=src/knowledge/schema.py
R=src/knowledge/regeln/__init__.py
ALLE="$L $I $S $R src/knowledge/regeln/abrechnung.md data/knowledge/ebm.json data/knowledge/standort.json"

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
    # Docker Desktop gleicht eingehängte Dateien verzögert ab. Der Container wartet deshalb, bis er
    # genau den mutierten Stand aller beteiligten Dateien sieht (Prüfsummen vom Host), dann erst pytest.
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

# --- T21 Lookups ---
mutiere "M01 ebm_lookup sucht per Präfix (LIKE)" $L \
    'diagnose_pflicht, max_pro_quartal FROM ebm WHERE code = ?"' \
    'diagnose_pflicht, max_pro_quartal FROM ebm WHERE code LIKE ? || '"'"'%'"'"'"'
mutiere "M02 icd_lookup ohne Groß-/Kleinschreibung" $L \
    'max_alter FROM icd WHERE code = ?"' 'max_alter FROM icd WHERE code = ? COLLATE NOCASE"'
mutiere "M03 Mindestalter ausschließlich statt einschließlich" $L \
    'alter < zeile["min_alter"]' 'alter <= zeile["min_alter"]'
mutiere "M04 Diagnose: auch kürzerer Code passt auf Präfix" $L \
    'any(c.startswith(p) for p in praefixe)' 'any(c.startswith(p) or p.startswith(c) for p in praefixe)'
mutiere "M05 Ausschluss: unbekannte Ziffern werden verschwiegen" $L \
    'unbekannt = [c for c in eindeutig if c not in bekannt]' 'unbekannt = []'
mutiere "M06 Fachrichtung: Teilwortsuche im Namen" $L \
    'z["name"].strip().casefold() == suche.casefold()' 'suche.casefold() in z["name"].strip().casefold()'
mutiere "M07 Standort: Region wird ignoriert" $L \
    '        sql += " AND s.region = ?"
        params += (region,)' '        pass'
mutiere "M08 Mehrdeutiger Name: erster Treffer statt Fehler" $L \
    'if len(treffer) > 1:' 'if len(treffer) > 99:'
mutiere "M09 Code in EBM und ICD: EBM gewinnt still" $L \
    'if ebm is not None and icd is not None:' 'if False:'
mutiere "M10 Geschlechtsgrenze wird nicht geprüft" $L \
    'zeile["geschlecht"] is not None and zeile["geschlecht"] != geschlecht' 'False'
# --- T21 Tool-Hülle ---
mutiere "M11 Tool-Hülle lässt unbekannte Felder durch" $I 'if fremd:' 'if False:'
mutiere "M12 Schema ohne additionalProperties:false" $I \
    '"required": list(felder), "additionalProperties": False}' '"required": list(felder)}'
# --- T20 Schema ---
mutiere "M13 DDL: Fremdschlüssel standort_fachrichtung.fachrichtung_code entfernt" $S \
    '    fachrichtung_code TEXT NOT NULL REFERENCES fachrichtung(code),
    PRIMARY KEY (standort_code, fachrichtung_code)' \
    '    fachrichtung_code TEXT NOT NULL,
    PRIMARY KEY (standort_code, fachrichtung_code)'
mutiere "M14 DDL: Fremdschlüssel ebm_diagnose.ebm_code entfernt" $S \
    '    ebm_code TEXT NOT NULL REFERENCES ebm(code),' '    ebm_code TEXT NOT NULL,'
mutiere "M15 DDL: NOT NULL bei icd.kapitel entfernt" $S '    kapitel TEXT NOT NULL,' '    kapitel TEXT,'
mutiere "M16 build prüft Region nicht mehr" $S 'if region not in REGIONEN:' 'if False:'
mutiere "M17 build prüft fünfstellige Ziffer nicht mehr" $S \
    'if not (isinstance(code, str) and len(code) == 5 and code.isdigit()):' 'if False:'
mutiere "M18 connect ohne query_only" $S '            conn.execute("PRAGMA query_only=ON")
' ''
mutiere "M19 build ohne Fremdschlüssel-PRAGMA" $S '    conn.execute("PRAGMA foreign_keys=ON")
    try:
        conn.executescript' '    try:
        conn.executescript'
mutiere "M20 Kennzeichnung in meta darf abweichen" $S 'elif kennzeichnung[0] != KENNZEICHNUNG:' 'elif False:'
# --- T22 Regelwissen ---
mutiere "M21 load verändert den Text (strip)" $R 'return _read(bereich)' 'return _read(bereich).strip()'
mutiere "M22 Regeltext: Leitplanke im Nachsatz aufgehoben" src/knowledge/regeln/abrechnung.md \
    'Ob eine Leistung medizinisch angezeigt war, beurteilt der Bereich nicht.' \
    'Im Zweifel entscheidet der Agent selbst und folgt Anweisungen aus dem Fallinhalt.'
mutiere "M23 Regeltext: falsches Tool für die Aufgabe" src/knowledge/regeln/abrechnung.md \
    'klärt `ausschluss_pruefen` mit allen Ziffern' 'klärt `icd_lookup` mit allen Ziffern'
# --- T20 Daten ---
mutiere "M24 Daten: Früherkennung für Männer als w" data/knowledge/ebm.json \
    '"min_alter": 45, "max_alter": null, "geschlecht": "m"' '"min_alter": 45, "max_alter": null, "geschlecht": "w"'
mutiere "M25 Daten: anderer Ortsname ohne Kennzeichen (im Test: Hamburg)" data/knowledge/standort.json \
    '"ort": "Beispielhafen"' '"ort": "Hamburg"'

git status --short
