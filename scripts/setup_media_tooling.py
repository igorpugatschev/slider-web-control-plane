#!/usr/bin/env python3
"""Диагностика и воспроизводимая установка медиа-инструментария репозитория.

Единая точка поднятия окружения для канала `bitrix-media-fetch.py` на любом ПК:
ffmpeg/ffprobe (winget | brew | apt) и faster-whisper из `requirements-tools.txt`.

- по умолчанию только диагностика (tool-health отчёт, ничего не меняет);
- `--apply` устанавливает отсутствующее и перепроверяет;
- `--deep` дополнительно делает реальный импорт faster-whisper (холодный импорт
  может занимать минуты — это норма, а не сбой).

Запуск: `./.venv/bin/python scripts/setup_media_tooling.py [--apply] [--deep]`.
Без `.venv` — статус `VENV BLOCKED`; fallback на системный python запрещён.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "requirements-tools.txt"
PYTHON_DISTRIBUTIONS = ("faster-whisper",)
BINARIES = ("ffmpeg", "ffprobe")


def _winget_tool(name: str) -> str | None:
    """Поиск бинаря winget-установки Gyan.FFmpeg без зависимости от свежего PATH."""
    packages = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
    matches = sorted(packages.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"))
    return str(matches[-1]) if matches else None


def find_binary(name: str) -> str | None:
    return shutil.which(name) or _winget_tool(name)


def binary_version(path: str) -> str | None:
    try:
        result = subprocess.run(
            [path, "-version"], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = (result.stdout or "").splitlines()[:1]
    return first[0].strip() if first else None


def distribution_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def is_importable(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def requirement_line(distribution: str) -> str | None:
    """Строка requirements-tools.txt для пакета, например 'faster-whisper>=1.2,<2'."""
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        match = re.match(r"^([A-Za-z0-9_.\-]+)", stripped)
        if match and match.group(1).lower() == distribution:
            return stripped
    return None


def ffmpeg_install_command() -> str:
    system = platform.system()
    if system == "Windows":
        return "winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements"
    if system == "Darwin":
        return "brew install ffmpeg"
    return "sudo apt-get install -y ffmpeg"


def build_report(deep: bool = False) -> tuple[list[dict[str, Any]], bool]:
    rows: list[dict[str, Any]] = []
    ok = True
    # venv определяется по sys.prefix: на macOS bin/python в venv — симлинк на
    # framework-интерпретатор, и Path(sys.executable).resolve() уходит из .venv
    # (ложный VENV BLOCKED). sys.prefix остаётся путём окружения.
    venv = ".venv" in Path(sys.prefix).resolve().parts
    rows.append({"tool": "venv-python", "status": "PASS" if venv else "VENV BLOCKED", "detail": sys.executable})
    ok = ok and venv
    for name in BINARIES:
        path = find_binary(name)
        if path is None:
            rows.append({"tool": name, "status": "MISSING", "detail": ffmpeg_install_command()})
            ok = False
            continue
        version = binary_version(path)
        rows.append({"tool": name, "status": "PASS", "detail": f"{(version or 'unknown version').split(' ')[0]} ({path})"})
    for dist in PYTHON_DISTRIBUTIONS:
        module = dist.replace("-", "_")
        version = distribution_version(dist)
        if version is None:
            line = requirement_line(dist) or dist
            rows.append({"tool": module, "status": "MISSING", "detail": f".venv python -m pip install '{line}'"})
            ok = False
            continue
        detail = f"{version}"
        if deep:
            imported = is_importable(module)
            detail += ", import PASS" if imported else ", import FAIL"
            ok = ok and imported
        rows.append({"tool": module, "status": "PASS", "detail": detail})
    return rows, ok


def apply_missing(rows: list[dict[str, Any]]) -> int:
    """Устанавливает отсутствующее; возвращает число выполненных команд установки."""
    commands: list[list[str]] = []
    for row in rows:
        if row["status"] != "MISSING":
            continue
        tool = row["tool"]
        if tool in BINARIES:
            commands.append(ffmpeg_install_command().split())
        else:
            line = requirement_line(tool.replace("_", "-")) or tool
            commands.append([sys.executable, "-m", "pip", "install", line or tool])
    for command in commands:
        print(f"APPLY: {' '.join(command)}", flush=True)
        subprocess.run(command, check=False)
    return len(commands)


def main() -> int:
    parser = argparse.ArgumentParser(description="Медиа-инструментарий: диагностика и установка")
    parser.add_argument("--apply", action="store_true", help="установить отсутствующее")
    parser.add_argument("--deep", action="store_true", help="реальный импорт faster-whisper")
    args = parser.parse_args()

    rows, ok = build_report(deep=args.deep)
    for row in rows:
        print(f"{row['tool']}: {row['status']} — {row['detail']}")
    if args.apply:
        applied = apply_missing(rows)
        if applied:
            rows, ok = build_report(deep=args.deep)
            for row in rows:
                print(f"{row['tool']}: {row['status']} — {row['detail']}")
    print("MEDIA TOOLING READY" if ok else "MEDIA TOOLING INCOMPLETE")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
