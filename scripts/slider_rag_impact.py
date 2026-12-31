"""Проверяемые ссылки QA и кандидаты в регресс по точному diff Редактора."""

import argparse
from collections import defaultdict, deque
import hashlib
import json
import posixpath
from pathlib import Path
import re
import subprocess

import slider_rag as rag


ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / ".reports/graphify/workspace/registry.json"
EDITOR = "slider-web-editor"
FLASK = "flask-slider-webeditor"
TASK = re.compile(r"""(?:source_task:\s*["']?|/tasks/task/view/)(\d+)\b""")
TASK_IN_TEXT = re.compile(r"(?i)(?:bitrix|карточк[а-я]*|задач[а-я]*|task/view/)\D{0,12}(\d{4,})")
SUBJECT = re.compile(r"^(?:Merge branch 't_(\d+)' into 'stage'|(\d{4,})\s+\w+.*)$")
SECTION = re.compile(r"^(#{1,6})\s+")
SOURCE = re.compile(r"`(src/[\w./-]+\.(?:[jt]sx?|s?css))(?::\d+(?:–\d+)?)?`")
STYLE_IMPORT = re.compile(r"""^\s*import\s+(?:[\w*{}, \t]+\s+from\s+)?['"](\.{1,2}/[\w./-]+\.s?css)['"]""")
CATALOG = re.compile(r"^\s*-\s+(requirement_id|test_case_id|automation):\s*(.+)$")
LIMIT = 40
HTTP = re.compile(r"\.(get|post|put|delete|patch)(?:\(|<)", re.I)
ENDPOINT = re.compile(r"[`'\"](/api/[\w./{}-]*)[`'\"]")


def graph(repo, root, sha, gaps, registry=None):
    """Без точной версии граф недоступен; Git-ссылки проверяются независимо."""
    try:
        records = json.loads((registry or REGISTRY).read_bytes())["repositories"]
        record, = [x for x in records if x["name"] == repo and Path(x["source_root"]) == root.resolve()]
        if record["source_sha"] != sha or record["freshness_status"] != "CURRENT":
            gaps.add(f"GRAPH_VERSION_MISMATCH:{repo}")
            return {}
        raw = Path(record["graph"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["graph_sha256"]:
            gaps.add(f"GRAPH_HASH_MISMATCH:{repo}")
            return {}
        if record["extraction_status"] != "COMPLETE":
            gaps.add(f"PARTIAL_EXTRACTION:{repo}")
        if record["dirty"]:
            gaps.add(f"DIRTY_GRAPH:{repo}")
            if repo == EDITOR:
                return {}
        return json.loads(raw)
    except (OSError, KeyError, ValueError, TypeError):
        gaps.add(f"GRAPH_UNAVAILABLE:{repo}")
        return {}


def locations(data):
    return {(n.get("source_file"), n.get("source_location"), n.get("label")): n["id"]
            for n in data.get("nodes", [])}


def sections(body):
    """Связи ограничены одним заголовком TC или одной строкой таблицы."""
    current = None
    legacy = {}
    section_files = set()
    case_table = False
    for line, text in enumerate(body.splitlines(), 1):
        if SECTION.match(text):
            section_files.clear()
        declaration = re.fullmatch(r"Все проверки — в `(?:slider-autotests/)?(tests/[\w./-]+\.py)`\.?", text)
        if declaration:
            section_files.add(declaration[1])
        if not text.startswith("|"):
            case_table = False
        elif re.match(r"^\|\s*Кейс\s*\|.*\|\s*Автотест\s*\|\s*$", text):
            case_table = True
        elif case_table:
            case = text.split("|", 2)[1].strip(" `")
            if rag.IDENT.fullmatch(case) and not case.startswith("TC-"):
                if current:
                    yield current
                    current = None
                cell = text.rstrip().removesuffix("|").rsplit("|", 1)[-1].strip(" `")
                short = re.fullmatch(r"(test_\w+)(\[[^\]\n]{1,120}\])?", cell)
                if short and len(section_files) == 1:
                    cell = next(iter(section_files)) + "::" + cell
                yield dict(case=case, line=line, ids={case: line}, tasks={}, ambiguous=False,
                           catalog_gap=None, links=[(*link, line) for link in rag.NODE.findall(cell)])
                continue
        field = CATALOG.match(text)
        if field:
            key, value = field.groups()
            if key == "automation" and "test_case_id" in legacy:
                ids = {identifier: at for identifier, at in legacy.values()}
                case, at = legacy["test_case_id"]
                yield dict(case=case, line=at, ids=ids, tasks={}, ambiguous=False, catalog_gap=None,
                           links=[(*link, line) for link in rag.NODE.findall(value)])
                legacy.clear()
            elif key != "automation" and re.fullmatch(r"[A-Z][A-Z0-9_-]+", value.strip(" `")):
                if key == "requirement_id":
                    legacy.clear()
                legacy[key] = (value.strip(" `"), line)
            continue
        if text.strip():
            legacy.clear()
        heading = SECTION.match(text)
        ids = rag.IDENT.findall(text)
        cases = [x for x in ids if x.startswith("TC-")]
        if current and heading and (cases or len(heading[1]) <= current["level"]):
            yield current
            current = None
        table = text.startswith("|") and cases
        loose = bool(heading and TASK_IN_TEXT.search(text))
        if (cases and (heading or table)) or loose:
            if current:
                yield current
            current = dict(case=cases[0] if cases else None, line=line,
                           level=len(heading[1]) if heading else 0,
                           ids={}, tasks={m: line for m in TASK_IN_TEXT.findall(text)},
                           links=[], ambiguous=len(set(cases)) > 1, catalog_gap=None)
        if not current:
            continue
        for number in TASK_IN_TEXT.findall(text):
            current["tasks"].setdefault(number, line)
        for item in ids:
            if item.startswith(("REQ-", "SCN-", "TC-")):
                current["ids"].setdefault(item, line)
        if "AUTOMATION_GAP" in text and "не автоматизирован" in text:
            current["catalog_gap"] = line
        for path, name, params in rag.NODE.findall(text):
            current["links"].append((path, name, params, line))
        if table:
            yield current
            current = None
    if current:
        yield current


def changed_files(root, base, head, gaps):
    names = rag.git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z", base, head, "--", "src")
    changes = {}
    for name in names.decode().split("\0"):
        if not name:
            continue
        if not re.fullmatch(r"src/[\w./-]+\.(?:[jt]sx?|s?css)", name) or re.search(r"\.(test|spec)\.", name):
            gaps.add("OUTSIDE_PRODUCT_CODE")
            continue
        if len(changes) >= LIMIT:
            gaps.add("DIFF_LIMIT")
            break
        diff = rag.git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                       "-U0", base, head, "--", name).decode()
        changes[name] = [tuple(map(int, (start, count or 1))) for start, count in
                         re.findall(r"^@@ -[\d,]+ \+(\d+)(?:,(\d+))? @@", diff, re.M)]
        if not changes[name] or any(not size for _, size in changes[name]):
            gaps.add("DELETED_OR_UNMAPPED_LINES")
    return changes


def style_imports(root, sha, styles, paths, gaps):
    """Прямой относительный импорт на проверенном SHA; совпадения имени недостаточно."""
    if not styles:
        return
    try:
        lines = rag.git(root, "grep", "-nI", "-E", r"^[[:space:]]*import.*\.s?css",
                        sha, "--", "src/*.js", "src/*.jsx", "src/*.ts", "src/*.tsx").decode().splitlines()
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1:
            raise
        lines = []
    missing = set(styles)
    for entry in lines:
        _, path, number, text = entry.split(":", 3)
        match = STYLE_IMPORT.match(text)
        if not match or re.search(r"\.(test|spec)\.", path):
            continue
        source = posixpath.normpath(posixpath.join(posixpath.dirname(path), match[1]))
        if source not in styles:
            continue
        if path not in paths and len(paths) >= LIMIT:
            gaps.add("STYLE_LIMIT")
            break
        missing.discard(source)
        paths.setdefault(path, []).append(dict(kind="style_import", path=path, source=source,
                                                line=int(number), sha=sha))
    if missing:
        gaps.add("STYLE_IMPORT_NOT_FOUND")


def impact_paths(data, changes, gaps):
    """Только объявления в добавленных строках; ближайший символ не доказывает связь."""
    paths = {path: [dict(kind="changed_file", path=path, ranges=ranges)]
             for path, ranges in changes.items()}
    nodes = {node["id"]: node for node in data.get("nodes", [])}
    callers = defaultdict(list)
    for edge in data.get("links", []):
        if edge.get("relation") == "calls" and edge.get("confidence") == "EXTRACTED":
            callers[edge["target"]].append(edge)
    queue = deque()
    for key, node in nodes.items():
        path = node.get("source_file")
        loc = re.fullmatch(r"L(\d+)", node.get("source_location") or "")
        if path in changes and node.get("_callable") and loc:
            if any(start <= int(loc[1]) < start+size for start, size in changes[path]):
                queue.append((key, [*paths[path], dict(kind="declaration", id=key, line=int(loc[1]))], 0))
    mapped = {chain[0]["path"] for _, chain, _ in queue}
    if any(not p.endswith((".css", ".scss")) for p in changes.keys() - mapped):
        gaps.add("SYMBOL_MAPPING_INCOMPLETE")
    seen = set()
    while queue:
        key, chain, depth = queue.popleft()
        if key in seen:
            continue
        if len(seen) >= LIMIT or (depth >= 2 and callers[key]):
            gaps.add("TRAVERSAL_LIMIT")
            continue
        seen.add(key)
        if len(callers[key]) > 10:
            gaps.add("NEIGHBOR_LIMIT")
        for edge in callers[key][:10]:
            caller = edge["source"]
            path = nodes.get(caller, {}).get("source_file")
            if not path or path != edge.get("source_file") or not edge.get("source_location"):
                gaps.add("CALL_LOCATION_MISSING")
                continue
            trace = chain + [dict(kind="called_by", id=caller, path=path, at=edge["source_location"])]
            paths.setdefault(path, trace)
            queue.append((caller, trace, depth+1))
    return paths


def pin(root):
    """Flask на stage может не иметь origin/main; версия всегда точный SHA."""
    try:
        return rag.revision(root), "origin/main"
    except subprocess.CalledProcessError:
        return rag.git(root, "rev-parse", "HEAD").decode().strip(), "HEAD"


def http_calls(root, base, head, changes, gaps):
    """Только добавленные строки изменения; шаблонные пути не сопоставляются."""
    calls = []
    for name in changes:
        diff = rag.git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
                       "-U0", base, head, "--", name).decode()
        if "+++ /dev/null" in diff.splitlines():
            gaps.add("DELETED_ENDPOINTS_NOT_RESOLVED")
            continue
        source = rag.git(root, "show", f"{head}:{name}").decode().splitlines()
        line_number = 0
        for line in diff.splitlines():
            hunk = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if hunk:
                line_number = int(hunk[1])
                continue
            if line.startswith("+") and not line.startswith("+++"):
                for path in ENDPOINT.findall(line):
                    method = None
                    for text in reversed(source[max(0, line_number-9):line_number]):
                        found = HTTP.findall(text)
                        if found:
                            method = found[-1].upper()
                            break
                    if "{" in path:
                        gaps.add("DYNAMIC_ENDPOINT")
                    elif not method:
                        gaps.add("ENDPOINT_METHOD_UNKNOWN")
                    elif not any(c[0] == method and c[1] == path for c in calls):
                        calls.append((method, path, name))
                line_number += 1
    return calls[:LIMIT]


def backend_links(root, sha, calls, nodes, gaps):
    """Статическая связь вызова с обработчиком; не доказывает деплой."""
    links = []
    for method, path, frontend in calls:
        proc = subprocess.run(["git", "--no-lazy-fetch", "-C", str(root), "grep", "-n", "-E",
                               rf"\.(route|get|post|put|delete|patch)\(['\"]{re.escape(path)}['\"]",
                               sha, "--", "*.py"], capture_output=True, text=True, timeout=15)
        if proc.returncode not in (0, 1):
            gaps.add("BACKEND_SEARCH_FAILED")
            continue
        matches = []
        for row in proc.stdout.splitlines():
            _, file, line, text = row.split(":", 3)
            allowed = re.findall(r"methods=\[([^\]]*)\]", text)
            decorator = re.search(r"\.(route|get|post|put|delete|patch)\(", text)[1]
            methods = ({m.strip(" '\"") for m in allowed[0].split(",")} if allowed else
                       {"GET"} if decorator == "route" else {decorator.upper()})
            if method not in methods:
                gaps.add("BACKEND_METHOD_MISMATCH")
                continue
            lines = rag.git(root, "show", f"{sha}:{file}").decode().splitlines()
            for offset in range(int(line), len(lines)):
                handler = re.match(r"def (\w+)\(", lines[offset])
                if handler:
                    matches.append((file, offset + 1, handler[1]))
                    break
        if len(matches) > 1:
            gaps.add("AMBIGUOUS_BACKEND_ENDPOINT")
        elif not matches:
            gaps.add("BACKEND_ENDPOINT_NOT_FOUND")
        else:
            file, line, function = matches[0]
            links.append(dict(method=method, path=path, frontend=frontend, file=file, line=line,
                              function=function,
                              graph_id=nodes.get((file, f"L{line}", function+"()")),
                              verified="STATIC"))
            if not links[-1]["graph_id"]:
                gaps.add("BACKEND_GRAPH_NODE_MISSING")
    return links


def terms(text):
    return set(re.findall("[a-z]{3,}", text.lower())) - {
        "the", "for", "and", "from", "test", "editor", "fix", "with", "when", "after",
    }


def resolve(section, functions, test_nodes, gaps, hints=frozenset()):
    found = []
    explicit = {path for path, name, _, _ in section["links"] if name}
    files = {}
    for path, name, params, line in section["links"]:
        if not name:
            if path not in explicit:
                files.setdefault(path, line)
            continue
        matches = functions.get((path, name), [])
        if len(matches) != 1:
            gaps.add(("AMBIGUOUS_TEST:" if matches else "TEST_NOT_FOUND:") + path + "::" + name)
            continue
        row = matches[0]
        node = test_nodes.get((path, f"L{row.start}", name+"()"))
        if not node:
            gaps.add("TEST_GRAPH_NODE_MISSING")
        found.append(dict(kind="documented_test", at=line, path=path, symbol=name,
                          line=row.start, graph_id=node, documented_parameters=params,
                          execution="UNKNOWN"))
        if len(found) >= LIMIT:
            gaps.add("TEST_LIMIT")
            break
    for path, line in files.items():
        candidates = [(name, rows) for (file, name), rows in functions.items() if file == path]
        if not candidates:
            gaps.add("NO_TEST_FUNCTIONS:" + path)
        for name, rows in candidates:
            if len(rows) != 1:
                gaps.add("AMBIGUOUS_TEST:" + path + "::" + name)
                continue
            start = rows[0].start
            found.append(dict(kind="file_candidate", at=line, path=path, symbol=name, line=start,
                              graph_id=test_nodes.get((path, f"L{start}", name+"()")),
                              execution="UNKNOWN"))
    for test in found:
        test["matched_terms"] = sorted(terms(test["symbol"]) & hints)
    found.sort(key=lambda t: (t["kind"] != "documented_test", -len(t["matched_terms"])))
    if len(found) > LIMIT:
        gaps.add("TEST_LIMIT")
    return found[:LIMIT]


def trace(query, paths, docs, functions, doc_nodes, test_nodes, gaps, change_task=None, subject=""):
    chains = []
    for path, body in docs:
        lines = body.splitlines()
        tasks = {task: i for i, text in enumerate(lines, 1)
                 if re.match(r"^\s*(?:- )?source(?:_task)?:", text) for task in TASK.findall(text)}
        refs = [(src, i) for i, text in enumerate(lines, 1) for src in SOURCE.findall(text) if src in paths]
        linked_task = change_task if change_task in tasks else None
        if not query and not refs and not linked_task:
            continue
        for section in sections(body):
            if query and query not in section["ids"] and query not in tasks and query not in section["tasks"]:
                continue
            if section["ambiguous"]:
                gaps.add("AMBIGUOUS_SCENARIO")
                continue
            line = section["line"]
            label = lines[line-1].lstrip("# ").strip()
            node = doc_nodes.get((path, f"L{line}", label))
            if not node:
                gaps.add("DOC_GRAPH_NODE_MISSING")
            tests = resolve(section, functions, test_nodes, gaps, terms(subject))
            if not any(t["kind"] == "documented_test" for t in tests):
                gaps.add("CATALOG_AUTOMATION_GAP" if section["catalog_gap"] else "NO_VERIFIED_TEST_LINK")
            weak = not query and not linked_task
            for test in tests:
                test["strength"] = ("WEAK" if weak else "DIRECT" if test["kind"] == "documented_test"
                                    else "CANDIDATE" if test["matched_terms"] else "WEAK")
            chains.append(dict(document=path, tasks=tasks | section["tasks"], case=section["case"], line=line,
                               ids=section["ids"], graph_id=node, catalog_gap=section["catalog_gap"],
                               basis=("EXPLICIT_ID" if query in section["ids"] else
                                      "TASK_CANDIDATE" if linked_task or query else "FILE_CANDIDATE"),
                               commit_task=linked_task,
                               via=[dict(product=paths[src], document_line=i) for src, i in refs[:10]],
                               tests=[t for t in tests if t["strength"] != "WEAK"],
                               weak_tests=[t for t in tests if t["strength"] == "WEAK"]))
            if len(refs) > 10:
                gaps.add("REFERENCE_LIMIT")
    chains.sort(key=lambda c: (not c["tests"], c["basis"] == "FILE_CANDIDATE",
                               c["tests"][0]["strength"] != "DIRECT" if c["tests"] else True,
                               -len(c["tests"][0]["matched_terms"]) if c["tests"] else 0, -len(c["via"])))
    if len(chains) > LIMIT:
        gaps.add("CHAIN_LIMIT")
    if not chains:
        gaps.add("LINK_NOT_FOUND")
    if len(chains) > 1:
        gaps.add("MULTIPLE_SCENARIOS")
    return chains[:LIMIT]


def commit_task(editor, base, head):
    # В произвольном диапазоне заголовок последнего коммита не описывает весь diff.
    parents, subject = rag.git(editor, "show", "-s", "--format=%P%n%s", head).decode().split("\n", 1)
    match = SUBJECT.fullmatch(subject.strip())
    if match and parents.split()[:1] == [base]:
        return match[1] or match[2], subject.strip()
    return None, ""


def remote_heads(root, branch):
    output = rag.git(root, "ls-remote", "--heads", "origin", "refs/heads/main", branch)
    return {ref: sha for sha, ref in (line.split() for line in output.decode().splitlines())}


def test_tree(root, sha):
    tree = {}
    for record in rag.git(root, "ls-tree", "-rz", sha, "tests").split(b"\0"):
        if record.startswith(b"100"):
            meta, path = record.decode().split("\t", 1)
            if path.endswith(".py") and not rag.qa._SENSITIVE_PATH.search(path):
                tree[path] = meta.split()[-1]
    return tree


def branch_delta(root, main, head):
    """Сравниваем обе стороны с общей базой. Переименование — удаление и добавление."""
    bases = rag.git(root, "merge-base", "--all", main, head).decode().split()
    if len(bases) != 1:
        raise ValueError("Неоднозначная база ветки")
    base = bases[0]
    old, accepted, task = (test_tree(root, sha) for sha in (base, main, head))
    changes, rows = {}, {}
    for path in sorted(old.keys() | task.keys()):
        blob = task.get(path)
        if blob == old.get(path) or blob == accepted.get(path):
            continue
        if accepted.get(path) != old.get(path):
            changes[path] = "CONFLICT"
        elif not blob:
            changes[path] = "DELETED"
        else:
            changes[path] = "MODIFIED" if path in old else "ADDED"
            body = rag.git(root, "cat-file", "blob", blob).decode()
            rows[path] = tuple(rag.parse(path, blob, body))
    return base, changes, rows


def task_overlay(root, main, task_id, gaps):
    branch = f"refs/heads/codex/qa-{task_id}"
    info = dict(branch=branch, main=main, status="STALE", changes={}, candidates=[])
    try:
        heads = remote_heads(root, branch)
        head = heads.get(branch)
        info.update(head=head, remote_main=heads.get("refs/heads/main"))
        if info["remote_main"] != main:
            gaps.add("STALE_MAIN")
            return info, {}
        if not head:
            info["status"] = "MAIN_ONLY"
            return info, {}
        # Не меняем checkout, FETCH_HEAD и локальные указатели веток.
        try:
            rag.git(root, "cat-file", "-e", head + "^{commit}")
        except subprocess.CalledProcessError:
            rag.git(root, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                    "--refmap=", "origin", branch)
        base, changes, rows = branch_delta(root, main, head)
        if heads != remote_heads(root, branch):
            gaps.add("REMOTE_CHANGED")
            return info, {}
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError) as error:
        gaps.add("TASK_INDEX_UNAVAILABLE:" + type(error).__name__)
        return info, {}
    conflicts = [p for p, status in changes.items() if status == "CONFLICT"]
    gaps.update("TASK_CONFLICT:" + p for p in conflicts)
    info.update(base=base, changes=changes, status="CONFLICT" if conflicts else
                "TASK_BRANCH" if changes else "MAIN_ONLY")
    for path, entries in rows.items():
        for row in entries:
            if len(info["candidates"]) == LIMIT:
                gaps.add("TASK_TEST_LIMIT")
                return info, rows
            info["candidates"].append(dict(path=path, symbol=row.ids[0], line=row.start,
                                           origin="TASK_BRANCH", sha=head, strength="CANDIDATE",
                                           execution="UNKNOWN"))
    return info, rows


def reviewed_links(directory, versions, overlay, paths, gaps):
    """Историческая матрица даёт кандидатов задачи, без вывода о прохождении."""
    components = sorted(p for p, steps in paths.items() if any(s["kind"] == "style_import" for s in steps))
    if not components or overlay.get("status") != "TASK_BRANCH":
        return []
    try:
        def load(name):
            return json.loads((directory / name).read_bytes())
        evidence = load("evidence-refs.json")
        package = load("regression_package.json")
        matrix = load("acceptance_review.json")
        if (evidence["candidate"]["frontend_sha"] != versions[EDITOR]
                or evidence["candidate"]["backend_sha"] != versions[FLASK]
                or package["tests_sha"] != overlay["head"]
                or type(matrix["source_revision_id"]) is not int):
            raise ValueError
        nodes = {row["nodeid"] for row in package["checks"].values()}
        functions = {f"{c['path']}::{c['symbol']}" for c in overlay["candidates"]}
        links = []
        for criterion, row in matrix["criteria"].items():
            if not re.fullmatch(r"AC[1-9]\d*", criterion):
                continue
            for check in row["checks"]:
                node = check["nodeid"]
                if node in nodes and node.split("[")[0] in functions and re.fullmatch(
                        r"tests/[\w./-]+\.py::test_\w+(?:\[[\w.,-]+\])?", node):
                    links.append(dict(criterion=criterion, nodeid=node, components=components,
                                      source_revision_id=matrix["source_revision_id"],
                                      strength="TASK_CANDIDATE", execution="UNKNOWN"))
        if len(links) > LIMIT:
            gaps.add("CHAIN_LIMIT")
        return links[:LIMIT]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        gaps.add("REVIEW_UNAVAILABLE_OR_STALE")
        return []


def topic_candidates(topic, groups, sha):
    """До пяти разных файлов с совпадением хотя бы двух терминов. Связь проверяет QA."""
    terms = rag.words(topic.replace("_", " ")) - {"для", "при", "как", "test", "tests"}
    ranked = []
    for rows in groups:
        for row in rows:
            tokens = row.tokens | rag.words(Path(row.path).stem.replace("_", " "))
            hits = terms & tokens
            if len(hits) >= 2:
                ranked.append((len(hits), row))
    result = {}
    for _, row in sorted(ranked, key=lambda pair: (-pair[0], pair[1].path, pair[1].start)):
        if row.path not in result:
            result[row.path] = dict(rag.pointer(row, sha, "TOPIC_MATCH"), role="candidate")
        if len(result) == 5:
            break
    return list(result.values())


def run(query, diff, editor, flask=None, task_id=None, registry=None, topic=None, *, card_query=None):
    gaps = set()
    docs, tests = rag.qa.QA_DOCS_PATH, rag.qa._autotests_root()
    d, t = rag.revision(docs), rag.revision(tests)
    versions = {rag.DOCS: d, rag.TESTS: t}
    doc_nodes = locations(graph(rag.DOCS, docs, d, gaps))
    test_nodes = locations(graph(rag.TESTS, tests, t, gaps))
    paths = {}
    backend = []
    task = None
    subject = ""
    if diff:
        base, head = [rag.git(editor, "rev-parse", "--verify", sha+"^{commit}").decode().strip()
                      for sha in diff]
        versions.update({EDITOR: head, "base": base})
        changes = changed_files(editor, base, head, gaps)
        paths = impact_paths(graph(EDITOR, editor, head, gaps, registry), changes, gaps)
        styles = {p for p in changes if p.endswith((".css", ".scss"))}
        style_imports(editor, head, styles, paths, gaps)
        scripts = {p: lines for p, lines in changes.items() if p not in styles}
        flask = flask or ROOT.parent / FLASK
        try:
            flask_sha, ref = pin(flask)
            versions[FLASK] = flask_sha
            versions["flask_ref"] = ref
        except (OSError, subprocess.SubprocessError):
            gaps.add(f"SOURCE_UNAVAILABLE:{FLASK}")
        if scripts and FLASK in versions:
            backend = backend_links(flask, flask_sha, http_calls(editor, base, head, scripts, gaps),
                                    locations(graph(FLASK, flask, flask_sha, gaps)), gaps)
            if not backend:
                gaps.add("INCOMPLETE_SOURCE_MODEL:flask-slider-webeditor")
        if paths:
            task, subject = commit_task(editor, base, head)
    functions = defaultdict(list)
    files = {p: rows for (p, _), rows in rag.snapshot(rag.TESTS, tests, t).items()}
    extra = {}
    if task_id:
        overlay, updated = task_overlay(tests, t, task_id, gaps)
        extra["task_index"] = overlay
        if task == task_id:
            extra["review_candidates"] = reviewed_links(
                ROOT / ".reports" / f"qa-{task_id}", versions, overlay, paths, gaps)
        for path in overlay["changes"]:
            files.pop(path, None)
        files.update(updated)
        test_nodes = {key: value for key, value in test_nodes.items() if key[0] not in overlay["changes"]}
    for rows in files.values():
        for row in rows:
            functions[row.path, row.ids[0]].append(row)
    bodies = ((path, rag.git(docs, "cat-file", "blob", blob).decode())
              for (path, blob), rows in rag.snapshot(rag.DOCS, docs, d).items()
              if rows and path.startswith("docs/test-cases/"))
    if card_query:
        # Две трассировки одного снимка: Git-объекты и графы читаются один раз.
        bodies = list(bodies)
    chains = trace(query, paths, bodies, functions, doc_nodes, test_nodes, gaps, task, subject)
    if card_query:
        chains.extend(trace(card_query, {}, bodies, functions, doc_nodes, test_nodes, gaps))
    if topic:
        if diff:
            components = sorted({Path(p).stem.split(".")[0] for p in changes if p.startswith("src/")})
            topic += " " + re.sub(r"(?<=[a-z])(?=[A-Z])", " ", " ".join(components))
        accepted = (rows for (path, _), rows in rag.snapshot(rag.DOCS, docs, d).items()
                    if path.startswith("docs/test-cases/"))
        suggestions = topic_candidates(topic, accepted, d) + topic_candidates(topic, files.values(), t)
        for hit in suggestions:
            if task_id and hit["path"] in updated:
                hit.update(version=overlay["head"], origin="TASK_BRANCH")
        extra["topic_candidates"] = suggestions
    if task_id:
        for chain in chains:
            for test in chain["tests"] + chain["weak_tests"]:
                if test["path"] in updated:
                    test.update(origin="TASK_BRANCH", sha=overlay["head"])
                else:
                    test.update(origin="ACCEPTED", sha=t)
    if (d, t) != (rag.revision(docs), rag.revision(tests)):
        return dict(chains=[], gaps=["SOURCE_CHANGED"])
    return dict(versions=versions, query=query, chains=chains, backend=backend, gaps=sorted(gaps),
                regression_candidates_only=bool(diff or task_id), product_paths=paths, **extra)


def reuse_key(args, task_id):
    """Сверяем указатели до чтения документов. Никаких решений о статусе продукта."""
    docs, tests = rag.qa.QA_DOCS_PATH, rag.qa._autotests_root()
    files = [Path(__file__), Path(rag.__file__), Path(rag.qa.__file__), REGISTRY]
    inputs = [args.scope, args.source_version, args.id, args.diff, args.topic, task_id, str(docs), str(tests),
              rag.revision(docs), rag.revision(tests)]
    if args.editor_registry:
        files.append(args.editor_registry)
        inputs.append(str(args.editor_registry.resolve()))
        records = json.loads(args.editor_registry.read_bytes())["repositories"]
        files.extend(Path(r["graph"]) for r in records if r["name"] == EDITOR
                     and Path(r["source_root"]) == args.editor.resolve())
    if args.diff:
        inputs.extend([str(args.editor.resolve()), str(args.flask.resolve()), pin(args.flask)])
        inputs.extend(rag.git(args.editor, "rev-parse", "--verify", x+"^{commit}").decode() for x in args.diff)
    if task_id:
        heads = remote_heads(tests, f"refs/heads/codex/qa-{task_id}")
        if heads.get("refs/heads/main") != rag.revision(tests):
            raise ValueError("STALE_MAIN")
        inputs.append(heads)
        files.extend(ROOT / ".reports" / f"qa-{task_id}" / name for name in
                     ("evidence-refs.json", "regression_package.json", "acceptance_review.json"))
    inputs.extend(hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for p in files)
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    route = parser.add_mutually_exclusive_group(required=True)
    route.add_argument("--id")
    route.add_argument("--diff", nargs=2, metavar=("BASE", "HEAD"))
    parser.add_argument("--task-branch", nargs="?", const="auto", metavar="ID",
                        help="Учесть codex/qa-ID; для номера карточки достаточно --id ID --task-branch")
    parser.add_argument("--editor", type=Path, default=ROOT.parent / EDITOR)
    parser.add_argument("--editor-registry", type=Path, help="Реестр Graphify изолированного Редактора")
    parser.add_argument("--topic", help="Термины требований и компонентов для поиска похожих проверок")
    parser.add_argument("--flask", type=Path, default=ROOT.parent / FLASK)
    parser.add_argument("--scope", help="Область проверки: задача, этап, окружение и сценарии")
    parser.add_argument("--source-version", help="Версия проверенного набора источников")
    parser.add_argument("--reuse", type=Path, help="Ранее сверенная выдача этого CLI")
    parser.add_argument("--confirmed-sha256", help="Зафиксированный при сверке SHA256 выдачи")
    args = parser.parse_args()
    if args.editor_registry and not args.diff:
        parser.error("--editor-registry требует --diff")
    if args.topic is not None and not 1 <= len(args.topic.strip()) <= 500:
        parser.error("Нужно от 1 до 500 символов темы")
    if args.id is not None and not (args.id.isdigit() or rag.IDENT.fullmatch(args.id)
                                    or re.fullmatch(r"[A-Z][A-Z0-9_-]{1,119}", args.id)):
        parser.error("Нужен точный ID требования, сценария, тест-кейса или карточки")
    if args.diff and not all(re.fullmatch("[0-9a-f]{7,40}", x) for x in args.diff):
        parser.error("Нужны два SHA Git")
    task_id = args.id if args.task_branch == "auto" else args.task_branch
    if args.task_branch is not None and (not re.fullmatch("[1-9][0-9]*", task_id or "")
                                         or args.id and args.id.isdigit() and args.id != task_id):
        parser.error("Нужен номер текущей карточки для --task-branch")
    if (bool(args.scope) != bool(args.source_version) or bool(args.reuse) != bool(args.confirmed_sha256)
            or args.scope and (not args.scope.strip() or not args.source_version.strip())
            or args.reuse and not (args.scope and re.fullmatch("[a-f0-9]{64}", args.confirmed_sha256))):
        parser.error("Для повторного использования нужны scope, source-version, reuse и confirmed-sha256")
    try:
        key = reuse_key(args, task_id) if args.scope else None
        if args.reuse and args.reuse.is_file():
            raw = args.reuse.read_bytes()
            if hashlib.sha256(raw).hexdigest() == args.confirmed_sha256:
                try:
                    previous = json.loads(raw)
                except ValueError:
                    previous = None
                if isinstance(previous, dict) and previous.get("reuse_key") == key and previous.get("reuse_status") == "FRESH":
                    print(json.dumps(dict(previous, reuse_status="REUSED"), ensure_ascii=False))
                    return 0
        result = run(args.id, args.diff, args.editor, args.flask, task_id, args.editor_registry, args.topic)
        if key and key == reuse_key(args, task_id) and result.get("versions") and (
                result.get("chains") or result.get("review_candidates")):
            result.update(reuse_key=key, reuse_status="FRESH")
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError, KeyError, TypeError) as error:
        print(json.dumps(dict(chains=[], gaps=["SOURCE_UNAVAILABLE", type(error).__name__])))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
