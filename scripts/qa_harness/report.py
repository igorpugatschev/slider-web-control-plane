from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .risk_map import RiskMap


RISK_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "NONE": 4}


def risk_map_to_dict(risk_map: RiskMap) -> dict:
    return {
        "repo_name": risk_map.repo_name,
        "diff_range": risk_map.diff_range,
        "items": [
            {
                "changed_file": item.changed_file,
                "domain": item.domain,
                "risk": item.risk,
                "source_kind": item.source_kind,
                "recommendation_kind": item.recommendation_kind,
                "recommended_tests": item.recommended_tests,
                "related_slider_autotests": item.related_slider_autotests,
                "endpoints": item.endpoints,
                "coverage_gap": item.coverage_gap,
                "notes": item.notes,
            }
            for item in risk_map.items
        ],
    }


def resolve_pytest_runner(slider_autotests_path: Path) -> str:
    if (slider_autotests_path / ".venv/bin/python").exists():
        return ".venv/bin/python"
    return "python"


def render_markdown(risk_map: RiskMap, pytest_runner: str = "python") -> str:
    lines = [
        "# QA Product Risk Map",
        "",
        f"- Repo: `{risk_map.repo_name}`",
        f"- Diff range: `{risk_map.diff_range}`",
        f"- Changed files: `{len(risk_map.items)}`",
        "",
        "## Risk Items",
        "",
        "| Risk | Domain | Changed file | Tests | Endpoints | Gap |",
        "|------|--------|--------------|-------|-----------|-----|",
    ]

    sorted_items = sorted(
        risk_map.items,
        key=lambda item: (RISK_ORDER.get(item.risk, 99), item.changed_file),
    )
    for item in sorted_items:
        tests = "<br>".join(f"`{test}`" for test in item.recommended_tests) or "-"
        endpoints = "<br>".join(f"`{endpoint}`" for endpoint in item.endpoints) or "-"
        gap = "yes" if item.coverage_gap else "no"
        lines.append(
            f"| {item.risk} | {item.domain}<br>{item.source_kind} | `{item.changed_file}` | "
            f"{tests} | {endpoints} | {gap} |"
        )

    commands = sorted(
        {
            f"{pytest_runner} -m pytest {test} -v"
            for item in risk_map.items
            for test in item.recommended_tests
        }
    )
    lines.extend(["", "## Commands", ""])
    if commands:
        lines.extend(f"- `{command}`" for command in commands)
    else:
        lines.append("- Coverage gap: targeted pytest command is not available yet.")

    manual_items = [
        item for item in risk_map.items if item.recommendation_kind == "manual_ui_followup"
    ]
    lines.extend(["", "## Manual/UI Follow-Up", ""])
    if manual_items:
        for item in manual_items:
            related = ", ".join(f"`{test}`" for test in item.related_slider_autotests) or "none"
            lines.append(
                f"- `{item.changed_file}` ({item.source_kind}): {item.notes} "
                f"Related API tests: {related}."
            )
    else:
        lines.append("- No manual/UI follow-up items detected.")

    gaps = [item for item in risk_map.items if item.coverage_gap]
    lines.extend(["", "## Coverage Gaps", ""])
    if gaps:
        lines.extend(f"- `{item.changed_file}` -> domain `{item.domain}`" for item in gaps)
    else:
        lines.append("- No direct coverage gaps detected by the current mapping.")

    lines.extend(
        [
            "",
            "## Evidence",
            "",
            "- Product source repositories were treated as read-only.",
            "- Test recommendations were derived from `slider-autotests/impact_mapping.json`.",
        ]
    )

    return "\n".join(lines) + "\n"


def write_reports(
    risk_map: RiskMap,
    output_dir: Path,
    date_prefix: str | None = None,
    pytest_runner: str = "python",
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = date_prefix or date.today().isoformat()
    stem = f"{prefix}-risk-map-{risk_map.repo_name}"
    markdown_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"

    markdown_path.write_text(render_markdown(risk_map, pytest_runner), encoding="utf-8")
    json_path.write_text(
        json.dumps(risk_map_to_dict(risk_map), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path
