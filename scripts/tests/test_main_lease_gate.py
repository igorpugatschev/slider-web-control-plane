from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check-main-lease.sh"


def run_gate(repo: Path) -> subprocess.CompletedProcess[str]:
    # bash на всех платформах: на Windows .sh не исполняется напрямую.
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _init_repo(path: Path, branch: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", branch)
    (path / "file.txt").write_text("fixture\n", encoding="utf-8")
    _git(path, "add", "file.txt")
    _git(
        path,
        "-c",
        "user.name=gate-test",
        "-c",
        "user.email=gate@example.test",
        "commit",
        "-m",
        "fixture",
    )
    return path


def _claim(repo: Path, writer: str) -> None:
    owner = repo / ".reports/main-lease/owner"
    owner.parent.mkdir(parents=True, exist_ok=True)
    owner.write_text(writer, encoding="utf-8")


def test_gate_script_is_executable_in_git_and_worktree() -> None:
    relative = SCRIPT.relative_to(ROOT)
    indexed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-s", "--", str(relative)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert indexed.startswith("100755 "), indexed
    if os.name != "nt":
        assert SCRIPT.stat().st_mode & stat.S_IXUSR


def test_main_commit_without_lease_is_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo", "main")

    result = run_gate(repo)

    assert result.returncode == 1, result.stderr
    assert "MAIN LEASE GATE BLOCKED" in result.stderr
    assert "main-claim" in result.stderr


def test_main_commit_with_held_lease_passes(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo", "main")
    _claim(repo, "qa-pc")

    result = run_gate(repo)

    assert result.returncode == 0, result.stderr
    assert "qa-pc" in result.stdout


def test_non_main_branch_does_not_require_lease(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo", "writers/qa-pc1")
    _claim(repo, "someone-else")

    result = run_gate(repo)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
