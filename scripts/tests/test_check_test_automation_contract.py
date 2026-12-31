import subprocess
import sys
from pathlib import Path

SCRIPT = Path("scripts/check-test-automation-contract.py")


def _run(qa_docs: Path, autotests: Path):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--qa-docs-dir",
            str(qa_docs),
            "--autotests-root",
            str(autotests),
        ],
        capture_output=True,
        text=True,
    )


def test_enforced_case_with_existing_node_passes(tmp_path):
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text(
        "---\nautomation_contract: enforced\n---\n"
        "## TC-EDITOR-DEMO-001: пример\n"
        "Automation: "
        "`tests/ui/test_demo.py::test_demo[chromium]`\n",
        encoding="utf-8",
    )
    tests = tmp_path / "autotests" / "tests" / "ui"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def test_demo(page):\n    pass\n", encoding="utf-8")

    result = _run(tmp_path, tmp_path / "autotests")
    assert result.returncode == 0, result.stderr
    assert "TEST AUTOMATION CONTRACT PASS" in result.stdout


def test_enforced_case_without_node_or_decision_fails(tmp_path):
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text(
        "---\nautomation_contract: enforced\n---\n"
        "## TC-EDITOR-DEMO-002: пример\n"
        "Manual gap без решения пользователя.\n",
        encoding="utf-8",
    )
    tests = tmp_path / "autotests"
    tests.mkdir()

    result = _run(tmp_path, tests)
    assert result.returncode == 1
    assert "TC-EDITOR-DEMO-002" in result.stderr
    assert "pytest node" in result.stderr


def test_enforced_case_with_user_decision_passes(tmp_path):
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text(
        "---\nautomation_contract: enforced\n---\n"
        "## TC-EDITOR-DEMO-003: пример\n"
        "automation_decision: user\n"
        "automation_decision_owner: qa-lead\n"
        "automation_decision_source: bitrix 12345\n"
        "automation_decision_trigger: появится публичный seam\n",
        encoding="utf-8",
    )
    tests = tmp_path / "autotests"
    tests.mkdir()

    result = _run(tmp_path, tests)
    assert result.returncode == 0, result.stderr


def test_no_enforced_files_fails(tmp_path):
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text("# архив\n## TC-EDITOR-DEMO-004: пример\n", encoding="utf-8")
    tests = tmp_path / "autotests"
    tests.mkdir()

    result = _run(tmp_path, tests)
    assert result.returncode == 1


def test_enforced_case_with_yaml_fence_header_passes(tmp_path):
    """Шапка `# Заголовок` + yaml-fence из check-qa-docs.js тоже попадает под гейт."""
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text(
        "# Демо-кейс\n\n"
        "```yaml\n"
        "automation_contract: enforced\n"
        "freshness_status: accepted\n"
        "source: bitrix 29062\n"
        "```\n\n"
        "## TC-EDITOR-DEMO-005: пример\n"
        "Automation: "
        "`tests/ui/test_demo.py::test_demo[chromium]`\n",
        encoding="utf-8",
    )
    tests = tmp_path / "autotests" / "tests" / "ui"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def test_demo(page):\n    pass\n", encoding="utf-8")

    result = _run(tmp_path, tmp_path / "autotests")
    assert result.returncode == 0, result.stderr
    assert "TEST AUTOMATION CONTRACT PASS" in result.stdout


def test_unmarked_case_cannot_hide_behind_an_enforced_case(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text("---\nautomation_contract: enforced\n---\n# TC-DEMO-001\ntests/test_demo.py::test_demo\n")
    (cases / "b.md").write_text("# TC-DEMO-002\nНет автоматизации\n")
    tests = tmp_path / "autotests/tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def test_demo():\n    assert True\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 1
    assert "TC-DEMO-002" in result.stderr


def test_nested_function_is_not_a_collectable_pytest_node(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text("# TC-DEMO-001\ntests/test_demo.py::test_demo\n")
    tests = tmp_path / "autotests/tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def helper():\n    def test_demo():\n        pass\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 1
    assert "нет функции" in result.stderr


def test_class_async_node_is_valid(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text("# TC-DEMO-001\ntests/test_demo.py::TestDemo::test_demo\n")
    tests = tmp_path / "autotests/tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("class TestDemo:\n    async def test_demo(self):\n        assert True\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 0, result.stderr


def test_table_rows_do_not_borrow_neighbour_automation(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text(
        "| TC-DEMO-001 | tests/test_demo.py::test_demo |\n"
        "| TC-DEMO-002 | Нет автоматизации |\n"
        "См. TC-OTHER-003 в другом документе.\n")
    tests = tmp_path / "autotests/tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def test_demo():\n    assert True\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 1
    assert "TC-DEMO-002" in result.stderr
    assert "TC-DEMO-001" not in result.stderr
    assert "TC-OTHER-003" not in result.stderr


def test_framework_path_is_not_mistaken_for_product_tests(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text("# TC-DB-002\nframework_tests/test_guard.py::test_guard\n")
    tests = tmp_path / "autotests/framework_tests"
    tests.mkdir(parents=True)
    (tests / "test_guard.py").write_text("def test_guard():\n    assert True\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 0, result.stderr


def test_group_heading_does_not_lend_later_row_node_to_first_case(tmp_path):
    cases = tmp_path / "docs/test-cases"
    cases.mkdir(parents=True)
    (cases / "a.md").write_text(
        "### TC-DEMO-01..02\n"
        "| TC-DEMO-01 | Только ручной сценарий |\n"
        "| TC-DEMO-02 | tests/test_demo.py::test_demo |\n")
    tests = tmp_path / "autotests/tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text("def test_demo():\n    assert True\n")
    result = _run(tmp_path, tests.parent)
    assert result.returncode == 1
    assert "TC-DEMO-01" in result.stderr
    assert "TC-DEMO-02" not in result.stderr


def test_table_row_case_with_br_separated_decision_passes(tmp_path):
    cases = tmp_path / "docs" / "test-cases"
    cases.mkdir(parents=True)
    (cases / "case.md").write_text(
        "---\nautomation_contract: enforced\n---\n"
        "| Кейс | Сценарий |\n| --- | --- |\n"
        "| TC-EDITOR-DEMO-004 | manual gap: "
        "<br>automation_decision: user"
        "<br>automation_decision_owner: qa-lead"
        "<br>automation_decision_source: bitrix 12345"
        "<br>automation_decision_trigger: появится публичный seam |\n",
        encoding="utf-8",
    )
    tests = tmp_path / "autotests"
    tests.mkdir()

    result = _run(tmp_path, tests)
    assert result.returncode == 0, result.stderr
    assert "TEST AUTOMATION CONTRACT PASS" in result.stdout
