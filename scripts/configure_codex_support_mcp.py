#!/usr/bin/env python3
"""Подключает Context7 и slider-context к Codex из tracked declarations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codex_toml_writer import update_section, write_config


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONTEXT7 = ROOT / "configs/mcp/context7.json"
DEFAULT_SLIDER_CONTEXT = ROOT / "configs/mcp/slider-context.json"
CONTEXT7_HEADER = "[mcp_servers.context7]"
SLIDER_CONTEXT_HEADER = "[mcp_servers.slider-context]"


def load_declaration(path: Path, required: tuple[str, ...]) -> dict[str, Any]:
    declaration = json.loads(path.read_text(encoding="utf-8"))
    missing = [field for field in required if field not in declaration]
    if missing:
        raise ValueError(f"{path}: отсутствуют поля {', '.join(missing)}")
    return declaration


def _toml_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def render_context7_block(declaration: dict[str, Any]) -> str:
    return (
        f'{CONTEXT7_HEADER}\nurl = "{_toml_string(declaration["url"])}"\n'
        f'required = {str(bool(declaration["required"])).lower()}\n'
        "startup_timeout_sec = 30\n"
    )


def render_slider_context_block(declaration: dict[str, Any]) -> str:
    launcher = (ROOT / declaration["launcher"]).resolve()
    return (
        f'{SLIDER_CONTEXT_HEADER}\ncommand = "{_toml_string(str(launcher))}"\n'
        f'args = []\ncwd = "{_toml_string(str(ROOT))}"\nrequired = true\n'
        "startup_timeout_sec = 30\ntool_timeout_sec = 120\n"
    )


def _replace_or_append_section(content: str, header: str, block: str) -> str:
    return update_section(content, header, block)


def configure(
    *,
    config_path: Path,
    context7: dict[str, Any],
    slider_context: dict[str, Any],
) -> Path | None:
    def transform(original):
        updated = _replace_or_append_section(
            original, CONTEXT7_HEADER, render_context7_block(context7)
        )
        return _replace_or_append_section(
            updated, SLIDER_CONTEXT_HEADER, render_slider_context_block(slider_context)
        )

    return write_config(config_path, transform, backup_label="support-mcp-backup")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Подключить Context7 и slider-context к Codex."
    )
    parser.add_argument(
        "--config", type=Path, default=Path.home() / ".codex" / "config.toml"
    )
    parser.add_argument("--context7", type=Path, default=DEFAULT_CONTEXT7)
    parser.add_argument(
        "--slider-context", type=Path, default=DEFAULT_SLIDER_CONTEXT
    )
    args = parser.parse_args(argv)

    context7 = load_declaration(
        args.context7, ("server", "transport", "url", "required")
    )
    slider_context = load_declaration(
        args.slider_context, ("server", "transport", "launcher")
    )
    backup = configure(
        config_path=args.config,
        context7=context7,
        slider_context=slider_context,
    )
    if backup is None:
        print("codex_support_mcp_config: already_current")
    else:
        print("codex_support_mcp_config: updated")
        print(f"backup: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
