#!/usr/bin/env python3
"""Собрать задачу через штатные readers с квитанциями общего хранилища."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import slider_context_mcp as readers
from context_fetch import canonical_task_entry, figma_targets, task_id_from_url, wiki_targets
from slider_context_client import Client
from slider_context_runtime import default_home


def verify_reviewed_media(manifest_path, raw, task_id, task_url, source_revision):
    """Проверить идентичность файлов, просмотр которых подтвердил Controller."""
    if raw.get("attachments_status") not in (None, "complete", "none", "incomplete_task_files"):
        raise ValueError("Неизвестный пробел инвентаря вложений")
    task_files = (raw.get("task_fields") or {}).get("fileIds") or raw.get("task_file_ids") or []
    if raw.get("attachments_status") == "incomplete_task_files" and not task_files:
        raise ValueError("Нет идентификаторов файлов задачи")
    chat_id = str(raw.get("chat_id") or "")
    expected = {("TASK_FILE", str(file_id)) for file_id in task_files}
    for attachment in raw.get("attachments") or []:
        if attachment.get("source") != "CHAT_FILE" or not chat_id.isdecimal():
            raise ValueError("Неизвестный источник вложения")
        expected.add(("CHAT_FILE", str(attachment.get("object_id") or "")))
    if not expected or any(not object_id.isdecimal() for source, object_id in expected):
        raise ValueError("Нет полного набора идентификаторов вложений")

    manifest_data = manifest_path.read_bytes()
    manifest = json.loads(manifest_data)
    if (manifest.get("schema_version") != 1 or str(manifest.get("task_id")) != str(task_id)
            or manifest.get("url") != task_url or not isinstance(manifest.get("files"), list)):
        raise ValueError("Манифест относится к другому источнику")
    root = manifest_path.parent.resolve()
    verified = {}
    for entry in manifest["files"]:
        key = entry.get("source"), str(entry.get("object_id") or "")
        linked_chat = key[0] == "LINKED_CHAT"
        if ((key not in expected and not linked_chat) or key in verified
                or entry.get("status") != "downloaded"
                or key[0] == "CHAT_FILE" and str(entry.get("chat_id")) != chat_id
                or linked_chat and (not key[1].isdecimal()
                                    or not str(entry.get("chat_id") or "").isdecimal())):
            raise ValueError("Манифест не соответствует инвентарю вложений")
        relative = Path(entry["local_path"])
        local = (root / relative).resolve()
        if relative.is_absolute() or not local.is_relative_to(root) or not local.is_file():
            raise ValueError("Файл отсутствует в пакете вложений")
        with local.open("rb") as media:
            digest = hashlib.file_digest(media, "sha256").hexdigest()
        if digest != entry.get("sha256"):
            raise ValueError("Контрольная сумма вложения отличается")
        verified[key] = digest
    if not expected.issubset(verified):
        raise ValueError("Не все вложения найдены в манифесте")
    return {"bitrix_revision_id": source_revision, "manifest_sha256": hashlib.sha256(manifest_data).hexdigest(),
            "files": [{"source": source, "object_id": object_id, "sha256": verified[(source, object_id)]}
                      for source, object_id in sorted(verified)]}


def collect(task_ref, scope_id, session_id, *, reviewed_media_manifest=None):
    if not all(isinstance(value, str) and value.strip() for value in (scope_id, session_id)):
        raise ValueError("Нужны scope_id и session_id")
    url = canonical_task_entry(str(task_ref))
    task_id = task_id_from_url(url)
    collection_id = f"collection:{uuid.uuid4()}"
    client = Client()
    content = {"task_id": task_id, "status": "RUNNING", "sources": [], "gaps": []}
    revision = 0

    def write(action, args):
        return client.send({"action": action, "args": args, "session_id": session_id,
                            "operation_id": str(uuid.uuid4())})["result"]

    def checkpoint():
        nonlocal revision
        result = write("append", {"item_id": collection_id, "content": content,
            "provenance": {"channel": "slider-context-collection", "task_id": task_id},
            "scopes": [scope_id], "expected_revision": revision})
        revision = result["revision"]
        return result

    checkpoint()  # Незавершённый сбор виден другой сессии до первого сетевого запроса.
    try:
        card = readers.tool_bitrix_get_task(url, scope_id=scope_id, session_id=session_id)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        content["status"] = "INCOMPLETE"
        content["gaps"].append("BITRIX_READ_FAILED")
        receipt = checkpoint()
        return {"ok": False, "collection_id": collection_id, **content, "context_receipt": receipt}
    content["sources"].append({"kind": "BITRIX_CARD_AND_CHAT", "receipt": card["context_receipt"]})
    # Только локальный результат канонического reader нужен для обнаружения ссылок.
    # Transport-поля и signed download URL не попадают в сводку коллекции.
    try:
        raw = json.loads(Path(card["path"]).read_text(encoding="utf-8"))
        raw = raw.get("context", raw)
        if not isinstance(raw, dict):
            raise ValueError("Некорректный экспорт карточки")
    except (OSError, ValueError, AttributeError):
        content["status"] = "INCOMPLETE"
        content["gaps"].append("BITRIX_DISCOVERY_FAILED")
        receipt = checkpoint()
        return {"ok": False, "collection_id": collection_id, **content, "context_receipt": receipt}
    if raw.get("attachments") or (raw.get("task_fields") or {}).get("fileIds"):
        content["gaps"].append("ATTACHMENT_CONTENT_NOT_REVIEWED")
    if raw.get("attachments_status") not in (None, "complete", "none"):
        content["gaps"].append("ATTACHMENT_DISCOVERY_INCOMPLETE")
    if reviewed_media_manifest is not None and content["gaps"]:
        try:
            content["attachment_review"] = verify_reviewed_media(
                reviewed_media_manifest, raw, task_id, url, card["context_receipt"]["revision_id"])
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            content["gaps"].append("ATTACHMENT_REVIEW_INVALID")
        else:
            content["gaps"] = [gap for gap in content["gaps"]
                               if gap not in {"ATTACHMENT_CONTENT_NOT_REVIEWED", "ATTACHMENT_DISCOVERY_INCOMPLETE"}]
    checkpoint()
    jobs = []
    for item in raw.get("links") or []:
        if not isinstance(item, dict) or item.get("kind") != "YANDEX_WIKI":
            continue
        try:
            jobs.extend(("YANDEX_WIKI", target["url"], readers.tool_wiki_read_page)
                        for target in wiki_targets({"links": [item]}))
        except (ValueError, RuntimeError):
            content["gaps"].append("WIKI_TARGET_INVALID")
    nodes = figma_targets(raw, [])
    if any(isinstance(item, dict) and item.get("kind") == "FIGMA" for item in raw.get("links") or []):
        content["required_skills"] = ["figma-design-to-code"]
    jobs.extend(("FIGMA_NODE", target["url"], readers.tool_figma_get_node) for target in nodes)
    node_urls = {target["url"].split("?", 1)[0] for target in nodes}
    for item in raw.get("links") or []:
        if not isinstance(item, dict) or item.get("kind") != "FIGMA":
            continue
        parsed = urlsplit(str(item.get("url") or ""))
        clean = f"https://www.figma.com{parsed.path}"
        parts = parsed.path.strip("/").split("/")
        if (parsed.scheme != "https" or parsed.netloc not in {"www.figma.com", "figma.com"}
                or len(parts) < 2
                or parts[0] not in {"file", "design"} or not parts[1].isalnum()):
            content["gaps"].append("FIGMA_TARGET_INVALID")
        elif not figma_targets({}, [item["url"]]) and not any(
                urlsplit(value).path == parsed.path for value in node_urls):
            jobs.append(("FIGMA_FILE", clean, readers.tool_figma_get_file))
    # Независимые источники читаются конкурентно; записи checkpoint последовательны.
    jobs = list({(kind, url): (kind, url, reader) for kind, url, reader in jobs}.values())
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(reader, target, scope_id=scope_id, session_id=session_id,
                               **({"image": True} if kind.startswith("FIGMA") else {})): kind
                   for kind, target, reader in jobs}
        for future in concurrent.futures.as_completed(futures):
            kind = futures[future]
            try:
                result = future.result()
                content["sources"].append({"kind": kind, "receipt": result["context_receipt"]})
            except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError):
                content["gaps"].append(f"{kind}_READ_FAILED")
            checkpoint()
    content["gaps"] = sorted(set(content["gaps"]))
    content["status"] = "INCOMPLETE" if content["gaps"] else "COLLECTED"
    receipt = checkpoint()
    state = client.send({"action": "list_context", "args": {"scope_id": scope_id, "limit": 1}})["result"]["state"]
    snapshot = write("snapshot", {"scope_id": scope_id, "expected_revision": state["scope_revision"]})
    return {"ok": True, "collection_id": collection_id, **content,
            "context_receipt": receipt, "snapshot": snapshot,
            "completeness": "INCOMPLETE" if content["gaps"] else "UNKNOWN"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_ref")
    parser.add_argument("--context-home", type=Path, default=default_home())
    parser.add_argument("--scope", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--reviewed-media-manifest", type=Path,
                        help="Манифест bitrix-media-fetch.py после просмотра всех вложений Controller")
    args = parser.parse_args()
    os.environ["SLIDER_CONTEXT_HOME"] = str(args.context_home)
    print(json.dumps(collect(args.task_ref, args.scope, args.session_id,
                            reviewed_media_manifest=args.reviewed_media_manifest), ensure_ascii=False))


if __name__ == "__main__":
    main()
