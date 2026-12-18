"""B37: Agententabelle README Abschnitt 4 gegen src/agents/registry.yaml (Name, Gruppe, Art, Zweck), ohne PyYAML.

Aufruf im Repo-Wurzelordner:  python3 docs/pruefung/phase5/b37/readme_gegen_registry.py
"""

import re
import sys

reg = []
cur = None
for z in open("src/agents/registry.yaml", encoding="utf-8"):
    m = re.match(r"\s*- name:\s*(\S+)", z)
    if m:
        cur = {"name": m.group(1)}
        reg.append(cur)
        continue
    m = re.match(r"\s+(group|kind|description):\s*(.+)", z)
    if m and cur is not None:
        cur[m.group(1)] = m.group(2).strip()

text = open("README.md", encoding="utf-8").read()
abschnitt = text.split("## 4. Die 40 Agenten", 1)[1].split("## 5.", 1)[0]
zeilen = [z for z in abschnitt.splitlines() if re.match(r"\|\s*\d+\s*\|", z)]
readme = []
for z in zeilen:
    teile = [t.strip() for t in z.strip().strip("|").split("|")]
    readme.append(
        {
            "nr": teile[0],
            "name": teile[1].strip("`"),
            "group": teile[2],
            "art": teile[3],
            "zweck": teile[4],
            "warum": teile[5],
        }
    )

print(
    f"Registry: {len(reg)} Agenten; llm {sum(a['kind'] == 'llm' for a in reg)}, rule {sum(a['kind'] == 'rule' for a in reg)}"
)
print(
    f"README:   {len(readme)} Zeilen; LLM {sum(r['art'] == 'LLM' for r in readme)}, regel {sum(r['art'] == 'regel' for r in readme)}"
)
fehler = 0
rn = {a["name"]: a for a in reg}
for r in readme:
    a = rn.get(r["name"])
    if a is None:
        print("  nicht in Registry:", r["name"])
        fehler += 1
        continue
    art = "LLM" if a["kind"] == "llm" else "regel"
    for feld, soll, ist in (
        ("Gruppe", a["group"], r["group"]),
        ("Art", art, r["art"]),
        ("Zweck", a["description"], r["zweck"]),
    ):
        if soll != ist:
            print(f"  {r['name']}: {feld} README={ist!r} Registry={soll!r}")
            fehler += 1
    if not r["warum"] or r["warum"] in ("-", "–"):
        print(f"  {r['name']}: keine Trennungsbegründung")
        fehler += 1
fehlend = set(rn) - {r["name"] for r in readme}
if fehlend:
    print("  fehlt im README:", sorted(fehlend))
    fehler += len(fehlend)
dups = len(readme) - len({r["name"] for r in readme})
print(f"Doppelte Namen im README: {dups}")
print(f"Abweichungen: {fehler}")
sys.exit(1 if fehler or dups else 0)
