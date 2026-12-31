"""Проверки рекомендаций на изолированной истории Git."""

from pathlib import Path
import sys
import subprocess
import json

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slider_rag_affected as affected
import slider_rag_compare as compare
import qa_knowledge_mcp as server


def test_deleted_renamed_and_sibling_unit_are_visible_without_writing(tmp_path, monkeypatch):
    root = tmp_path / "slider-web-editor"
    subprocess.run(["git", "init", "-q", root], check=True)
    git = lambda *args: affected.rag.git(root, *args)

    def commit():
        git("add", ".")
        git("-c", "user.name=QA", "-c", "user.email=test@example.org", "commit",
            "--no-verify", "--no-gpg-sign", "-qm", "Снимок")
        return git("rev-parse", "HEAD").decode().strip()

    src = root / "src"
    docs = root / "docs/test-cases"
    docs.mkdir(parents=True)
    (docs / "example.md").write_text("freshness_status: accepted\n## TC-A-001\n"
                                     "### Проверка (Bitrix 29364)\n`tests/ui/t.py::test_a`\n")
    (src / "tests").mkdir(parents=True)
    (src / "removed.ts").write_text("export const old = 1")
    (src / "before.ts").write_text("export const handler = 2")
    (src / "tests/after.test.ts").write_text("// тест")
    base = commit()
    (src / "removed.ts").unlink()
    (src / "before.ts").rename(src / "after.ts")
    head = commit()
    git("update-ref", "refs/remotes/origin/main", head)
    monkeypatch.setattr(affected.impact, "ROOT", tmp_path / "control")
    monkeypatch.setattr(affected.rag.qa, "QA_DOCS_PATH", root)
    monkeypatch.setattr(affected.rag.qa, "_autotests_root", lambda: root)
    report = affected.affected(dict(base=base, head=head))
    changes = {r["path"]: r for r in report["items"]}
    assert changes["src/removed.ts"]["status"] == "D"
    assert changes["src/after.ts"]["previous"] == "src/before.ts"
    assert changes["src/tests/after.test.ts"]["confidence"] == "INFERRED"
    assert "BASE_DEPENDENCIES_NOT_VERIFIED" in report["gaps"]
    assert "UNVERIFIED_COVERAGE" in report["gaps"]
    comparison = compare.compare(root, base, head, "handler", False)
    assert comparison["eligible"] is False and comparison["D"]["status"] == "NOT_RUN"
    assert comparison["C"]["units"] == 1
    assert comparison["C"]["records"] == report["total"]
    assert comparison["versions"] == report["versions"]
    original = affected.rag.git
    reads = []

    def count_blobs(repo, *args, **kwargs):
        if args[:2] == ("cat-file", "blob"):
            reads.append(args[2])
        return original(repo, *args, **kwargs)

    monkeypatch.setattr(affected.rag, "git", count_blobs)
    combined = affected.affected(dict(base=base, head=head, task_id="29364"))
    assert any(r.get("document") == "docs/test-cases/example.md" for r in combined["items"])
    assert len(reads) == 1
    assert git("status", "--porcelain") == b""


@pytest.mark.parametrize("name,args", [("rag_explore", {"query": "canary-secret"}),
                                       ("rag_affected", {"base": "abcdef0", "head": "abcdef0"})])
def test_mcp_rejects_path_overrides_and_keeps_query_private(name, args, monkeypatch):
    events = []
    monkeypatch.setattr(server, "record_retrieval", lambda **event: events.append(event))
    request = {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": {**args, "root": "/"}}}
    assert server.handle_message(request)["result"]["isError"]
    assert "canary-secret" not in json.dumps(events)
    assert events[0]["status"] == "error"
