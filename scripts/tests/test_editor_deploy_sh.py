"""Деплой этапа testing обязан называть вариант: local или olddev."""

import os
import re
import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/editor-deploy.sh"
FRONTEND = "7ae762a8f28a16b5cb144ac32fcadbbdd6ee6627"
BACKEND = "9ba19848411a947157ab590e30609bee8f3c06a2"


def run(*args):
    return subprocess.run(["/bin/sh", str(SCRIPT), *args], capture_output=True,
                          text=True, env=dict(os.environ), cwd=ROOT)


def test_target_is_mandatory():
    result = run("--frontend-sha", FRONTEND)
    assert result.returncode == 64
    assert "--target local|olddev" in result.stderr
    assert "WAITING_DEPLOY" in result.stderr


def test_unknown_target_rejected():
    result = run("--target", "stage", "--frontend-sha", FRONTEND)
    assert result.returncode == 64
    assert "local или olddev" in result.stderr


def test_local_prints_plan_without_writing(tmp_path, monkeypatch):
    task_id = "contract-plan-only"
    worktree = ROOT / ".reports" / "qa-editor" / task_id
    assert not worktree.exists()
    result = run("--target", "local", "--task-id", task_id, "--frontend-sha", FRONTEND,
                 "--port", "3011")
    assert result.returncode == 0, result.stderr
    assert "deploy_target: local" in result.stdout
    assert f"local:3011-{FRONTEND[:8]}" in result.stdout
    assert "DEPLOY_PLAN" in result.stdout
    assert not worktree.exists(), "без --apply клон не создаётся"


def test_local_requires_valid_port():
    for port in ["80", "abc", "70000"]:
        result = run("--target", "local", "--frontend-sha", FRONTEND, "--port", port)
        assert result.returncode == 64, port
        assert "Порт" in result.stderr


def test_local_start_requires_apply():
    result = run("--target", "local", "--frontend-sha", FRONTEND, "--start")
    assert result.returncode == 64
    assert "--start требует --apply" in result.stderr


def test_olddev_dry_run_shows_request_without_sending():
    result = run("--target", "olddev", "--frontend-sha", FRONTEND,
                 "--backend-sha", BACKEND, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "deploy_target: olddev" in result.stdout
    assert f"frontend_commit={FRONTEND}" in result.stdout
    assert f"backend_commit={BACKEND}" in result.stdout
    assert "DEPLOY_DRY_RUN" in result.stdout


def test_documented_olddev_commands_accept_exact_candidate_without_deploy():
    for path in (
        ROOT / "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
        ROOT / ".agents/skills/slider-qa-loop/SKILL.md",
        ROOT / "docs/slider-ai/local-editor-native-stand.md",
    ):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"scripts/editor-deploy\.sh --target olddev [^`]+", text)
        assert match, f"нет команды olddev: {path}"
        command = match.group().replace("<frontend-sha>", FRONTEND).replace("<backend-sha>", BACKEND)
        result = run(*shlex.split(command)[1:], "--dry-run")
        assert result.returncode == 0, f"{path}: {result.stderr}"
        assert "DEPLOY_DRY_RUN" in result.stdout


def test_olddev_requires_backend_sha():
    result = run("--target", "olddev", "--frontend-sha", FRONTEND, "--dry-run")
    assert result.returncode == 64
    assert "--backend-sha" in result.stderr


def test_olddev_rejects_local_only_flags():
    result = run("--target", "olddev", "--frontend-sha", FRONTEND,
                 "--backend-sha", BACKEND, "--apply")
    assert result.returncode == 64
    assert "только к --target local" in result.stderr


def test_incomplete_sha_and_unknown_flag_rejected():
    assert run("--target", "local", "--frontend-sha", FRONTEND[:8]).returncode == 64
    assert run("--target", "local", "--frontend-sha", FRONTEND, "--bogus").returncode == 64


def test_help_lists_both_variants():
    result = run("--help")
    assert result.returncode == 0
    assert "--target local|olddev" in result.stderr
