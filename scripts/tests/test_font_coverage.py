"""Проверки инвентаризации тестовых шрифтов."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/font_coverage.py"


def load_module():
    spec = importlib.util.spec_from_file_location("font_coverage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def run(*args: str) -> tuple[int, dict]:
    result = subprocess.run([sys.executable, str(SCRIPT), *args],
                            capture_output=True, text=True, cwd=ROOT, check=False)
    return result.returncode, json.loads(result.stdout) if result.stdout.strip() else {}


def test_covers_and_classify():
    module = load_module()
    latin = {0x0041, 0x0061}
    cyrillic = {0x0410, 0x044F}
    digits = {0x0030}
    assert module.covers(latin, module.LATIN_RANGES)
    assert not module.covers(latin, module.CYRILLIC_RANGES)
    assert module.covers(cyrillic, module.CYRILLIC_RANGES)
    assert module.covers(digits, module.DIGIT_RANGES)
    assert module.classify(True, True) == "latin+cyrillic"
    assert module.classify(True, False) == "latin-only"
    assert module.classify(False, True) == "cyrillic-only"
    assert module.classify(False, False) == "no-latin-no-cyrillic"


def test_summary_splits_cyrillic_and_fallback_candidates():
    module = load_module()
    items = [
        {"status": "OK", "file": "a.ttf", "family": "A", "cyrillic": True, "coverage": "latin+cyrillic"},
        {"status": "OK", "file": "b.otf", "family": "B", "cyrillic": False, "coverage": "latin-only"},
        {"status": "OK", "file": "c.ttf", "family": "C", "cyrillic": False, "coverage": "no-latin-no-cyrillic"},
        {"status": "UNREADABLE", "file": "d.ttf"},
    ]
    summary = module.summarize(items)
    assert summary["files_total"] == 4 and summary["files_readable"] == 3
    assert summary["files_unreadable"] == 1
    assert summary["cyrillic_files"] == ["a.ttf"]
    assert summary["no_cyrillic_files"] == ["b.otf", "c.ttf"]
    assert summary["no_latin_no_cyrillic"] == ["c.ttf"]
    assert summary["families"] == ["A", "B", "C"]


def test_cli_typed_gaps(tmp_path):
    code, payload = run(str(tmp_path / "absent"))
    assert code == 2 and payload["typed_gap"] == "NO_DIRECTORY"
    empty = tmp_path / "empty"
    empty.mkdir()
    code, payload = run(str(empty))
    assert code == 2 and payload["typed_gap"] == "NO_FONTS"
