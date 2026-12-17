"""Playbooks: deklarative Abläufe je Falltyp.

Ein Playbook ist eine YAML-Datei in `playbooks/`. Beim Start werden alle Playbooks gegen
`playbooks/schema.json` und gegen die Registry geprüft. Jeder Fehler verhindert den Start.

Bedingungen (`trigger`, `when`) sind kleine Ausdrücke über `case` (Falltyp und Nutzdaten) und
`results` (Ergebnisse bisheriger Schritte je Agent). Sie werden nicht mit eval ausgeführt,
sondern über einen eigenen Auswerter mit fester Menge erlaubter Sprachmittel.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from src.core.clock import parse_duration

OUTCOME_KEYS = ("on_fail", "on_reject", "on_timeout", "on_error")


class PlaybookError(Exception):
    """Ungültiges Playbook. Verhindert den Start."""


# -- Ausdrücke -----------------------------------------------------------------------------
_ALLOWED = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Subscript,
    ast.Constant,
    ast.List,
    ast.Tuple,
)
_NAMES = {"case", "results", "true", "false", "null", "True", "False", "None"}


def parse_expr(expr: str) -> ast.Expression:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise PlaybookError(f"Ausdruck nicht lesbar: {expr!r} ({exc.msg})") from exc
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise PlaybookError(f"Nicht erlaubt in Ausdruck {expr!r}: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id not in _NAMES:
            raise PlaybookError(f"Unbekannter Name in Ausdruck {expr!r}: {node.id}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise PlaybookError(f"Nicht erlaubt in Ausdruck {expr!r}: {node.attr}")
    return tree


def _get(container: Any, key: Any) -> Any:
    if isinstance(container, dict):
        return container.get(key)
    if (
        isinstance(container, (list, tuple))
        and isinstance(key, int)
        and -len(container) <= key < len(container)
    ):
        return container[key]
    return None


def _ev(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _ev(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return {"true": True, "false": False, "null": None, "True": True, "False": False, "None": None}.get(
            node.id, env.get(node.id)
        )
    if isinstance(node, ast.Attribute):
        return _get(_ev(node.value, env), node.attr)
    if isinstance(node, ast.Subscript):
        return _get(_ev(node.value, env), _ev(node.slice, env))
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_ev(item, env) for item in node.elts]
    if isinstance(node, ast.UnaryOp):
        return not _ev(node.operand, env)
    if isinstance(node, ast.BoolOp):
        values = (_ev(v, env) for v in node.values)
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.Compare):
        left = _ev(node.left, env)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = _ev(comparator, env)
            try:
                if isinstance(op, ast.Eq):
                    ok = left == right
                elif isinstance(op, ast.NotEq):
                    ok = left != right
                elif isinstance(op, ast.In):
                    ok = left in (right or [])
                elif isinstance(op, ast.NotIn):
                    ok = left not in (right or [])
                elif isinstance(op, ast.Lt):
                    ok = left < right
                elif isinstance(op, ast.LtE):
                    ok = left <= right
                elif isinstance(op, ast.Gt):
                    ok = left > right
                else:
                    ok = left >= right
            except TypeError:
                ok = False  # Vergleich mit fehlendem Wert ist falsch, kein Absturz
            if not ok:
                return False
            left = right
        return True
    raise PlaybookError(f"Nicht auswertbar: {type(node).__name__}")


def evaluate(expr: str, case: dict[str, Any], results: dict[str, Any] | None = None) -> bool:
    return bool(_ev(parse_expr(expr), {"case": case, "results": results or {}}))


# -- Modell --------------------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    index: int
    agent: str
    when: str | None = None
    timeout_s: float | None = None  # simulierte Sekunden
    handlers: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class Playbook:
    name: str
    version: int
    description: str
    trigger: str
    steps: tuple[Step, ...]
    human_review: bool = False

    def matches(self, case: dict[str, Any]) -> bool:
        return evaluate(self.trigger, case)


def case_env(case_row: dict[str, Any]) -> dict[str, Any]:
    """Sicht eines Falls für Ausdrücke: Nutzdaten plus Typ und Kennung."""
    return {**(case_row.get("payload") or {}), "type": case_row.get("type"), "id": case_row.get("case_id")}


# -- Laden und Prüfen ----------------------------------------------------------------------
def _check_handler(path: str, key: str, handler: dict[str, Any], agents: set[str], errors: list[str]) -> None:
    if "agent" in handler and handler["agent"] not in agents:
        errors.append(f"{path}: {key} verweist auf unbekannten Agenten {handler['agent']!r}")


def load_playbooks(directory: str, agents: set[str], schema_path: str | None = None) -> dict[str, Playbook]:
    """Lädt und prüft alle Playbooks. Wirft PlaybookError mit allen gefundenen Fehlern."""
    base = Path(directory)
    schema_file = Path(schema_path) if schema_path else base / "schema.json"
    validator = Draft202012Validator(json.loads(schema_file.read_text(encoding="utf-8")))
    errors: list[str] = []
    playbooks: dict[str, Playbook] = {}
    files = sorted(list(base.glob("*.yaml")) + list(base.glob("*.yml")))
    if not files:
        raise PlaybookError(f"Keine Playbooks in {base}")
    for file in files:
        try:
            raw = yaml.safe_load(file.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            errors.append(f"{file.name}: YAML nicht lesbar ({exc})")
            continue
        found = sorted(validator.iter_errors(raw), key=lambda e: list(e.absolute_path))
        if found:
            for err in found:
                where = "/".join(str(p) for p in err.absolute_path) or "(Wurzel)"
                errors.append(f"{file.name}: Schema verletzt bei {where}: {err.message}")
            continue
        name = raw["name"]
        if name != file.stem:
            errors.append(f"{file.name}: name {name!r} muss dem Dateinamen entsprechen")
        if name in playbooks:
            errors.append(f"{file.name}: Playbook-Name {name!r} doppelt")
        try:
            parse_expr(raw["trigger"])
        except PlaybookError as exc:
            errors.append(f"{file.name}: trigger: {exc}")
        steps: list[Step] = []
        for index, item in enumerate(raw["steps"]):
            where = f"{file.name}: Schritt {index} ({item['agent']})"
            if item["agent"] not in agents:
                errors.append(f"{where}: Agent steht nicht in der Registry")
            if item.get("when"):
                try:
                    parse_expr(item["when"])
                except PlaybookError as exc:
                    errors.append(f"{where}: when: {exc}")
            timeout_s = None
            if "timeout" in item:
                try:
                    timeout_s = parse_duration(item["timeout"])
                except ValueError as exc:
                    errors.append(f"{where}: {exc}")
            handlers = {key: item[key] for key in OUTCOME_KEYS if key in item}
            for key, handler in handlers.items():
                _check_handler(where, key, handler, agents, errors)
            if "on_timeout" in handlers and timeout_s is None:
                errors.append(f"{where}: on_timeout ohne timeout")
            steps.append(Step(index, item["agent"], item.get("when"), timeout_s, handlers))
        playbooks[name] = Playbook(
            name=name,
            version=raw["version"],
            description=raw.get("description", ""),
            trigger=raw["trigger"],
            steps=tuple(steps),
            human_review=bool(raw.get("human_review", False)),
        )
    if errors:
        raise PlaybookError("Playbooks ungültig, Start abgebrochen:\n- " + "\n- ".join(errors))
    return playbooks
