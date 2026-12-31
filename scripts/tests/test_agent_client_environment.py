"""Общий набор клиентов: drift, идемпотентность и сохранение личных настроек."""

import importlib.util
import json
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("client_environment", ROOT / "scripts/sync-agent-client-environment.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def workspace(tmp_path):
    root, home = tmp_path / "repo", tmp_path / "home"
    root.mkdir()
    (root / "opencode.json").write_text(json.dumps({"mcp": {
        "playwright": {"type": "local", "command": ["node", "./scripts/common.mjs", "playwright"]},
        "servers": {"agent-desktop": {"type": "local", "command": ["node", "{env:HOME}/desktop.mjs", "mcp"]}},
    }}))
    (root / "opencode.jsonc").write_text(json.dumps({"mcp": {"servers": {}}}))
    source = home / ".config/opencode/skills/ub-mode"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("---\nname: ub-mode\n---\n# Личный навык\n")
    config = root / ".codex/config.toml"
    config.parent.mkdir()
    config.write_text('model = "keep-model"\n[mcp_servers.unrelated]\ncommand = "keep-command"\n')
    return root, home, config


def test_check_detects_drift_without_mutation(workspace):
    root, home, config = workspace
    original = config.read_bytes()
    report = module.synchronize(root, home, config, apply=False)
    assert report["status"] == "DRIFT"
    assert set(report["gaps"]) == {"skill:ub-mode", "codex-project-mcp"}
    assert config.read_bytes() == original
    assert not (home / ".codex").exists()


def test_apply_preserves_settings_uses_shared_launchers_and_is_idempotent(workspace):
    root, home, config = workspace
    opencode = (root / "opencode.json").read_bytes()
    assert module.synchronize(root, home, config, apply=True)["status"] == "PASS"
    parsed = tomllib.loads(config.read_text())
    assert parsed["model"] == "keep-model"
    assert parsed["mcp_servers"]["unrelated"]["command"] == "keep-command"
    assert parsed["mcp_servers"]["playwright"]["args"] == [str(root / "scripts/common.mjs"), "playwright"]
    assert parsed["mcp_servers"]["agent-desktop"]["args"] == [str(home / "desktop.mjs"), "mcp"]
    assert (home / ".codex/skills/ub-mode").is_symlink()
    assert (root / "opencode.json").read_bytes() == opencode
    original = config.read_bytes()
    backups = list(config.parent.glob("*.client-parity-backup-*"))
    assert module.synchronize(root, home, config, apply=True)["status"] == "PASS"
    assert module.synchronize(root, home, config, apply=False)["status"] == "PASS"
    assert config.read_bytes() == original
    assert list(config.parent.glob("*.client-parity-backup-*")) == backups


def test_disabled_server_never_creates_invalid_partial_codex_transport(workspace):
    root, home, config = workspace
    assert module.synchronize(root, home, config, apply=True)["status"] == "PASS"
    for name, server in tomllib.loads(config.read_text())["mcp_servers"].items():
        assert "command" in server or "url" in server, name


def test_foreign_skill_is_reported_and_never_overwritten(workspace):
    root, home, config = workspace
    target = home / ".codex/skills/ub-mode"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("Другой личный навык")
    report = module.synchronize(root, home, config, apply=True)
    assert "skill-content:ub-mode" in report["gaps"]
    assert (target / "SKILL.md").read_text() == "Другой личный навык"


def test_remote_mismatch_reports_only_server_name(workspace):
    root, home, config = workspace
    (root / "opencode.jsonc").write_text(json.dumps({"mcp": {"gitlab": {
        "type": "remote", "url": "https://expected.invalid/mcp", "headers": {"Authorization": "fixture-secret"},
    }}}))
    global_config = home / ".codex/config.toml"
    global_config.parent.mkdir(parents=True)
    global_config.write_text('[mcp_servers.gitlab]\nurl = "https://other.invalid/mcp"\n')
    report = module.synchronize(root, home, config, apply=False)
    assert "remote-endpoint:gitlab" in report["gaps"]
    assert "fixture-secret" not in json.dumps(report)
    assert "expected.invalid" not in json.dumps(report)
    assert global_config.read_text().endswith('"https://other.invalid/mcp"\n')


def test_normalizes_only_client_adapter_paths(workspace):
    root, home, config = workspace
    source = home / ".config/opencode/skills/personal-model-delegation"
    source.mkdir()
    (source / "SKILL.md").write_text("policy configs/opencode.json; .reports/opencode/")
    target = home / ".codex/skills/personal-model-delegation"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("policy configs/codex.json; .reports/codex/")
    assert module.synchronize(root, home, config, apply=True)["status"] == "PASS"


def test_malformed_command_fails_before_writes(workspace):
    root, home, config = workspace
    (root / "opencode.json").write_text(json.dumps({"mcp": {"invalid": {"type": "local", "command": "shell string"}}}))
    original = config.read_bytes()
    with pytest.raises(ValueError, match="Некорректная команда MCP"):
        module.synchronize(root, home, config, apply=True)
    assert config.read_bytes() == original
    assert not (home / ".codex").exists()
