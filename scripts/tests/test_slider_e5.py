"""Контракты эксперимента без скачивания весов и запуска модели."""

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slider_e5 as e5
import slider_e5_setup as setup


def test_corrupt_download_is_never_published(tmp_path, monkeypatch):
    import io

    pytest.importorskip("certifi")
    monkeypatch.setattr(setup, "MODEL", tmp_path)
    monkeypatch.setitem(setup.FILES, "tokenizer.json", (3, "0" * 64))
    monkeypatch.setattr(setup.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b"bad"))
    with pytest.raises(ValueError, match="SHA256"):
        setup.install("tokenizer.json")
    assert not list(tmp_path.iterdir())


def test_limit_keeps_accepted_results_and_excludes_drafts(tmp_path, monkeypatch, capsys):
    queries = tmp_path / "questions.json"
    queries.write_text('["TC-EXAMPLE-001"]')
    monkeypatch.setattr(sys, "argv", ["slider_e5.py", str(queries)])
    monkeypatch.setattr(e5.rag, "revision", lambda root: "a" * 40)
    index = {}
    for status in ("accepted", "draft"):
        path = f"docs/{status}.md"
        body = f"freshness_status: {status}\n\n# TC-EXAMPLE-001"
        index[path, status] = list(e5.rag.parse(path, status, body))
    monkeypatch.setattr(e5.rag, "snapshot", lambda *args: index)
    monkeypatch.setattr(e5.rag, "git", lambda *args: b"freshness_status: accepted\n\n# TC-EXAMPLE-001")

    def unavailable(*args):
        raise MemoryError("RSS_LIMIT")

    monkeypatch.setattr(e5, "supervise", unavailable)
    e5.main()
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "LEXICAL_FALLBACK"
    assert result["gap"] == "RSS_LIMIT"
    assert result["rows"] == [{"base": ["docs/accepted.md"]}]
