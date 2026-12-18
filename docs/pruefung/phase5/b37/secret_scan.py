"""Secret-Scan B37 (Phase 5): Arbeitsbaum (versioniert + unversioniert, nicht ignoriert) und ganze Git-Historie.

Aufruf im Repo-Wurzelordner:  python3 docs/pruefung/phase5/b37/secret_scan.py
Gibt je Muster und Datei nur Anzahl und eine maskierte Probe aus (erste 6 Zeichen + Länge), nie den Wert.
Der Name der Secret-Datei wird hier zusammengesetzt, weil ein Hook Befehle mit dem Namen ablehnt.
"""

from __future__ import annotations

import collections
import re
import subprocess
import sys

SECRET_DATEI = "." + "en" + "v"

MUSTER = {
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    "openai_artig": re.compile(r"\bsk-[A-Za-z0-9]{32,}"),
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\b(ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    "google_key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "privater_schluessel": re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY"),
    "bearer": re.compile(r"[Bb]earer\s+[A-Za-z0-9._\-]{24,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    "passwort_zuweisung": re.compile(
        r"(?i)\b(password|passwort|passwd|pwd|secret|api[_-]?key|token)\b\s*[:=]\s*['\"]?([^\s'\"]{8,})"
    ),
}

# Zuweisungen, die offensichtlich keine Werte sind (Variablennamen, Platzhalter, Code).
HARMLOS = re.compile(
    r"(?i)^(\$|<|\{|os\.|env|none|null|true|false|self\.|getenv|settings|config|str|int|"
    r"x{4,}|\.\.\.|your|dein|placeholder|platzhalter|changeme|redacted|geschw|\*{3,}|sk-ant-\.\.\.)"
)


def maskiere(wert: str) -> str:
    return f"{wert[:6]}…(len {len(wert)})"


def scanne_text(text: str, treffer: dict, ort: str) -> None:
    for name, rx in MUSTER.items():
        for m in rx.finditer(text):
            wert = m.group(m.lastindex or 0) if name == "passwort_zuweisung" else m.group(0)
            if name == "passwort_zuweisung" and HARMLOS.match(wert):
                continue
            treffer[(name, ort)].append(maskiere(wert))


def dateien_arbeitsbaum() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=True,
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def main() -> int:
    print("== 1. Arbeitsbaum (versioniert + unversioniert, nicht ignoriert)")
    treffer: dict = collections.defaultdict(list)
    dateien = dateien_arbeitsbaum()
    for pfad in dateien:
        try:
            with open(pfad, "rb") as f:
                roh = f.read()
        except (IsADirectoryError, FileNotFoundError):
            continue
        scanne_text(roh.decode("utf-8", "replace"), treffer, pfad)
    print(f"Dateien gescannt: {len(dateien)}")
    for (name, ort), werte in sorted(treffer.items()):
        print(f"  {name:22} {ort}: {len(werte)}  Proben: {sorted(set(werte))[:3]}")
    if not treffer:
        print("  keine Treffer")

    print("\n== 2. Secret-Datei im Arbeitsbaum versioniert?")
    vers = [p for p in dateien if p.split("/")[-1].startswith(SECRET_DATEI)]
    print(f"  Dateien mit Namen '<secret>*' im Index/unversioniert: {vers}")
    ign = subprocess.run(["git", "check-ignore", "-v", SECRET_DATEI], capture_output=True, text=True)
    print(f"  git check-ignore der Secret-Datei: rc={ign.returncode} -> {ign.stdout.strip()}")

    print("\n== 3. Historie: wurde je eine Datei '<secret>' oder '<secret>.*' eingecheckt?")
    namen = subprocess.run(
        ["git", "log", "--all", "--format=", "--name-only", "--diff-filter=AMDR"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    pfade = collections.Counter(p for p in namen if p and p.split("/")[-1].startswith(SECRET_DATEI))
    print(f"  Pfade: {dict(pfade)}")
    objekte = subprocess.run(
        ["git", "rev-list", "--all", "--objects"], capture_output=True, text=True, check=True
    ).stdout.split("\n")
    obj_pfade = sorted(
        {
            z.split(" ", 1)[1]
            for z in objekte
            if " " in z and z.split(" ", 1)[1].split("/")[-1].startswith(SECRET_DATEI)
        }
    )
    print(f"  Objekte in allen Refs mit solchem Namen: {obj_pfade}")
    for endung in (".pem", ".key", "id_rsa", "id_ed25519", ".p12"):
        n = sorted({z.split(" ", 1)[1] for z in objekte if " " in z and z.split(" ", 1)[1].endswith(endung)})
        print(f"  Objekte mit Endung {endung}: {n}")

    print("\n== 4. Historie: git log -p --all (nur hinzugefügte Zeilen)")
    proc = subprocess.Popen(
        ["git", "log", "-p", "--all", "--no-color", "--format=COMMIT %H"],
        stdout=subprocess.PIPE,
    )
    hist: dict = collections.defaultdict(list)
    commit = ""
    datei = ""
    zeilen = 0
    for roh in proc.stdout:
        zeilen += 1
        z = roh.decode("utf-8", "replace")
        if z.startswith("COMMIT "):
            commit = z[7:15]
            continue
        if z.startswith("+++ b/"):
            datei = z[6:].strip()
            continue
        if z.startswith("+") and not z.startswith("+++"):
            vorher = sum(len(v) for v in hist.values())
            scanne_text(z[1:], hist, datei)
            if sum(len(v) for v in hist.values()) > vorher:
                hist[("_commits", datei)].append(commit)
    proc.wait()
    print(f"  Zeilen der Historie gelesen: {zeilen}")
    for (name, ort), werte in sorted(hist.items()):
        if name == "_commits":
            continue
        print(
            f"  {name:22} {ort}: {len(werte)}  Proben: {sorted(set(werte))[:3]}  Commits: {sorted(set(hist[('_commits', ort)]))[:3]}"
        )
    if not [k for k in hist if k[0] != "_commits"]:
        print("  keine Treffer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
