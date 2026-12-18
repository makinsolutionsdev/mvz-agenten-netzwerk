"""Namens- und PII-Scan B37 (Phase 5).

Aufruf im Repo-Wurzelordner:  python3 docs/pruefung/phase5/b37/namen_scan.py <pfad-zu-redact.local>
Liest die lokalen Schwärzungsmuster (eine Zeile je Muster, '#' = Kommentar), gibt sie NIE aus, und meldet nur
Zahlen je Bereich/Datei. Werte (E-Mails, Pfade, Identitäten) werden nur ausgegeben, wenn sie auf KEIN
Schwärzungsmuster passen; sonst erscheint „[passt auf Schwärzungsmuster]“.
"""

from __future__ import annotations

import collections
import re
import subprocess
import sys


def lade_muster(pfad: str) -> list[re.Pattern]:
    muster = []
    with open(pfad, encoding="utf-8") as f:
        for zeile in f:
            z = zeile.strip()
            if not z or z.startswith("#"):
                continue
            try:
                muster.append(re.compile(z, re.IGNORECASE))
            except re.error:
                muster.append(re.compile(re.escape(z), re.IGNORECASE))
    return muster


def zaehle(text: str, muster: list[re.Pattern]) -> int:
    return sum(len(m.findall(text)) for m in muster)


def passt(wert: str, muster: list[re.Pattern]) -> bool:
    return any(m.search(wert) for m in muster)


def zeige(wert: str, muster) -> str:
    return "[passt auf Schwärzungsmuster]" if passt(wert, muster) else wert


EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
TELEFON = re.compile(r"(?<![\w.])(?:\+49|0049|0)[1-9]\d{1,4}[ /\-]?\d{3,8}(?:[ \-]?\d{1,5})?(?![\w.])")
NUTZERPFAD = re.compile(r"(/Users/|/home/|[A-Za-z]:\\\\?Users\\\\?)([A-Za-z0-9._\-]+)")
HOST = re.compile(
    r"\b[A-Za-z0-9\-]+(?:s-)?(?:MacBook|MBP|iMac)[A-Za-z0-9\-]*\b|\b[A-Za-z0-9\-]+\.local\b|\b[A-Za-z0-9\-]+\.fritz\.box\b"
)


def dateien() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        check=True,
    ).stdout
    return [p for p in out.decode().split("\0") if p]


def lies(p: str) -> str:
    try:
        with open(p, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except (IsADirectoryError, FileNotFoundError):
        return ""


def main() -> int:
    muster = lade_muster(sys.argv[1])
    print(f"Schwärzungsmuster geladen: {len(muster)} (Inhalt wird nicht ausgegeben)")
    alle = dateien()
    bereiche = {
        "session-logs": [p for p in alle if p.startswith("docs/session-logs/")],
        "dev-activity": [p for p in alle if p == "docs/dev-activity.jsonl"],
    }
    bereiche["arbeitsbaum_rest"] = [
        p for p in alle if p not in bereiche["session-logs"] and p not in bereiche["dev-activity"]
    ]

    print("\n== A. Treffer der Schwärzungsmuster je Bereich (nur Zahlen)")
    for name, ps in bereiche.items():
        gesamt = 0
        je_datei = {}
        for p in ps:
            n = zaehle(lies(p), muster)
            if n:
                je_datei[p] = n
                gesamt += n
        print(f"  {name}: {len(ps)} Dateien, Treffer gesamt {gesamt}, Dateien mit Treffern {len(je_datei)}")
        for p, n in sorted(je_datei.items()):
            print(f"     {n:5}  {p}")

    print("\n== B. Treffer der Schwärzungsmuster in der Historie (hinzugefügte Zeilen, alle Refs)")
    proc = subprocess.Popen(
        ["git", "log", "-p", "--all", "--no-color", "--format=COMMIT %h"], stdout=subprocess.PIPE
    )
    hist = collections.Counter()
    datei = ""
    for roh in proc.stdout:
        z = roh.decode("utf-8", "replace")
        if z.startswith("+++ b/"):
            datei = z[6:].strip()
        elif z.startswith("+") and not z.startswith("+++"):
            n = zaehle(z, muster)
            if n:
                hist[datei] += n
    proc.wait()
    print(f"  Treffer gesamt {sum(hist.values())} in {len(hist)} Dateipfaden")
    for p, n in sorted(hist.items()):
        print(f"     {n:5}  {p}")

    print("\n== C. Git-Identitäten (Autor/Committer, alle Refs), gezählt")
    out = subprocess.run(
        ["git", "log", "--all", "--format=%an|%ae|%cn|%ce"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    ident = collections.Counter()
    for z in out:
        an, ae, cn, ce = z.split("|")
        ident[("autor", an, ae)] += 1
        ident[("committer", cn, ce)] += 1
    for (rolle, n, e), k in sorted(ident.items()):
        print(f"  {k:5} {rolle:9} {zeige(n, muster)} <{zeige(e, muster)}>")
    # Commit-Nachrichten (Trailer, Signaturen)
    msgs = subprocess.run(
        ["git", "log", "--all", "--format=%B"], capture_output=True, text=True, check=True
    ).stdout
    print(f"  Schwärzungsmuster in Commit-Nachrichten: {zaehle(msgs, muster)}")
    tags = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname) %(taggername) %(taggeremail)"],
        capture_output=True,
        text=True,
    ).stdout
    print(f"  Schwärzungsmuster in Ref-Namen/Taggern: {zaehle(tags, muster)}")

    print("\n== D. E-Mail, Telefon, Nutzerpfade, Hostnamen in versionierten Dateien")
    emails = collections.Counter()
    tel = collections.defaultdict(list)
    pfade = collections.Counter()
    hosts = collections.Counter()
    for p in alle:
        t = lies(p)
        for m in EMAIL.finditer(t):
            emails[
                (
                    zeige(m.group(0).split("@", 1)[1], muster),
                    p.split("/")[0] if not p.startswith("docs/session-logs") else "docs/session-logs",
                )
            ] += 1
        for m in TELEFON.finditer(t):
            tel[p].append(m.group(0))
        for m in NUTZERPFAD.finditer(t):
            pfade[
                (
                    m.group(1),
                    zeige(m.group(2), muster),
                    p if not p.startswith("docs/session-logs") else "docs/session-logs/*",
                )
            ] += 1
        for m in HOST.finditer(t):
            hosts[(zeige(m.group(0), muster), p)] += 1
    print("  E-Mail-Domains (Domain, Bereich): Anzahl")
    for k, v in sorted(emails.items()):
        print(f"     {v:5}  {k}")
    print("  Telefonartige Nummern je Datei (Anzahl, bis zu 3 Proben):")
    for p, ws in sorted(tel.items()):
        proben = [zeige(w, muster) for w in sorted(set(ws))[:3]]
        print(f"     {len(ws):5}  {p}  {proben}")
    print("  Pfade mit Benutzernamen (Präfix, Name, Datei): Anzahl")
    for k, v in sorted(pfade.items()):
        print(f"     {v:5}  {k}")
    print("  Hostnamen-artige Treffer:")
    for k, v in sorted(hosts.items()):
        print(f"     {v:5}  {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
