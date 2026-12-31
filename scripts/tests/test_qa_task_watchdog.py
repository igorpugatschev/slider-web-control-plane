#!/usr/bin/env python3
"""Контрактные тесты read-only watchdog'а пропускной способности QA."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "qa_task_watchdog.py"


@pytest.fixture(scope="module")
def watchdog():
    spec = importlib.util.spec_from_file_location("qa_task_watchdog", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _state_dir(tmp_path: Path, watchdog, task_id: str = "29228", counts: dict[str, int] | None = None) -> Path:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    session = "ses_test123"
    bindings = {watchdog.session_hash(session): {"task_id": task_id}}
    (state_dir / "config.json").write_text(
        json.dumps({"sessionBindings": bindings}), encoding="utf-8"
    )
    connection = sqlite3.connect(state_dir / "events.sqlite3")
    try:
        connection.execute("CREATE TABLE events (session_id TEXT, event_type TEXT, payload TEXT)")
        values = counts or {}
        for metric, event_type in watchdog.EVENT_TYPES.items():
            for _ in range(values.get(metric, 0)):
                connection.execute(
                    "INSERT INTO events VALUES (?, ?, ?)",
                    (watchdog.session_hash(session), event_type, json.dumps({
                        "task_id": task_id, "binding_source": "explicit_controller",
                        "phase": "testing", "qa_run_hash": "run-a",
                    })),
                )
        connection.commit()
    finally:
        connection.close()
    return state_dir


def test_ok_under_thresholds(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog, counts={"tool_calls": 149, "context_read": 99})
    result = watchdog.evaluate("29228", state_dir)
    assert result["status"] == "OK"
    assert result["counts"]["tool_calls"] == 149
    assert result["exceeded"] == []


def test_exceeded_threshold_is_typed(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog, counts={"tool_calls": 150, "context_read": 100})
    result = watchdog.evaluate("29228", state_dir)
    assert result["status"] == "QA_THROUGHPUT_EXCEEDED"
    assert result["exceeded"] == ["context_read", "tool_calls"]


def test_missing_binding_is_typed(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog, task_id="11111")
    result = watchdog.evaluate("29228", state_dir)
    assert result["status"] == "NO_TASK_BINDING"


def test_invalid_task_id_is_typed(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog)
    result = watchdog.evaluate("abc", state_dir)
    assert result["status"] == "INVALID_TASK_ID"


def test_explicit_session_uses_hash_without_binding(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog, task_id="11111")
    result = watchdog.evaluate("29228", state_dir, explicit="ses_test123")
    assert result["status"] == "QA_PER_TASK_METRICS_GAP"
    assert result["counts"] is None
    assert result["session_hash"] == watchdog.session_hash("ses_test123")


def test_mixed_session_counts_only_explicit_task_phase_and_run(tmp_path: Path, watchdog):
    state_dir = _state_dir(tmp_path, watchdog, counts={"model_runs": 2})
    with closing(sqlite3.connect(state_dir / "events.sqlite3")) as db, db:
        for data in (
            {"task_id": "29276", "binding_source": "explicit_controller", "phase": "testing", "qa_run_hash": "run-a"},
            {"task_id": "29228", "binding_source": "branch_derived", "phase": "testing", "qa_run_hash": "run-a"},
            {"task_id": "29228", "binding_source": "explicit_controller", "phase": "context-review", "qa_run_hash": "run-b"},
        ):
            db.execute("INSERT INTO events VALUES (?, ?, ?)", (
                watchdog.session_hash("ses_test123"), "model.started", json.dumps(data),
            ))
    result = watchdog.evaluate("29228", state_dir, "ses_test123", "testing", "run-a")
    assert result["counts"]["model_runs"] == 2
    assert result["phase_run_gaps"] == 0
    assert watchdog.evaluate("29228", state_dir, run="run-b")["counts"]["model_runs"] == 1
