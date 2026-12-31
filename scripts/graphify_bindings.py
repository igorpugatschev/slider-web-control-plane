"""Доказанные локальные bindings; динамические варианты не являются calls."""

from collections import defaultdict
import importlib
from pathlib import Path

from tree_sitter import Language, Parser


def member_sites(per_file, nodes, edges):
    """Сохраняет точные member-sites, даже если upstream уже поглотил raw call."""
    for result in per_file:
        local = result.get('nodes', [])
        if not local:
            continue
        path = Path(local[0]['source_file'])
        if path.suffix not in ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py'):
            continue
        source = path.read_bytes()
        if path.suffix == '.py':
            parser = Parser(Language(importlib.import_module('tree_sitter_python').language()))
        else:
            from graphify_inputs import prepared_js
            config, source, _ = prepared_js(path, source)
            parser = Parser(Language(getattr(importlib.import_module(config.ts_module), config.ts_language_fn)()))
        tree = parser.parse(source)
        if path.suffix == '.py':
            prune_rebound_constructors(tree.root_node, source, local, nodes, edges)
        result['dispatch_sites'] = []
        dispatch = {}
        mutated = set()
        result['binding_mutations'] = mutated
        stack = [tree.root_node]
        raw = result.setdefault('raw_calls', [])
        while stack:
            node = stack.pop()
            stack.extend(node.named_children)
            if node.type in ('assignment_expression', 'augmented_assignment_expression', 'update_expression'):
                left = node.child_by_field_name('left') or node.child_by_field_name('argument')
                if left is not None:
                    mutated.add(source[left.start_byte:left.end_byte].decode().split('.')[0])
            if node.type == 'variable_declarator':
                value = node.child_by_field_name('value')
                name = node.child_by_field_name('name')
                if value is not None and value.type == 'subscript_expression' and name is not None and name.type == 'identifier':
                    obj = value.child_by_field_name('object')
                    if obj is not None and obj.type == 'identifier':
                        scope = node.parent
                        while scope is not None and scope.type not in ('statement_block', 'program'):
                            scope = scope.parent
                        key = source[name.start_byte:name.end_byte].decode()
                        dispatch.setdefault(key, []).append((source[obj.start_byte:obj.end_byte].decode(), node.start_byte, scope.start_byte, scope.end_byte))
            if node.type not in ('call_expression', 'call'):
                continue
            function = node.child_by_field_name('function')
            if function is None:
                continue
            ancestor = node.parent
            while ancestor is not None and ancestor.type not in ('function_declaration', 'function_definition', 'arrow_function', 'function_expression', 'method_definition'):
                ancestor = ancestor.parent
            if ancestor is None:
                continue
            line = f'L{ancestor.start_point[0] + 1}'
            owners = [n['id'] for n in local if n.get('_callable') and n.get('source_location') == line]
            if len(owners) != 1:
                continue
            if function.type == 'identifier':
                # Второй проход ниже: declaration может встретиться позже при DFS.
                result['dispatch_sites'].append({'caller': owners[0], 'name': source[function.start_byte:function.end_byte].decode(),
                                                 'byte': node.start_byte, 'location': f'L{node.start_point[0] + 1}'})
                continue
            if function.type not in ('member_expression', 'attribute'):
                continue
            member = function.child_by_field_name('property') or function.child_by_field_name('attribute')
            receiver = function.child_by_field_name('object')
            if member is None or receiver is None:
                continue
            callee = source[member.start_byte:member.end_byte].decode()
            location = f'L{node.start_point[0] + 1}'
            existing = [c for c in raw if c.get('caller_nid') == owners[0] and c.get('callee') == callee and c.get('source_location') == location]
            if existing:
                if len(existing) == 1:
                    existing[0]['binding_byte'] = node.start_byte
                continue
            raw.append({'caller_nid': owners[0], 'callee': callee, 'source_file': str(path),
                        'source_location': location, 'is_member_call': True,
                         'receiver': source[receiver.start_byte:receiver.end_byte].decode() if receiver.type == 'identifier' else None,
                         'binding_byte': node.start_byte})
            if receiver.type == 'new_expression':
                constructor = receiver.child_by_field_name('constructor')
                if constructor is not None and constructor.type == 'identifier':
                    raw.append({'caller_nid': owners[0], 'callee': source[constructor.start_byte:constructor.end_byte].decode(),
                                'source_file': str(path), 'source_location': location, 'is_member_call': False})
        selected = []
        for site in result['dispatch_sites']:
            bindings = [entry for entry in dispatch.get(site['name'], []) if entry[1] < site['byte'] and entry[2] <= site['byte'] < entry[3]]
            if len(bindings) == 1 and site['name'] not in mutated and bindings[0][0] not in mutated:
                selected.append({**site, 'object': bindings[0][0], 'source_file': str(path)})
        result['dispatch_sites'] = selected
        result['binding_mutations'] = sorted(mutated)


def import_aliases(root, source):
    aliases = {}
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        if node.type in ('import_specifier', 'aliased_import'):
            name = node.child_by_field_name('name')
            alias = node.child_by_field_name('alias')
            if name is not None and alias is not None:
                aliases[source[alias.start_byte:alias.end_byte].decode()] = source[name.start_byte:name.end_byte].decode()
    return aliases


def prune_rebound_constructors(root, source, local, nodes, edges):
    """Переназначенное module binding не доказывает прежний imported constructor."""
    aliases = import_aliases(root, source)
    rebound = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in ('function_definition', 'class_definition', 'lambda'):
            continue
        stack.extend(node.named_children)
        if node.type in ('assignment', 'augmented_assignment', 'named_expression'):
            left = node.child_by_field_name('left') or node.child_by_field_name('name')
            if left is not None:
                rebound.update(source[n.start_byte:n.end_byte].decode() for n in descendants(left)
                               if n.type == 'identifier')
    if not rebound:
        return
    sites = set()
    for node in descendants(root):
        if node.type == 'call':
            name = node.child_by_field_name('function')
            if name is not None and name.type == 'identifier':
                text = source[name.start_byte:name.end_byte].decode()
                if text in rebound:
                    sites.add((f'L{node.start_point[0] + 1}', aliases.get(text, text)))
    owners = {node['id'] for node in local}
    by_id = {node['id']: node for node in nodes}
    edges[:] = [edge for edge in edges if not (
        edge.get('relation') == 'calls' and edge['source'] in owners
        and by_id.get(edge['target'], {}).get('_callable_class')
        and (edge.get('source_location'), by_id[edge['target']].get('label')) in sites)]


def descendants(root, skip_functions=False):
    """Обход AST; тела вложенных функций при локальном анализе не смешиваются."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        if skip_functions and node != root and node.type in (
                'function_declaration', 'arrow_function', 'function_expression', 'method_definition'):
            continue
        stack.extend(reversed(node.named_children))


def returned_calls(per_file, nodes, edges):
    """Однозначный local factory → const destructuring → callable; не общий dataflow."""
    from graphify_inputs import prepared_js
    children = defaultdict(list)
    for edge in edges:
        if edge.get('relation') == 'contains':
            children[edge['source']].append(edge['target'])
    by_id = {node['id']: node for node in nodes}
    for result in per_file:
        local = result.get('nodes', [])
        if not local:
            continue
        path = Path(local[0]['source_file'])
        if path.suffix not in ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'):
            continue
        config, source, _ = prepared_js(path)
        tree = Parser(Language(getattr(importlib.import_module(config.ts_module), config.ts_language_fn)())).parse(source)
        if tree.root_node.has_error:
            continue
        text = lambda node: source[node.start_byte:node.end_byte].decode() if node is not None else ''
        functions = [n for n in tree.root_node.named_children if n.type == 'function_declaration']
        mutations = set(result.get('binding_mutations', []))
        summaries = {}
        for function in functions:
            name = text(function.child_by_field_name('name'))
            parameters = function.child_by_field_name('parameters')
            if name in mutations or parameters is None or parameters.named_children or any(c.type == 'async' for c in function.children):
                continue
            owners = [n['id'] for n in local if n.get('_callable') and n.get('label') == name + '()'
                      and n.get('source_location') == f'L{function.start_point[0] + 1}']
            body = function.child_by_field_name('body')
            returns = [n for n in descendants(body, True) if n.type == 'return_statement']
            if len(owners) != 1 or len(returns) != 1 or returns[0].parent != body:
                continue
            values = returns[0].named_children
            if len(values) != 1 or values[0].type != 'object':
                continue
            properties = {}
            for prop in values[0].named_children:
                key = prop if prop.type == 'shorthand_property_identifier' else prop.child_by_field_name('key')
                value = prop if prop.type == 'shorthand_property_identifier' else prop.child_by_field_name('value')
                if key is None or value is None or key.type not in ('identifier', 'property_identifier', 'shorthand_property_identifier') or value.type not in ('identifier', 'shorthand_property_identifier'):
                    properties = {}
                    break
                targets = [nid for nid in children[owners[0]] if by_id[nid].get('_callable')
                           and by_id[nid].get('label') == text(value) + '()'
                            and not by_id[nid].get('metadata', {}).get('binding_scope')]
                declarations = [n for n in body.named_children if n.type == 'lexical_declaration'
                                for n in n.named_children if n.type == 'variable_declarator'
                                and text(n.child_by_field_name('name')) == text(value)
                                and n.end_byte < returns[0].start_byte]
                if len(declarations) != 1:
                    properties = {}
                    break
                if text(value) in mutations or text(key) in properties or len(targets) != 1:
                    properties = {}
                    break
                properties[text(key)] = targets[0]
            if properties:
                summaries[owners[0]] = properties
        for function in functions:
            owners = [n['id'] for n in local if n.get('_callable')
                      and n.get('source_location') == f'L{function.start_point[0] + 1}'
                      and n.get('label') == text(function.child_by_field_name('name')) + '()']
            if len(owners) != 1:
                continue
            body = function.child_by_field_name('body')
            scoped = list(descendants(body, True))
            for declaration in scoped:
                if declaration.type != 'variable_declarator' or declaration.parent.parent != body or not any(c.type == 'const' for c in declaration.parent.children):
                    continue
                pattern, value = declaration.child_by_field_name('name'), declaration.child_by_field_name('value')
                if pattern is None or pattern.type != 'object_pattern' or value is None or value.type != 'call_expression':
                    continue
                callee = value.child_by_field_name('function')
                if callee is None or callee.type != 'identifier' or text(callee) in mutations:
                    continue
                if any(text(n) == text(callee) for n in descendants(function.child_by_field_name('parameters'))):
                    continue
                # Локальная переменная/функция может затенить module factory.
                if any(n.type in ('variable_declarator', 'function_declaration')
                       and text(n.child_by_field_name('name')) == text(callee) for n in scoped):
                    continue
                targets = {e['target'] for e in edges if e.get('relation') == 'calls' and e['source'] == owners[0]
                           and e.get('source_location') == f'L{value.start_point[0] + 1}' and e['target'] in summaries
                           and by_id[e['target']].get('label') == text(callee) + '()'}
                if len(targets) != 1:
                    continue
                summary = summaries[next(iter(targets))]
                for prop in pattern.named_children:
                    key = prop if prop.type == 'shorthand_property_identifier_pattern' else prop.child_by_field_name('key')
                    binding = prop if prop.type == 'shorthand_property_identifier_pattern' else prop.child_by_field_name('value')
                    if key is None or binding is None or binding.type not in ('identifier', 'shorthand_property_identifier_pattern'):
                        continue
                    alias = text(binding)
                    if alias in mutations or text(key) not in summary:
                        continue
                    # Второе объявление/параметр с тем же именем не считается тем же binding.
                    occurrences = [n for n in scoped if n.type == 'variable_declarator' and n.child_by_field_name('name') is not None
                                   and any(text(x) == alias for x in descendants(n.child_by_field_name('name')))]
                    if (len(occurrences) != 1 or any(text(n) == alias for n in descendants(function.child_by_field_name('parameters')))
                            or any(n.type == 'function_declaration' and text(n.child_by_field_name('name')) == alias for n in scoped)):
                        continue
                    for call in scoped:
                        if call.type != 'call_expression' or call.start_byte <= declaration.end_byte or text(call.child_by_field_name('function')) != alias:
                            continue
                        # Узлы вложенных функций выданы обходом, но их тела не посещались.
                        edges.append({'source': owners[0], 'target': summary[text(key)], 'relation': 'calls',
                                      'context': 'call', 'confidence': 'EXTRACTED', 'confidence_score': 1.0,
                                      'source_file': str(path), 'source_location': f'L{call.start_point[0] + 1}',
                                      'adapter': 'returned-callable-v1', 'weight': 1.0})


def inherited_methods(owner, name, methods, edges, seen=None):
    seen = set() if seen is None else seen
    if owner in seen:
        return []
    if methods[(owner, name)]:
        return methods[(owner, name)]
    parents = {e['target'] for e in edges if e['source'] == owner and e.get('relation') == 'inherits'}
    # Multiple inheritance/MRO не угадывается, даже если имя есть только у одного base.
    if len(parents) != 1:
        return []
    return inherited_methods(next(iter(parents)), name, methods, edges, seen | {owner})


def object_calls(per_file, nodes, edges):
    by_id = {n['id']: n for n in nodes}
    children = defaultdict(list)
    parents = {}
    for edge in edges:
        if edge.get('relation') == 'contains':
            children[edge['source']].append(edge['target'])
            parents[edge['target']] = edge['source']
    for result in per_file:
        for call in result.get('raw_calls', []):
            receiver = call.get('receiver')
            if not receiver:
                continue
            if receiver in result.get('binding_mutations', []):
                continue
            candidates = [by_id[nid] for nid in children[call['caller_nid']]
                          if by_id.get(nid, {}).get('metadata', {}).get('object_binding') == receiver
                           and by_id[nid]['metadata'].get('property') == call.get('callee')]
            candidates = [n for n in candidates if not n.get('metadata', {}).get('binding_scope') or
                          n['metadata']['binding_scope'][0] <= call.get('binding_byte', -1) < n['metadata']['binding_scope'][1]]
            if len(candidates) != 1:
                continue
            edges.append({'source': call['caller_nid'], 'target': candidates[0]['id'], 'relation': 'calls',
                          'context': 'call', 'confidence': 'EXTRACTED', 'confidence_score': 1.0,
                          'source_file': call['source_file'], 'source_location': call['source_location'],
                          'adapter': 'object-property-v1', 'weight': 1.0})
        for site in result.get('dispatch_sites', []):
            owner = site['caller']
            seen = set()
            while owner not in seen:
                seen.add(owner)
                candidates = [by_id[nid] for nid in children[owner]
                              if by_id.get(nid, {}).get('metadata', {}).get('object_binding') == site['object']]
                if candidates:
                    for target in candidates:
                        edges.append({'source': site['caller'], 'target': target['id'], 'relation': 'possible_calls',
                                      'context': 'dynamic_dispatch', 'confidence': 'INFERRED',
                                      'source_file': site['source_file'], 'source_location': site['location'],
                                      'adapter': 'object-dispatch-candidates-v1', 'weight': 0.5,
                                      'rationale': 'Возможная цель индексируемого объекта, не доказанный runtime-вызов'})
                    break
                if owner not in parents:
                    break
                owner = parents[owner]
