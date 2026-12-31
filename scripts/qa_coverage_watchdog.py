#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.qa_harness.config import load_harness_config
from scripts.qa_harness.coverage_watchdog import (
    analyze_coverage,
    append_backlog_section,
    write_watchdog_report,
)
from scripts.qa_harness.policy import assert_write_allowed


DEFAULT_CONFIG = REPO_ROOT / "docs/slider-ai/slider-autotests/qa-harness.yaml"
DEFAULT_BACKLOG_NAME = "AUTOMATION_BACKLOG.candidates.md"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Slider AI coverage watchdog")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--mapping", type=Path, default=None)
    parser.add_argument("--slider-autotests-root", type=Path, default=None)
    parser.add_argument("--docs", type=Path, nargs="*", default=[])
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--backlog", type=Path, default=None)
    parser.add_argument("--update-backlog", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_harness_config(args.config)
    slider_autotests = config.projects["slider_autotests"]
    slider_autotests_root = args.slider_autotests_root or slider_autotests.path
    mapping_path = args.mapping or (slider_autotests_root / str(slider_autotests.impact_mapping))
    output_dir = args.output_dir or config.reports_root
    backlog_path = args.backlog or (output_dir / DEFAULT_BACKLOG_NAME)
    assert_write_allowed(output_dir, config)

    report = analyze_coverage(mapping_path, slider_autotests_root, args.docs)
    markdown_path, json_path = write_watchdog_report(report, output_dir)
    print(f"Markdown report: {markdown_path}")
    print(f"JSON report: {json_path}")

    if args.update_backlog:
        assert_write_allowed(backlog_path, config)
        append_backlog_section(backlog_path, report)
        print(f"Backlog candidate updated: {backlog_path}")
    else:
        print("Backlog not updated. Pass --update-backlog to append actionable items.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
