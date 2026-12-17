#!/usr/bin/env python3
"""PostToolUse auf Edit|Write: ruff über die geänderte Python-Datei laufen lassen.

Behebt Automatisches (--fix, format). Bleiben Befunde, geht Exit 2 mit den Befunden an Claude.
Findet ruff im PATH oder in der .venv des Haupt-Checkouts (auch aus einem Git-Worktree heraus).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys


def main_checkout(start: str) -> str | None:
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=start,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except Exception:
        return None
    return os.path.dirname(common) if common else None


def find_ruff(file_dir: str) -> str | None:
    found = shutil.which("ruff")
    if found:
        return found
    root = main_checkout(file_dir)
    if root:
        candidate = os.path.join(root, ".venv", "bin", "ruff")
        if os.path.exists(candidate):
            return candidate
    return None


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tin = data.get("tool_input") or {}
    resp = data.get("tool_response") or {}
    path = (resp.get("filePath") if isinstance(resp, dict) else None) or tin.get("file_path")
    if not isinstance(path, str) or not path.endswith(".py") or not os.path.exists(path):
        sys.exit(0)
    ruff = find_ruff(os.path.dirname(path))
    if not ruff:
        sys.stderr.write("ruff nicht gefunden (make setup ausführen); Prüfung übersprungen.\n")
        sys.exit(0)
    cwd = os.path.dirname(path)
    subprocess.run([ruff, "check", "--fix", "-q", path], cwd=cwd, capture_output=True, text=True)
    subprocess.run([ruff, "format", "-q", path], cwd=cwd, capture_output=True, text=True)
    result = subprocess.run([ruff, "check", "-q", path], cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write("ruff meldet Befunde, bitte beheben:\n" + (result.stdout or result.stderr)[:3000])
        sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
