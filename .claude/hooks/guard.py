#!/usr/bin/env python3
"""PreToolUse-Sperre: blockiert Zugriff auf .env und Secrets sowie gefährliche Befehle.

Liest das Hook-JSON von stdin. Exit 2 blockiert den Tool-Aufruf, stderr geht an Claude.
Bewusst ohne Abhängigkeiten und lauffähig ab Python 3.9 (läuft auf dem Host).
"""

from __future__ import annotations

import json
import os
import re
import sys

SECRET_FILE = re.compile(
    r"(^|/)(\.env(\.(?!example$)[\w.-]+)?|id_rsa|id_ed25519|credentials(\.json)?|[\w.-]+\.pem|[\w.-]+\.key)$"
)
# .env als eigenes Wort in einem Befehl, aber nicht .env.example
ENV_IN_COMMAND = re.compile(r"(?<![\w.-])\.env(?!\.example)(?![\w-])")
SECRET_IN_COMMAND = re.compile(r"(id_rsa|id_ed25519|\.pem\b|\.aws/credentials|\.ssh/)")

DANGEROUS = [
    (
        re.compile(r"\brm\s+(-\w*\s+)*-\w*[rR]\w*\s+(-\w+\s+)*(/|~|\$HOME|\.\.)/?(\s|$|\*)"),
        "rekursives Löschen außerhalb des Projekts",
    ),
    (re.compile(r"\bgit\s+push\b.*(--force|-f\b)"), "git push --force"),
    (
        re.compile(r"\bgit\s+push\b"),
        "git push (nur auf ausdrückliche Anweisung des Auftraggebers, dann von Hand)",
    ),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "git reset --hard"),
    (re.compile(r"\bgit\s+clean\s+-\w*f"), "git clean -f"),
    (re.compile(r"\bsudo\b"), "sudo"),
    (re.compile(r"(curl|wget)\b[^|;]*\|\s*(ba|z)?sh\b"), "Skript aus dem Netz direkt ausführen"),
    (re.compile(r"\bchmod\s+(-R\s+)?777\b"), "chmod 777"),
    (re.compile(r"\bdocker\s+(system|volume)\s+prune\b"), "docker prune"),
    (re.compile(r"\b(mkfs|diskutil\s+erase)\w*\b"), "Datenträger formatieren"),
    (re.compile(r"\bdd\s+if="), "dd"),
    (re.compile(r"\b(printenv|env)\b\s*($|\|)"), "Umgebungsvariablen ausgeben (können Keys enthalten)"),
    (re.compile(r"ANTHROPIC_API_KEY\s*=\s*\S"), "API-Key im Befehl"),
]


def block(reason: str) -> None:
    sys.stderr.write(
        f"BLOCKIERT durch .claude/hooks/guard.py: {reason}. "
        "Secrets und .env sind tabu (CLAUDE.md, Harte Regeln). "
        "Wenn das wirklich nötig ist, den Auftraggeber fragen.\n"
    )
    sys.exit(2)


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool = data.get("tool_name", "")
    tin = data.get("tool_input") or {}

    for key in ("file_path", "path", "notebook_path"):
        value = tin.get(key)
        if isinstance(value, str) and SECRET_FILE.search(os.path.normpath(value)):
            block(f"Zugriff auf Secret-Datei {os.path.basename(value)}")

    for key in ("pattern", "glob"):
        value = tin.get(key)
        if isinstance(value, str) and tool in ("Glob", "Grep") and re.fullmatch(r"\**/?\.env\*?", value):
            block("Suche nach .env-Dateien")

    if tool == "Bash":
        cmd = tin.get("command", "") or ""
        if ENV_IN_COMMAND.search(cmd):
            block("Befehl greift auf .env zu")
        if SECRET_IN_COMMAND.search(cmd):
            block("Befehl greift auf Schlüsseldateien zu")
        for pattern, reason in DANGEROUS:
            if pattern.search(cmd):
                block(f"gefährlicher Befehl ({reason})")
    sys.exit(0)


if __name__ == "__main__":
    main()
