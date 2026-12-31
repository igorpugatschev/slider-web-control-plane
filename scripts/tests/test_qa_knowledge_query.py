"""Контрактные проверки read-only qa-knowledge CLI."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/qa_knowledge_query.py"


def load_module():
    spec = importlib.util.spec_from_file_location("qa_knowledge_query", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def knowledge(tmp_path, monkeypatch):
    module = load_module()
    db = tmp_path / "context.sqlite3"
    connection = sqlite3.connect(db)
    connection.executescript(
        """
        CREATE VIRTUAL TABLE content_search USING fts5(hash UNINDEXED, body);
        CREATE TABLE contents (hash TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE items (id TEXT PRIMARY KEY, current_revision INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE revisions (
            id INTEGER PRIMARY KEY, item_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
            content_hash TEXT NOT NULL, provenance TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE scopes (id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 1);
        """
    )
    connection.execute("INSERT INTO scopes(id) VALUES (?)", ("28984",))
    connection.execute("INSERT INTO scopes(id) VALUES (?)", ("task:slider-ai:28984",))
    body = {
        "kind": "qa-output",
        "payload": {
            "status": "COMPLETED",
            "summary": "Проверенный инвентарь вложений и квитанций сохранён в редакции 1338.",
            "task_id": 28984,
            "candidate": {"source_sha": "a" * 40},
            "evidence_path": ".reports/context/28984/sample.json",
            "channel": "analysis",
        },
        "owner": "opencode",
        "secret_canary": "canary-secret-never-returned",
    }
    raw = json.dumps(body)
    connection.execute("INSERT INTO contents(hash, body) VALUES (?, ?)", ("b" * 64, raw))
    connection.execute("INSERT INTO content_search(hash, body) VALUES (?, ?)", ("b" * 64, raw))
    connection.execute("INSERT INTO items(id, current_revision) VALUES (?, 1)", ("qa-output:test",))
    connection.execute(
        "INSERT INTO revisions(id, item_id, ordinal, content_hash, provenance, created_at) VALUES (1, ?, 1, ?, ?, ?)",
        ("qa-output:test", "b" * 64, json.dumps({"channel": "qa-output"}), "2026-11-25T00:00:00+00:00"),
    )
    connection.commit()
    connection.close()
    docs = tmp_path / "qa-docs"
    (docs / "docs").mkdir(parents=True)
    (docs / "docs" / "cases.md").write_text(
        "# Случай 28984\n\nTC-28984-001 проверяет канонический путь.\n", encoding="utf-8"
    )
    autotests = tmp_path / "autotests"
    (autotests / "tests/ui").mkdir(parents=True)
    (autotests / "tests/ui/test_case.py").write_text(
        "# 28984\ndef test_canonical_path():\n    assert True\n", encoding="utf-8"
    )

    def git(*args):
        subprocess.run(["git", "-C", str(autotests), *args], check=True, capture_output=True)

    git("init", "-b", "main")
    git("add", "tests")
    git("-c", "user.name=QA", "-c", "user.email=qa@example.invalid", "commit", "-m", "accepted")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("switch", "-c", "codex/qa-28984")
    (autotests / "tests/ui/test_case.py").write_text("def test_draft_only(): pass\n", encoding="utf-8")
    monkeypatch.setattr(module, "DB_PATH", db)
    monkeypatch.setattr(module, "QA_DOCS_PATH", docs)
    monkeypatch.setenv("SLIDER_AUTOTESTS_ROOT", str(autotests))
    return module


def test_facts_return_normalized_pointers_without_raw_text(knowledge):
    payload = knowledge.search_facts("28984")
    assert payload["items"]
    item = payload["items"][0]
    assert item["id"] == "qa-output:test"
    assert item["status"] == "COMPLETED"
    assert item["summary"] == "Проверенный инвентарь вложений и квитанций сохранён в редакции 1338."
    assert item["candidate_sha"] == "a" * 40
    assert item["evidence_path"] == ".reports/context/28984/sample.json"
    assert item["owner"] == "opencode"
    assert "canary" not in json.dumps(payload)


def test_docs_return_stable_id_and_path(knowledge):
    payload = knowledge.lookup_docs("TC-28984-001")
    assert payload["items"][0]["id"] == "TC-28984-001"
    assert payload["items"][0]["status"] == "ACCEPTED"
    assert payload["items"][0]["evidence_path"] == "docs/cases.md"
    assert "проверяет канонический путь" not in json.dumps(payload)


def test_tests_catalog_returns_test_node(knowledge):
    payload = knowledge.catalog_tests("28984")
    assert payload["items"][0]["id"] == "tests/ui/test_case.py::test_canonical_path"
    assert payload["items"][0]["source"] == "slider-autotests"
    assert not knowledge.catalog_tests("draft_only")["items"]


def test_bundle_combines_sources(knowledge):
    payload = knowledge.build_bundle("28984", "testing")
    assert {item["source"] for item in payload["items"]} == {
        "slider-context", "slider-qa-docs", "slider-autotests"
    }


def test_empty_docs_and_tests_have_distinct_gaps(knowledge, tmp_path, monkeypatch):
    empty_docs = tmp_path / "empty-docs"
    empty_docs.mkdir()
    monkeypatch.setattr(knowledge, "QA_DOCS_PATH", empty_docs)
    monkeypatch.setenv("SLIDER_AUTOTESTS_ROOT", str(tmp_path / "absent"))
    assert "NO_ACCEPTED_DOCS" in knowledge.lookup_docs("28984")["gaps"]
    assert "NO_AUTOTESTS" in knowledge.catalog_tests("28984")["gaps"]
    gaps = set(knowledge.build_bundle("28984", "testing")["gaps"])
    assert {"NO_ACCEPTED_DOCS", "NO_AUTOTESTS"}.issubset(gaps)


def test_bundle_rejects_invalid_task_id(knowledge):
    payload = knowledge.build_bundle("bad-id", None)
    assert payload["items"] == []
    assert "INVALID_TASK_ID" in payload["gaps"]


def test_bundle_reports_missing_context_scope(knowledge):
    connection = sqlite3.connect(knowledge.DB_PATH)
    connection.execute("DELETE FROM scopes")
    connection.commit()
    connection.close()
    payload = knowledge.build_bundle("29228", "context-review")
    assert payload["items"] == []
    assert "CONTEXT_SCOPE_MISSING" in payload["gaps"]


def test_stale_source_is_typed_gap(knowledge, tmp_path, monkeypatch):
    monkeypatch.setattr(knowledge, "DB_PATH", tmp_path / "missing.sqlite3")
    assert knowledge.build_bundle("28984", None)["gaps"] == ["CONTEXT_UNAVAILABLE"]
    payload = knowledge.search_facts("28984")
    assert "FRESHNESS_STALE" in payload["gaps"]
    assert payload["freshness"]["state"] == "STALE"
