#!/usr/bin/env python3
"""Разрешение актуального head ветки через `git ls-remote`.

Зачем: локальные remote-tracking refs в частичных клонах `.reports/` бывают
устаревшими, а ветки задач иногда живут в нестандартном namespace
(`refs/remotes/origin/<branch>`). Любой вывод «в ветке нет/есть функционал»
обязан опираться на head, разрешённый этим скриптом, а не на локальный ref.

Примеры:
  ./.venv/bin/python scripts/resolve-branch-head.py --repo /path/to/clone t_27022_updated
  ./.venv/bin/python scripts/resolve-branch-head.py --repo /path/to/clone --json stage
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

CANDIDATE_TEMPLATES = (
    "refs/heads/{branch}",
    "refs/remotes/origin/{branch}",
    "refs/remotes/{branch}",
)
STRIP_PREFIXES = (
    "refs/heads/",
    "refs/remotes/origin/",
    "refs/remotes/",
    "origin/",
)


def normalize_branch(value: str) -> str:
    """Приводит `origin/x`, `refs/heads/x`, `refs/remotes/x` к `x`."""
    branch = (value or "").strip()
    changed = True
    while changed:
        changed = False
        for prefix in STRIP_PREFIXES:
            if branch.startswith(prefix):
                branch = branch[len(prefix) :]
                changed = True
    return branch


def parse_ls_remote(text: str) -> dict[str, str]:
    """Разбирает вывод `git ls-remote` в отображение ref -> sha."""
    refs: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        sha, ref = parts[0].strip(), parts[1].strip()
        if len(sha) == 40 and ref.startswith("refs/"):
            refs[ref] = sha
    return refs


def resolve_head(refs: dict[str, str], branch: str) -> tuple[str | None, str | None]:
    """Возвращает (ref, sha) по приоритету: heads > remotes/origin > remotes."""
    for template in CANDIDATE_TEMPLATES:
        ref = template.format(branch=normalize_branch(branch))
        if ref in refs:
            return ref, refs[ref]
    return None, None


def compare_local_refs(
    refs: dict[str, str], branch: str, local_refs: dict[str, str]
) -> list[dict[str, object]]:
    """Сверяет локальные refs с удалёнными; stale — расхождение или отсутствие sha."""
    name = normalize_branch(branch)
    expected = {ref: sha for ref, sha in refs.items() if ref.endswith(f"/{name}")}
    result: list[dict[str, object]] = []
    for ref, sha in sorted(local_refs.items()):
        remote_sha = expected.get(ref) or (list(expected.values())[0] if expected else None)
        result.append(
            {
                "ref": ref,
                "sha": sha,
                "remote_sha": remote_sha,
                "stale": remote_sha is not None and sha != remote_sha,
            }
        )
    return result


def git(repo: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", repo, *args],
        check=False,
        capture_output=True,
        text=True,
    )


def remote_head(repo: str, branch: str) -> tuple[dict[str, str], str | None, str | None]:
    name = normalize_branch(branch)
    patterns = [t.format(branch=name) for t in CANDIDATE_TEMPLATES]
    proc = git(repo, "ls-remote", "origin", *patterns)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "git ls-remote завершился с ошибкой")
    refs = parse_ls_remote(proc.stdout)
    ref, sha = resolve_head(refs, name)
    return refs, ref, sha


def local_refs(repo: str, branch: str) -> dict[str, str]:
    name = normalize_branch(branch)
    refs: dict[str, str] = {}
    for template in CANDIDATE_TEMPLATES[1:]:
        ref = template.format(branch=name)
        proc = git(repo, "rev-parse", "--verify", "--quiet", ref)
        if proc.returncode == 0 and proc.stdout.strip():
            refs[ref] = proc.stdout.strip()
    return refs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("branch", help="ветка: имя, origin/<имя> или refs/...")
    parser.add_argument("--repo", default=".", help="путь к git checkout (по умолчанию .)")
    parser.add_argument("--json", action="store_true", help="вывод в JSON")
    args = parser.parse_args(argv)

    try:
        refs, ref, sha = remote_head(args.repo, args.branch)
    except RuntimeError as exc:
        print(f"BRANCH HEAD BLOCKED: {exc}", file=sys.stderr)
        return 2

    if sha is None:
        print(
            f"BRANCH HEAD BLOCKED: ветка {normalize_branch(args.branch)!r} не найдена "
            f"в origin ({args.repo})",
            file=sys.stderr,
        )
        return 1

    stale = compare_local_refs(refs, args.branch, local_refs(args.repo, args.branch))
    payload = {
        "branch": normalize_branch(args.branch),
        "source": "git-ls-remote",
        "repo": args.repo,
        "authoritative_ref": ref,
        "head_sha": sha,
        "local_refs": stale,
        "stale_refs": [item["ref"] for item in stale if item["stale"]],
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"BRANCH HEAD: {payload['head_sha']} ({ref}, source=git-ls-remote)")
        for item in stale:
            marker = "STALE" if item["stale"] else "fresh"
            print(f"  local {item['ref']} = {item['sha']} [{marker}]")
        if payload["stale_refs"]:
            print(
                "  ВНИМАНИЕ: локальные refs устарели — не использовать их для выводов "
                "о содержимом ветки",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
