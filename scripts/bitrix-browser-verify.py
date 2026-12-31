#!/usr/bin/env python3
"""Браузерный верификатор контекста карточки Bitrix24 (read-only, history pump).

Независимый от REST канал: открывает карточку в headless Chrome, докачивает
полную историю чата «насосом» у верхней границы диалога и снимает сообщения,
медиа и файлы вместе со связью файл↔комментарий (message_id). Дополняет
битрикс-task-read (REST): REST полон по инвентарю и текстам, браузер даёт
rendered view и linkages. Сравнение с REST-выгрузкой — опцией --compare-to.

Результат — JSON в .reports/; секреты не выводятся. Стратегия загрузки:
повторные scrollTop=0 до стабилизации количества сообщений, затем полные
проходы по контейнеру с накоплением уникальных узлов (виртуализация DOM
компенсируется накоплением между проходами).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from bitrix_readonly_intake import (
    DEFAULT_STATE_PATH,
    BitrixIntakeError,
    _goto_task,
    _is_login_page,
    _launch_chromium,
    assert_storage_state_secure,
    parse_task_url,
    resolve_task_id,
)

PUMP_SCRIPT = r"""
async (params) => {
  const {maxPumpPasses, settleMs, walkStepRatio, walkSettleMs} = params;
  const chat = document.querySelector(".bx-im-dialog-chat__scroll-container");
  if (!chat) return {error: "NO_CHAT_CONTAINER"};
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const seenMsg = new Map();
  const seenMedia = new Map();
  const seenFiles = new Map();
  const timeline = [];
  const capture = () => {
    document.querySelectorAll(".bx-im-message-base__wrap[data-id]").forEach((wrap) => {
      const id = wrap.getAttribute("data-id");
      if (!id || seenMsg.has(id)) return;
      const cls = wrap.className || "";
      seenMsg.set(id, {
        id,
        direction: cls.includes("--system") ? "system" : (cls.includes("--self") ? "self" : "other"),
        text: (wrap.textContent || "").trim().slice(0, 300)
      });
      wrap.querySelectorAll("[data-viewer-type]").forEach((node) => {
        const objectId = node.getAttribute("data-object-id") || "";
        const unifiedLink = node.getAttribute("data-unified-link") || "";
        const key = objectId || unifiedLink;
        if (!key) return;
        seenMedia.set(key, {
          object_id: objectId || null,
          media_type: node.getAttribute("data-viewer-type") || null,
          title: node.getAttribute("data-title") || null,
          unified_link: unifiedLink || null,
          message_id: id
        });
      });
      wrap.querySelectorAll(".bx-im-base-file-item__title,.bx-im-message-quote__file-name").forEach((node) => {
        const name = (node.textContent || "").trim();
        if (!name) return;
        const href = (node.closest("a[href]") || {}).href || null;
        seenFiles.set(`${id}:${name}`, {name, href, message_id: id});
      });
    });
  };
  let stableStreak = 0;
  let lastSize = -1;
  for (let pass = 1; pass <= maxPumpPasses; pass += 1) {
    chat.scrollTop = 0;
    await wait(settleMs);
    capture();
    timeline.push({phase: "pump", pass, size: seenMsg.size, scroll_height: chat.scrollHeight});
    if (seenMsg.size === lastSize) stableStreak += 1; else stableStreak = 0;
    lastSize = seenMsg.size;
    if (stableStreak >= 4) break;
  }
  let walksWithNoNew = 0;
  for (let walk = 1; walk <= 6; walk += 1) {
    const before = seenMsg.size;
    chat.scrollTop = 0;
    await wait(settleMs);
    capture();
    const step = Math.max(Math.floor(chat.clientHeight * walkStepRatio), 300);
    let top = 0;
    while (top <= Math.max(0, chat.scrollHeight - chat.clientHeight)) {
      chat.scrollTop = top;
      await wait(walkSettleMs);
      capture();
      top += step;
    }
    chat.scrollTop = Math.max(0, chat.scrollHeight - chat.clientHeight);
    await wait(walkSettleMs);
    capture();
    timeline.push({phase: "walk", walk, size: seenMsg.size, gained: seenMsg.size - before});
    if (seenMsg.size === before) walksWithNoNew += 1; else walksWithNoNew = 0;
    if (walksWithNoNew >= 2) break;
  }
  const taskNode = document.querySelector("[data-task-full][data-task-id]");
  const taskFiles = [];
  document.querySelectorAll("[data-task-field-id='fileIds'] [data-testid='ui-tile-uploader-item']").forEach((node) => {
    taskFiles.push({
      name: (node.textContent || "").trim().slice(0, 200) || null,
      object_id: node.getAttribute("data-object-id") || null,
      media_type: node.getAttribute("data-viewer-type") || null,
      href: (node.querySelector("a[href]") || {}).href || null,
      source: "TASK_FILE"
    });
  });
  return {
    task_id: taskNode ? taskNode.getAttribute("data-task-id") : null,
    title: (document.querySelector(".bx-im-task-chat-header__title") || {}).textContent || null,
    messages: Array.from(seenMsg.values()),
    media: Array.from(seenMedia.values()),
    files: Array.from(seenFiles.values()),
    task_files: taskFiles,
    timeline
  };
}
"""


def _compare_to_rest(browser: dict[str, Any], rest: dict[str, Any]) -> dict[str, Any]:
    """Покрытие браузерного снимка относительно REST-выгрузки bitrix-task-read."""
    rest_ids = {str(item.get("id")) for item in rest.get("messages") or [] if str(item.get("id") or "").isdigit()}
    browser_ids = {str(item.get("id")) for item in browser.get("messages") or []}
    rest_chat_files = {
        str(item.get("name"))
        for item in rest.get("attachments") or []
        if item.get("source") == "CHAT_FILE" and item.get("name")
    }
    browser_names = {
        str(item.get("title")) for item in browser.get("media") or [] if item.get("title")
    } | {str(item.get("name")) for item in browser.get("files") or [] if item.get("name")}
    return {
        "rest_messages": len(rest_ids),
        "browser_messages": len(browser_ids),
        "message_intersection": len(rest_ids & browser_ids),
        "messages_missing_in_browser": sorted(
            (int(value) for value in rest_ids - browser_ids), reverse=True
        )[:20],
        "rest_chat_files": len(rest_chat_files),
        "chat_files_covered_by_name": len(rest_chat_files & browser_names),
        "chat_files_missing_in_browser": sorted(rest_chat_files - browser_names)[:20],
    }


def verify_task_context(
    *,
    task_id: int,
    state_path: Path = DEFAULT_STATE_PATH,
    timeout_ms: int = 60_000,
    max_pump_passes: int = 40,
    settle_ms: int = 700,
    walk_settle_ms: int = 180,
) -> dict[str, Any]:
    """Прочитать карточку браузером с полной подгрузкой истории чата."""
    target = resolve_task_id(task_id)
    assert_storage_state_secure(state_path)
    with sync_playwright() as playwright:
        browser = _launch_chromium(playwright, headless=True)
        context = browser.new_context(storage_state=str(state_path), locale="ru-RU")
        page = context.new_page()
        try:
            _goto_task(page, target.canonical_url, timeout_ms=timeout_ms)
            if _is_login_page(page):
                raise BitrixIntakeError("BITRIX AUTH REFRESH REQUIRED")
            try:
                page.wait_for_function(
                    "() => Boolean(document.querySelector('.bx-im-task-chat-header__title')"
                    " && document.querySelector('.bx-im-dialog-chat__scroll-container'))",
                    timeout=timeout_ms,
                )
            except PlaywrightError as error:
                raise BitrixIntakeError(
                    "BITRIX TASK INTAKE BLOCKED: чат задачи не загрузился"
                ) from error
            extracted = page.evaluate(
                PUMP_SCRIPT,
                {
                    "maxPumpPasses": max_pump_passes,
                    "settleMs": settle_ms,
                    "walkStepRatio": 0.6,
                    "walkSettleMs": walk_settle_ms,
                },
            )
        finally:
            context.close()
            browser.close()
    if extracted.get("error"):
        raise BitrixIntakeError(f"BITRIX TASK INTAKE BLOCKED: {extracted['error']}")
    media_linked = sum(1 for item in extracted["media"] if item.get("message_id"))
    files_linked = sum(1 for item in extracted["files"] if item.get("message_id"))
    context: dict[str, Any] = {
        "task_id": task_id,
        "url": target.canonical_url,
        "authenticated": True,
        "transport": "BITRIX_BROWSER_UI",
        "tool": "bitrix-browser-verify",
        "title": str(extracted.get("title") or "").strip(),
        "messages": extracted["messages"],
        "media": extracted["media"],
        "files": extracted["files"],
        "task_files": extracted["task_files"],
        "chat_scan": {
            "completed": True,
            "stabilized": True,
            "passes": len(extracted["timeline"]),
            "strategy": "history_pump",
            "timeline": extracted["timeline"],
        },
        "media_linked": media_linked,
        "files_linked": files_linked,
        "selectors": {},
    }
    return context


def main() -> int:
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--task-id", type=int)
    target.add_argument("--task-url")
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout-ms", type=int, default=60_000)
    parser.add_argument("--max-pump-passes", type=int, default=40)
    parser.add_argument("--settle-ms", type=int, default=700)
    parser.add_argument("--walk-settle-ms", type=int, default=180)
    parser.add_argument("--compare-to", type=Path, help="JSON от bitrix-task-read для сверки покрытия")
    args = parser.parse_args()
    task_id = args.task_id if args.task_id else parse_task_url(args.task_url).task_id
    context = verify_task_context(
        task_id=task_id,
        state_path=args.state_path,
        timeout_ms=args.timeout_ms,
        max_pump_passes=args.max_pump_passes,
        settle_ms=args.settle_ms,
        walk_settle_ms=args.walk_settle_ms,
    )
    if args.compare_to:
        rest = json.loads(args.compare_to.read_text(encoding="utf-8"))
        context["compare"] = _compare_to_rest(context, rest)
    output = args.output.resolve()
    reports = (Path.cwd() / ".reports").resolve()
    if reports not in output.parents:
        raise BitrixIntakeError("BITRIX OUTPUT BLOCKED: разрешён только .reports")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(context, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(output, 0o600)
    compare = context.get("compare")
    summary = (
        f"BITRIX BROWSER VERIFY READY: task={task_id}, messages={len(context['messages'])}, "
        f"media={len(context['media'])} (linked={context['media_linked']}), "
        f"files={len(context['files'])} (linked={context['files_linked']}), "
        f"task_files={len(context['task_files'])}"
    )
    if compare:
        summary += (
            f", rest_messages={compare['rest_messages']}/{compare['message_intersection']}, "
            f"chat_files={compare['chat_files_covered_by_name']}/{compare['rest_chat_files']}"
        )
    print(summary)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BitrixIntakeError as error:
        raise SystemExit(str(error)) from None
