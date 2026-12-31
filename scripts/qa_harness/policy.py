from __future__ import annotations

from pathlib import Path

from .config import HarnessConfig, load_harness_config


class PolicyViolation(RuntimeError):
    """Raised when a QA harness action violates workspace policy."""


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def assert_write_allowed(path: Path, config: HarnessConfig) -> None:
    for repo_name, repo_path in config.source_repos.items():
        if _is_relative_to(path, repo_path):
            raise PolicyViolation(
                f"Запись запрещена: {path} находится в read-only product source {repo_name}"
            )

    writable_roots = config.writable_roots
    if not any(_is_relative_to(path, root) for root in writable_roots):
        raise PolicyViolation(f"Запись запрещена вне разрешённых workspace: {path}")
