from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ProjectConfig:
    path: Path
    writable: bool
    impact_mapping: str | None = None


@dataclass(frozen=True)
class HarnessConfig:
    projects: dict[str, ProjectConfig]
    source_repos: dict[str, Path]
    reports_root: Path
    writable_roots: tuple[Path, ...]
    risk_domains: dict[str, str]
    orchestrator_roots: dict[str, Path] = field(default_factory=dict)


def _parse_scalar(value: str) -> str | bool:
    if value == "true":
        return True
    if value == "false":
        return False
    return value


def _parse_simple_yaml(path: Path) -> dict:
    """Parse the small qa-harness.yaml subset without adding a dependency."""
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        key, sep, value = raw_line.strip().partition(":")
        if not sep:
            raise ValueError(f"Некорректная строка YAML: {raw_line}")

        while stack and indent <= stack[-1][0]:
            stack.pop()
        current = stack[-1][1]

        if value.strip():
            current[key] = _parse_scalar(value.strip())
        else:
            child: dict = {}
            current[key] = child
            stack.append((indent, child))

    return root


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _find_repo_root(path: Path) -> Path | None:
    for parent in [path.resolve().parent, *path.resolve().parents]:
        if (parent / ".git").exists() or (parent / "AGENTS.md").exists():
            return parent
    return None


def _resolve_reports_root(reports_root: Path, codexcli_root: Path, config_path: Path) -> Path:
    repo_root = _find_repo_root(config_path)
    if repo_root is None:
        return reports_root
    if not _is_relative_to(reports_root, codexcli_root):
        return reports_root
    return repo_root / reports_root.relative_to(codexcli_root)


def _resolve_slider_autotests_path(
    project_data: dict,
    config_path: Path,
) -> Path:
    repo_root = _find_repo_root(config_path)
    if repo_root is None:
        raise ValueError("SLIDER AUTOTESTS PATH BLOCKED: slider-web-control-plane root не найден")
    resolver = repo_root / str(project_data["path_resolver"])
    result = subprocess.run(
        [str(resolver)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    resolved = result.stdout.strip()
    if result.returncode != 0 or not resolved:
        raise ValueError(
            "SLIDER AUTOTESTS PATH BLOCKED: compatibility resolver failed"
        )
    return Path(resolved)


def load_harness_config(path: Path) -> HarnessConfig:
    data = _parse_simple_yaml(path)
    projects_data = data["projects"]

    projects: dict[str, ProjectConfig] = {
        "codexcli": ProjectConfig(
            path=Path(projects_data["codexcli"]["path"]),
            writable=bool(projects_data["codexcli"]["writable"]),
        ),
        "slider_autotests": ProjectConfig(
            path=_resolve_slider_autotests_path(
                projects_data["slider_autotests"],
                path,
            ),
            writable=bool(projects_data["slider_autotests"]["writable"]),
            impact_mapping=str(projects_data["slider_autotests"]["impact_mapping"]),
        ),
    }
    slider_qa_docs = projects_data.get("slider_qa_docs")
    if slider_qa_docs is not None:
        projects["slider_qa_docs"] = ProjectConfig(
            path=Path(slider_qa_docs["path"]),
            writable=bool(slider_qa_docs["writable"]),
        )
    source_repos = {
        name: Path(repo_path)
        for name, repo_path in projects_data["slider_sources"]["repos"].items()
    }
    canonical_reports_root = Path(data["reports"]["root"])
    reports_root = _resolve_reports_root(
        canonical_reports_root,
        projects["codexcli"].path,
        path,
    )
    writable_roots = tuple(
        root
        for project_name, project in projects.items()
        if project.writable
        for root in (
            (reports_root, canonical_reports_root)
            if project_name == "codexcli"
            else (project.path,)
        )
    )

    orchestrator_data = data.get("orchestrator", {})
    return HarnessConfig(
        projects=projects,
        source_repos=source_repos,
        reports_root=reports_root,
        writable_roots=writable_roots,
        risk_domains=dict(data["risk_domains"]),
        orchestrator_roots={
            name: Path(root) for name, root in orchestrator_data.items()
        },
    )
