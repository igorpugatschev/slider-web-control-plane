"""Ограниченная AST-адаптация Graphify; исходники установленного пакета не меняются."""

import importlib
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path

from graphify import extract
from graphify.extractors import engine


def nested_functions(container, parent_nid, **kwargs):
    """Именованные значения функций получают лексический, а не глобальный ID."""
    if container is None:
        return
    for child in container.children:
        value = child.child_by_field_name("value")
        name = child.child_by_field_name("name")
        declaration = child.type in ('function_declaration', 'generator_function_declaration')
        property_binding = child.type == 'pair' and value is not None and value.type in engine._JS_FUNCTION_VALUE_TYPES
        if property_binding:
            name = child.child_by_field_name('key')
        if declaration:
            value = child
        if ((child.type == "variable_declarator" or declaration or property_binding) and name is not None
                and name.type in ("identifier", "property_identifier") and value is not None
                and (declaration or value.type in engine._JS_FUNCTION_VALUE_TYPES)):
            source = kwargs["source"]
            label = engine._read_text(name, source)
            object_name = None
            if property_binding:
                owner = child.parent.parent
                if owner.type != 'variable_declarator' or owner.child_by_field_name('name').type != 'identifier':
                    continue
                object_name = engine._read_text(owner.child_by_field_name('name'), source)
                label = f'{object_name}.{label}'
            if not engine.normalize_id(label):
                continue
            nid = engine._make_id(parent_nid, label)
            block = child.parent
            while block is not None and block.type != 'statement_block':
                block = block.parent
            nested_block = block is not None and block.parent.type not in (
                'function_declaration', 'arrow_function', 'function_expression',
                'method_definition', 'generator_function_declaration')
            metadata = {'object_binding': object_name, 'property': engine._read_text(name, source)} if object_name else {}
            if nested_block and (declaration or child.parent.type == 'lexical_declaration'):
                nid = engine._make_id(nid, f'block_{block.start_byte}_{child.start_byte}')
                metadata['binding_scope'] = [block.start_byte, block.end_byte]
            line = child.start_point[0] + 1
            kwargs["add_node"](nid, f"{label}()", line, metadata=metadata)
            kwargs["add_edge"](parent_nid, nid, "contains", line)
            if kwargs.get("scope_parents") is not None:
                kwargs["scope_parents"][nid] = parent_nid
            if kwargs.get("lexical_nids_by_scope") is not None:
                kwargs["lexical_nids_by_scope"].setdefault(parent_nid, {})[label] = nid
                kwargs["lexical_nids_by_scope"].setdefault(nid, {})[label] = nid
            if kwargs.get("callable_def_nids") is not None:
                kwargs["callable_def_nids"].add(nid)
            if kwargs.get("local_bound_names") is not None:
                kwargs["local_bound_names"][nid] = engine._js_local_bound_names(value, source)
            body = engine._find_body(value, kwargs["config"])
            if body is not None:
                kwargs["function_bodies"].append((nid, body))
                nested_functions(body, nid, **kwargs)
        else:
            # Штатная функция рекурсивно вызывает установленный здесь адаптер.
            _original_nested(_Children(child), parent_nid, **kwargs)


class _Children:
    """Один AST-ребёнок для штатной рекурсивной функции, без копирования AST."""

    def __init__(self, child):
        self.children = [child]


_original_nested = engine._scan_js_nested_function_declarations


def constructed_calls(per_file, all_nodes, all_edges):
    """Связывает только прямой Class().method(), если сам Class уже разрешён."""
    from tree_sitter import Language, Parser

    nodes = {node["id"]: node for node in all_nodes}
    methods = defaultdict(list)
    constructors = defaultdict(set)
    parents = {}
    imported = defaultdict(set)
    for edge in all_edges:
        target = nodes.get(edge.get("target"), {})
        if edge.get("relation") == "method":
            methods[(edge["source"], target.get("label", "").removesuffix("()").lstrip("."))].append(edge["target"])
        if edge.get("relation") == "calls" and target.get("_callable_class"):
            constructors[(edge["source"], target.get("label"))].add(edge["target"])
        if edge.get("relation") in ("contains", "method"):
            parents[edge["target"]] = edge["source"]
        if edge.get("relation") in ("imports", "imports_from"):
            imported[edge["source"]].add(edge["target"])

    def file_owner(nid):
        seen = set()
        while nid in parents and nid not in seen:
            seen.add(nid)
            nid = parents[nid]
        return nid
    edge_index = defaultdict(list)
    for edge in all_edges:
        if edge.get('relation') == 'calls':
            edge_index[(edge['source'], edge.get('source_location'),
                        nodes.get(edge['target'], {}).get('label', '').removesuffix('()').lstrip('.'))].append(edge)
    discarded = set()
    for result in per_file:
        calls = result.get("raw_calls", [])
        counts = defaultdict(int)
        for call in calls:
            counts[(call.get('source_location'), call.get('callee'))] += 1
        # Штатный import-resolver иногда сохраняет coarse-ребро внешней функции.
        # Удаляем его только при единственном raw call и уже существующем ребре
        # того же места к тому же target от доказанного вложенного владельца.
        for call in calls:
            key = (call.get('source_location'), call.get('callee'))
            if counts[key] != 1:
                continue
            owned = edge_index[(call['caller_nid'], *key)]
            for edge in owned:
                ancestors = set()
                owner = call['caller_nid']
                while owner in parents and owner not in ancestors:
                    owner = parents[owner]
                    ancestors.add(owner)
                for ancestor in ancestors:
                    for coarse in edge_index[(ancestor, *key)]:
                        if coarse['target'] == edge['target'] and coarse.get('source_file') == edge.get('source_file'):
                            discarded.add(id(coarse))
        pending = [call for call in calls if call.get("is_member_call") and not call.get("receiver")]
        if not pending:
            continue
        path = Path(pending[0]["source_file"])
        if path.suffix not in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py"):
            continue
        module = ("tree_sitter_python" if path.suffix == ".py" else
                  "tree_sitter_typescript" if path.suffix in (".ts", ".tsx") else "tree_sitter_javascript")
        factory = "language_tsx" if path.suffix == ".tsx" else "language_typescript" if path.suffix == ".ts" else "language"
        source = path.read_bytes()
        if path.suffix in ('.ts', '.jsx', '.tsx'):
            from graphify_inputs import prepared_js
            config, source, _ = prepared_js(path, source)
            module, factory = config.ts_module, config.ts_language_fn
        tree = Parser(Language(getattr(importlib.import_module(module), factory)())).parse(source)
        from graphify_bindings import import_aliases, inherited_methods
        aliases = import_aliases(tree.root_node, source)
        # Имя Python-класса после присваивания больше не доказывает конструктор.
        rebound = set()
        if path.suffix == '.py':
            for statement in tree.root_node.named_children:
                if statement.type == 'expression_statement':
                    for assignment in statement.named_children:
                        if assignment.type in ('assignment', 'augmented_assignment', 'named_expression'):
                            left = assignment.child_by_field_name('left') or assignment.child_by_field_name('name')
                            if left is not None and left.type == 'identifier':
                                rebound.add(engine._read_text(left, source))
        sites = defaultdict(list)
        stack = [tree.root_node]
        while stack:
            node = stack.pop()
            stack.extend(node.named_children)
            if node.type not in ("call", "call_expression"):
                continue
            function = node.child_by_field_name("function")
            if function is None or function.type not in ("attribute", "member_expression"):
                continue
            receiver = function.child_by_field_name("object")
            member = function.child_by_field_name("attribute") or function.child_by_field_name("property")
            # Скобки не меняют смысл; цепочки фабрик/namespace намеренно не угадываются.
            while receiver is not None and receiver.type == "parenthesized_expression":
                receiver = receiver.named_children[0] if len(receiver.named_children) == 1 else None
            if receiver is None or receiver.type not in ("new_expression", "call") or member is None:
                continue
            constructor = receiver.child_by_field_name("constructor") or receiver.child_by_field_name("function")
            if constructor is not None and constructor.type == "identifier":
                name = engine._read_text(constructor, source)
                if name in rebound:
                    continue
                ancestor = node.parent
                shadowed = False
                while ancestor is not None:
                    if ancestor.type in ("function_definition", "function_declaration", "arrow_function", "function_expression", "method_definition"):
                        bound = (engine._python_local_bound_names(ancestor, source) if path.suffix == ".py"
                                 else engine._js_local_bound_names(ancestor, source))
                        if name in bound:
                            shadowed = True
                            break
                    ancestor = ancestor.parent
                if shadowed:
                    continue
                key = (f"L{node.start_point[0] + 1}", engine._read_text(member, source))
                sites[key].append(name)
        for call in pending:
            key = (call.get("source_location"), call.get("callee"))
            names = sites.get(key, [])
            if len(names) != 1 or sum((c.get("source_location"), c.get("callee")) == key for c in pending) != 1:
                continue
            name = names[0]
            canonical = aliases.get(name, name)
            caller = call["caller_nid"]
            # Нет raw call к конструктору — локальное затенение или неизвестный binding.
            if path.suffix == ".py":
                owner = file_owner(caller)
                visible = imported[owner]
                types = {nid for nid, n in nodes.items() if n.get("_callable_class") and n.get("label") == canonical
                         and (file_owner(nid) == owner or nid in visible or file_owner(nid) in visible)}
            else:
                types = constructors.get((caller, name), set())
                if not types and name in aliases:
                    visible = imported[file_owner(caller)]
                    types = {nid for nid, n in nodes.items() if n.get('_callable_class') and n.get('label') == canonical
                             and nid in visible}
            targets = [target for owner in types for target in inherited_methods(owner, key[1], methods, all_edges)]
            if len(types) != 1 or len(targets) != 1:
                continue
            if any(e.get("source") == caller and e.get("target") == targets[0] and e.get("relation") == "calls" for e in all_edges):
                continue
            all_edges.append({"source": caller, "target": targets[0], "relation": "calls",
                              "context": "call", "confidence": "EXTRACTED", "confidence_score": 1.0,
                              "source_file": call["source_file"], "source_location": key[0],
                              "weight": 1.0, "adapter": "constructed-receiver-v1"})
    all_edges[:] = [edge for edge in all_edges if id(edge) not in discarded]


def install():
    if version("graphifyy") != "0.9.102":
        raise RuntimeError("GRAPHIFY BLOCKED: AST-адаптер требует graphifyy==0.9.102")
    engine._scan_js_nested_function_declarations = nested_functions
    from graphify_inputs import install_inputs
    install_inputs()
    from graphify_integrity import block_calls, checked_resolvers
    from graphify_bindings import object_calls, member_sites, returned_calls
    extract.run_language_resolvers = checked_resolvers
    extract.register_language_resolver(extract.LanguageResolver(
        'project_block_calls', frozenset({'.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'}), block_calls))
    extract.register_language_resolver(extract.LanguageResolver(
        'project_member_sites', frozenset({'.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.py'}), member_sites))
    extract.register_language_resolver(extract.LanguageResolver(
        "project_constructed_calls", frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py"}),
        constructed_calls))
    extract.register_language_resolver(extract.LanguageResolver(
        'project_object_calls', frozenset({'.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'}), object_calls))
    extract.register_language_resolver(extract.LanguageResolver(
        'project_returned_calls', frozenset({'.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs'}), returned_calls))


install()

if __name__ == "__main__":
    from graphify.__main__ import main
    main()
