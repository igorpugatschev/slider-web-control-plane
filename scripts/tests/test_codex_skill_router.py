import json
import os
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
ROUTER = REPO_ROOT / "scripts" / "codex-skill-router.js"
CONFIG = REPO_ROOT / "configs" / "codex-skill-router.directions.json"


def run_router(event, tmp_path, extra_args=None, env=None):
    args = [
        "node",
        str(ROUTER),
        "--config",
        str(CONFIG),
        "--state-dir",
        str(tmp_path / "state"),
    ]
    if extra_args:
        args.extend(extra_args)
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        args,
        input=json.dumps(event, ensure_ascii=False),
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        env=merged_env,
        check=False,
    )


def parse_stdout(stdout):
    assert stdout.strip(), "router produced no stdout"
    return json.loads(stdout)


def additional_context(payload):
    return payload["hookSpecificOutput"]["additionalContext"]


def user_prompt_event(prompt, cwd=None, session_id="s1"):
    return {
        "session_id": session_id,
        "turn_id": "t1",
        "cwd": str(cwd or REPO_ROOT),
        "hook_event_name": "UserPromptSubmit",
        "permission_mode": "default",
        "prompt": prompt,
        "model": "gpt-5",
    }


def post_tool_event(
    tool_response,
    tool_name="Bash",
    cwd=None,
    session_id="s1",
    tool_input=None,
):
    return {
        "session_id": session_id,
        "turn_id": "t1",
        "cwd": str(cwd or REPO_ROOT),
        "hook_event_name": "PostToolUse",
        "permission_mode": "default",
        "tool_name": tool_name,
        "tool_use_id": "call-1",
        "tool_input": tool_input or {"command": "rg -n playwright tests"},
        "tool_response": tool_response,
        "model": "gpt-5",
    }


def make_project(tmp_path, name, files):
    project = tmp_path / name
    project.mkdir()
    for relative_path, content in files.items():
        target = project / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return project


def run_self_test(tmp_path):
    return subprocess.run(
        [
            "node",
            str(ROUTER),
            "--config",
            str(CONFIG),
            "--state-dir",
            str(tmp_path / "state"),
            "--self-test",
        ],
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=False,
    )


def test_user_prompt_routes_slider_context_gate(tmp_path):
    result = run_router(
        user_prompt_event("Проведи targeted QA по Slider AI и slider-autotests"),
        tmp_path,
        extra_args=["--force"],
        env={"CODEX_SKILL_ROUTER_PROFILE": "qa"},
    )

    assert result.returncode == 0, result.stderr
    payload = parse_stdout(result.stdout)
    context = additional_context(payload)
    assert payload["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "context-engineering" in context
    assert "slider-qa-loop" in context
    assert "slider-api-testing" not in context
    assert "graphify-first" in context
    assert "Graphify" in context


def test_short_qa_entry_prompt_carries_always_skills(tmp_path):
    prompt = "Используй $slider-qa-loop.\nmode: context-review\ntasks: [29000]\ndeploy_target: local"
    result = run_router(user_prompt_event(prompt), tmp_path, extra_args=["--force"])

    assert result.returncode == 0, result.stderr
    context = additional_context(parse_stdout(result.stdout))
    assert "slider-qa-loop" in context
    assert "graphify-first" in context
    assert "context-engineering" in context


def test_user_prompt_routes_from_project_files_without_prompt_keywords(tmp_path):
    project = make_project(
        tmp_path,
        "slider-autotests-like",
        {
            "pytest.ini": "[pytest]\naddopts = -ra\n",
            "conftest.py": "# pytest fixtures\n",
            "impact_mapping.json": "{}\n",
        },
    )

    result = run_router(
        user_prompt_event("Проверь текущий проект и предложи следующий шаг", cwd=project),
        tmp_path,
        extra_args=["--force"],
    )

    assert result.returncode == 0, result.stderr
    payload = parse_stdout(result.stdout)
    context = additional_context(payload)
    assert payload["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "Slider Autotests / API automation" in context
    assert "qa-task-completion-validator" in context
    assert "slider-api-testing" not in context
    assert "context-engineering" in context


def test_post_tool_routes_ui_testing_from_tool_output(tmp_path):
    result = run_router(
        post_tool_event(
            {
                "text": "tests/e2e/test_editor.py uses pytest-playwright and page.locator"
            }
        ),
        tmp_path,
        extra_args=["--force"],
    )

    assert result.returncode == 0, result.stderr
    payload = parse_stdout(result.stdout)
    context = additional_context(payload)
    assert payload["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "slider-ui-testing" in context
    assert "qa-frontend-scan" not in context


def test_post_tool_use_does_not_scan_project_files(tmp_path):
    project = make_project(
        tmp_path,
        "slider-autotests-like",
        {
            "pytest.ini": "[pytest]\n",
            "impact_mapping.json": "{}\n",
        },
    )

    result = run_router(
        post_tool_event(
            {"text": "hello world"},
            cwd=project,
            tool_input={"command": "pwd"},
        ),
        tmp_path,
        extra_args=["--force"],
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_empty_project_signal_stays_silent(tmp_path):
    project = make_project(tmp_path, "empty-project", {})
    result = run_router(
        user_prompt_event("Сделай краткую формулировку письма", cwd=project),
        tmp_path,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_local_dirty_file_signal_is_used(tmp_path):
    project = make_project(tmp_path, "dirty-project", {"hooks.txt": "notes\n"})
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    event = user_prompt_event("Сделай краткую формулировку письма", cwd=project)

    result = run_router(event, tmp_path, extra_args=["--force"])

    assert result.returncode == 0
    assert "slider-web-control-plane agent/control plane" in additional_context(parse_stdout(result.stdout))

    disabled = run_router(
        event,
        tmp_path,
        extra_args=["--force"],
        env={"CODEX_SKILL_ROUTER_LOCAL_SIGNALS": "off"},
    )

    assert disabled.returncode == 0
    assert disabled.stdout == ""


def test_qa_profile_is_default_with_explicit_optout(tmp_path):
    event = user_prompt_event(
        "Проведи targeted QA по Slider AI slider-autotests pytest playwright"
    )
    implicit = run_router(event, tmp_path, extra_args=["--force"])
    optout = run_router(
        event,
        tmp_path,
        extra_args=["--force"],
        env={"CODEX_SKILL_ROUTER_PROFILE": "default"},
    )
    qa = run_router(
        event,
        tmp_path,
        extra_args=["--force"],
        env={"CODEX_SKILL_ROUTER_PROFILE": "qa"},
    )

    assert implicit.returncode == 0, implicit.stderr
    assert optout.returncode == 0, optout.stderr
    assert qa.returncode == 0, qa.stderr
    implicit_context = additional_context(parse_stdout(implicit.stdout))
    optout_context = additional_context(parse_stdout(optout.stdout))
    qa_context = additional_context(parse_stdout(qa.stdout))
    count_implicit = sum(1 for line in implicit_context.splitlines() if line.startswith("- "))
    count_optout = sum(1 for line in optout_context.splitlines() if line.startswith("- "))
    count_qa = sum(1 for line in qa_context.splitlines() if line.startswith("- "))
    assert count_implicit <= 3
    assert count_qa <= 3
    assert count_optout > 3
    assert "context-engineering" in implicit_context
    assert "context-engineering" in qa_context


def test_generic_repo_files_do_not_trigger_project_signal(tmp_path):
    project = make_project(
        tmp_path,
        "generic-notes",
        {
            "README.md": "# Notes\n",
            "AGENTS.md": "# Local instructions\n",
        },
    )

    result = run_router(
        user_prompt_event("Сделай краткую формулировку письма", cwd=project),
        tmp_path,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_nested_worktrees_are_ignored_for_project_signal(tmp_path):
    project = make_project(
        tmp_path,
        "control-plane",
        {
            ".worktrees/slider-qa-docs/README.md": "# QA docs\n",
        },
    )

    result = run_router(
        user_prompt_event("Сделай краткую формулировку письма", cwd=project),
        tmp_path,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_deduplicates_same_signature_per_session(tmp_path):
    event = user_prompt_event("Проверь slider-autotests pytest HTTPX Pydantic")
    first = run_router(event, tmp_path)
    second = run_router(event, tmp_path)

    assert first.returncode == 0, first.stderr
    assert first.stdout.strip()
    assert second.returncode == 0, second.stderr
    assert second.stdout == ""


def test_force_ignores_dedupe(tmp_path):
    event = user_prompt_event("Проверь slider-autotests pytest HTTPX Pydantic")
    first = run_router(event, tmp_path)
    second = run_router(event, tmp_path, extra_args=["--force"])

    assert first.returncode == 0, first.stderr
    assert first.stdout.strip()
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip()


def test_deduplication_remembers_interleaved_signals(tmp_path):
    first_event = user_prompt_event("mode: context-review", cwd=tmp_path)
    other_event = user_prompt_event("рефактор", cwd=tmp_path)
    assert run_router(first_event, tmp_path).stdout.strip()
    assert run_router(other_event, tmp_path).stdout.strip()
    assert run_router(first_event, tmp_path).stdout == ""


def test_environment_off_disables_router(tmp_path):
    result = run_router(
        user_prompt_event("Проверь slider-autotests pytest HTTPX Pydantic"),
        tmp_path,
        env={"CODEX_SKILL_ROUTER": "off"},
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_missing_config_is_diagnostic_not_silent_success(tmp_path):
    result = run_router(user_prompt_event("docx"), tmp_path,
                        extra_args=["--config", str(tmp_path / "missing.json")])
    assert result.returncode != 0
    assert result.stdout == ""
    assert "CONFIG_UNAVAILABLE" in result.stderr


def test_router_self_test_covers_core_contract(tmp_path):
    result = run_self_test(tmp_path)

    assert result.returncode == 0, result.stderr
    assert "OK: codex skill router self-test passed" in result.stdout


def test_malformed_json_fails_closed_without_noise(tmp_path):
    result = subprocess.run(
        [
            "node",
            str(ROUTER),
            "--config",
            str(CONFIG),
            "--state-dir",
            str(tmp_path / "state"),
        ],
        input="{not-json",
        text=True,
        capture_output=True,
        cwd=REPO_ROOT,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
