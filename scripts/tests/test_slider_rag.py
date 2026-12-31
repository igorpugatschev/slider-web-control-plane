"""Публичные границы поиска, изоляция и жизненный цикл опубликованных снимков."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import slider_rag as rag
import slider_rag_impact as impact
from slider_context_store import Store


def publish(root):
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()
    git("add", ".")
    git("-c", "user.name=QA", "-c", "user.email=qa@example.invalid", "-c", "commit.gpgSign=false",
        "commit", "-qm", "Снимок")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return git("rev-parse", "HEAD")


@pytest.fixture
def docs(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    path = tmp_path / "docs/test-cases/check.md"
    path.parent.mkdir(parents=True)
    path.write_text("freshness_status: accepted\n\n## TC-A-01\n\nПроверка шрифта\n")
    publish(tmp_path)
    monkeypatch.setattr(rag.qa, "QA_DOCS_PATH", tmp_path)
    monkeypatch.setattr(rag.qa, "_autotests_root", lambda: None)
    return path


def test_remote_only_branch_does_not_switch_or_publish_tests(docs, monkeypatch):
    remote = docs.parents[2]
    local = remote / "reader"
    rag.git(remote, "branch", "-M", "main")
    rag.git(remote, "clone", "-q", "--single-branch", str(remote), str(local))
    rag.git(remote, "checkout", "-qb", "codex/qa-27022")
    (remote / "tests").mkdir()
    (remote / "tests/test_new.py").write_text("def test_new(): pass\n")
    rag.git(remote, "add", "tests")
    rag.git(remote, "-c", "user.name=QA", "-c", "user.email=qa@example.invalid",
            "-c", "commit.gpgSign=false", "commit", "-qm", "Новый тест")
    monkeypatch.setattr(rag.qa, "_autotests_root", lambda: local)
    refs = rag.git(local, "show-ref")
    result = impact.run("27022", None, None, task_id="27022")
    assert [t["symbol"] for t in result["task_index"]["candidates"]] == ["test_new"]
    assert not result["chains"] and "LINK_NOT_FOUND" in result["gaps"]
    assert rag.git(local, "show-ref") == refs
    assert not (local / "tests").exists()
    rag.git(local, "remote", "remove", "origin")
    rag.git(local, "update-ref", "refs/remotes/origin/main", "HEAD")
    unavailable = impact.run("27022", None, None, task_id="27022")
    assert unavailable["task_index"]["status"] == "STALE"
    assert not unavailable["task_index"]["candidates"]


def test_task_branch_isolation_conflicts_and_cleanup(docs, monkeypatch):
    root = docs.parents[2]
    monkeypatch.setattr(rag.qa, "_autotests_root", lambda: root)
    def git(*args):
        return rag.git(root, *args)

    git("remote", "add", "origin", str(root))
    git("checkout", "-qB", "main")
    tests = root / "tests"
    tests.mkdir()
    for name in ("old", "deleted", "shared", "changed", "keep"):
        (tests / f"{name}.py").write_text(f"def test_{name}(): pass\n")
    docs.write_text("freshness_status: accepted\n\n## TC-A-01 (Bitrix 29408)\n" + "".join(
        f"`tests/{name}.py::test_{name}`\n" for name in ("old", "deleted", "shared", "changed", "keep")))
    base = publish(root)
    git("checkout", "-qb", "codex/qa-29408")
    (tests / "old.py").rename(tests / "new.py")
    (tests / "deleted.py").unlink()
    (tests / "shared.py").write_text("def test_branch(): pass\n")
    (tests / "changed.py").write_text("\nasync def test_changed(): pass\n")
    head = publish(root)
    git("checkout", "-q", "main")
    (tests / "shared.py").write_text("def test_main(): pass\n")
    main = publish(root)
    before = impact.run("29408", None, None)
    result = impact.run("29408", None, None, task_id="29408")
    index = result["task_index"]
    assert (index["base"], index["head"], index["main"]) == (base, head, main)
    assert index["changes"] == {"tests/new.py": "ADDED", "tests/old.py": "DELETED",
                                "tests/deleted.py": "DELETED", "tests/shared.py": "CONFLICT",
                                "tests/changed.py": "MODIFIED"}
    assert {t["symbol"] for t in index["candidates"]} == {"test_old", "test_changed"}
    assert {(t["symbol"], t["origin"], t["sha"], t["execution"]) for t in result["chains"][0]["tests"]} == {
        ("test_keep", "ACCEPTED", main, "UNKNOWN"), ("test_changed", "TASK_BRANCH", head, "UNKNOWN")}
    assert impact.run("29408", None, None) == before
    assert git("branch", "--show-current").strip() == b"main"
    git("update-ref", "refs/heads/main", head)
    assert "STALE_MAIN" in impact.run("29408", None, None, task_id="29408")["gaps"]
    git("update-ref", "refs/remotes/origin/main", head)
    assert impact.run("29408", None, None, task_id="29408")["task_index"]["changes"] == {}
    git("update-ref", "-d", "refs/heads/codex/qa-29408")
    assert impact.run("29408", None, None, task_id="29408")["task_index"]["status"] == "MAIN_ONLY"


def test_snapshot_replacement_and_interrupted_update(docs, monkeypatch):
    args = {"repository": rag.DOCS, "query": "TC-A-01"}
    initial = rag.retrieve("search", args)["items"][0]
    root = docs.parents[2]
    moved = docs.rename(docs.with_name("moved.md"))
    moved.write_text(moved.read_text().replace("шрифта", "таблицы"))
    publish(root)
    assert rag.retrieve("search", dict(args, sha=initial["version"]))["conflicts"]
    updated = rag.retrieve("search", args)
    assert updated["items"][0]["path"].endswith("moved.md")
    assert not rag.retrieve("search", dict(args, query="шрифта"))["items"]
    monkeypatch.setattr(rag, "SCHEMA", rag.SCHEMA + 1)
    assert updated["items"] == rag.retrieve("search", args)["items"]
    moved.write_bytes(b"\xff")
    publish(root)
    stale = rag.retrieve("search", args)
    assert not stale["items"] and f"STALE:{rag.DOCS}" in stale["gaps"]
    moved.unlink()
    publish(root)
    assert not rag.retrieve("search", args)["items"]


def test_recheck_before_return_and_budget(docs, monkeypatch):
    args = {"repository": rag.DOCS, "query": "TC-A-01"}
    tiny = rag.retrieve("context", dict(args, budget=1))
    assert tiny["truncated"] and not tiny["items"] and tiny["rejected"][0]["reason"] == "budget"
    with pytest.raises(ValueError):
        rag.retrieve("search", dict(args, project="other"))
    sequence = iter([rag.revision(docs.parents[2]), "f" * 40])
    monkeypatch.setattr(rag, "revision", lambda root: next(sequence))
    result = rag.retrieve("search", args)
    assert "SOURCE_CHANGED" in result["gaps"] and not result["items"]


def test_scope_revocation_and_current_revision(docs, tmp_path, monkeypatch):
    store = Store(tmp_path / "state")
    monkeypatch.setattr(rag.qa, "DB_PATH", store.path)
    monkeypatch.setenv("SLIDER_RAG_SCOPE", "allowed")
    with store.connect() as db:
        store.append(db, "local", "данные", {"source": "test"}, ["allowed"])
        store.append(db, "other", "данные", {"source": "test"}, ["other"])
    args = {"query": "данные", "scope": "allowed"}
    assert rag.retrieve("context", args)["selected"] == ["local"]
    with store.connect() as db:
        store.append(db, "local", "замена", {"source": "test"}, ["allowed"])
    assert not rag.retrieve("context", args)["items"]
    monkeypatch.delenv("SLIDER_RAG_SCOPE")
    denied = rag.retrieve("context", dict(args, query="замена"))
    assert not denied["items"] and "SCOPE_DENIED" in denied["gaps"]
    assert "SCOPE_NOT_PROVIDED" in rag.retrieve("search", {"query": "12345"})["gaps"]


def test_missing_empty_and_unauthorized_scope_are_distinct(docs, tmp_path, monkeypatch):
    store = Store(tmp_path / "state")
    monkeypatch.setattr(rag.qa, "DB_PATH", store.path)
    monkeypatch.setenv("SLIDER_RAG_SCOPE", "archive")
    args = {"query": "12345", "scope": "archive"}
    assert "SCOPE_DENIED" in rag.retrieve("search", dict(args, scope="other"))["gaps"]
    assert "SCOPE_NOT_FOUND" in rag.retrieve("search", args)["gaps"]
    with store.connect() as db:
        db.execute("INSERT INTO scopes(id) VALUES ('archive')")
    result = rag.retrieve("search", args)
    assert "NO_SCOPED_FACTS" in result["gaps"] and "SCOPE_NOT_FOUND" not in result["gaps"]
    monkeypatch.setattr(rag.qa, "DB_PATH", tmp_path / "unavailable")
    result = rag.retrieve("search", args)
    assert "CONTEXT_UNAVAILABLE" in result["gaps"] and "SCOPE_NOT_FOUND" not in result["gaps"]


def test_compact_groups_lines_without_losing_rank_or_versions(docs):
    docs.write_text("freshness_status: accepted\n\n| ID | Тема |\n|---|---|\n| TC-A-01 | Шрифт |\n| TC-A-02 | Шрифт |\n")
    version = publish(docs.parents[2])
    args = {"repository": rag.DOCS, "query": "шрифт"}
    result = rag.retrieve("context", dict(args, format="compact"))
    source, = result["items"]
    assert result["freshness"][source["repository"]] == version
    assert [(hit["rank"], hit["lines"]) for hit in source["matches"]] == [(1, [5, 5]), (2, [6, 6])]
    assert result["selected"] == ["TC-A-01", "TC-A-02"]
    assert len(rag.retrieve("context", args)["items"]) == 2


def test_stdio_and_cli_resolve_same_published_function(docs, monkeypatch):
    root = docs.parents[2]
    path = root / "tests/test_demo.py"
    path.parent.mkdir()
    path.write_text("async def test_demo():\n    pass\n")
    docs.write_text(docs.read_text() + "\n| Узел | Ссылка |\n|---|---|\n| авто | tests/test_demo.py::test_demo[one] |\n")
    publish(root)
    monkeypatch.setenv("SLIDER_QA_DOCS_PATH", str(root))
    monkeypatch.setenv("SLIDER_AUTOTESTS_ROOT", str(root))
    monkeypatch.delenv("OPENCODE_SESSION_ID", raising=False)
    query = "TC-A-01"
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "rag_context", "arguments": {"query": query}}}
    cli = subprocess.check_output([sys.executable, SCRIPTS / "slider_rag.py", "context", query])
    mcp = subprocess.check_output([sys.executable, SCRIPTS / "qa_knowledge_mcp.py"],
                                  input=json.dumps(message) + "\n", text=True)
    result = json.loads(cli)
    assert result == json.loads(json.loads(mcp)["result"]["content"][0]["text"])
    assert result["selected"] == [query, "test_demo"]
    assert result["items"][1]["documented_parameters"] == "[one]"
    assert "RUN_NOT_VERIFIED" in result["gaps"]
