"""Контракт AST: лексические владельцы вызовов и доказанный конструктор."""

import sys
import json
import os
import subprocess
import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import graphify_extract  # noqa: E402,F401
from graphify import extract  # noqa: E402


def graph(tmp_path, files):
    paths = []
    for name, text in files.items():
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return extract.extract(paths, cache_root=tmp_path / "cache", root=tmp_path, parallel=False)


def calls(result, source_label, target_label):
    nodes = {n["id"]: n["label"] for n in result["nodes"]}
    return [e for e in result["edges"] if e.get("relation") == "calls"
            and nodes.get(e["source"]) == source_label and nodes.get(e["target"]) == target_label]


def test_nested_arrow_owns_calls_and_does_not_leak_between_outer_scopes(tmp_path):
    result = graph(tmp_path, {"hooks.ts": """
function first() {
  const inner = () => targetA();
  const save = async () => inner();
  return save;
}
function second() { const inner = function() { targetB(); }; return inner; }
function targetA() {}
function targetB() {}
"""})
    assert len([n for n in result["nodes"] if n["label"] == "inner()"]) == 2
    assert calls(result, "save()", "inner()")
    assert calls(result, "inner()", "targetA()")
    assert calls(result, "inner()", "targetB()")
    assert not calls(result, "first()", "targetA()")
    assert not calls(result, "second()", "targetB()")
    inner_targets = {e["target"] for e in calls(result, "save()", "inner()")}
    a_sources = {e["source"] for e in calls(result, "inner()", "targetA()")}
    assert inner_targets == a_sources


def test_constructor_member_uses_imported_class_and_not_same_named_method(tmp_path):
    result = graph(tmp_path, {
        "api.ts": "export class API { post() {} }\nexport class Other { post() {} }",
        "save.ts": "import { API } from './api';\nexport function save() { return new API().post(); }",
    })
    edges = calls(result, "save()", ".post()")
    assert len(edges) == 1
    owner = next(e["source"] for e in result["edges"] if e.get("relation") == "method" and e["target"] == edges[0]["target"])
    assert next(n["label"] for n in result["nodes"] if n["id"] == owner) == "API"


def test_imported_call_is_owned_by_nested_async_function_not_outer_hook(tmp_path):
    result = graph(tmp_path, {
        'api.ts': 'export function send() {}',
        'hook.ts': "import { send } from './api';\nfunction hook() { const save = async () => { await send(); }; return save; }",
    })
    assert calls(result, 'save()', 'send()')
    assert not calls(result, 'hook()', 'send()')


def test_python_constructor_member_is_not_guessed_for_factory(tmp_path):
    result = graph(tmp_path, {"views.py": """
class View:
    def response(self): pass
def route():
    return View().response()
def factory():
    return View()
def unknown():
    return factory().response()
"""})
    assert calls(result, "route()", ".response()")
    assert not calls(result, "unknown()", ".response()")


def test_shadowed_constructor_does_not_bind_to_imported_class(tmp_path):
    result = graph(tmp_path, {
        "api.ts": "export class API { post() {} }",
        "save.ts": "import { API } from './api';\nfunction save(API: any) { return new API().post(); }",
    })
    assert not calls(result, "save()", ".post()")


def test_same_named_block_functions_keep_separate_bindings(tmp_path):
    result = graph(tmp_path, {'a.ts': '''
function outer(flag: boolean) {
  if (flag) { const inner = () => targetA(); inner(); }
  else { const inner = () => targetB(); inner(); }
}
function targetA() {}
function targetB() {}
'''})
    inner = [n['id'] for n in result['nodes'] if n['label'] == 'inner()']
    assert len(inner) == 2
    a = calls(result, 'inner()', 'targetA()')
    b = calls(result, 'inner()', 'targetB()')
    assert len(a) == len(b) == 1
    assert a[0]['source'] != b[0]['source']
    assert {e['target'] for e in calls(result, 'outer()', 'inner()')} == set(inner)


def test_rebound_python_class_does_not_keep_false_extracted_method(tmp_path):
    result = graph(tmp_path, {'a.py': '''
class View:
    def response(self): pass
class Other:
    def response(self): pass
View = Other
def route():
    return View().response()
'''})
    assert not calls(result, 'route()', '.response()')


@pytest.mark.parametrize('files,caller,method', [
    ({'api.ts': 'export class API { post() {} }',
      'a.ts': "import {API as Client} from './api';\nfunction save(){return new Client().post();}"}, 'save()', '.post()'),
    ({'api.py': 'class View:\n def response(self): pass\n',
      'a.py': 'from api import View as Response\ndef route():\n return Response().response()\n'}, 'route()', '.response()'),
    ({'a.ts': 'class Base {post(){}}\nclass API extends Base {}\nfunction save(){return new API().post();}'}, 'save()', '.post()'),
])
def test_alias_and_single_inheritance_keep_method_binding(tmp_path, files, caller, method):
    result = graph(tmp_path, files)
    assert len(calls(result, caller, method)) == 1


def test_override_selects_child_method_not_base(tmp_path):
    result = graph(tmp_path, {'a.ts': 'class Base {post(){}}\nclass API extends Base {post(){}}\nfunction save(){return new API().post();}'})
    selected = calls(result, 'save()', '.post()')
    assert len(selected) == 1
    methods = {e['target'] for e in result['edges'] if e['relation'] == 'method' and e['source'].endswith('_api')}
    assert selected[0]['target'] in methods


def test_rebound_python_alias_drops_constructor_and_method_not_unrelated_calls(tmp_path):
    result = graph(tmp_path, {
        'api.py': 'class View:\n def response(self): pass\n',
        'a.py': 'from api import View as Response\nResponse = unknown_factory()\ndef route():\n return Response().response()\n',
        'b.py': 'from api import View as Response\ndef valid():\n return Response().response()\n',
    })
    assert not calls(result, 'route()', 'View')
    assert not calls(result, 'route()', '.response()')
    assert calls(result, 'valid()', 'View')
    assert calls(result, 'valid()', '.response()')


@pytest.mark.parametrize('returned', ['{save}', '{send: save}'])
def test_returned_callable_binding_preserves_local_target(tmp_path, returned):
    property_name = 'send' if 'send:' in returned else 'save'
    result = graph(tmp_path, {'a.ts': f'''function factory() {{
 const save = () => target();
 return {returned};
}}
function caller() {{
 const {{{property_name}: action}} = factory();
 action();
}}
function target() {{}}
'''})
    assert calls(result, 'caller()', 'save()')
    assert calls(result, 'save()', 'target()')
    assert not calls(result, 'caller()', 'target()')


@pytest.mark.parametrize('factory,setup', [
    ('function factory(flag) { const save=()=>target(); if(flag) return {save}; return {}; }', 'const {save}=factory(); save();'),
    ('function factory() { const save=()=>target(); return {save}; }', 'let {save}=factory(); save=other; save();'),
    ('function factory() { const save=()=>target(); return {save}; }', 'const {save}=unknown(); save();'),
    ('function factory() { let save=()=>target(); save=other; return {save}; }', 'const {save}=factory(); save();'),
    ('function factory() { const save=()=>target(); return {save}; }', 'const factory=unknown; const {save}=factory(); save();'),
])
def test_uncertain_return_binding_is_not_promoted_to_call(tmp_path, factory, setup):
    result = graph(tmp_path, {'a.ts': factory + '\nfunction caller() {\n' + setup + '\n}\nfunction target() {}'})
    assert not [e for e in result['edges'] if e.get('adapter') == 'returned-callable-v1']


def test_factory_parameter_shadow_is_not_original_factory(tmp_path):
    result = graph(tmp_path, {'a.ts': '''function factory() {
 const save=()=>target(); return {save};
}
function caller(factory) {
 const {save}=factory();
 save();
}
function target() {}'''})
    assert not [e for e in result['edges'] if e.get('adapter') == 'returned-callable-v1']


def test_object_handler_is_not_an_eager_outer_call(tmp_path):
    result = graph(tmp_path, {'a.ts': 'function outer(){\n const handlers={save:()=>target()};\n handlers.save();\n}\nfunction target(){}'})
    assert calls(result, 'handlers.save()', 'target()')
    assert calls(result, 'outer()', 'handlers.save()')
    assert not calls(result, 'outer()', 'target()')


def test_reassigned_object_does_not_keep_project_property_binding(tmp_path):
    result = graph(tmp_path, {'a.ts': '''function outer(other: any) {
 const handlers = {save: () => target()};
 handlers = other;
 handlers.save();
 const fn = handlers[key];
 fn();
}
function target() {}'''})
    assert not [e for e in result['edges'] if e.get('adapter') in ('object-property-v1', 'object-dispatch-candidates-v1')]


def test_multiple_inheritance_is_not_guessed(tmp_path):
    result = graph(tmp_path, {'a.py': '''class A:
 def send(self): pass
class B:
 def send(self): pass
class C(A, B): pass
def route():
 return C().send()
'''})
    assert not [e for e in result['edges'] if e.get('adapter') == 'constructed-receiver-v1']


def test_dynamic_object_dispatch_is_candidate_not_proven_call(tmp_path):
    result = graph(tmp_path, {'a.ts': '''function outer(key){
 const handlers={save:()=>target(), remove:()=>other()};
 const fn=handlers[key];
 fn();
}
function target(){}
function other(){}'''})
    candidates = [e for e in result['edges'] if e.get('relation') == 'possible_calls']
    assert len(candidates) == 2
    assert all(e['confidence'] == 'INFERRED' and e['context'] == 'dynamic_dispatch' for e in candidates)
    assert not calls(result, 'outer()', 'handlers.save()')
    assert not calls(result, 'outer()', 'target()')


def test_block_local_function_is_not_visible_outside_its_block(tmp_path):
    result = graph(tmp_path, {'a.ts': '''
function outer(flag) {
  if (flag) { const inner = () => target(); }
  inner();
}
function target() {}
'''})
    assert not calls(result, 'outer()', 'inner()')


def test_syntax_error_is_reported_as_partial_not_complete(tmp_path, monkeypatch):
    destination = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(destination))
    graph(tmp_path, {'a.ts': 'function broken( {'})
    health = json.loads(destination.read_text())
    assert health['extraction_status'] == 'PARTIAL'
    assert any(e['error'] == 'AST_HAS_ERROR' for e in health['parser_errors'])


@pytest.mark.parametrize('name,source', [('a.json', '{"setting": "do-not-publish-value"}'),
                                        ('a.yml', 'setting: do-not-publish-value\n')])
def test_structured_data_has_file_node_without_leaking_values(tmp_path, name, source):
    result = graph(tmp_path, {name: source})
    assert any(n.get('file_type') == 'data' and n.get('source_file', '').endswith(name) for n in result['nodes'])
    assert 'do-not-publish-value' not in json.dumps(result)


@pytest.mark.parametrize('source', ['export const C=({value}: {value: number}) => <button>{value}</button>;',
                                   'export const C=() => <button>Set & Lock</button>;'])
def test_jsx_dialect_and_text_recovery_preserve_callable(tmp_path, monkeypatch, source):
    destination = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(destination))
    result = graph(tmp_path, {'a.jsx': source})
    assert any(n['label'] == 'C()' for n in result['nodes'])
    health = json.loads(destination.read_text())
    assert health['parser_errors'] == []
    assert health['skipped_files'] == []


def test_import_type_preserves_runtime_call(tmp_path, monkeypatch):
    destination = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(destination))
    result = graph(tmp_path, {'a.ts': """
function load<T>(path: string) {}
function run() { load<typeof import('./store')>(
    './store',
); }
"""})
    assert calls(result, 'run()', 'load()')
    health = json.loads(destination.read_text())
    assert health['parser_errors'] == []
    assert health['parser_recoveries'][0]['kind'] == 'ts_import_type_argument'


def test_real_js_syntax_error_retains_exact_source_span(tmp_path, monkeypatch):
    destination = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(destination))
    graph(tmp_path, {'a.js': 'function main() { try {} catch {}\n case {}\n target(); }'})
    health = json.loads(destination.read_text())
    assert health['extraction_status'] == 'PARTIAL'
    assert any(e['line'] == 2 and e['node_type'] == 'ERROR' for e in health['parser_errors'])


@pytest.mark.parametrize('failure', ['parser', 'resolver'])
def test_extraction_failure_is_visible_and_not_silently_successful(tmp_path, monkeypatch, failure):
    from graphify_integrity import checked_resolvers
    path = tmp_path / 'a.ts'
    health = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(health))
    def broken(*args):
        raise ValueError('сбой resolver')
    resolver = extract.LanguageResolver('broken', frozenset({'.ts'}), broken)
    per_file = [{'nodes': [], 'error': 'parser crashed'}] if failure == 'parser' else [{'nodes': [{'id': 'a'}]}]
    with pytest.raises(RuntimeError, match='EXTRACTION_FAILED'):
        checked_resolvers([path], per_file, [], [], resolvers=[] if failure == 'parser' else [resolver])
    receipt = json.loads(health.read_text())
    assert receipt['extraction_status'] == 'PARTIAL'
    assert receipt['parser_errors'] if failure == 'parser' else receipt['resolver_failures']


def test_oversized_data_skip_is_partial_not_fatal(tmp_path, monkeypatch):
    from graphify_integrity import checked_resolvers
    path = tmp_path / 'big.json'
    health = tmp_path / 'health.json'
    monkeypatch.setenv('GRAPHIFY_EXTRACTION_HEALTH', str(health))
    checked_resolvers([path], [{'nodes': [], 'error': 'json file too large to index'}], [], [], resolvers=[])
    receipt = json.loads(health.read_text())
    assert receipt['extraction_status'] == 'PARTIAL'
    assert receipt['parser_errors'] == [{'file': str(path), 'error': 'json file too large to index', 'fatal': False}]


def test_cli_workers_keep_adapter_when_extracting_nested_functions(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'a.ts').write_text('function outer() { const inner = () => target(); return inner; }\nfunction target() {}')
    (source / 'b.ts').write_text('function other() {}')
    out = tmp_path / 'out'
    subprocess.run([sys.executable, str(Path(graphify_extract.__file__)), 'extract', str(source),
                    '--code-only', '--no-cluster', '--max-workers', '2', '--out', str(out)],
                   env={**os.environ, 'PYTHONHASHSEED': '0', 'GRAPHIFY_OUT': 'graphify-out'},
                   check=True, capture_output=True, timeout=60)
    result = json.loads((out / 'graphify-out/graph.json').read_text())
    result['edges'] = result.get('edges', result.get('links', []))
    assert calls(result, 'inner()', 'target()')
    assert not calls(result, 'outer()', 'target()')
