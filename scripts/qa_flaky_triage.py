#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.qa_harness.config import load_harness_config
from scripts.qa_harness.flaky_triage import triage_flaky, write_flaky_report
from scripts.qa_harness.policy import assert_write_allowed


DEFAULT_CONFIG = REPO_ROOT / "docs/slider-ai/slider-autotests/qa-harness.yaml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Slider AI flaky test triage")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--history-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_harness_config(args.config)
    slider_autotests = config.projects["slider_autotests"]
    history_dir = args.history_dir or (slider_autotests.path / ".history-junit")
    output_dir = args.output_dir or config.reports_root
    assert_write_allowed(output_dir, config)

    report = triage_flaky(history_dir)
    markdown_path, json_path = write_flaky_report(report, output_dir)
    print(f"Markdown report: {markdown_path}")
    print(f"JSON report: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
