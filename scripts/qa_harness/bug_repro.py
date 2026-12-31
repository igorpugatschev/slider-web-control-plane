from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from .slider_autotests_index import SliderAutotestsIndex


ProbeKind = Literal["api", "ui", "unit-assisted"]
PROPOSAL_STATUS = "PROPOSED_FOR_REPRODUCTION"
RUNTIME_PROBE_MODULE = "scripts.runtime_probe_runner"


@dataclass(frozen=True)
class BugReport:
    ticket: str
    title: str
    endpoint: str
    method: str
    expected: str
    actual: str
    raw_text: str


@dataclass(frozen=True)
class ReproductionPlan:
    report: BugReport
    domain: str
    requirement_id: str
    component: str
    behavior: str
    probe_kind: ProbeKind
    run_id: str
    probe_relpath: str
    probe_path: Path
    probe_command: tuple[str, ...]
    proposed_permanent_test_relpath: str
    proposed_permanent_test_node: str
    related_tests: tuple[str, ...]
    expected_signal: str
    status: Literal["PROPOSED_FOR_REPRODUCTION"]


def _extract_line_value(text: str, label: str) -> str:
    match = re.search(
        rf"^{label}:\s*(.+)$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    return match.group(1).strip() if match else ""


def parse_bug_report(path: Path) -> BugReport:
    text = path.read_text(encoding="utf-8")
    title_match = re.search(r"^#\s+(.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem
    ticket_match = re.search(r"\b([A-Z]+-\d+)\b", title) or re.search(
        r"\b([A-Z]+-\d+)\b",
        path.stem,
    )
    ticket = ticket_match.group(1) if ticket_match else path.stem

    endpoint_line = _extract_line_value(text, "Endpoint")
    method = ""
    endpoint = endpoint_line
    endpoint_match = re.match(r"([A-Z]+)\s+(.+)", endpoint_line)
    if endpoint_match:
        method = endpoint_match.group(1)
        endpoint = endpoint_match.group(2).strip()

    return BugReport(
        ticket=ticket,
        title=title,
        endpoint=endpoint,
        method=method,
        expected=_extract_line_value(text, "Expected"),
        actual=_extract_line_value(text, "Actual"),
        raw_text=text,
    )


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Identity не может быть пустым")
    return slug


def _path_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-_")
    if not slug or slug in {".", ".."}:
        raise ValueError("Run identity не может быть пустым")
    return slug


def _validate_requirement_id(requirement_id: str) -> None:
    normalized = requirement_id.strip().upper()
    if (
        not normalized
        or normalized.isdigit()
        or "TASK" in normalized
        or re.match(r"^(?:REQ|MAN)[-_]\d+(?:[-_]|$)", normalized)
    ):
        raise ValueError("Permanent requirement_id должен быть task-neutral")


def _validate_permanent_identity(
    *,
    ticket: str,
    component: str,
    behavior: str,
    test_relpath: str,
    test_node: str,
) -> None:
    identity = "\n".join((component, behavior, test_relpath, test_node)).lower()
    forbidden = (
        re.search(r"\btask[-_]?\d+\b", identity)
        or re.search(r"\b(?:mr|merge[-_]?request)[-_]?\d+\b", identity)
        or (ticket and ticket.lower() in identity)
    )
    if forbidden:
        raise ValueError("Permanent test identity должна быть task-neutral")
    if not test_relpath.startswith("tests/") or ".." in Path(test_relpath).parts:
        raise ValueError("Permanent test path должен находиться внутри tests/")


def derive_task_neutral_test_path(
    component: str,
    behavior: str,
    probe_kind: ProbeKind,
) -> str:
    prefix = "tests/ui" if probe_kind == "ui" else "tests"
    return f"{prefix}/test_{_slug(component)}_{_slug(behavior)}.py"


def build_reproduction_plan(
    *,
    bug_file: Path,
    domain: str,
    requirement_id: str,
    component: str,
    behavior: str,
    probe_kind: ProbeKind,
    run_id: str,
    slider_autotests_path: Path,
    reports_root: Path,
    impact_mapping_path: Path,
    ticket: str | None = None,
) -> ReproductionPlan:
    if probe_kind not in {"api", "ui", "unit-assisted"}:
        raise ValueError("probe_kind должен быть api, ui или unit-assisted")
    _validate_requirement_id(requirement_id)

    report = parse_bug_report(bug_file)
    if ticket:
        report = BugReport(
            ticket=ticket,
            title=report.title,
            endpoint=report.endpoint,
            method=report.method,
            expected=report.expected,
            actual=report.actual,
            raw_text=report.raw_text,
        )

    component_slug = _slug(component)
    behavior_slug = _slug(behavior)
    run_slug = _path_slug(run_id)
    target_relpath = derive_task_neutral_test_path(
        component,
        behavior,
        probe_kind,
    )
    test_node = f"{target_relpath}::test_{behavior_slug}"
    _validate_permanent_identity(
        ticket=report.ticket,
        component=component,
        behavior=behavior,
        test_relpath=target_relpath,
        test_node=test_node,
    )

    runner = slider_autotests_path / ".venv/bin/python"
    if not runner.is_file():
        raise ValueError("VENV BLOCKED: slider-autotests/.venv/bin/python отсутствует")

    probe_relpath = (
        f"qa-bug-hunt/{run_slug}/"
        f"probe_{component_slug}_{behavior_slug}.py"
    )
    probe_path = reports_root / probe_relpath
    if not probe_path.is_relative_to(reports_root):
        raise ValueError("Probe path должен принадлежать slider-web-control-plane reports_root")
    command = (
        str(runner),
        "-m",
        RUNTIME_PROBE_MODULE,
        "--probe-file",
        str(probe_path),
    )
    if any(
        token in {"pytest_plugins", "--rootdir", "--confcutdir", "--noconftest"}
        for token in command
    ):
        raise ValueError("Runtime probe command содержит запрещённый override")

    index = SliderAutotestsIndex.load(impact_mapping_path)
    return ReproductionPlan(
        report=report,
        domain=domain,
        requirement_id=requirement_id,
        component=component,
        behavior=behavior,
        probe_kind=probe_kind,
        run_id=run_id,
        probe_relpath=probe_relpath,
        probe_path=probe_path,
        probe_command=command,
        proposed_permanent_test_relpath=target_relpath,
        proposed_permanent_test_node=test_node,
        related_tests=tuple(index.tests_for_domain(domain)),
        expected_signal=report.actual,
        status=PROPOSAL_STATUS,
    )


def write_preview_report(
    plan: ReproductionPlan,
    output_dir: Path,
    date_prefix: str | None = None,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = date_prefix or date.today().isoformat()
    stem = f"{prefix}-bug-repro-{plan.report.ticket}"
    markdown_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"
    command = " ".join(plan.probe_command)
    data = {
        "status": plan.status,
        "ticket_provenance": plan.report.ticket,
        "domain": plan.domain,
        "requirement_id": plan.requirement_id,
        "component": plan.component,
        "behavior": plan.behavior,
        "probe_kind": plan.probe_kind,
        "probe_path": str(plan.probe_path),
        "probe_runner": RUNTIME_PROBE_MODULE,
        "probe_command": list(plan.probe_command),
        "proposed_permanent_test": plan.proposed_permanent_test_relpath,
        "proposed_permanent_test_node": plan.proposed_permanent_test_node,
        "related_tests": list(plan.related_tests),
        "endpoint": plan.report.endpoint,
        "method": plan.report.method,
        "expected": plan.report.expected,
        "expected_signal": plan.expected_signal,
    }

    markdown_path.write_text(
        "\n".join(
            [
                f"# Reproduction Proposal {plan.report.ticket}",
                "",
                f"- Status: `{plan.status}`",
                f"- Requirement: `{plan.requirement_id}`",
                f"- Component: `{plan.component}`",
                f"- Behavior: `{plan.behavior}`",
                f"- Probe: `{plan.probe_relpath}`",
                f"- Runner command: `{command}`",
                f"- Proposed permanent test: `{plan.proposed_permanent_test_node}`",
                "",
                "Proposal не является разрешением на permanent automation.",
                "",
                "## Related Tests",
                "",
                *[f"- `{test}`" for test in plan.related_tests],
                "",
            ]
        ),
        encoding="utf-8",
    )
    json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path
