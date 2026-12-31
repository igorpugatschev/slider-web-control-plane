#!/usr/bin/env python3
"""Запрет API/DB-подготовки новых Editor UI/E2E fixtures до браузерного runtime."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path


POLICY = "EDITOR_UI_FIXTURE_MUST_BE_CREATED_THROUGH_UI"
FORBIDDEN_FIXTURE_SYMBOLS = {"create_disposable_presentation"}
WRITE_CALLS = {"authorized_post", "post", "request"}
SQL_CALLS = {"execute", "executemany"}


class FixtureProvenanceBlocked(ValueError):
    """Changed UI scope violates the Editor fixture-provenance contract."""

    def __init__(self, reason, violations):
        super().__init__(reason)
        self.reason = reason
        self.violations = violations


def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise FixtureProvenanceBlocked(
            "FIXTURE_PROVENANCE_BASE_UNAVAILABLE",
            [],
        )
    return result.stdout


def within(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise FixtureProvenanceBlocked("FIXTURE_PROVENANCE_PATH_INVALID", [])
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise FixtureProvenanceBlocked("FIXTURE_PROVENANCE_PATH_INVALID", [])
    return path


def changed_python_paths(root):
    base = git(root, "rev-parse", "origin/main").strip()
    tracked = git(root, "diff", "--name-only", "-z", base, "--").split("\0")
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return base, {
        value
        for value in tracked + untracked
        if value.endswith(".py") and value.startswith("tests/ui/")
    }


def imported_paths(root, relative, tree):
    package = list(Path(relative).parts[:-1])
    result = set()
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [alias.name.split(".") for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            prefix = package[: len(package) - node.level + 1] if node.level else []
            base = prefix + (node.module.split(".") if node.module else [])
            modules = [base] + [base + alias.name.split(".") for alias in node.names]
        for module in modules:
            for candidate in (
                Path(*module).with_suffix(".py"),
                Path(*module) / "__init__.py",
            ):
                path = within(root, candidate.as_posix())
                if path.is_file() and candidate.as_posix().startswith("tests/ui/"):
                    result.add(candidate.as_posix())
    return result


def changed_dependency_scope(root, targets, changed):
    pending = [
        Path(target.split("::", 1)[0]).as_posix()
        for target in targets
        if isinstance(target, str)
        and target.split("::", 1)[0].startswith("tests/ui/")
        and target.split("::", 1)[0].endswith(".py")
    ]
    if not pending:
        return set()
    visited = set()
    while pending:
        relative = pending.pop()
        if relative in visited:
            continue
        path = within(root, relative)
        if not path.is_file():
            raise FixtureProvenanceBlocked("FIXTURE_PROVENANCE_SCOPE_INVALID", [])
        visited.add(relative)
        tree = ast.parse(path.read_bytes())
        pending.extend(imported_paths(root, relative, tree) - visited)
    return visited & changed


def assignments(tree):
    result = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            for target in targets:
                if isinstance(target, ast.Name):
                    result[target.id] = value
    return result


def resolved(node, values):
    if isinstance(node, ast.Name) and node.id in values:
        return resolved(values[node.id], values)
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return None


def call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def import_aliases(tree):
    aliases = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        for alias in node.names:
            aliases[alias.asname or alias.name] = alias.name
    return aliases


def keyword(call, name):
    return next((item.value for item in call.keywords if item.arg == name), None)


def is_presentation_write(call, values):
    if call_name(call.func) not in WRITE_CALLS:
        return False
    arguments = [*call.args, *(item.value for item in call.keywords)]
    endpoint = any(
        isinstance(resolved(argument, values), str)
        and "/api/rest_presentation" in resolved(argument, values)
        for argument in arguments
    )
    if not endpoint:
        return False
    payload = keyword(call, "json") or keyword(call, "data")
    body = resolved(payload, values) if payload is not None else None
    return isinstance(body, dict) and str(body.get("mode", "")).lower() == "set"


def is_presentation_sql(call, values):
    if call_name(call.func) not in SQL_CALLS or not call.args:
        return False
    statement = resolved(call.args[0], values)
    return (
        isinstance(statement, str)
        and re.search(r"\b(?:INSERT|UPDATE)\b", statement, re.IGNORECASE)
        and re.search(r"\bpresentation", statement, re.IGNORECASE)
    )


def violations_for(path, relative):
    tree = ast.parse(path.read_bytes())
    aliases = import_aliases(tree)
    values = assignments(tree)
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node.func)
        original = aliases.get(name, name)
        if original in FORBIDDEN_FIXTURE_SYMBOLS:
            symbol = original
        elif is_presentation_write(node, values) or is_presentation_sql(node, values):
            symbol = name
        else:
            continue
        violations.append(
            {
                "path": relative,
                "line": node.lineno,
                "symbol": symbol,
                "policy": POLICY,
            }
        )
    return violations


def unchanged_owner_lines(root, relative, base):
    """Не расширять локальную правку на неизменённый legacy-долг в том же файле."""
    result = subprocess.run(["git", "-C", str(root), "show", f"{base}:{relative}"],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        return set()
    before = ast.parse(result.stdout)
    after = ast.parse(within(root, relative).read_bytes())
    # Смена alias или значения может изменить смысл даже неизменённого тела.
    old_values = {key: ast.dump(value) for key, value in assignments(before).items() if value is not None}
    new_values = {key: ast.dump(value) for key, value in assignments(after).items() if value is not None}
    changed_names = {key for key in old_values.keys() | new_values.keys()
                     if old_values.get(key) != new_values.get(key)}
    old_aliases, new_aliases = import_aliases(before), import_aliases(after)
    changed_names.update(key for key in old_aliases.keys() | new_aliases.keys()
                         if old_aliases.get(key) != new_aliases.get(key))
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    owners = {ast.dump(node) for node in before.body if isinstance(node, functions)}
    return {line for node in after.body if isinstance(node, functions) and ast.dump(node) in owners
            and not any(isinstance(name, ast.Name) and name.id in changed_names for name in ast.walk(node))
            for line in range(node.lineno, node.end_lineno + 1)}


def evaluate(root, targets):
    root = Path(root).resolve()
    ui_targets = [
        target
        for target in targets
        if isinstance(target, str) and target.split("::", 1)[0].startswith("tests/ui/")
    ]
    if not ui_targets:
        return {"status": "NOT_APPLICABLE", "checked_paths": []}
    base, changed = changed_python_paths(root)
    scoped = changed_dependency_scope(root, ui_targets, changed)
    if not scoped:
        return {"status": "NOT_REQUIRED", "checked_paths": []}
    violations = []
    for relative in sorted(scoped):
        unchanged = unchanged_owner_lines(root, relative, base)
        violations.extend(row for row in violations_for(within(root, relative), relative)
                          if row["line"] not in unchanged)
    if violations:
        raise FixtureProvenanceBlocked("FIXTURE_PROVENANCE_API_SETUP", violations)
    return {
        "status": "PASS",
        "base_sha": base,
        "checked_paths": sorted(scoped),
        "policy": POLICY,
    }


def main():
    try:
        request = json.load(sys.stdin)
        receipt = evaluate(request["worktree"], request["target_paths"])
    except FixtureProvenanceBlocked as error:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": error.reason,
                    "violations": error.violations,
                    "next_action": "Создавайте документ через create_ui_document; API оставьте для read-back и cleanup.",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    except (OSError, SyntaxError, ValueError, KeyError, TypeError):
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": "FIXTURE_PROVENANCE_PREFLIGHT_INVALID",
                }
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(receipt, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
