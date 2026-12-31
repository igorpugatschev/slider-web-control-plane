#!/usr/bin/env python3
"""Fail-closed validation of a run-scoped Slider AI QA knowledge delta."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


TASK_IDENTITY = re.compile(r"(?:^|-)(?:TASK-?|T-?)?\d{4,}(?:-|$)", re.IGNORECASE)
STABLE_ID_FIELDS = {
    "requirement_id",
    "decision_id",
    "finding_id",
    "scenario_id",
    "test_case_id",
    "gap_id",
    "drift_id",
}
STABLE_ID_LIST_FIELDS = {
    "requirement_ids",
    "scenario_ids",
    "gap_ids",
}
TERMINAL_VERDICTS = {"PASS", "PASS_WITH_LIMITATION", "FAIL", "BLOCKED"}


@dataclass(frozen=True)
class KnowledgeSyncResult:
    status: str
    errors: tuple[str, ...]
    counters: dict[str, int]
    delta_sha256: str


def _canonical_bytes(payload: object) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _iter_stable_ids(value: object) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in STABLE_ID_FIELDS and isinstance(item, str):
                found.append((key, item))
            if key in STABLE_ID_LIST_FIELDS and isinstance(item, list):
                found.extend(
                    (key, stable_id)
                    for stable_id in item
                    if isinstance(stable_id, str)
                )
            found.extend(_iter_stable_ids(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_iter_stable_ids(item))
    return found


def _read_payload(delta_path: Path) -> tuple[dict[str, Any], list[str]]:
    try:
        payload = json.loads(delta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return {}, [f"delta read failed: {error}"]
    if not isinstance(payload, dict):
        return {}, ["delta root must be an object"]
    return payload, []


def validate_delta(
    delta_path: Path,
    schema_path: Path,
) -> KnowledgeSyncResult:
    """Validate schema, cross-record links and exact source-report identity."""

    delta_path = delta_path.resolve()
    schema_path = schema_path.resolve()
    payload, errors = _read_payload(delta_path)
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for error in sorted(validator.iter_errors(payload), key=lambda item: list(item.path)):
            location = ".".join(str(part) for part in error.path) or "$"
            errors.append(f"{location}: {error.message}")
    except (OSError, json.JSONDecodeError) as error:
        errors.append(f"schema read failed: {error}")

    verdict = payload.get("terminal_verdict")
    if verdict not in TERMINAL_VERDICTS:
        errors.append("terminal verdict is not recognized")

    for field, stable_id in _iter_stable_ids(payload):
        if TASK_IDENTITY.search(stable_id):
            errors.append(f"{field} contains task identity: {stable_id}")

    requirements = payload.get("requirements", [])
    decisions = payload.get("product_decisions", [])
    findings = payload.get("findings", [])
    scenarios = payload.get("coverage_scenarios", [])
    gaps = payload.get("testability_gaps", [])
    drift = payload.get("automation_drift", [])
    collections = (requirements, decisions, findings, scenarios, gaps, drift)
    classified_count = sum(len(items) for items in collections if isinstance(items, list))
    if verdict in {"FAIL", "BLOCKED"} and classified_count == 0:
        errors.append("terminal verdict has no classified knowledge")

    sync = payload.get("sync", {})
    if (
        isinstance(sync, dict)
        and sync.get("status") == "not_applicable"
        and not str(sync.get("reason", "")).strip()
    ):
        errors.append("not_applicable reason is required")

    scenario_ids = {
        item.get("scenario_id")
        for item in scenarios
        if isinstance(item, dict) and item.get("coverage_decision")
    } if isinstance(scenarios, list) else set()
    gap_requirements = {
        requirement_id
        for item in gaps
        if isinstance(item, dict)
        for requirement_id in item.get("requirement_ids", [])
    } if isinstance(gaps, list) else set()
    for requirement in requirements if isinstance(requirements, list) else []:
        if not isinstance(requirement, dict):
            continue
        linked = set(requirement.get("scenario_ids", [])) & scenario_ids
        explicit_gap = (
            bool(requirement.get("gap_ids"))
            or requirement.get("requirement_id") in gap_requirements
        )
        if not linked and not explicit_gap:
            errors.append(
                f"{requirement.get('requirement_id')} has no scenario or explicit gap"
            )

    for scenario in scenarios if isinstance(scenarios, list) else []:
        if isinstance(scenario, dict) and not scenario.get("coverage_decision"):
            errors.append(
                f"{scenario.get('scenario_id')} has no coverage_decision"
            )

    for finding in findings if isinstance(findings, list) else []:
        if (
            isinstance(finding, dict)
            and finding.get("kind") == "product_bug"
            and finding.get("status") == "confirmed"
            and not str(finding.get("manual_package_ref", "")).strip()
        ):
            errors.append("confirmed bug has no manual package")

    accepted_requirements = {
        requirement_id
        for decision in decisions
        if isinstance(decision, dict) and decision.get("status") == "accepted"
        for requirement_id in decision.get("requirement_ids", [])
    } if isinstance(decisions, list) else set()
    for requirement in requirements if isinstance(requirements, list) else []:
        if (
            isinstance(requirement, dict)
            and requirement.get("status") == "accepted"
            and requirement.get("requirement_id") not in accepted_requirements
        ):
            errors.append("current status has no accepted product decision")

    report_path_raw = payload.get("source_report_path")
    if isinstance(report_path_raw, str) and report_path_raw:
        report_path = Path(report_path_raw)
        if not report_path.is_absolute():
            report_path = (delta_path.parent / report_path).resolve()
        try:
            actual_report_hash = hashlib.sha256(report_path.read_bytes()).hexdigest()
            if actual_report_hash != payload.get("source_report_sha256"):
                errors.append("source report hash mismatch")
        except OSError as error:
            errors.append(f"source report unavailable: {error}")

    counters = {
        "requirements": len(requirements) if isinstance(requirements, list) else 0,
        "product_decisions": len(decisions) if isinstance(decisions, list) else 0,
        "findings": len(findings) if isinstance(findings, list) else 0,
        "coverage_scenarios": len(scenarios) if isinstance(scenarios, list) else 0,
        "testability_gaps": len(gaps) if isinstance(gaps, list) else 0,
        "automation_drift": len(drift) if isinstance(drift, list) else 0,
        "unclassified_scenarios": sum(
            1
            for scenario in scenarios
            if isinstance(scenario, dict) and not scenario.get("coverage_decision")
        ) if isinstance(scenarios, list) else 0,
    }
    delta_sha256 = hashlib.sha256(_canonical_bytes(payload)).hexdigest()
    status = (
        str(sync.get("status", "blocked"))
        if isinstance(sync, dict) and not errors
        else "blocked"
    )
    return KnowledgeSyncResult(
        status=status,
        errors=tuple(dict.fromkeys(errors)),
        counters=counters,
        delta_sha256=delta_sha256,
    )


def validate_migration_manifest(
    manifest_path: Path,
    docs_root: Path,
) -> KnowledgeSyncResult:
    """Проверить полноту source manifest и существование canonical knowledge."""

    payload, errors = _read_payload(manifest_path.resolve())
    files = payload.get("files", [])
    knowledge_items = payload.get("knowledge_items", [])
    summary = payload.get("summary", {})
    if not isinstance(files, list) or not isinstance(knowledge_items, list):
        errors.append("migration manifest collections must be arrays")
        files = []
        knowledge_items = []

    canonical_ids: set[str] = set()
    for relative_path in (
        "docs/knowledge/requirements.json",
        "docs/knowledge/product-decisions.json",
        "docs/knowledge/findings.json",
        "docs/knowledge/coverage-ledger.json",
    ):
        document, read_errors = _read_payload((docs_root / relative_path).resolve())
        errors.extend(read_errors)
        for collection in document.values():
            if not isinstance(collection, list):
                continue
            for item in collection:
                if not isinstance(item, dict):
                    continue
                canonical_ids.update(
                    value
                    for field, value in _iter_stable_ids(item)
                    if field in STABLE_ID_FIELDS
                )

    for source in files:
        if not isinstance(source, dict):
            errors.append("migration source must be an object")
            continue
        status = source.get("migration_status")
        ids = source.get("canonical_ids", [])
        if status == "pending":
            errors.append(f"{source.get('path')} remains pending")
        if (
            source.get("artifact_kind") == "analysis-package"
            and status == "rejected_with_reason"
        ):
            errors.append(
                f"{source.get('path')} rejects a complete analysis package"
            )
        if (
            source.get("artifact_kind") == "terminal-verdict"
            and status == "rejected_with_reason"
            and not ids
        ):
            errors.append(
                f"{source.get('path')} rejects a terminal verdict without item-level binding"
            )
        if status in {"migrated", "already_canonical", "duplicate"} and not ids:
            errors.append(f"{source.get('path')} has no canonical_ids")
        for stable_id in ids if isinstance(ids, list) else []:
            if stable_id not in canonical_ids:
                errors.append(f"{source.get('path')} references missing {stable_id}")

    for item in knowledge_items:
        if not isinstance(item, dict):
            errors.append("migration knowledge item must be an object")
            continue
        stable_id = item.get("stable_id")
        if item.get("migration_status") == "pending":
            errors.append(f"knowledge item {stable_id} remains pending")
        if stable_id not in canonical_ids:
            errors.append(f"knowledge item references missing {stable_id}")

    status_counts: dict[str, int] = {}
    for source in files:
        if isinstance(source, dict):
            status = str(source.get("migration_status", "missing"))
            status_counts[status] = status_counts.get(status, 0) + 1
    if isinstance(summary, dict):
        if summary.get("source_files") != len(files):
            errors.append("source_files summary mismatch")
        if summary.get("classified_files") != len(files):
            errors.append("classified_files summary mismatch")
        if summary.get("file_statuses") != status_counts:
            errors.append("file_statuses summary mismatch")
        if summary.get("knowledge_items") != len(knowledge_items):
            errors.append("knowledge_items summary mismatch")
        if summary.get("classified_items") != len(knowledge_items):
            errors.append("classified_items summary mismatch")
        for field in (
            "pending_files",
            "missing_items",
            "unresolved_duplicates",
            "private_evidence_copied_to_docs",
        ):
            if summary.get(field) != 0:
                errors.append(f"{field} must be zero")

    return KnowledgeSyncResult(
        status="complete" if not errors else "blocked",
        errors=tuple(dict.fromkeys(errors)),
        counters={
            "source_files": len(files),
            "knowledge_items": len(knowledge_items),
            "rejected_analysis_packages": sum(
                1
                for source in files
                if isinstance(source, dict)
                and source.get("artifact_kind") == "analysis-package"
                and source.get("migration_status") == "rejected_with_reason"
            ),
        },
        delta_sha256=hashlib.sha256(_canonical_bytes(payload)).hexdigest(),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Проверить run-scoped Slider AI QA knowledge delta.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--delta", type=Path)
    source.add_argument("--migration-manifest", type=Path)
    parser.add_argument(
        "--schema",
        type=Path,
        default=(
            Path(__file__).resolve().parents[1]
            / "configs/schemas/qa-knowledge-delta.schema.json"
        ),
    )
    parser.add_argument("--docs-root", type=Path)
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    if args.migration_manifest:
        if not args.docs_root:
            raise SystemExit("--docs-root обязателен для --migration-manifest")
        result = validate_migration_manifest(
            args.migration_manifest,
            args.docs_root,
        )
    else:
        result = validate_delta(args.delta, args.schema)
    print(
        json.dumps(
            {
                "status": result.status,
                "errors": list(result.errors),
                "counters": result.counters,
                "delta_sha256": result.delta_sha256,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0 if not result.errors and result.status in {"complete", "not_applicable"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
