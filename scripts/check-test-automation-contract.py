#!/usr/bin/env python3
"""Проверка автоматизации всех тест-кейсов TC-* в docs/test-cases.

Маркер automation_contract не ограничивает scope. Для каждого TC-* требуется
либо ссылка на существующий pytest node (`tests/...::test_*`), либо явное
решение пользователя с владельцем, источником и trigger. Исключение требует явного решения пользователя; отсутствие маркера не скрывает кейс.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

CASE_RE = re.compile(r"\bTC-[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{2,3}\b")
NODE_RE = re.compile(r"(?<![A-Za-z0-9_/])((?:framework_tests|tests)/[A-Za-z0-9_./-]+\.py)::((?:Test[A-Za-z0-9_]*::)?test_[A-Za-z0-9_]+)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
DECISION_FIELDS = (
    "automation_decision",
    "automation_decision_owner",
    "automation_decision_source",
    "automation_decision_trigger",
)


def frontmatter(text: str) -> str:
    """Достать метаданные из ``---`` frontmatter или ``# ... ```yaml ... ``` `` шапки.

    Оба формата допустимы: ``check-qa-docs.js`` требует шапку ``# Заголовок`` с
    yaml-fence, а часть исторических кейсов использует ``---`` frontmatter.
    """
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                return "\n".join(lines[1:index])
        return ""
    # Формат check-qa-docs.js: "# Заголовок", пустая строка, ```yaml ... ```
    yaml_open = re.compile(r"^```yaml\s*$")
    for index, line in enumerate(lines[:4]):
        if yaml_open.match(line.strip()):
            for close in range(index + 1, len(lines)):
                if lines[close].strip() == "```":
                    return "\n".join(lines[index + 1:close])
            return ""
    return ""


def case_ids(text: str) -> list[str]:
    """Определения в заголовках и первом столбце таблицы; ссылки не создают кейс."""
    result = set()
    for line in text.splitlines():
        heading = HEADING_RE.match(line)
        cell = line.split("|")[1].strip(" *`") if line.startswith("|") else ""
        if heading:
            result.update(CASE_RE.findall(heading.group(2)))
        elif CASE_RE.fullmatch(cell):
            result.add(cell)
    return sorted(result)


def case_block(text: str, case_id: str) -> str:
    lines = text.splitlines()
    # Групповой заголовок TC-...-01..05 не должен присваивать первому кейсу
    # автотесты остальных строк таблицы.
    for line in lines:
        if line.startswith("|") and line.split("|")[1].strip(" *`") == case_id:
            return line
    start, level = None, 0
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if match and case_id in CASE_RE.findall(match.group(2)):
            start, level = index, len(match.group(1))
            break
        if line.startswith("|") and line.split("|")[1].strip(" *`") == case_id:
            return line
    if start is None:
        return ""
    for index in range(start + 1, len(lines)):
        match = HEADING_RE.match(lines[index])
        if match and len(match.group(1)) <= level:
            return "\n".join(lines[start:index])
    return "\n".join(lines[start:])


def has_user_decision(block: str) -> bool:
    # В табличных кейсах блок — одна строка, поэтому строки решения
    # разделяются <br> внутри ячейки; семантика полей не меняется.
    block = block.replace("<br>", "\n")
    values: dict[str, str] = {}
    for field in DECISION_FIELDS:
        match = re.search(rf"^{field}:\s*(.+?)\s*$", block, re.MULTILINE)
        if not match:
            return False
        values[field] = match.group(1).strip(" `\"'")
    return values["automation_decision"].lower() == "user" and all(
        values[field] for field in DECISION_FIELDS[1:]
    )


def check(qa_docs_dir: Path, autotests_root: Path) -> list[str]:
    cases_dir = qa_docs_dir / "docs" / "test-cases"
    if not cases_dir.is_dir():
        return [f"нет каталога тест-кейсов: {cases_dir}"]

    enforced: list[tuple[Path, str]] = []
    for path in sorted(cases_dir.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if case_ids(text):
            enforced.append((path, text))
    errors: list[str] = []
    parsed_tests: dict[Path, ast.Module | None] = {}
    if not enforced:
        errors.append(
            "нет ни одного тест-кейса TC-*; "
            "гейт не может считаться пройденным без явного контракта автоматизации"
        )
    for path, text in enforced:
        ids = case_ids(text)
        if not ids:
            errors.append(f"{path}: маркер enforcement без TC-* идентификаторов")
        for case_id in ids:
            block = case_block(text, case_id)
            nodes = NODE_RE.findall(block)
            if not nodes:
                if not has_user_decision(block):
                    errors.append(
                        f"{path}: {case_id}: нет pytest node и явного решения пользователя "
                        f"с владельцем, источником и trigger"
                    )
                continue
            for rel_path, function in nodes:
                test_file = (autotests_root / rel_path).resolve()
                if not any(test_file.is_relative_to((autotests_root / folder).resolve())
                           for folder in ("tests", "framework_tests")):
                    errors.append(f"{path}: {case_id}: путь выходит за tests: {rel_path}")
                    continue
                if not test_file.is_file():
                    errors.append(f"{path}: {case_id}: нет файла автотеста {rel_path}")
                    continue
                if test_file not in parsed_tests:
                    try:
                        parsed_tests[test_file] = ast.parse(test_file.read_text(encoding="utf-8"))
                    except SyntaxError:
                        parsed_tests[test_file] = None
                tree = parsed_tests[test_file]
                if tree is None:
                    errors.append(f"{path}: {case_id}: синтаксическая ошибка в {rel_path}")
                    continue
                parts = function.split("::")
                scope = tree.body
                if len(parts) == 2:
                    classes = [node for node in scope if isinstance(node, ast.ClassDef) and node.name == parts[0]]
                    scope = classes[0].body if classes else []
                functions = [node.name for node in scope
                             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
                if parts[-1] not in functions:
                    errors.append(
                        f"{path}: {case_id}: в {rel_path} нет функции {function}"
                    )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-docs-dir", required=True, type=Path)
    parser.add_argument("--autotests-root", required=True, type=Path)
    args = parser.parse_args(argv)

    errors = check(args.qa_docs_dir, args.autotests_root)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("TEST AUTOMATION CONTRACT PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
