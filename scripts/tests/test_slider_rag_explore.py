"""Границы видимости кода, версии и продолжение поиска."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slider_rag_explore as explore


def test_call_direction_depth_and_sensitive_paths():
    model = {"nodes": [dict(id=k, label=f"{k}()", source_file=f"src/{k}.js")
                       for k in ("entry", "handler", "run", "secret")],
             "links": [dict(source=a, target=b, relation="calls", confidence="EXTRACTED")
                       for a, b in (("entry", "handler"), ("handler", "run"), ("secret", "run"))]}
    rows = explore.neighbors(model, "run", "ui", 2, set())
    assert [(r["source"]["id"], r["target"]["id"], r["distance"]) for r in rows[1:]] == [
        ("handler", "run", 1), ("entry", "handler", 2)]
    assert "secret" not in explore.encode(rows)
    assert not explore.neighbors(model, "ru", "ui", 1, set())


def test_budget_cursor_and_known_records_are_version_bound():
    rows = [{"path": f"src/{i}.js"} for i in range(40)]
    first = explore.page({}, rows + rows, {"ui": "a"}, set(), 0, "FAST")
    assert len(explore.encode(first)) <= 3000
    assert first["total"] == 40 and first["omitted"]
    args = {"cursor": first["cursor"]}
    second = explore.page(args, rows, {"ui": "a"}, set(), 0, "FAST")
    assert [r["path"] for r in first["items"] + second["items"]] == [r["path"] for r in rows]
    assert explore.page(args, rows, {"ui": "b"}, set(), 0, "FAST")["gaps"] == ["STALE_CURSOR"]
    known = {"known": first["items"][0]["record_hash"]}
    assert explore.page(known, rows, {"ui": "a"}, set(), 0, "FAST")["reused"] == 1
    assert explore.page(known, rows, {"ui": "b"}, set(), 0, "FAST")["reused"] == 0


@pytest.mark.parametrize("args", [{"isolated": "../other"}, {"depth": True}, {"budget": -1},
                                   {"query": " "}, {"root": "/tmp"}, {"sha": "main"}])
def test_invalid_requests_stop_before_lookup(args):
    with pytest.raises(ValueError):
        explore.explore({"query": "run", **args})
