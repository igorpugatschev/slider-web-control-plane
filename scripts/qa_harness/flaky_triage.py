from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class TestRunHistory:
    statuses: list[str]
    messages: list[str]


@dataclass(frozen=True)
class FlakyTriageItem:
    test_name: str
    pass_rate: float
    total: int
    classification: str
    product_bug_evidence: bool
    recommendation: str
    messages: list[str]


@dataclass(frozen=True)
class FlakyTriageReport:
    items: list[FlakyTriageItem]


def parse_junit_file(path: Path) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    root = ET.parse(path).getroot()
    for suite in root.findall(".//testsuite"):
        suite_name = suite.get("name", "")
        for case in suite.findall("testcase"):
            name = f"{suite_name}::{case.get('name', '')}"
            failure = case.find("failure")
            error = case.find("error")
            if failure is not None:
                result[name] = ("failed", failure.get("message", "") or (failure.text or ""))
            elif error is not None:
                result[name] = ("broken", error.get("message", "") or (error.text or ""))
            else:
                result[name] = ("passed", "")
    return result


def parse_junit_history(history_dir: Path) -> dict[str, TestRunHistory]:
    statuses: dict[str, list[str]] = defaultdict(list)
    messages: dict[str, list[str]] = defaultdict(list)
    for path in sorted(history_dir.glob("junit-*.xml")):
        for test_name, (status, message) in parse_junit_file(path).items():
            statuses[test_name].append(status)
            messages[test_name].append(message)
    return {
        test_name: TestRunHistory(statuses=runs, messages=messages[test_name])
        for test_name, runs in statuses.items()
    }


def classify_failure(messages: list[str]) -> str:
    text = " ".join(messages).lower()
    if any(marker in text for marker in ["http 5", " 500", " 502", " 503", "expected 200"]):
        return "product_bug_candidate"
    if any(marker in text for marker in ["timeout", "connection", "rate limit", "429"]):
        return "env"
    if any(marker in text for marker in ["fixture", "not found", "missing data", "test user"]):
        return "data"
    if any(marker in text for marker in ["assert call_count", "mock", "monkeypatch"]):
        return "test_bug"
    return "flaky_infra"


def recommendation_for(classification: str, product_bug_evidence: bool) -> str:
    if classification == "product_bug" and product_bug_evidence:
        return "Product bug candidate: attach failing payload, response, and environment evidence."
    evidence_guard = " Do not claim product bug without stronger evidence."
    if classification == "product_bug_candidate":
        return "Possible product bug signal: collect payload, response, and environment evidence first." + evidence_guard
    if classification == "test_bug":
        return "Inspect test assumptions and propose a focused slider-autotests patch." + evidence_guard
    if classification == "env":
        return "Check timeout/rate-limit/environment stability before changing tests." + evidence_guard
    if classification == "data":
        return "Check fixtures and test data setup before changing product expectations." + evidence_guard
    return evidence_guard.strip()


def triage_flaky(history_dir: Path, flaky_threshold: float = 0.8) -> FlakyTriageReport:
    history = parse_junit_history(history_dir)
    items: list[FlakyTriageItem] = []
    for test_name, run_history in sorted(history.items()):
        total = len(run_history.statuses)
        passed = sum(1 for status in run_history.statuses if status == "passed")
        failed = total - passed
        pass_rate = passed / total if total else 0.0
        if failed == 0 or pass_rate >= flaky_threshold:
            continue
        classification = classify_failure(run_history.messages)
        product_bug_evidence = classification == "product_bug"
        items.append(
            FlakyTriageItem(
                test_name=test_name,
                pass_rate=pass_rate,
                total=total,
                classification=classification,
                product_bug_evidence=product_bug_evidence,
                recommendation=recommendation_for(classification, product_bug_evidence),
                messages=[message for message in run_history.messages if message],
            )
        )
    return FlakyTriageReport(items=items)


def report_to_dict(report: FlakyTriageReport) -> dict:
    return {
        "items": [
            {
                "test_name": item.test_name,
                "pass_rate": item.pass_rate,
                "total": item.total,
                "classification": item.classification,
                "product_bug_evidence": item.product_bug_evidence,
                "recommendation": item.recommendation,
                "messages": item.messages,
            }
            for item in report.items
        ]
    }


def write_flaky_report(
    report: FlakyTriageReport,
    output_dir: Path,
    date_prefix: str | None = None,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = date_prefix or date.today().isoformat()
    markdown_path = output_dir / f"{prefix}-flaky-triage.md"
    json_path = output_dir / f"{prefix}-flaky-triage.json"
    lines = ["# Flaky Triage", "", "| Test | Pass Rate | Class | Evidence |", "|------|-----------|-------|----------|"]
    for item in report.items:
        evidence = "yes" if item.product_bug_evidence else "no"
        lines.append(
            f"| `{item.test_name}` | {item.pass_rate:.0%} | {item.classification} | {evidence} |"
        )
        lines.append(f"|  |  |  | {item.recommendation} |")
    if not report.items:
        lines.append("| - | - | no_flaky_candidates | - |")
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    json_path.write_text(
        json.dumps(report_to_dict(report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path
