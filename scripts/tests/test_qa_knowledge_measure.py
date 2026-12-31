import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import qa_knowledge_measure as measure  # noqa: E402


def test_median_rounds_to_milliseconds():
    assert measure.median([1.234, 2.0, 3.0]) == 2.0
    assert measure.median([]) == 0.0


def test_decide_accepts_only_when_both_controls_are_beaten():
    verdict = measure.decide([10, 10], [11, 11], [8, 8], 10, 10)
    assert verdict["decision"] == "ACCEPT"
    assert verdict["beats_both_controls"] is True
    assert verdict["no_regression_over_3pct"] is True


def test_decide_rejects_worse_latency_or_regression():
    slower = measure.decide([10, 10], [11, 11], [12, 12], 10, 10)
    assert slower["decision"] == "REJECT"
    assert slower["beats_both_controls"] is False
    lost_results = measure.decide([10, 10], [11, 11], [8, 8], 100, 96)
    assert lost_results["decision"] == "REJECT"
    assert lost_results["no_regression_over_3pct"] is False
    assert lost_results["recall_threshold"] == 97.0


def test_run_interleaves_control_candidate_control(monkeypatch):
    calls = []

    def fake_control(knowledge, task_id, limit):
        calls.append("control")
        return 5.0, 4

    def fake_candidate(knowledge, task_id, phase, limit):
        calls.append("candidate")
        return 3.0, 4, ["NO_ACCEPTED_DOCS"]

    monkeypatch.setattr(measure, "load_knowledge", lambda db: object())
    monkeypatch.setattr(measure, "measure_control", fake_control)
    monkeypatch.setattr(measure, "measure_candidate", fake_candidate)
    report = measure.run(6, ["29188"], "context-review", Path(":memory:"))
    assert calls == ["control", "candidate", "control"] * 6
    assert report["overall"] == "ACCEPT"
    assert report["tasks"][0]["gaps"] == ["NO_ACCEPTED_DOCS"]
    assert report["baseline_ref"].endswith("telemetry-baseline.json")


def test_cli_requires_at_least_six_samples():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "qa_knowledge_measure.py"), "--samples", "3"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "6" in result.stderr


def test_cli_writes_machine_readable_report(tmp_path):
    output = tmp_path / "measure.json"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "qa_knowledge_measure.py"),
         "--samples", "6", "--task", "29188", "--output", str(output)],
        capture_output=True, text=True, check=False, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["protocol"].startswith("baseline")
    assert payload["tasks"][0]["task_id"] == "29188"
    assert payload["tasks"][0]["samples"] == 6
