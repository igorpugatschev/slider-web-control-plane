"""Контракты выдачи: отсутствие подмены символов и явное усечение."""

import importlib.util
import sys
from pathlib import Path

import networkx as nx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

SPEC = importlib.util.spec_from_file_location("graphify_mcp", Path(__file__).parents[1] / "graphify_mcp.py")
adapter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(adapter)


@pytest.fixture
def graph():
    result = nx.DiGraph()
    result.add_node("first", label="save()", source_file="src/a.ts")
    result.add_node("second", label="save()", source_file="src/b.ts")
    return result


def test_exact_missing_does_not_fall_back_to_similar_symbols(graph):
    query = adapter.query_adapter(lambda *args, **kwargs: pytest.fail("неожиданный fuzzy-поиск"))
    assert query(graph, "src/a.ts::saveMissing").startswith("NO_MATCH")
    ambiguous = query(graph, "save")
    assert ambiguous.startswith("AMBIGUOUS")
    assert 'first — src/a.ts' in ambiguous
    assert 'second — src/b.ts' in ambiguous


@pytest.mark.parametrize("question", ["first", "src/a.ts::save", "src/a.ts::save()"])
def test_exact_match_traverses_only_resolved_node(graph, question):
    def render(graph, question, **kwargs):
        assert kwargs["seeds"] == ["first"]
        return "точный контекст"
    assert adapter.query_adapter(render)(graph, question) == "точный контекст"


def test_search_phrase_remains_search_and_output_is_bounded(graph):
    def render(graph, question, **kwargs):
        assert "seeds" not in kwargs
        return "узел\n" * 1000
    text = adapter.query_adapter(render)(graph, "где сохраняется документ", token_budget=100)
    assert text.startswith("TRUNCATED")
    assert len(text) <= 300
    assert text.endswith("узел")


def test_authored_profile_excludes_bundle_ambiguity(graph):
    graph.nodes['second']['context_profile'] = 'bundled'
    def render(selected, question, **kwargs):
        assert kwargs['seeds'] == ['first']
        assert 'second' not in selected
        return 'контекст проекта'
    assert adapter.query_adapter(render)(graph, 'profile:authored save') == 'контекст проекта'
    assert adapter.query_adapter(render)(graph, 'save').startswith('AMBIGUOUS')


def test_explicit_concept_search_uses_glossary_without_changing_exact_policy(graph):
    graph.nodes['second']['context_profile'] = 'bundled'
    def render(selected, question, **kwargs):
        assert kwargs['seeds'] == ['first']
        return 'концептуальный контекст'
    query = adapter.query_adapter(render)
    assert query(graph, 'profile:authored search:сохранение') == 'концептуальный контекст'
    assert query(graph, 'saveMissing').startswith('NO_MATCH')


def test_profile_does_not_inherit_unfiltered_traversal_cache(graph):
    graph.nodes['second']['context_profile'] = 'bundled'
    graph.add_edge('first', 'second', relation='calls')
    adapter.serve._traversal_view(graph)
    def render(selected, question, **kwargs):
        assert set(adapter.serve._traversal_view(selected)) == {'first'}
        return 'изолированный профиль'
    assert adapter.query_adapter(render)(graph, 'profile:authored first') == 'изолированный профиль'


@pytest.mark.parametrize("budget", [0, 1, 3, 10, 100])
def test_tiny_budget_cannot_overflow(budget):
    assert len(adapter.bounded_text("контекст\n" * 100, budget)) <= budget * 3
