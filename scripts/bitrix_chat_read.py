#!/usr/bin/env python3
"""Чтение чата задачи Bitrix по messenger-ссылке.

Чат задачи живёт в мессенджере (`/online/?IM_TASK=chatNNN`), а не во встроенной
панели страницы задачи: встраиваемая панель может быть пустой при живом чате.
Поэтому чат — отдельный канал со своим доказательством.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any, NoReturn

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


DEFAULT_STATE_PATH = Path.home() / ".codex" / "browser-state" / "slider-ai-bitrix.json"
CHAT_ID_PATTERN = re.compile(r"IM_TASK=([A-Za-z0-9_]+)")
FOCUS_PATTERN = re.compile(r"IM_MESSAGE=(\d+)")
MESSAGE_WRAP = ".bx-im-message-base__wrap[data-id]"
CHAT_CONTAINER = ".bx-im-dialog-chat__scroll-container"
LOGIN_MARKERS = re.compile(r"войти|вход в|authorization|login", re.I)

EXTRACT_SCRIPT = """
() => {
  const text = (node) => node ? (node.innerText || node.textContent || '').trim() : '';
  const wraps = Array.from(document.querySelectorAll('.bx-im-message-base__wrap[data-id]'));
  const messages = wraps.map((wrapper) => {
    const base = wrapper.querySelector('.bx-im-message-base__container') || wrapper;
    const group = wrapper.closest('.bx-im-message-list-author-group__container');
    const groups = Array.from(document.querySelectorAll('.bx-im-message-list-author-group__container'));
    const authorNode = group
      ? group.querySelector('.bx-im-message-author-title__container, .bx-im-chat-title__text, .bx-im-chat-title__content')
      : null;
    const media = Array.from(base.querySelectorAll('[data-viewer-type]')).map((node) => ({
      object_id: node.getAttribute('data-object-id') || null,
      media_type: node.getAttribute('data-viewer-type') || null,
      title: node.getAttribute('data-title') || null,
      // unified_link содержит токен: используется только для скачивания в этой
      // же сессии и никогда не сохраняется в артефакт.
      unified_link: node.getAttribute('data-unified-link') || null,
      // data-src — реальный файл (disk.api.file.download) с одноразовым токеном:
      // используется для скачивания и не сохраняется в артефакт.
      src: node.getAttribute('data-src') || node.getAttribute('data-viewer-preview') || null,
    })).filter((item) => item.object_id || item.unified_link);
    return {
      id: wrapper.getAttribute('data-id'),
      author: text(authorNode) || text(base.querySelector('.bx-im-message-base__author')) || null,
      group_index: group ? groups.indexOf(group) : null,
      time: text(base.querySelector('.bx-im-message-status__date'))
        || text(base.querySelector('[class*="message-status"]')),
      text: text(base.querySelector('.bx-im-message-text-content__container')),
      quote: text(base.querySelector('.bx-im-message-quote__text')),
      links: Array.from(base.querySelectorAll('a[href]'))
        .map((a) => a.href).filter((h) => /^https?:/i.test(h)).slice(0, 5),
      media,
    };
  }).filter((message) => message.text || message.media.length);
  return {
    chat_container: Boolean(document.querySelector('.bx-im-dialog-chat__scroll-container')),
    scroll_height: (document.querySelector('.bx-im-dialog-chat__scroll-container') || {}).scrollHeight || 0,
    messages,
  };
}
"""


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def fail(kind: str, message: str, **extra: Any) -> NoReturn:
    emit({"ok": False, "typed_gap": kind, "message": message, **extra})
    raise SystemExit(2)


def parse_chat_url(url: str) -> tuple[str, str | None]:
    chat = CHAT_ID_PATTERN.search(url or "")
    if not chat:
        fail("BAD_CHAT_URL", "в ссылке нет IM_TASK=<chat-id>", url=url)
    focus = FOCUS_PATTERN.search(url or "")
    return chat.group(1), focus.group(1) if focus else None


def merge_message(existing: dict[str, Any], fresh: dict[str, Any]) -> dict[str, Any]:
    """Автор и текст догружаются асинхронно: первое наблюдение может быть пустым."""
    merged: dict[str, Any] = {
        "id": None, "author": None, "time": None, "text": None, "quote": None,
        "links": [], "media": [], "group_index": None,
    }
    merged.update(existing)
    for field in ("author", "time", "text", "quote", "id", "group_index"):
        if not merged.get(field) and fresh.get(field):
            merged[field] = fresh[field]
    for field in ("links", "media"):
        combined = list(merged.get(field) or [])
        for item in fresh.get(field) or []:
            if item not in combined:
                combined.append(item)
        merged[field] = combined
    return merged


ACTOR_PATTERN = re.compile(r"^([А-ЯЁ][а-яё-]+\s+[А-ЯЁ][а-яё-]+)\s*$")


def extract_actor_from_text(text: str | None) -> str | None:
    """Системные события содержат имя автора первой строкой сообщения."""
    if not text:
        return None
    for line in text.splitlines():
        match = ACTOR_PATTERN.match(line.strip())
        if match:
            return match.group(1)
    return None


def propagate_authors(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Имя рендерится один раз на группу и вытесняется виртуализацией.

    Сначала имя достаётся из текста системных событий, затем наследуется внутри
    группы: иначе группа, где имя пришло только из текста, остаётся без автора.
    """
    for message in messages:
        if not message.get("author"):
            actor = extract_actor_from_text(message.get("text"))
            if actor:
                message["author"] = actor
                message["author_from_text"] = True
    by_group: dict[Any, str] = {}
    for message in messages:
        group = message.get("group_index")
        if group is None:
            continue
        if message.get("author"):
            by_group[group] = message["author"]
        elif by_group.get(group):
            message["author"] = by_group[group]
            message["author_inherited"] = True
    return messages


def collect_messages(page: Any, max_scrolls: int, settle_ms: int) -> dict[str, Any]:
    seen: dict[str, dict[str, Any]] = {}
    stable = 0
    previous_size = -1
    scrolls = 0
    while scrolls < max_scrolls and stable < 2:
        page.evaluate(
            "() => { const c = document.querySelector('%s'); if (c) c.scrollTop = 0; }" % CHAT_CONTAINER
        )
        page.wait_for_timeout(settle_ms)
        snapshot = page.evaluate(EXTRACT_SCRIPT)
        for message in snapshot["messages"]:
            message_id = message.get("id")
            if not message_id:
                continue
            seen[message_id] = merge_message(seen.get(message_id, {}), message)
        size = len(seen)
        stable = stable + 1 if size == previous_size else 0
        previous_size = size
        scrolls += 1
        if not snapshot["chat_container"]:
            break
    # Финальный проход: автор и время догружаются позже текста, поэтому после
    # стабилизации количества сообщений нужен ещё один сбор атрибутов.
    for _ in range(2):
        page.wait_for_timeout(settle_ms * 2)
        for message in page.evaluate(EXTRACT_SCRIPT)["messages"]:
            message_id = message.get("id")
            if message_id:
                seen[message_id] = merge_message(seen.get(message_id, {}), message)
    return {
        "messages": sorted(seen.values(), key=lambda item: int(item["id"] or 0)),
        "scrolls": scrolls,
        "stable_passes": stable,
    }


def download_media(
    context: Any, messages: list[dict[str, Any]], media_dir: Path | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Скачивает медиа в живой сессии и вычищает токенизированные ссылки.

    Возвращает пары (сохранённые файлы, объекты, для которых скачивание не
    подтверждено): unified link вне вьюера отдаёт HTML портала, и это typed gap.
    """
    if media_dir is None:
        # Скачивание медиа необязательно: без каталога чат всё равно читается.
        return [], []
    media_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    media_gaps: list[str] = []
    index: dict[str, dict[str, Any]] = {}
    for message in messages:
        for item in message.get("media") or []:
            object_id = item.get("object_id")
            link = item.get("src") or item.get("unified_link")
            item.pop("unified_link", None)
            item.pop("src", None)
            if not object_id or not link:
                continue
            if object_id in index:
                item["local_path"] = index[object_id]["local_path"]
                item["sha256"] = index[object_id]["sha256"]
                continue
            try:
                response = context.request.get(link)
            except Exception:  # noqa: BLE001 - медиа не должно ломать чтение чата
                continue
            if not response.ok:
                continue
            content_type = (response.headers.get("content-type") or "").split(";")[0]
            body = response.body()
            magic = "png" if body[:8] == b"\x89PNG\r\n\x1a\n" else (
                "jpg" if body[:3] == b"\xff\xd8\xff" else (
                    "gif" if body[:6] in {b"GIF87a", b"GIF89a"} else (
                        "webp" if body[:4] == b"RIFF" and body[8:12] == b"WEBP" else (
                            "mp4" if body[4:8] == b"ftyp" else None))))
            magic_ok = magic is not None
            if not magic_ok or content_type.startswith("text/html"):
                # unified link вне вьюера отдаёт страницу портала: это не медиа,
                # и выдавать HTML за скачанный файл нельзя.
                item["download_gap"] = "MEDIA_DOWNLOAD_UNSUPPORTED"
                media_gaps.append(item.get("object_id") or "unknown")
                continue
            target = media_dir / f"{object_id}.{magic or 'bin'}"
            target.write_bytes(body)
            entry = {
                "object_id": object_id,
                "media_type": item.get("media_type"),
                "title": item.get("title"),
                "local_path": str(target),
                "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
            index[object_id] = entry
            item["local_path"] = entry["local_path"]
            item["sha256"] = entry["sha256"]
            saved.append(entry)
    return saved, media_gaps


def read_chat(
    url: str,
    state_path: Path,
    timeout_ms: int,
    max_scrolls: int,
    settle_ms: int,
    attempts: int = 3,
    media_dir: Path | None = None,
) -> dict[str, Any]:
    chat_id, focus = parse_chat_url(url)
    if not state_path.exists():
        fail("NO_SESSION_STATE", f"нет сохранённой сессии {state_path}; выполните bootstrap intake")
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - macOS bundled shell fallback
            browser = playwright.chromium.launch(headless=True, channel="chrome")
        context = browser.new_context(storage_state=str(state_path), locale="ru-RU")
        page = context.new_page()
        try:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            except (PlaywrightTimeoutError, PlaywrightError):
                last_error = ""
                for attempt in range(1, attempts + 1):
                    page.wait_for_timeout(2000 * attempt)
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                        break
                    except (PlaywrightTimeoutError, PlaywrightError) as retry_error:
                        last_error = f"{type(retry_error).__name__}: {str(retry_error).splitlines()[0][:120]}"
                else:
                    fail(
                        "CONNECTIVITY",
                        f"мессенджер недоступен после {attempts} попыток",
                        detail=last_error,
                    )
            page.wait_for_timeout(settle_ms * 3)
            body = page.inner_text("body")[:2000]
            if LOGIN_MARKERS.search(body) and not page.locator(CHAT_CONTAINER).count():
                fail("AUTH", "нужна авторизация Bitrix: сессия истекла")
            try:
                page.wait_for_selector(MESSAGE_WRAP, timeout=timeout_ms)
            except PlaywrightTimeoutError:
                if not page.locator(CHAT_CONTAINER).count():
                    fail("CHAT_NOT_FOUND", "чат не открылся: контейнер мессенджера не найден")
            result = collect_messages(page, max_scrolls, settle_ms)
            result["messages"] = propagate_authors(result["messages"])
            media_saved, media_gaps = download_media(context, result["messages"], media_dir)
        finally:
            context.close()
            browser.close()
    messages = result["messages"]
    with_author = sum(1 for message in messages if message.get("author"))
    return {
        "chat_id": chat_id,
        "focus_message": focus,
        "focus_present": any(message["id"] == focus for message in messages),
        "author_attribution": (
            "full" if messages and with_author == len(messages)
            else ("partial" if with_author else "none")
        ),
        "messages_with_author": with_author,
        "media_saved": media_saved,
        "media_gaps": media_gaps,
        "messages_total": len(messages),
        "messages": messages,
        "scan": {"scrolls": result["scrolls"], "stable_passes": result["stable_passes"]},
        "status": "MESSAGES_READ" if messages else "EMPTY_VERIFIED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Чтение чата задачи Bitrix.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    read = subparsers.add_parser("read", help="прочитать чат по messenger-ссылке")
    read.add_argument("url")
    read.add_argument("--output")
    read.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    read.add_argument("--timeout", type=int, default=90)
    read.add_argument("--max-scrolls", type=int, default=25)
    read.add_argument("--settle-ms", type=int, default=700)
    read.add_argument("--attempts", type=int, default=3)
    read.add_argument("--media-dir", type=Path, help="каталог для скачивания медиа")
    read.set_defaults(handler=lambda args: 0)
    args = parser.parse_args(argv)

    result = read_chat(
        args.url,
        args.state_path,
        args.timeout * 1000,
        args.max_scrolls,
        args.settle_ms,
        args.attempts,
        args.media_dir,
    )
    if args.output:
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["output"] = str(target)
    emit({"ok": True, **result})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
