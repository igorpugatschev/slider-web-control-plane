"""Лексические отрицательные контроли и наблюдаемое состояние извлечения."""

import importlib
import json
import os
from collections import defaultdict
from pathlib import Path

from graphify import extract
from graphify.extractors import engine


def block_calls(per_file, nodes, edges):
    """Пересвязывает вызовы block-local функций только внутри их AST-диапазона."""
    from tree_sitter import Language, Parser

    bindings = defaultdict(list)
    for node in nodes:
        scope = node.get('metadata', {}).get('binding_scope')
        if scope:
            bindings[Path(node['source_file']).resolve()].append(node)
    for result in per_file:
        file_nodes = result.get('nodes', [])
        if not file_nodes:
            continue
        path = Path(file_nodes[0]['source_file']).resolve()
        local = bindings.get(path, [])
        if not local:
            continue
        source = path.read_bytes()
        module = 'tree_sitter_typescript' if path.suffix in ('.ts', '.tsx') else 'tree_sitter_javascript'
        factory = 'language_tsx' if path.suffix == '.tsx' else 'language_typescript' if path.suffix == '.ts' else 'language'
        if path.suffix in ('.ts', '.jsx', '.tsx'):
            from graphify_inputs import prepared_js
            config, source, _ = prepared_js(path, source)
            module, factory = config.ts_module, config.ts_language_fn
        tree = Parser(Language(getattr(importlib.import_module(module), factory)())).parse(source)
        names = {n['label'].removesuffix('()') for n in local}
        shadows = []
        declarations = [tree.root_node]
        while declarations:
            declaration = declarations.pop()
            declarations.extend(declaration.named_children)
            identifier = declaration.child_by_field_name('name')
            if declaration.type != 'variable_declarator' or identifier is None:
                continue
            name = engine._read_text(identifier, source)
            if name not in names:
                continue
            block = declaration.parent
            while block is not None and block.type != 'statement_block':
                block = block.parent
            if block is not None and not any(n['label'] == name + '()' and
                    n.get('source_location') == f'L{declaration.start_point[0] + 1}' for n in local):
                shadows.append((name, block.start_byte, block.end_byte))
        sites = defaultdict(list)
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            stack.extend(node.named_children)
            if node.type != 'call_expression':
                continue
            function = node.child_by_field_name('function')
            if function is None or function.type != 'identifier':
                continue
            name = engine._read_text(function, source)
            if name not in names:
                continue
            candidates = [n for n in local if n['label'] == name + '()'
                          and n['metadata']['binding_scope'][0] <= node.start_byte < n['metadata']['binding_scope'][1]]
            # Самый внутренний блок побеждает внешний; равные диапазоны неоднозначны.
            candidates.sort(key=lambda n: n['metadata']['binding_scope'][1] - n['metadata']['binding_scope'][0])
            target = candidates[0]['id'] if candidates and (len(candidates) == 1 or
                candidates[0]['metadata']['binding_scope'] != candidates[1]['metadata']['binding_scope']) else None
            if any(label == name and start <= node.start_byte < end and
                   (not candidates or end - start <= candidates[0]['metadata']['binding_scope'][1] - candidates[0]['metadata']['binding_scope'][0])
                   for label, start, end in shadows):
                target = None
            ancestor = node.parent
            owner = None
            while ancestor is not None:
                if ancestor.type in ('function_declaration', 'arrow_function', 'function_expression', 'method_definition'):
                    declaration = ancestor.parent if ancestor.type in ('arrow_function', 'function_expression') else ancestor
                    identifier = declaration.child_by_field_name('name')
                    if identifier is not None:
                        label = engine._read_text(identifier, source) + '()'
                        owners = [n['id'] for n in file_nodes if
                                  n.get('label') in (label, '.' + label)
                                  and n.get('source_location') == f'L{declaration.start_point[0] + 1}']
                        owner = owners[0] if len(owners) == 1 else None
                    break
                ancestor = ancestor.parent
            if owner:
                sites[(owner, f'L{node.start_point[0] + 1}', name)].append(target)
        affected = set(sites)
        node_names = {n['id']: n.get('label', '').removesuffix('()') for n in nodes}
        edges[:] = [e for e in edges if not (e.get('relation') == 'calls' and
                    (e['source'], e.get('source_location'), node_names.get(e['target'])) in affected)]
        for caller, location, name in affected:
            targets = sites[(caller, location, name)]
            # Несколько владельцев одной строки — недостаточно координат raw_calls.
            owners = {c for c, loc, label in affected if loc == location and label == name}
            if len(owners) != 1:
                continue
            for target in set(targets) - {None}:
                edges.append({'source': caller, 'target': target, 'relation': 'calls',
                              'context': 'call', 'confidence': 'EXTRACTED', 'confidence_score': 1.0,
                              'source_file': str(path), 'source_location': location,
                              'adapter': 'block-binding-v1'})


def checked_resolvers(paths, per_file, nodes, edges, *, resolvers=None):
    """Ошибки resolver-ов нельзя маскировать успешным процессом извлечения."""
    from graphify.resolver_registry import registered_resolvers

    health = {'schema_version': 1, 'extraction_status': 'COMPLETE',
              'scope': 'переданные extractor-у файлы; не все языки репозитория',
              'files_seen': len(paths), 'skipped_files': [], 'parser_errors': [],
              'resolver_failures': [], 'unresolved_calls': [], 'parser_recoveries': []}
    for path, result in zip(paths, per_file):
        if not result or not result.get('nodes'):
            health['skipped_files'].append(str(path))
        if result and result.get('error'):
            error = str(result['error'])
            entry = {'file': str(path), 'error': error}
            # Осознанный размерный skip upstream-экстрактора не блокирует публикацию.
            if error.endswith('too large to index'):
                entry['fatal'] = False
            health['parser_errors'].append(entry)
        if path.suffix in ('.py', '.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'):
            from tree_sitter import Language, Parser
            module = ('tree_sitter_python' if path.suffix == '.py' else
                      'tree_sitter_typescript' if path.suffix in ('.ts', '.tsx') else 'tree_sitter_javascript')
            factory = 'language_tsx' if path.suffix == '.tsx' else 'language_typescript' if path.suffix == '.ts' else 'language'
            if path.exists():
                source = path.read_bytes()
                if path.suffix in ('.ts', '.jsx', '.tsx'):
                    from graphify_inputs import prepared_js
                    config, source, recoveries = prepared_js(path, source)
                    module, factory = config.ts_module, config.ts_language_fn
                    health['parser_recoveries'].extend({'file': str(path), **item} for item in recoveries)
                tree = Parser(Language(getattr(importlib.import_module(module), factory)())).parse(source)
                errors = [tree.root_node]
                while errors:
                    node = errors.pop()
                    if node.type == 'ERROR' or node.is_missing:
                        health['parser_errors'].append({'file': str(path), 'error': 'AST_HAS_ERROR',
                            'fatal': False, 'start_byte': node.start_byte, 'end_byte': node.end_byte,
                            'line': node.start_point[0] + 1, 'node_type': node.type})
                    else:
                        errors.extend(node.children)
    active = {p.suffix for p in paths}
    for resolver in registered_resolvers() if resolvers is None else resolvers:
        if active & resolver.suffixes:
            try:
                resolver.resolve(per_file, nodes, edges)
            except Exception as error:
                health['resolver_failures'].append({'resolver': resolver.name, 'error': type(error).__name__})
    resolved = {(e['source'], e.get('source_location')) for e in edges if e.get('relation') == 'calls'}
    for result in per_file:
        for call in (result or {}).get('raw_calls', []):
            if (call.get('caller_nid'), call.get('source_location')) not in resolved:
                health['unresolved_calls'].append({k: call.get(k) for k in
                    ('caller_nid', 'callee', 'source_file', 'source_location')})
    health['unresolved_calls_total'] = len(health['unresolved_calls'])
    health['unresolved_calls'] = health['unresolved_calls'][:200]
    health['unresolved_calls_scope'] = 'консервативные кандидаты без совпавшего calls-ребра; образец до 200, не semantic recall'
    if health['skipped_files'] or health['parser_errors'] or health['resolver_failures']:
        health['extraction_status'] = 'PARTIAL'
    destination = os.environ.get('GRAPHIFY_EXTRACTION_HEALTH')
    if destination:
        Path(destination).write_text(json.dumps(health, ensure_ascii=False), encoding='utf-8')
    if health['resolver_failures'] or any(e.get('fatal', True) for e in health['parser_errors']):
        raise RuntimeError('EXTRACTION_FAILED: подробности в extraction-health.json')
