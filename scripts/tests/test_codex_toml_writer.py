"""Контракт сохранности пользовательского TOML и атомарной записи."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import json
import tomllib

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "codex_toml_writer.py"
spec = importlib.util.spec_from_file_location("codex_toml_writer", SCRIPT)
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)
HEADER = "[mcp_servers.example]"
BLOCK = HEADER + '\ncommand = "new"\nargs = []\n'


def test_update_preserves_unknown_fields_and_ignores_fake_headers():
    original = '''# [mcp_servers.example]
note = """
[mcp_servers.example]
command = "fake"
"""
[mcp_servers.'example'] # пользовательское имя
command = "old"
args = [
  "old",
]
custom = "keep" # комментарий
[mcp_servers.example.env]
CUSTOM = "keep"
[[unrelated]]
name = "keep"
'''
    updated = writer.update_section(original, HEADER, BLOCK)
    parsed = tomllib.loads(updated)
    assert parsed["note"] == tomllib.loads(original)["note"]
    assert parsed["mcp_servers"]["example"] == {
        "command": "new", "args": [], "custom": "keep", "env": {"CUSTOM": "keep"}}
    assert 'custom = "keep" # комментарий' in updated
    assert parsed["unrelated"] == [{"name": "keep"}]
    assert writer.update_section(updated, HEADER, BLOCK) == updated


def test_replacement_keeps_managed_comments_without_copying_string_contents():
    original = HEADER + '''
command = "old#not-comment" # пояснение команды
args = [ # начало аргументов
  "https://example/#fragment", # пояснение аргумента
  ''' + "'''literal # not-comment'''" + ''',
  """multiline
# not-comment either
""",
  """quoted ending"""", # кавычка в конце
] # конец аргументов
'''
    updated = writer.update_section(original, HEADER, BLOCK)
    assert tomllib.loads(updated)["mcp_servers"]["example"] == {"command": "new", "args": []}
    for comment in ("пояснение команды", "начало аргументов", "пояснение аргумента", "кавычка в конце", "конец аргументов"):
        assert updated.count("# " + comment) == 1
    assert "not-comment" not in updated
    assert writer.update_section(updated, HEADER, BLOCK) == updated


def test_required_section_does_not_accept_comment_or_string():
    with pytest.raises(ValueError, match="Отсутствует"):
        writer.update_section('# ' + HEADER + '\nnote = "' + HEADER + '"\n',
                              HEADER, BLOCK, require_existing=True)


def test_backup_permissions_noop_and_atomic_failure(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    original = HEADER + '\ncommand = "old"\n'
    config.write_text(original)
    config.chmod(0o640)
    transform = lambda text: writer.update_section(text, HEADER, BLOCK)
    backup = writer.write_config(config, transform, backup_label="fixture-backup")
    assert backup.read_text() == original
    if os.name != "nt":
        assert config.stat().st_mode & 0o777 == 0o640
        assert backup.stat().st_mode & 0o777 == 0o640
    assert writer.write_config(config, transform, backup_label="fixture-backup") is None
    assert len(list(tmp_path.glob("*.fixture-backup-*"))) == 1
    current = config.read_bytes()

    def fail_replace(*args):
        raise OSError("ошибка атомарной замены")

    monkeypatch.setattr(writer.os, "replace", fail_replace)
    with pytest.raises(OSError, match="атомарной"):
        writer.write_config(config, lambda text: text + "# новое\n", backup_label="fixture-backup")
    assert config.read_bytes() == current
    assert not list(tmp_path.glob(".config.toml.*"))


def test_invalid_toml_and_missing_file_do_not_write(tmp_path):
    config = tmp_path / "config.toml"
    with pytest.raises(FileNotFoundError):
        writer.write_config(config, lambda _: BLOCK, backup_label="fixture")
    config.write_text("not valid TOML")
    with pytest.raises(tomllib.TOMLDecodeError):
        writer.write_config(config, lambda text: writer.update_section(text, HEADER, BLOCK), backup_label="fixture")
    assert config.read_text() == "not valid TOML"
    assert list(tmp_path.iterdir()) == [config]


def test_graphify_cli_creates_project_file_and_backs_up_existing(tmp_path):
    config = tmp_path / "project" / ".codex" / "config.toml"
    request = {"mode": "write", "config_path": str(config), "header": HEADER, "block": BLOCK}
    def run():
        subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(request), text=True, check=True)
    run()
    assert tomllib.loads(config.read_text())["mcp_servers"]["example"]["command"] == "new"
    if os.name != "nt":
        assert config.stat().st_mode & 0o777 == 0o600
    run()
    assert not list(config.parent.glob("*.graphify-backup-*"))
    config.write_text(config.read_text() + '# сохранить\n')
    original = config.read_text()
    request["block"] = BLOCK.replace('"new"', '"changed"')
    run()
    assert next(config.parent.glob("*.graphify-backup-*")).read_text() == original
    assert "# сохранить" in config.read_text()
