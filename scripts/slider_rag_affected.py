"""Кандидаты регресса по двум коммитам без запуска, публикации и изменения checkout."""

from pathlib import Path
import re
import time

import slider_rag as rag
import slider_rag_explore as explore
import slider_rag_impact as impact


COMMIT = {"type": "string", "pattern": "[0-9a-f]{7,40}"}
FIELDS = {**explore.COMMON, "base": COMMIT, "head": COMMIT, "topic": rag.FIELDS["query"],
          "task_id": {"type": "string", "pattern": "[1-9][0-9]{0,11}"}}
ORDER = ("DIRECT", "DEPENDENT", "ADJACENT", "DISCOVERY")


def inventory(root, base, head, gaps):
    raw = rag.git(root, "diff", "--no-ext-diff", "--no-textconv", "-M", "--name-status",
                  "-z", base, head).decode().split("\0")
    parts = iter(raw[:-1])
    changes = {}
    for status in parts:
        old = next(parts)
        path = next(parts) if status.startswith("R") else old
        if not all(explore.safe_path(p) for p in (old, path)):
            gaps.add("FILTERED_PATH")
            continue
        entry = dict(kind="change", path=path, status=status, confidence="EXTRACTED")
        if old != path:
            entry["previous"] = old
        if status.startswith(("R", "D")):
            gaps.add("BASE_DEPENDENCIES_NOT_VERIFIED")
        changes[path] = entry
        if len(changes) == 200 and next(parts, None) is not None:
            gaps.add("INVENTORY_LIMIT")
            break
    return changes


def related_units(editor, head, changes):
    """Совпадение имени в соседнем каталоге указывает, какой unit проверить."""
    files = rag.git(editor, "ls-tree", "-rz", "--name-only", head, "--", "src").decode()
    for name in files.split("\0"):
        if not explore.safe_path(name) or not re.search(r"\.(test|spec)\.[jt]sx?$", name):
            continue
        test = Path(name)
        for path in changes:
            source = Path(path)
            if (path != name and source.suffix in {".js", ".jsx", ".ts", ".tsx"}
                    and not re.search(r"\.(test|spec)\.", path)
                    and test.parent in {source.parent, source.parent / "tests", source.parent / "__tests__"}
                    and test.name.startswith(source.stem + ".")):
                yield dict(group="ADJACENT", kind="unit_candidate", path=name, via=path,
                           basis="SIBLING_NAME", confidence="INFERRED")


def rank(result, changes, gaps):
    rows, linked = [], set()
    for chain in result["chains"]:
        doc = chain["document"]
        if not explore.safe_path(doc):
            gaps.add("FILTERED_PATH")
            continue
        basis = chain["basis"]
        refs = sorted({via["product"][-1]["path"] for via in chain["via"]
                       if explore.safe_path(via["product"][-1]["path"])})
        linked.update(refs)
        case = dict(document=doc, case=chain["case"], line=chain["line"], basis=basis, references=refs)
        # Указание файла в документе относится ко всему документу, а не к каждому сценарию.
        level = "ADJACENT" if chain["via"] else "DISCOVERY"
        rows.append(dict(group=level, kind="scenario", **case, confidence="INFERRED"))
        for test in chain["tests"] + chain["weak_tests"]:
            if not explore.safe_path(test["path"]):
                gaps.add("FILTERED_PATH")
                continue
            explicit = test["kind"] == "documented_test"
            rows.append(dict(group=level if explicit else "DISCOVERY", kind="test", **case,
                             path=test["path"], symbol=test["symbol"], at=test["line"],
                             link="DOCUMENTED" if explicit else "INFERRED", confidence="INFERRED"))
    for path, steps in result["product_paths"].items():
        if not explore.safe_path(path):
            continue
        if path not in changes and any(s["kind"] in ("called_by", "style_import") for s in steps):
            rows.append(dict(group="DEPENDENT", kind="dependency", path=path, via=steps,
                             confidence="EXTRACTED"))
        elif path in changes and len(steps) > 1:
            changes[path]["via"] = steps
    for change in changes.values():
        path = change["path"]
        change["group"] = "DIRECT"
        change["qa_link"] = "DOCUMENT_REFERENCE" if path in linked else "UNKNOWN"
        if path not in linked:
            gaps.add("UNVERIFIED_COVERAGE")
        rows.append(change)
    for route in result["backend"]:
        if all(explore.safe_path(route[k]) for k in ("file", "frontend")):
            rows.append(dict(group="DEPENDENT", kind="http_handler", confidence="EXTRACTED", **route))
    for item in result.get("topic_candidates", []):
        rows.append(dict(group="DISCOVERY", kind="topic", confidence="INFERRED", **item))
    return rows


def local_test_gap(versions, gaps):
    tests = rag.qa._autotests_root()
    if (rag.git(tests, "rev-parse", "HEAD").decode().strip() != versions[rag.TESTS]
            or rag.git(tests, "--no-optional-locks", "status", "--porcelain", "--", "tests")):
        gaps.add("LOCAL_TEST_CHANGES_EXCLUDED")


def affected(args):
    started = time.monotonic()
    explore.validate(args, FIELDS, ["base", "head"])
    editor, registry = explore.editor_paths(args.get("isolated"))
    gaps = set()
    try:
        base, head = [rag.git(editor, "rev-parse", "--verify", args[k] + "^{commit}").decode().strip()
                      for k in ("base", "head")]
        changes = inventory(editor, base, head, gaps)
        if not changes and not gaps:
            return {"items": [], "versions": {"base": base, impact.EDITOR: head}, "gaps": ["EMPTY_DIFF"]}
        topic = args.get("topic") or " ".join(sorted({Path(p).stem.split(".")[0] for p in changes}))
        result = impact.run(None, [base, head], editor, registry=registry, topic=topic,
                            card_query=args.get("task_id"))
        if not result.get("versions"):
            return {"items": [], "gaps": result["gaps"]}
        local_test_gap(result["versions"], gaps)
    except rag.ERRORS + (KeyError, TypeError):
        return {"items": [], "gaps": ["SOURCE_UNAVAILABLE"]}
    gaps.update(result["gaps"])
    gaps.add("CANDIDATES_ONLY")
    rows = rank(result, changes, gaps)
    try:
        rows.extend(related_units(editor, head, changes))
    except rag.ERRORS:
        gaps.add("UNIT_SEARCH_UNAVAILABLE")
    return render(args, result["versions"], rows, changes, gaps, started)


def render(args, versions, rows, changes, gaps, started):
    rows = rows + explore.scip.supplement(args.get("scip"), versions, gaps, changes=changes)
    # В начале каждой группы показываем пример, чтобы длинный diff не скрывал тесты.
    groups = [[row for row in rows if row["group"] == group] for group in ORDER]
    rows = [group[0] for group in groups if group] + [row for group in groups for row in group[1:]]
    mode = args.get("mode", "AUTO")
    if mode == "AUTO":
        mode = "DEEP" if len(rows) > 20 else "STANDARD"
    return explore.page(args, rows, versions, gaps, started, mode)


if __name__ == "__main__":
    explore.cli(affected, FIELDS, ["base", "head"])
