"""Сравнить lexical и RU/EN glossary по явно заданным релевантным node ID."""
import argparse
import json
import time
from pathlib import Path

import networkx as nx
from graphify_search import rank


def evaluate(graph, cases, expand):
    reciprocal, recall, no_hit = [], [], []
    start = time.perf_counter()
    for case in cases:
        result = rank(graph, case['question'], expand=expand)
        relevant = set(case['relevant'])
        if relevant:
            recall.append(len(set(result) & relevant) / len(relevant))
            reciprocal.append(next((1 / (i + 1) for i, node in enumerate(result) if node in relevant), 0))
        else:
            no_hit.append(not result)
    return {'recall_at_5': sum(recall) / len(recall) if recall else None,
            'mrr_at_5': sum(reciprocal) / len(reciprocal) if reciprocal else None,
            'no_hit_accuracy': sum(no_hit) / len(no_hit) if no_hit else None,
            'queries': len(cases), 'elapsed_seconds': time.perf_counter() - start}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--graph', required=True)
    parser.add_argument('--cases', required=True)
    args = parser.parse_args()
    raw = json.loads(Path(args.graph).read_text())
    graph = nx.DiGraph()
    for node in raw['nodes']:
        graph.add_node(node['id'], **node)
    cases = json.loads(Path(args.cases).read_text())
    for case in cases:
        if any(node not in graph for node in case['relevant']):
            raise ValueError('ORACLE_NODE_MISSING')
    print(json.dumps({'oracle': 'Переданная разметка; независимость проверяет владелец cases',
                      'lexical': evaluate(graph, cases, False),
                      'glossary': evaluate(graph, cases, True)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
