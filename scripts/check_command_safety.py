#!/usr/bin/env python3
"""Whitelist-first проверка команды перед выполнением агентом.

Скрипт НЕ выполняет команду: он только возвращает решение в JSON.

Вызов (обязательно одной литерой-строкой в кавычках):
    ./.venv/bin/python scripts/check_command_safety.py -- "git status --short"

Коды выхода: 0 ALLOW, 2 DENY, 3 UNKNOWN.

Ограничение: оболочка разбирает метасимволы до запуска этого скрипта. Если
команда передана без кавычек (`-- git status; rm -rf /`), Guard увидит только
первую часть и не сможет предотвратить выполнение второй. Всегда передавайте
целую команду одним аргументом; для неразобранныхargv решение UNKNOWN.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import tempfile

ALLOW = "ALLOW"
DENY = "DENY"
UNKNOWN = "UNKNOWN"

EXIT_CODES = {ALLOW: 0, DENY: 2, UNKNOWN: 3}

_SHELL_META = set(";&|`$<>\n\r")
_PYTHON_DELETE = re.compile(r"\b(shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir)\s*\(")

_READ_ONLY_COMMANDS = {
    "ls", "pwd", "cat", "head", "tail", "stat", "du", "find", "rg", "grep",
    "wc", "echo", "printf", "date", "which", "true", "false",
}

_GIT_READ_SUBCOMMANDS = {
    "status", "diff", "log", "show", "rev-parse", "ls-files", "ls-remote",
    "fetch", "grep", "check-ignore", "version",
}

_GIT_FORCE_FLAGS = {"--force", "-f", "--force-with-lease"}
_GIT_DELETE_FLAGS = {"--delete", "-d", "-D"}


def _temp_roots() -> list[str]:
    roots = [os.path.realpath(tempfile.gettempdir()), "/tmp", "/private/tmp"]
    configured = os.environ.get("TMPDIR")
    if configured:
        roots.append(os.path.realpath(configured))
    return list(dict.fromkeys(roots))


def _is_temp_path(value: str) -> bool:
    path = os.path.abspath(os.path.expanduser(value))
    for root in _temp_roots():
        if path == root or path.startswith(root + os.sep):
            return True
    return False


def _decision(decision: str, reason: str) -> tuple[str, str]:
    return decision, reason


def _has_unquoted_meta(command: str) -> bool:
    single = double = escaped = False
    for char in command:
        if escaped:
            escaped = False
            continue
        if char == "\\" and not single:
            escaped = True
            continue
        if char == "'" and not double:
            single = not single
            continue
        if char == '"' and not single:
            double = not double
            continue
        if single:
            continue
        if char in _SHELL_META or (double and char == "$"):
            return True
    return False


def _git_subcommand(tokens: list[str]) -> str | None:
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        if tokens[index] in {"-C", "--git-dir", "--work-tree", "-c"}:
            index += 2
        elif tokens[index].startswith("--git-dir=") or tokens[index].startswith("--work-tree="):
            index += 1
        else:
            return None
    return tokens[index] if index < len(tokens) else None


def _check_git(tokens: list[str]) -> tuple[str, str] | None:
    sub = _git_subcommand(tokens)
    rest = tokens[2:]
    joined = " ".join(tokens)

    if sub == "reset":
        return _decision(DENY, "git reset меняет индекс и/или рабочее дерево")
    if sub == "clean":
        return _decision(DENY, "git clean удаляет неотслеживаемые файлы")
    if sub == "restore":
        return _decision(DENY, "git restore перезаписывает рабочее дерево")
    if sub == "checkout" and ("--" in rest or any(f in rest for f in _GIT_FORCE_FLAGS)):
        return _decision(DENY, "git checkout перезаписывает рабочее дерево")
    if sub == "branch" and any(f in rest for f in _GIT_DELETE_FLAGS):
        return _decision(DENY, "git branch удаляет ветку")
    if sub == "worktree":
        if len(rest) >= 1 and rest[0] in {"remove", "prune"}:
            return _decision(DENY, "git worktree remove/prune удаляет рабочее дерево")
        if len(rest) >= 1 and rest[0] == "list":
            return _decision(ALLOW, "git worktree list — чтение")
        return _decision(UNKNOWN, "неизвестная операция git worktree")
    if sub == "stash" and rest[:1] in (["drop"], ["clear"]):
        return _decision(DENY, "git stash drop/clear удаляет сохранённые изменения")
    if sub == "push":
        if any(flag in rest for flag in _GIT_FORCE_FLAGS | _GIT_DELETE_FLAGS):
            return _decision(DENY, "force-push или удаление remote-ветки")
        if any(token.startswith("+") for token in rest):
            return _decision(DENY, "force-push через refspec '+'")
        return _decision(UNKNOWN, "git push меняет remote и требует явного разрешения")
    if sub == "branch" and rest[:1] in (["-a"], ["--list"], ["--show-current"]):
        return _decision(ALLOW, "перечисление веток — чтение")
    if sub in _GIT_READ_SUBCOMMANDS:
        return _decision(ALLOW, f"git {sub} — чтение")
    return None


def _check_destructive(tokens: list[str], command: str) -> tuple[str, str] | None:
    first = tokens[0]
    if first in {"rm", "rmdir", "unlink", "shred"}:
        targets = [token for token in tokens[1:] if not token.startswith("-")]
        if not targets:
            return _decision(DENY, f"{first} без targets")
        if all(_is_temp_path(target) for target in targets):
            return _decision(ALLOW, f"{first} только внутри временного каталога")
        return _decision(DENY, f"{first} вне временного каталога")
    if first in {"dd", "mkfs", "mkfs.ext4", "wipefs", "shutdown", "halt"}:
        return _decision(DENY, f"{first} деструктивная команда")
    if first == "chmod" and any(token in {"-R", "--recursive"} for token in tokens[1:]):
        return _decision(UNKNOWN, "рекурсивная смена прав требует явного разрешения")
    if _PYTHON_DELETE.search(command):
        return _decision(DENY, "Python-вызов удаляет файлы или каталоги")
    if first == "git":
        return _check_git(tokens)
    return None


def _check_allowed(tokens: list[str]) -> tuple[str, str] | None:
    first = tokens[0]
    if first in _READ_ONLY_COMMANDS:
        return _decision(ALLOW, f"{first} — чтение")
    if first == "git":
        return _check_git(tokens)
    if first in {"./.venv/bin/python", "python", "python3"}:
        rest = tokens[1:]
        if rest[:2] == ["-m", "pytest"]:
            return _decision(ALLOW, "pytest — тестовый прогон")
        if rest and rest[0].startswith("scripts/check_") and (
            "--check" in rest or "--dry-run" in rest
        ):
            return _decision(ALLOW, "read-only проверка репозитория")
    if first == "node" and len(tokens) > 1:
        script = tokens[1]
        if script.startswith("scripts/check-") or script == "scripts/check-codemap.js":
            return _decision(ALLOW, "read-only node-проверка")
    if first.startswith("./scripts/check-") and "--dry-run" in tokens:
        return _decision(ALLOW, "shell-проверка в dry-run режиме")
    return None


def classify(command: str) -> tuple[str, str]:
    if not command.strip():
        return _decision(UNKNOWN, "пустая команда")
    if _has_unquoted_meta(command):
        return _decision(DENY, "shell-метасимволы в строке команды")
    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        return _decision(DENY, f"неуравновешенные кавычки: {exc}")
    if not tokens:
        return _decision(UNKNOWN, "не удалось разобрать команду")

    destructive = _check_destructive(tokens, command)
    if destructive is not None:
        return destructive

    allowed = _check_allowed(tokens)
    if allowed is not None:
        return allowed

    return _decision(UNKNOWN, "команда не в whitelist; требуется явное разрешение")


def main(argv: list[str] | None = None) -> int:
    parts = list(sys.argv[1:] if argv is None else argv)
    if len(parts) != 2 or parts[0] != "--":
        result = {
            "decision": UNKNOWN,
            "reason": "передайте одну команду целиком в кавычках после --",
            "command": " ".join(parts),
        }
        print(json.dumps(result, ensure_ascii=False))
        return EXIT_CODES[UNKNOWN]
    parts = parts[1:]

    decision, reason = classify(parts[0])
    print(json.dumps({
        "decision": decision,
        "reason": reason,
        "command": parts[0],
    }, ensure_ascii=False))
    return EXIT_CODES[decision]


if __name__ == "__main__":
    sys.exit(main())
