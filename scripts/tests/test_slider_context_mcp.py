"""Проверки Slider Context MCP: контракт bundle и stdio-протокол."""

from __future__ import annotations

import importlib.util
import hashlib
import inspect
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/slider_context_mcp.py"


def load_module():
    spec = importlib.util.spec_from_file_location("slider_context_mcp", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def sample_manifest(**overrides):
    manifest = {
        "schema_version": 1,
        "task_id": 28746,
        "task_url": "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28746/",
        "generated_at": "2026-09-25T00:00:00+00:00",
        "sources": [
            {
                "id": "bitrix:card",
                "kind": "BITRIX_CARD",
                "status": "RESOLVED",
                "channel": "bitrix-rest",
                "retrieved_at": "2026-09-25T00:00:00+00:00",
                "sha256": "a" * 64,
                "path": ".reports/context/28746/bitrix.json",
                "typed_gap": None,
            },
            {
                "id": "bitrix:chat:chat10",
                "kind": "BITRIX_CHAT",
                "status": "MESSAGES_READ",
                "channel": "bitrix-rest-embedded",
                "retrieved_at": "2026-09-25T00:00:00+00:00",
                "sha256": "b" * 64,
                "path": ".reports/context/28746/bitrix.json",
                "typed_gap": None,
            },
        ],
        "changed_sources": ["bitrix:card"],
        "gaps": [],
    }
    manifest.update(overrides)
    return manifest


def test_read_only_tool_call_records_retrieval_without_query_text(monkeypatch):
    module = load_module()
    recorded = []

    def fake_handler(arguments):
        return {"items": [{"revision_id": 1}], "query_echo": "секретная фраза"}

    def fake_record(**kwargs):
        recorded.append(kwargs)

    monkeypatch.setitem(module.TOOL_HANDLERS, "slider_context_search", fake_handler)
    monkeypatch.setattr(module, "record_retrieval", fake_record)
    message = {
        "method": "tools/call",
        "id": 7,
        "params": {
            "name": "slider_context_search",
            "arguments": {"scope_id": "task:slider-ai:28984", "query": "секретная фраза", "session_id": "ses_abc123"},
        },
    }
    response = module.handle_message(message)
    assert response["result"]["isError"] is False
    assert len(recorded) == 1
    event = recorded[0]
    assert event["channel"] == "slider-context"
    assert event["count"] == 1
    assert event["session"] == "ses_abc123"
    assert "секретная" not in event["query_hash"]
    assert "task:slider-ai:28984" in event["source"]


def test_rebase_tool_accepts_explicit_optional_inventory():
    module = load_module()
    tool = next(item for item in module.TOOLS if item["name"] == "slider_context_rebase_stage")
    schema = tool["inputSchema"]
    assert schema["properties"]["collection_revision_id"] == {"type": "integer", "minimum": 1}
    assert "collection_revision_id" not in schema["required"]


def test_qa_output_tool_accepts_reviews_required_by_pass_guard():
    module = load_module()
    tool = next(item for item in module.TOOLS if item["name"] == "slider_context_record_qa_output")
    payload = tool["inputSchema"]["properties"]["payload"]
    assert payload["additionalProperties"] is False
    assert payload["properties"]["visual_review"]["type"] == "object"
    assert payload["properties"]["acceptance_review"]["type"] == "object"


def test_complete_metadata_does_not_prove_bundle_readiness():
    module = load_module()
    report = module.validate_manifest(sample_manifest())
    assert report["metadata_verdict"] == "COMPLETE"
    assert report["ready_for_use"] is False
    assert report["missing_mandatory"] == []
    assert report["unresolved_sources"] == []


@pytest.mark.parametrize("case,integrity,completeness,freshness,verdict", [
    ("valid", "VALID", "COMPLETE", "FRESH", "COMPLETE"),
    ("missing", "INVALID", "COMPLETE", "FRESH", "INVALID"),
    ("changed", "INVALID", "COMPLETE", "FRESH", "INVALID"),
    ("unknown-hash", "UNKNOWN", "COMPLETE", "FRESH", "INCOMPLETE"),
    ("unknown-coverage", "VALID", "UNKNOWN", "FRESH", "INCOMPLETE"),
    ("unread-attachment", "VALID", "INCOMPLETE", "FRESH", "INCOMPLETE"),
    ("stale", "VALID", "COMPLETE", "STALE", "INCOMPLETE"),
    ("cache-only", "VALID", "COMPLETE", "UNKNOWN", "INCOMPLETE"),
    ("outside-root", "INVALID", "COMPLETE", "FRESH", "INVALID"),
    ("symlink-outside", "INVALID", "COMPLETE", "FRESH", "INVALID"),
    ("partial-design", "VALID", "INCOMPLETE", "FRESH", "INCOMPLETE"),
    ("future-check", "VALID", "COMPLETE", "UNKNOWN", "INCOMPLETE"),
    ("naive-check", "VALID", "COMPLETE", "UNKNOWN", "INCOMPLETE"),
])
def test_bundle_readiness_requires_verified_artifacts_coverage_and_network_check(
    tmp_path, monkeypatch, case, integrity, completeness, freshness, verdict,
):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    artifact = tmp_path / ".reports" / "card.json"
    artifact.parent.mkdir()
    artifact.write_text('{"description":"Проверенное требование"}', encoding="utf-8")
    manifest = sample_manifest(coverage={"discovery": "COMPLETE", "attachments": "EVIDENCED_EMPTY"})
    checked = datetime.now(UTC).isoformat()
    for source in manifest["sources"]:
        source.update(path=str(artifact), sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                      last_successful_check=checked)
    if case == "missing":
        artifact.unlink()
    elif case == "changed":
        artifact.write_text("Изменён после фиксации хеша", encoding="utf-8")
    elif case == "unknown-hash":
        manifest["sources"][0]["sha256"] = None
    elif case == "unknown-coverage":
        del manifest["coverage"]
    elif case == "unread-attachment":
        manifest["coverage"]["attachments"] = "NOT_READ"
    elif case == "stale":
        manifest["sources"][0]["last_successful_check"] = (datetime.now(UTC) - timedelta(minutes=16)).isoformat()
    elif case == "cache-only":
        del manifest["sources"][0]["last_successful_check"]
        manifest["sources"][0]["retrieved_at"] = checked
    elif case in {"outside-root", "symlink-outside"}:
        outside = tmp_path / "outside.json"
        outside.write_bytes(artifact.read_bytes())
        if case == "symlink-outside":
            link = artifact.parent / "linked.json"
            link.symlink_to(outside)
            outside = link
        manifest["sources"][0]["path"] = str(outside)
    elif case == "partial-design":
        manifest["sources"].append({**manifest["sources"][0], "id": "figma:abc:1:2", "kind": "FIGMA_DESIGN"})
    elif case == "future-check":
        manifest["sources"][0]["last_successful_check"] = (datetime.now(UTC) + timedelta(minutes=1)).isoformat()
    elif case == "naive-check":
        manifest["sources"][0]["last_successful_check"] = "2026-11-05T00:00:00"
    response = module.validate_manifest(manifest)
    assert response["verdict"] == verdict
    assert response["integrity"] == integrity
    assert response["completeness"] == completeness
    assert response["freshness"] == freshness
    assert response["ready_for_use"] is (case == "valid")


def test_validate_incomplete_on_typed_gap():
    module = load_module()
    manifest = sample_manifest()
    manifest["sources"][1]["typed_gap"] = "INCOMPLETE_CONTEXT"
    manifest["gaps"] = ["bitrix:chat:chat10:INCOMPLETE_CONTEXT"]
    report = module.validate_manifest(manifest)
    assert report["metadata_verdict"] == "INCOMPLETE"
    assert report["unresolved_sources"] == [
        {"id": "bitrix:chat:chat10", "typed_gap": "INCOMPLETE_CONTEXT"}
    ]


def test_validate_invalid_on_missing_required_field():
    module = load_module()
    manifest = sample_manifest()
    del manifest["sources"][0]["channel"]
    report = module.validate_manifest(manifest)
    assert report["verdict"] == "INVALID"
    assert any("channel" in err for err in report["errors"])


def test_validate_incomplete_when_chat_not_read():
    module = load_module()
    manifest = sample_manifest()
    manifest["sources"][1]["status"] = "NOT_READ"
    report = module.validate_manifest(manifest)
    assert report["metadata_verdict"] == "INCOMPLETE"
    assert "BITRIX_CHAT" in report["missing_mandatory"]


@pytest.mark.parametrize("case", ["card", "attachment", "global_gap"])
def test_unread_source_or_global_gap_prevents_completion(case):
    manifest = sample_manifest()
    if case == "card":
        manifest["sources"][0]["status"] = "NOT_READ"
    elif case == "attachment":
        manifest["sources"].append({
            **manifest["sources"][0], "id": "attachment:1",
            "kind": "BITRIX_ATTACHMENT", "status": "NOT_READ",
        })
    else:
        manifest["gaps"] = ["UNREAD_REQUIRED_SOURCE"]
    report = load_module().validate_manifest(manifest)
    assert report["metadata_verdict"] == "INCOMPLETE"
    assert report["ready_for_use"] is False


def test_manifest_summary_shape():
    module = load_module()
    summary = module.manifest_summary(sample_manifest())
    assert summary["task_id"] == 28746
    assert summary["source_count"] == 2
    assert summary["changed_sources"] == ["bitrix:card"]
    assert summary["sources"][0]["kind"] == "BITRIX_CARD"


def test_tools_list_has_expected_tools():
    module = load_module()
    response = module.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {tool["name"] for tool in response["result"]["tools"]}
    assert names == {
        "slider_context_load_skill",
        "slider_context_fetch_task",
        "slider_context_get_manifest",
        "slider_context_validate_completeness",
        "slider_bitrix_get_task",
        "slider_wiki_read_page",
        "slider_figma_get_node",
        "slider_figma_get_file",
        "slider_context_append",
        "slider_context_link",
        "slider_context_link_context",
        "slider_context_get_relations",
        "slider_context_diff_snapshots",
        "slider_context_snapshot",
        "slider_context_read",
        "slider_context_read_part",
        "slider_context_list_context",
        "slider_context_search",
        "slider_context_get_event",
        "slider_context_start_stage",
        "slider_context_start_qa_stage",
        "slider_context_record_qa_output",
        "slider_context_checkpoint_stage",
        "slider_context_complete_stage",
        "slider_context_rebase_stage",
        "slider_context_stop_stage",
        "slider_context_get_stage",
        "slider_context_list_stages",
        "slider_context_start_refresh",
        "slider_context_finish_refresh",
        "slider_context_get_source",
        "slider_context_get_delivery_health",
        "slider_context_retire_scope",
        "slider_context_expire_events",
        "slider_context_plan_scope_collection",
        "slider_context_collect_scope",
    }
    for tool in response["result"]["tools"]:
        assert tool["inputSchema"]["type"] == "object"


def test_initialize_handshake_echoes_protocol():
    module = load_module()
    response = module.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
        }
    )
    assert response["result"]["protocolVersion"] == "2024-11-05"
    assert response["result"]["serverInfo"]["name"] == "slider-context"
    assert "tools" in response["result"]["capabilities"]


def test_notifications_have_no_response():
    module = load_module()
    assert module.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_unknown_tool_is_error_result(monkeypatch):
    module = load_module()
    response = module.handle_message(
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}
    )
    assert response["result"]["isError"] is True


def test_tool_call_validate_uses_manifest(monkeypatch):
    module = load_module()
    monkeypatch.setattr(module, "load_manifest", lambda task_id: sample_manifest())
    response = module.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "slider_context_validate_completeness", "arguments": {"task_id": 28746}},
        }
    )
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["metadata_verdict"] == "COMPLETE"
    assert payload["ready_for_use"] is False
    assert response["result"]["isError"] is False


def test_schema_accepts_sample_manifest():
    jsonschema = __import__("jsonschema")
    schema = json.loads((ROOT / "configs/schemas/slider-context-bundle.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(instance=sample_manifest(), schema=schema)


def test_schema_rejects_source_without_channel():
    jsonschema = __import__("jsonschema")
    schema = json.loads((ROOT / "configs/schemas/slider-context-bundle.schema.json").read_text(encoding="utf-8"))
    manifest = sample_manifest()
    del manifest["sources"][0]["channel"]
    import pytest

    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=manifest, schema=schema)


def test_validate_accepts_string_task_id_and_normalizes():
    module = load_module()
    manifest = sample_manifest(task_id="28692")
    report = module.validate_manifest(manifest)
    assert report["metadata_verdict"] == "COMPLETE"
    assert report["task_id"] == 28692
    assert module.manifest_summary(manifest)["task_id"] == 28692


def test_stdio_end_to_end():
    process = subprocess.Popen(
        [sys.executable, str(SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=ROOT,
    )
    assert process.stdin and process.stdout
    try:
        process.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
                }
            )
            + "\n"
        )
        process.stdin.flush()
        init = json.loads(process.stdout.readline())
        assert init["result"]["serverInfo"]["name"] == "slider-context"

        process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
        process.stdin.flush()
        tools = json.loads(process.stdout.readline())
        assert any(tool["name"] == "slider_context_append" for tool in tools["result"]["tools"])
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.parametrize(
    ("task_ref", "flag"),
    [
        ("29008", "--task-id"),
        ("https://tracker.example.internal/workgroups/group/16/tasks/task/view/29008/", "--task-url"),
    ],
)
def test_bitrix_reader_uses_file_result_and_supported_cli(monkeypatch, tmp_path, task_ref, flag):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)

    def run_reader(command, **kwargs):
        assert command[:2] == [sys.executable, str(ROOT / "scripts/bitrix-task-read.py")]
        assert command[2:4] == [flag, task_ref]
        assert command[4] == "--output"
        assert len(command) == 6
        assert kwargs["timeout"] == 150
        output = Path(command[5])
        output.write_text(json.dumps({
            "task_id": 29008, "title": "Проверка чтения", "description": "Описание",
            "transport": "BITRIX_HTTP_API", "chat_status": "complete",
            "messages": [{"id": "1"}], "attachments": [], "links": [],
        }), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "BITRIX TASK CONTEXT READY: task=29008", "")

    monkeypatch.setattr(module.subprocess, "run", run_reader)
    response = module.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "slider_bitrix_get_task", "arguments": {"task_ref": task_ref}},
    })["result"]
    assert response["isError"] is False
    summary = json.loads(response["content"][0]["text"])
    assert summary["task_id"] == 29008
    assert summary["transport"] == "BITRIX_HTTP_API"
    assert summary["chat_status"] == "complete"
    assert summary["messages_total"] == 1
    assert summary["description_chars"] == len("Описание")


@pytest.mark.parametrize("acknowledged", [True, False])
@pytest.mark.parametrize("indent", [None, 2])
def test_capture_reader_requires_storage_acknowledgement(monkeypatch, tmp_path, acknowledged, indent):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setenv("SLIDER_CONTEXT_HOME", str(tmp_path / "shared-context"))
    receipt = {"store_id": "store", "event_id": "event", "revision_id": 7}

    def run_reader(command, **kwargs):
        assert command[command.index("--context-home") + 1] == str(tmp_path / "shared-context")
        assert command[command.index("--scope") + 1] == "task:example"
        assert command[command.index("--session-id") + 1] == "reader-session"
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({"linked_context": {"body": "Требование"}}))
        stdout = json.dumps({"context_receipt": receipt}, indent=indent) + "\n" if acknowledged else ""
        return subprocess.CompletedProcess(command, 0, stdout + "WIKI READY", "")

    monkeypatch.setattr(module.subprocess, "run", run_reader)
    response = module.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "slider_wiki_read_page", "arguments": {
            "url": "https://wiki.example.internal/homepage/", "scope_id": "task:example",
            "session_id": "reader-session"}}})["result"]
    assert response["isError"] is not acknowledged
    if acknowledged:
        assert json.loads(response["content"][0]["text"])["context_receipt"] == receipt
    else:
        assert "CONTEXT_RECEIPT_MISSING" in response["content"][0]["text"]


def test_figma_tools_read_project_env_explicitly(monkeypatch, tmp_path):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    calls = []

    def run_reader(args, timeout):
        calls.append(args)
        return {"status": "RESOLVED", "channel": "figma-rest-api", "typed_gaps": []}

    monkeypatch.setattr(module, "_run", run_reader)
    url = "https://www.figma.com/design/key/File?node-id=1-2"
    module.tool_figma_get_node(url)
    module.tool_figma_get_file(url)

    assert len(calls) == 2
    for args in calls:
        assert args[args.index("--env-path") + 1] == str(tmp_path / ".env")


def test_unscoped_figma_node_reads_keep_concurrent_artifacts_separate(monkeypatch, tmp_path):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    first_url = "https://www.figma.com/design/key/File?node-id=1-2"
    second_url = "https://www.figma.com/design/key/File?node-id=1-3"
    urls = [first_url, second_url, first_url]
    concurrent_reads = Barrier(len(urls))

    def run_reader(args, timeout):
        assert "--image" in args
        out_dir = Path(args[args.index("--out-dir") + 1])
        properties = out_dir / "frame-properties.json"
        screenshot = out_dir / "frame-node.png"
        url = args[2]
        concurrent_reads.wait(timeout=5)
        properties.write_text(json.dumps({"url": url}), encoding="utf-8")
        screenshot.write_bytes(url.encode())
        return {"status": "RESOLVED", "channel": "figma-rest-api", "artifacts": [str(properties), str(screenshot)]}

    monkeypatch.setattr(module, "_run", run_reader)
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        results = list(pool.map(lambda url: module.tool_figma_get_node(url, image=True), urls))

    artifacts = [tuple(map(Path, result["artifacts"])) for result in results]
    assert len({path.parent for path, _ in artifacts}) == len(urls)
    for url, (properties, screenshot) in zip(urls, artifacts, strict=True):
        assert json.loads(properties.read_text(encoding="utf-8")) == {"url": url}
        assert screenshot.read_bytes() == url.encode()


def test_figma_node_reader_allows_slow_rest_response():
    module = load_module()
    timeout = inspect.signature(module.tool_figma_get_node).parameters["timeout"].default
    assert timeout >= 300
    assert module.tool_figma_get_node.__name__ == "tool_figma_get_node"


@pytest.mark.parametrize("outcome", ["timeout", "missing-output", "reader-error"])
def test_bitrix_reader_never_reuses_old_output(monkeypatch, tmp_path, outcome):
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    output = tmp_path / ".reports/context/bitrix-granular/29008.json"
    output.parent.mkdir(parents=True)
    output.write_text('{"task_id": 29008, "title": "Устаревшие данные"}', encoding="utf-8")

    def run_reader(command, **kwargs):
        assert not output.exists()
        assert kwargs["timeout"] == 150
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, 2 if outcome == "reader-error" else 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", run_reader)
    response = module.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "slider_bitrix_get_task", "arguments": {"task_ref": "29008"}},
    })["result"]
    assert response["isError"] is True
    assert not output.exists()
    assert "Устаревшие данные" not in response["content"][0]["text"]


def test_wiki_reader_json_read_from_output_file(monkeypatch, tmp_path):
    """Wiki-ридер печатает человекочитаемую строку, JSON лежит в --output."""
    module = load_module()
    monkeypatch.setattr(module, "ROOT", tmp_path)

    def run_reader(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text(
            json.dumps({
                "readiness": {
                    "url": "https://wiki.example.internal/homepage/",
                    "authenticated": "True",
                    "channel": "yandex-wiki-public-api-v1",
                    "recovery": "not_needed",
                },
                "linked_context": {
                    "kind": "YANDEX_WIKI",
                    "url": "https://wiki.example.internal/homepage/",
                    "authenticated": "True",
                    "channel": "yandex-wiki-public-api-v1",
                    "title": "Главная страница",
                    "body": "текст страницы",
                },
                "recovery": "not_needed",
            }),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            command,
            0,
            "YANDEX WIKI CONTEXT READY: host=wiki.example.internal path=/homepage/ "
            "authenticated=true channel=yandex-wiki-public-api-v1\n",
            "",
        )

    monkeypatch.setattr(module.subprocess, "run", run_reader)
    result = module.tool_wiki_read_page("https://wiki.example.internal/homepage/")

    assert result["status"] == "READY"
    assert result["channel"] == "yandex-wiki-public-api-v1"
    assert result["authenticated"] == "True"
    assert result["title"] == "Главная страница"
    assert result["body_length"] == len("текст страницы")
    assert result["typed_gap"] is None
    assert Path(result["path"]).exists()
