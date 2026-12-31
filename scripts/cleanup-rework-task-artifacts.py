#!/usr/bin/env python3
"""План/уборка тяжёлых task-артефактов .reports при возврате задачи на доработку.

Скрипт НЕ меняет slider-context, не закрывает ветки и не трогает статусы Bitrix.
Перед применением агент обязан записать компактную капсулу в slider-context и
подтвердить это флагом --capsule-confirmed. Без --apply выводится только план.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

DEFAULT_MIN_BYTES = 10 * 1024 * 1024

PROTECTED_TOP_LEVEL = {
    "graphify",
    "figma",
    "e2e",
    "context",
    "wiki",
    "native-editor",
    "tooling",
    "tool-recovery",
    "secrets",
    "tools",
    "main-lease",
    "orchestrator-lock",
    "qa-task-states",
    "slider-qa-task-state",
    "qa-batches",
    "confirmed-blockers",
    "manual-packages",
    "known-issues",
    "audit-bitrix-status",
    "tool-health",
}

SENSITIVE_PARTS = {
    "auth-state",
    "cookies",
    "credentials",
    "secrets",
    "tokens",
}

SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

NESTED_TASK_PARENTS = {
    "qa-editor",
    "qa-integration",
    "qa-context-review",
    "bitrix-media",
    "qa-media",
}


def _task_pattern(task_id: str) -> re.Pattern[str]:
    """Точное совпадение ID как отдельного числа в имени."""
    if not task_id.isdigit():
        raise ValueError(f"task-id должен быть числовым, получено: {task_id!r}")
    return re.compile(rf"(?<![0-9]){re.escape(task_id)}(?![0-9])")


def _match_name(name: str, pattern: re.Pattern[str]) -> bool:
    return bool(pattern.search(name))


def _iter_candidates(reports_root: Path, task_id: str) -> list[Path]:
    """Кандидаты на верхних двух-трёх уровнях .reports без обхода защищённых кэшей."""
    pattern = _task_pattern(task_id)
    candidates: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            candidates.append(path)

    if not reports_root.exists():
        return candidates

    for top in sorted(reports_root.iterdir()):
        if top.name in PROTECTED_TOP_LEVEL:
            continue
        if _match_name(top.name, pattern):
            add(top)
        if not top.is_dir():
            continue
        for child in sorted(top.iterdir()):
            if _match_name(child.name, pattern):
                add(child)
            if top.name in NESTED_TASK_PARENTS and child.is_dir():
                for grand in sorted(child.iterdir()):
                    if _match_name(grand.name, pattern):
                        add(grand)
                # Disposable-клон может называться 'editor', а ID только у родителя.
                if _match_name(child.name, pattern):
                    for grand in sorted(child.iterdir()):
                        add(grand)
    return candidates


def _path_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
    return total


def _is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    if lowered.startswith(".env") or any(token in lowered for token in SENSITIVE_PARTS):
        return True
    if lowered.endswith(SENSITIVE_SUFFIXES):
        return True
    return lowered.startswith("session-")


def _has_sensitive_parts(path: Path, reports_root: Path) -> bool:
    relative = path.relative_to(reports_root)
    if any(_is_sensitive_name(part) for part in relative.parts):
        return True
    if path.is_file():
        return False
    base_depth = len(path.parts)
    for root, dirs, files in os.walk(path, followlinks=False):
        if any(_is_sensitive_name(name) for name in dirs):
            return True
        if any(_is_sensitive_name(name) for name in files):
            return True
        if len(Path(root).parts) - base_depth >= 3:
            dirs[:] = []
    return False


def _find_git_dirs(path: Path, max_depth: int = 3) -> list[Path]:
    found: list[Path] = []
    if not path.is_dir():
        return found
    base_depth = len(path.parts)
    for root, dirs, _files in os.walk(path, followlinks=False):
        if len(Path(root).parts) - base_depth >= max_depth:
            dirs[:] = []
            continue
        if ".git" in dirs:
            found.append(Path(root) / ".git")
            dirs.remove(".git")
    return found


def _git_head(git_dir: Path) -> str | None:
    worktree = git_dir.parent
    try:
        result = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _tracked_reference_text(repo_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "grep", "-I", "-n", "-F", ".reports/"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout


def build_plan(
    reports_root: Path,
    task_id: str,
    *,
    min_bytes: int = DEFAULT_MIN_BYTES,
    tracked_text: str = "",
    include_disposable_clones: bool = False,
    head_sha: str | None = None,
) -> dict:
    """Формирует план без изменений на диске."""
    delete: list[dict] = []
    held: list[dict] = []

    for path in _iter_candidates(reports_root, task_id):
        relative = path.relative_to(reports_root).as_posix()
        size = _path_size(path)
        item = {
            "path": f".reports/{relative}",
            "kind": "dir" if path.is_dir() else "file",
            "bytes": size,
        }

        if size < min_bytes:
            held.append({**item, "reason": "BELOW_SIZE_THRESHOLD"})
            continue
        if _has_sensitive_parts(path, reports_root):
            held.append({**item, "reason": "SENSITIVE_DATA"})
            continue
        if f".reports/{relative}" in tracked_text:
            held.append({**item, "reason": "TRACKED_REFERENCE"})
            continue

        git_dirs = _find_git_dirs(path)
        if git_dirs:
            if not include_disposable_clones:
                held.append({**item, "reason": "DISPOSABLE_CLONE_REQUIRES_HEAD_SHA"})
                continue
            if not head_sha:
                held.append({**item, "reason": "HEAD_SHA_REQUIRED"})
                continue
            heads = [_git_head(git_dir) for git_dir in git_dirs]
            if any(head != head_sha for head in heads):
                held.append(
                    {
                        **item,
                        "reason": "HEAD_SHA_MISMATCH",
                        "observed_heads": [head for head in heads if head],
                    }
                )
                continue
            item["verified_head_sha"] = head_sha
        delete.append(item)

    return {
        "schema_version": 1,
        "task_id": task_id,
        "delete": delete,
        "held_back": held,
        "total_delete_bytes": sum(item["bytes"] for item in delete),
        "total_held_bytes": sum(item["bytes"] for item in held),
    }


def apply_plan(plan: dict, reports_root: Path) -> list[str]:
    """Удаляет только согласованный план, повторно проверяя границы."""
    deleted: list[str] = []
    root = reports_root.resolve()
    for item in plan["delete"]:
        relative = item["path"].removeprefix(".reports/")
        path = (root / relative).resolve()
        if root not in path.parents or path == root:
            raise RuntimeError(f"Отказано в удалении вне .reports/: {item['path']}")
        if item.get("reason"):
            raise RuntimeError(f"Отказано в удалении удержанного пути: {item['path']}")
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
        deleted.append(item["path"])
    return deleted


def _write_manifest(
    reports_root: Path,
    *,
    task_id: str,
    mode: str,
    plan: dict,
    deleted: Iterable[str],
    capsule_confirmed: bool,
    include_disposable_clones: bool,
    head_sha: str | None,
) -> Path:
    tool_health = reports_root / "tool-health"
    tool_health.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = tool_health / f"rework-cleanup-{task_id}-{stamp}.json"
    payload = {
        "schema_version": 1,
        "task_id": task_id,
        "mode": mode,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "capsule_confirmed": capsule_confirmed,
        "include_disposable_clones": include_disposable_clones,
        "head_sha": head_sha,
        "plan": plan,
        "deleted": list(deleted),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True, help="числовой ID задачи")
    parser.add_argument("--apply", action="store_true", help="применить план (иначе только печать)")
    parser.add_argument(
        "--capsule-confirmed",
        action="store_true",
        help="подтвердить, что капсула записана в slider-context",
    )
    parser.add_argument(
        "--include-disposable-clones",
        action="store_true",
        help="разрешить удаление директорий с .git",
    )
    parser.add_argument("--head-sha", help="ожидаемый HEAD disposable-клона")
    parser.add_argument(
        "--min-bytes",
        type=int,
        default=DEFAULT_MIN_BYTES,
        help=f"порог тяжёлого артефакта (по умолчанию {DEFAULT_MIN_BYTES})",
    )
    parser.add_argument("--root", type=Path, help="корень репозитория (для тестов)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    root = (args.root or Path(__file__).resolve().parents[1]).resolve()
    reports_root = root / ".reports"

    try:
        plan = build_plan(
            reports_root,
            args.task_id,
            min_bytes=args.min_bytes,
            tracked_text=_tracked_reference_text(root),
            include_disposable_clones=args.include_disposable_clones,
            head_sha=args.head_sha,
        )
    except ValueError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 2

    if not args.apply:
        manifest = _write_manifest(
            reports_root,
            task_id=args.task_id,
            mode="plan",
            plan=plan,
            deleted=[],
            capsule_confirmed=args.capsule_confirmed,
            include_disposable_clones=args.include_disposable_clones,
            head_sha=args.head_sha,
        )
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        print(f"ПЛАН: {manifest}")
        return 0

    if not args.capsule_confirmed:
        print(
            "ОШИБКА: перед --apply запишите капсулу в slider-context и укажите --capsule-confirmed",
            file=sys.stderr,
        )
        return 3

    deleted = apply_plan(plan, reports_root)
    manifest = _write_manifest(
        reports_root,
        task_id=args.task_id,
        mode="applied",
        plan=plan,
        deleted=deleted,
        capsule_confirmed=True,
        include_disposable_clones=args.include_disposable_clones,
        head_sha=args.head_sha,
    )
    result = {
        "deleted_count": len(deleted),
        "deleted_bytes": sum(
            item["bytes"] for item in plan["delete"] if item["path"] in set(deleted)
        ),
        "held_count": len(plan["held_back"]),
        "manifest": str(manifest.relative_to(root)),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
