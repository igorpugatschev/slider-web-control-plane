"""Проверки стабильного канала контекста: разбор ссылок, манифест, delta."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/context_fetch.py"


def load_module():
    spec = importlib.util.spec_from_file_location("context_fetch", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def run(*args: str) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, cwd=ROOT, check=False,
    )
    return result.returncode, json.loads(result.stdout) if result.stdout.strip() else {}


def test_task_id_from_url_variants():
    module = load_module()
    url = "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28614/"
    assert module.task_id_from_url(url) == "28614"
    with pytest.raises(SystemExit) as excinfo:
        module.task_id_from_url("https://example.com/")
    assert excinfo.value.code == 2


def test_canonical_task_entry_accepts_numeric_id():
    module = load_module()
    assert (
        module.canonical_task_entry("28614")
        == "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28614/"
    )
    assert (
        module.canonical_task_entry(
            "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28614/"
        )
        == "https://tracker.example.internal/workgroups/group/16/tasks/task/view/28614/"
    )


def test_canonical_task_entry_rejects_non_positive_id():
    module = load_module()
    with pytest.raises(SystemExit) as excinfo:
        module.canonical_task_entry("0")
    assert excinfo.value.code == 2


def test_node_id_from_url_preserves_frame_reference():
    module = load_module()
    url = "https://www.figma.com/design/example-figma-file-key/Name?node-id=14512-98114&t=abc"
    assert module.node_id_from_url(url) == "14512:98114"
    assert module.node_id_from_url("https://www.figma.com/design/example-figma-file-key/Name") is None


def test_figma_targets_dedupe_by_node_id_and_strip_tracking():
    module = load_module()
    bitrix = {"links": [
        {"kind": "FIGMA", "url": "https://www.figma.com/design/abc/Name?node-id=1-2"},
        {"kind": "FIGMA", "url": "https://www.figma.com/design/abc/Name?node-id=1-2&t=tracking-token"},
    ]}
    targets = module.figma_targets(bitrix, ["https://www.figma.com/design/abc/Name?node-id=1-2&t=xyz"])
    assert len(targets) == 1
    assert targets[0]["url"] == "https://www.figma.com/design/abc/Name?node-id=1-2"


def test_same_node_in_different_figma_files_remains_two_sources():
    module = load_module()
    targets = module.figma_targets({}, [
        "https://www.figma.com/design/abc/Name?node-id=1-2",
        "https://www.figma.com/file/xyz/Name?node-id=1-2",
    ])
    assert len(targets) == 2
    assert {target["source_id"] for target in targets} == {"figma:abc:1:2", "figma:xyz:1:2"}


def test_discover_chat_target_from_card_attribute():
    module = load_module()
    discovered = module.discover_chat_target({"chat_id": "39262"}, [])
    assert discovered == [{
        "url": "https://tracker.example.internal/online/?IM_TASK=chat39262",
        "chat_id": "chat39262",
    }]
    assert module.discover_chat_target({"chat_id": "chat39342"}, [])[0]["chat_id"] == "chat39342"
    explicit = module.discover_chat_target(
        {"chat_id": "39262"},
        ["https://tracker.example.internal/online/?IM_TASK=chat99999&IM_MESSAGE=1"],
    )
    assert explicit[0]["chat_id"] == "chat99999"
    assert module.discover_chat_target({}, []) == []


def test_chat_targets_extract_chat_id():
    module = load_module()
    targets = module.chat_targets([
        "https://tracker.example.internal/online/?IM_TASK=chat39262&IM_MESSAGE=1032148",
        "https://tracker.example.internal/online/?IM_TASK=chat39262&IM_MESSAGE=1032692",
        "https://tracker.example.internal/online/",
    ])
    assert len(targets) == 1 and targets[0]["chat_id"] == "chat39262"


def test_figma_targets_dedupes_and_requires_node_id():
    module = load_module()
    bitrix = {
        "links": [
            {"kind": "FIGMA", "url": "https://www.figma.com/design/abc/Name?node-id=1-2"},
            {"kind": "FIGMA", "url": "https://www.figma.com/design/abc/Name?node-id=1-2"},
            {"kind": "FIGMA", "url": "https://www.figma.com/design/abc/Name"},
            {"kind": "OTHER", "url": "https://example.com/x?node-id=9-9"},
        ]
    }
    targets = module.figma_targets(bitrix, ["https://www.figma.com/design/abc/Name?node-id=3-4"])
    assert sorted(t["node_id"] for t in targets) == ["1:2", "3:4"]
    assert all("node-id=" in t["url"] for t in targets)


def test_wiki_targets_deduplicate_tracking_variants():
    module = load_module()
    bitrix = {"links": [
        {"kind": "YANDEX_WIKI", "url": "https://wiki.example.internal/homepage/slider/req/?t=1"},
        {"kind": "YANDEX_WIKI", "url": "https://wiki.example.internal/homepage/slider/req/#section"},
    ]}
    assert module.wiki_targets(bitrix) == [{
        "url": "https://wiki.example.internal/homepage/slider/req/",
        "slug": "homepage/slider/req",
    }]


def test_fetch_wiki_reports_typed_gap_without_browser_fallback(monkeypatch, tmp_path):
    module = load_module()
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 2, "LINKED CONTEXT BLOCKED [INCOMPLETE_CONTEXT]", "")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    result = module.fetch_wiki(
        {"url": "https://wiki.example.internal/homepage/slider/req/", "slug": "homepage/slider/req"},
        tmp_path, ".env", 10,
    )
    assert result["typed_gap"] == "INCOMPLETE_CONTEXT"
    assert commands[0][2:4] == ["--mode", "resolve"]
    assert all("browser" not in part for part in commands[0])


def test_sha256_file_and_diff_sources(tmp_path):
    module = load_module()
    artifact = tmp_path / "mockup.png"
    artifact.write_bytes(b"png-bytes")
    first = module.sha256_file(artifact)
    assert first and len(first) == 64
    assert module.sha256_file(tmp_path / "absent.png") is None

    current = [
        {"id": "bitrix:card", "sha256": "aaa"},
        {"id": "figma:1:2", "sha256": "bbb"},
    ]
    previous = {
        "sources": [
            {"id": "bitrix:card", "sha256": "aaa"},
            {"id": "figma:1:2", "sha256": "old"},
        ]
    }
    assert module.diff_sources(previous, current) == ["figma:1:2"]
    assert module.diff_sources(None, current) == ["bitrix:card", "figma:1:2"]
    assert module.diff_sources(previous, previous["sources"]) == []


def test_fetch_requires_valid_task_url(tmp_path):
    code, payload = run("fetch", "https://example.com/no-task", "--out-dir", str(tmp_path))
    assert code == 2
    assert payload["typed_gap"] == "BAD_TASK_URL"


def test_bitrix_bundle_does_not_open_wiki_links(monkeypatch, tmp_path):
    module = load_module()
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 2, "", "blocked")

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    module.fetch_bitrix("https://example.test/task/1", tmp_path / "task.json", 10)
    assert len(commands) == 1
    assert "--resolve-linked-context" not in commands[0]


@pytest.mark.parametrize("attachments", [[], [{"id": "file:1"}]])
def test_bundle_reuses_complete_rest_chat_without_browser_reader(monkeypatch, tmp_path, attachments):
    module = load_module()
    context = {
        "task_id": 28746,
        "title": "Task",
        "description": "",
        "transport": "BITRIX_HTTP_API",
        "authenticated": True,
        "attachments_status": "complete",
        "chat_status": "complete",
        "chat_id": 10,
        "messages": [{"id": 1, "text": "ok"}],
        "attachments": attachments,
        "links": [],
    }

    def fake_fetch_bitrix(task_url, target, timeout):
        target.write_text(json.dumps(context), encoding="utf-8")
        return context, {"status": "RESOLVED", "channel": "bitrix-rest"}

    monkeypatch.setattr(module, "fetch_bitrix", fake_fetch_bitrix)
    monkeypatch.setattr(
        module,
        "fetch_chat",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("browser chat must not run")),
    )
    args = argparse.Namespace(
        task_url="28746", out_dir=str(tmp_path), refresh=True, timeout=10,
        chat_url=[], figma_url=[], env_path=".env",
    )
    assert module.command_fetch(args) == 0
    manifest = json.loads((tmp_path / "28746" / "manifest.json").read_text())
    chat = next(item for item in manifest["sources"] if item["kind"] == "BITRIX_CHAT")
    assert chat["channel"] == "bitrix-rest-embedded"
    assert all(source["last_successful_check"] for source in manifest["sources"])
    assert manifest["coverage"] == {
        "discovery": "COMPLETE", "attachments": "NOT_READ" if attachments else "EVIDENCED_EMPTY",
    }


@pytest.mark.parametrize("tampered", [False, True])
def test_cached_bundle_preserves_fetch_time_and_figma_artifact(tmp_path, tampered):
    module = load_module()
    directory = tmp_path / "28746"
    directory.mkdir()
    card = directory / "bitrix.json"
    card.write_text(json.dumps({
        "transport": "BITRIX_HTTP_API", "chat_status": "complete",
        "chat_id": 10, "messages": [], "links": [],
    }))
    design = directory / "design.json"
    design.write_text('{"name":"Схема"}')
    fetched = "2026-01-01T00:00:00+00:00"
    sources = [
        {"id": "bitrix:card", "retrieved_at": fetched, "last_successful_check": fetched, "sha256": module.sha256_file(card)},
        {"id": "chat:chat10", "retrieved_at": fetched, "last_successful_check": fetched, "sha256": module.sha256_file(card)},
        {"id": "figma:abc:1:2", "status": "RESOLVED", "channel": "figma-rest",
         "path": str(design), "sha256": module.sha256_file(design),
          "retrieved_at": fetched, "last_successful_check": fetched},
    ]
    (directory / "manifest.json").write_text(json.dumps({"sources": sources}))
    if tampered:
        changed_card = json.loads(card.read_text())
        changed_card["title"] = "Изменённый кэш"
        card.write_text(json.dumps(changed_card))
    args = argparse.Namespace(
        task_url="28746", out_dir=str(tmp_path), refresh=False, timeout=10,
        chat_url=[], figma_url=["https://www.figma.com/design/abc/Name?node-id=1-2"],
        env_path=".env",
    )
    assert module.command_fetch(args) == 0
    result = json.loads((directory / "manifest.json").read_text())
    assert all(source["retrieved_at"] == fetched for source in result["sources"])
    for source in result["sources"]:
        changed_cache = tampered and source["kind"] in {"BITRIX_CARD", "BITRIX_CHAT"}
        assert source["last_successful_check"] == (None if changed_cache else fetched)
        if changed_cache:
            assert source["typed_gap"] == "CACHE_ARTIFACT_CHANGED"
    assert result["coverage"] == {"discovery": "UNKNOWN", "attachments": "UNKNOWN", "designs": "PARTIAL"}
    figma = next(source for source in result["sources"] if source["kind"] == "FIGMA_DESIGN")
    assert figma["path"] == str(design)
    assert figma["sha256"] == sources[2]["sha256"]
    chat = next(source for source in result["sources"] if source["kind"] == "BITRIX_CHAT")
    assert chat["sha256"] == module.sha256_file(card)
