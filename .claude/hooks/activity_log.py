#!/usr/bin/env python3
"""Schreibt Build-Aktivität nach docs/dev-activity.jsonl im Haupt-Checkout.

Aufruf: activity_log.py <Ereignisname>. Felder: Zeit, Ereignis, Session, agent_id, agent_type,
Tool, Ziel. Ziele werden gekürzt und von Secrets, E-Mails und Heimatpfaden bereinigt.
Schlägt nie fehl (Exit 0), damit das Protokoll die Arbeit nicht blockiert.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys

REDACT = [
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"), "[KEY]"),
    (re.compile(r"\b(sk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}"), "[KEY]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password|passwort)\s*[=:]\s*\S+"), r"\1=[GESCHWÄRZT]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[E-MAIL]"),
    (re.compile(r"/Users/[^/\s\"']+"), "/Users/USER"),
    (re.compile(r"-Users-[A-Za-z0-9_]+-"), "-Users-USER-"),
]
# Der lokale Benutzername taucht auch außerhalb von Pfaden auf (z. B. in Suchmustern).
_USER = os.path.basename(os.path.expanduser("~"))
if len(_USER) >= 3:
    REDACT.append((re.compile(re.escape(_USER), re.IGNORECASE), "USER"))
# Lokale Zusatzmuster (Namensteile, Firmenkürzel): .claude/redact.local, nicht im Repo.
_LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "redact.local")
if os.path.exists(_LOCAL):
    with open(_LOCAL, encoding="utf-8") as _fh:
        for _line in _fh:
            _line = _line.strip()
            if _line and not _line.startswith("#"):
                REDACT.append((re.compile(_line, re.IGNORECASE), "[NAME]"))


def clean(text: str, limit: int = 240) -> str:
    for pattern, repl in REDACT:
        text = pattern.sub(repl, text)
    text = " ".join(text.split())
    return text[:limit]


def root_dir(cwd: str) -> str:
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if common:
            return os.path.dirname(common)
    except Exception:
        pass
    return os.environ.get("CLAUDE_PROJECT_DIR") or cwd


def target_of(tool: str, tin: dict) -> str:
    for key in (
        "file_path",
        "path",
        "notebook_path",
        "command",
        "pattern",
        "description",
        "prompt",
        "skill",
        "url",
    ):
        value = tin.get(key)
        if isinstance(value, str) and value:
            return clean(value)
    return ""


def main() -> None:
    event = sys.argv[1] if len(sys.argv) > 1 else "unbekannt"
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    cwd = data.get("cwd") or os.getcwd()
    tin = data.get("tool_input") or {}
    tool = data.get("tool_name") or ""
    record = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "event": data.get("hook_event_name") or event,
        "session_id": data.get("session_id"),
        "agent_id": data.get("agent_id"),
        "agent_type": data.get("agent_type") or tin.get("subagent_type"),
        "tool": tool or None,
        "target": target_of(tool, tin) if isinstance(tin, dict) else "",
        "worktree": clean(os.path.basename(cwd), 80),
    }
    for extra in ("task_id", "task_subject", "teammate_name"):
        if data.get(extra):
            record[extra] = clean(str(data[extra]), 120)
    try:
        path = os.path.join(root_dir(cwd), "docs", "dev-activity.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit(0)
