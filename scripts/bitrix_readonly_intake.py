"""Независимый read-only Playwright transport для карточек Slider AI Bitrix24."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from dotenv import dotenv_values
from playwright.sync_api import (
    BrowserContext,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)


PORTAL_HOST = "tracker.example.internal"
CORPORATE_AUTH_HOST = "auth2.bitrix24.net"
SLIDER_GROUP_ID = 16
TASK_PATHS = (
    re.compile(
        rf"^/workgroups/group/{SLIDER_GROUP_ID}/tasks/task/view/"
        r"(?P<task_id>\d+)/?$"
    ),
    re.compile(
        r"^/company/personal/user/\d+/tasks/task/view/"
        r"(?P<task_id>\d+)/?$"
    ),
)
HTTP_LINK = re.compile(r"https?://[^\s<>'\"]+", re.IGNORECASE)
_BB_URL_WITH_VALUE = re.compile(r"\[url=([^\]]+)\](.*?)\[/url\]", re.IGNORECASE | re.DOTALL)
_BB_URL_PLAIN = re.compile(r"\[url\](.*?)\[/url\]", re.IGNORECASE | re.DOTALL)
_HTML_ANCHOR = re.compile(
    r"<a\s+[^>]*href=[\"']([^\"']+)[\"'][^>]*>.*?</a>", re.IGNORECASE | re.DOTALL
)
_BB_TAG = re.compile(r"\[/?[A-Za-z*][^\]]*\]?")


def _normalize_link_markup(value: str) -> str:
    """Привести Bitrix BB-код и HTML-ссылки к голым URL до извлечения.

    Иначе `[url]https://x[/url]` и `[url=https://x]текст[/url]` дают URL с
    хвостовой/внутренней разметкой (`https://x[/url`), что ломает downstream
    читатели Wiki/Figma.
    """
    text = _BB_URL_WITH_VALUE.sub(r" \1 ", value)
    text = _BB_URL_PLAIN.sub(r" \1 ", text)
    text = _HTML_ANCHOR.sub(r" \1 ", text)
    return _BB_TAG.sub(" ", text)
DEFAULT_STATE_PATH = (
    Path.home() / ".codex" / "browser-state" / "slider-ai-bitrix.json"
)


class BitrixIntakeError(RuntimeError):
    """Безопасная typed-ошибка Bitrix intake без credential payload."""


class BitrixFailureKind(str, Enum):
    """Причина terminal blocker после одной автоматической recovery."""

    CONNECTIVITY = "CONNECTIVITY"
    AUTH = "AUTH"
    INCOMPLETE_CONTEXT = "INCOMPLETE_CONTEXT"


class BitrixCanonicalIntakeError(BitrixIntakeError):
    """Terminal typed blocker канонического read-only orchestration."""

    def __init__(self, failure_kind: BitrixFailureKind, reason: str) -> None:
        self.failure_kind = failure_kind
        super().__init__(
            f"BITRIX INTAKE BLOCKED [{failure_kind.value}]: {reason}"
        )


class RedactedSecret(str):
    """Строка, значение которой не раскрывается через repr."""

    def __repr__(self) -> str:
        return "<redacted>"


@dataclass(frozen=True)
class BitrixCredentials:
    login: RedactedSecret
    password: RedactedSecret

    def __repr__(self) -> str:
        return "BitrixCredentials(login=<redacted>, password=<redacted>)"


@dataclass(frozen=True)
class BitrixTaskTarget:
    task_id: int
    canonical_url: str


@dataclass(frozen=True)
class BitrixIntakeResult:
    context: dict[str, Any]
    recovery: str


def parse_task_url(url: str) -> BitrixTaskTarget:
    """Принять оба UI-маршрута Slider AI и вернуть канонический group URL."""
    parsed = urlparse(url)
    match = None
    for pattern in TASK_PATHS:
        match = pattern.fullmatch(parsed.path)
        if match is not None:
            break
    if (
        parsed.scheme != "https"
        or parsed.hostname != PORTAL_HOST
        or parsed.query
        or parsed.fragment
        or match is None
    ):
        raise BitrixIntakeError("BITRIX URL запрещён read-only allowlist")
    task_id = int(match.group("task_id"))
    return BitrixTaskTarget(
        task_id=task_id,
        canonical_url=(
            f"https://{PORTAL_HOST}/workgroups/group/{SLIDER_GROUP_ID}/"
            f"tasks/task/view/{task_id}/"
        ),
    )


def resolve_task_id(task_id: int) -> BitrixTaskTarget:
    """Канонизировать числовой ID задачи в канонический group URL.

    Тот же allowlist, что у parse_task_url: единый portal, group и маршрут,
    GET-only. Невалидный вход — typed gap вместо догадки.
    """
    if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id < 1:
        raise BitrixIntakeError("BITRIX_TASK_ID_INVALID")
    return BitrixTaskTarget(
        task_id=task_id,
        canonical_url=(
            f"https://{PORTAL_HOST}/workgroups/group/{SLIDER_GROUP_ID}/"
            f"tasks/task/view/{task_id}/"
        ),
    )


def is_allowed_corporate_auth_url(url: str) -> bool:
    """Разрешить auth2 только как HTTPS auth/redirect host, не task source."""
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == CORPORATE_AUTH_HOST
        and parsed.port is None
        and parsed.username is None
        and parsed.password is None
    )


def is_authenticated_task_url(url: str, *, expected_task_id: int) -> bool:
    """Проверить exact portal/path, не доверяя task ID внутри OAuth query.

    Портал после входа дописывает к URL безопасный app-query (`?any=...`),
    поэтому query/fragment отбрасываются до строгой проверки host/path.
    """
    parsed = urlparse(url)
    clean = urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))
    try:
        target = parse_task_url(clean)
    except BitrixIntakeError:
        return False
    return target.task_id == expected_task_id


def load_credentials(env_path: Path) -> BitrixCredentials:
    """Загрузить Bitrix credentials, не экспортируя их в process output."""
    values = dotenv_values(env_path)
    login = str(values.get("bitrix24_login") or "").strip()
    password = str(values.get("bitrix24_password") or "")
    if not login or not password:
        raise BitrixIntakeError(
            "BITRIX CREDENTIALS BLOCKED: нужны bitrix24_login и bitrix24_password"
        )
    return BitrixCredentials(
        login=RedactedSecret(login),
        password=RedactedSecret(password),
    )


def _single_visible(page: Page, selector: str, *, description: str):
    locator = page.locator(selector)
    visible = [
        locator.nth(index)
        for index in range(locator.count())
        if locator.nth(index).is_visible()
    ]
    if len(visible) != 1:
        raise BitrixIntakeError(
            f"BITRIX AUTH BLOCKED: {description}, visible candidates={len(visible)}"
        )
    return visible[0]


def _is_login_page(page: Page) -> bool:
    parsed = urlparse(page.url)
    if is_allowed_corporate_auth_url(page.url):
        return True
    if parsed.scheme != "https" or parsed.hostname != PORTAL_HOST:
        return False
    return (
        "/auth/" in page.url
        or "/passport/" in page.url
        or page.locator('input[type="password"]').count() > 0
    )


def _perform_login(page: Page, credentials: BitrixCredentials) -> None:
    login = _single_visible(
        page,
        (
            'input[name="USER_LOGIN"], input[name="login"], input[type="email"], '
            'input[autocomplete="username"]'
        ),
        description="поле логина не определено однозначно",
    )
    login.fill(str(credentials.login))

    next_buttons = page.get_by_role(
        "button",
        name=re.compile(r"^(далее|продолжить|next|continue)$", re.IGNORECASE),
    )
    if next_buttons.count() == 1 and next_buttons.is_visible():
        next_buttons.click()

    password_selector = (
        'input[name="USER_PASSWORD"], input[name="password"], '
        'input[type="password"], input[autocomplete="current-password"]'
    )
    try:
        page.locator(password_selector).first.wait_for(state="visible", timeout=30_000)
    except PlaywrightTimeoutError:
        pass
    password = _single_visible(
        page,
        password_selector,
        description="поле пароля не определено однозначно",
    )
    password.fill(str(credentials.password))
    password.press("Enter")
    page.wait_for_load_state("domcontentloaded")


def _goto_task(page: Page, url: str, *, timeout_ms: int = 30_000) -> None:
    """Допустить только OAuth client redirect, отменяющий исходную навигацию."""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightError as error:
        if "net::ERR_ABORTED" not in str(error):
            raise
        page.wait_for_timeout(500)


def _write_storage_state(context: BrowserContext, state_path: Path) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    context.storage_state(path=str(state_path), indexed_db=True)
    os.chmod(state_path, stat.S_IRUSR | stat.S_IWUSR)


def assert_storage_state_secure(state_path: Path) -> None:
    """Запретить чтение отсутствующего или доступного другим state-файла."""
    if not state_path.is_file():
        raise BitrixIntakeError(
            "BITRIX AUTH REFRESH REQUIRED: storage state отсутствует"
        )
    # Windows: os.chmod не выставляет 0600 (NTFS), поэтому проверку прав не применяем.
    if os.name != "nt" and stat.S_IMODE(state_path.stat().st_mode) != 0o600:
        raise BitrixIntakeError(
            "BITRIX AUTH REFRESH REQUIRED: storage state должен иметь права 600"
        )


def _launch_chromium(playwright: Any, *, headless: bool) -> Any:
    """Запустить браузер с fallback на системные Chrome и Edge.

    На macOS bundled headless shell может завершиться до старта из-за
    системного ограничения MachPort. Канал Chrome использует установленное
    приложение и сохраняет тот же Playwright API и изолированный контекст.
    На Windows-ПК без Chrome системный Edge даёт тот же изолированный контекст.
    """
    attempts: list[dict[str, Any]] = [
        {"headless": headless},
        {"headless": headless, "channel": "chrome"},
        {"headless": headless, "channel": "msedge"},
    ]
    last_error: Exception | None = None
    for options in attempts:
        try:
            return playwright.chromium.launch(**options)
        except Exception as error:  # noqa: BLE001 - typed by caller
            last_error = error
    raise BitrixIntakeError(
        "BITRIX CONNECTIVITY: Chromium, Chrome и Edge не запустились"
    ) from last_error


def bootstrap_storage_state(
    *,
    task_url: str,
    env_path: Path,
    state_path: Path = DEFAULT_STATE_PATH,
    headless: bool = True,
    manual: bool = False,
) -> Path:
    """Авторизоваться и сохранить локальный Playwright storage state."""
    target = parse_task_url(task_url)
    credentials = None if manual else load_credentials(env_path)
    with sync_playwright() as playwright:
        browser = _launch_chromium(playwright, headless=headless)
        context = browser.new_context(locale="ru-RU")
        page = context.new_page()
        _goto_task(page, target.canonical_url)
        if manual:
            try:
                page.wait_for_url(
                    lambda url: is_authenticated_task_url(
                        str(url),
                        expected_task_id=target.task_id,
                    ),
                    timeout=180_000,
                )
            except PlaywrightTimeoutError as error:
                raise BitrixIntakeError(
                    "BITRIX AUTH BLOCKED: ручной вход не завершён за 180 секунд"
                ) from error
        elif _is_login_page(page):
            assert credentials is not None
            _perform_login(page, credentials)
            try:
                page.wait_for_url(
                    lambda url: is_authenticated_task_url(
                        str(url),
                        expected_task_id=target.task_id,
                    ),
                    timeout=90_000,
                )
            except PlaywrightTimeoutError:
                pass
            _goto_task(page, target.canonical_url)
        if _is_login_page(page) or not is_authenticated_task_url(
            page.url,
            expected_task_id=target.task_id,
        ):
            raise BitrixIntakeError("BITRIX AUTH BLOCKED: сессия не подтверждена")
        _write_storage_state(context, state_path)
        context.close()
        browser.close()
    return state_path


_EXTRACT_SCRIPT = r"""
async ({maxPasses, settleMs, stablePasses}) => {
  const text = (node) => node
    ? (node.innerText || node.textContent || "").trim()
    : "";
  const value = (node) => node
    ? String(
        node.value
        || node.getAttribute("data-task-field-value")
        || text(node)
        || ""
      ).trim()
    : "";
  const first = (selectors) => {
    for (const selector of selectors) {
      const node = document.querySelector(selector);
      const nodeValue = value(node);
      if (node && nodeValue) return {selector, value: nodeValue};
    }
    return {selector: null, value: ""};
  };
  const title = first([
    'textarea[placeholder="Название задачи"]',
    "[data-task-field-id='title'] textarea",
    "[data-task-field-id='title']"
  ]);
  const description = first([
    "[data-task-field-id='description']"
  ]);
  const chat = document.querySelector(
    ".bx-im-dialog-chat__scroll-container"
  );
  const messages = new Map();
  const media = new Map();
  const files = new Map();
  const capture = () => {
    document.querySelectorAll(
      ".bx-im-message-base__wrap[data-id]"
    ).forEach((wrapper) => {
      const messageId = wrapper.getAttribute("data-id");
      if (!messageId) return;
      const base = wrapper.querySelector(".bx-im-message-base__container");
      if (!base) return;
      const group = wrapper.closest(
        ".bx-im-message-list-author-group__container"
      );
      const dateGroup = wrapper.closest(
        ".bx-im-message-list-date-group__container"
      );
      const body = text(
        base.querySelector(".bx-im-message-text-content__container")
      );
      const quote = text(base.querySelector(".bx-im-message-quote__text"));
      const fallback = text(base);
      messages.set(messageId, {
        id: messageId,
        direction: wrapper.classList.contains("--system")
          ? "system"
          : wrapper.classList.contains("--self") ? "self" : "opponent",
        author: text(group?.querySelector(".bx-im-chat-title__text")) || null,
        date_group: text(
          dateGroup?.querySelector(
            ".bx-im-message-list-date-group-title__text"
          )
        ) || null,
        time: text(base.querySelector(".bx-im-message-status__date")) || null,
        text: body || fallback,
        quote: quote || null,
        edited: Boolean(
          base.querySelector('[class*="message-status"] [class*="edit"]')
        ) || fallback.includes("изменено")
      });
      base.querySelectorAll("[data-viewer-type]").forEach((node) => {
        const objectId = node.getAttribute("data-object-id") || "";
        const unifiedLink = node.getAttribute("data-unified-link") || "";
        const key = objectId || unifiedLink;
        if (!key) return;
        media.set(key, {
          object_id: objectId || null,
          media_type: node.getAttribute("data-viewer-type") || null,
          title: node.getAttribute("data-title") || null,
          unified_link: unifiedLink || null,
          message_id: messageId
        });
      });
      base.querySelectorAll(
        ".bx-im-base-file-item__title,.bx-im-message-quote__file-name"
      ).forEach((node) => {
        const name = text(node);
        if (!name) return;
        const href = node.closest("a[href]")?.href || null;
        files.set(`${messageId}:${name}:${href || ""}`, {
          name,
          href,
          message_id: messageId
        });
      });
    });
  };
  const measure = () => ({
    scroll_height: chat ? chat.scrollHeight : 0,
    client_height: chat ? chat.clientHeight : 0,
    scroll_top: chat ? chat.scrollTop : 0,
    messages_seen: messages.size,
    media_seen: media.size
  });
  const wait = (milliseconds) => new Promise(
    (resolve) => setTimeout(resolve, milliseconds)
  );
  const snapshots = [];
  let completed = false;
  let stable = 0;
  let previousSignature = "";
  if (chat) {
    chat.scrollTo({top: 0, behavior: "instant"});
    await wait(settleMs);
    capture();
    for (let pass = 1; pass <= maxPasses; pass += 1) {
      const step = Math.max(Math.floor(chat.clientHeight * 0.8), 320);
      const bottom = Math.max(0, chat.scrollHeight - chat.clientHeight);
      chat.scrollTo({
        top: Math.min(chat.scrollTop + step, bottom),
        behavior: "instant"
      });
      await wait(settleMs);
      capture();
      const snapshot = {pass, ...measure()};
      snapshots.push(snapshot);
      const atBottom = snapshot.scroll_top >= (
        snapshot.scroll_height - snapshot.client_height - 2
      );
      const signature = [
        snapshot.scroll_height,
        snapshot.messages_seen,
        snapshot.media_seen
      ].join(":");
      stable = atBottom && signature === previousSignature ? stable + 1 : 0;
      previousSignature = signature;
      if (atBottom && stable >= stablePasses) {
        completed = true;
        break;
      }
    }
  }
  capture();
  const taskFields = Array.from(
    document.querySelectorAll("[data-task-field-id]")
  ).map((node) => ({
    field_id: node.getAttribute("data-task-field-id"),
    value: value(node)
  })).filter((item, index, items) =>
    item.field_id && item.value && items.findIndex((other) =>
      other.field_id === item.field_id && other.value === item.value
    ) === index
  );
  const relatedTasks = Array.from(
    document.querySelectorAll('a[href*="/tasks/task/view/"]')
  ).map((node) => {
    const href = node.href || "";
    const match = href.match(/\/tasks\/task\/view\/(\d+)\/?/);
    return match ? {
      task_id: Number(match[1]),
      title: text(node),
      url: href
    } : null;
  }).filter((item, index, items) => item && item.title
    && items.findIndex((other) => other && other.task_id === item.task_id) === index
  );
  const chatIdNode = document.querySelector("[data-chat-id],[data-im-chat-id]");
  const chatId = chatIdNode
    ? (chatIdNode.getAttribute("data-chat-id") || chatIdNode.getAttribute("data-im-chat-id"))
    : null;
  const taskFilesField = document.querySelector("[data-task-field-id='fileIds']");
  const taskFilesCount = Number(taskFilesField?.getAttribute("data-task-files-count") || 0);
  const taskFiles = Array.from(
    taskFilesField?.querySelectorAll('[data-testid="ui-tile-uploader-item"]') || []
  ).map((node) => {
    const preview = node.querySelector('[data-testid="ui-tile-uploader-item-preview"]');
    const unifiedLink = preview?.getAttribute("data-unified-link") || "";
    return {
      name: node.getAttribute("aria-label") || preview?.getAttribute("data-title") || "",
      object_id: preview?.getAttribute("data-object-id") || null,
      media_type: preview?.getAttribute("data-viewer-type") || null,
      href: unifiedLink.split("?")[0] || null,
      source: "TASK_FILE"
    };
  }).filter((item) => item.name);
  // Bitrix не рендерит fileIds, если у карточки нет файлов. После успешной
  // загрузки task-карточки это означает READ_EMPTY, а не incomplete context.
  const taskFilesComplete = !taskFilesField
    || taskFiles.length === taskFilesCount;
  return {
    title,
    description,
    chat_id: chatId,
    messages: Array.from(messages.values()),
    media: Array.from(media.values()),
    files: Array.from(files.values()),
    task_files: taskFiles,
    task_files_count: taskFilesCount,
    task_fields: taskFields,
    related_tasks: relatedTasks,
    comments_loaded: completed && (messages.size > 0 || Boolean(chat)),
    attachments_loaded: taskFilesComplete,
    attachments_status: !taskFilesComplete
      ? "NOT_READ"
      : (taskFilesField && taskFilesCount > 0 ? "FILES_READ" : "READ_EMPTY"),
    chat_status: !chat
      ? "NOT_READ"
      : (messages.size > 0 ? "MESSAGES_READ" : (completed ? "UNVERIFIED_EMPTY" : "NOT_READ")),
    chat_scan: {
      completed,
      stabilized: completed,
      passes: snapshots.length,
      stable_passes: stable,
      messages_seen: messages.size,
      media_seen: media.size,
      snapshots
    }
  };
}
"""


def _safe_href(raw_url: Any) -> str | None:
    """Убрать query/fragment из href, чтобы не сохранять временные token URL."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        return None
    parsed = urlparse(raw_url.strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return None
    host = parsed.hostname.lower()
    netloc = host if parsed.port is None else f"{host}:{parsed.port}"
    return urlunparse(
        (parsed.scheme.lower(), netloc, parsed.path or "/", "", "", "")
    )


def normalize_task_media(items: Any) -> list[dict[str, Any]]:
    """Нормализовать только message-scoped Bitrix media без download token."""
    if not isinstance(items, list):
        return []
    inventory: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        media_type = str(item.get("media_type") or "").strip().lower()
        if media_type not in {"image", "video"}:
            continue
        raw_object_id = str(item.get("object_id") or "").strip()
        object_id = raw_object_id if raw_object_id.isdigit() else None
        stable_link = _safe_href(item.get("unified_link"))
        if stable_link:
            parsed = urlparse(stable_link)
            if parsed.hostname != PORTAL_HOST or not parsed.path.startswith(
                ("/picture/", "/media/")
            ):
                stable_link = None
        key = object_id or stable_link
        if not key:
            continue
        inventory.setdefault(
            key,
            {
                "object_id": object_id,
                "media_type": media_type,
                "title": str(item.get("title") or "").strip() or None,
                "unified_link": stable_link,
                "message_id": (
                    str(item.get("message_id") or "").strip() or None
                ),
            },
        )
    return list(inventory.values())


def normalize_related_tasks(
    items: Any,
    *,
    current_task_id: int,
) -> list[dict[str, Any]]:
    """Канонизировать связанные task links и исключить текущую карточку."""
    if not isinstance(items, list):
        return []
    inventory: dict[int, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            target = parse_task_url(str(item.get("url") or ""))
        except BitrixIntakeError:
            continue
        title = str(item.get("title") or "").strip()
        if target.task_id == current_task_id or not title:
            continue
        inventory.setdefault(
            target.task_id,
            {
                "task_id": target.task_id,
                "title": title,
                "url": target.canonical_url,
            },
        )
    return list(inventory.values())


def _normalize_file_attachments(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    inventory: dict[tuple[str, str | None], dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        href = _safe_href(item.get("href"))
        key = (name, href)
        inventory.setdefault(
            key,
            {
                "name": name,
                "href": href,
                "message_id": (
                    str(item.get("message_id") or "").strip() or None
                ),
            },
        )
    return list(inventory.values())


def _normalize_task_files(items: Any) -> list[dict[str, Any]]:
    """Сохранить файлы самой карточки без временных download-токенов."""
    if not isinstance(items, list):
        return []
    inventory: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        object_id = str(item.get("object_id") or "").strip()
        if not name or not object_id:
            continue
        media_type = str(item.get("media_type") or "").strip()
        inventory.setdefault(
            object_id,
            {
                "name": name,
                "href": _safe_href(item.get("href")),
                "message_id": None,
                "object_id": object_id,
                "media_type": media_type or None,
                "source": "TASK_FILE",
            },
        )
    return list(inventory.values())


def validate_task_context(
    context: dict[str, Any],
    *,
    expected_task_id: int,
) -> dict[str, Any]:
    """Доказать полный fresh readiness contract до передачи контекста агенту."""
    failures: list[str] = []
    if context.get("task_id") != expected_task_id:
        failures.append("task_id")
    if not context.get("authenticated"):
        failures.append("authenticated")
    if not str(context.get("title") or "").strip():
        failures.append("title")
    if not str(context.get("description") or "").strip():
        task_fields = context.get("task_fields")
        empty_confirmed = (
            context.get("transport") == "BITRIX_HTTP_API"
            and context.get("description") == ""
            and context.get("description_status") == "empty_confirmed"
            and isinstance(task_fields, dict)
            and str(task_fields.get("id")) == str(expected_task_id)
            and task_fields.get("description") == ""
            and task_fields.get("descriptionChecksum") == hashlib.sha256(b"").hexdigest()
        )
        if not empty_confirmed:
            failures.append("description")
    if not isinstance(context.get("comments"), list):
        failures.append("comments")
    if not context.get("comments_loaded"):
        failures.append("comments_loaded")
    chat_scan = context.get("chat_scan")
    if not isinstance(chat_scan, dict):
        failures.append("chat_scan")
    elif not chat_scan.get("completed") or not chat_scan.get("stabilized"):
        failures.append("chat_scan_complete")
    if not isinstance(context.get("attachments"), list):
        failures.append("attachments")
    if not context.get("attachments_loaded"):
        failures.append("attachments_loaded")
    if failures:
        raise BitrixIntakeError(
            "BITRIX TASK INTAKE BLOCKED: incomplete " + ", ".join(failures)
        )
    return context


def _normalize_external_link(raw_url: str) -> tuple[str, str, str] | None:
    candidate = raw_url.rstrip(".,;:!?)]}\"»")
    parsed = urlparse(candidate)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        return None
    host = parsed.hostname.lower()
    if host == PORTAL_HOST:
        return None
    netloc = host if parsed.port is None else f"{host}:{parsed.port}"
    if host in {"figma.com", "www.figma.com"}:
        kind = "FIGMA"
    elif host.startswith("wiki.yandex."):
        kind = "YANDEX_WIKI"
    else:
        kind = "OTHER"
    # Для Figma сохраняем node-id: без него ссылка не указывает на конкретный
    # фрейм. Остальные query-параметры (например t=) — трекинг, их отбрасываем.
    query = ""
    if kind == "FIGMA":
        node_ids = parse_qs(parsed.query).get("node-id")
        if node_ids:
            query = urlencode({"node-id": node_ids[0]})
    normalized = urlunparse(
        (parsed.scheme.lower(), netloc, parsed.path or "/", "", query, "")
    )
    return normalized, host, kind


def extract_links_from_task_context(
    context: dict[str, Any],
) -> list[dict[str, Any]]:
    """Собрать безопасный deduplicated URL inventory с provenance."""
    sources: list[tuple[str, str]] = []
    description = context.get("description")
    if isinstance(description, str):
        sources.append(("description", description))
    comments = context.get("comments")
    if isinstance(comments, list):
        for index, comment in enumerate(comments):
            if isinstance(comment, str):
                sources.append((f"comments[{index}]", comment))
    messages = context.get("messages")
    if isinstance(messages, list):
        for index, message in enumerate(messages):
            if not isinstance(message, dict):
                continue
            for field in ("text", "quote"):
                value = message.get(field)
                if isinstance(value, str):
                    sources.append((f"messages[{index}].{field}", value))
    attachments = context.get("attachments")
    if isinstance(attachments, list):
        for index, attachment in enumerate(attachments):
            if not isinstance(attachment, dict):
                continue
            for field in ("href", "name"):
                value = attachment.get(field)
                if isinstance(value, str):
                    sources.append((f"attachments[{index}].{field}", value))

    inventory: dict[str, dict[str, Any]] = {}
    for provenance, value in sources:
        for match in HTTP_LINK.findall(_normalize_link_markup(value)):
            normalized = _normalize_external_link(match)
            if normalized is None:
                continue
            url, host, kind = normalized
            item = inventory.setdefault(
                url,
                {
                    "kind": kind,
                    "url": url,
                    "host": host,
                    "provenance": [],
                },
            )
            if provenance not in item["provenance"]:
                item["provenance"].append(provenance)

    result: list[dict[str, Any]] = []
    for index, item in enumerate(inventory.values(), start=1):
        result.append({"id": f"LINK-{index:03d}", **item})
    return result


def _content_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_task_source_manifest(context: dict[str, Any]) -> dict[str, Any]:
    """Построить стабильный manifest для delta-intake без временных URL."""
    task_id = int(context.get("task_id") or 0)
    sources: list[dict[str, Any]] = [
        {
            "id": "BITRIX-DESCRIPTION",
            "type": "BITRIX_DESCRIPTION",
            "sha256": _content_sha256(str(context.get("description") or "")),
        }
    ]
    for index, message in enumerate(context.get("messages") or []):
        if not isinstance(message, dict):
            continue
        message_id = str(message.get("id") or f"INDEX-{index:04d}")
        payload = {
            "text": str(message.get("text") or ""),
            "quote": str(message.get("quote") or ""),
            "edited": bool(message.get("edited")),
        }
        sources.append(
            {
                "id": f"BITRIX-MESSAGE-{message_id}",
                "type": "BITRIX_COMMENT",
                "created_at": message.get("time") or message.get("date_group"),
                "sha256": _content_sha256(payload),
            }
        )
    for index, attachment in enumerate(context.get("attachments") or []):
        if not isinstance(attachment, dict):
            continue
        stable_id = str(
            attachment.get("object_id")
            or attachment.get("message_id")
            or f"INDEX-{index:04d}"
        )
        payload = {
            "name": attachment.get("name"),
            "media_type": attachment.get("media_type"),
            "message_id": attachment.get("message_id"),
            "object_id": attachment.get("object_id"),
            "href": _safe_href(attachment.get("href")),
        }
        sources.append(
            {
                "id": f"BITRIX-ATTACHMENT-{stable_id}-{index:03d}",
                "type": (
                    "BITRIX_MEDIA"
                    if payload["media_type"]
                    else "BITRIX_ATTACHMENT"
                ),
                "media_type": payload["media_type"],
                "analysis_status": (
                    "PENDING" if payload["media_type"] else "NOT_APPLICABLE"
                ),
                "scenario_ids": [],
                "sha256": _content_sha256(payload),
            }
        )
    for link in context.get("links") or []:
        if not isinstance(link, dict):
            continue
        sources.append(
            {
                "id": str(link.get("id") or "LINK-UNKNOWN"),
                "type": str(link.get("kind") or "OTHER"),
                "resolution_status": "PENDING",
                "sha256": _content_sha256(
                    {"url": link.get("url"), "provenance": link.get("provenance")}
                ),
            }
        )
    return {
        "schema_version": 1,
        "task_id": task_id,
        "sources": sources,
        "manifest_sha256": _content_sha256(sources),
    }


def compare_task_source_manifests(
    previous: dict[str, Any],
    current: dict[str, Any],
) -> dict[str, list[str]]:
    """Вернуть только новые, изменённые и удалённые source IDs."""
    before = {
        item["id"]: item["sha256"]
        for item in previous.get("sources") or []
    }
    after = {item["id"]: item["sha256"] for item in current.get("sources") or []}
    return {
        "added": sorted(set(after) - set(before)),
        "changed": sorted(
            key
            for key in set(before) & set(after)
            if before[key] != after[key]
        ),
        "removed": sorted(set(before) - set(after)),
    }


def read_task_context(
    *,
    task_url: str,
    state_path: Path = DEFAULT_STATE_PATH,
    timeout_ms: int = 60_000,
) -> dict[str, Any]:
    """Прочитать одну карточку через изолированную сохранённую сессию."""
    target = parse_task_url(task_url)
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
                    """taskId => Boolean(
                      document.querySelector(
                        `[data-task-full][data-task-id="${taskId}"]`
                      )
                      && document.querySelector(
                        `[data-task-field-id="description"][data-task-id="${taskId}"]`
                      )
                      && document.querySelector(".bx-im-task-chat-header__title")
                      && document.querySelector(
                        ".bx-im-dialog-chat__scroll-container"
                      )
                    )""",
                    arg=str(target.task_id),
                    timeout=timeout_ms,
                )
            except PlaywrightTimeoutError as error:
                raise BitrixIntakeError(
                    "BITRIX TASK INTAKE BLOCKED: карточка или чат не загрузились"
                ) from error
            extracted = page.evaluate(
                _EXTRACT_SCRIPT,
                {
                    "maxPasses": 160,
                    "settleMs": 100,
                    "stablePasses": 2,
                },
            )
            # Встроенная панель и вложения догружаются лениво: если сообщений
            # нет, снимаем карточку повторно, иначе теряются вложения.
            for _ in range(2):
                if extracted.get("messages") or extracted.get("attachments"):
                    break
                page.wait_for_timeout(5000)
                refreshed = page.evaluate(
                    _EXTRACT_SCRIPT,
                    {"maxPasses": 160, "settleMs": 100, "stablePasses": 2},
                )
                if refreshed.get("messages") or refreshed.get("attachments"):
                    if not refreshed.get("chat_id"):
                        refreshed["chat_id"] = extracted.get("chat_id")
                    extracted = refreshed
                    break

            if not extracted.get("chat_id"):
                # Атрибут чата может появиться позже первого снимка карточки.
                for _ in range(3):
                    page.wait_for_timeout(3000)
                    chat_id = page.evaluate(
                        """() => {
                          const nodes = document.querySelectorAll(
                            "[data-chat-id],[data-im-chat-id]"
                          );
                          for (const node of nodes) {
                            const value = node.getAttribute("data-chat-id")
                              || node.getAttribute("data-im-chat-id");
                            if (value) return value;
                          }
                          return null;
                        }"""
                    )
                    if chat_id:
                        extracted["chat_id"] = chat_id
                        break
            messages = list(extracted.get("messages") or [])
            comments = []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                parts = [message.get("quote"), message.get("text")]
                comment = "\n".join(
                    str(part).strip() for part in parts if str(part or "").strip()
                )
                if comment:
                    comments.append(comment)
            media = normalize_task_media(extracted.get("media"))
            files = _normalize_file_attachments(extracted.get("files"))
            task_files = _normalize_task_files(extracted.get("task_files"))
            attachments = [
                *task_files,
                *files,
                *(
                    {
                        "name": item.get("title"),
                        "href": item.get("unified_link"),
                        "message_id": item.get("message_id"),
                        "object_id": item.get("object_id"),
                        "media_type": item.get("media_type"),
                    }
                    for item in media
                ),
            ]
            result = {
                "task_id": target.task_id,
                "url": page.url,
                "authenticated": not _is_login_page(page),
                "title": extracted["title"]["value"],
                "description": extracted["description"]["value"],
                "comments": comments,
                "messages": messages,
                "media": media,
                "task_files": task_files,
                "task_files_count": extracted.get("task_files_count"),
                "attachments": attachments,
                "task_fields": list(extracted.get("task_fields") or []),
                "related_tasks": normalize_related_tasks(
                    extracted.get("related_tasks"),
                    current_task_id=target.task_id,
                ),
                "comments_loaded": extracted["comments_loaded"],
                "attachments_loaded": extracted["attachments_loaded"],
                "attachments_status": extracted.get("attachments_status"),
                "chat_status": extracted.get("chat_status"),
                "chat_id": extracted.get("chat_id"),
                "chat_scan": extracted.get("chat_scan"),
                "selectors": {
                    "title": extracted["title"]["selector"],
                    "description": extracted["description"]["selector"],
                },
            }
            result["links"] = extract_links_from_task_context(result)
            result["source_manifest"] = build_task_source_manifest(result)
            return validate_task_context(
                result,
                expected_task_id=target.task_id,
            )
        finally:
            context.close()
            browser.close()


def _classify_intake_failure(error: Exception) -> BitrixFailureKind:
    message = str(error).upper()
    if "AUTH" in message or "CREDENTIALS" in message:
        return BitrixFailureKind.AUTH
    if "TASK INTAKE" in message or "INCOMPLETE" in message:
        return BitrixFailureKind.INCOMPLETE_CONTEXT
    if isinstance(error, (OSError, PlaywrightError)):
        return BitrixFailureKind.CONNECTIVITY
    return BitrixFailureKind.INCOMPLETE_CONTEXT


def read_task_context_with_recovery(
    *,
    task_url: str,
    env_path: Path,
    state_path: Path = DEFAULT_STATE_PATH,
    timeout_ms: int = 60_000,
    read_context: Callable[..., dict[str, Any]] | None = None,
    bootstrap: Callable[..., Path] | None = None,
) -> BitrixIntakeResult:
    """Прочитать карточку с одной автоматической recovery и одним retry."""
    target = parse_task_url(task_url)
    read_operation = read_context or read_task_context
    bootstrap_operation = bootstrap or bootstrap_storage_state

    try:
        context = read_operation(
            task_url=target.canonical_url,
            state_path=state_path,
            timeout_ms=timeout_ms,
        )
        return BitrixIntakeResult(
            context=validate_task_context(
                context,
                expected_task_id=target.task_id,
            ),
            recovery="not_needed",
        )
    except Exception as first_error:
        first_kind = _classify_intake_failure(first_error)

    if first_kind is BitrixFailureKind.AUTH:
        try:
            bootstrap_operation(
                task_url=target.canonical_url,
                env_path=env_path,
                state_path=state_path,
                headless=True,
                manual=False,
            )
        except Exception as bootstrap_error:
            raise BitrixCanonicalIntakeError(
                BitrixFailureKind.AUTH,
                str(bootstrap_error),
            ) from bootstrap_error
        recovery = "credentials_bootstrap"
    else:
        recovery = "read_retry"

    try:
        context = read_operation(
            task_url=target.canonical_url,
            state_path=state_path,
            timeout_ms=timeout_ms,
        )
        return BitrixIntakeResult(
            context=validate_task_context(
                context,
                expected_task_id=target.task_id,
            ),
            recovery=recovery,
        )
    except Exception as final_error:
        raise BitrixCanonicalIntakeError(
            _classify_intake_failure(final_error),
            str(final_error),
        ) from final_error


def write_task_context(context: dict[str, Any], output_path: Path) -> Path:
    """Записать task-scoped evidence только в ignored .reports."""
    resolved = output_path.resolve()
    reports_root = (Path.cwd() / ".reports").resolve()
    if reports_root not in resolved.parents:
        raise BitrixIntakeError("BITRIX OUTPUT BLOCKED: разрешён только .reports")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(
        json.dumps(context, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return resolved
