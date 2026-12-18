"""B37: Welche Commits tragen eine Identität, die auf ein lokales Schwärzungsmuster passt? Nur Zahlen, keine Werte.

Aufruf im Repo-Wurzelordner:  python3 docs/pruefung/phase5/b37/identitaeten.py <pfad-zu-redact.local>
"""

import re
import subprocess
import sys

pats = []
with open(sys.argv[1], encoding="utf-8") as f:
    for z in f:
        z = z.strip()
        if not z or z.startswith("#"):
            continue
        try:
            pats.append(re.compile(z, re.I))
        except re.error:
            pats.append(re.compile(re.escape(z), re.I))


def hit(s: str) -> bool:
    return any(p.search(s) for p in pats)


for ref in ["main", "--all"]:
    out = subprocess.run(
        ["git", "log", ref, "--format=%h|%ad|%an|%ae|%cn|%ce", "--date=iso"], capture_output=True, text=True
    ).stdout.splitlines()
    tr = [z for z in out if hit("|".join(z.split("|")[2:6]))]
    felder = set()
    for z in tr:
        f = z.split("|")
        felder.add(
            ("an " if hit(f[2]) else "")
            + ("ae " if hit(f[3]) else "")
            + ("cn " if hit(f[4]) else "")
            + ("ce" if hit(f[5]) else "")
        )
    print(f"{ref}: Commits {len(out)}, davon mit Muster-Identität {len(tr)}; betroffene Felder {felder}")
    if tr:
        ds = sorted(z.split("|")[1] for z in tr)
        print(
            f"  Zeitraum {ds[0]} bis {ds[-1]}; ältester {tr[-1].split('|')[0]}, jüngster {tr[0].split('|')[0]}"
        )
mails = subprocess.run(
    ["git", "log", "--all", "--format=%ae"], capture_output=True, text=True
).stdout.splitlines()
doms = {e.split("@")[-1] for e in mails if hit(e)}
print(
    f"Domains der betroffenen E-Mails: {len(doms)}; davon .invalid/.example: {sum(d.endswith(('.invalid', '.example')) for d in doms)}"
)
