import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("mode", ["valid", "missing", "decision", "legacy"])
def test_automation_gate_checks_linked_test_or_explicit_decision(tmp_path, mode):
    docs = tmp_path / "docs-root"
    cases = docs / "docs/test-cases"
    cases.mkdir(parents=True)
    autotests = tmp_path / "autotests"
    tests = autotests / "tests"
    tests.mkdir(parents=True)
    (tests / "test_save.py").write_text("def test_save():\n    pass\n")
    body = (
        "automation_decision: user\n"
        "automation_decision_owner: пользователь\n"
        "automation_decision_source: согласование\n"
        "automation_decision_trigger: появление публичного интерфейса\n"
        if mode == "decision"
        else f"tests/test_save.py::test_{'missing' if mode == 'missing' else 'save'}\n"
    )
    (cases / "save.md").write_text(
        ("# TC-SAVE-001\n" if mode == "legacy" else
         "---\nautomation_contract: enforced\n---\n# TC-SAVE-001\n") + body,
        encoding="utf-8",
    )
    if mode == "legacy":
        # Gate требует хотя бы одного enforced-кейса во всём qa-docs-dir.
        # Добавляем отдельный файл с контрактом, чтобы legacy-док без
        # контракта оставался непроверенным (как и задумано тестом), а gate
        # проходил проверку наличия хотя бы одного enforced-кейса.
        (cases / "enforced.md").write_text(
            "---\nautomation_contract: enforced\n---\n"
            "# TC-ENFORCED-001\n"
            "tests/test_save.py::test_save\n",
            encoding="utf-8",
        )
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "check-test-automation-contract.py"),
            "--qa-docs-dir", str(docs),
            "--autotests-root", str(autotests),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == (1 if mode == "missing" else 0)
    if mode == "missing":
        assert "нет функции test_missing" in result.stderr
    else:
        assert "TEST AUTOMATION CONTRACT PASS" in result.stdout
