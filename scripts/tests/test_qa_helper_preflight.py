"""Реальные offline pytest-контрпримеры ошибок helpers до стендового запуска."""

import hashlib
import json
import subprocess
import sys
import os
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa_helper_preflight import HelperContractBlocked, changed_helpers, definitions, run_preflight, verify_ledger, validate_bindings


def fixture_python(root):
    return root / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")


def link_fixture_venv(root):
    target = Path(sys.executable).parent.parent
    link = root / ".venv"
    if os.name == "nt":
        result = subprocess.run([os.environ.get("COMSPEC", "cmd.exe"), "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, check=False)
        if result.returncode:
            pytest.fail("VENV FIXTURE BLOCKED: не удалось создать Windows directory junction")
    else:
        link.symlink_to(target, target_is_directory=True)
    if not fixture_python(root).is_file():
        pytest.fail("VENV FIXTURE BLOCKED: отсутствует интерпретатор связанного venv")


@pytest.fixture
def repository(tmp_path):
    for args in (["init", "-b", "main"], ["config", "user.email", "qa@example.invalid"],
                 ["config", "user.name", "QA fixture"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    with (tmp_path / ".git/info/exclude").open("a") as stream:
        stream.write("\n.venv/\n.reports/\n.worktrees/\n")
    (tmp_path / "README.md").write_text("fixture\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "README.md"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "fixture"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "update-ref", "refs/remotes/origin/main", "HEAD"],
                   check=True, capture_output=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "framework_tests").mkdir()
    link_fixture_venv(tmp_path)
    return tmp_path


BAD = {
    "raw": 'def _persisted_block(payload):\n    return next(s for s in payload if s.get("id") == "1001")\n',
    "signature": 'def _wait(predicate, description, obsolete):\n    return predicate()\n',
    "ack": 'def _ack(response):\n    assert response["status"] == 200\n',
}
GOOD = {
    "raw": 'def _persisted_block(payload):\n    return next(s for s in payload["api"]["slides"] if s.get("id") == "1001")\n',
    "signature": 'def _wait(predicate, *, description):\n    return predicate()\n',
    "ack": 'def _ack(response):\n    assert response["status"] == 200\n    assert response["json"]["success"] is True\n',
}
CASES = {
    "raw": 'assert helper._persisted_block({"api":{"slides":[{"id":"1001"}]}}) == {"id":"1001"}',
    "signature": 'assert helper._wait(lambda: True, description="готово") is True',
    "ack": 'with pytest.raises(AssertionError):\n        helper._ack({"status":200,"json":{"success":False}})',
}
SYMBOLS = {"raw": "_persisted_block", "signature": "_wait", "ack": "_ack"}


def prepare(root, kind, source):
    module = root / "tests/helper.py"
    module.write_text(source)
    node = "framework_tests/test_contract.py::test_contract"
    (root / "framework_tests/test_contract.py").write_text(
        'import importlib.util\nfrom pathlib import Path\nimport pytest\n'
        'spec = importlib.util.spec_from_file_location("helper", Path(__file__).parents[1]/"tests/helper.py")\n'
        'helper = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(helper)\n'
        'def test_contract():\n    ' + CASES[kind] + '\n')
    evidence = {"helper_contracts": {"target_paths": ["tests/helper.py"], "bindings": [{"source": "tests/helper.py", "symbol": SYMBOLS[kind],
        "sha256": hashlib.sha256(module.read_bytes()).hexdigest(), "nodes": [node]}]}}
    return evidence


@pytest.mark.parametrize("kind", ["raw", "signature", "ack"])
def test_real_bad_helpers_block_and_corrected_helpers_pass(repository, kind):
    """Одинаковый независимый контракт отвергает старый дефект и принимает исправление."""
    root = repository
    evidence = prepare(root, kind, BAD[kind])
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACT_FAILED"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/bad")
    evidence = prepare(root, kind, GOOD[kind])
    receipt = run_preflight(root, fixture_python(root), evidence, root / ".reports/good")
    assert receipt["status"] == "PASS"
    assert receipt["product_verdict"] == "NOT_EVALUATED"
    assert json.loads((root / ".reports/good/helper-contracts.json").read_text()) == receipt


def test_missing_and_stale_binding_prevent_execution(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACTS_REQUIRED"):
        run_preflight(root, fixture_python(root), {}, root / ".reports/result", ["tests/helper.py"])
    evidence["helper_contracts"]["bindings"][0]["sha256"] = "0" * 64
    with pytest.raises(HelperContractBlocked, match="HELPER_BINDING_STALE"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")
    assert json.loads((root / ".reports/result/helper-contracts.json").read_text())["status"] == "BLOCKED"


def test_binding_error_lists_exact_missing_and_stale_helpers(repository):
    root = repository
    first = root / "tests/first.py"
    second = root / "tests/second.py"
    first.write_text("def helper_first():\n    return 1\n")
    second.write_text("def helper_second():\n    return 2\n")
    changed = {
        ("tests/first.py", "helper_first"): hashlib.sha256(first.read_bytes()).hexdigest(),
        ("tests/second.py", "helper_second"): hashlib.sha256(second.read_bytes()).hexdigest(),
    }
    contract = {"bindings": [{
        "source": "tests/first.py",
        "symbol": "helper_first",
        "sha256": "0" * 64,
        "nodes": ["framework_tests/test_contract.py::test_contract"],
    }]}

    with pytest.raises(HelperContractBlocked, match="HELPER_BINDING_STALE") as blocked:
        validate_bindings(root, changed, contract)

    assert blocked.value.bindings == {
        "missing": [{
            "source": "tests/second.py",
            "symbol": "helper_second",
            "sha256": changed[("tests/second.py", "helper_second")],
        }],
        "stale": [{
            "source": "tests/first.py",
            "symbol": "helper_first",
            "sha256": changed[("tests/first.py", "helper_first")],
            "actual_sha256": "0" * 64,
        }],
    }


@pytest.mark.parametrize("body", ["pytest.skip('нет данных')", "pytest.xfail('ожидание')"])
def test_skip_and_xfail_do_not_prove_contract(repository, body):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    (root / "framework_tests/test_contract.py").write_text('import pytest\ndef test_contract():\n    ' + body + '\n')
    with pytest.raises(HelperContractBlocked, match="HELPER_EXECUTION_INCOMPLETE|HELPER_CONTRACT_FAILED"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")


def test_network_is_denied_in_contract(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    (root / "framework_tests/test_contract.py").write_text(
        'import socket\ndef test_contract():\n    socket.create_connection(("example.invalid",443))\n')
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACT_FAILED"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")


def test_import_time_network_is_denied_before_collection(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    (root / "framework_tests/test_contract.py").write_text(
        'import socket\nsocket.create_connection(("example.invalid",443))\ndef test_contract(): pass\n')
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACT_FAILED"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")
    receipt = json.loads((root / ".reports/result/helper-contracts.json").read_text())
    assert receipt["returncode"] != 0
    assert receipt["status"] == "BLOCKED"


def test_system_interpreter_is_rejected(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    with pytest.raises(HelperContractBlocked, match="HELPER_VENV_REQUIRED"):
        run_preflight(root, sys.executable, evidence, root / ".reports/result")


def test_failed_attempt_invalidates_old_pass_and_keeps_outcomes(repository):
    root = repository
    evidence = prepare(root, "ack", GOOD["ack"])
    output = root / ".reports/result"
    assert run_preflight(root, fixture_python(root), evidence, output)["status"] == "PASS"
    evidence = prepare(root, "ack", BAD["ack"])
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACT_FAILED"):
        run_preflight(root, fixture_python(root), evidence, output)
    receipt = json.loads((output / "helper-contracts.json").read_text())
    assert receipt["status"] == "BLOCKED"
    assert receipt["returncode"] == 1
    assert any(event.get("outcome") == "failed" for event in receipt["events"])


def test_unrelated_passing_node_cannot_cover_helper(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    (root / "framework_tests/test_contract.py").write_text('def test_contract():\n    assert True\n')
    with pytest.raises(HelperContractBlocked, match="HELPER_NOT_EXERCISED"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")


def test_changed_sources_during_contract_invalidate_receipt(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    contract = root / "framework_tests/test_contract.py"
    contract.write_text(contract.read_text().replace(
        'assert helper._persisted_block',
        'p=Path(__file__).parents[1]/"tests/helper.py"; p.write_text(p.read_text()+"#changed\\n"); assert helper._persisted_block'))
    with pytest.raises(HelperContractBlocked, match="HELPER_SOURCE_CHANGED_DURING_PREFLIGHT"):
        run_preflight(root, fixture_python(root), evidence, root / ".reports/result")
    assert json.loads((root / ".reports/result/helper-contracts.json").read_text())["status"] == "BLOCKED"


def test_discovery_includes_fixture_and_class_helpers_excludes_test_bodies():
    source = '''
@pytest.fixture
def owned_document(): return 1
class Helper:
    def read(self): return 2
    async def save(self): return 3
    def test_example(self): return 4
def test_runtime(): return 5
'''
    assert set(definitions(source)) == {"owned_document", "Helper.read", "Helper.save"}


def test_unchanged_helpers_need_no_contract(repository):
    root = repository
    prepare(root, "raw", GOOD["raw"])
    subprocess.run(["git", "-C", str(root), "add", "tests/helper.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "commit", "-m", "helper"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "update-ref", "refs/remotes/origin/main", "HEAD"],
                   check=True, capture_output=True)
    assert changed_helpers(root)[1] == {}
    assert run_preflight(root, fixture_python(root), {}, root / ".reports/result")["status"] == "NOT_REQUIRED"


@pytest.mark.parametrize("mode", ["pytest", "probe", "matrix", "pytest-directory", "pytest-ignore", "pytest-collect", "pytest-q"])
def test_launcher_blocks_all_runtime_modes_before_context_or_product(repository, mode):
    repo = repository
    worktrees = repo / ".worktrees"
    worktrees.mkdir()
    worktree = worktrees / "slider-autotests-28596"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-b", "codex/qa-28596", str(worktree)],
                   check=True, capture_output=True)
    link_fixture_venv(worktree)
    (worktree / "tests").mkdir()
    (worktree / "tests/helper.py").write_text(GOOD["raw"])
    (worktree / "tests/target.py").write_text('def test_target(): pass\n')
    sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    evidence = {"task_id": "28596", "context_gate_v1": {
        "target_repository": str(repo), "target_sha": sha, "indexed_sha": sha,
        "freshness_evidence": "fixture", "channel": "native-fallback", "fallback_reason": "tool-unavailable",
        "revision_reads": [f"git show {sha}:README.md"]},
        "deployment": {"component": "dashboard", "mode": "stage-auto-deploy", "source_sha": sha, "deployed_sha": sha}}
    evidence["helper_contracts"] = {"target_paths": ["tests/helper.py"]}
    if mode == "pytest-ignore":
        evidence["helper_contracts"]["target_paths"] = []
    evidence_path = repo / "evidence.json"
    evidence_path.write_text(json.dumps(evidence))
    cp = Path(__file__).resolve().parents[2]
    command = ["node", str(cp / "scripts/run-slider-qa-task-tests.mjs"), "--task", "28596", "--owner", "codex",
               "--worktree", str(worktree), "--evidence", str(evidence_path)]
    if mode == "matrix":
        plan = repo / "plan.json"
        (worktree / "tests/ui").mkdir()
        (worktree / "tests/ui/target.py").write_text("def test_target(): pass\n")
        plan.write_text(json.dumps({"nodes": ["tests/ui/target.py::test_target"]}))
        command += ["--browser-plan", str(plan)]
    else:
        command += ["--", str(fixture_python(worktree).relative_to(worktree)), "-m", "pytest" if mode.startswith("pytest") else "scripts.runtime_probe_runner"]
        if mode.startswith("pytest"):
            command.append("tests/target.py")
        if mode == "pytest-directory":
            command.append("tests")
        if mode == "pytest-ignore":
            command.extend(["--ignore", "tests/helper.py"])
        if mode == "pytest-collect":
            command.append("--collect-only")
        if mode == "pytest-q":
            command.append("-q")
    result = subprocess.run(command, capture_output=True, text=True,
                            env={**os.environ, "SLIDER_AUTOTESTS_ROOT": str(repo),
                                 "SLIDER_AUTOTESTS_WORKTREES_ROOT": str(worktrees)})
    assert result.returncode != 0
    if mode in {"pytest-ignore", "pytest-collect"}:
        assert "CONTEXT_BINDING_REQUIRED" in result.stderr
        assert "HELPER_CONTRACTS_REQUIRED" not in result.stderr
        if mode == "pytest-collect":
            assert "NOT_RUN_COLLECT_ONLY" in result.stdout
    else:
        assert ("HELPER_SCOPE_UNSUPPORTED" if mode == "pytest-directory" else "HELPER_CONTRACTS_REQUIRED") in result.stderr
        assert "CONTEXT_BINDING_REQUIRED" in result.stderr
    assert not (worktree / ".reports/context-runs").exists()


def test_imported_changed_helper_is_required_but_unrelated_wip_is_not(repository):
    root = repository
    evidence = prepare(root, "raw", GOOD["raw"])
    (root / "tests/target.py").write_text('from tests.helper import _persisted_block\ndef test_runtime(): pass\n')
    (root / "tests/unrelated.py").write_text('def _other(): return 1\n')
    targets = ["tests/target.py"]
    assert set(changed_helpers(root, targets)[1]) == {("tests/helper.py", "_persisted_block")}
    assert run_preflight(root, fixture_python(root), evidence, root / ".reports/result", targets)["status"] == "PASS"
    with pytest.raises(HelperContractBlocked, match="HELPER_CONTRACTS_REQUIRED"):
        run_preflight(root, fixture_python(root), {}, root / ".reports/missing", targets)


def test_stable_target_ignores_unrelated_dirty_helper(repository):
    root = repository
    (root / "tests/target.py").write_text('def test_runtime(): pass\n')
    (root / "tests/unrelated.py").write_text('def _other(): return 1\n')
    result = run_preflight(root, fixture_python(root), {}, root / ".reports/result", ["tests/target.py"])
    assert result["status"] == "NOT_REQUIRED"


def test_changed_import_in_other_package_is_in_scope(repository):
    root = repository
    (root / "clients").mkdir()
    (root / "clients/api.py").write_text('def normalize(raw): return raw\n')
    (root / "tests/target.py").write_text('from clients.api import normalize\ndef test_runtime(): pass\n')
    assert set(changed_helpers(root, ["tests/target.py"])[1]) == {("clients/api.py", "normalize")}


@pytest.mark.parametrize("mutation", ["missing_setup", "missing_teardown", "duplicate_call"])
def test_ledger_requires_exactly_all_three_phases(mutation):
    node = "framework_tests/test_contract.py::test_contract"
    events = [{"kind": "collected", "test": node, "test_id": "one"}]
    reports = [{"kind": "report", "test": node, "test_id": "one", "when": phase, "outcome": "passed"}
               for phase in ("setup", "call", "teardown")]
    if mutation.startswith("missing_"):
        reports = [event for event in reports if event["when"] != mutation[8:]]
    else:
        reports.append(reports[1].copy())
    events += reports + [{"kind": "finished", "exitstatus": 0}]
    with pytest.raises(HelperContractBlocked, match="HELPER_EXECUTION_INCOMPLETE"):
        verify_ledger(events, [node], {})


def test_helper_free_changes_without_scope_do_not_require_unit_test(repository):
    root = repository
    (root / "scripts").mkdir()
    (root / "scripts/stub.py").write_text('print("fixture")\n')
    assert run_preflight(root, fixture_python(root), {}, root / ".reports/result")["status"] == "NOT_REQUIRED"


@pytest.mark.parametrize("relative", ["framework_tests/../tests/test_runtime.py", "framework_tests/./test_runtime.py"])
def test_contract_node_rejects_dot_segments(repository, relative):
    root = repository
    for folder in ("tests", "framework_tests"):
        (root / folder / "test_runtime.py").write_text('def test_runtime(): pass\n')
    binding = {"source": "tests/helper.py", "symbol": "helper", "sha256": "0" * 64,
               "nodes": [relative + "::test_runtime"]}
    with pytest.raises(HelperContractBlocked, match="HELPER_NODE_INVALID"):
        validate_bindings(root.resolve(), {("tests/helper.py", "helper"): "0" * 64}, {"bindings": [binding]})


def test_contract_node_rejects_link_outside_framework_directory(repository):
    root = repository
    (root / "tests/test_runtime.py").write_text('def test_runtime(): pass\n')
    link, target = root / "framework_tests/linked", root / "tests"
    if os.name == "nt":
        result = subprocess.run([os.environ.get("COMSPEC", "cmd.exe"), "/c", "mklink", "/J", str(link), str(target)],
                                capture_output=True, check=False)
        if result.returncode:
            pytest.fail("VENV FIXTURE BLOCKED: не удалось создать Windows directory junction для проверки node boundary")
    else:
        link.symlink_to(target, target_is_directory=True)
    binding = {"source": "tests/helper.py", "symbol": "helper", "sha256": "0" * 64,
               "nodes": ["framework_tests/linked/test_runtime.py::test_runtime"]}
    with pytest.raises(HelperContractBlocked, match="HELPER_NODE_INVALID"):
        validate_bindings(root.resolve(), {("tests/helper.py", "helper"): "0" * 64}, {"bindings": [binding]})
