#!/usr/bin/env python3
"""Прямой read-only HTTP reader карточки и чата Slider AI Bitrix24."""

from __future__ import annotations

import argparse
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from playwright.sync_api import APIRequestContext, Error as PlaywrightError, sync_playwright

from bitrix_readonly_intake import (
    DEFAULT_STATE_PATH,
    BitrixIntakeError,
    build_task_source_manifest,
    compare_task_source_manifests,
    extract_links_from_task_context,
    parse_task_url,
    resolve_task_id,
    validate_task_context,
)

PORTAL = "https://tracker.example.internal"
AJAX = f"{PORTAL}/bitrix/services/main/ajax.php?action="


class BitrixRestError(BitrixIntakeError):
    """Typed REST-channel failure without secret payload."""


class BitrixRestSession:
    def __init__(self, request: APIRequestContext, *, referer: str) -> None:
        self.request = request
        self.referer = referer
        self.csrf: str | None = None

    def _headers(self, *, form: bool = False) -> dict[str, str]:
        headers = {"Referer": self.referer, "X-Requested-With": "XMLHttpRequest"}
        if self.csrf:
            headers["X-Bitrix-Csrf-Token"] = self.csrf
        if form:
            headers.update({"BX-Ajax": "true", "X-Bitrix-Site-Id": "s1"})
        return headers

    def _remember_csrf(self, response: Any) -> None:
        refreshed = response.headers.get("x-bitrix-new-csrf")
        if refreshed:
            self.csrf = refreshed

    def json_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(2):
            try:
                response = self.request.post(
                    AJAX + action,
                    data=payload,
                    headers=self._headers(),
                    timeout=30_000,
                )
            except PlaywrightError as error:
                raise BitrixRestError(
                    f"BITRIX REST CONNECTIVITY: {action}, {type(error).__name__}"
                ) from None
            self._remember_csrf(response)
            body = response.json()
            errors = body.get("errors") or []
            if attempt == 0 and any(item.get("code") == "invalid_csrf" for item in errors):
                continue
            if body.get("status") != "success":
                codes = [str(item.get("code") or "unknown") for item in errors]
                raise BitrixRestError(f"BITRIX REST ACTION BLOCKED: {action}, codes={codes}")
            return body.get("data") or {}
        raise BitrixRestError(f"BITRIX REST CSRF BLOCKED: {action}")

    def form_action(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.csrf:
            raise BitrixRestError(f"BITRIX REST CSRF BLOCKED: {action}")
        try:
            response = self.request.post(
                AJAX + action,
                form={key: str(value) for key, value in payload.items()},
                headers=self._headers(form=True),
                timeout=30_000,
            )
        except PlaywrightError as error:
            raise BitrixRestError(
                f"BITRIX REST CONNECTIVITY: {action}, {type(error).__name__}"
            ) from None
        self._remember_csrf(response)
        body = response.json()
        if body.get("status") != "success":
            codes = [str(item.get("code") or "unknown") for item in body.get("errors") or []]
            raise BitrixRestError(f"BITRIX REST ACTION BLOCKED: {action}, codes={codes}")
        return body.get("data") or {}


@contextmanager
def open_rest_session(task_id: int, *, state_path: Path = DEFAULT_STATE_PATH) -> Iterator[BitrixRestSession]:
    target = resolve_task_id(task_id)
    # Windows: os.chmod не выставляет 0600 (NTFS), поэтому проверку прав не применяем.
    wrong_mode = os.name != "nt" and (state_path.stat().st_mode & 0o077)
    if not state_path.is_file() or wrong_mode:
        raise BitrixRestError("BITRIX REST AUTH REFRESH REQUIRED")
    with sync_playwright() as playwright:
        request = playwright.request.new_context(
            storage_state=str(state_path),
            ignore_https_errors=True,
            extra_http_headers={"Referer": target.canonical_url},
        )
        try:
            yield BitrixRestSession(request, referer=target.canonical_url)
        finally:
            request.dispose()


def _messages(session: BitrixRestSession, chat_id: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    page = session.form_action("im.v2.Chat.Message.list", {"chatId": chat_id, "limit": 50})
    messages = list(page.get("messages") or [])
    files: dict[str, dict[str, Any]] = {str(item.get("id")): item for item in page.get("files") or []}
    has_previous = bool(page.get("hasPrevPage"))
    passes = 1
    while has_previous:
        ids = [int(item["id"]) for item in messages if str(item.get("id") or "").isdigit()]
        if not ids:
            raise BitrixRestError("BITRIX REST CHAT BLOCKED: history cursor отсутствует")
        page = session.form_action(
            "im.v2.Chat.Message.tail",
            {"chatId": chat_id, "filter[lastId]": min(ids), "order[id]": "DESC", "limit": 50},
        )
        batch = list(page.get("messages") or [])
        known = {str(item.get("id")) for item in messages}
        messages.extend(item for item in batch if str(item.get("id")) not in known)
        files.update({str(item.get("id")): item for item in page.get("files") or []})
        has_previous = bool(page.get("hasNextPage"))
        passes += 1
        if passes > 100:
            raise BitrixRestError("BITRIX REST CHAT BLOCKED: pagination limit")
    messages.sort(key=lambda item: int(item.get("id") or 0))
    return messages, list(files.values())


def _chat_file_message_ids(messages: list[dict[str, Any]]) -> dict[str, str]:
    """Связать disk file id с id сообщения из params.FILE_ID (read-only CHAT_FILE linkage)."""
    mapping: dict[str, str] = {}
    for item in messages:
        message_id = str(item.get("id") or "")
        params = item.get("params")
        if not message_id.isdigit() or not isinstance(params, dict):
            continue
        file_ids = params.get("FILE_ID") or []
        if isinstance(file_ids, str):
            file_ids = [file_ids]
        if not isinstance(file_ids, list):
            continue
        for file_id in file_ids:
            key = str(file_id or "")
            if key.isdigit():
                mapping[key] = message_id
    return mapping


def related_task_status(task: dict[str, Any]) -> str:
    """Не подменять отсутствующие структурные связи подтверждённо пустым списком."""
    return "complete" if (
        all(key in task for key in ("parentId", "subTaskIds", "dependsOn"))
        and all(task[key] is None or isinstance(task[key], list)
                for key in ("subTaskIds", "dependsOn"))
    ) else "unknown"


def read_rest_context(task_id: int, *, state_path: Path = DEFAULT_STATE_PATH) -> dict[str, Any]:
    target = resolve_task_id(task_id)
    with open_rest_session(task_id, state_path=state_path) as session:
        task = session.json_action("tasks.v2.Task.get", {"task": {"id": task_id}})
        if int(task.get("id") or 0) != task_id:
            raise BitrixRestError("BITRIX REST AUTH BLOCKED: task identity")
        messages, files = _messages(session, int(task.get("chatId") or 0))

    comments = [str(item.get("text") or "").strip() for item in messages if str(item.get("text") or "").strip()]
    file_message_ids = _chat_file_message_ids(messages)
    attachments = [
        {
            "name": item.get("name"),
            "href": item.get("urlDownload") or item.get("urlShow"),
            "object_id": str(item.get("id") or ""),
            "message_id": file_message_ids.get(str(item.get("id") or "")),
            "media_type": item.get("type"),
            "source": "CHAT_FILE",
        }
        for item in files
        if item.get("id") and item.get("name")
    ]
    task_file_ids = list(task.get("fileIds") or [])
    context: dict[str, Any] = {
        "task_id": task_id,
        "url": target.canonical_url,
        "authenticated": True,
        "transport": "BITRIX_HTTP_API",
        "title": str(task.get("title") or ""),
        "description": str(task.get("description") or ""),
        "description_status": "empty_confirmed" if task.get("description") == "" else "present",
        "comments": comments,
        "messages": messages,
        "media": [],
        "task_files": [],
        "task_files_count": len(task_file_ids),
        "attachments": attachments,
        "task_fields": task,
        "related_tasks_status": related_task_status(task),
        "related_tasks": sorted({
            int(value)
            for value in [task.get("parentId"), *(task.get("subTaskIds") or []), *(task.get("dependsOn") or [])]
            if str(value or "").isdigit() and int(value) != task_id
        }),
        "comments_loaded": True,
        "attachments_loaded": True,
        "attachments_status": "complete" if not task_file_ids else "incomplete_task_files",
        "chat_status": "complete",
        "chat_id": task.get("chatId"),
        "chat_scan": {"completed": True, "stabilized": True, "passes": 1, "transport": "HTTP_API"},
        "selectors": {},
    }
    context["links"] = extract_links_from_task_context(context)
    context["source_manifest"] = build_task_source_manifest(context)
    return validate_task_context(context, expected_task_id=task_id)


def main() -> int:
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--task-id", type=int)
    target.add_argument("--task-url")
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    task_id = args.task_id if args.task_id else parse_task_url(args.task_url).task_id
    context = read_rest_context(task_id, state_path=args.state_path)
    if args.previous:
        previous = json.loads(args.previous.read_text(encoding="utf-8"))
        context["source_delta"] = compare_task_source_manifests(
            previous.get("source_manifest") or {}, context["source_manifest"]
        )
    output = args.output.resolve()
    reports = (Path.cwd() / ".reports").resolve()
    if reports not in output.parents:
        raise BitrixRestError("BITRIX OUTPUT BLOCKED: разрешён только .reports")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(context, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(output, 0o600)
    print(f"BITRIX REST CONTEXT READY: task={task_id}, messages={len(context['messages'])}, attachments={len(context['attachments'])}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BitrixIntakeError as error:
        raise SystemExit(str(error)) from None
