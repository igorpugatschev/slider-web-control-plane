#!/usr/bin/env python3
"""Стабильный канал контекста задачи: Bitrix, Yandex Wiki и Figma.

Один вход даёт канонический bundle в ignored `.reports/context/<task-id>/`:
описание, чат задачи, вложения, ссылки (с node-id) и артефакты макетов.
Wiki перечитывается при каждом запуске; hash сравнивает текущий ответ с прошлым.
Bitrix/Figma переиспользуют локальный cache до `--refresh`.

Каналы: Bitrix — HTTP API с сохранённой сессией; Wiki — read-only REST; Figma —
сначала REST (если есть `figma_token`), иначе браузер. Каждый источник отдаёт
typed gap, а не пустой результат.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlsplit

try:
    from scripts.linked_context import parse_yandex_wiki_url, yandex_wiki_slug
except ModuleNotFoundError:
    from linked_context import parse_yandex_wiki_url, yandex_wiki_slug


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ".reports/context"
BITRIX_SCRIPT = ROOT / "scripts/bitrix-task-read.py"
FIGMA_SCRIPT = ROOT / "scripts/figma_read.py"
CHAT_SCRIPT = ROOT / "scripts/bitrix_chat_read.py"
WIKI_SCRIPT = ROOT / "scripts/yandex_wiki_read.py"
TASK_ID_PATTERN = re.compile(r"/tasks/task/view/(\d+)")
NODE_ID_PATTERN = re.compile(r"node-id=([0-9]+)-([0-9]+)")


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def fail(kind: str, message: str, **extra: Any) -> NoReturn:
    emit({"ok": False, "typed_gap": kind, "message": message, **extra})
    raise SystemExit(2)


def task_id_from_url(url: str) -> str:
    match = TASK_ID_PATTERN.search(url or "")
    if not match:
        fail("BAD_TASK_URL", "в ссылке нет /tasks/task/view/<id>", url=url)
    return match.group(1)


def canonical_task_entry(entry: str) -> str:
    """Принять URL или чистый числовой ID задачи.

    Числовой ID канонизируется в group-16 URL тем же разрешённым маршрутом,
    что и в bitrix_readonly_intake.resolve_task_id (GET-only allowlist).
    """
    if entry.isdigit():
        if int(entry) < 1:
            fail("BAD_TASK_ID", "ID задачи должен быть положительным целым", value=entry)
        return (
            "https://tracker.example.internal/workgroups/group/16/"
            f"tasks/task/view/{entry}/"
        )
    return entry


def node_id_from_url(url: str) -> str | None:
    match = NODE_ID_PATTERN.search(url or "")
    return f"{match.group(1)}:{match.group(2)}" if match else None


def sha256_file(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def figma_targets(bitrix: dict[str, Any], extra_urls: list[str]) -> list[dict[str, str]]:
    """Ссылки Figma, дедуплицированные по файлу и узлу, без трекинга."""
    urls: list[str] = list(extra_urls)
    for item in bitrix.get("links") or []:
        if isinstance(item, dict) and item.get("kind") == "FIGMA" and item.get("url"):
            urls.append(str(item["url"]))
    targets: dict[str, dict[str, str]] = {}
    for url in urls:
        node_id = node_id_from_url(url)
        parsed = urlsplit(url)
        parts = parsed.path.strip("/").split("/")
        if (not node_id or parsed.hostname not in {"figma.com", "www.figma.com"}
                or len(parts) < 2 or parts[0] not in {"design", "file"}
                or not re.fullmatch(r"[A-Za-z0-9]+", parts[1])):
            continue
        file_key = parts[1]
        source_id = f"figma:{file_key}:{node_id}"
        clean = re.sub(r"[?#].*$", "", url)
        deduped = f"{clean}?node-id={node_id.replace(':', '-')}"
        targets.setdefault(source_id, {"url": deduped, "node_id": node_id,
                                       "file_key": file_key, "source_id": source_id})
    return list(targets.values())


def wiki_targets(bitrix: dict[str, Any]) -> list[dict[str, str]]:
    """Дедуплицировать Wiki links по каноническому URL без query/fragment."""
    targets: dict[str, dict[str, str]] = {}
    for item in bitrix.get("links") or []:
        if not isinstance(item, dict) or item.get("kind") != "YANDEX_WIKI":
            continue
        url = str(item.get("url") or "")
        if not url:
            continue
        canonical = parse_yandex_wiki_url(url).canonical_url
        slug = yandex_wiki_slug(canonical)
        targets.setdefault(canonical, {"url": canonical, "slug": slug})
    return list(targets.values())


def run_json(command: list[str], timeout: int) -> tuple[int, dict[str, Any]]:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    stdout = result.stdout.strip()
    if not stdout:
        return result.returncode, {}
    try:
        return result.returncode, json.loads(stdout)
    except json.JSONDecodeError:
        fail("UNEXPECTED_OUTPUT", "канал вернул не JSON", detail=stdout.splitlines()[-1][:200])


def fetch_bitrix(task_url: str, target: Path, timeout: int) -> tuple[dict[str, Any], dict[str, Any]]:
    result = subprocess.run(
        [
            sys.executable, str(BITRIX_SCRIPT),
            "--task-url", task_url,
            "--output", str(target),
        ],
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode == 0 and target.exists():
        context = json.loads(target.read_text(encoding="utf-8"))
        context = context.get("context", context)
        return context, {"status": "RESOLVED", "channel": "bitrix-rest"}
    typed = re.search(r"\[([A-Z_]{3,})\]", output) or re.search(r"\b(BLOCKED|INCOMPLETE_CONTEXT|AUTH|CONNECTIVITY)\b", output)
    return {}, {
        "status": "BLOCKED",
        "channel": "bitrix-rest",
        "typed_gap": typed.group(1) if typed else "INTAKE_FAILED",
        "detail": output.strip().splitlines()[-1][:200] if output.strip() else "",
    }


def fetch_figma(target: dict[str, str], out_dir: Path, env_path: str, timeout: int) -> dict[str, Any]:
    node_dir = out_dir / "figma" / target["file_key"] / target["node_id"].replace(":", "-")
    node_dir.mkdir(parents=True, exist_ok=True)
    code, payload = run_json(
        [
            sys.executable, str(FIGMA_SCRIPT), "properties", target["url"],
            "--env-path", env_path, "--out-dir", str(node_dir), "--name", "mockup", "--image",
        ],
        timeout,
    )
    if code == 0 and payload.get("ok"):
        return {
            "status": "RESOLVED", "channel": "figma-rest",
            "artifacts": payload.get("artifacts") or [],
            "nodes_in_ledger": payload.get("nodes_in_ledger"),
        }
    rest_gap = payload.get("typed_gap") or "REST_FAILED"
    code, payload = run_json(
        [
            sys.executable, str(FIGMA_SCRIPT), "read", target["url"],
            "--out-dir", str(node_dir), "--name", "mockup", "--dev-mode",
        ],
        timeout,
    )
    if code == 0 and payload.get("ok"):
        return {
            "status": "RESOLVED", "channel": "figma-browser",
            "artifacts": payload.get("artifacts") or [],
            "properties": payload.get("properties_channel"),
            "fallback_from": rest_gap,
        }
    return {
        "status": "BLOCKED", "channel": "figma-browser",
        "typed_gap": payload.get("typed_gap") or rest_gap,
        "detail": (payload.get("message") or "")[:200],
    }


def fetch_wiki(target: dict[str, str], out_dir: Path, env_path: str, timeout: int) -> dict[str, Any]:
    wiki_dir = out_dir / "wiki"
    wiki_dir.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(target["url"].encode("utf-8")).hexdigest()[:16]
    path = wiki_dir / f"{name}.json"
    try:
        result = subprocess.run(
            [sys.executable, str(WIKI_SCRIPT), "--mode", "resolve", "--url", target["url"],
             "--env-path", env_path, "--output", str(path)],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        path.unlink(missing_ok=True)
        return {"status": "BLOCKED", "channel": "yandex-wiki-public-api-v1",
                "typed_gap": "CONNECTIVITY"}
    if result.returncode == 0 and path.exists():
        return {"status": "RESOLVED", "channel": "yandex-wiki-public-api-v1", "path": str(path)}
    path.unlink(missing_ok=True)
    output = (result.stdout or "") + (result.stderr or "")
    typed = re.search(r"\[([A-Z_]{3,})\]", output)
    return {"status": "BLOCKED", "channel": "yandex-wiki-public-api-v1",
            "typed_gap": typed.group(1) if typed else "WIKI_READ_FAILED"}


def diff_sources(previous: dict[str, Any] | None, sources: list[dict[str, Any]]) -> list[str]:
    old = {item["id"]: item.get("sha256") for item in (previous or {}).get("sources", [])}
    changed = []
    for source in sources:
        if old.get(source["id"]) != source.get("sha256"):
            changed.append(source["id"])
    return changed


def chat_targets(extra_chat_urls: list[str]) -> list[dict[str, str]]:
    """Chat-ссылки мессенджера: чат задачи живёт вне страницы задачи."""
    pattern = re.compile(r"IM_TASK=([A-Za-z0-9_]+)")
    targets: dict[str, dict[str, str]] = {}
    for url in extra_chat_urls:
        match = pattern.search(url or "")
        if match:
            targets.setdefault(match.group(1), {"url": url, "chat_id": match.group(1)})
    return list(targets.values())


def discover_chat_target(bitrix: dict[str, Any], extra_chat_urls: list[str]) -> list[dict[str, str]]:
    """Ссылка на чат не нужна: chat id есть в карточке ([data-chat-id])."""
    targets = chat_targets(extra_chat_urls)
    if targets:
        return targets
    chat_id = bitrix.get("chat_id")
    if chat_id:
        value = str(chat_id)
        if not value.startswith("chat"):
            value = f"chat{value}"
        return [{"url": f"https://tracker.example.internal/online/?IM_TASK={value}", "chat_id": value}]
    return []


def fetch_chat(target: dict[str, str], out_dir: Path, timeout: int) -> dict[str, Any]:
    path = out_dir / f"chat-{target['chat_id']}.json"
    code, payload = run_json(
        [
            sys.executable, str(CHAT_SCRIPT), "read", target["url"],
            "--output", str(path),
            "--media-dir", str(out_dir / "media" / target["chat_id"]),
        ],
        timeout,
    )
    if code == 0 and payload.get("ok"):
        return {
            "status": "RESOLVED",
            "channel": "bitrix-messenger",
            "path": str(path),
            "messages_total": payload.get("messages_total"),
            "author_attribution": payload.get("author_attribution"),
            "media_saved": len(payload.get("media_saved") or []),
            "links": [
                link
                for message in payload.get("messages") or []
                for link in (message.get("links") or [])
            ],
        }
    return {
        "status": "BLOCKED",
        "channel": "bitrix-messenger",
        "typed_gap": payload.get("typed_gap") or "CHAT_FAILED",
        "detail": (payload.get("message") or "")[:200],
    }


def bundle_coverage(context: dict[str, Any], chat_results: list[dict[str, Any]],
                    figma_results: list[dict[str, Any]], args: argparse.Namespace) -> dict[str, str]:
    links = [item for item in context.get("links") or [] if isinstance(item, dict)]
    chat_urls = list(args.chat_url) + [item.get("url") or "" for item in links]
    expected_chats = {item["chat_id"] for item in chat_targets(chat_urls)}
    collected_chats = {item["target"]["chat_id"] for item in chat_results}
    design_urls = list(args.figma_url) + [item.get("url") or "" for item in links if item.get("kind") == "FIGMA"]
    unsupported_design = any(not figma_targets({}, [url]) for url in design_urls)
    if (context.get("attachments_status") == "incomplete_task_files" or unsupported_design
            or not expected_chats.issubset(collected_chats)):
        discovery = "INCOMPLETE"
    elif (context.get("authenticated") is True and context.get("chat_status") == "complete"
          and context.get("attachments_status") == "complete"):
        discovery = "COMPLETE"
    else:
        discovery = "UNKNOWN"
    file_ids = context.get("task_file_ids") or (context.get("task_fields") or {}).get("fileIds")
    attachments = ("NOT_READ" if context.get("attachments") or file_ids
                   else "EVIDENCED_EMPTY" if discovery == "COMPLETE" else "UNKNOWN")
    result = {"discovery": discovery, "attachments": attachments}
    if figma_results:
        # Legacy properties сохраняет ограниченный ledger, а не полный документ узла.
        result["designs"] = "PARTIAL"
    return result


def command_fetch(args: argparse.Namespace) -> int:
    args.task_url = canonical_task_entry(args.task_url)
    task_id = task_id_from_url(args.task_url)
    out_dir = Path(args.out_dir) / task_id
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    previous_times = {
        source["id"]: source.get("retrieved_at")
        for source in (previous or {}).get("sources", [])
    }

    bitrix_path = out_dir / "bitrix.json"
    changed = []
    bitrix_sha = sha256_file(bitrix_path)
    if args.refresh or bitrix_sha is None:
        context, bitrix_state = fetch_bitrix(args.task_url, bitrix_path, args.timeout)
        bitrix_sha = sha256_file(bitrix_path)
        if not context:
            emit({"ok": False, "task_id": task_id, "bitrix": bitrix_state, "out_dir": str(out_dir)})
            return 2
    else:
        context = json.loads(bitrix_path.read_text(encoding="utf-8"))
        context = context.get("context", context)
        bitrix_state = {"status": "RESOLVED", "channel": "bitrix-rest", "cached": True}

    chat_results = []
    if context.get("transport") == "BITRIX_HTTP_API" and context.get("chat_status") == "complete":
        chat_id = str(context.get("chat_id") or "unknown")
        chat_results.append({
            "target": {"chat_id": f"chat{chat_id}"},
            "status": "RESOLVED",
            "channel": "bitrix-rest-embedded",
            "messages_total": len(context.get("messages") or []),
            "author_attribution": "partial",
            "media_saved": 0,
            "links": [item.get("url") for item in context.get("links") or [] if item.get("url")],
            "embedded": True,
        })
    else:
        for target in discover_chat_target(context, args.chat_url):
            result = fetch_chat(target, out_dir, args.timeout)
            chat_results.append({"target": target, **result})
    chat_links = [link for result in chat_results for link in (result.get("links") or [])]
    context.setdefault("links", [])
    existing_urls = {item.get("url") for item in context["links"] if isinstance(item, dict)}
    for link in chat_links:
        if link not in existing_urls:
            kind = ("FIGMA" if "figma.com" in link else
                    "YANDEX_WIKI" if "wiki.example.internal" in link else "OTHER")
            context["links"].append({"kind": kind,
                                     "url": link, "host": "", "provenance": ["chat"]})

    wiki_results = []
    for target in wiki_targets(context):
        wiki_results.append({"target": target, **fetch_wiki(target, out_dir, args.env_path, args.timeout)})

    figma_results = []
    for target in figma_targets(context, args.figma_url):
        if not args.refresh:
            cached = next(
                (item for item in (previous or {}).get("sources", [])
                 if item.get("id") == target["source_id"] and item.get("status") == "RESOLVED"),
                None,
            )
            if cached:
                figma_results.append({"target": target, **cached, "cached": True})
                continue
        result = fetch_figma(target, out_dir, args.env_path, args.timeout)
        figma_results.append({"target": target, **result})

    sources = [
        {
            "id": "bitrix:card",
            "kind": "BITRIX_CARD",
            "status": bitrix_state["status"],
            "channel": bitrix_state["channel"],
            "sha256": bitrix_sha,
            "path": str(bitrix_path) if bitrix_path.exists() else None,
            "retrieved_at": (previous_times.get("bitrix:card") if bitrix_state.get("cached")
                             else datetime.now(UTC).isoformat()),
            "typed_gap": bitrix_state.get("typed_gap"),
        }
    ]
    for result in chat_results:
        sources.append({
            "id": f"chat:{result['target']['chat_id']}",
            "kind": "BITRIX_CHAT",
            "status": result.get("status"),
            "channel": result.get("channel"),
            "sha256": (bitrix_sha if result.get("embedded") else
                       sha256_file(Path(result["path"])) if result.get("path") else None),
            "path": (str(bitrix_path) if result.get("embedded") else result.get("path")),
            "retrieved_at": (previous_times.get(f"chat:{result['target']['chat_id']}")
                             if result.get("embedded") and bitrix_state.get("cached")
                             else datetime.now(UTC).isoformat()),
            "typed_gap": result.get("typed_gap"),
        })
    for result in wiki_results:
        path = result.get("path")
        sources.append({
            "id": f"wiki:{result['target']['slug']}",
            "kind": "YANDEX_WIKI_REQUIREMENT",
            "url": result["target"]["url"],
            "status": result["status"],
            "channel": result["channel"],
            "sha256": sha256_file(Path(path)) if path else None,
            "path": path,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "typed_gap": result.get("typed_gap"),
        })
    for result in figma_results:
        artifacts = result.get("artifacts") or []
        sources.append({
            "id": result["target"]["source_id"],
            "url": result["target"]["url"],
            "file_key": result["target"]["file_key"],
            "kind": "FIGMA_DESIGN",
            "status": result.get("status"),
            "channel": result.get("channel"),
            "sha256": (result.get("sha256") if result.get("cached") else
                       sha256_file(Path(artifacts[0])) if artifacts else None),
            "path": result.get("path") if result.get("cached") else artifacts[0] if artifacts else None,
            "retrieved_at": (result.get("retrieved_at") if result.get("cached")
                             else datetime.now(UTC).isoformat()),
            "typed_gap": result.get("typed_gap"),
        })

    cached_ids = {result["target"]["source_id"] for result in figma_results if result.get("cached")}
    if bitrix_state.get("cached"):
        cached_ids.add("bitrix:card")
        cached_ids.update(f"chat:{result['target']['chat_id']}" for result in chat_results if result.get("embedded"))
    previous_sources = {source["id"]: source for source in (previous or {}).get("sources", [])}
    for source in sources:
        if source["id"] in cached_ids:
            previous_source = previous_sources.get(source["id"], {})
            expected_hash = previous_source.get("sha256")
            actual_hash = sha256_file(Path(source["path"])) if source.get("path") else None
            verified_cache = expected_hash and expected_hash == source.get("sha256") == actual_hash
            source["last_successful_check"] = previous_source.get("last_successful_check") if verified_cache else None
            if expected_hash and not verified_cache:
                source["typed_gap"] = "CACHE_ARTIFACT_CHANGED"
        else:
            source["last_successful_check"] = (source["retrieved_at"] if source["status"] == "RESOLVED"
                                                and not source.get("typed_gap") else None)
    changed = diff_sources(previous, sources)
    manifest = {
        "schema_version": 1,
        "task_id": task_id,
        "task_url": args.task_url,
        "generated_at": datetime.now(UTC).isoformat(),
        "sources": sources,
        "changed_sources": changed,
        "gaps": [s["id"] + ":" + s["typed_gap"] for s in sources if s.get("typed_gap")],
        "coverage": bundle_coverage(context, chat_results, figma_results, args),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    emit({
        "ok": True,
        "task_id": task_id,
        "out_dir": str(out_dir),
        "manifest": str(manifest_path),
        "changed_sources": changed,
        "bitrix": {
            "title": context.get("title"),
            "description_chars": len(context.get("description") or ""),
            "chat_status": context.get("chat_status"),
            "chat_id": context.get("chat_id"),
            "messages": len(context.get("messages") or []),
            "attachments": len(context.get("attachments") or []),
            "links_total": len(context.get("links") or []),
            "figma_targets": len(figma_targets(context, args.figma_url)),
            "wiki_targets": len(wiki_results),
        },
        "chat": [
            {"chat_id": r["target"]["chat_id"], "status": r.get("status"),
             "messages_total": r.get("messages_total"),
             "author_attribution": r.get("author_attribution"),
             "typed_gap": r.get("typed_gap")}
            for r in chat_results
        ],
        "figma": [
            {"node_id": r["target"]["node_id"], "status": r.get("status"), "channel": r.get("channel"),
             "typed_gap": r.get("typed_gap"), "cached": bool(r.get("cached"))}
            for r in figma_results
        ],
        "wiki": [
            {"slug": r["target"]["slug"], "status": r["status"],
             "channel": r["channel"], "typed_gap": r.get("typed_gap")}
            for r in wiki_results
        ],
        "gaps": manifest["gaps"],
    })
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Стабильный канал контекста задачи.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    fetch = subparsers.add_parser("fetch", help="собрать контекст карточки и макетов")
    fetch.add_argument("task_url")
    fetch.add_argument("--figma-url", action="append", default=[], help="дополнительная ссылка Figma")
    fetch.add_argument("--chat-url", action="append", default=[],
                       help="ссылка чата задачи: /online/?IM_TASK=chatNNN")
    fetch.add_argument("--out-dir", default=DEFAULT_OUT)
    fetch.add_argument("--env-path", default=".env")
    fetch.add_argument("--refresh", action="store_true", help="перечитать источники")
    fetch.add_argument("--timeout", type=int, default=240)
    fetch.set_defaults(handler=command_fetch)
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
