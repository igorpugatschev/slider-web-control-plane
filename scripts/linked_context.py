"""Read-only resolver внешних requirement/design sources Slider AI."""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

from dotenv import dotenv_values
from playwright.sync_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

try:
    from scripts.bitrix_readonly_intake import (
        BitrixIntakeError,
        RedactedSecret,
        _goto_task,
        _single_visible,
        _write_storage_state,
        assert_storage_state_secure,
    )
except ModuleNotFoundError:
    from bitrix_readonly_intake import (  # type: ignore[no-redef]
        BitrixIntakeError,
        RedactedSecret,
        _goto_task,
        _single_visible,
        _write_storage_state,
        assert_storage_state_secure,
    )


YANDEX_WIKI_HOST = "wiki.example.internal"
YANDEX_AUTH_HOST = "auth.cloud.yandex.ru"
YANDEX_WIKI_HOMEPAGE = "https://wiki.example.internal/homepage/"
YANDEX_WIKI_API_ENDPOINT = "https://api.wiki.yandex.net/v1/pages"
YANDEX_WIKI_ORG_HEADERS = {"X-Org-Id", "X-Cloud-Org-Id"}
FIGMA_HOSTS = {"figma.com", "www.figma.com"}
FIGMA_PATH = re.compile(r"^/(design|file|proto|board|slides)/[^/]+(?:/.*)?$")
DEFAULT_YANDEX_STATE_PATH = (
    Path.home() / ".codex" / "browser-state" / "slider-ai-yandex-wiki.json"
)


class LinkKind(str, Enum):
    YANDEX_WIKI = "YANDEX_WIKI"
    FIGMA = "FIGMA"


class LinkedFailureKind(str, Enum):
    CONNECTIVITY = "CONNECTIVITY"
    AUTH = "AUTH"
    ACCESS = "ACCESS"
    INCOMPLETE_CONTEXT = "INCOMPLETE_CONTEXT"


class YandexWikiChannel(str, Enum):
    PUBLIC_API = "yandex-wiki-public-api-v1"
    BROWSER_READONLY = "yandex-wiki-browser-readonly"


class LinkedContextError(RuntimeError):
    """Typed blocker linked-context без credential/content payload."""

    def __init__(self, failure_kind: LinkedFailureKind, reason: str) -> None:
        self.failure_kind = failure_kind
        super().__init__(
            f"LINKED CONTEXT BLOCKED [{failure_kind.value}]: {reason}"
        )


@dataclass(frozen=True)
class LinkedTarget:
    kind: LinkKind
    canonical_url: str
    host: str
    path: str


@dataclass(frozen=True)
class LinkedCredentials:
    login: RedactedSecret
    password: RedactedSecret

    def __repr__(self) -> str:
        return "LinkedCredentials(login=<redacted>, password=<redacted>)"


@dataclass(frozen=True)
class YandexWikiApiCredentials:
    oauth_token: RedactedSecret
    org_id: RedactedSecret
    org_header: str

    def __repr__(self) -> str:
        return (
            "YandexWikiApiCredentials("
            "oauth_token=<redacted>, org_id=<redacted>, "
            f"org_header={self.org_header!r})"
        )


@dataclass(frozen=True)
class YandexWikiApiResponse:
    status: int
    payload: Any


@dataclass(frozen=True)
class LinkedResolution:
    context: dict[str, Any]
    recovery: str


def _canonical_target(
    url: str,
    *,
    kind: LinkKind,
    allowed_hosts: set[str],
    path_pattern: re.Pattern[str] | None = None,
) -> LinkedTarget:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or host not in allowed_hosts
        or parsed.port is not None
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path.startswith("/")
        or (path_pattern is not None and path_pattern.fullmatch(parsed.path) is None)
    ):
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            f"{kind.value} URL запрещён allowlist",
        )
    canonical_url = urlunparse(("https", host, parsed.path, "", "", ""))
    return LinkedTarget(
        kind=kind,
        canonical_url=canonical_url,
        host=host,
        path=parsed.path,
    )


def parse_yandex_wiki_url(url: str) -> LinkedTarget:
    return _canonical_target(
        url,
        kind=LinkKind.YANDEX_WIKI,
        allowed_hosts={YANDEX_WIKI_HOST},
    )


def yandex_wiki_slug(url: str) -> str:
    target = parse_yandex_wiki_url(url)
    decoded_path = unquote(target.path)
    segments = [segment for segment in decoded_path.split("/") if segment]
    if (
        not segments
        or any(segment in {".", ".."} for segment in segments)
        or "\\" in decoded_path
        or "%2f" in target.path.lower()
        or "%5c" in target.path.lower()
    ):
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            "YANDEX_WIKI URL содержит небезопасный slug",
        )
    return "/".join(segments)


def parse_figma_public_url(url: str) -> LinkedTarget:
    return _canonical_target(
        url,
        kind=LinkKind.FIGMA,
        allowed_hosts=FIGMA_HOSTS,
        path_pattern=FIGMA_PATH,
    )


def is_allowed_yandex_auth_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == YANDEX_AUTH_HOST
        and parsed.port is None
        and parsed.username is None
        and parsed.password is None
    )


def load_yandex_credentials(env_path: Path) -> LinkedCredentials:
    values = dotenv_values(env_path)
    login = str(values.get("yandex_login") or "").strip()
    password = str(values.get("yandex_password") or "")
    if not login or not password:
        raise LinkedContextError(
            LinkedFailureKind.AUTH,
            "нужны yandex_login и yandex_password в локальном .env",
        )
    return LinkedCredentials(
        login=RedactedSecret(login),
        password=RedactedSecret(password),
    )


def select_yandex_wiki_channel(env_path: Path) -> YandexWikiChannel:
    """Выбрать один canonical read-only channel без silent fallback."""
    values = dotenv_values(env_path)
    oauth_token = str(values.get("yandex_wiki_oauth_token") or "").strip()
    org_id = str(values.get("yandex_wiki_org_id") or "").strip()
    login = str(values.get("yandex_login") or "").strip()
    password = str(values.get("yandex_password") or "")

    if bool(oauth_token) != bool(org_id):
        raise LinkedContextError(
            LinkedFailureKind.AUTH,
            "частичная Yandex Wiki OAuth конфигурация запрещена",
        )
    if oauth_token and org_id:
        return YandexWikiChannel.PUBLIC_API
    if login and password:
        return YandexWikiChannel.BROWSER_READONLY
    raise LinkedContextError(
        LinkedFailureKind.AUTH,
        "нужна полная пара Yandex Wiki OAuth либо yandex_login/yandex_password",
    )


def load_yandex_wiki_api_credentials(
    env_path: Path,
) -> YandexWikiApiCredentials:
    values = dotenv_values(env_path)
    oauth_token = str(values.get("yandex_wiki_oauth_token") or "").strip()
    org_id = str(values.get("yandex_wiki_org_id") or "").strip()
    org_header = str(
        values.get("yandex_wiki_org_header") or "X-Org-Id"
    ).strip()
    if not oauth_token or not org_id:
        raise LinkedContextError(
            LinkedFailureKind.AUTH,
            "нужны yandex_wiki_oauth_token и yandex_wiki_org_id "
            "в локальном .env",
        )
    if org_header not in YANDEX_WIKI_ORG_HEADERS:
        raise LinkedContextError(
            LinkedFailureKind.AUTH,
            "yandex_wiki_org_header должен быть X-Org-Id "
            "или X-Cloud-Org-Id",
        )
    return YandexWikiApiCredentials(
        oauth_token=RedactedSecret(oauth_token),
        org_id=RedactedSecret(org_id),
        org_header=org_header,
    )


def _yandex_wiki_api_transport(
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    timeout: float,
) -> YandexWikiApiResponse:
    if method != "GET":
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            "Yandex Wiki Public API transport разрешает только GET",
        )
    request = Request(url=url, headers=headers, method="GET")
    try:
        override = os.environ.get("SSL_CERT_FILE")
        if override and Path(override).is_file():
            context = ssl.create_default_context(cafile=override)
        else:
            import certifi

            context = ssl.create_default_context(cafile=certifi.where())
        with urlopen(request, timeout=timeout, context=context) as response:
            status = int(response.status)
            raw = response.read(1_000_001)
    except HTTPError as error:
        return YandexWikiApiResponse(status=int(error.code), payload={})
    except (URLError, socket.timeout, TimeoutError, OSError) as error:
        raise LinkedContextError(
            LinkedFailureKind.CONNECTIVITY,
            "Yandex Wiki Public API transport недоступен",
        ) from error
    if len(raw) > 1_000_000:
        raise LinkedContextError(
            LinkedFailureKind.INCOMPLETE_CONTEXT,
            "Yandex Wiki Public API response превышает bounded limit",
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LinkedContextError(
            LinkedFailureKind.INCOMPLETE_CONTEXT,
            "Yandex Wiki Public API вернул malformed JSON",
        ) from error
    return YandexWikiApiResponse(status=status, payload=payload)


def _yandex_wiki_api_failure(status: int) -> LinkedContextError:
    if status == 401:
        kind = LinkedFailureKind.AUTH
        reason = "Yandex Wiki Public API отклонил OAuth"
    elif status == 403:
        kind = LinkedFailureKind.ACCESS
        reason = "Yandex Wiki Public API запретил доступ к странице"
    elif status == 404:
        kind = LinkedFailureKind.INCOMPLETE_CONTEXT
        reason = "Yandex Wiki Public API не нашёл страницу"
    elif status >= 500:
        kind = LinkedFailureKind.CONNECTIVITY
        reason = "Yandex Wiki Public API временно недоступен"
    else:
        kind = LinkedFailureKind.INCOMPLETE_CONTEXT
        reason = "Yandex Wiki Public API вернул неприемлемый ответ"
    return LinkedContextError(kind, reason)


def _page_payload(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    if isinstance(payload.get("page"), dict):
        return payload["page"]
    for key in ("data", "results", "items"):
        value = payload.get(key)
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value[0]
        if isinstance(value, dict):
            return value
    return payload


def _text_value(payload: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = value.get("text")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return ""


def read_yandex_wiki_api_context(
    *,
    url: str,
    env_path: Path,
    timeout_seconds: float = 30.0,
    transport: Callable[..., YandexWikiApiResponse] | None = None,
) -> dict[str, Any]:
    target = parse_yandex_wiki_url(url)
    slug = yandex_wiki_slug(url)
    credentials = load_yandex_wiki_api_credentials(env_path)
    operation = transport or _yandex_wiki_api_transport
    response = operation(
        method="GET",
        url=f"{YANDEX_WIKI_API_ENDPOINT}?{urlencode({'slug': slug, 'fields': 'content'})}",
        headers={
            "Authorization": f"OAuth {credentials.oauth_token}",
            credentials.org_header: str(credentials.org_id),
            "Accept": "application/json",
        },
        timeout=timeout_seconds,
    )
    if response.status != 200:
        raise _yandex_wiki_api_failure(response.status)
    page = _page_payload(response.payload)
    title = _text_value(page, "title", "name")
    body = _text_value(page, "content", "body", "source")
    resolved_slug = _text_value(page, "slug") or slug
    updated = _text_value(
        page,
        "updatedAt",
        "updated_at",
        "modifiedAt",
        "modified_at",
    ) or None
    if not title or not body:
        raise LinkedContextError(
            LinkedFailureKind.INCOMPLETE_CONTEXT,
            "Yandex Wiki Public API вернул неполный page context",
        )
    return _validate_yandex_context(
        {
            "kind": LinkKind.YANDEX_WIKI.value,
            "url": target.canonical_url,
            "authenticated": True,
            "channel": "yandex-wiki-public-api-v1",
            "title": title,
            "body": body,
            "slug": resolved_slug,
            "updated": updated,
        },
        target,
    )


def _is_exact_target_url(url: str, target: LinkedTarget) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == target.host
        and parsed.path == target.path
    )


def bootstrap_yandex_wiki_state(
    *,
    url: str,
    env_path: Path,
    state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    headless: bool = True,
) -> Path:
    """Создать отдельный secure Yandex Wiki state без ручного login."""
    target = parse_yandex_wiki_url(url)
    credentials = load_yandex_credentials(env_path)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=headless, **({"channel": "chrome"} if not headless else {})
        )
        context = browser.new_context(locale="ru-RU")
        page = context.new_page()
        try:
            _goto_task(page, target.canonical_url)
            if not _is_exact_target_url(page.url, target):
                if not is_allowed_yandex_auth_url(page.url):
                    raise LinkedContextError(
                        LinkedFailureKind.AUTH,
                        "запрещённый Yandex redirect host",
                    )
                if "captcha" in urlparse(page.url).path.lower():
                    raise LinkedContextError(
                        LinkedFailureKind.AUTH,
                        "Yandex CAPTCHA требует unsupported interaction",
                    )
                try:
                    login = _single_visible(
                        page,
                        (
                            'input[name="login"], input[type="email"], '
                            'input[autocomplete="username"]'
                        ),
                        description="поле Yandex login не определено однозначно",
                    )
                    login.fill(str(credentials.login))
                    next_buttons = page.get_by_role(
                        "button",
                        name=re.compile(
                            r"^(далее|продолжить|next|continue)$",
                            re.IGNORECASE,
                        ),
                    )
                    if next_buttons.count() == 1 and next_buttons.is_visible():
                        next_buttons.click()
                    password = _single_visible(
                        page,
                        (
                            'input[name="password"], input[type="password"], '
                            'input[autocomplete="current-password"]'
                        ),
                        description="поле Yandex password не определено однозначно",
                    )
                except BitrixIntakeError as error:
                    raise LinkedContextError(
                        LinkedFailureKind.AUTH,
                        "Yandex auth controls недоступны",
                    ) from error
                password.fill(str(credentials.password))
                password.press("Enter")
                page.wait_for_load_state("domcontentloaded")
                _goto_task(page, target.canonical_url)
            if not _is_exact_target_url(page.url, target):
                raise LinkedContextError(
                    LinkedFailureKind.AUTH,
                    "Yandex Wiki session не подтверждена",
                )
            _write_storage_state(context, state_path)
            return state_path
        finally:
            context.close()
            browser.close()


_YANDEX_EXTRACT_SCRIPT = """
() => {
  const visibleText = (node) =>
    node ? (node.innerText || node.textContent || "").trim() : "";
  const firstText = (selectors) => {
    for (const selector of selectors) {
      const value = visibleText(document.querySelector(selector));
      if (value) return value;
    }
    return "";
  };
  const title = firstText([
    "h1",
    "[data-testid='page-title']",
    "[class*='page-title']"
  ]) || document.title;
  const body = firstText([
    "main",
    "[data-testid='wiki-page-content']",
    ".yfm",
    "[class*='page-content']"
  ]);
  const updatedNode = document.querySelector(
    "time[datetime], [data-testid*='updated'], [class*='updated']"
  );
  return {
    title,
    body,
    updated: updatedNode
      ? (updatedNode.getAttribute("datetime") || visibleText(updatedNode) || null)
      : null
  };
}
"""


def _validate_yandex_context(
    context: dict[str, Any],
    target: LinkedTarget,
) -> dict[str, Any]:
    failures: list[str] = []
    if context.get("kind") != LinkKind.YANDEX_WIKI.value:
        failures.append("kind")
    if not _is_exact_target_url(str(context.get("url") or ""), target):
        failures.append("url")
    if context.get("authenticated") is not True:
        failures.append("authenticated")
    if not str(context.get("title") or "").strip():
        failures.append("title")
    if not str(context.get("body") or "").strip():
        failures.append("body")
    if failures:
        raise LinkedContextError(
            LinkedFailureKind.INCOMPLETE_CONTEXT,
            "Yandex Wiki incomplete " + ", ".join(failures),
        )
    context["body"] = str(context["body"])
    return context


def read_yandex_wiki_context(
    *,
    url: str,
    state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    timeout_ms: int = 60_000,
) -> dict[str, Any]:
    target = parse_yandex_wiki_url(url)
    try:
        assert_storage_state_secure(state_path)
    except BitrixIntakeError as error:
        raise LinkedContextError(
            LinkedFailureKind.AUTH,
            "YANDEX AUTH REFRESH REQUIRED",
        ) from error
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(state_path), locale="ru-RU")
        page = context.new_page()
        try:
            _goto_task(page, target.canonical_url, timeout_ms=timeout_ms)
            if is_allowed_yandex_auth_url(page.url):
                raise LinkedContextError(
                    LinkedFailureKind.AUTH,
                    "YANDEX AUTH REFRESH REQUIRED",
                )
            if not _is_exact_target_url(page.url, target):
                raise LinkedContextError(
                    LinkedFailureKind.AUTH,
                    "Yandex Wiki вернул неожиданный host/path",
                )
            try:
                page.wait_for_function(
                    """() => Boolean(
                      document.title
                      && document.body
                      && (document.body.innerText || "").trim()
                    )""",
                    timeout=timeout_ms,
                )
            except PlaywrightTimeoutError as error:
                raise LinkedContextError(
                    LinkedFailureKind.INCOMPLETE_CONTEXT,
                    "Yandex Wiki content не загрузился",
                ) from error
            extracted = page.evaluate(_YANDEX_EXTRACT_SCRIPT)
            return _validate_yandex_context(
                {
                    "kind": LinkKind.YANDEX_WIKI.value,
                    "url": target.canonical_url,
                    "authenticated": True,
                    "channel": YandexWikiChannel.BROWSER_READONLY.value,
                    "title": extracted["title"],
                    "body": extracted["body"],
                    "updated": extracted["updated"],
                },
                target,
            )
        finally:
            context.close()
            browser.close()


def _linked_failure(error: Exception) -> LinkedContextError:
    if isinstance(error, LinkedContextError):
        return error
    if isinstance(error, (OSError, PlaywrightError)):
        return LinkedContextError(
            LinkedFailureKind.CONNECTIVITY,
            "browser/network transport недоступен",
        )
    return LinkedContextError(
        LinkedFailureKind.INCOMPLETE_CONTEXT,
        "linked context не прошёл validation",
    )


def resolve_yandex_wiki_browser_readonly(
    *,
    url: str,
    env_path: Path,
    state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    timeout_ms: int = 60_000,
    read_context: Callable[..., dict[str, Any]] | None = None,
    bootstrap: Callable[..., Path] | None = None,
) -> LinkedResolution:
    target = parse_yandex_wiki_url(url)
    read_operation = read_context or read_yandex_wiki_context
    bootstrap_operation = bootstrap or bootstrap_yandex_wiki_state
    try:
        context = read_operation(
            url=target.canonical_url,
            state_path=state_path,
            timeout_ms=timeout_ms,
        )
        validated = _validate_yandex_context(context, target)
        validated["channel"] = YandexWikiChannel.BROWSER_READONLY.value
        return LinkedResolution(
            context=validated,
            recovery="not_needed",
        )
    except Exception as first_error:
        first_failure = _linked_failure(first_error)

    if first_failure.failure_kind is LinkedFailureKind.AUTH:
        try:
            bootstrap_operation(
                url=target.canonical_url,
                env_path=env_path,
                state_path=state_path,
                headless=True,
            )
        except Exception as bootstrap_error:
            raise _linked_failure(bootstrap_error) from bootstrap_error
        recovery = "credentials_bootstrap"
    elif first_failure.failure_kind in {
        LinkedFailureKind.CONNECTIVITY,
        LinkedFailureKind.INCOMPLETE_CONTEXT,
    }:
        recovery = "read_retry"
    else:
        raise first_failure

    try:
        context = read_operation(
            url=target.canonical_url,
            state_path=state_path,
            timeout_ms=timeout_ms,
        )
        validated = _validate_yandex_context(context, target)
        validated["channel"] = YandexWikiChannel.BROWSER_READONLY.value
        return LinkedResolution(
            context=validated,
            recovery=recovery,
        )
    except Exception as final_error:
        raise _linked_failure(final_error) from final_error


def resolve_yandex_wiki_browser_diagnostic(
    *,
    url: str,
    env_path: Path,
    state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    timeout_ms: int = 60_000,
    read_context: Callable[..., dict[str, Any]] | None = None,
    bootstrap: Callable[..., Path] | None = None,
) -> LinkedResolution:
    """Явный diagnostic alias того же bounded read-only browser channel."""
    return resolve_yandex_wiki_browser_readonly(
        url=url,
        env_path=env_path,
        state_path=state_path,
        timeout_ms=timeout_ms,
        read_context=read_context,
        bootstrap=bootstrap,
    )


def _resolve_yandex_wiki_api_with_recovery(
    *,
    url: str,
    env_path: Path,
    timeout_ms: int,
    read_context: Callable[..., dict[str, Any]] | None,
) -> LinkedResolution:
    target = parse_yandex_wiki_url(url)
    operation = read_context or read_yandex_wiki_api_context
    for attempt in range(2):
        try:
            context = operation(
                url=target.canonical_url,
                env_path=env_path,
                timeout_seconds=timeout_ms / 1_000,
            )
            validated = _validate_yandex_context(context, target)
            validated["channel"] = YandexWikiChannel.PUBLIC_API.value
            return LinkedResolution(
                context=validated,
                recovery="not_needed" if attempt == 0 else "api_read_retry",
            )
        except Exception as error:
            failure = _linked_failure(error)
            if (
                attempt == 0
                and failure.failure_kind is LinkedFailureKind.CONNECTIVITY
            ):
                continue
            raise failure from error
    raise AssertionError("unreachable")


def resolve_yandex_wiki_with_recovery(
    *,
    url: str,
    env_path: Path,
    state_path: Path | None = None,
    timeout_ms: int = 60_000,
    read_context: Callable[..., dict[str, Any]] | None = None,
    bootstrap: Callable[..., Path] | None = None,
    api_read_context: Callable[..., dict[str, Any]] | None = None,
    browser_read_context: Callable[..., dict[str, Any]] | None = None,
    browser_bootstrap: Callable[..., Path] | None = None,
) -> LinkedResolution:
    """Выбрать API либо secure browser channel до первого read."""
    channel = select_yandex_wiki_channel(env_path)
    if channel is YandexWikiChannel.PUBLIC_API:
        return _resolve_yandex_wiki_api_with_recovery(
            url=url,
            env_path=env_path,
            timeout_ms=timeout_ms,
            read_context=api_read_context or read_context,
        )
    return resolve_yandex_wiki_browser_readonly(
        url=url,
        env_path=env_path,
        state_path=state_path or DEFAULT_YANDEX_STATE_PATH,
        timeout_ms=timeout_ms,
        read_context=browser_read_context or read_context,
        bootstrap=browser_bootstrap or bootstrap,
    )


def resolve_yandex_wiki_readiness(
    *,
    env_path: Path,
    state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    resolver: Callable[..., LinkedResolution] | None = None,
) -> LinkedResolution:
    """Доказать canonical read-only access к exact Wiki homepage."""
    operation = resolver or resolve_yandex_wiki_with_recovery
    return operation(
        url=YANDEX_WIKI_HOMEPAGE,
        env_path=env_path,
        state_path=state_path,
    )


_FIGMA_EXTRACT_SCRIPT = """
() => {
  const text = (node) => node ? (node.innerText || node.textContent || "").trim() : "";
  const body = text(document.body);
  const values = (selectors) => Array.from(
    document.querySelectorAll(selectors)
  ).map(text).filter(Boolean).filter((value, index, items) =>
    items.indexOf(value) === index
  ).slice(0, 50);
  return {
    title: document.title || text(document.querySelector("h1")),
    pages: values("[data-testid*='page'], [aria-label*='Page']"),
    frames: values("[data-testid*='frame'], [aria-label*='Frame']"),
    text: body.slice(0, 20000),
    access_gate: /sign in|log in|войти/i.test(body)
  };
}
"""


def read_figma_public_context(
    *,
    url: str,
    timeout_ms: int = 60_000,
) -> dict[str, Any]:
    target = parse_figma_public_url(url)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(locale="ru-RU")
        page = context.new_page()
        try:
            _goto_task(page, target.canonical_url, timeout_ms=timeout_ms)
            if urlparse(page.url).hostname not in FIGMA_HOSTS:
                raise LinkedContextError(
                    LinkedFailureKind.ACCESS,
                    "Figma public redirect вышел за allowlist",
                )
            extracted = page.evaluate(_FIGMA_EXTRACT_SCRIPT)
            if extracted["access_gate"]:
                raise LinkedContextError(
                    LinkedFailureKind.ACCESS,
                    "Figma public content требует unsupported interaction",
                )
            if not str(extracted["title"] or "").strip() or not (
                extracted["pages"]
                or extracted["frames"]
                or str(extracted["text"] or "").strip()
            ):
                raise LinkedContextError(
                    LinkedFailureKind.INCOMPLETE_CONTEXT,
                    "Figma public context неполный",
                )
            return {
                "kind": LinkKind.FIGMA.value,
                "url": target.canonical_url,
                "title": extracted["title"],
                "pages": extracted["pages"],
                "frames": extracted["frames"],
                "text": extracted["text"],
            }
        finally:
            context.close()
            browser.close()


def resolve_figma_public(
    *,
    url: str,
    timeout_ms: int = 60_000,
    reader: Callable[..., dict[str, Any]] | None = None,
) -> LinkedResolution:
    target = parse_figma_public_url(url)
    read_operation = reader or read_figma_public_context
    try:
        context = read_operation(url=target.canonical_url, timeout_ms=timeout_ms)
        _validate_figma_page(context)
        return LinkedResolution(context=context, recovery="not_needed")
    except Exception as first_error:
        first_failure = _linked_failure(first_error)
    if first_failure.failure_kind is LinkedFailureKind.ACCESS:
        raise first_failure
    try:
        context = read_operation(url=target.canonical_url, timeout_ms=timeout_ms)
        _validate_figma_page(context)
        return LinkedResolution(context=context, recovery="read_retry")
    except Exception as final_error:
        raise _linked_failure(final_error) from final_error


def _validate_figma_page(context: dict[str, Any]) -> None:
    """Не считать страницу ошибки CDN прочитанным Figma-макетом."""
    title = str(context.get("title") or "").lower()
    body = str(context.get("text") or "").lower()
    if ("error" in title and "request could not be satisfied" in title) or (
        "403 error" in body and "request blocked" in body
    ):
        raise LinkedContextError(
            LinkedFailureKind.ACCESS,
            "Figma CDN вернул страницу 403 вместо содержимого макета",
        )


def resolve_supported_links(
    links: list[dict[str, Any]],
    *,
    env_path: Path,
    yandex_state_path: Path = DEFAULT_YANDEX_STATE_PATH,
    yandex_resolver: Callable[..., LinkedResolution] | None = None,
    yandex_readiness: Callable[..., LinkedResolution] | None = None,
    figma_resolver: Callable[..., LinkedResolution] | None = None,
) -> list[dict[str, Any]]:
    yandex_operation = yandex_resolver or resolve_yandex_wiki_with_recovery
    readiness_operation = yandex_readiness or resolve_yandex_wiki_readiness
    figma_operation = figma_resolver or resolve_figma_public
    resolved: list[dict[str, Any]] = []
    readiness_result: LinkedResolution | None = None
    readiness_error: LinkedContextError | None = None
    if any(link.get("kind") == LinkKind.YANDEX_WIKI.value for link in links):
        try:
            readiness_result = readiness_operation(
                env_path=env_path,
                state_path=yandex_state_path,
            )
        except LinkedContextError as error:
            readiness_error = error
    for link in links:
        base = {
            "link_id": link["id"],
            "kind": link["kind"],
            "url": link["url"],
            "host": link["host"],
            "provenance": list(link.get("provenance") or []),
        }
        if link["kind"] == LinkKind.YANDEX_WIKI.value:
            if readiness_error is not None:
                resolved.append(
                    {
                        **base,
                        "status": "BLOCKED",
                        "failure_kind": readiness_error.failure_kind.value,
                        "reason": str(readiness_error),
                    }
                )
                continue
            operation = lambda: yandex_operation(
                url=link["url"],
                env_path=env_path,
                state_path=yandex_state_path,
            )
        elif link["kind"] == LinkKind.FIGMA.value:
            operation = lambda: figma_operation(url=link["url"])
        else:
            resolved.append({**base, "status": "SKIPPED_UNSUPPORTED"})
            continue
        try:
            result = operation()
            resolved.append(
                {
                    **base,
                    "status": "RESOLVED",
                    **(
                        {
                            "readiness_recovery": readiness_result.recovery,
                        }
                        if (
                            link["kind"] == LinkKind.YANDEX_WIKI.value
                            and readiness_result is not None
                        )
                        else {}
                    ),
                    "recovery": result.recovery,
                    "context": result.context,
                }
            )
        except LinkedContextError as error:
            resolved.append(
                {
                    **base,
                    "status": "BLOCKED",
                    "failure_kind": error.failure_kind.value,
                    "reason": str(error),
                }
            )
    return resolved
