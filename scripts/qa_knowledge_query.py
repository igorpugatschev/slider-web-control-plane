#!/usr/bin/env python3
"""Repo-owned read-only facade над принятыми QA-знаниями.

Модуль не является новым источником истины: он нормализует указатели на
уже существующие каналы (slider-context, slider-qa-docs, slider-autotests)
и возвращает только ID, статусы, SHA, краткие заголовки и пути evidence.
Сырые чаты, полные тела документов, токены и браузерные профили не читаются.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
DB_PATH = Path(os.environ.get(
    "SLIDER_CONTEXT_DB", str(Path.home() / ".local/state/slider-context/context.sqlite3")
))
QA_DOCS_PATH = Path(os.environ.get("SLIDER_QA_DOCS_PATH", "/Volumes/SliderCS/slider/slider-qa-docs"))
MAX_LIMIT = 20
MAX_DOCS_FILES = 1500
MAX_FILE_BYTES = 2 * 1024 * 1024

GAP_NO_DOCS = "NO_ACCEPTED_DOCS"
GAP_NO_TESTS = "NO_AUTOTESTS"

_SAFE_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{2,80}")
_SAFE_ID = re.compile(r"^(?:TC|REQ|RISK|BUG)-[A-Z0-9][A-Z0-9_-]{0,60}$")
_SAFE_OWNER = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_SAFE_STATUS = {
    "CURRENT", "HISTORICAL_NOT_CURRENT_ORACLE", "ACCEPTED", "STALE", "UNKNOWN", "CATALOGED",
    "OBSERVED", "COMPLETED", "PASS", "FAIL", "BLOCKED",
}
_SAFE_PHASE = {"context-review", "testing", "stage-regression", "analysis", "implementation", "verification"}
_HEX = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
_SENSITIVE_PATH = re.compile(r"(?i)(\.env|secret|token|cookie|auth[-_]?state|session-\w+|\.pem$|\.key$)")
_STABLE_ID_RE = re.compile(r"\b((?:TC|REQ|RISK|BUG)-[A-Z0-9][A-Z0-9_-]{0,60})\b")


def _clean_text(value: Any, limit: int = 160) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:limit] if text else None


def _hash_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except (OSError, ValueError):
        return None


def _git_head(path: Path | None, ref: str = "HEAD") -> str | None:
    if path is None or not path.is_dir():
        return None
    try:
        process = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--verify", ref],
            capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = process.stdout.strip() if process.returncode == 0 else ""
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else None


def _autotests_root() -> Path | None:
    args = [str(SCRIPTS / "resolve-slider-autotests-path.sh")]
    if override := os.environ.get("SLIDER_AUTOTESTS_ROOT"):
        args.extend(["--canonical", override])
    try:
        process = subprocess.run(
            args,
            capture_output=True, text=True, timeout=3, check=False,
        )
        value = process.stdout.strip() if process.returncode == 0 else ""
        if value:
            return Path(value)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def freshness() -> dict[str, Any]:
    """Зафиксировать доступность и отпечатки источников без обновления."""
    sources: dict[str, Any] = {}
    gaps: list[str] = []
    try:
        stat = DB_PATH.stat()
        uri = f"file:{DB_PATH}?mode=ro"
        with sqlite3.connect(uri, uri=True, timeout=1) as connection:
            version = connection.execute("PRAGMA data_version").fetchone()[0]
        fingerprint = hashlib.sha256(f"{stat.st_size}:{stat.st_mtime_ns}:{version}".encode()).hexdigest()
        sources["slider_context"] = {"available": True, "fingerprint": fingerprint}
    except (OSError, sqlite3.Error, IndexError):
        sources["slider_context"] = {"available": False, "fingerprint": None}
        gaps.append("SLIDER_CONTEXT_UNAVAILABLE")
    for name, path in (("slider_qa_docs", QA_DOCS_PATH), ("slider_autotests", _autotests_root())):
        head = _git_head(path, "refs/remotes/origin/main" if name == "slider_autotests" else "HEAD")
        sources[name] = {"available": head is not None, "sha": head}
        if head is None:
            gaps.append(f"{name.upper()}_UNAVAILABLE")
    state = "CURRENT" if not gaps else "STALE"
    return {"sources": sources, "state": state, "gaps": gaps}


def _tokens(query: str) -> list[str]:
    return list(dict.fromkeys(match.group(0) for match in _SAFE_TOKEN.finditer(query or "")))


def _open_db() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=2)


def _safe_evidence(value: Any) -> str | None:
    if not isinstance(value, str) or not value.startswith(".reports/") or _SENSITIVE_PATH.search(value):
        return None
    if ".." in value or len(value) > 240:
        return None
    return value


def _fact_item(item_id: str, body: dict[str, Any], content_hash: str, match_reason: str) -> dict[str, Any]:
    source = body.get("payload") if isinstance(body.get("payload"), dict) else body
    candidate = source.get("candidate")
    if not isinstance(candidate, dict):
        candidate = body.get("candidate") if isinstance(body.get("candidate"), dict) else {}
    candidate_sha = None
    for key in ("source_sha", "frontend_sha", "backend_sha"):
        value = candidate.get(key) or source.get(key) or body.get(key)
        if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value):
            candidate_sha = value
            break
    status_raw = (
        source.get("status") or source.get("verdict") or source.get("qa_status")
        or body.get("status") or body.get("verdict") or body.get("qa_status")
    )
    status = status_raw if isinstance(status_raw, str) and status_raw in _SAFE_STATUS else "UNKNOWN"
    kind = source.get("kind") or body.get("kind")
    kind = kind if isinstance(kind, str) and re.fullmatch(r"[a-z][a-z0-9_-]{1,40}", kind) else "fact"
    evidence = _safe_evidence(source.get("evidence_path") or body.get("evidence_path"))
    artifacts = source.get("artifacts") or body.get("artifacts")
    if evidence is None and isinstance(artifacts, list):
        for artifact in artifacts:
            if isinstance(artifact, dict):
                evidence = _safe_evidence(artifact.get("path"))
                if evidence:
                    break
    owner = body.get("owner") or source.get("owner")
    if not (isinstance(owner, str) and _SAFE_OWNER.fullmatch(owner)):
        provenance = source.get("provenance") or body.get("provenance")
        channel = (
            source.get("channel")
            or (provenance.get("channel") if isinstance(provenance, dict) else None)
        )
        owner = channel if isinstance(channel, str) and _SAFE_OWNER.fullmatch(channel) else None
    task_id = source.get("task_id") or body.get("task_id")
    task_id = task_id if isinstance(task_id, int) and 0 < task_id < 10**9 else None
    summary = _clean_text(source.get("summary") or body.get("summary"), 160)
    if not summary:
        summary = f"{kind}:{status}" + (f":{task_id}" if task_id else "")
    return {
        "id": item_id,
        "kind": "fact",
        "summary": summary,
        "status": status,
        "candidate_sha": candidate_sha,
        "source": "slider-context",
        "evidence_path": evidence,
        "sha256": content_hash if re.fullmatch(r"[0-9a-f]{64}", content_hash or "") else None,
        "owner": owner,
        "match_reason": match_reason,
    }


def search_facts(query: str, limit: int = MAX_LIMIT) -> dict[str, Any]:
    limit = max(1, min(int(limit), MAX_LIMIT))
    tokens = _tokens(query)
    gaps: list[str] = []
    if not tokens:
        return {"items": [], "gaps": ["EMPTY_QUERY"], "freshness": freshness()}
    expression = " OR ".join(f'"{token}"' for token in tokens)
    sql = """
        SELECT i.id, c.body, r.content_hash
        FROM content_search cs
        JOIN contents c ON c.hash = cs.hash
        JOIN revisions r ON r.content_hash = c.hash
        JOIN items i ON i.id = r.item_id
        WHERE content_search MATCH ?
        ORDER BY r.created_at DESC
        LIMIT ?
    """
    try:
        with _open_db() as connection:
            rows = connection.execute(sql, (expression, limit * 5)).fetchall()
    except sqlite3.Error as error:
        state = freshness()
        gaps = [f"FACTS_QUERY_FAILED:{type(error).__name__}"]
        if state["state"] != "CURRENT":
            gaps.append("FRESHNESS_STALE")
        return {"items": [], "gaps": gaps, "freshness": state}
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item_id, raw_body, content_hash in rows:
        if item_id in seen or len(items) >= limit:
            continue
        try:
            body = json.loads(raw_body)
        except (TypeError, ValueError):
            continue
        if not isinstance(body, dict):
            continue
        seen.add(item_id)
        items.append(_fact_item(item_id, body, content_hash, "FTS5_MATCH"))
    state = freshness()
    if state["state"] != "CURRENT" and "FRESHNESS_STALE" not in gaps:
        gaps.append("FRESHNESS_STALE")
    return {"items": items, "gaps": gaps, "freshness": state}


def lookup_docs(query: str, limit: int = MAX_LIMIT) -> dict[str, Any]:
    limit = max(1, min(int(limit), MAX_LIMIT))
    tokens = _tokens(query)
    if not tokens:
        return {"items": [], "gaps": ["EMPTY_QUERY"], "freshness": freshness()}
    wanted_id = tokens[0] if _SAFE_ID.fullmatch(tokens[0]) else None
    items: list[dict[str, Any]] = []
    scanned = 0
    for path in sorted(QA_DOCS_PATH.rglob("*.md")):
        if scanned >= MAX_DOCS_FILES or len(items) >= limit:
            break
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")[:MAX_FILE_BYTES]
        except (OSError, ValueError):
            continue
        scanned += 1
        stable_ids = sorted(set(_STABLE_ID_RE.findall(text)))
        matched_id = wanted_id in stable_ids if wanted_id else any(token.lower() in text.lower() for token in tokens)
        if not matched_id:
            continue
        heading = next((line[1:].strip() for line in text.splitlines() if line.startswith("# ")), None)
        digest = _hash_file(path)
        rel = path.relative_to(QA_DOCS_PATH).as_posix() if path.is_relative_to(QA_DOCS_PATH) else path.name
        items.append({
            "id": wanted_id if wanted_id and wanted_id in stable_ids else (stable_ids[0] if stable_ids else digest),
            "kind": "doc",
            "summary": _clean_text(heading) or rel,
            "status": "ACCEPTED",
            "candidate_sha": None,
            "source": "slider-qa-docs",
            "evidence_path": rel,
            "sha256": digest,
            "owner": None,
            "match_reason": "STABLE_ID" if wanted_id else "TEXT_MATCH",
        })
    state = freshness()
    gaps = list(state["gaps"])
    if state["state"] != "CURRENT" and "FRESHNESS_STALE" not in gaps:
        gaps.append("FRESHNESS_STALE")
    if not items:
        gaps.append(GAP_NO_DOCS)
    return {"items": items, "gaps": gaps, "freshness": state}


def _git_grep(root: Path, sha: str, pattern: str) -> list[str]:
    try:
        process = subprocess.run(
            ["git", "-C", str(root), "grep", "-zlF", "-e", pattern, sha, "--", "tests", "config/test_layers.yaml"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if process.returncode not in (0, 1):
        return []
    return [entry.removeprefix(sha + ":") for entry in process.stdout.split("\0") if entry][:MAX_LIMIT * 3]


def catalog_tests(query: str, limit: int = MAX_LIMIT) -> dict[str, Any]:
    limit = max(1, min(int(limit), MAX_LIMIT))
    tokens = _tokens(query)
    if not tokens:
        return {"items": [], "gaps": ["EMPTY_QUERY"], "freshness": freshness()}
    root = _autotests_root()
    state = freshness()
    sha = state["sources"]["slider_autotests"]["sha"]
    if not root or not sha:
        return {"items": [], "gaps": [*state["gaps"], GAP_NO_TESTS, "FRESHNESS_STALE"], "freshness": state}
    items: list[dict[str, Any]] = []
    for token in tokens:
        for rel in _git_grep(root, sha, token):
            if len(items) >= limit:
                break
            try:
                blob = subprocess.check_output(["git", "-C", str(root), "show", f"{sha}:{rel}"],
                                               stderr=subprocess.DEVNULL, timeout=5)
                text = blob[:MAX_FILE_BYTES].decode("utf-8", errors="replace")
            except (OSError, subprocess.SubprocessError):
                continue
            test_names = sorted(set(re.findall(r"def (test_[A-Za-z0-9_]+)\s*\(", text)))
            digest = hashlib.sha256(blob).hexdigest()
            items.append({
                "id": f"{rel}::{test_names[0]}" if test_names else rel,
                "kind": "test",
                "summary": test_names[0] if test_names else rel,
                "status": "CATALOGED",
                "candidate_sha": None,
                "source": "slider-autotests",
                "evidence_path": rel,
                "sha256": digest,
                "owner": None,
                "match_reason": "GIT_GREP_MATCH",
            })
        if len(items) >= limit:
            break
    gaps = list(state["gaps"])
    if state["state"] != "CURRENT" and "FRESHNESS_STALE" not in gaps:
        gaps.append("FRESHNESS_STALE")
    if not items:
        gaps.append(GAP_NO_TESTS)
    return {"items": items, "gaps": gaps, "freshness": state}


def build_bundle(task_id: str, phase: str | None, limit: int = MAX_LIMIT) -> dict[str, Any]:
    if not re.fullmatch(r"\d{1,12}", task_id or ""):
        return {"items": [], "gaps": ["INVALID_TASK_ID"], "freshness": freshness()}
    if phase is not None and phase not in _SAFE_PHASE:
        return {"items": [], "gaps": ["INVALID_PHASE"], "freshness": freshness()}
    try:
        with _open_db() as connection:
            scope = connection.execute(
                "SELECT 1 FROM scopes WHERE id IN (?, ?) LIMIT 1",
                (task_id, f"task:slider-ai:{task_id}"),
            ).fetchone()
    except sqlite3.Error:
        return {"items": [], "gaps": ["CONTEXT_UNAVAILABLE"], "freshness": freshness()}
    if scope is None:
        gaps = ["CONTEXT_SCOPE_MISSING"]
        state = freshness()
        if state["state"] != "CURRENT" and "FRESHNESS_STALE" not in gaps:
            gaps.append("FRESHNESS_STALE")
        return {"items": [], "gaps": gaps, "freshness": state}
    results = [search_facts(task_id, limit), lookup_docs(task_id, limit), catalog_tests(task_id, limit)]
    items = [item for result in results for item in result["items"]][: MAX_LIMIT * 3]
    gaps = sorted({gap for result in results for gap in result["gaps"]})
    return {"items": items, "gaps": gaps, "freshness": results[0]["freshness"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    for name, helper in (("facts", search_facts), ("docs", lookup_docs), ("tests", catalog_tests)):
        command = sub.add_parser(name)
        command.add_argument("query")
        command.add_argument("--limit", type=int, default=MAX_LIMIT)
    bundle = sub.add_parser("bundle")
    bundle.add_argument("task_id")
    bundle.add_argument("--phase", choices=sorted(_SAFE_PHASE))
    bundle.add_argument("--limit", type=int, default=MAX_LIMIT)
    args = parser.parse_args()
    if args.command == "status":
        payload = freshness()
    elif args.command == "bundle":
        payload = build_bundle(args.task_id, args.phase, args.limit)
    else:
        payload = {"facts": search_facts, "docs": lookup_docs, "tests": catalog_tests}[args.command](args.query, args.limit)
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
