#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.qa_harness.bug_repro import (
    build_reproduction_plan,
    write_preview_report,
)
from scripts.qa_harness.config import load_harness_config
from scripts.qa_harness.policy import assert_write_allowed


DEFAULT_CONFIG = REPO_ROOT / "docs/slider-ai/slider-autotests/qa-harness.yaml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Slider AI task-neutral reproduction proposal"
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--bug-file", type=Path, required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--requirement-id", required=True)
    parser.add_argument("--component", required=True)
    parser.add_argument("--behavior", required=True)
    parser.add_argument(
        "--probe-kind",
        choices=("api", "ui", "unit-assisted"),
        required=True,
    )
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--ticket", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_harness_config(args.config)
    slider_autotests = config.projects["slider_autotests"]
    if not slider_autotests.impact_mapping:
        raise SystemExit("В manifest не задан slider_autotests.impact_mapping")

    output_dir = args.output_dir or config.reports_root
    assert_write_allowed(output_dir, config)

    plan = build_reproduction_plan(
        bug_file=args.bug_file,
        domain=args.domain,
        requirement_id=args.requirement_id,
        component=args.component,
        behavior=args.behavior,
        probe_kind=args.probe_kind,
        run_id=args.run_id,
        slider_autotests_path=slider_autotests.path,
        reports_root=output_dir,
        impact_mapping_path=slider_autotests.path / slider_autotests.impact_mapping,
        ticket=args.ticket,
    )

    assert_write_allowed(plan.probe_path.parent, config)
    markdown_path, json_path = write_preview_report(plan, plan.probe_path.parent)
    print(f"Markdown report: {markdown_path}")
    print(f"JSON report: {json_path}")
    print(f"Status: {plan.status}")
    print(f"Probe: {plan.probe_path}")
    print(f"Runner: {' '.join(plan.probe_command)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
