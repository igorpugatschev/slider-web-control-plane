"""Контрактные проверки stdio-MCP qa-knowledge."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/qa_knowledge_mcp.py"


def load_module():
    spec = importlib.util.spec_from_file_location("qa_knowledge_mcp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_all_tools_are_read_only(monkeypatch):
    module = load_module()
    assert module.TOOLS
    for tool in module.TOOLS:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
    assert not any("write" in tool["name"] or "mutate" in tool["name"] for tool in module.TOOLS)
    response = module.handle_message({"method": "tools/list", "id": 1})
    assert [tool["name"] for tool in response["result"]["tools"]] == [tool["name"] for tool in module.TOOLS]


def test_tool_call_records_only_hashes(monkeypatch):
    module = load_module()
    recorded = []
    monkeypatch.setitem(module.TOOL_HANDLERS, "qa_facts_search", lambda args: {
        "items": [{"id": "qa-output:test"}], "gaps": [], "freshness": {}
    })
    monkeypatch.setattr(module, "record_retrieval", lambda **kwargs: recorded.append(kwargs))
    response = module.handle_message({
        "method": "tools/call", "id": 2, "params": {
            "name": "qa_facts_search",
            "arguments": {"query": "canary-secret", "session_id": "ses_abc123", "limit": 3},
        },
    })
    assert response["result"]["isError"] is False
    assert "canary-secret" not in json.dumps(response)
    assert len(recorded) == 1
    event = recorded[0]
    assert event["channel"] == "qa-knowledge"
    assert event["count"] == 1
    assert len(event["query_hash"]) == 64
    assert event["session"] == "ses_abc123"


def test_rag_version_excludes_time_and_keeps_payload_private(monkeypatch):
    module = load_module()
    recorded = []
    payload = dict(items=[{"path": "canary-secret"}], versions={"editor": "a"}, reused=2, gaps=[])
    monkeypatch.setitem(module.TOOL_HANDLERS, "rag_explore", lambda args: payload)
    monkeypatch.setattr(module, "record_retrieval", lambda **kwargs: recorded.append(kwargs))
    for elapsed, sha in [(1, "a"), (5, "a"), (5, "b")]:
        payload.update(elapsed_ms=elapsed, versions={"editor": sha})
        module.handle_message({"method": "tools/call", "id": elapsed, "params": {
            "name": "rag_explore", "arguments": {"query": "canary-secret", "session_id": "ses_probe"}}})
    assert "canary-secret" not in json.dumps(recorded)
    assert recorded[0]["rag"]["version"] == recorded[1]["rag"]["version"] != recorded[2]["rag"]["version"]
    assert recorded[0]["rag"]["reused"] == 2


def test_unknown_tool_is_error_without_telemetry(monkeypatch):
    module = load_module()
    recorded = []
    monkeypatch.setattr(module, "record_retrieval", lambda **kwargs: recorded.append(kwargs))
    response = module.handle_message({"method": "tools/call", "id": 3, "params": {"name": "retire_scope", "arguments": {}}})
    assert response["result"]["isError"] is True
    assert recorded == []


def test_initialize_and_ping():
    module = load_module()
    initialized = module.handle_message({"method": "initialize", "id": 4, "params": {"protocolVersion": "2025-06-18"}})
    assert initialized["result"]["serverInfo"]["name"] == "qa-knowledge"
    assert module.handle_message({"method": "ping", "id": 5})["result"] == {}
