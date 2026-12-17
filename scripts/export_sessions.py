#!/usr/bin/env python3
"""Exportiert die Claude-Code-Session-Logs dieses Projekts nach docs/session-logs/.

Quelle: ~/.claude/projects/<Projekt-Slug>*/ (Hauptsession, Subagenten, Worktree-Sessions).
Ergebnis je Session:
  - <name>.jsonl  gefilterte Rohdaten (nur Gesprächs-Einträge, nur erlaubte Felder, geschwärzt)
  - <name>.md     lesbares Protokoll (wer, wann, welches Tool, welches Ziel)
  - INDEX.md      Übersicht aller Sessions und Subagenten

Es wird nichts ungefiltert kopiert: Die Rohlogs enthalten Konto-Kennungen und technische
Metadaten, die nicht in ein öffentliches Repo gehören. Geschwärzt werden Keys, Tokens, E-Mails,
Telefonnummern, UUIDs von Konto/Organisation und der Benutzername in Pfaden.

Läuft auf dem Host (braucht ~/.claude), bewusst ohne Abhängigkeiten und ab Python 3.9.
Aufruf: python3 scripts/export_sessions.py [--source DIR] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REDACTIONS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"), "[KEY]"),
    (re.compile(r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{20,}"), "[KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}"), "[TOKEN]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "[TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "[TOKEN]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/-]{16,}=*"), r"\1 [TOKEN]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|auth[_-]?token|access[_-]?token|secret|password|passwort)(\"?\s*[=:]\s*\"?)[^\s\"',}]{6,}"
        ),
        r"\1\2[GESCHWÄRZT]",
    ),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"), "[E-MAIL]"),
    (
        re.compile(r"(?<![\w.:/-])(?:\+|00)\d{1,3}[\s/-]?\(?\d{2,5}\)?(?:[\s/-]?\d{2,}){2,4}(?![\w-])"),
        "[TELEFON]",
    ),
    (re.compile(r"(?<![\w.:/-])0\d{2,5}[\s/-]\d{3,}(?:[\s-]?\d{2,}){0,3}(?![\w.-])"), "[TELEFON]"),
    (re.compile(r"/(Users|home)/[^/\s\"'\\]+"), r"/\1/USER"),
    (re.compile(r"-Users-[A-Za-z0-9_]+-"), "-Users-USER-"),
]

KEEP_TYPES = {"user", "assistant", "system"}
MAX_RESULT_JSONL = 6000
MAX_RESULT_MD = 1200
MAX_TEXT_MD = 6000


def redact(text: str) -> str:
    for pattern, repl in REDACTIONS:
        text = pattern.sub(repl, text)
    return text


def add_local_user_redaction() -> None:
    """Der lokale Benutzername taucht auch außerhalb von Pfaden auf (z. B. in ls-Ausgaben)."""
    user = Path.home().name
    if len(user) >= 3:
        REDACTIONS.append((re.compile(re.escape(user), re.IGNORECASE), "USER"))
    # Lokale Zusatzmuster (Namensteile, Firmenkürzel): .claude/redact.local, nicht im Repo.
    local = Path(__file__).resolve().parent.parent / ".claude" / "redact.local"
    if local.exists():
        for line in local.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                REDACTIONS.append((re.compile(line, re.IGNORECASE), "[NAME]"))


def redact_obj(obj):
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list):
        return [redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    return obj


def shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n… [gekürzt, {len(text) - limit} Zeichen ausgelassen]"


def blocks_of(message: dict) -> list[dict]:
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    out = []
    for block in content or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text":
            out.append({"type": "text", "text": block.get("text", "")})
        elif kind == "tool_use":
            out.append(
                {
                    "type": "tool_use",
                    "id": block.get("id"),
                    "name": block.get("name"),
                    "input": block.get("input"),
                }
            )
        elif kind == "tool_result":
            inner = block.get("content")
            if isinstance(inner, list):
                inner = "\n".join(
                    x.get("text", "") for x in inner if isinstance(x, dict) and x.get("type") == "text"
                )
            out.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.get("tool_use_id"),
                    "is_error": bool(block.get("is_error")),
                    "content": shorten(str(inner or ""), MAX_RESULT_JSONL),
                }
            )
        # thinking und sonstige Blöcke werden bewusst nicht exportiert
    return out


def filter_record(rec: dict) -> dict | None:
    if rec.get("type") not in KEEP_TYPES:
        return None
    message = rec.get("message")
    if rec.get("type") == "system":
        text = rec.get("content")
        if not isinstance(text, str) or not text.strip():
            return None
        blocks = [{"type": "text", "text": text}]
        role = "system"
    elif isinstance(message, dict):
        blocks = blocks_of(message)
        role = message.get("role") or rec.get("type")
    else:
        return None
    if not blocks:
        return None
    # Wer spricht wirklich? Die Rohlogs führen auch Systemtexte unter der Rolle „user“.
    origin = rec.get("origin") if isinstance(rec.get("origin"), dict) else {}
    if role == "assistant":
        source = "claude"
    elif role == "system":
        source = "system"
    elif rec.get("isCompactSummary"):
        source = "zusammenfassung"
    elif origin.get("kind") == "peer":
        source = "agent"
    elif rec.get("isMeta"):
        source = "skill"
        # Mitgelieferte Skill-Anleitungen sind fremder Text und kein Teil der Arbeit: nur der Anfang.
        blocks = [
            {**b, "text": shorten(b["text"], 200) + " [Skill-Anleitung, gekürzt]"}
            if b["type"] == "text"
            else b
            for b in blocks
        ]
    elif origin.get("kind") == "human":
        source = "auftraggeber"
    else:
        source = "werkzeug"  # Tool-Ergebnisse und automatische Hinweise
    out = {
        "timestamp": rec.get("timestamp"),
        "role": role,
        "source": source,
        "uuid": rec.get("uuid"),
        "parent": rec.get("parentUuid"),
        "sidechain": bool(rec.get("isSidechain")),
        "agent_id": rec.get("agentId"),
        "model": (message or {}).get("model") if isinstance(message, dict) else None,
        "blocks": blocks,
    }
    return redact_obj(out)


def tool_target(name: str, tin) -> str:
    if not isinstance(tin, dict):
        return ""
    for key in (
        "file_path",
        "path",
        "command",
        "pattern",
        "description",
        "subagent_type",
        "skill",
        "query",
        "url",
    ):
        value = tin.get(key)
        if isinstance(value, str) and value:
            return " ".join(value.split())[:200]
    return ""


def to_markdown(title: str, records: list[dict]) -> str:
    lines = [f"# Session {title}", ""]
    tools = sum(1 for r in records for b in r["blocks"] if b["type"] == "tool_use")
    agents = sum(
        1
        for r in records
        for b in r["blocks"]
        if b["type"] == "tool_use" and b.get("name") in ("Agent", "Task")
    )
    first = next((r["timestamp"] for r in records if r.get("timestamp")), "?")
    last = next((r["timestamp"] for r in reversed(records) if r.get("timestamp")), "?")
    lines += [
        f"- Zeitraum: {first} bis {last}",
        f"- Einträge: {len(records)}, Tool-Aufrufe: {tools}, gestartete Subagenten: {agents}",
        "",
    ]
    for rec in records:
        ts = (rec.get("timestamp") or "")[11:19]
        for block in rec["blocks"]:
            kind = block["type"]
            if kind == "text":
                text = block["text"].strip()
                if not text:
                    continue
                who = {
                    "auftraggeber": "Auftraggeber",
                    "claude": "Claude",
                    "system": "System",
                    "zusammenfassung": "System (automatische Zusammenfassung des bisherigen Verlaufs)",
                    "agent": "Meldung eines Build-Agenten",
                    "skill": "System (Skill geladen)",
                    "werkzeug": "System (Hinweis)",
                }.get(rec.get("source"), rec["role"])
                lines += [f"### {ts} {who}", "", shorten(text, MAX_TEXT_MD), ""]
            elif kind == "tool_use":
                name = block.get("name") or "?"
                target = tool_target(name, block.get("input"))
                if name in ("Agent", "Task"):
                    tin = block.get("input") or {}
                    lines += [
                        f"### {ts} Subagent gestartet: {tin.get('description', '')}",
                        "",
                        f"- Typ: `{tin.get('subagent_type', 'general-purpose')}`, Isolation: `{tin.get('isolation', 'keine')}`",
                        "",
                        "<details><summary>Auftrag</summary>",
                        "",
                        "```text",
                        shorten(str(tin.get("prompt", "")), MAX_TEXT_MD),
                        "```",
                        "",
                        "</details>",
                        "",
                    ]
                else:
                    lines.append(f"- {ts} `{name}` {('→ `' + target + '`') if target else ''}")
            elif kind == "tool_result":
                body = block.get("content", "").strip()
                if block.get("is_error"):
                    lines += ["", f"  Fehler: {shorten(body, 400)}", ""]
                elif body and len(body) < MAX_RESULT_MD and "\n" not in body[:1]:
                    lines += [
                        "",
                        "  ```text",
                        "  " + shorten(body, MAX_RESULT_MD).replace("\n", "\n  "),
                        "  ```",
                        "",
                    ]
    return "\n".join(lines) + "\n"


def export_file(src: Path, out_dir: Path, name: str) -> dict | None:
    records = []
    with src.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            kept = filter_record(rec)
            if kept:
                records.append(kept)
    if not records:
        return None
    with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(json.dumps(rec, ensure_ascii=False) + "\n")
    (out_dir / f"{name}.md").write_text(to_markdown(name, records), encoding="utf-8")
    meta = src.with_suffix(".meta.json")
    task = ""
    if meta.exists():
        try:
            task = redact(str(json.loads(meta.read_text(encoding="utf-8")).get("description", "")))[:80]
        except Exception:
            task = ""
    return {
        "name": name,
        "task": task,
        "human": sum(1 for r in records if r.get("source") == "auftraggeber"),
        "entries": len(records),
        "tools": sum(1 for r in records for b in r["blocks"] if b["type"] == "tool_use"),
        "first": next((r["timestamp"] for r in records if r.get("timestamp")), ""),
        "sidechain": any(r["sidechain"] for r in records),
    }


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(repo))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", default=str(Path.home() / ".claude" / "projects"))
    parser.add_argument("--out", default=str(repo / "docs" / "session-logs"))
    args = parser.parse_args()
    add_local_user_redaction()

    base = Path(args.source)
    if not base.is_dir():
        print(f"Quelle nicht gefunden: {base}", file=sys.stderr)
        return 1
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*"):
        if old.suffix in (".md", ".jsonl"):
            old.unlink()

    index = []
    # Hauptprojekt und alle Worktree-Projekte (deren Slug mit dem Projekt-Slug beginnt)
    for project in sorted(p for p in base.iterdir() if p.is_dir() and p.name.startswith(slug)):
        suffix = project.name[len(slug) :].strip("-")
        for src in sorted(project.rglob("*.jsonl")):
            rel = src.relative_to(project).with_suffix("")
            parts = [redact(part)[:40] for part in rel.parts]
            name = "__".join(([suffix[-40:]] if suffix else ["haupt"]) + parts)
            name = re.sub(r"[^A-Za-z0-9_.-]", "-", name)
            info = export_file(src, out_dir, name)
            if info:
                index.append(info)

    index.sort(key=lambda item: item["first"])
    lines = [
        "# Session-Logs",
        "",
        "Erzeugt mit `make sessions` (scripts/export_sessions.py). Gefiltert und geschwärzt:",
        "Keys, Tokens, E-Mails, Telefonnummern, Benutzername in Pfaden. Denkblöcke und technische",
        "Metadaten der Rohlogs werden nicht exportiert.",
        "",
        "Zeiten in UTC. „Nachrichten Auftraggeber“ zählt nur, was der Mensch selbst geschrieben hat.",
        "",
        "| Beginn | Session | Art | Auftrag | Nachrichten Auftraggeber | Einträge | Tool-Aufrufe |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in index:
        kind = "Subagent" if item["sidechain"] or "subagent" in item["name"].lower() else "Lead/Session"
        lines.append(
            f"| {item['first'][:19]} | [{item['name']}]({item['name']}.md) | {kind} | {item['task'] or '–'} | {item['human']} | {item['entries']} | {item['tools']} |"
        )
    (out_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(index)} Session-Dateien nach {os.path.relpath(out_dir, repo)} exportiert.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
