"""Контракт детекторов внутри QA process memory."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/slider_ai_qa_memory.py"


def load_module():
    spec = importlib.util.spec_from_file_location("slider_ai_qa_memory_detectors", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def case(directory: Path, name: str, content: str) -> dict:
    path = directory / f"{name}.json"
    path.write_text(content, encoding="utf-8")
    return {"input": f"cases/{path.name}", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def store(tmp_path: Path, coverage: list[dict]) -> Path:
    entry = {
        "id": "workflow-test-001",
        "type": "workflow",
        "title": "Проверять пробел перед выводом о покрытии",
        "body": "Не заявляй покрытие при подтверждённом пробеле в выдаче инструмента.",
        "tags": ["process"],
        "source": "reviewed process contract",
        "created_at": "2026-12-20T00:00:00+00:00",
        "detector": {"format": "json", "all": [{"path": "$.gaps[*]", "regex": "^NO_TEST$"}]},
        "coverage": coverage,
    }
    path = tmp_path / "entries.jsonl"
    path.write_text(json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def fixtures(tmp_path: Path) -> tuple[dict, dict]:
    (tmp_path / "cases").mkdir()
    positive = case(tmp_path / "cases", "positive", '{"gaps": ["NO_TEST"]}')
    negative = case(tmp_path / "cases", "negative", '{"gaps": ["OTHER"]}')
    return (dict(case="before", expect="match", **positive),
            dict(case="control", expect="no_match", **negative))


def test_detector_reports_coverage_and_evidence(tmp_path):
    module = load_module()
    positive, negative = fixtures(tmp_path)
    entry, = module.load_entries(store(tmp_path, [positive, negative]))
    result = module.evaluate_entry(entry, tmp_path)
    assert result["status"] == "COVERED"
    assert result["counts"] == {"tp": 1, "fp": 0, "tn": 1, "fn": 0}
    assert result["cases"][0]["evidence"] == [{"path": "$.gaps[*]", "value": "NO_TEST"}]


def test_detector_requires_positive_and_negative_cases(tmp_path):
    module = load_module()
    positive, _ = fixtures(tmp_path)
    with pytest.raises(module.DetectorError, match="положительный и отрицательный"):
        module.validate_detector({"all": [{"path": "$.gaps[*]", "regex": "x"}]},
                                 [positive], tmp_path)


def test_tampered_case_is_rejected_before_use(tmp_path):
    module = load_module()
    positive, negative = fixtures(tmp_path)
    path = store(tmp_path, [positive, negative])
    (tmp_path / "cases/positive.json").write_text('{"gaps": []}', encoding="utf-8")
    with pytest.raises(SystemExit, match="sha256"):
        module.load_entries(path)


def test_case_path_traversal_is_rejected(tmp_path):
    module = load_module()
    positive, negative = fixtures(tmp_path)
    positive["input"] = "../outside.json"
    with pytest.raises(module.DetectorError, match="без .."):
        module.validate_detector({"all": [{"path": "$.gaps[*]", "regex": "x"}]},
                                 [positive, negative], tmp_path)


def test_recheck_separates_still_present_from_fixed_candidate(tmp_path, capsys):
    module = load_module()
    positive, negative = fixtures(tmp_path)
    path = store(tmp_path, [positive, negative])
    fixed = tmp_path / "cases/negative.json"
    still = tmp_path / "cases/positive.json"
    args = argparse.Namespace(store=str(path), id="workflow-test-001", input=str(fixed))
    assert module.recheck_entry(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "FIXED_CANDIDATE"
    args.input = str(still)
    assert module.recheck_entry(args) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "STILL_PRESENT"


def test_text_detector_honors_none_group():
    module = load_module()
    detector = {"format": "text", "all": [{"regex": "START"}], "none": [{"regex": "FATAL"}]}
    assert module.detector_match(detector, "START ok")[0]
    assert not module.detector_match(detector, "START\nFATAL error")[0]
