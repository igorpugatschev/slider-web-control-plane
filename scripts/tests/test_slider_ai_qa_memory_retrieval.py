"""Проверка телеметрии выборки QA process memory."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/slider_ai_qa_memory.py"


def load_module():
    spec = importlib.util.spec_from_file_location("slider_ai_qa_memory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_context_command_records_retrieval(monkeypatch, tmp_path, capsys):
    module = load_module()
    store = tmp_path / "entries.jsonl"
    store.write_text(
        json.dumps({
            "id": "proc-test",
            "type": "workflow",
            "title": "Правило тестирования",
            "body": "Сначала проверь исправление, затем смежный регресс.",
            "tags": ["process"],
            "source": "reviewed",
            "created_at": "2026-11-20T00:00:00+00:00",
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    recorded = []

    def fake_record(**kwargs):
        recorded.append(kwargs)

    monkeypatch.setattr(module, "record_retrieval", fake_record)
    args = argparse.Namespace(
        store=str(store), command="context", query="правило", limit=5, max_chars=320,
    )
    assert module.context_entries(args) == 0
    assert "Правило тестирования" in capsys.readouterr().out
    assert len(recorded) == 1
    event = recorded[0]
    assert event["channel"] == "other"
    assert event["count"] == 1
    assert "правило" not in event["query_hash"]
    assert "qa-memory" in event["source"]
