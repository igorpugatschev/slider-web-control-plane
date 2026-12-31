"""Overlay связывает доказательства и отвергает устаревшие снимки."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphify_federation import build_overlay, validate_overlay


def test_overlay_requires_nodes_evidence_and_current_source(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    subprocess.run(['git', '-C', str(tmp_path), '-c', 'user.name=Тест', '-c', 'user.email=test@example.invalid',
                    'commit', '--allow-empty', '-qm', 'Тест'], check=True)
    sha = subprocess.check_output(['git', '-C', str(tmp_path), 'rev-parse', 'HEAD'], text=True).strip()
    source = tmp_path / '.git' / 'source.txt'
    source.write_text('POST /api/example')
    graph = tmp_path / '.git' / 'graph.json'
    graph.write_text(json.dumps({'graph': {'source_sha': sha}, 'nodes': [{'id': 'a'}, {'id': 'b'}]}))
    endpoint = {'repository': 'repo', 'node_id': 'a'}
    spec = {'source': endpoint, 'target': {**endpoint, 'node_id': 'b'}, 'method': 'POST',
            'path': '/api/example', 'routing_constraint': 'Прокси не проверен',
            'evidence': [{'repository': 'repo', 'file': '.git/source.txt', 'contains': 'POST /api/example'}]}
    roots, graphs = {'repo': tmp_path}, {'repo': graph}
    overlay = build_overlay(spec, roots, graphs)
    assert overlay['edges'][0]['runtime_routing'] == 'NOT_VERIFIED'
    assert validate_overlay(overlay, roots, graphs)['status'] == 'CURRENT'
    graph.write_text(graph.read_text() + '\n')
    with pytest.raises(ValueError, match='STALE_OVERLAY'):
        validate_overlay(overlay, roots, graphs)
    source.write_text('GET /other')
    with pytest.raises(ValueError, match='EVIDENCE_MISSING'):
        build_overlay(spec, roots, graphs)
