"""Проверки воспроизводимого подключения Context7 и slider-context к Codex."""

from __future__ import annotations

import os
from pathlib import Path

import importlib.util
import json


ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    path = ROOT / "scripts/configure_codex_support_mcp.py"
    spec = importlib.util.spec_from_file_location("configure_codex_support_mcp", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_declarations_describe_expected_servers():
    context7 = json.loads((ROOT / "configs/mcp/context7.json").read_text(encoding="utf-8"))
    slider = json.loads((ROOT / "configs/mcp/slider-context.json").read_text(encoding="utf-8"))
    assert context7["server"] == "context7"
    assert context7["url"].startswith("https://mcp.context7.com/mcp")
    assert slider["server"] == "slider-context"
    assert (ROOT / slider["launcher"]).is_file()


def test_configure_adds_both_servers_and_is_idempotent(tmp_path):
    module = _load_module()
    config = tmp_path / "config.toml"
    config.write_text('[mcp_servers.other]\ncommand = "other"\n', encoding="utf-8")
    context7 = module.load_declaration(
        ROOT / "configs/mcp/context7.json",
        ("server", "transport", "url", "required"),
    )
    slider = module.load_declaration(
        ROOT / "configs/mcp/slider-context.json",
        ("server", "transport", "launcher"),
    )

    backup = module.configure(
        config_path=config, context7=context7, slider_context=slider
    )
    assert backup is not None and backup.exists()
    updated = config.read_text(encoding="utf-8")
    assert updated.count(module.CONTEXT7_HEADER) == 1
    assert updated.count(module.SLIDER_CONTEXT_HEADER) == 1
    assert 'url = "https://mcp.context7.com/mcp"' in updated
    expected_slider = str((ROOT / "scripts/run-slider-context-mcp.sh").resolve())
    if os.name == "nt":
        # TOML basic-string экранирует обратные слэши Windows-пути.
        expected_slider = expected_slider.replace("\\", "\\\\")
    assert expected_slider in updated
    assert '[mcp_servers.other]\ncommand = "other"' in updated
    assert module.configure(
        config_path=config, context7=context7, slider_context=slider
    ) is None


def test_configure_replaces_stale_sections(tmp_path):
    module = _load_module()
    config = tmp_path / "config.toml"
    config.write_text(
        f'{module.CONTEXT7_HEADER}\nurl = "old"\ncustom = "keep"\n\n'
        f'{module.SLIDER_CONTEXT_HEADER}\ncommand = "old"\n',
        encoding="utf-8",
    )
    context7 = module.load_declaration(
        ROOT / "configs/mcp/context7.json",
        ("server", "transport", "url", "required"),
    )
    slider = module.load_declaration(
        ROOT / "configs/mcp/slider-context.json",
        ("server", "transport", "launcher"),
    )

    module.configure(config_path=config, context7=context7, slider_context=slider)
    updated = config.read_text(encoding="utf-8")
    assert updated.count(module.CONTEXT7_HEADER) == 1
    assert updated.count(module.SLIDER_CONTEXT_HEADER) == 1
    assert 'url = "old"' not in updated
    assert 'command = "old"' not in updated
    assert 'custom = "keep"' in updated
