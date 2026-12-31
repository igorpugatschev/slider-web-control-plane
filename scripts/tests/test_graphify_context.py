"""Контракт страниц MCP: доказательства, счётчики, границы и снимок."""

import json
import sys
from pathlib import Path

import networkx as nx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import graphify_mcp
from graphify import serve
from graphify_context import ContextPages


@pytest.fixture
def context(monkeypatch):
    graph = nx.DiGraph()
    graph.graph["extraction_health"] = {"extraction_status": "PARTIAL"}
    graph.add_node("root", label="root()", source_file="app.py", source_location="L1")
    for index in range(12):
        graph.add_node(f"child{index}", label=f"child{index}()", source_file="app.py", source_location=f"L{index+2}")
        graph.add_edge("root", f"child{index}", relation="calls", context="call",
                       confidence="EXTRACTED", source_file="app.py", source_location="L1")
    # Встречное ребро не должно исчезнуть при недиректированном обходе.
    graph.add_edge("child0", "root", relation="calls", context="call", confidence="INFERRED")
    pages = ContextPages()
    monkeypatch.setattr(serve, "_render_query", pages.render_query)
    monkeypatch.setattr(graphify_mcp, "PAGES", pages)
    return graph, graphify_mcp.query_adapter(serve._query_graph_text)


def test_pages_preserve_all_records_once_with_honest_counts_and_directions(context):
    graph, query = context
    question = "root"
    seen_nodes, seen_edges = [], []
    offset = 0
    for _ in range(40):
        text = query(graph, question, depth=1, token_budget=700)
        if offset == 0:
            assert "root()" in text[:240] and "app.py" in text[:240]
        assert len(text) <= 2100
        page = json.loads(text)
        assert page["offset"] == offset
        assert page["total"] == {"nodes": 13, "edges": 13}
        assert page["extraction_status"] == "PARTIAL"
        assert "Complete answer" not in text
        nodes = [item["id"] for item in page["records"] if item["kind"] == "node"]
        edges = [(item["source"], item["target"]) for item in page["records"] if item["kind"] == "edge"]
        assert page["shown"] == {"nodes": len(nodes), "edges": len(edges)}
        if offset == 0:
            assert "root" in nodes and edges
        seen_nodes += nodes
        seen_edges += edges
        offset += len(page["records"])
        assert page["remaining_records"] == 26 - offset
        if not page["truncated"]:
            assert page["next_question"] is None
            break
        question = page["next_question"]
    else:
        pytest.fail("продолжение не завершилось")
    assert len(seen_nodes) == len(set(seen_nodes)) == 13
    assert len(seen_edges) == len(set(seen_edges)) == 13
    assert ("root", "child0") in seen_edges and ("child0", "root") in seen_edges


def test_changed_graph_rejects_cursor_and_unknown_cursor_fails_closed(context, tmp_path):
    graph, query = context
    graph_path = tmp_path / "graph.json"
    graph_path.write_text("first", encoding="utf-8")
    page = json.loads(query(graph, "root", depth=1, token_budget=700, graph_path=str(graph_path)))
    graph_path.write_text("changed", encoding="utf-8")
    assert query(graph, page["next_question"], token_budget=700, graph_path=str(graph_path)).startswith("STALE_CURSOR")
    assert query(graph, "cursor:invented", token_budget=700).startswith("INVALID_CURSOR")


def test_small_budget_never_cuts_structured_records_and_keeps_exact_no_match(context):
    graph, query = context
    assert query(graph, "root", depth=1, token_budget=100).startswith("BUDGET_TOO_SMALL")
    assert query(graph, "absentSymbol", token_budget=700).startswith("NO_MATCH")


def test_expired_snapshot_rejects_previous_cursor(context):
    graph, query = context
    old = json.loads(query(graph, "root", depth=1, token_budget=700))["next_question"]
    for _ in range(8):
        query(graph, "root", depth=1, token_budget=700)
    assert query(graph, old, token_budget=700).startswith("INVALID_CURSOR")


def test_context_filter_does_not_turn_import_into_call_evidence(context):
    graph, query = context
    graph.add_node("dependency", label="dependency")
    graph.add_edge("root", "dependency", relation="imports", context="import")
    page = json.loads(query(graph, "root", depth=1, token_budget=4000, context_filters=["call"]))
    assert page["total"] == {"nodes": 13, "edges": 13}
    assert page["traversal"]["filters"] == ["call"]
    assert all(record.get("target") != "dependency" for record in page["records"])
