"""Локальный поиск по графам продукта и опубликованным указателям QA."""

import argparse
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

import slider_rag as rag
import slider_rag_impact as impact
import slider_rag_scip as scip


BUDGETS = {"FAST": 1000, "STANDARD": 3000, "DEEP": 6000}
COMMON = {
    "mode": rag.FIELDS["mode"],
    "budget": {"type": "integer", "minimum": 1000, "maximum": 12000},
    "cursor": {"type": "string", "pattern": r"[0-9a-f]{64}:[1-9][0-9]{0,6}"},
    "isolated": {"type": "string", "pattern": "[1-9][0-9]{0,11}"},
    "scip": {"type": "string", "pattern": "[0-9a-f]{64}"},
    "known": {"type": "string", "pattern": r"[0-9a-f]{64}(,[0-9a-f]{64}){0,39}", "maxLength": 2599},
}
FIELDS = {**COMMON, "query": rag.FIELDS["query"], "scope": rag.FIELDS["scope"],
          "task_id": rag.FIELDS["task_id"], "sha": rag.FIELDS["sha"],
          "depth": {"type": "integer", "minimum": 0, "maximum": 2}}


def validate(args, fields, required):
    if not set(required) <= args.keys() or args.keys() - fields.keys() - {"session_id"}:
        raise ValueError("Недопустимые параметры")
    for name in args.keys() & fields.keys():
        spec, value = fields[name], args[name]
        if "enum" in spec:
            valid = value in spec["enum"]
        elif spec.get("type") == "integer":
            valid = type(value) is int and spec["minimum"] <= value <= spec["maximum"]
        else:
            valid = (isinstance(value, str) and value.strip() and len(value) <= spec.get("maxLength", 500)
                     and re.fullmatch(spec.get("pattern", ".*"), value))
        if not valid:
            raise ValueError(name)


def editor_paths(isolated):
    if not isolated:
        return impact.ROOT.parent / impact.EDITOR, impact.REGISTRY
    folder = impact.ROOT / ".reports" / f"qa-{isolated}"
    editor = folder / impact.EDITOR
    registry = folder / "control/.reports/graphify/workspace/registry.json"
    if any(path.resolve() != path for path in (editor, registry)):
        raise ValueError("Недопустимый путь")
    return editor, registry


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def page(args, rows, versions, gaps, started, mode):
    """Курсор действителен только для того же запроса и того же набора результатов."""
    known = set(args.get("known", "").split(","))
    records = {hashlib.sha256(encode([versions, row]).encode()).hexdigest(): row for row in rows}
    unique = [dict(row, record_hash=h) for h, row in records.items() if h not in known]
    key = {k: v for k, v in args.items() if k not in ("cursor", "session_id")}
    digest = hashlib.sha256(encode([key, versions, sorted(gaps), unique]).encode()).hexdigest()
    offset = 0
    if args.get("cursor"):
        previous, number = args["cursor"].split(":")
        offset = int(number)
        if previous != digest or offset >= len(unique):
            return {"items": [], "gaps": ["STALE_CURSOR"]}
    budget = args.get("budget", BUDGETS[mode])
    result = dict(items=[], versions=versions, gaps=sorted(gaps), mode=mode, reused=len(records)-len(unique),
                  snapshot=digest, total=len(unique), budget=budget, budget_unit="3_chars",
                  elapsed_ms=round((time.monotonic() - started) * 1000))
    remaining = budget * 3 - len(encode(result)) - 150
    if remaining < 0:
        return {"items": [], "gaps": ["BUDGET_TOO_SMALL"], "omitted": len(unique)}
    for row in unique[offset:]:
        remaining -= len(encode(row)) + 1
        if remaining < 0:
            break
        result["items"].append(row)
    end = offset + len(result["items"])
    result["omitted"] = len(unique) - end
    if result["omitted"]:
        if end == offset:
            return {"items": [], "gaps": ["BUDGET_TOO_SMALL"], "omitted": len(unique) - offset}
        result["cursor"] = f"{digest}:{end}"
    return result


def safe_path(path):
    return bool(path and re.fullmatch(r"[\w./-]+", path) and not path.startswith((".", "/"))
                and ".." not in path.split("/") and not rag.qa._SENSITIVE_PATH.search(path))


def neighbors(graph, query, repo, depth, gaps):
    nodes = {n["id"]: n for n in graph.get("nodes", []) if safe_path(n.get("source_file"))
             and re.fullmatch(r"[\w.$:/<>-]{1,300}", n["id"])}
    seeds = sorted(k for k, n in nodes.items() if query in
                   (k, n["source_file"], n.get("label"), (n.get("label") or "").removesuffix("()")))
    if len(seeds) > 1:
        gaps.add(f"MULTIPLE_MATCHES:{repo}")
    if len(seeds) > 20:
        gaps.add("SEED_LIMIT")
    frontier = set(seeds[:20])
    seen = set(frontier)

    def ref(key):
        n = nodes[key]
        return dict(id=key, path=n["source_file"], at=n.get("source_location"))

    rows = [dict(repository=repo, kind="symbol", **ref(k)) for k in seeds[:20]]
    for distance in range(1, depth + 1):
        previous = seen - frontier
        upcoming = set()
        for edge in graph.get("links", []):
            a, b = edge["source"], edge["target"]
            if (a not in nodes or b not in nodes or not (a in frontier or b in frontier)
                    or a in previous or b in previous):
                continue
            if edge.get("relation") not in ("calls", "imports", "extends", "implements", "contains"):
                continue
            rows.append(dict(repository=repo, kind=edge["relation"], source=ref(a), target=ref(b),
                             at=edge.get("source_location"), distance=distance,
                             confidence="EXTRACTED" if edge.get("confidence") == "EXTRACTED" else "INFERRED"))
            upcoming.update((a, b))
            if len(rows) >= 100:
                gaps.add("TRAVERSAL_LIMIT")
                return rows
        frontier = upcoming - seen
        if not frontier:
            break
        seen.update(frontier)
    return rows


def implementation(repo, root, registry, query, depth, pin, versions, gaps):
    sha = rag.git(root, "rev-parse", "HEAD").decode().strip()
    if pin and pin != sha:
        gaps.add(f"VERSION_MISMATCH:{repo}")
        return []
    versions[repo] = sha
    graph = impact.graph(repo, root, sha, gaps, registry)
    rows = neighbors(graph, query, repo, depth, gaps)
    if query.startswith("/") and len(query) > 2:
        try:
            hits = rag.git(root, "grep", "--no-textconv", "-n", "-I", "-F", "-e", query, sha, "--",
                           "*.py", "*.js", "*.jsx", "*.ts", "*.tsx").decode().splitlines()
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
            hits = []
        for hit in hits[:20]:
            _, path, line, _ = hit.split(":", 3)
            if safe_path(path) and line.isdigit():
                rows.append(dict(repository=repo, path=path, at=f"L{line}", kind="endpoint_literal",
                                 confidence="INFERRED"))
        if len(hits) > 20:
            gaps.add("ENDPOINT_LIMIT")
    if rag.git(root, "rev-parse", "HEAD").decode().strip() != sha:
        raise ValueError("SOURCE_CHANGED")
    return rows


def explore(args):
    started = time.monotonic()
    validate(args, FIELDS, ["query"])
    query = args["query"].strip()
    mode = args.get("mode", "AUTO")
    if mode == "AUTO":
        mode = "FAST" if query.startswith(("tests/", "docs/")) else "STANDARD"
    depth = args.get("depth", 2 if mode == "DEEP" else 1)
    editor, registry = editor_paths(args.get("isolated"))
    versions, gaps, code = {}, set(), []
    for repo, root, source, pin in [(impact.EDITOR, editor, registry, args.get("sha")),
                                    (impact.FLASK, impact.ROOT.parent / impact.FLASK, impact.REGISTRY, None)]:
        try:
            code.extend(implementation(repo, root, source, query, depth, pin, versions, gaps))
        except rag.ERRORS + (KeyError, TypeError):
            gaps.add(f"SOURCE_UNAVAILABLE:{repo}")
    if not code:
        gaps.add("NO_IMPLEMENTATION_MATCH")
    options = dict(query=query, mode=mode, limit=20, budget=64000)
    if args.get("scope"):
        options["scope"] = args["scope"]
    qa = rag.retrieve("context", options)
    versions.update(qa["freshness"])
    gaps.update(qa["gaps"])
    if qa["omitted"]:
        gaps.add("QA_LIMIT")
    if qa["conflicts"]:
        gaps.add("QA_CONFLICT")
    rows = qa["items"]
    if code and not args.get("scope") and re.fullmatch(r"[a-zA-Z]\w+", query):
        symbols = [Path(r["path"]).stem for r in code if r["kind"] == "symbol"]
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", " ".join([query, *symbols])).replace("_", " ")
        if len(words.split()) >= 2:
            # Общий префикс start* не связывает startListening со стартовым экраном.
            rows = [row for row in rows if row["reason"] == "exact"]
            for repo, root in ((rag.DOCS, rag.qa.QA_DOCS_PATH), (rag.TESTS, rag.qa._autotests_root())):
                if root and repo in versions and "SOURCE_CHANGED" not in gaps:
                    groups = (items for (path, _), items in rag.snapshot(repo, root, versions[repo]).items()
                              if repo == rag.TESTS or path.startswith("docs/test-cases/"))
                    rows.extend(impact.topic_candidates(words, groups, versions[repo]))
    if args.get("task_id") and args["task_id"] != query:
        task = rag.retrieve("context", {**options, "query": args["task_id"]})
        if task["freshness"] != qa["freshness"]:
            return {"items": [], "gaps": ["SOURCE_CHANGED"]}
        rows = task["items"] + rows
        gaps.update(task["gaps"])
        if task["omitted"]:
            gaps.add("QA_LIMIT")
    for row in rows:
        if row["reason"] == "lexical":
            row["role"] = "candidate"
    extra = scip.supplement(args.get("scip"), versions, gaps, symbol=query)
    # Ссылку на определение и вызов различаем даже при совпадении строки.
    calls = {(r["source"]["path"], r["at"], r["target"]["path"], r["target"]["at"])
             for r in code if r["kind"] == "calls" and r["confidence"] == "EXTRACTED"}
    for link in extra:
        src, dst = link["source"], link["target"]
        link["graph_call_match"] = None
        if any(row["repository"] == link["repository"] for row in code):
            link["graph_call_match"] = (src["path"], f"L{src['line']}", dst["path"], f"L{dst['line']}") in calls
    return page(args, code[:2] + extra[:2] + rows[:2] + code[2:] + extra[2:] + rows[2:],
                versions, gaps, started, mode)


def cli(handler, fields, required):
    parser = argparse.ArgumentParser(description=handler.__module__)
    for name, spec in fields.items():
        parser.add_argument(name if name in required else "--" + name.replace("_", "-"),
                            choices=spec.get("enum"), type=int if spec.get("type") == "integer" else str)
    args = {k: v for k, v in vars(parser.parse_args()).items() if v is not None}
    try:
        print(encode(handler(args)))
    except rag.ERRORS:
        parser.error("Недоступны источники или неверны параметры")


if __name__ == "__main__":
    cli(explore, FIELDS, ["query"])
