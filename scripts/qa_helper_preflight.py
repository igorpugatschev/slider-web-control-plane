#!/usr/bin/env python3
"""Исполняемый локальный контракт изменённых helpers до продуктового runtime."""

import ast
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path


class HelperContractBlocked(ValueError):
    """Нельзя подтвердить локальный контракт текущих исходников."""

    def __init__(self, reason, *, bindings=None):
        super().__init__(reason)
        self.bindings = bindings


def git(root, *args):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if result.returncode:
        raise HelperContractBlocked("HELPER_BASE_UNAVAILABLE")
    return result.stdout


def definitions(source):
    """Тестовые функции исключены; fixtures и методы классов проверяются."""
    result = {}

    def visit(body, prefix=""):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fixture = any((isinstance(decorator, ast.Name) and decorator.id == "fixture")
                              or (isinstance(decorator, ast.Attribute) and decorator.attr == "fixture")
                              or (isinstance(decorator, ast.Call) and
                                  ((isinstance(decorator.func, ast.Name) and decorator.func.id == "fixture")
                                   or (isinstance(decorator.func, ast.Attribute) and decorator.func.attr == "fixture")))
                              for decorator in node.decorator_list)
                if fixture or not node.name.startswith("test_"):
                    result[prefix + node.name] = ast.dump(node, include_attributes=False)

    visit(ast.parse(source).body)
    return result


def within(root, relative):
    path = (root / relative).resolve()
    if not isinstance(relative, str) or Path(relative).is_absolute() or not path.is_relative_to(root):
        raise HelperContractBlocked("HELPER_PATH_INVALID")
    return path


def dependency_paths(root, targets):
    if not isinstance(targets, list) or not targets:
        raise HelperContractBlocked("HELPER_SCOPE_REQUIRED")
    pending, visited = list(targets), set()
    while pending:
        relative = Path(pending.pop()).as_posix()
        if relative in visited:
            continue
        path = within(root, relative)
        if not path.is_file() or path.suffix != ".py":
            raise HelperContractBlocked("HELPER_SCOPE_INVALID")
        visited.add(relative)
        tree = ast.parse(path.read_bytes())
        package = list(Path(relative).parts[:-1])
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name.split(".") for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = package[:len(package) - node.level + 1] if node.level else []
                base = prefix + (node.module.split(".") if node.module else [])
                modules = [base] + [base + alias.name.split(".") for alias in node.names]
            for module in modules:
                for size in range(1, len(module) + 1):
                    stem = Path(*module[:size])
                    for candidate in (stem.with_suffix(".py"), stem / "__init__.py"):
                        if within(root, candidate.as_posix()).is_file() and candidate.as_posix() not in visited:
                            pending.append(candidate.as_posix())
        for parent in [path.parent, *path.parent.parents]:
            if not parent.is_relative_to(root):
                break
            conftest = parent / "conftest.py"
            if conftest.is_file():
                rel = conftest.relative_to(root).as_posix()
                if rel not in visited:
                    pending.append(rel)
    return visited


def changed_helpers(root, targets=None):
    base = git(root, "rev-parse", "origin/main").decode().strip()
    tracked = git(root, "diff", "--name-only", "-z", base, "--").decode().split("\0")
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
    candidates = {relative for relative in tracked + untracked if relative.endswith(".py")}
    if not candidates:
        return base, {}
    if not targets:
        for relative in candidates:
            path = within(root, relative)
            if path.is_file() and definitions(path.read_bytes()):
                raise HelperContractBlocked("HELPER_SCOPE_REQUIRED")
        return base, {}
    scoped = dependency_paths(root, targets)
    changed = {}
    for relative in sorted(candidates & scoped):
        path = within(root, relative)
        if not path.is_file():
            continue
        current = path.read_bytes()
        previous = subprocess.run(["git", "-C", str(root), "show", f"{base}:{relative}"],
                                  capture_output=True, check=False)
        before = definitions(previous.stdout) if previous.returncode == 0 else {}
        for symbol, definition in definitions(current).items():
            if before.get(symbol) != definition:
                changed[(relative, symbol)] = hashlib.sha256(current).hexdigest()
    return base, changed


def validate_bindings(root, changed, contract):
    bindings = contract.get("bindings") if isinstance(contract, dict) else None
    if not isinstance(bindings, list):
        raise HelperContractBlocked("HELPER_CONTRACTS_REQUIRED")
    covered, supplied, nodes, stale = set(), set(), set(), []
    for binding in bindings:
        if not isinstance(binding, dict):
            raise HelperContractBlocked("HELPER_BINDING_INVALID")
        key = (binding.get("source"), binding.get("symbol"))
        expected = changed.get(key)
        if expected is None or binding.get("sha256") != expected or key in supplied:
            stale.append({
                "source": key[0],
                "symbol": key[1],
                "sha256": expected,
                "actual_sha256": binding.get("sha256"),
            })
            supplied.add(key)
            continue
        supplied.add(key)
        selected = binding.get("nodes")
        if not isinstance(selected, list) or not selected:
            raise HelperContractBlocked("HELPER_NODES_REQUIRED")
        for node in selected:
            if not isinstance(node, str) or not re.fullmatch(r"framework_tests/[A-Za-z0-9_./-]+\.py::(?:[A-Za-z0-9_]+::)?test_[A-Za-z0-9_]+", node):
                raise HelperContractBlocked("HELPER_NODE_INVALID")
            relative = node.split("::", 1)[0]
            framework = root / "framework_tests"
            if any(segment in {".", ".."} for segment in relative.split("/")):
                raise HelperContractBlocked("HELPER_NODE_INVALID")
            path = within(root, relative)
            if framework.resolve() != framework or not path.is_relative_to(framework):
                raise HelperContractBlocked("HELPER_NODE_INVALID")
            if not path.is_file():
                raise HelperContractBlocked("HELPER_NODE_MISSING")
            nodes.add(node)
        covered.add(key)
    missing = [
        {"source": source, "symbol": symbol, "sha256": changed[(source, symbol)]}
        for source, symbol in sorted(set(changed) - supplied)
    ]
    details = {"missing": missing, "stale": stale}
    if stale:
        raise HelperContractBlocked("HELPER_BINDING_STALE", bindings=details)
    if missing:
        raise HelperContractBlocked("HELPER_BINDINGS_INCOMPLETE", bindings=details)
    return sorted(nodes)


def verify_ledger(events, nodes, helpers):
    collected_events = [event for event in events if event.get("kind") == "collected"]
    collected = {event["test"] for event in collected_events}
    calls = [event for event in events if event.get("kind") == "report" and event.get("when") == "call"]
    reports = [event for event in events if event.get("kind") == "report"]
    finished = [event for event in events if event.get("kind") == "finished"]
    if collected != set(nodes) or {event["test"] for event in calls} != collected or len(finished) != 1:
        raise HelperContractBlocked("HELPER_EXECUTION_INCOMPLETE")
    identities = {event.get("test_id") for event in collected_events}
    if None in identities or len(identities) != len(collected_events):
        raise HelperContractBlocked("HELPER_EXECUTION_INCOMPLETE")
    observed = [(event.get("test_id"), event.get("when")) for event in reports]
    expected = {(identity, phase) for identity in identities for phase in ("setup", "call", "teardown")}
    if len(observed) != len(expected) or set(observed) != expected:
        raise HelperContractBlocked("HELPER_EXECUTION_INCOMPLETE")
    if any(event.get("outcome") != "passed" or event.get("expected_failure") for event in reports):
        raise HelperContractBlocked("HELPER_CONTRACT_FAILED")
    if any(event.get("exitstatus") != 0 for event in finished):
        raise HelperContractBlocked("HELPER_CONTRACT_FAILED")
    executed = {(event.get("source"), event.get("symbol")) for event in events if event.get("kind") == "helper_call"}
    if not set(helpers).issubset(executed):
        raise HelperContractBlocked("HELPER_NOT_EXERCISED")


def fingerprint(root, paths):
    return {relative: hashlib.sha256(within(root, relative).read_bytes()).hexdigest() for relative in paths}


def repository_python(root, python):
    allowed = {root / ".venv/bin/python", root / ".venv/Scripts/python.exe"}
    candidate = Path(os.path.abspath(python))
    if candidate not in allowed or not candidate.is_file():
        raise HelperContractBlocked("HELPER_VENV_REQUIRED")
    return candidate


def write_receipt(output, receipt):
    temporary = output / "helper-contracts.json.tmp"
    temporary.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(output / "helper-contracts.json")


def evaluate_preflight(root, python, evidence, output, targets):
    python = repository_python(root, python)
    base, changed = changed_helpers(root, targets)
    if not changed:
        return {"status": "NOT_REQUIRED", "base_sha": base, "changed_helpers": 0}
    nodes = validate_bindings(root, changed, evidence.get("helper_contracts"))
    paths = sorted(dependency_paths(root, targets) | {node.split("::", 1)[0] for node in nodes})
    before = fingerprint(root, paths)
    with tempfile.TemporaryDirectory(prefix="helper-contract-", dir=output) as temporary:
        ledger = Path(temporary) / "events.jsonl"
        env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_ADDOPTS": "", "PYTEST_PLUGINS": "",
               "PYTHONPATH": str(Path(__file__).parent) + os.pathsep + str(root),
               "SLIDER_CONTEXT_TEST_LEDGER": str(ledger), "BASE_URL": "http://127.0.0.1:9",
               "UI_BASE_URL": "http://127.0.0.1:9", "SLIDER_HELPER_OFFLINE": "1"}
        env["SLIDER_HELPER_TARGETS"] = json.dumps([
            {"path": str(within(root, source)), "source": source, "symbol": symbol}
            for source, symbol in changed])
        command = [str(python), "-m", "pytest", "-o", "addopts=", "-p", "slider_context_pytest",
                   "-p", "qa_helper_preflight", "--confcutdir", str(root / "framework_tests"), "-q", *nodes]
        try:
            result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=300, check=False)
        except subprocess.TimeoutExpired as exc:
            raise HelperContractBlocked("HELPER_CONTRACT_TIMEOUT") from exc
        try:
            events = [json.loads(line) for line in ledger.read_text().splitlines()]
        except (OSError, ValueError) as exc:
            raise HelperContractBlocked("HELPER_EXECUTION_INCOMPLETE") from exc
        observed = {"status": "OBSERVED", "returncode": result.returncode, "nodes": nodes,
                    "source_sha256": before, "events": events, "product_verdict": "NOT_EVALUATED"}
        write_receipt(output, observed)
        if result.returncode:
            raise HelperContractBlocked("HELPER_CONTRACT_FAILED")
        verify_ledger(events, nodes, changed)
    after = fingerprint(root, paths)
    if before != after or changed_helpers(root, targets) != (base, changed):
        raise HelperContractBlocked("HELPER_SOURCE_CHANGED_DURING_PREFLIGHT")
    receipt = {"status": "PASS", "base_sha": base, "source_sha256": before, "nodes": nodes,
               "helpers": [{"source": source, "symbol": symbol} for source, symbol in sorted(changed)],
               "network": "Python socket guard; не OS sandbox", "events": events, "returncode": 0,
               "target_paths": targets, "product_verdict": "NOT_EVALUATED"}
    return receipt


def run_preflight(root, python, evidence, output, targets=None):
    root, output = Path(root).resolve(), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    write_receipt(output, {"status": "STARTED", "product_verdict": "NOT_EVALUATED"})
    try:
        if targets is None:
            contract = evidence.get("helper_contracts", {})
            targets = contract.get("target_paths") if isinstance(contract, dict) else None
        receipt = evaluate_preflight(root, python, evidence, output, targets)
    except (HelperContractBlocked, OSError, SyntaxError, ValueError, KeyError, TypeError) as error:
        receipt = json.loads((output / "helper-contracts.json").read_text())
        receipt.update(status="BLOCKED", reason=str(error) if isinstance(error, HelperContractBlocked)
                       else "HELPER_PREFLIGHT_INVALID")
        if isinstance(error, HelperContractBlocked) and error.bindings is not None:
            receipt["bindings"] = error.bindings
        write_receipt(output, receipt)
        raise
    write_receipt(output, receipt)
    return receipt


def install_offline_guard():
    """Защитить и collection/conftest import, а не только выполнение тестов."""
    if os.environ.get("SLIDER_HELPER_OFFLINE") != "1":
        return

    def denied(*args, **kwargs):
        raise RuntimeError("HELPER_CONTRACT_NETWORK_FORBIDDEN")

    socket.socket.connect = denied
    socket.socket.connect_ex = denied
    socket.getaddrinfo = denied


_active_contract = False
_called_helpers = set()
_targets = {}


def helper_profile(frame, event, arg):
    if event != "call" or not _active_contract:
        return
    code = frame.f_code
    target = _targets.get((code.co_filename, code.co_qualname))
    if target is not None and target not in _called_helpers:
        from slider_context_pytest import write_event
        _called_helpers.add(target)
        write_event({"kind": "helper_call", "source": target[0], "symbol": target[1]})


def pytest_runtest_logstart(nodeid, location):
    global _active_contract
    _active_contract = True


def pytest_runtest_logfinish(nodeid, location):
    global _active_contract
    _active_contract = False


def install_helper_profile():
    if os.environ.get("SLIDER_HELPER_OFFLINE") != "1":
        return
    for target in json.loads(os.environ["SLIDER_HELPER_TARGETS"]):
        _targets[(target["path"], target["symbol"])] = (target["source"], target["symbol"])
    sys.setprofile(helper_profile)
    threading.setprofile(helper_profile)


install_offline_guard()
install_helper_profile()


def main():
    try:
        request = json.load(sys.stdin)
        result = run_preflight(request["worktree"], request["python"], request["evidence"], request["output"],
                               request.get("target_paths"))
    except (HelperContractBlocked, OSError, SyntaxError, ValueError, KeyError, TypeError) as error:
        reason = str(error) if isinstance(error, HelperContractBlocked) else "HELPER_PREFLIGHT_INVALID"
        payload = {"status": "BLOCKED", "reason": reason}
        if isinstance(error, HelperContractBlocked) and error.bindings is not None:
            payload["bindings"] = error.bindings
        print(json.dumps(payload), file=sys.stderr)
        return 2
    print(json.dumps({"status": result["status"], "changed_helpers": len(result.get("helpers", []))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
