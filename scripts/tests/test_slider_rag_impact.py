"""Границы подтверждения межрепозиторных связей."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slider_rag_impact as impact


def test_style_imports_resolve_relative_paths_and_ignore_unrelated_files(monkeypatch):
    def git(root, *args):
        if args[0] == "grep":
            return (b"sha:src/ui/Panel.tsx:2:import s from './Panel.module.scss'\n"
                    b"sha:src/ui/Panel.tsx:3:import '../base.css'\n"
                    b"sha:src/Other.tsx:4:import './ui/base.css'\n")
        if "--name-only" in args:
            return b"src/ui/Panel.module.scss\0src/base.css\0"
        return b"@@ -1 +1 @@\n"
    monkeypatch.setattr(impact.rag, "git", git)
    gaps = set()
    changes = impact.changed_files(None, "base", "sha", gaps)
    paths = impact.impact_paths({}, changes, gaps)
    impact.style_imports(None, "sha", set(changes), paths, gaps)
    assert not gaps and "src/Other.tsx" not in paths
    assert [r["line"] for r in paths["src/ui/Panel.tsx"]] == [2, 3]


def test_reuse_requires_confirmation_and_identical_versions_and_scope(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(impact, "REGISTRY", tmp_path / "missing")
    sha = ["a" * 40]
    monkeypatch.setattr(impact.rag, "revision", lambda root: sha[0])
    calls = []

    def search(*args):
        calls.append(args)
        return dict(chains=[{"case": "TC-A-01"}], versions={"tests": sha[0]})

    monkeypatch.setattr(impact, "run", search)

    def invoke(scope, version, *extra):
        monkeypatch.setattr(sys, "argv", ["impact", "--id", "123", "--scope", scope, "--source-version", version, *extra])
        impact.main()
        return capsys.readouterr().out

    cache = tmp_path / "reviewed.json"
    cache.write_text(invoke("testing", "v1"))
    options = ["--reuse", str(cache), "--confirmed-sha256", impact.hashlib.sha256(cache.read_bytes()).hexdigest()]
    assert json.loads(invoke("testing", "v1", *options))["reuse_status"] == "REUSED"
    assert len(calls) == 1
    assert json.loads(invoke("testing", "v1", *options, "--topic", "template fill"))["reuse_status"] == "FRESH"
    invoke("stage", "v1", *options)
    invoke("testing", "v2", *options)
    sha[0] = "b" * 40
    invoke("testing", "v1", *options)
    sha[0] = "a" * 40
    cache.write_text("{}")
    invoke("testing", "v1", *options)
    assert len(calls) == 6


def test_named_case_table_resolves_short_symbols_only_with_explicit_section_file():
    table = """| Кейс | Ожидание | Автотест |
| --- | --- | --- |
| STYLE-PLOT-01 | текст | `tests/ui/a.py::test_one` |
| STYLE-PLOT-02 | `test_wrong` | `test_two[chromium]` |
"""
    body = '  - source_task: "12345"\n## Проверки\nВсе проверки — в `slider-autotests/tests/ui/a.py`.\n' + table
    functions = {("tests/ui/a.py", name): list(impact.rag.parse("tests/ui/a.py", "b", f"def {name}(): pass"))
                 for name in ("test_one", "test_two", "test_wrong")}
    chains = impact.trace("12345", {}, [("case.md", body)], functions, {}, {}, set())
    assert [(c["case"], [t["symbol"] for t in c["tests"]]) for c in chains] == [
        ("STYLE-PLOT-01", ["test_one"]), ("STYLE-PLOT-02", ["test_two"])]
    assert chains[1]["tests"][0]["documented_parameters"] == "[chromium]"
    other = impact.trace("STYLE-PLOT-02", {}, [("case.md", body + "## Другое\n" + table)],
                         functions, {}, {}, set())
    assert len(other) == 2 and other[1]["tests"] == []


def test_removed_test_does_not_resolve_to_namesake_or_next_case():
    document = """## TC-A-001
Требование: REQ-A-001
`tests/removed.py::test_save`
## TC-A-002
`tests/current.py::test_save`
"""
    rows = list(impact.rag.parse("tests/current.py", "blob", "def test_save(): pass"))
    functions = {("tests/current.py", "test_save"): rows}
    gaps = set()
    chains = impact.trace("REQ-A-001", {}, [("case.md", document)], functions, {}, {}, gaps)
    assert [chain["tests"] for chain in chains] == [[]]
    assert "TEST_NOT_FOUND:tests/removed.py::test_save" in gaps


def test_partial_graph_keeps_explicit_links_but_not_old_branch(tmp_path, monkeypatch):
    graph = tmp_path / "graph"
    graph.write_bytes(b'{"nodes":[]}')
    registry = tmp_path / "registry"
    registry.write_text(json.dumps({"repositories": [dict(
        source_root=str(tmp_path.resolve()), name=impact.EDITOR, graph=str(graph),
        source_sha="new", freshness_status="CURRENT", extraction_status="PARTIAL",
        graph_sha256=impact.hashlib.sha256(graph.read_bytes()).hexdigest(), dirty=False)]}))
    monkeypatch.setattr(impact, "REGISTRY", registry)
    gaps = set()
    assert impact.graph(impact.EDITOR, tmp_path, "old", gaps) == {}
    assert "GRAPH_VERSION_MISMATCH:slider-web-editor" in gaps
    assert impact.graph(impact.EDITOR, tmp_path, "new", gaps) == {"nodes": []}
    assert "PARTIAL_EXTRACTION:slider-web-editor" in gaps
    graph.write_bytes(b'{"nodes":[1]}')
    assert impact.graph(impact.EDITOR, tmp_path, "new", gaps) == {}
    assert "GRAPH_HASH_MISMATCH:slider-web-editor" in gaps


def test_isolated_editor_requires_same_checkout_and_verified_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(impact, "REGISTRY", tmp_path / "missing")
    graph = tmp_path / "graph.json"
    graph.write_bytes(b'{"nodes":[1]}')
    registry = tmp_path / "isolated.json"
    registry.write_text(json.dumps({"repositories": [dict(
        source_root=str(tmp_path.resolve()), name=impact.EDITOR, graph=str(graph),
        source_sha="new", freshness_status="CURRENT", extraction_status="COMPLETE",
        graph_sha256=impact.hashlib.sha256(graph.read_bytes()).hexdigest(), dirty=False)]}))
    gaps = set()
    assert impact.graph(impact.EDITOR, tmp_path, "new", gaps, registry) == {"nodes": [1]}
    assert not gaps
    assert not impact.graph(impact.EDITOR, tmp_path / "other", "new", gaps, registry)
    assert not impact.graph(impact.EDITOR, tmp_path, "old", gaps, registry)
    graph.write_bytes(b'{"nodes":[]}')
    assert not impact.graph(impact.EDITOR, tmp_path, "new", gaps, registry)
    assert "GRAPH_HASH_MISMATCH:slider-web-editor" in gaps


def test_topic_suggests_paths_without_claiming_coverage():
    rows = list(impact.rag.parse("tests/test_template.py", "blob",
                                 "def test_generation_fill(): pass\ndef test_login(): pass"))
    hits = impact.topic_candidates("template generation", [rows], "sha")
    assert [hit["id"] for hit in hits] == ["test_generation_fill"]
    assert hits[0]["role"] == "candidate" and hits[0]["version"] == "sha"


def test_callers_follow_only_extracted_calls_from_changed_declaration():
    def node(key, line=1):
        return dict(id=key, source_file=f"src/{key}.ts", source_location=f"L{line}", _callable=True)

    def call(source, target, confidence="EXTRACTED"):
        return dict(source=source, target=target, relation="calls", confidence=confidence,
                    source_file=f"src/{source}.ts", source_location="L2")

    data = dict(nodes=[node("a"), node("b"), node("c"), node("d", 5)],
                links=[call("b", "a"), call("a", "b"), call("c", "a", "INFERRED"), call("c", "d")])
    paths = impact.impact_paths(data, {"src/a.ts": [(1, 1)], "src/d.ts": [(2, 1)]}, set())
    assert "src/c.ts" not in paths
    assert paths["src/b.ts"][-1]["at"] == "L2"


def test_catalog_gap_is_not_inferred_from_missing_links():
    doc = "## TC-A-001\nНет ссылок\n## TC-A-002\nAUTOMATION_GAP: действие не автоматизировано"
    assert [s["catalog_gap"] for s in impact.sections(doc)] == [None, 4]


def test_card_number_in_heading_is_explicit_evidence():
    doc = "## TC-A-001\n### Смешанный набор шрифтов (Bitrix 29364)\n`tests/ui/t.py::test_a`\n"
    first, loose = impact.sections(doc)
    assert first["case"] == "TC-A-001" and first["tasks"] == {}
    assert loose["case"] is None and loose["tasks"] == {"29364": 2}
    assert loose["links"][0][:2] == ("tests/ui/t.py", "test_a")


def test_catalog_fields_without_heading_keep_file_reference():
    doc = ("- requirement_id: EDITOR-TEXT-UPPERCASE\n"
           "- test_case_id: EDITOR-TEXT-UPPERCASE-LEGACY-SELECTION\n"
           "- automation: slider-autotests/main; файл `tests/ui/test_editor_text_uppercase.py`\n")
    section, = impact.sections(doc)
    assert section["case"] == "EDITOR-TEXT-UPPERCASE-LEGACY-SELECTION"
    assert section["ids"] == {"EDITOR-TEXT-UPPERCASE": 1, "EDITOR-TEXT-UPPERCASE-LEGACY-SELECTION": 2}
    assert section["links"] == [("tests/ui/test_editor_text_uppercase.py", "", "", 3)]


def test_file_candidate_is_ranked_by_commit_terms_and_stays_candidate():
    from types import SimpleNamespace

    rows = {name: [SimpleNamespace(start=start)] for name, start in [
        ("test_text_uppercase_toggle_persists_in_item", 10),
        ("test_partial_uppercase_scope_and_history", 20),
        ("test_save_flow", 30)]}
    functions = {(("tests/ui/t.py"), name): value for name, value in rows.items()}
    section = dict(links=[("tests/ui/t.py", None, None, 7)])
    found = impact.resolve(section, functions, {}, set(), impact.terms("28438 fix uppercase toggle for partial text selection"))
    assert [test["symbol"] for test in found] == [
        "test_text_uppercase_toggle_persists_in_item",
        "test_partial_uppercase_scope_and_history", "test_save_flow"]
    assert found[1]["matched_terms"] == ["partial", "uppercase"]
    assert found[2]["matched_terms"] == []
    assert all(test["kind"] == "file_candidate" for test in found)


def test_http_method_comes_from_nearest_previous_line(monkeypatch):
    diff = "@@ -3 +4 @@\n+>('/api/rest_presentation', data)\n"
    source = "return new API()\n\t.post<\n\t\tResponse,\n\t>('/api/rest_presentation', data)\n"

    def fake_git(root, *args, data=None):
        return diff.encode() if args[0] == "diff" else source.encode()

    monkeypatch.setattr(impact.rag, "git", fake_git)
    gaps = set()
    calls = impact.http_calls(Path("."), "base", "head", {"src/a.ts": [(4, 1)]}, gaps)
    assert calls == [("POST", "/api/rest_presentation", "src/a.ts")]
    assert not gaps


def test_backend_link_pins_route_handler_and_method(tmp_path):
    import subprocess

    repo = tmp_path
    subprocess.run(["git", "init", "-q", repo], check=True)
    route = repo / "route/api/route.py"
    route.parent.mkdir(parents=True)
    route.write_text("@routes_api.route('/api/rest_presentation', methods=['POST'])\n"
                     "@jwt_required\ndef api_rest_presentation(dict_user):\n    pass\n")
    subprocess.run(["git", "-C", repo, "add", "."], check=True)
    subprocess.run(["git", "-C", repo, "-c", "user.name=QA", "-c", "user.email=qa@example.invalid",
                    "commit", "-qm", "Снимок"], check=True)
    sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
    nodes = {("route/api/route.py", "L3", "api_rest_presentation()"): "route_node"}
    gaps = set()
    links = impact.backend_links(repo, sha, [("POST", "/api/rest_presentation", "src/a.ts")], nodes, gaps)
    assert links == [dict(method="POST", path="/api/rest_presentation", frontend="src/a.ts",
                          file="route/api/route.py", line=3, function="api_rest_presentation",
                          graph_id="route_node", verified="STATIC")]
    assert impact.backend_links(repo, sha, [("GET", "/api/rest_presentation", "src/a.ts")], nodes, gaps) == []
    assert "BACKEND_METHOD_MISMATCH" in gaps
