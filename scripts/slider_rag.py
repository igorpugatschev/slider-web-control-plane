"""Локальный поиск проверяемых указателей по опубликованным снимкам Slider AI."""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock

import qa_knowledge_query as qa


SCHEMA = 2
DOCS, TESTS = "slider-qa-docs", "slider-autotests"
IDENT = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+-\d+(?![\w-])")
NODE = re.compile(r"\b(tests/[\w/.-]+\.py)(?:::(test_\w+)(\[[^\]\n]{1,120}\])?)?")
SHA = re.compile(r"\b[0-9a-f]{8,40}\b")
FIELDS = {
    "format": {"enum": ["full", "compact"]},
    "query": {"type": "string", "minLength": 1, "maxLength": 500},
    "project": {"enum": ["slider-ai"]},
    "mode": {"enum": ["AUTO", "FAST", "STANDARD", "DEEP"]},
    "phase": {"enum": sorted(qa._SAFE_PHASE)},
    "repository": {"enum": [DOCS, TESTS]},
    "sha": {"type": "string", "pattern": "^[a-f0-9]{40}$"},
    "scope": {"type": "string", "maxLength": 128},
    "task_id": {"type": "string", "pattern": "^[0-9]+$"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    "budget": {"type": "integer", "minimum": 1, "maximum": 64000},
}


SYNONYMS = (("гарнитур", "шрифт"), ("подложк", "фон"), ("фотогра", "изображ", "картинк"),
            ("наклон", "повернут"), ("надпис", "текст"), ("встраив", "внедрен"))


def words(text):
    tokens = set(re.findall(r"\w{3,}", text.casefold().replace("ё", "е")))
    for group in SYNONYMS:
        if any(token.startswith(group) for token in tokens):
            tokens.add(group[0])
    return frozenset(tokens)


@dataclass(frozen=True)
class Entry:
    path: str
    start: int
    end: int
    blob: str
    kind: str
    ids: tuple
    tokens: frozenset
    links: tuple = ()
    versions: tuple = ()


def parse(path, blob, body):
    if path.endswith(".py"):
        for node in ast.walk(ast.parse(body)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                yield Entry(path, node.lineno, node.end_lineno, blob, "function",
                            (node.name,), words(node.name.replace("_", " ")))
        return
    for entry, _ in document_fragments(path, blob, body):
        yield entry


def document_fragments(path, blob, body):
    """Один и тот же текст для лексического и экспериментального векторного индекса."""
    status = re.search(r"(?m)^freshness_status:\s*(\S+)", body)
    if not status or status[1] != "accepted":
        return
    lines = body.splitlines()
    title = section = header = ""
    section_ids = ()
    scenario_start = 0
    scenario_level = 0
    i = 0
    while i < len(lines):
        start = i
        line = lines[i]
        i += 1
        if not line.strip():
            header = ""
            continue
        if line.startswith("#"):
            section = line
            level = len(line) - len(line.lstrip("#"))
            if level <= scenario_level or IDENT.search(line):
                section_ids = tuple(IDENT.findall(line))
                scenario_level = level
                scenario_start = start + 1
            header = ""
            if line.startswith("# "):
                title = line
        elif line.startswith("|"):
            if not header and i < len(lines) and re.fullmatch(r"[| :\-]+", lines[i]):
                header = line
                continue
            if re.fullmatch(r"[| :\-]+", line):
                continue
        else:
            while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "|")):
                i += 1
        text = "\n".join(lines[start:i])
        ids = tuple(dict.fromkeys(IDENT.findall(text))) or section_ids
        kind = "scenario" if path.startswith("docs/test-cases/") else "reference"
        fragment = " ".join((title, section, header, text))
        yield Entry(path, scenario_start if section_ids else start + 1, i, blob, kind, ids,
                    words(fragment), tuple(NODE.findall(text)),
                    tuple(v for v in SHA.findall(text) if not v.isdigit())), fragment


def git(root, *args, data=None):
    return subprocess.run(["git", "--no-lazy-fetch", "-C", str(root), *args], input=data,
                          capture_output=True, check=True, timeout=15).stdout


def revision(root):
    if not root or not root.is_dir():
        raise FileNotFoundError
    return git(root, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}").decode().strip()


_snapshots = {}
_locks = {DOCS: Lock(), TESTS: Lock()}


def snapshot(repo, root, sha):
    """Публикуем целый снимок; при переименовании меняется локатор."""
    with _locks[repo]:
        key = (SCHEMA, root, sha)
        previous, old = _snapshots.get(repo, (None, {}))
        if previous == key:
            return old
        if not previous or previous[:2] != key[:2]:
            old = {}
        folder, suffix = ("docs", ".md") if repo == DOCS else ("tests", ".py")
        tree = {}
        for record in git(root, "ls-tree", "-rz", sha, folder).split(b"\0"):
            if record.startswith(b"100"):
                meta, path = record.decode().split("\t", 1)
                if path.endswith(suffix) and not qa._SENSITIVE_PATH.search(path):
                    tree[path] = meta.split()[-1]
        changed = [p for p, blob in tree.items() if (p, blob) not in old]
        stream = io.BytesIO(git(root, "cat-file", "--batch",
                                data="".join(tree[p] + "\n" for p in changed).encode()))
        current = {(p, b): old[p, b] for p, b in tree.items() if (p, b) in old}
        for path in changed:
            blob, kind, size = stream.readline().decode().split()
            body = stream.read(int(size))
            if (blob != tree[path] or kind != "blob" or stream.read(1) != b"\n"
                    or hashlib.sha1(b"blob " + size.encode() + b"\0" + body).hexdigest() != blob):
                raise ValueError("Некорректный объект Git")
            current[path, blob] = tuple(parse(path, blob, body.decode()))
        _snapshots[repo] = key, current
        return current


def route(query, mode, context):
    if mode != "AUTO":
        return mode, "explicit"
    if re.search("регресс|конфликт|изменени|верси|влияни", query, re.I):
        return "DEEP", "impact"
    if not context and (IDENT.fullmatch(query) or query.isdigit() or query.startswith(("docs/", "tests/", "test_"))):
        return "FAST", "exact"
    return "STANDARD", "coverage" if context else "text"


def rank(index, query, mode):
    terms = words(query) - {"как", "что", "для", "при", "где", "или", "это", "через"}
    ids = set(IDENT.findall(query))
    hits = []
    for entries in index.values():
        for row in entries:
            if ids:
                score = 1000 * len(ids.intersection(row.ids))
            elif query == row.path or query in row.ids or (row.kind == "function" and
                    query.split("[", 1)[0] == f"{row.path}::{row.ids[0]}"):
                score = 1000
            elif query.isdigit():
                score = 1000 if query in row.tokens else 0
            elif mode == "FAST" or query.startswith(("docs/", "tests/", "test_")):
                continue
            else:
                score = 10 * len(terms & row.tokens)
                score += 4 * sum(any(t.startswith(w[:5]) for t in row.tokens)
                                 for w in terms - row.tokens if len(w) >= 5)
            if mode == "DEEP" and any(query.startswith(v) or v.startswith(query) for v in row.versions):
                score = 1000
            if score:
                hits.append((score, row))
    return hits


def pointer(row, sha, reason):
    repo = TESTS if row.kind == "function" else DOCS
    return dict(id=row.ids[0] if row.ids else f"{sha}:{row.path}:{row.start}",
                ids=row.ids, type=row.kind, role="coverage" if repo == TESTS else "expected",
                repository=repo, path=row.path, lines=[row.start, row.end], version=sha,
                fingerprint=row.blob, reason=reason, freshness="CURRENT", historical_refs=row.versions)


def scoped(scope, query, task):
    if scope != os.getenv("SLIDER_RAG_SCOPE"):
        return [], ["SCOPE_DENIED"]
    with closing(qa._open_db()) as db:
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM retired_scopes WHERE scope_id=?", (scope,)).fetchone():
            return [], ["SCOPE_DENIED"]
        if not db.execute("SELECT 1 FROM scopes WHERE id=?", (scope,)).fetchone():
            return [], ["SCOPE_NOT_FOUND"]
        phrase = '"' + query.replace('"', '""') + '"'
        if task:
            phrase += f' AND "{task}"'
        rows = db.execute("""
            SELECT i.id, r.ordinal, r.content_hash FROM content_search
            JOIN revisions AS r ON r.content_hash=content_search.hash
            JOIN items AS i ON i.id=r.item_id AND i.current_revision=r.ordinal
            JOIN scope_items AS s ON s.item_id=i.id
            WHERE s.scope_id=? AND content_search MATCH ?
            AND NOT EXISTS (SELECT 1 FROM item_tombstones WHERE item_id=i.id)
            ORDER BY i.id LIMIT 21
        """, (scope, phrase)).fetchall()
    safe = [(item, ordinal, digest) for item, ordinal, digest in rows
            if re.fullmatch(r"[\w:./-]{1,240}", item) and not qa._SENSITIVE_PATH.search(item)]
    gaps = ["UNSAFE_POINTER"] if len(safe) != len(rows) else []
    return [dict(id=item, type="revision", role="history", path=f"slider-context:{item}",
                 version=ordinal, fingerprint=digest, reason="scope_phrase", freshness="CURRENT")
            for item, ordinal, digest in safe], gaps if rows else ["NO_SCOPED_FACTS"]


ERRORS = (OSError, ValueError, SyntaxError, subprocess.SubprocessError, sqlite3.Error)


def load(repo, root, pin):
    sha = revision(root)
    if pin and sha != pin:
        return sha, None
    return sha, snapshot(repo, root, sha)


@lru_cache(maxsize=32)
def candidates(key, query, mode, context, phase, task):
    indexes = {}
    versions = {}
    for repo, version in key:
        active, index = _snapshots[repo]
        if active != version:
            raise ValueError("Снимок изменён")
        versions[repo] = version[-1]
        indexes[repo] = index
    hits = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(rank, index, query, mode) for index in indexes.values()]
        for job in jobs:
            hits.extend(job.result())
    if task and task != query:
        paths = {entry.path for batch in indexes.get(DOCS, {}).values()
                 for entry in batch if task in entry.tokens}
        hits = [(score, row) for score, row in hits if row.path in paths]
    hits.sort(key=lambda pair: (-pair[0], pair[1].kind == "reference", pair[1].path,
                                pair[1].start, -pair[1].end))
    files = {path: batch for (path, _), batch in indexes.get(TESTS, {}).items()}
    functions = {(r.path, r.ids[0]): r for batch in files.values() for r in batch}
    documents = {path: batch for (path, _), batch in indexes.get(DOCS, {}).items()}
    results, gaps = [], []
    visited = set()
    for score, row in hits:
        repo = TESTS if row.kind == "function" else DOCS
        item = pointer(row, versions[repo], "exact" if score >= 1000 else "lexical")
        if query in row.ids:
            item["id"] = query
        results.append(item)
        if repo == DOCS and mode == "DEEP" and row.path not in visited:
            results.extend(pointer(entry, versions[DOCS], "version_context")
                           for entry in documents[row.path] if entry.versions)
        if not context or TESTS not in indexes or repo != DOCS:
            visited.add(row.path)
            continue
        related = [row]
        if (query.isdigit() or mode == "DEEP") and row.path not in visited:
            visited.add(row.path)
            related = [entry for entry in documents[row.path] if entry.links]
            related.sort(key=lambda entry: not any(name for _, name, _ in entry.links))
        for source in related:
            for path, name, params in source.links:
                target = functions.get((path, name))
                via = {"path": source.path, "lines": [source.start, source.end], "version": versions[DOCS]}
                if target:
                    results.append(dict(pointer(target, versions[TESTS], "document_link"),
                                        via=via, documented_parameters=params or None))
                elif not name and files.get(path):
                    first = files[path][0]
                    results.append(dict(pointer(first, versions[TESTS], "file_only"), via=via,
                                        type="module", id=path, ids=(), lines=None))
                elif name:
                    gaps.append(f"UNRESOLVED_NODE:{item['id']}")
    return results, gaps


def compact(packet):
    """Один путь на файл. Позиции сохраняют порядок даже при чередовании источников."""
    sources = {}
    for rank_index, item in enumerate(packet["items"], 1):
        source = sources.setdefault(item["path"], {
            "path": item["path"], "role": item["role"], "fingerprint": item["fingerprint"],
            "repository": item.get("repository", "slider-context"), "matches": [],
        })
        if "repository" not in item:
            source["version"] = item["version"]
        hit = {"rank": rank_index, "type": item["type"], "reason": item["reason"]}
        if item.get("lines"):
            hit["lines"] = item["lines"]
        if item.get("ids"):
            hit["ids"] = item["ids"]
        if item.get("documented_parameters"):
            hit["documented_parameters"] = item["documented_parameters"]
        if item.get("historical_refs"):
            hit["historical_refs"] = item["historical_refs"]
        if "via" in item:
            hit["via"] = {k: item["via"][k] for k in ("path", "lines")}
        source["matches"].append(hit)
    return {**packet, "format": "compact", "items": list(sources.values())}


def retrieve(operation, args):
    for name, value in args.items():
        if name == "session_id":
            continue
        spec = FIELDS[name]
        if "enum" in spec:
            if value not in spec["enum"]:
                raise ValueError(name)
        elif spec["type"] == "integer":
            if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
                raise ValueError(name)
        elif (not isinstance(value, str) or len(value) > spec.get("maxLength", 500)
              or not re.fullmatch(spec.get("pattern", ".*"), value)):
            raise ValueError(name)
    query = args["query"].strip()
    repository, pin = args.get("repository"), args.get("sha")
    if not query or (pin and not repository) or operation not in ("search", "context"):
        raise ValueError("Недопустимый запрос")
    context = operation == "context"
    mode, reason = route(query, args.get("mode", "AUTO"), context)
    roots = {DOCS: qa.QA_DOCS_PATH, TESTS: qa._autotests_root() if repository != DOCS else None}
    if repository:
        roots = {repository: roots[repository]}
    versions, gaps, key, facts = {}, [], [], []
    scope, task = args.get("scope"), args.get("task_id", query if query.isdigit() else None)
    if (task or scope is not None) and not (scope and scope.strip()):
        gaps.append("SCOPE_NOT_PROVIDED")
        scope = None
    elif scope and repository:
        gaps.append("SCOPE_EXCLUDED_BY_REPOSITORY")
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {repo: pool.submit(load, repo, root, pin) for repo, root in roots.items()}
        history = pool.submit(scoped, scope, query, task) if scope and not repository else None
        for repo, job in jobs.items():
            try:
                sha, index = job.result()
                versions[repo] = sha
                if index is None:
                    gaps.append(f"VERSION_MISMATCH:{repo}")
                else:
                    key.append((repo, (SCHEMA, roots[repo], sha)))
            except ERRORS:
                gaps.append(f"STALE:{repo}")
        if history:
            try:
                facts, missing = history.result()
                gaps.extend(missing)
            except ERRORS:
                gaps.append("CONTEXT_UNAVAILABLE")
    try:
        rows, missing = candidates(tuple(key), query, mode, context, args.get("phase"), task)
        if len({r["path"] for r in rows if r["type"] == "scenario"}) > 1 and mode == "FAST" and reason == "exact":
            mode, reason = "STANDARD", "ambiguous"
            rows, missing = candidates(tuple(key), query, mode, context, args.get("phase"), task)
        gaps.extend(missing)
        if any(revision(roots[r]) != versions[r] for r, _ in key):
            raise ValueError
    except ERRORS:
        rows = []
        gaps.append("SOURCE_CHANGED")
    if context:
        gaps.extend(["IMPLEMENTATION_NOT_READ", "RUN_NOT_VERIFIED"])
    if not rows and not facts:
        gaps.append("NO_EVIDENCE")
        if DOCS in versions and not pin:
            gaps.append(qa.GAP_NO_DOCS)
    selected, rejected, seen = [], [], set()
    remaining = args.get("budget", 16000)
    for item in facts + rows:
        identity = (item["path"], (item.get("lines") or [0])[0], item.get("documented_parameters"))
        if identity in seen:
            continue
        seen.add(identity)
        full = len(selected) >= args.get("limit", 10)
        size = 0 if full else len(json.dumps(item, ensure_ascii=False))
        if full or size > remaining:
            rejected.append(dict(id=item["id"], reason="limit" if full else "budget"))
        else:
            selected.append(deepcopy(item))
            remaining -= size
    conflicts = [gap for gap in gaps if gap.startswith("VERSION_MISMATCH")]
    definitions = {item["path"] for item in rows if item["type"] == "scenario" and query in item["ids"]}
    if len(definitions) > 1:
        conflicts.append({"type": "MULTIPLE_DEFINITIONS", "paths": sorted(definitions)})
    packet = dict(items=selected, selected=[item["id"] for item in selected], rejected=rejected[:20],
                omitted=len(rejected), truncated=bool(rejected), conflicts=conflicts,
                gaps=sorted(set(gaps)), freshness=versions, mode=mode, route_reason=reason, schema=SCHEMA)
    return compact(packet) if args.get("format") == "compact" else packet


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("search", "context"))
    parser.add_argument("query")
    for field, schema in FIELDS.items():
        if field != "query":
            parser.add_argument("--" + field.replace("_", "-"), choices=schema.get("enum"),
                                type=int if schema.get("type") == "integer" else str)
    options = {k: v for k, v in vars(parser.parse_args()).items() if v is not None}
    print(json.dumps(retrieve(options.pop("operation"), options), ensure_ascii=False))
