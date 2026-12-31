"""Read-only инвентаризация каждого Git-visible файла и целостности всего графа."""

import argparse
from collections import Counter, defaultdict
import fnmatch
import hashlib
import json
from pathlib import Path
import subprocess


def audit(root, graph_path, excludes=()):
    root = Path(root).resolve()
    raw = Path(graph_path).read_bytes()
    graph = json.loads(raw)
    nodes, edges = graph['nodes'], graph.get('links', graph.get('edges', []))
    ids = Counter(n['id'] for n in nodes)
    sources = defaultdict(list)
    for node in nodes:
        source = node.get('source_file')
        if source:
            absolute = Path(source) if Path(source).is_absolute() else root / source
            sources[str(absolute.resolve())].append(node['id'])
    paths = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--cached', '--others',
                                      '--exclude-standard', '-z']).decode().split('\0')
    files = []
    for relative in sorted(set(paths) - {''}):
        path = root / relative
        if not path.is_file() or path.is_symlink():
            continue
        excluded = any(fnmatch.fnmatch(relative, pattern) or
                       pattern.startswith('**/') and fnmatch.fnmatch(relative, pattern[3:]) for pattern in excludes)
        count = len(sources.get(str(path.resolve()), []))
        files.append({'file': relative, 'status': 'EXCLUDED' if excluded else 'REPRESENTED' if count else 'NO_NODE',
                      'nodes': count, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    return {'schema_version': 1, 'scope': 'все Git-visible обычные файлы; узел файла не доказывает полноту символов',
            'source_root': str(root), 'source_sha': subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD']).decode().strip(),
            'graph_sha256': hashlib.sha256(raw).hexdigest(), 'nodes': len(nodes), 'edges': len(edges),
            'duplicate_node_ids': [key for key, count in ids.items() if count > 1],
            'dangling_edges': [e for e in edges if e['source'] not in ids or e['target'] not in ids],
            'files_total': len(files), 'file_statuses': dict(Counter(f['status'] for f in files)),
            'no_node_extensions': dict(Counter(Path(f['file']).suffix for f in files if f['status'] == 'NO_NODE')),
            'files': files, 'semantic_completeness': 'NOT_PROVEN',
            'extraction_health': graph.get('graph', {}).get('extraction_health')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--graph', required=True)
    parser.add_argument('--exclude', action='append', default=[])
    args = parser.parse_args()
    print(json.dumps(audit(args.root, args.graph, args.exclude), ensure_ascii=False, indent=2))
