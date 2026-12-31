from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path


ENDPOINT_RE = re.compile(r'(?:"|\'|\s)(/[A-Za-z0-9_./{}:-]+)')


@dataclass(frozen=True)
class DomainGap:
    domain: str
    risk: str
    reason: str


@dataclass(frozen=True)
class StaleEndpoint:
    endpoint: str
    domain: str
    risk: str
    missing_test_files: list[str]


@dataclass(frozen=True)
class CoverageWatchdogReport:
    domain_stats: dict[str, dict[str, int | str]]
    p0_p1_gaps: list[DomainGap]
    stale_endpoints: list[StaleEndpoint]
    partial_stale_endpoints: list[StaleEndpoint]
    tests_without_endpoint_mapping: list[str]
    documented_unmapped_endpoints: list[str]


def load_mapping(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def collect_documented_endpoints(paths: list[Path]) -> set[str]:
    endpoints: set[str] = set()
    for path in paths:
        if not path.exists() or path.is_dir():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for match in ENDPOINT_RE.finditer(text):
            endpoint = match.group(1).rstrip('",:')
            if endpoint.startswith(("/api/", "/admin/", "/pptx_to_web/")):
                endpoints.add(endpoint)
    return endpoints


def infer_domain(endpoint: str, known_domains: dict[str, str]) -> str:
    lowered = endpoint.lower()
    for domain in known_domains:
        if domain in lowered:
            return domain
    parts = [part for part in endpoint.split("/") if part]
    if len(parts) >= 3 and parts[0] == "api":
        return parts[2]
    if parts:
        return parts[0]
    return "unknown"


def analyze_coverage(
    mapping_path: Path,
    slider_autotests_root: Path,
    docs_paths: list[Path] | None = None,
) -> CoverageWatchdogReport:
    mapping = load_mapping(mapping_path)
    tests = mapping.get("tests", {})
    endpoint_index = mapping.get("endpoint_index", {})
    domains = mapping.get("domains", {})
    docs_paths = docs_paths or []

    domain_stats: dict[str, dict[str, int | str]] = {
        domain: {"risk": risk, "test_files": 0, "endpoints": 0}
        for domain, risk in domains.items()
    }
    domain_files: dict[str, set[str]] = {domain: set() for domain in domains}
    domain_endpoints: dict[str, set[str]] = {domain: set() for domain in domains}
    tests_without_endpoint_mapping: list[str] = []

    for test_info in tests.values():
        domain = str(test_info.get("domain", "unknown"))
        test_file = str(test_info.get("file", ""))
        endpoints = list(test_info.get("endpoints", []))
        domain_files.setdefault(domain, set()).add(test_file)
        domain_endpoints.setdefault(domain, set()).update(endpoints)
        domain_stats.setdefault(
            domain,
            {"risk": str(test_info.get("risk", "?")), "test_files": 0, "endpoints": 0},
        )
        if test_file and not endpoints:
            tests_without_endpoint_mapping.append(test_file)

    for domain, files in domain_files.items():
        stats = domain_stats.setdefault(
            domain,
            {"risk": domains.get(domain, "?"), "test_files": 0, "endpoints": 0},
        )
        stats["test_files"] = len(files)
        stats["endpoints"] = len(domain_endpoints.get(domain, set()))

    stale_endpoints, partial_stale_endpoints = _find_stale_endpoints(
        endpoint_index,
        slider_autotests_root,
        domains,
    )
    documented_unmapped = sorted(
        endpoint
        for endpoint in collect_documented_endpoints(docs_paths)
        if endpoint not in endpoint_index
    )
    gaps = _find_p0_p1_gaps(domains, domain_stats, documented_unmapped)

    return CoverageWatchdogReport(
        domain_stats=domain_stats,
        p0_p1_gaps=gaps,
        stale_endpoints=stale_endpoints,
        partial_stale_endpoints=partial_stale_endpoints,
        tests_without_endpoint_mapping=sorted(set(tests_without_endpoint_mapping)),
        documented_unmapped_endpoints=documented_unmapped,
    )


def _find_stale_endpoints(
    endpoint_index: dict,
    slider_autotests_root: Path,
    domains: dict[str, str],
) -> tuple[list[StaleEndpoint], list[StaleEndpoint]]:
    stale: list[StaleEndpoint] = []
    partial_stale: list[StaleEndpoint] = []
    for endpoint, info in sorted(endpoint_index.items()):
        test_files = [str(file_path) for file_path in info.get("test_files", [])]
        missing = [
            test_file
            for test_file in test_files
            if not (slider_autotests_root / test_file).exists()
        ]
        domain = str(info.get("domain", infer_domain(endpoint, domains)))
        stale_item = StaleEndpoint(
            endpoint=endpoint,
            domain=domain,
            risk=str(info.get("risk", domains.get(domain, "?"))),
            missing_test_files=missing,
        )
        if test_files and len(missing) == len(test_files):
            stale.append(stale_item)
        elif missing:
            partial_stale.append(stale_item)
    return stale, partial_stale


def _find_p0_p1_gaps(
    domains: dict[str, str],
    domain_stats: dict[str, dict[str, int | str]],
    documented_unmapped: list[str],
) -> list[DomainGap]:
    gaps: list[DomainGap] = []
    seen: set[tuple[str, str]] = set()
    for domain, risk in sorted(domains.items()):
        if risk not in {"P0", "P1"}:
            continue
        stats = domain_stats.get(domain, {"test_files": 0, "endpoints": 0})
        if int(stats.get("test_files", 0)) == 0:
            reason = "no test files in impact_mapping"
        elif int(stats.get("endpoints", 0)) == 0:
            reason = "test files have no endpoint mapping"
        else:
            continue
        gaps.append(DomainGap(domain=domain, risk=risk, reason=reason))
        seen.add((domain, reason))

    for endpoint in documented_unmapped:
        domain = infer_domain(endpoint, domains)
        risk = domains.get(domain)
        reason = "documented endpoint missing from impact_mapping"
        if risk in {"P0", "P1"} and (domain, reason) not in seen:
            gaps.append(DomainGap(domain=domain, risk=risk, reason=reason))
            seen.add((domain, reason))
    return gaps


def report_to_dict(report: CoverageWatchdogReport) -> dict:
    return {
        "domain_stats": report.domain_stats,
        "p0_p1_gaps": [gap.__dict__ for gap in report.p0_p1_gaps],
        "stale_endpoints": [item.__dict__ for item in report.stale_endpoints],
        "partial_stale_endpoints": [item.__dict__ for item in report.partial_stale_endpoints],
        "tests_without_endpoint_mapping": report.tests_without_endpoint_mapping,
        "documented_unmapped_endpoints": report.documented_unmapped_endpoints,
    }


def render_markdown(report: CoverageWatchdogReport) -> str:
    lines = [
        "# Coverage Watchdog",
        "",
        "## Domain Summary",
        "",
        "| Risk | Domain | Test Files | Endpoints |",
        "|------|--------|------------|-----------|",
    ]
    for domain, stats in sorted(
        report.domain_stats.items(),
        key=lambda item: str(item[1].get("risk", "?")),
    ):
        lines.append(
            f"| {stats.get('risk', '?')} | {domain} | {stats.get('test_files', 0)} | {stats.get('endpoints', 0)} |"
        )

    lines.extend(["", "## P0/P1 Gaps", ""])
    if report.p0_p1_gaps:
        lines.extend(f"- `{gap.risk}` `{gap.domain}`: {gap.reason}" for gap in report.p0_p1_gaps)
    else:
        lines.append("- No P0/P1 coverage gaps detected by current inputs.")

    lines.extend(["", "## Stale Endpoints", ""])
    if report.stale_endpoints:
        for item in report.stale_endpoints:
            files = ", ".join(f"`{file}`" for file in item.missing_test_files)
            lines.append(f"- `{item.endpoint}`: mapping points only to missing files: {files}")
    else:
        lines.append("- No stale endpoint mapping detected.")

    lines.extend(["", "## Partially Stale Endpoints", ""])
    if report.partial_stale_endpoints:
        for item in report.partial_stale_endpoints:
            files = ", ".join(f"`{file}`" for file in item.missing_test_files)
            lines.append(f"- `{item.endpoint}`: mapping has missing files: {files}")
    else:
        lines.append("- No partially stale endpoint mapping detected.")

    lines.extend(["", "## Tests Without Endpoint Mapping", ""])
    if report.tests_without_endpoint_mapping:
        lines.extend(f"- `{path}`" for path in report.tests_without_endpoint_mapping)
    else:
        lines.append("- No tests without endpoint mapping detected.")

    lines.extend(["", "## Documented Unmapped Endpoints", ""])
    if report.documented_unmapped_endpoints:
        lines.extend(f"- `{endpoint}`" for endpoint in report.documented_unmapped_endpoints)
    else:
        lines.append("- No documented endpoint gaps detected.")

    return "\n".join(lines) + "\n"


def render_backlog_section(report: CoverageWatchdogReport, date_prefix: str | None = None) -> str:
    prefix = date_prefix or date.today().isoformat()
    lines = [
        "",
        f"## Coverage Watchdog ({prefix})",
        "",
        "| Type | Target | Risk | Action |",
        "|------|--------|------|--------|",
    ]
    for gap in report.p0_p1_gaps:
        lines.append(
            f"| P0/P1 gap | `{gap.domain}` | {gap.risk} | Add or map API coverage: {gap.reason} |"
        )
    for item in report.stale_endpoints:
        lines.append(
            f"| Stale endpoint | `{item.endpoint}` | {item.risk} | Refresh mapping or restore tests: {', '.join(item.missing_test_files)} |"
        )
    for item in report.partial_stale_endpoints:
        lines.append(
            f"| Partial stale endpoint | `{item.endpoint}` | {item.risk} | Remove missing mapping entries: {', '.join(item.missing_test_files)} |"
        )
    for test_file in report.tests_without_endpoint_mapping:
        lines.append(
            f"| Missing mapping | `{test_file}` | ? | Add endpoint mapping or mark as non-API coverage |"
        )
    for endpoint in report.documented_unmapped_endpoints:
        lines.append(
            f"| Docs-only endpoint | `{endpoint}` | ? | Confirm endpoint ownership and add tests/mapping if active |"
        )
    if len(lines) == 4:
        lines.append("| No action | - | - | No backlog items detected by current inputs |")
    return "\n".join(lines) + "\n"


def write_watchdog_report(
    report: CoverageWatchdogReport,
    output_dir: Path,
    date_prefix: str | None = None,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = date_prefix or date.today().isoformat()
    markdown_path = output_dir / f"{prefix}-coverage-watchdog.md"
    json_path = output_dir / f"{prefix}-coverage-watchdog.json"
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(
        json.dumps(report_to_dict(report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path


def append_backlog_section(backlog_path: Path, report: CoverageWatchdogReport) -> None:
    existing = backlog_path.read_text(encoding="utf-8") if backlog_path.exists() else "# Automation Backlog\n"
    backlog_path.parent.mkdir(parents=True, exist_ok=True)
    backlog_path.write_text(
        existing.rstrip() + "\n" + render_backlog_section(report),
        encoding="utf-8",
    )
