"""Портируемость: runtime-скрипты не должны хардкодить абсолютные пути этого ПК."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"

# Мост Telegram — локальный клиентский артефакт, не часть переносимого QA-цикла.
EXCLUDED_DIRS = {"tests", "telegram-codex-bridge", "node_modules"}


def runtime_python_scripts() -> list[Path]:
    result: list[Path] = []
    for path in sorted(SCRIPTS.rglob("*.py")):
        if any(part in EXCLUDED_DIRS for part in path.relative_to(SCRIPTS).parts):
            continue
        result.append(path)
    return result


def test_runtime_scripts_have_no_absolute_workspace_paths() -> None:
    offenders: list[str] = []
    for path in runtime_python_scripts():
        text = path.read_text(encoding="utf-8", errors="replace")
        if "/Volumes/SliderCS" in text or "/home/qa/" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"абсолютные пути в runtime-скриптах: {offenders}"


def test_gate_actually_finds_scripts() -> None:
    discovered = runtime_python_scripts()
    assert len(discovered) >= 10
    assert all("tests" not in p.parts for p in discovered)
