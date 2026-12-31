"""Контракт RU/EN нормализации, отрицательные контроли и точные имена."""
import sys
from pathlib import Path

import networkx as nx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphify_search import rank


@pytest.mark.parametrize('question', ['сохранение презентации', 'сохранить презентации',
                                     'save presentation', 'exportPresentation'])
def test_concept_search_finds_symbol_not_incidental_heading(question):
    graph = nx.DiGraph()
    graph.add_node('save', label='exportPresentation()', source_file='src/api/export.ts')
    graph.add_node('heading', label='Что проверяется', source_file='docs/checks.md')
    assert rank(graph, question)[0] == 'save'


def test_search_does_not_invent_match_and_reads_full_document_chunk():
    graph = nx.DiGraph()
    graph.add_node('doc', label='Раздел', attributes={'text': 'Проверка свежесть индекса'})
    assert rank(graph, 'свежесть') == ['doc']
    assert rank(graph, 'qzx847nonexistent') == []


@pytest.mark.parametrize('question', ['missingSemanticQ774', 'notAsymbolQ998',
                                      'save qzx847', 'сохранение несуществующийобъект',
                                      'where is unicornSaveFlux', 'как сохранить qzx847'])
def test_partial_common_word_match_is_not_retrieval_evidence(question):
    graph = nx.DiGraph()
    graph.add_node('semantic', label='Semantic search', source_file='docs/search.md')
    graph.add_node('save', label='savePresentation()', source_file='src/save.ts')
    graph.add_node('symbol', label='symbol()', source_file='src/symbol.ts')
    assert rank(graph, question) == []


def test_question_stopwords_and_path_do_not_hide_meaningful_terms():
    graph = nx.DiGraph()
    graph.add_node('save', label='exportPresentation()', source_file='src/api/export.ts')
    graph.add_node('path_only', label='unrelated()', source_file='save/presentation.ts')
    assert rank(graph, 'how to save presentation') == ['save']
    assert rank(graph, 'как сохранить презентации') == ['save']
