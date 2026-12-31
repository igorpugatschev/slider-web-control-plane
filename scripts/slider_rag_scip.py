"""Отключаемый локальный эксперимент SCIP для генерации и голосового ввода."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import slider_rag as rag
import slider_rag_impact as impact


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools/scip-pilot"
SCOPES = {
    impact.EDITOR: ("src/components/Editor/AiMenu/stages/SlideGeneration",
                    "src/components/Editor/Assistant/AudioRecorder",
                    "src/components/Editor/TemplateChanger",
                    "src/components/Editor/Assistant/api/EditorAPI/controllers",
                    "src/components/Editor/AiMenu/AiDiagram",
                    "src/components/Editor/Modal/ExportPreferencesModal.tsx",
                    "src/components/Editor/SideEditMenu/Options"),
    impact.FLASK: ("libs/presentations", "libs/presentation_ids.py", "libs/api_slider_ai",
                   "libs/decorators/route_rest_presentation"),
    rag.TESTS: ("tests/ui/test_editor_generation_by_template_fill.py", "tests/ui/generation_text.py",
                "tests/ui/test_editor_voice_model.py", "tests/ui/helpers/editor_entry.py"),
}
LIMIT_KIB = 1536 * 1024


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def tree_rss():
    import psutil

    parent = psutil.Process()
    total = parent.memory_info().rss
    for child in parent.children(recursive=True):
        try:
            total += child.memory_info().rss
        except psutil.NoSuchProcess:
            continue
    return total


def run_node(folder, script, *args, samples=None):
    # Не наследуем ключи, npm-настройки, NODE_OPTIONS и окружение продукта.
    env = dict(PATH=f"{ROOT}/.venv/bin:{os.environ['PATH']}", HOME=str(folder),
               TMPDIR=str(folder), NODE_OPTIONS="--max-old-space-size=640", CI="true")
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(["node", str(script), *args], cwd=folder, env=env,
                              stdout=output, stderr=subprocess.DEVNULL) as proc:
            deadline = time.monotonic() + 120
            try:
                while proc.poll() is None:
                    rss = tree_rss()
                    if samples is not None:
                        samples.append(rss)
                    if rss > LIMIT_KIB * 1024:
                        raise ValueError("MEMORY_LIMIT")
                    if time.monotonic() > deadline:
                        raise subprocess.TimeoutExpired("SCIP", 120)
                    try:
                        proc.wait(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        continue
                if proc.returncode:
                    raise subprocess.CalledProcessError(proc.returncode, "SCIP")
            finally:
                if proc.poll() is None:
                    proc.kill()
        output.seek(0)
        return output.read()


def extract(repo, root, sha, folder):
    listing = rag.git(root, "ls-tree", "-rz", sha, "--", *SCOPES[repo])
    files = set()
    for entry in listing.split(b"\0"):
        if not entry.startswith(b"100"):
            continue
        info, name = entry.decode().split("\t", 1)
        if (not re.fullmatch(r"[\w/.-]+\.(?:[jt]sx?|py)", name) or ".." in name.split("/")
                or rag.qa._SENSITIVE_PATH.search(name) or re.search(r"\.(?:test|spec)\.", name)):
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rag.git(root, "cat-file", "blob", info.split()[-1]))
        files.add(name)
    if not files:
        raise ValueError("EMPTY_SCOPE")
    return files


def build(repo, root, sha, *, publish=True):
    started = time.monotonic()
    samples = [tree_rss()]
    cache = ROOT / ".reports/scip"
    cache.mkdir(parents=True, exist_ok=True)
    bins = TOOLS / "node_modules/@sourcegraph"
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        folder = Path(tmp)
        files = extract(repo, root, sha, folder)
        if repo == impact.EDITOR:
            (folder / "package.json").write_text(json.dumps(dict(name="slider-pilot", version="1.0.0")))
            (folder / "tsconfig.json").write_text(json.dumps(dict(compilerOptions=dict(
                allowJs=True, checkJs=True, jsx="preserve", noResolve=True, types=[], skipLibCheck=True),
                include=["src/**/*"])))
            run_node(folder, bins / "scip-typescript/dist/src/main.js", "index", "--no-progress-bar", samples=samples)
        else:
            (folder / "environment.json").write_text("[]")
            run_node(folder, bins / "scip-python/index.js", "index", ".", "--project-name", "slider-pilot",
                     "--project-version", sha, "--environment", "environment.json", samples=samples)
        report = json.loads(run_node(folder, TOOLS / "references.mjs", samples=samples))
        links = [r for r in report["links"] if r["source"]["path"] in files and r["target"]["path"] in files]
        if not links:
            raise ValueError("NO_CROSS_FILE_LINKS")
        packet = dict(schema=1, repo=repo, sha=sha, scope=SCOPES[repo], files=len(files),
                      documents=report["documents"], peak_tree_kib=max(*samples, tree_rss()) // 1024,
                      elapsed_ms=round((time.monotonic()-started)*1000),
                      lock=digest((TOOLS / "package-lock.json").read_bytes()), links=links)
        raw = json.dumps(packet, sort_keys=True, separators=(",", ":")).encode()
        receipt = digest(raw)
        temporary = folder / "verified.json"
        temporary.write_bytes(raw)
        destination = cache / f"{receipt}.json"
        if publish:
            temporary.replace(destination)
        return dict(packet, links=len(links) if publish else links, receipt=receipt)


def lookup(receipt, versions):
    if not re.fullmatch("[0-9a-f]{64}", receipt):
        raise ValueError("INVALID_RECEIPT")
    path = ROOT / ".reports/scip" / f"{receipt}.json"
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("UNSAFE_INDEX")
    raw = path.read_bytes()
    if digest(raw) != receipt:
        raise ValueError("HASH_MISMATCH")
    packet = json.loads(raw)
    repo = packet["repo"]
    if (packet["schema"] != 1 or repo not in SCOPES or packet["sha"] != versions.get(repo)
            or packet["scope"] != list(SCOPES[repo])
            or packet["lock"] != digest((TOOLS / "package-lock.json").read_bytes())):
        raise ValueError("STALE_INDEX")
    return [dict(kind="scip_reference", repository=repo, confidence="COMPILER_VERIFIED", **r)
            for r in packet["links"]]


def select(links, gaps, *, symbol=None, changes=None):
    if symbol is not None:
        selected = [r for r in links if r["target"]["name"] == symbol.removesuffix("()")]
        if len({(r["target"]["path"], r["target"]["line"]) for r in selected}) > 1:
            gaps.add("SCIP_AMBIGUOUS_DEFINITION")
    else:
        selected = [dict(r, group="DEPENDENT") for r in links if r["repository"] == impact.EDITOR
                    and r["target"]["path"] in changes]
    if not selected:
        gaps.add("SCIP_NO_MATCH")
    return selected


def supplement(receipt, versions, gaps, *, symbol=None, changes=None):
    if not receipt:
        return []
    gaps.add("SCIP_PARTIAL_SCOPE")
    try:
        return select(lookup(receipt, versions), gaps, symbol=symbol, changes=changes)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        gaps.add("SCIP_UNAVAILABLE")
        return []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", choices=SCOPES)
    parser.add_argument("sha")
    options = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{40}", options.sha):
        parser.error("Требуется полный SHA")
    source = rag.qa._autotests_root() if options.repository == rag.TESTS else impact.ROOT.parent / options.repository
    if not source or not source.is_dir():
        parser.error("Нет локального репозитория")
    try:
        print(json.dumps(build(options.repository, source, options.sha)))
    except rag.ERRORS as error:
        parser.exit(1, f"SCIP_UNAVAILABLE: {type(error).__name__}\n")
