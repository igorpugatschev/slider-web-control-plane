"""Проверки лончера OpenCode: указанная сессия и экспорт кредов из .env."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "scripts/launch-opencode-qa.sh"

STUB = """#!/bin/sh
echo "GITLAB_TOKEN_LEN=${#GITLAB_TOKEN}"
echo "WIKI_ORG_LEN=${#YANDEX_WIKI_ORG_ID}"
echo "WIKI_TOKEN_LEN=${#YANDEX_WIKI_OAUTH_TOKEN}"
echo "ROUTER=${OPENCODE_SKILL_ROUTER}"
echo "ARGS=$*"
"""


def _make_stub(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "opencode"
    stub.write_text(STUB, encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env_file = tmp_path / ".env"
    if not env_file.exists():
        env_file.write_text(
            'gitlab_token="dummy-gitlab-token-1234567890"\n'
            "yandex_wiki_org_id=org-dummy-123\n"
            "yandex_wiki_oauth_token=dummy-wiki-token\n",
            encoding="utf-8",
        )
    bin_dir = _make_stub(tmp_path)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["OPENCODE_QA_ENV_FILE"] = str(env_file)
    env["OPENCODE_QA_TOKEN_FILE"] = str(tmp_path / "gitlab-token")
    env.pop("GITLAB_TOKEN", None)
    return subprocess.run(
        # Windows не исполняет shebang-скрипты — только через POSIX-слой (Git Bash).
        ["bash", str(LAUNCHER), *args] if os.name == "nt" else ["/bin/sh", str(LAUNCHER), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=env,
    )


def test_launcher_exports_credentials_without_values(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        'gitlab_token="dummy-gitlab-token-1234567890"\n'
        "yandex_wiki_org_id=org-dummy-123\n"
        "yandex_wiki_oauth_token=dummy-wiki-token\n",
        encoding="utf-8",
    )
    bin_dir = _make_stub(tmp_path)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["OPENCODE_QA_ENV_FILE"] = str(env_file)
    env.pop("GITLAB_TOKEN", None)

    result = subprocess.run(
        ["bash", str(LAUNCHER), "--session", "ses_user_selected"] if os.name == "nt" else ["/bin/sh", str(LAUNCHER), "--session", "ses_user_selected"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    lines = dict(line.split("=", 1) for line in result.stdout.strip().splitlines())
    assert lines["GITLAB_TOKEN_LEN"] == str(len("dummy-gitlab-token-1234567890"))
    assert lines["WIKI_ORG_LEN"] == str(len("org-dummy-123"))
    assert lines["WIKI_TOKEN_LEN"] == str(len("dummy-wiki-token"))
    assert lines["ROUTER"] == "on"


def test_launcher_warns_when_gitlab_token_absent(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("yandex_wiki_org_id=org-dummy-123\n", encoding="utf-8")
    bin_dir = _make_stub(tmp_path)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["OPENCODE_QA_ENV_FILE"] = str(env_file)
    env.pop("GITLAB_TOKEN", None)
    env.pop("gitlab_token", None)

    result = subprocess.run(
        ["bash", str(LAUNCHER), "--session", "ses_user_selected"] if os.name == "nt" else ["/bin/sh", str(LAUNCHER), "--session", "ses_user_selected"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=env,
    )
    assert result.returncode == 0
    assert "gitlab_token" in result.stderr
    assert "gitlab SSE error: Non-200 status code (401)" in result.stderr


def test_project_opencode_json_gitlab_disables_oauth_and_uses_bearer():
    config = json.loads((ROOT / "opencode.json").read_text(encoding="utf-8"))
    gitlab = config["mcp"]["gitlab"]
    assert gitlab["type"] == "remote"
    assert gitlab["url"] == "https://mcp.example.internal/gitlab"
    assert gitlab["oauth"] is False
    assert gitlab["headers"]["Authorization"] == "Bearer {file:.opencode/gitlab-token}"


def test_project_opencode_json_playwright_is_local_stdio():
    config = json.loads((ROOT / "opencode.json").read_text(encoding="utf-8"))
    playwright = config["mcp"]["playwright"]
    assert playwright["type"] == "local"
    assert playwright["command"] == ["node", "./scripts/run-opencode-project-mcp.mjs", "playwright"]


def test_launcher_rejects_missing_mode_and_model_override(tmp_path):
    for args in [[], ["--session", ""], ["--session", "ses_selected", "--model", "other"],
                 ["--model", "other"], ["--model=other"], ["--port"], ["--port", "abc"],
                 ["--only-flag"]]:
        result = _run(tmp_path, *args)
        assert result.returncode == 64, (args, result.stderr)
        assert result.stdout == ""


def test_launcher_port_mode_forwards_args(tmp_path):
    result = _run(tmp_path, "--port", "4096")
    assert result.returncode == 0, result.stderr
    lines = dict(line.split("=", 1) for line in result.stdout.strip().splitlines())
    assert lines["ARGS"] == "--port 4096"


def test_launcher_port_and_session_combined(tmp_path):
    result = _run(tmp_path, "--port", "4096", "--session", "ses_user_selected")
    assert result.returncode == 0, result.stderr
    lines = dict(line.split("=", 1) for line in result.stdout.strip().splitlines())
    assert lines["ARGS"] == "--port 4096 --session ses_user_selected"


def test_owner_selected_model_requires_exact_session(tmp_path):
    model = "ExampleOrg-Corporate/GLM-5.3-Flash"
    result = _run(tmp_path, "--session", "ses_other", "--model", model)
    assert result.returncode == 64
    result = _run(tmp_path, "--session", "ses_f03859aecffe3IN8NAToiYeV1f", "--model", model)
    assert result.returncode == 0, result.stderr


def test_controller_shortcut_pins_session_model_and_port(tmp_path):
    _run(tmp_path, "--session", "ses_setup")
    env = dict(os.environ, OPENCODE_QA_ENV_FILE=str(tmp_path / ".env"))
    env["PATH"] = f"{tmp_path / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    shortcut = ROOT / "scripts/open-opencode-controller-session.sh"
    shortcut_command = ["bash", str(shortcut)] if os.name == "nt" else [str(shortcut)]
    result = subprocess.run(shortcut_command, cwd=tmp_path, env=env, text=True, capture_output=True, encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert "ARGS=--hostname 127.0.0.1 --port 4096 --session ses_f03859aecffe3IN8NAToiYeV1f --model ExampleOrg-Corporate/GLM-5.3-Flash" in result.stdout
    rejected = subprocess.run([*shortcut_command, "--session", "ses_other"], env=env, capture_output=True)
    assert rejected.returncode == 64


def test_custom_env_syncs_only_explicit_token_target_with_private_permissions(tmp_path):
    project_token = ROOT / ".opencode/gitlab-token"
    before = project_token.read_bytes() if project_token.exists() else None
    result = _run(tmp_path, "--session", "ses_user_selected")
    assert result.returncode == 0, result.stderr
    token = tmp_path / "gitlab-token"
    assert token.read_text() == "dummy-gitlab-token-1234567890"
    if os.name != "nt":
        # На NTFS права файла определяются ACL, а не chmod/umask.
        assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert (project_token.read_bytes() if project_token.exists() else None) == before
