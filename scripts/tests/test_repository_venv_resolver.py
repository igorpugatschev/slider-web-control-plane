from __future__ import annotations

from pathlib import Path
import os
import subprocess


ROOT = Path(__file__).resolve().parents[2]
RESOLVER = ROOT / "scripts/resolve-venv-python.sh"


def _resolver_returned_same_file(result_stdout: str, expected: Path) -> bool:
    """Сравниваем через bash -ef: MSYS может отдать путь как /c/... или /tmp/..."""
    line = result_stdout.strip()
    if os.name != "nt":
        return line == str(expected)
    check = subprocess.run(
        ["bash", "-c", f'[ "{line}" -ef "{expected.as_posix()}" ]'],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return check.returncode == 0


def make_executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)


def run_resolver(project: Path) -> subprocess.CompletedProcess[str]:
    command = ["bash", str(RESOLVER), str(project)] if os.name == "nt" else [str(RESOLVER), str(project)]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_resolver_prefers_current_worktree_virtual_environment(tmp_path: Path) -> None:
    expected = tmp_path / ".venv/bin/python"
    make_executable(expected)

    result = run_resolver(tmp_path)

    assert result.returncode == 0, result.stderr
    assert _resolver_returned_same_file(result.stdout, expected)


def test_resolver_uses_main_repository_venv_for_linked_worktree(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    worktree = tmp_path / "worktree"
    repository.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main", str(repository)],
        check=True,
        capture_output=True,
        text=True,
    )
    (repository / "tracked.txt").write_text("fixture\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repository), "add", "tracked.txt"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "-c",
            "user.name=Codex Test",
            "-c",
            "user.email=codex@example.invalid",
            "commit",
            "-m",
            "fixture",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(repository), "worktree", "add", "-b", "test", str(worktree)],
        check=True,
        capture_output=True,
        text=True,
    )
    expected = repository / ".venv/bin/python"
    make_executable(expected)

    result = run_resolver(worktree)

    assert result.returncode == 0, result.stderr
    assert _resolver_returned_same_file(result.stdout, expected)


def test_resolver_blocks_without_repository_virtual_environment(tmp_path: Path) -> None:
    result = run_resolver(tmp_path)

    assert result.returncode == 1
    assert "VENV BLOCKED" in result.stderr
