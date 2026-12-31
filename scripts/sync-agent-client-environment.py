#!/usr/bin/env python3
"""Сверка общего окружения OpenCode/Codex без запуска MCP и внешних моделей."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from codex_toml_writer import update_section, write_config

ROOT = Path(__file__).resolve().parents[1]
EXPERIMENTAL = set()


def project_servers(root: Path) -> dict:
    """Общие команды берутся из существующих OpenCode declarations, без их копии."""
    servers = {}
    for name in ("opencode.json", "opencode.jsonc"):
        source = root / name
        if not source.exists():
            continue
        config = json.loads(source.read_text(encoding="utf-8"))
        mcp = config.get("mcp", {})
        servers.update({key: value for key, value in mcp.items() if key != "servers"})
        servers.update(mcp.get("servers", {}))
    return {name: value for name, value in servers.items() if name not in EXPERIMENTAL}


def local_block(name: str, declaration: dict, root: Path, home: Path) -> str:
    if declaration.get("disabled") or declaration.get("enabled") is False:
        fields = {"enabled": False}
    else:
        command = declaration["command"]
        if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
            raise ValueError(f"Некорректная команда MCP: {name}")
        expanded = []
        for argument in command:
            value = argument.replace("{env:HOME}", str(home))
            if "{env:" in value:
                raise ValueError(f"Неподдержанная env-подстановка команды MCP: {name}")
            expanded.append(str(root / value[2:]) if value.startswith("./") else value)
        executable = shutil.which(expanded[0]) or expanded[0]
        fields = {"command": executable, "args": expanded[1:], "cwd": str(root), "enabled": True}
        if declaration.get("environment"):
            fields["env"] = declaration["environment"]
        timeout = declaration.get("timeout", {})
        if isinstance(timeout, dict) and "startup" in timeout:
            fields["startup_timeout_sec"] = timeout["startup"] / 1000
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("Некорректное имя MCP")
    lines = [f"[mcp_servers.{name}]"]
    # В текущих declarations environment отсутствует; TOML inline table нужен при появлении.
    environment = fields.pop("env", None)
    lines.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
    if environment:
        entries = ", ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in environment.items())
        lines.append(f"env = {{{entries}}}")
    return "\n".join(lines) + "\n"


def expected_config(current: str, servers: dict, root: Path, home: Path) -> str:
    result = current
    for name, declaration in servers.items():
        if (declaration.get("type") == "local" and not declaration.get("disabled")
                and declaration.get("enabled") is not False):
            result = update_section(result, f"[mcp_servers.{name}]", local_block(name, declaration, root, home))
    return result


def personal_skill_gaps(home: Path, *, apply: bool) -> list[str]:
    """Личные навыки не вендорятся в Git; отсутствующий Codex-вход ссылается на оригинал."""
    gaps = []
    source_root = home / ".config/opencode/skills"
    target_root = home / ".codex/skills"
    for source in sorted(source_root.glob("*/SKILL.md")):
        target = target_root / source.parent.name
        if not target.exists() and not target.is_symlink():
            if not apply:
                gaps.append(f"skill:{source.parent.name}")
                continue
            target_root.mkdir(parents=True, exist_ok=True)
            target.symlink_to(source.parent, target_is_directory=True)
        counterpart = target / "SKILL.md"
        if not counterpart.is_file():
            gaps.append(f"skill-unreadable:{source.parent.name}")
            continue
        # У существующих личных адаптеров различаются только policy/report пути клиента.
        def normalize(text):
            return text.replace("configs/opencode.json", "configs/client.json").replace(
                "configs/codex.json", "configs/client.json"
            ).replace(".reports/opencode/", ".reports/client/").replace(".reports/codex/", ".reports/client/")
        if normalize(source.read_text()) != normalize(counterpart.read_text()):
            gaps.append(f"skill-content:{source.parent.name}")
    return gaps


def synchronize(root: Path, home: Path, config_path: Path, *, apply: bool) -> dict:
    servers = project_servers(root)
    current = config_path.read_text() if config_path.exists() else ""
    desired = expected_config(current, servers, root, home)
    gaps = personal_skill_gaps(home, apply=apply)
    if current != desired:
        if apply:
            write_config(config_path, lambda original: expected_config(original, servers, root, home),
                         backup_label="client-parity-backup", allow_create=True)
        else:
            gaps.append("codex-project-mcp")
    # Remote credentials остаются в существующем vault/config; сравниваются только endpoints.
    global_path = home / ".codex/config.toml"
    inherited = tomllib.loads(global_path.read_text()).get("mcp_servers", {}) if global_path.exists() else {}
    effective = {**inherited, **tomllib.loads(desired).get("mcp_servers", {})}
    for name, declaration in servers.items():
        if declaration.get("type") == "remote" and declaration.get("enabled") is not False:
            if effective.get(name, {}).get("url") != declaration.get("url"):
                gaps.append(f"remote-endpoint:{name}")
    return {"status": "PASS" if not gaps else "DRIFT", "gaps": gaps,
            "project_mcp": sorted(servers),
            "experimental_excluded": sorted(EXPERIMENTAL),
            "runtime_verified": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Применить локальные подключения Codex")
    parser.add_argument("--check", action="store_true", help="Только проверить, без записи")
    args = parser.parse_args()
    if args.apply and args.check:
        parser.error("--apply и --check взаимоисключающие")
    mirror = subprocess.run(["node", str(ROOT / "scripts/sync-codex-skill-discovery.js"), "--check"], cwd=ROOT)
    if mirror.returncode:
        print(json.dumps({"status": "DRIFT", "gaps": ["project-skills-mirror"]}))
        return 1
    report = synchronize(ROOT, Path.home(), ROOT / ".codex/config.toml", apply=args.apply)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
