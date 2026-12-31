import json
import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTIVE_TEXT_ROOTS = (
    REPO_ROOT / "agents",
    REPO_ROOT / "configs",
    REPO_ROOT / "scripts",
    REPO_ROOT / "docs/slider-ai/slider-autotests",
)
FUTURE_ABSOLUTE_CHILD = "/Volumes/SliderCS/slider/slider-autotests/"
REPRESENTATIVE_REFERENCES = (
    "README.md",
    "pyproject.toml",
    "impact_mapping.json",
    "scripts/build_impact_mapping.py",
    "scripts/test_inventory.py",
    "framework_tests/test_build_impact_mapping.py",
    "framework_tests/test_test_inventory.py",
    "docs/dev_guide/tech_stack.md",
    "docs/dev_guide/database_verification.md",
    "docs/dev_guide/writing_tests.md",
    "docs/dev_guide/troubleshooting.md",
    "docs/dev_guide/allure_reporting.md",
    "docs/ui/UI_Automation_Plan.md",
    ".venv/bin/python",
)


def test_agent_layer_gate_keeps_cross_repo_checks_explicit():
    gate = (REPO_ROOT / "scripts/check-agent-layer.sh").read_text(encoding="utf-8")

    assert "MODE=smoke" in gate
    assert "--cross-repo" in gate
    assert 'if [ "$MODE" = "smoke" ]' in gate
    assert "AGENT LAYER SMOKE: PASS" in gate
    assert "PRODUCT TESTS: run task-relevant pytest scenarios" in gate
    assert "scripts/check-slider-autotests.sh" in gate
    assert "resolve-slider-autotests-path.sh" in gate
    assert 'PYTHON_BIN="$("$SCRIPT_DIR/resolve-venv-python.sh" "$REPO_ROOT")"' in gate
    assert 'PYTHON_BIN="$PWD/.venv/bin/python"' not in gate
    assert "scripts/tests/test_repository_venv_resolver.py" in gate
    assert "SLIDER_AUTOTESTS_ROOT=" in gate
    assert "/home/qa/slider/api-tests" not in gate
    assert (
        'SLIDER_QA_DOCS_DIR=${SLIDER_QA_DOCS_DIR:-/Volumes/SliderCS/slider/slider-qa-docs}'
        not in gate
    )
    assert "resolve-qa-docs-path.sh" in gate
    assert 'node "$SLIDER_QA_DOCS_DIR/scripts/check-qa-docs.js"' in gate
    assert '--root "$SLIDER_QA_DOCS_DIR"' in gate
    assert '--slider-autotests-path "$SLIDER_AUTOTESTS_ROOT"' in gate
    assert '--api-tests-path "$SLIDER_AUTOTESTS_ROOT"' not in gate
    assert "QA_KNOWLEDGE_MIGRATION_MANIFEST" in gate
    assert "REQUIRE_QA_KNOWLEDGE_MIGRATION" in gate
    assert "обязательный manifest не передан" in gate
    assert "--migration-manifest" in gate
    assert '--docs-root "$SLIDER_QA_DOCS_DIR"' in gate
    assert "KNOWLEDGE MIGRATION CHECK: PASS" in gate
    assert "python3 -m pytest" not in gate


def test_qa_docs_resolver_preserves_explicit_path_with_spaces(tmp_path):
    expected = str(tmp_path / "командные документы")
    result = subprocess.run(
        [str(REPO_ROOT / "scripts/resolve-qa-docs-path.sh")],
        env={**os.environ, "SLIDER_QA_DOCS_DIR": expected},
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == expected
    assert result.stderr == ""


def test_slider_autotests_gate_contract_is_enforced():
    gate_path = REPO_ROOT / "scripts/check-slider-autotests.sh"

    assert gate_path.exists()
    gate = gate_path.read_text(encoding="utf-8")
    assert "scripts/build_impact_mapping.py --check" in gate
    assert "scripts/test_inventory.py --check-docs" in gate
    assert "--codexcli-root" not in gate
    assert "framework_tests/test_build_impact_mapping.py" in gate
    assert "framework_tests/ tests/ --collect-only" in gate
    assert "resolve-slider-autotests-path.sh" in gate
    assert (
        'PYTHON_BIN="$("$SCRIPT_DIR/resolve-venv-python.sh" '
        '"$SLIDER_AUTOTESTS_ROOT")"'
    ) in gate
    assert 'PYTHON_BIN="$SLIDER_AUTOTESTS_ROOT/.venv/bin/python"' not in gate
    assert "PYTHON_BIN=${PYTHON_BIN:-python3}" not in gate


def test_qa_harness_uses_central_slider_autotests_resolver() -> None:
    manifest = (
        REPO_ROOT / "docs/slider-ai/slider-autotests/qa-harness.yaml"
    ).read_text(encoding="utf-8")
    config = (REPO_ROOT / "scripts/qa_harness/config.py").read_text(
        encoding="utf-8"
    )

    assert "path_resolver: scripts/resolve-slider-autotests-path.sh" in manifest
    assert "projects_data[\"slider_autotests\"][\"path\"]" not in config
    assert "path_resolver" in config


def _git_init(path: Path) -> None:
    path.mkdir()
    subprocess.run(
        ["git", "init", "-q", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )


def _script_command(script: Path) -> list[str]:
    # Windows не исполняет shebang-скрипты напрямую — только через POSIX-слой.
    if os.name == "nt":
        return ["bash", str(script)]
    return [str(script)]


def test_accepted_qa_docs_gate_resolves_both_repository_roots(tmp_path: Path) -> None:
    autotests = tmp_path / "slider-autotests"
    qa_docs = tmp_path / "slider-qa-docs"
    capture = tmp_path / "qa-docs-args.json"
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(autotests)], check=True)
    git = ["git", "-C", str(autotests)]
    (autotests / "tests/ui").mkdir(parents=True)
    (autotests / "tests/ui/test_demo.py").write_text(
        "def test_demo(page):\n    pass\n",
        encoding="utf-8",
    )
    subprocess.run([*git, "add", "tests"], check=True)
    subprocess.run([*git, "-c", "user.name=QA", "-c", "user.email=qa@example.com",
                    "commit", "-qm", "fixture"], check=True)
    subprocess.run([*git, "push", "-qu", "origin", "main"], check=True)
    (qa_docs / "docs/test-cases").mkdir(parents=True)
    (qa_docs / "docs/test-cases/case.md").write_text(
        "---\nautomation_contract: enforced\n---\n"
        "## TC-EDITOR-DEMO-001: пример\n\n"
        "Automation: `tests/ui/test_demo.py::test_demo[chromium]`\n",
        encoding="utf-8",
    )
    (qa_docs / "scripts").mkdir()
    (qa_docs / "scripts/check-qa-docs.js").write_text(
        "require('fs').writeFileSync("
        "process.env.QA_DOCS_ARGS_CAPTURE,"
        "JSON.stringify(process.argv.slice(2)));",
        encoding="utf-8",
    )

    def check_docs():
        return subprocess.run(
            _script_command(REPO_ROOT / "scripts/check-accepted-qa-docs.sh"),
            capture_output=True, text=True,
            env={
                **os.environ,
                "SLIDER_AUTOTESTS_CANONICAL_PATH": str(autotests),
                "SLIDER_QA_DOCS_DIR": str(qa_docs),
                "QA_DOCS_ARGS_CAPTURE": str(capture),
            },
        )

    subprocess.run([*git, "switch", "-qc", "codex/qa-42"], check=True)
    assert check_docs().returncode == 2
    assert not capture.exists()
    subprocess.run([*git, "switch", "-q", "main"], check=True)
    result = check_docs()
    assert result.returncode == 0, result.stderr
    assert json.loads(capture.read_text(encoding="utf-8")) == [
        "--root",
        str(qa_docs),
        "--slider-autotests-path",
        str(autotests),
    ]
    assert "QA DOCS ACCEPTANCE GATE: PASS" in result.stdout


def _run_resolver(
    canonical: Path,
    *extra_args: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            *_script_command(REPO_ROOT / "scripts/resolve-slider-autotests-path.sh"),
            "--canonical",
            str(canonical),
            *extra_args,
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "LC_ALL": "C"},
    )


def _active_text_files():
    yield REPO_ROOT / "AGENTS.md"
    yield REPO_ROOT / "README.md"
    for root in ACTIVE_TEXT_ROOTS:
        for path in root.rglob("*"):
            if path.is_file() and path.suffix in {
                ".js",
                ".json",
                ".md",
                ".mjs",
                ".py",
                ".sh",
                ".yaml",
                ".yml",
            }:
                yield path


def test_active_contracts_do_not_hardcode_future_absolute_child_paths() -> None:
    allowed = {
        REPO_ROOT / "scripts/resolve-slider-autotests-path.sh",
        REPO_ROOT / "scripts/tests/test_unified_slider_autotests_gate.py",
        REPO_ROOT / "docs/slider-ai/slider-autotests/compatibility-path.md",
    }
    offenders = []

    for path in _active_text_files():
        if path in allowed:
            continue
        if FUTURE_ABSOLUTE_CHILD in path.read_text(encoding="utf-8"):
            offenders.append(str(path.relative_to(REPO_ROOT)))

    assert offenders == []


def test_executable_shell_docs_resolve_slider_autotests_root() -> None:
    command_markers = (
        'cd "$SLIDER_AUTOTESTS_ROOT"',
        'git -C "$SLIDER_AUTOTESTS_ROOT"',
        '"$SLIDER_AUTOTESTS_ROOT/.venv/',
        '--history-dir "$SLIDER_AUTOTESTS_ROOT/',
        'projectPath="$SLIDER_AUTOTESTS_ROOT"',
    )
    unquoted_markers = (
        "cd $SLIDER_AUTOTESTS_ROOT",
        "git -C $SLIDER_AUTOTESTS_ROOT",
        "--history-dir $SLIDER_AUTOTESTS_ROOT",
    )
    offenders = []
    unquoted = []

    for root in (
        REPO_ROOT / "agents",
        REPO_ROOT / "docs/slider-ai/slider-autotests",
    ):
        for path in root.rglob("*.md"):
            text = path.read_text(encoding="utf-8")
            if any(marker in text for marker in command_markers):
                if "resolve-slider-autotests-path.sh" not in text:
                    offenders.append(str(path.relative_to(REPO_ROOT)))
            if any(marker in text for marker in unquoted_markers):
                unquoted.append(str(path.relative_to(REPO_ROOT)))

    assert offenders == []
    assert unquoted == []


def test_representative_references_exist_under_resolved_current_root() -> None:
    result = subprocess.run(
        _script_command(REPO_ROOT / "scripts/resolve-slider-autotests-path.sh"),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "LC_ALL": "C"},
    )

    assert result.returncode == 0
    resolved_root = Path(result.stdout.strip())
    broken = [
        relative_path
        for relative_path in REPRESENTATIVE_REFERENCES
        if not (resolved_root / relative_path).exists()
    ]
    if os.name == "nt" and ".venv/bin/python" in broken:
        # На Windows venv живёт в Scripts; смещаем representative-ссылку.
        broken.remove(".venv/bin/python")
        if not (resolved_root / ".venv/Scripts/python.exe").exists():
            broken.append(".venv/Scripts/python.exe")
    assert broken == []


def test_slider_autotests_resolver_prefers_canonical_path(tmp_path: Path) -> None:
    canonical = tmp_path / "slider-autotests"
    _git_init(canonical)

    result = _run_resolver(canonical)

    assert result.returncode == 0
    assert result.stdout.strip() == str(canonical)
    assert result.stderr == ""


def test_slider_autotests_resolver_accepts_environment_canonical_path(
    tmp_path: Path,
) -> None:
    canonical = tmp_path / "slider-autotests"
    _git_init(canonical)

    result = subprocess.run(
        _script_command(REPO_ROOT / "scripts/resolve-slider-autotests-path.sh"),
        check=False,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "LC_ALL": "C",
            "SLIDER_AUTOTESTS_CANONICAL_PATH": str(canonical),
        },
    )

    assert result.returncode == 0
    assert result.stdout.strip() == str(canonical)
    assert result.stderr == ""


def test_slider_autotests_resolver_blocks_missing_canonical_path(
    tmp_path: Path,
) -> None:
    result = _run_resolver(tmp_path / "slider-autotests")

    assert result.returncode != 0
    assert "SLIDER AUTOTESTS PATH BLOCKED" in result.stderr
    assert result.stdout == ""


def test_slider_autotests_resolver_rejects_removed_deprecated_option(
    tmp_path: Path,
) -> None:
    canonical = tmp_path / "slider-autotests"
    _git_init(canonical)

    result = _run_resolver(canonical, "--deprecated", str(tmp_path / "legacy"))

    assert result.returncode == 2
    assert "--deprecated" in result.stderr
    assert result.stdout == ""


def test_slider_autotests_contract_has_no_physical_fallback() -> None:
    resolver = (REPO_ROOT / "scripts/resolve-slider-autotests-path.sh").read_text(
        encoding="utf-8"
    )
    contract = (
        REPO_ROOT / "docs/slider-ai/slider-autotests/compatibility-path.md"
    ).read_text(encoding="utf-8")

    assert "DEPRECATED_PATH" not in resolver
    assert "remove_after=physical-cutover-complete" not in resolver
    assert "/home/qa/slider/api-tests" not in resolver
    assert "physical_cutover: complete" in contract
    assert "deprecated fallback" not in contract
