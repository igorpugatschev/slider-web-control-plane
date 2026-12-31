"""Нет глобальной резервации QA; короткий main-lease защищает только Git."""

import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/qa-orchestrator-lock.sh"


def run(lock_dir, *args):
    env = dict(os.environ, QA_ORCHESTRATOR_LOCK_DIR=str(lock_dir),
               QA_MAIN_LOCK_DIR=str(lock_dir.with_name("main-lease")))
    return subprocess.run(["/bin/sh", str(SCRIPT), *args], capture_output=True,
                          text=True, env=env, cwd=ROOT)


def test_parallel_tasks_ignore_legacy_owner_and_pending_without_deleting_them(tmp_path):
    lock = tmp_path / "lock"
    (lock / "build-pending").mkdir(parents=True)
    (lock / "owner").write_text("opencode")
    (lock / "meta").write_text("orchestrator=opencode\ntask=24284\n")
    before = {str(p.relative_to(lock)): p.read_bytes() for p in lock.rglob("*") if p.is_file()}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda task: run(lock, "claim", "codex", task), ["28696", "28746"]))
    for result in results:
        assert result.returncode == 0, result.stderr
        assert "DISABLED" in result.stdout
    for args in [("status",), ("begin-build", "codex", "28696"),
                 ("end-build", "codex", "28696", "build:terminal"), ("release", "codex")]:
        assert run(lock, *args).returncode == 0
    assert before == {str(p.relative_to(lock)): p.read_bytes() for p in lock.rglob("*") if p.is_file()}
    assert (lock / "build-pending").is_dir()
    assert "HELD" not in run(lock, "status").stdout


def test_no_task_lock_created_and_invalid_commands_still_fail(tmp_path):
    lock = tmp_path / "lock"
    assert run(lock, "claim", "codex", "28696").returncode == 0
    assert not lock.exists()
    assert run(lock).returncode == 64
    assert run(lock, "claim", "codex").returncode == 64
    assert run(lock, "end-build", "codex", "28696").returncode == 64


def test_main_lease_only_serializes_delivery_not_task_preparation(tmp_path):
    lock = tmp_path / "lock"
    assert run(lock, "main-claim", "codex").returncode == 0
    assert "HELD by codex" in run(lock, "main-status").stdout
    assert run(lock, "main-claim", "opencode").returncode == 1
    assert run(lock, "main-release", "opencode").returncode == 1
    assert run(lock, "claim", "opencode", "28696").returncode == 0
    assert run(lock, "main-release", "codex").returncode == 0
    assert run(lock, "main-claim", "opencode").returncode == 0
    assert run(lock, "main-release", "opencode").returncode == 0


def test_webhook_needs_exact_shas_not_global_lock_and_never_retries(tmp_path):
    curl = tmp_path / "curl"
    calls = tmp_path / "calls"
    curl.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$CURL_ARGS"\n'
                    'if [ "$CURL_FAIL" = 1 ]; then exit 28; fi\nprintf \'{"success":true}\'\n')
    curl.chmod(0o700)
    env = {k: v for k, v in os.environ.items() if k not in {"QA_LOCK_OWNER", "QA_LOCK_SCOPE"}}
    env.update(PATH=f"{tmp_path}:{env['PATH']}", CURL_ARGS=str(calls), CURL_FAIL="0")
    command = ["sh", str(ROOT / "scripts/editor-build-webhook.sh")]
    invalid = subprocess.run(command + ["short", "b" * 40], env=env, capture_output=True)
    assert invalid.returncode == 64 and not calls.exists()
    result = subprocess.run(command + ["a" * 40, "b" * 40], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "DEPLOY_REQUEST_ACCEPTED" in result.stdout
    assert f"frontend_commit={'a' * 40}&backend_commit={'b' * 40}" in calls.read_text()
    calls.unlink()
    env["CURL_FAIL"] = "1"
    failed = subprocess.run(command + ["a" * 40, "b" * 40], env=env, capture_output=True, text=True)
    assert failed.returncode == 1 and "DEPLOY_UNKNOWN" in failed.stderr
    assert calls.read_text().splitlines().count("--request") == 1
