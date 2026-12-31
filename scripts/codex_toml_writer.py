"""Обновление принадлежащих конфигуратору TOML-полей без потери чужих данных.

CLI для Node: JSON через stdin, режим text возвращает текст, write записывает
config_path. Python запускается только из проектного .venv.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path


def _statements(content: str):
    """Выделить законченные TOML statements, включая многострочные значения."""
    pending = ""
    for line in content.splitlines(keepends=True):
        pending += line
        try:
            parsed = tomllib.loads(pending)
        except tomllib.TOMLDecodeError:
            continue
        yield pending, parsed
        pending = ""
    if pending:
        yield pending, tomllib.loads(pending)


def _table_path(header: str) -> tuple[str, ...]:
    parsed = tomllib.loads(header.strip() + "\n__writer_probe__ = true\n")
    keys = []
    while isinstance(parsed, dict) and "__writer_probe__" not in parsed:
        key, parsed = next(iter(parsed.items()))
        keys.append(key)
    return tuple(keys)


def _comments(statement: str) -> str:
    """Сохранить комментарии заменяемого значения, исключая # внутри TOML-строк."""
    comments = []
    quote = None
    index = 0
    while index < len(statement):
        if quote:
            if quote.startswith('"') and statement[index] == "\\":
                index += 2
                continue
            if statement.startswith(quote, index):
                index += len(quote)
                if len(quote) == 3:
                    while index < len(statement) and statement[index] == quote[0]:
                        index += 1
                quote = None
                continue
        elif statement[index] in "\"'":
            char = statement[index]
            quote = char * 3 if statement.startswith(char * 3, index) else char
            index += len(quote)
            continue
        elif statement[index] == "#":
            end = statement.find("\n", index)
            if end == -1:
                end = len(statement)
            comments.append(statement[index:end].rstrip("\r") + "\n")
            index = end
        index += 1
    return "".join(comments)


def update_section(content: str, header: str, block: str, *, require_existing: bool = False) -> str:
    """Изменить только поля block; остальные поля, таблицы и комментарии сохранить."""
    tomllib.loads(content)
    target = _table_path(header)
    replacements = {}
    for text, parsed in _statements(block):
        if parsed and not text.lstrip().startswith("["):
            replacements[next(iter(parsed))] = text.rstrip() + "\n"
    result = []
    active = False
    found = False

    def finish():
        if replacements:
            if result and not result[-1].endswith("\n"):
                result.append("\n")
            result.extend(replacements.values())
            replacements.clear()

    for text, parsed in _statements(content):
        stripped = text.lstrip()
        if stripped.startswith("["):
            if active:
                finish()
            active = not stripped.startswith("[[") and _table_path(text) == target
            found = found or active
        elif active and parsed:
            key = next(iter(parsed))
            if key in replacements:
                replacement = replacements.pop(key)
                if parsed != tomllib.loads(replacement):
                    text = _comments(text) + replacement
        result.append(text)
    if active:
        finish()
    if not found:
        if require_existing:
            raise ValueError(f"Отсутствует {header}")
        result.append(("\n" if content.endswith("\n") else "\n\n") if content else "")
        result.append(header + "\n")
        finish()
    updated = "".join(result)
    tomllib.loads(updated)
    return updated


def write_config(config_path: Path, transform, *, backup_label: str, allow_create: bool = False) -> Path | None:
    """Валидация до backup, атомарная замена, прежние права или 0600 для нового файла."""
    config_path = config_path.expanduser().resolve()
    exists = config_path.exists()
    original = config_path.read_text(encoding="utf-8") if exists else ""
    if not exists and not allow_create:
        raise FileNotFoundError(config_path)
    updated = transform(original)
    tomllib.loads(updated)
    if updated == original:
        return None
    backup = None
    mode = config_path.stat().st_mode & 0o777 if exists else 0o600
    if exists:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = config_path.with_name(f"{config_path.name}.{backup_label}-{stamp}")
        shutil.copy2(config_path, backup)
    else:
        config_path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{config_path.name}.", dir=config_path.parent, text=True)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(mode)
        os.replace(temporary, config_path)
    finally:
        temporary.unlink(missing_ok=True)
    return backup


def main():
    request = json.load(sys.stdin)

    def transform(original):
        return update_section(original, request["header"], request["block"])

    if request["mode"] == "text":
        sys.stdout.write(transform(request["original"]))
    elif request["mode"] == "write":
        write_config(Path(request["config_path"]), transform,
                     backup_label="graphify-backup", allow_create=True)
    else:
        raise ValueError("Неизвестный режим TOML writer")


if __name__ == "__main__":
    main()
