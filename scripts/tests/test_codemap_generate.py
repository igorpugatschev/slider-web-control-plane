import hashlib
import json
import re
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATOR = REPO_ROOT / "scripts" / "codemap-generate.mjs"


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, text=True, capture_output=True, check=False)


def make_repo(tmp_path, name="sample-repo"):
    repo = tmp_path / name
    (repo / "docs").mkdir(parents=True)
    (repo / "svc.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    (repo / "README.md").write_text("# sample\n", encoding="utf-8")
    (repo / "docs" / "notes.md").write_text("notes\n", encoding="utf-8")
    sh(repo, "git", "init", "-q")
    sh(repo, "git", "config", "user.email", "test@example.com")
    sh(repo, "git", "config", "user.name", "test")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "init")
    return repo


def generate(repo, *extra):
    return sh(repo, "node", str(GENERATOR), "--root", str(repo), *extra)


def check(repo):
    return generate(repo, "--check")


def test_generate_and_check_roundtrip(tmp_path):
    repo = make_repo(tmp_path)
    completed = generate(repo)
    assert completed.returncode == 0, completed.stderr
    lock = json.loads((repo / "docs/codemap/codemap.lock").read_text(encoding="utf-8"))
    assert "fingerprint_scope" in lock
    assert lock["module_fingerprints"]

    # Правка документации не делает карту stale.
    (repo / "README.md").write_text("# sample\n\nновая строка документации\n", encoding="utf-8")
    completed = check(repo)
    assert completed.returncode == 0, completed.stderr
    assert "CODEMAP CHECK: PASS" in completed.stdout

    # Правка кода делает карту stale и --check это ловит без записи.
    (repo / "svc.py").write_text("def main():\n    return 2\n", encoding="utf-8")
    completed = check(repo)
    assert completed.returncode == 1
    assert "CODEMAP STALE_NODE" in completed.stderr


def test_html_embeds_same_json_with_sha(tmp_path):
    repo = make_repo(tmp_path)
    completed = generate(repo)
    assert completed.returncode == 0, completed.stderr
    json_text = (repo / "docs/codemap/codemap.json").read_text(encoding="utf-8")
    html = (repo / "docs/codemap/codemap.html").read_text(encoding="utf-8")
    meta = re.search(r'content="([0-9a-f]{64})"', html)
    assert meta, "в html нет meta codemap-json-sha256"
    assert meta.group(1) == hashlib.sha256(json_text.encode("utf-8")).hexdigest()
    embedded = re.search(
        r'<script id="codemap-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert embedded, "в html нет встроенного JSON"
    assert json.loads(embedded.group(1)) == json.loads(json_text)


def make_docs_repo(tmp_path, name="docs-repo"):
    repo = tmp_path / name
    (repo / "docs" / "spec").mkdir(parents=True)
    (repo / "docs" / "cases").mkdir(parents=True)
    (repo / "contracts").mkdir(parents=True)
    (repo / "docs" / "spec" / "req.md").write_text(
        "# Требование\n\n- REQ-100: вход пользователя\n\nСм. [кейс](../cases/case.md)\n",
        encoding="utf-8",
    )
    (repo / "docs" / "cases" / "case.md").write_text(
        "# Кейс\n\nПокрывает REQ-100.\n\n`automation: tests/test_x.py`\n",
        encoding="utf-8",
    )
    (repo / "contracts" / "schema.json").write_text('{"requirement": "REQ-100"}\n', encoding="utf-8")
    (repo / "docs" / "flow.puml").write_text("@startuml\nAlice -> Bob\n@enduml\n", encoding="utf-8")
    sh(repo, "git", "init", "-q")
    sh(repo, "git", "config", "user.email", "test@example.com")
    sh(repo, "git", "config", "user.name", "test")
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "init")
    return repo


def test_docs_profile_builds_nested_nodes_and_provable_relations(tmp_path):
    repo = make_docs_repo(tmp_path)
    completed = generate(repo, "--docs")
    assert completed.returncode == 0, completed.stderr
    assert "nodes=4" in completed.stdout, completed.stdout
    assert "edges=0" not in completed.stdout, completed.stdout

    codemap = json.loads((repo / "docs/codemap/codemap.json").read_text(encoding="utf-8"))
    node_ids = {node["id"] for node in codemap["nodes"]}
    assert {"docs", "docs-spec", "docs-cases", "contracts"} <= node_ids
    edge_types = {edge["type"] for edge in codemap["edges"]}
    assert {"links", "references"} <= edge_types
    assert codemap["flows"] == []
    for edge in codemap["edges"]:
        assert edge["evidence"], "ребро без доказательства"
        assert edge["from"] in node_ids and edge["to"] in node_ids

    lock = json.loads((repo / "docs/codemap/codemap.lock").read_text(encoding="utf-8"))
    assert "документац" in lock["fingerprint_scope"]

    # В docs-профиле правка markdown делает карту stale.
    (repo / "docs" / "spec" / "req.md").write_text(
        "# Требование\n\n- REQ-200: другой вход\n\nСм. [кейс](../cases/case.md)\n",
        encoding="utf-8",
    )
    completed = check(repo)
    assert completed.returncode == 1
    assert "CODEMAP STALE_NODE" in completed.stderr


def test_refuses_repositories_with_specialized_generators(tmp_path):
    for repository_name, expected_command in (
        ("slider-web-control-plane", "node scripts/update-codexcli-codemap.mjs"),
        ("slider-autotests", "node scripts/codemap-generate.mjs --root ."),
    ):
        repo = make_repo(tmp_path, repository_name)
        completed = generate(repo)

        assert completed.returncode == 2
        assert expected_command in completed.stderr
        assert not (repo / "docs/codemap/codemap.json").exists()
