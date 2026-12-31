"""Проверяемый source-overlay; не утверждает фактическую HTTP-маршрутизацию стенда."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_overlay(spec, roots, graphs):
    repositories = {}
    loaded = {}
    for name, root in roots.items():
        root = Path(root)
        sha = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
        dirty = subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain'], text=True)
        if dirty:
            raise ValueError(f'SOURCE_DIRTY: {name}')
        graph = json.loads(Path(graphs[name]).read_text())
        if graph.get('graph', {}).get('source_sha') != sha:
            raise ValueError(f'STALE_GRAPH: {name}')
        repositories[name] = {'sha': sha, 'graph_sha256': fingerprint(graphs[name])}
        loaded[name] = {node['id']: node for node in graph['nodes']}
    evidence = []
    for item in spec['evidence']:
        path = Path(roots[item['repository']]) / item['file']
        text = path.read_text()
        if item['contains'] not in text:
            raise ValueError(f'EVIDENCE_MISSING: {item["file"]}')
        evidence.append({**item, 'sha256': fingerprint(path),
                         'line': text[:text.index(item['contains'])].count('\n') + 1})
    endpoints = []
    for key in ['source', 'target']:
        endpoint = spec[key]
        node = loaded[endpoint['repository']].get(endpoint['node_id'])
        if node is None:
            raise ValueError(f'NODE_MISSING: {endpoint}')
        endpoints.append({**endpoint, 'source_file': node.get('source_file'),
                          'source_location': node.get('source_location')})
    return {'schema_version': 1, 'repositories': repositories, 'evidence': evidence,
            'edges': [{'source': endpoints[0], 'target': endpoints[1], 'relation': 'http_contract',
                       'method': spec['method'], 'path': spec['path'],
                       'confidence': 'SOURCE_SUPPORTED', 'runtime_routing': 'NOT_VERIFIED',
                       'routing_constraint': spec['routing_constraint']}]}


def validate_overlay(overlay, roots, graphs):
    for name, receipt in overlay['repositories'].items():
        sha = subprocess.check_output(['git', '-C', str(roots[name]), 'rev-parse', 'HEAD'], text=True).strip()
        dirty = subprocess.check_output(['git', '-C', str(roots[name]), 'status', '--porcelain'], text=True)
        if dirty or sha != receipt['sha'] or fingerprint(graphs[name]) != receipt['graph_sha256']:
            raise ValueError(f'STALE_OVERLAY: {name}')
    for item in overlay['evidence']:
        if fingerprint(Path(roots[item['repository']]) / item['file']) != item['sha256']:
            raise ValueError(f'STALE_EVIDENCE: {item["file"]}')
    return {'status': 'CURRENT', 'runtime_routing': 'NOT_VERIFIED'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec', required=True)
    parser.add_argument('--repositories', required=True, help='Локальный JSON: имя → {root, graph}')
    parser.add_argument('--check', help='Проверить ранее сохранённый overlay')
    args = parser.parse_args()
    locations = json.loads(Path(args.repositories).read_text())
    roots = {name: item['root'] for name, item in locations.items()}
    graphs = {name: item['graph'] for name, item in locations.items()}
    result = (validate_overlay(json.loads(Path(args.check).read_text()), roots, graphs) if args.check
              else build_overlay(json.loads(Path(args.spec).read_text()), roots, graphs))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
