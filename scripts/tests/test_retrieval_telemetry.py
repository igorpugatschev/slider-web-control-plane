"""Контрактные проверки записи фактов выборки контекста."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/retrieval_telemetry.py"


def load_helper():
    spec = importlib.util.spec_from_file_location("retrieval_telemetry", HELPER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_stable_session_keeps_only_opencode_shape(monkeypatch):
    helper = load_helper()
    monkeypatch.setenv("OPENCODE_SESSION_ID", "ses_abc123")
    assert helper.stable_session() == "ses_abc123"
    assert helper.stable_session("ses_explicit9") == "ses_explicit9"
    assert helper.stable_session("task:28984 /tmp/secret") == "ses_unknown"


def test_stable_source_never_emits_paths(monkeypatch):
    helper = load_helper()
    assert helper.stable_source("task:slider-ai:28984") == "task:slider-ai:28984"
    hashed = helper.stable_source("/home/qa/.env", "scope")
    assert hashed != "/home/qa/.env"
    assert len(hashed) == 64 and all(c in "0123456789abcdef" for c in hashed)


def test_hash_query_is_stable_and_does_not_expose_text():
    helper = load_helper()
    first = helper.hash_query("slider_context_search", {"query": "секретная фраза", "limit": 5})
    second = helper.hash_query("slider_context_search", {"limit": 5, "query": "секретная фраза"})
    assert first == second and len(first) == 64
    assert "секретная" not in first


def test_result_count_reads_only_counters():
    helper = load_helper()
    assert helper.result_count({"items": [1, 2], "text": "ignore"}) == 2
    assert helper.result_count([1, 2, 3]) == 3
    assert helper.result_count({"total": 7, "body": "ignore"}) == 7
    assert helper.result_count(None) == 0


def test_record_retrieval_calls_cli_without_payload(monkeypatch):
    helper = load_helper()
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    helper.record_retrieval(
        channel="slider-context",
        source="task:slider-ai:28984",
        query_hash="a" * 64,
        count=3,
        started=helper.time.monotonic() - 0.25,
        session="ses_abc123",
    )
    command, kwargs = calls[0]
    joined = " ".join(command)
    assert "--channel" in command and "slider-context" in command
    assert "--result-count" in command and "3" in command
    assert "task:slider-ai:28984" in joined
    assert "секретная" not in joined
    assert kwargs["timeout"] == 3 and kwargs["check"] is False


def test_record_retrieval_swallows_cli_failure(monkeypatch):
    helper = load_helper()

    def fail_run(*_args, **_kwargs):
        raise OSError("node unavailable")

    monkeypatch.setattr(helper.subprocess, "run", fail_run)
    helper.record_retrieval(
        channel="other",
        source="qa-memory",
        query_hash="b" * 64,
        count=0,
        started=helper.time.monotonic(),
    )
