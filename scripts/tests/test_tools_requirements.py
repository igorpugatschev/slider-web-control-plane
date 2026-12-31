"""Проверяет, что requirements-tools.txt соответствует установленному окружению.

Гейт ловит дрейф между объявленными инструментами и .venv: без него
отсутствующий пакет проявляется только в момент выполнения задачи.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ROOT / "requirements-tools.txt"

# Имя пакета в requirements -> имя модуля для импорта.
IMPORT_NAMES = {
    "av": "av",
    "certifi": "certifi",
    "jsonschema": "jsonschema",
    "openpyxl": "openpyxl",
    "playwright": "playwright",
    "psutil": "psutil",
    "pypdf": "pypdf",
    "python-docx": "docx",
    "python-pptx": "pptx",
    "pyyaml": "yaml",
    "pytest": "pytest",
    "python-dotenv": "dotenv",
    "reportlab": "reportlab",
    "xlrd": "xlrd",
    "defusedxml": "defusedxml",
    "faster-whisper": "faster_whisper",
    "fonttools": "fontTools",
    "graphifyy": "graphify",
    "tree-sitter-sql": "tree_sitter_sql",
}


def declared_packages() -> list[str]:
    packages = []
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name = line.split(";", 1)[0]
        for separator in (">=", "==", "<=", "~=", ">", "<", "[", "="):
            name = name.split(separator, 1)[0]
        packages.append(name.strip())
    return packages


def test_requirements_file_is_not_empty():
    assert declared_packages(), "requirements-tools.txt пуст"


@pytest.mark.parametrize("package", declared_packages())
def test_declared_package_is_mapped_and_importable(package):
    module_name = IMPORT_NAMES.get(package.lower())
    assert module_name, f"{package} не сопоставлен с именем модуля в тесте"
    importlib.import_module(module_name)


def test_document_pipeline_packages_present():
    for package in (
        "python-docx",
        "openpyxl",
        "python-pptx",
        "pypdf",
        "xlrd",
        "defusedxml",
        "reportlab",
    ):
        assert package in declared_packages(), f"{package} не объявлен"
