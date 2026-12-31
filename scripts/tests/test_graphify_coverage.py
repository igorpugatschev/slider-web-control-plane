"""Проверяет, что пропуски и повреждённые ссылки не скрываются в отчёте."""

import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphify_coverage import audit


def test_inventory_accounts_for_untracked_excluded_and_dangling(tmp_path):
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    subprocess.run(['git', '-C', str(tmp_path), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '--allow-empty', '-qm', 'fixture'], check=True)
    (tmp_path / 'a.py').write_text('def f(): pass')
    (tmp_path / 'missing.py').write_text('def g(): pass')
    (tmp_path / 'a.map').write_text('{}')
    graph = tmp_path / '.git/graph.json'
    graph.write_text(json.dumps({'nodes': [{'id': 'a', 'source_file': 'a.py'}],
                                'links': [{'source': 'a', 'target': 'lost'}]}))
    result = audit(tmp_path, graph, ['**/*.map'])
    assert result['files_total'] == 3
    assert result['file_statuses'] == {'EXCLUDED': 1, 'REPRESENTED': 1, 'NO_NODE': 1}
    assert result['dangling_edges'] == [{'source': 'a', 'target': 'lost'}]
    assert result['semantic_completeness'] == 'NOT_PROVEN'
