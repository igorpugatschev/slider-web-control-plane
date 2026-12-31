"""Проверка изоляции ссылок SCIP и отказа без потери основного графа."""

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import slider_rag_scip as scip


def test_indexer_stops_above_total_memory_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(scip, "tree_rss", lambda: scip.LIMIT_KIB * 1024 + 1)
    script = tmp_path / "worker.mjs"
    script.write_text("setTimeout(() => {}, 5000);")
    with pytest.raises(ValueError, match="MEMORY_LIMIT"):
        scip.run_node(tmp_path, script)


def test_disabled_stale_and_damaged_indexes(tmp_path, monkeypatch):
    monkeypatch.setattr(scip, "ROOT", tmp_path)
    repo = scip.impact.EDITOR
    folder = tmp_path / ".reports/scip"
    folder.mkdir(parents=True)
    links = [dict(source=dict(path="src/main.ts", line=3), role="reference",
                  target=dict(path=f"src/{name}.ts", line=1, name="run")) for name in ("a", "b")]
    raw = json.dumps(dict(repo=repo, schema=1, sha="a"*40, scope=scip.SCOPES[repo],
                          lock=scip.digest((scip.TOOLS / "package-lock.json").read_bytes()),
                          links=links)).encode()
    key = scip.digest(raw)
    path = folder / f"{key}.json"
    path.write_bytes(raw)
    gaps = set()
    versions = {repo: "a"*40}
    assert not scip.supplement(None, versions, gaps, symbol="run") and not gaps
    assert len(scip.supplement(key, versions, gaps, symbol="run")) == 2
    assert "SCIP_AMBIGUOUS_DEFINITION" in gaps
    assert len(scip.supplement(key, versions, gaps, changes={"src/a.ts"})) == 1
    assert not scip.supplement(key, {repo: "b"*40}, gaps, symbol="run")
    assert "SCIP_UNAVAILABLE" in gaps
    path.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="HASH_MISMATCH"):
        scip.lookup(key, versions)


@pytest.mark.skipif(not (scip.TOOLS / "node_modules/@sourcegraph/scip-typescript").exists(),
                    reason="Отдельно устанавливаемый индексатор SCIP")
def test_alias_resolves_to_imported_definition_only(tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.ts").write_text("export function run() {}")
    (tmp_path / "main.ts").write_text("import {run as go} from './b';\ngo();")
    (tmp_path / "package.json").write_text('{"name":"sample","version":"1.0.0"}')
    (tmp_path / "tsconfig.json").write_text('{"include":["*.ts"]}')
    scip.run_node(tmp_path, scip.TOOLS / "node_modules/@sourcegraph/scip-typescript/dist/src/main.js",
                  "index", "--no-progress-bar")
    links = json.loads(scip.run_node(tmp_path, scip.TOOLS / "references.mjs"))["links"]
    assert [(r["target"]["path"], r["target"]["name"]) for r in links
            if r["source"]["path"] == "main.ts" and r["source"]["line"] == 2] == [("b.ts", "run")]
