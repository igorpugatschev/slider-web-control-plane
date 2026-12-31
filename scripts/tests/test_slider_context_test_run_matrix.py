"""Локальная проверка читателя матрицы: legacy chrome+yandex и три браузера."""

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from slider_context_test_run import (  # noqa: E402
    LEGACY_MATRIX_BROWSERS,
    execution_events,
    matrix_expected,
    matrix_metrics,
    matrix_events,
)


def make_matrix(root, profiles, brands):
    matrix = root / "matrix"
    run = matrix / "run-matrix"
    run.mkdir(parents=True)
    (run / "summary.json").write_text(json.dumps({"expected_profiles": profiles}))
    for brand in brands:
        directory = run / brand
        directory.mkdir()
        (directory / "ledger.json").write_text(json.dumps({
            "collected": ["tests/ui/test_shared.py::test_case"],
            "reports": [{"nodeid": "tests/ui/test_shared.py::test_case", "when": "call", "outcome": "passed"}],
            "finished": True,
            "exitstatus": 0,
        }))
    return matrix


def test_matrix_expected_defaults_to_legacy_without_summary(tmp_path):
    assert matrix_expected(tmp_path / "matrix") == set(LEGACY_MATRIX_BROWSERS)


def test_matrix_metrics_keep_timings_without_raw_batch_data(tmp_path):
    matrix = make_matrix(tmp_path, ["chrome", "yandex", "edge"], [])
    path = matrix / "run-matrix/summary.json"
    data = json.loads(path.read_text())
    data.update(phase_ms={"setup": 101, "call": 200, "teardown": 45}, planned_workers=4,
                actual_workers=3, batches=[{"queue_wait_ms": 20, "slot": "private"}])
    path.write_text(json.dumps(data))
    assert matrix_metrics(matrix) == {"setup_ms": 101, "execution_ms": 200, "cleanup_ms": 45,
                                      "planned_workers": 4, "actual_workers": 3,
                                      "browser_count": 3, "queue_wait_ms": 20}


def test_matrix_expected_reads_three_profiles(tmp_path):
    matrix = make_matrix(tmp_path, ["chrome", "yandex", "edge"], ["chrome", "yandex", "edge"])
    assert matrix_expected(matrix) == {"chrome", "yandex", "edge"}


def test_matrix_expected_rejects_unknown_and_partial_profiles(tmp_path):
    matrix = make_matrix(tmp_path, ["chrome", "firefox"], ["chrome"])
    assert matrix_expected(matrix) == set(LEGACY_MATRIX_BROWSERS)


def test_missing_firefox_cannot_finish_four_browser_plan(tmp_path):
    profiles = ["chrome", "yandex", "edge", "firefox"]
    make_matrix(tmp_path, profiles, profiles[:3])
    events, _, expected = execution_events("matrix", tmp_path / "pytest.jsonl", tmp_path)
    assert expected == set(profiles)
    assert expected - {e["browser"] for e in events if e["kind"] == "finished"} == {"firefox"}


def test_matrix_events_reads_edge_for_three_profiles(tmp_path):
    matrix = make_matrix(tmp_path, ["chrome", "yandex", "edge"], ["chrome", "yandex", "edge"])
    events, gap, expected = execution_events("matrix", tmp_path / "pytest.jsonl", tmp_path)
    assert gap is None
    assert expected == {"chrome", "yandex", "edge"}
    assert {event["browser"] for event in events if event["kind"] == "finished"} == expected
    assert len([event for event in events if event["kind"] == "report" and event["when"] == "call"]) == 3


def test_matrix_events_ignores_edge_in_legacy_plan(tmp_path):
    matrix = make_matrix(tmp_path, ["chrome", "yandex"], ["chrome", "yandex", "edge"])
    events = matrix_events(matrix)
    assert {event["browser"] for event in events if event["kind"] == "finished"} == set(LEGACY_MATRIX_BROWSERS)
