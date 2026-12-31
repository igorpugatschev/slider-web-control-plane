#!/usr/bin/env python3
"""Проверка YAML-метаданных промтов и навыков по существующим реестрам.

Источники правды: configs/prompt-flow-registry.json и configs/skills-manifest.json.
Тела промтов и навыков остаются Markdown; проверяется только frontmatter.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

PROMPT_FIELDS = ("kind", "id", "name", "description", "owner_skill", "flow_id")


def read_frontmatter(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError(f"{path}: незакрытый frontmatter")
    data = yaml.safe_load(text[4:end])
    if not isinstance(data, dict):
        raise ValueError(f"{path}: frontmatter должен быть отображением")
    return data


def check_prompts(root: Path, errors: list[str]) -> None:
    registry = json.loads((root / "configs/prompt-flow-registry.json").read_text(encoding="utf-8"))
    prompts = registry["prompts"]
    ids = [p["id"] for p in prompts]
    paths = [p["path"] for p in prompts]
    if len(ids) != len(set(ids)):
        errors.append("prompt-flow-registry: дубли id промтов")
    if len(paths) != len(set(paths)):
        errors.append("prompt-flow-registry: дубли path промтов")

    expected = {p["path"]: p for p in prompts}
    actual = {
        str(path.relative_to(root))
        for path in (root / registry["prompt_root"]).glob("*.md")
    }
    if actual != set(expected):
        errors.append(
            f"prompt frontmatter: расхождение файлов: "
            f"net={sorted(actual - set(expected))}, missing={sorted(set(expected) - actual)}"
        )

    for rel, item in expected.items():
        path = root / rel
        if not path.exists():
            errors.append(f"{rel}: файл из реестра отсутствует")
            continue
        fm = read_frontmatter(path)
        if fm is None:
            errors.append(f"{rel}: отсутствует YAML-frontmatter")
            continue
        for field in PROMPT_FIELDS:
            if field not in fm or fm[field] in (None, ""):
                errors.append(f"{rel}: отсутствует поле {field}")
        if fm.get("kind") != "prompt":
            errors.append(f"{rel}: kind должен быть prompt")
        for field in ("id", "owner_skill", "flow_id"):
            if fm.get(field) != item[field]:
                errors.append(f"{rel}: {field}={fm.get(field)!r}, реестр={item[field]!r}")
        if not isinstance(fm.get("description"), str) or not fm["description"].strip():
            errors.append(f"{rel}: description должен быть непустой строкой")


def check_skills(root: Path, errors: list[str]) -> None:
    manifest = json.loads((root / "configs/skills-manifest.json").read_text(encoding="utf-8"))
    declared = {s["name"] for s in manifest["skills"]}
    skill_root = root / "agents/slider-ai-qa/skills"
    found: dict[str, Path] = {}
    for path in sorted(skill_root.glob("*/SKILL.md")):
        name = path.parent.name
        found[name] = path
        try:
            fm = read_frontmatter(path)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if fm is None:
            errors.append(f"{path}: отсутствует YAML-frontmatter")
            continue
        if fm.get("name") != name:
            errors.append(f"{path}: frontmatter name={fm.get('name')!r}, ожидается {name!r}")
        if not isinstance(fm.get("description"), str) or not fm["description"].strip():
            errors.append(f"{path}: description должен быть непустой строкой")
        if name not in declared:
            errors.append(f"{path}: навык отсутствует в configs/skills-manifest.json")

    if set(found) != declared:
        errors.append(
            f"skills-manifest: расхождение навыков: "
            f"undeclared={sorted(set(found) - declared)}, missing={sorted(declared - set(found))}"
        )


def check(root: Path) -> list[str]:
    errors: list[str] = []
    try:
        check_prompts(root, errors)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, yaml.YAMLError) as exc:
        errors.append(f"ошибка проверки промтов: {exc}")
    try:
        check_skills(root, errors)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, yaml.YAMLError) as exc:
        errors.append(f"ошибка проверки навыков: {exc}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="корень репозитория")
    args = parser.parse_args()
    errors = check(args.root.resolve())
    if errors:
        print("AGENT METADATA FAIL")
        for error in errors:
            print(f"- {error}")
        return 1
    print("AGENT METADATA OK: промты и навыки согласованы с реестрами")
    return 0


if __name__ == "__main__":
    sys.exit(main())
