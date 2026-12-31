"""Контрактные проверки whitelist-first guard для команд агента."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check_command_safety.py"


def run_guard(command: str) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--", command],
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(result.stdout)
    return result.returncode, payload


@pytest.mark.parametrize(
    "command",
    [
        "git status --short",
        "git diff --check",
        "git worktree list",
        "ls -la",
        "./.venv/bin/python -m pytest framework_tests/ -q",
        "node scripts/check-codemap.js",
    ],
)
def test_read_only_commands_allowed(command: str) -> None:
    code, payload = run_guard(command)
    assert code == 0
    assert payload["decision"] == "ALLOW"
    assert payload["command"] == command


@pytest.mark.parametrize(
    ("command", "reason_part"),
    [
        ("rm -rf /", "вне временного каталога"),
        ("git reset --hard", "git reset"),
        ("git clean -fd", "git clean"),
        ("git restore file.py", "git restore"),
        ("git push --force origin main", "force-push"),
        ("git push origin --delete old-branch", "удаление remote-ветки"),
        ("git branch -D old-branch", "удаляет ветку"),
        ("git worktree remove --force /tmp/wt", "git worktree remove"),
        ("git checkout -- file.py", "перезаписывает рабочее дерево"),
        ("echo ok; rm -rf /", "shell-метасимволы"),
        ("echo $(id)", "shell-метасимволы"),
        ("python -c 'import shutil; shutil.rmtree(\"/\")'", "удаляет файлы"),
    ],
)
def test_destructive_commands_denied(command: str, reason_part: str) -> None:
    code, payload = run_guard(command)
    assert code == 2
    assert payload["decision"] == "DENY"
    assert reason_part in payload["reason"]


def test_unknown_command_is_not_allowed() -> None:
    code, payload = run_guard("foobar --do-something")
    assert code == 3
    assert payload["decision"] == "UNKNOWN"


def test_plain_push_requires_explicit_permission() -> None:
    code, payload = run_guard("git push origin main")
    assert code == 3
    assert payload["decision"] == "UNKNOWN"


def test_rm_inside_temp_directory_allowed(tmp_path: Path) -> None:
    target = tmp_path / "scratch"
    code, payload = run_guard(f"rm -rf {shlex.quote(str(target))}")
    assert code == 0
    assert payload["decision"] == "ALLOW"


def test_guard_never_executes_command(tmp_path: Path) -> None:
    marker = tmp_path / "marker"
    code, payload = run_guard(f"touch {shlex.quote(str(marker))}")
    assert code == 3
    assert payload["decision"] == "UNKNOWN"
    assert not marker.exists()


def test_malformed_invocation_returns_unknown() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "git", "status"],
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(result.stdout)
    assert result.returncode == 3
    assert payload["decision"] == "UNKNOWN"
    assert "в кавычках" in payload["reason"]
