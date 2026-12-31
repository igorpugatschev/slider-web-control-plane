"""Формат входа определяется содержимым; исходные файлы не переписываются."""

import hashlib
import json
import re
from pathlib import Path

from graphify import extract
from tree_sitter import Language, Parser
import tree_sitter_typescript


def prepared_js(path, source=None):
    source = path.read_bytes() if source is None else source
    config = extract._TSX_CONFIG if path.suffix in ('.tsx', '.jsx') else extract._TS_CONFIG if path.suffix == '.ts' else extract._JS_CONFIG
    if path.suffix == '.ts' and b'typeof import(' not in source:
        return config, source, []
    if path.suffix not in ('.ts', '.tsx', '.jsx'):
        return config, source, []
    grammar = tree_sitter_typescript.language_typescript if path.suffix == '.ts' else tree_sitter_typescript.language_tsx
    parser = Parser(Language(grammar()))
    tree = parser.parse(source)
    working = bytearray(source)
    recoveries = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        # Грамматика принимает fn<typeof import('...')>(arg,) за два сравнения.
        # Только для такого ERROR заменяем запрос типа, сохраняя байты вызова.
        if path.suffix != '.jsx' and node.type == 'ERROR' and node.text == b',':
            args = node.parent
            if args.type == 'parenthesized_expression' and args.parent.type == 'binary_expression':
                prefix = source[args.parent.start_byte:args.start_byte]
                match = re.search(rb"""[\w$]<(?P<type>typeof import\((?:'[^'\r\n]+'|"[^"\r\n]+")\))>$""", prefix)
                if match and source[node.end_byte:args.end_byte].strip() == b')':
                    start = args.parent.start_byte + match.start('type')
                    size = len(match['type'])
                    working[start:start + size] = b'unknown'.ljust(size)
                    recoveries.append({'kind': 'ts_import_type_argument', 'line': args.start_point[0] + 1})
        # Грамматика ошибочно трактует голый & в JSX-тексте как выражение.
        # Маскируется только этот текстовый байт, координаты кода сохраняются.
        if node.type == 'ERROR' and node.parent.type == 'jsx_element':
            for child in node.children:
                if child.type == '&':
                    working[child.start_byte:child.end_byte] = b' '
                    recoveries.append({'kind': 'jsx_text_ampersand', 'line': child.start_point[0] + 1})
    return config, bytes(working), recoveries


def extract_data(path):
    source = path.read_text(encoding='utf-8-sig')
    if path.suffix == '.json':
        value = json.loads(source)
    else:
        import yaml
        value = yaml.safe_load(source)
    identifier = 'data:' + hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]
    # Значения конфигов и данных не попадают в граф и журнал.
    return {'nodes': [{'id': identifier, 'label': path.name, 'source_file': str(path),
                       'source_location': 'L1', 'file_type': 'data', '_origin': 'structured-data',
                       'metadata': {'format': path.suffix.lstrip('.'),
                                    'root_type': type(value).__name__}}], 'edges': [], 'raw_calls': []}


def install_inputs():
    original = extract._get_extractor
    generic = extract._extract_generic

    def get_extractor(path):
        selected = original(path)
        # Не заменяет специальные MCP/package manifest extractors.
        if path.suffix in ('.json', '.yaml', '.yml') and (selected is None or selected.__name__ in ('extract_json', 'extract_yaml')):
            def data_fallback(candidate):
                result = selected(candidate) if selected else None
                return result if result and (result.get('nodes') or result.get('error')) else extract_data(candidate)
            return data_fallback
        return selected

    def extract_generic(path, config, source_override=None, **kwargs):
        if path.suffix in ('.ts', '.jsx', '.tsx'):
            config, source_override, _ = prepared_js(path, source_override)
        return generic(path, config, source_override=source_override, **kwargs)

    extract._get_extractor = get_extractor
    extract._extract_generic = extract_generic
