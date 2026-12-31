#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.qa_harness.slider_autotests_index import SliderAutotestsIndex
from scripts.qa_harness.config import load_harness_config
from scripts.qa_harness.git_diff import get_changed_files
from scripts.qa_harness.policy import assert_write_allowed
from scripts.qa_harness.report import resolve_pytest_runner, write_reports
from scripts.qa_harness.risk_map import build_risk_map


DEFAULT_CONFIG = REPO_ROOT / "docs/slider-ai/slider-autotests/qa-harness.yaml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Slider AI product risk map")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--repo", required=True, help="Repo key from qa-harness.yaml")
    parser.add_argument("--diff-range", default="origin/stage...HEAD")
    parser.add_argument(
        "--changed-file",
        action="append",
        default=None,
        help="Explicit changed file. Can be passed multiple times; skips git diff.",
    )
    parser.add_argument("--output-dir", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_harness_config(args.config)

    if args.repo not in config.source_repos:
        known = ", ".join(sorted(config.source_repos))
        raise SystemExit(f"Неизвестный repo `{args.repo}`. Доступные: {known}")

    slider_autotests = config.projects["slider_autotests"]
    if not slider_autotests.impact_mapping:
        raise SystemExit("В manifest не задан slider_autotests.impact_mapping")

    output_dir = args.output_dir or config.reports_root
    assert_write_allowed(output_dir, config)

    changed_files = args.changed_file
    if changed_files is None:
        changed_files = get_changed_files(config.source_repos[args.repo], args.diff_range)

    index = SliderAutotestsIndex.load(slider_autotests.path / slider_autotests.impact_mapping)
    risk_map = build_risk_map(
        repo_name=args.repo,
        diff_range=args.diff_range,
        changed_files=changed_files,
        slider_autotests_index=index,
        risk_domains=config.risk_domains,
    )
    markdown_path, json_path = write_reports(
        risk_map,
        output_dir,
        pytest_runner=resolve_pytest_runner(slider_autotests.path),
    )

    print(f"Markdown report: {markdown_path}")
    print(f"JSON report: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
