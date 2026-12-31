#!/usr/bin/env python3
"""Портативное чтение публичной Figma: скриншот фрейма и дерево слоёв.

Канал подтверждён владельцем: только публичные файлы, без корпоративных сессий.
Браузер — Playwright (свой headless или CDP-подключение), не плагин клиента.

Что доступно анонимно: отрендеренный canvas (PNG) и панель слоёв с именами и
id узлов. Что недоступно: inspect/Dev Mode с CSS-значениями — Figma требует
регистрацию, поэтому это typed gap, а не выдуманные измерения.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, NoReturn


FIGMA_API = "https://api.figma.com/v1"
# Токенов может быть несколько: корпоративный имеет приоритет (шире scopes).
TOKEN_KEYS = ("corp_figma_token", "figma_token")
TOKEN_KEY = TOKEN_KEYS[-1]
DEFAULT_STATE = ".reports/figma/auth-state.json"
CREDENTIAL_KEYS = ("FIGMA_EMAIL", "FIGMA_PASSWORD")
FILE_KEY_PATTERN = re.compile(r"/(?:design|file)/([A-Za-z0-9]+)")
API_ERROR_GAPS = {401: "AUTH", 403: "ACCESS", 404: "NODE_NOT_FOUND", 429: "RATE_LIMITED"}
DEV_MODE_TOGGLE = '[data-testid="toolbelt-mode-option-handoff"]'


CONSENT_PATTERN = re.compile(r"do not allow cookies|dismiss|отклонить", re.I)
LOGIN_GATE_PATTERN = re.compile(r"sign up to comment, edit, inspect|you need access|request access", re.I)
LAYER_SELECTOR = '[data-testid="layer-row"], [data-testid="layer-row-with-children"]'
NODE_ID_PATTERN = re.compile(r"node-id=([0-9]+)-([0-9]+)")
ROW_NODE_PATTERN = re.compile(r"^([0-9]+:[0-9]+)-layers-panel-row$")


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def fail(kind: str, message: str, **extra: Any) -> NoReturn:
    emit({"ok": False, "typed_gap": kind, "message": message, **extra})
    raise SystemExit(2)


def parse_node_id(url: str) -> str | None:
    match = NODE_ID_PATTERN.search(url or "")
    if not match:
        return None
    return f"{match.group(1)}:{match.group(2)}"


def normalize_layers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    base_x = min(row.get("x", 0.0) for row in rows)
    seen: set[str] = set()
    layers: list[dict[str, Any]] = []
    for row in rows:
        node_id = row.get("node_id")
        name = (row.get("name") or "").strip()
        if not name or (node_id and node_id in seen):
            continue
        if node_id:
            seen.add(node_id)
        layers.append(
            {
                "node_id": node_id,
                "name": name,
                "depth": max(0, round((row.get("x", base_x) - base_x) / 8)),
                "selected": bool(row.get("selected")),
            }
        )
    return layers


def require_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail(
            "NO_BROWSER",
            "нет playwright; установите через ./.venv/bin/python -m pip install -r requirements-tools.txt",
        )
    return sync_playwright


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36"
)


def open_browser(
    playwright: Any,
    cdp_url: str | None,
    timeout_ms: int,
    storage_state: str | None = None,
) -> tuple[Any, str, Any]:
    if cdp_url:
        browser = playwright.chromium.connect_over_cdp(cdp_url, timeout=timeout_ms)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        return browser, "cdp", context
    # Встроенный headless не регистрирует Google Chrome как macOS-приложение.
    try:
        browser = playwright.chromium.launch(headless=True)
    except Exception:  # noqa: BLE001 - macOS bundled shell fallback
        browser = playwright.chromium.launch(headless=True, channel="chrome")
    context = browser.new_context(
        viewport={"width": 1600, "height": 1000},
        locale="ru-RU",
        user_agent=DEFAULT_USER_AGENT,
        storage_state=storage_state,
    )
    return browser, "headless-chromium", context


DEV_MODE_LABELS = (
    "Fill", "Stroke", "Typography", "Auto layout", "Layout", "Width", "Height",
    "Corner radius", "Opacity", "Padding", "Spacing", "Text", "Color", "Export",
)


def collect_dev_mode_raw(page: Any, out_dir: Path, name: str) -> dict[str, Any]:
    """Переключает Dev Mode и сохраняет сырой срез панели свойств.

    Селекторы панели в Figma не документированы, поэтому первый проход сохраняет
    текст и кандидатов-`data-testid`: структурированный ledger строится только
    после проверки на реальном выводе.
    """
    switched = False
    toggle = page.locator(DEV_MODE_TOGGLE)
    if toggle.count():
        try:
            toggle.first.click()
            page.wait_for_timeout(5000)
            switched = True
        except Exception:
            switched = False
    body = page.inner_text("body")
    labels = [label for label in DEV_MODE_LABELS if re.search(rf"\b{re.escape(label)}\b", body)]
    testids = page.eval_on_selector_all(
        "[data-testid]",
        "els => Array.from(new Set(els.map(e => e.getAttribute('data-testid'))))"
        ".filter(t => /propert|inspect|handoff|style|panel|code/i.test(t)).slice(0, 40)",
    )
    payload = {
        "dev_mode_switched": switched,
        "panel_labels": labels,
        "candidate_testids": testids,
        "panel_text": body[:4000],
    }
    artifact = out_dir / f"{name}-devmode-raw.json"
    artifact.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload["artifact"] = str(artifact)
    return payload


def dismiss_consent(page: Any) -> bool:
    try:
        page.get_by_role("button", name=CONSENT_PATTERN).first.click(timeout=3000)
        return True
    except Exception:
        return False


def collect_layers(page: Any) -> list[dict[str, Any]]:
    script = """
    (selector) => Array.from(document.querySelectorAll(selector)).map((el) => {
      const row = el.querySelector('[data-testid$="-layers-panel-row"]');
      const rect = el.getBoundingClientRect();
      return {
        node_id: row ? (row.getAttribute('data-testid') || '').replace('-layers-panel-row', '') : null,
        name: (el.textContent || '').trim(),
        x: rect.x,
        selected: el.getAttribute('aria-selected') === 'true' || /selected/.test(el.className),
      };
    })
    """
    return page.evaluate(script, LAYER_SELECTOR)


def secure_state(path: Path) -> int:
    """Файл сессии — это credential: права не шире 600."""
    mode = path.stat().st_mode & 0o777
    if mode & 0o077:
        path.chmod(0o600)
        mode = 0o600
    return mode


def load_credentials(env_path: Path) -> dict[str, str]:
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key in CREDENTIAL_KEYS:
            values[key] = value.strip().strip('"').strip("'")
    return values


def perform_login(context: Any, page: Any, env_path: Path, timeout_ms: int) -> None:
    credentials = load_credentials(env_path)
    missing = [key for key in CREDENTIAL_KEYS if not credentials.get(key)]
    if missing:
        fail(
            "NO_FIGMA_CREDENTIALS",
            f"в {env_path} нет {', '.join(missing)}; вход невозможен, доступен только публичный просмотр",
        )
    try:
        page.goto("https://www.figma.com/login", wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_selector("#email", timeout=timeout_ms)
        page.fill("#email", credentials["FIGMA_EMAIL"])
        page.fill("#current-password", credentials["FIGMA_PASSWORD"])
        page.press("#current-password", "Enter")
        page.wait_for_timeout(9000)
    except Exception as exc:  # noqa: BLE001 - нужен typed gap
        fail("CONNECTIVITY", f"страница входа недоступна: {type(exc).__name__}")
    if "/login" in page.url:
        body = page.inner_text("body").lower()
        if re.search(r"two-factor|verification code|authenticator|captcha", body):
            fail("MFA_REQUIRED", "вход требует дополнительного подтверждения, автоматизация остановлена")
        fail("AUTH", "вход не выполнен: проверьте FIGMA_EMAIL/FIGMA_PASSWORD")


def goto_with_retries(page: Any, url: str, attempts: int, timeout_ms: int) -> None:
    last = ""
    for index in range(1, attempts + 1):
        try:
            response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if response is not None and response.status in (403, 429):
                fail(
                    "WAF_BLOCKED",
                    f"Figma отклонил запрос ({response.status}); проверьте User-Agent:"
                    " headless-строка блокируется CDN",
                    status=response.status,
                )
            return
        except Exception as exc:  # noqa: BLE001 - домен нестабилен, нужны повторы
            last = type(exc).__name__
            if index < attempts:
                page.wait_for_timeout(5000 * index)
    fail(
        "CONNECTIVITY",
        f"страница файла недоступна после {attempts} попыток ({last}); "
        "figma.com с этой машины отвечает нестабильно",
        attempts=attempts,
    )


def read_figma(args: argparse.Namespace) -> int:
    url = args.url
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout_ms = args.timeout * 1000
    target_node = parse_node_id(url)
    state_path = Path(args.state_path)
    env_path = Path(args.env_path)

    sync_playwright = require_playwright()
    with sync_playwright() as playwright:
        browser = context = page = None
        mode = "headless"
        authenticated = False
        state_mode = None
        try:
            browser, mode, context = open_browser(
                playwright,
                args.cdp_url,
                timeout_ms,
                storage_state=str(state_path) if state_path.exists() else None,
            )
            if state_path.exists():
                state_mode = secure_state(state_path)
            page = context.new_page()
            if not state_path.exists() and not args.anonymous:
                perform_login(context, page, env_path, timeout_ms)
                authenticated = True
                context.storage_state(path=str(state_path))
                state_mode = secure_state(state_path)
            goto_with_retries(page, url, args.attempts, timeout_ms)
            consent_dismissed = dismiss_consent(page)
            try:
                page.wait_for_selector("canvas", timeout=max(timeout_ms, 120_000))
            except Exception:
                body_text = page.inner_text("body")
                if LOGIN_GATE_PATTERN.search(body_text):
                    fail(
                        "LOGIN_REQUIRED",
                        "файл не открылся: нужен вход или доступ к файлу у аккаунта",
                    )
                fail("NAVIGATION_FAILED", "canvas не появился: редактор не загрузился")

            page.wait_for_timeout(2500)
            body_text = page.inner_text("body")
            login_gate = bool(LOGIN_GATE_PATTERN.search(body_text))

            viewport_png = out_dir / f"{args.name}.png"
            page.screenshot(path=str(viewport_png))
            canvas_png = out_dir / f"{args.name}-canvas.png"
            try:
                page.locator("canvas").first.screenshot(path=str(canvas_png))
            except Exception:
                canvas_png = None

            layers = normalize_layers(collect_layers(page))
            found = next((layer for layer in layers if layer["node_id"] == target_node), None)
            raw_properties = None
            if args.dev_mode and not login_gate:
                raw_properties = collect_dev_mode_raw(page, out_dir, args.name)
        finally:
            if context is not None and mode == "headless":
                context.close()
            if browser is not None:
                browser.close()

    properties = (
        {
            "available": True,
            "source": "dev-mode-panel",
            "confidence": "raw-unrefined",
            "raw": raw_properties,
        }
        if raw_properties
        else {
            "available": False,
            "typed_gap": "PROPERTIES_REQUIRES_LOGIN",
            "reason": "inspect/Dev Mode открывается только авторизованному пользователю аккаунта",
        }
    )
    artifacts = [str(viewport_png)] + ([str(canvas_png)] if canvas_png else [])
    emit(
        {
            "ok": True,
            "url": url,
            "mode": mode,
            "authenticated": authenticated,
            "session_state": str(state_path) if state_path.exists() else None,
            "session_state_mode": oct(state_mode) if state_mode else None,
            "consent_dismissed": consent_dismissed,
            "login_gate_detected": login_gate,
            "target_node": target_node,
            "target_found": bool(found),
            "target_name": found["name"] if found else None,
            "layers_total": len(layers),
            "layers": layers[: args.max_layers],
            "artifacts": artifacts,
            "properties_channel": properties,
            "notes": [
                "дерево слоёв доступно анонимно: имена и id узлов",
                "визуальное сравнение возможно по PNG; измерения CSS требуют входа",
            ],
        }
    )
    return 0


def parse_file_key(url: str) -> str | None:
    match = FILE_KEY_PATTERN.search(url or "")
    return match.group(1) if match else None


def resolve_token(env_path: Path, key: str | None = None) -> tuple[str | None, str | None]:
    """Возвращает (имя ключа, значение из .env), не печатая значение."""
    if not env_path.exists():
        return None, None
    wanted = [key.strip().lower()] if key else list(TOKEN_KEYS)
    found: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        if name.lower() in wanted:
            found.setdefault(name.lower(), value.strip().strip('"').strip("'"))
    for name in wanted:
        if found.get(name):
            return name, found[name]
    return None, None


def load_token(env_path: Path, key: str | None = None) -> str | None:
    return resolve_token(env_path, key)[1]


def build_ssl_context() -> Any:
    """Python в .venv не имеет CA-бандла: без этого HTTPS падает с unable to verify."""
    override = os.environ.get("SSL_CERT_FILE")
    if override and Path(override).exists():
        return ssl.create_default_context(cafile=override)
    # Системный бандл содержит корпоративный root CA; certifi в .venv — нет.
    for candidate in (
        "/etc/ssl/cert.pem",
        "/opt/homebrew/etc/ca-certificates/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
    ):
        if Path(candidate).exists():
            return ssl.create_default_context(cafile=candidate)
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def api_get(path: str, token: str, timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(
        f"{FIGMA_API}{path}",
        headers={"X-Figma-Token": token, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=build_ssl_context()) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        gap = API_ERROR_GAPS.get(error.code, "API_ERROR")
        fail(gap, f"Figma API ответил {error.code}", status=error.code, path=path)
    except Exception as exc:  # noqa: BLE001 - нужен typed gap
        fail("CONNECTIVITY", f"Figma API недоступен: {type(exc).__name__}", path=path)


def color_to_hex(color: dict[str, Any] | None) -> str | None:
    if not color:
        return None
    channels = []
    for name in ("r", "g", "b"):
        value = color.get(name, 0)
        channels.append(round(max(0.0, min(1.0, float(value))) * 255))
    return "#{:02X}{:02X}{:02X}".format(*channels)


def build_ledger(node: dict[str, Any], depth: int = 0, collected: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if collected is None:
        collected = []
    box = node.get("absoluteBoundingBox") or {}
    entry: dict[str, Any] = {
        "id": node.get("id"),
        "name": node.get("name"),
        "type": node.get("type"),
        "depth": depth,
        "size": {"width": box.get("width"), "height": box.get("height")},
        "position": {"x": box.get("x"), "y": box.get("y")},
    }
    fills = [
        {"type": fill.get("type"), "color": color_to_hex(fill.get("color")), "opacity": fill.get("opacity")}
        for fill in (node.get("fills") or [])
        if isinstance(fill, dict)
    ]
    if fills:
        entry["fills"] = fills
    for key in ("cornerRadius", "opacity", "strokeWeight"):
        if node.get(key) is not None:
            entry[key] = node[key]
    if node.get("layoutMode") or node.get("itemSpacing") is not None:
        entry["autoLayout"] = {
            "mode": node.get("layoutMode"),
            "itemSpacing": node.get("itemSpacing"),
            "padding": {name: node.get(name) for name in ("paddingLeft", "paddingRight", "paddingTop", "paddingBottom")},
        }
    style = node.get("style") or {}
    if style:
        entry["textStyle"] = {
            "fontFamily": style.get("fontFamily"),
            "fontSize": style.get("fontSize"),
            "fontWeight": style.get("fontWeight"),
            "lineHeightPx": style.get("lineHeightPx"),
            "letterSpacing": style.get("letterSpacing"),
        }
    if node.get("characters"):
        entry["characters"] = str(node["characters"])
    children = node.get("children") or []
    if children:
        entry["children_count"] = len(children)
    collected.append(entry)
    for child in children:
        build_ledger(child, depth + 1, collected)
    return collected


def properties(args: argparse.Namespace) -> int:
    url = args.url
    file_key = parse_file_key(url)
    node_id = parse_node_id(url)
    if not file_key:
        fail("BAD_URL", "не удалось извлечь file key из ссылки Figma")
    token_key, token = resolve_token(Path(args.env_path), args.token_key)
    if not token:
        fail(
            "NO_FIGMA_TOKEN",
            f"в {args.env_path} нет {'/'.join(TOKEN_KEYS)}; token создаётся в настройках Figma и не коммитится",
        )

    query = f"/files/{file_key}/nodes?ids={urllib.parse.quote(node_id)}" if node_id else f"/files/{file_key}"
    payload = api_get(query, token, args.timeout)
    nodes = payload.get("nodes") or {}
    document = (nodes.get(node_id) or {}).get("document") if node_id else payload.get("document")
    if node_id and not document:
        fail("NODE_NOT_FOUND", f"узел {node_id} не найден в файле", file_key=file_key)

    ledger = build_ledger(document)
    artifacts: list[str] = []
    image_path = None
    if args.out_dir:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        ledger_path = out_dir / f"{args.name}-properties.json"
        ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        artifacts.append(str(ledger_path))
        if args.image and node_id:
            image_query = (
                f"/images/{file_key}?ids={urllib.parse.quote(node_id)}"
                f"&format=png&scale={args.scale}"
            )
            image_payload = api_get(image_query, token, args.timeout)
            image_url = (image_payload.get("images") or {}).get(node_id)
            if image_url:
                target = out_dir / f"{args.name}-node.png"
                with urllib.request.urlopen(
                    image_url, timeout=args.timeout, context=build_ssl_context()
                ) as response:
                    target.write_bytes(response.read())
                artifacts.append(str(target))
                image_path = target

    capture = getattr(args, "context_capture", None)
    if capture:
        from slider_context_blobs import put_blob
        document_path = Path(args.out_dir) / f"{args.name}-document.json"
        document_path.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if str(document_path) not in artifacts:
            artifacts.append(str(document_path))
        document_blob = put_blob(Path(args.context_home), document_path)
        image = put_blob(Path(args.context_home), image_path) if image_path else None
        if args.image and not image:
            capture.failed("FIGMA_IMAGE_MISSING")
            return 2
        # Дерево /nodes не содержит подписанных адресов рендера /images.
        receipt = capture.success(
            {"file_key": file_key, "node_id": node_id, "version": payload.get("version"),
             "document": {"sha256": document_blob["sha256"],
                          "size": document_blob["size"]},
             "document_summary": {"id": document.get("id"),
                                  "name": document.get("name"),
                                  "type": document.get("type"),
                                  "nodes_in_ledger": len(ledger)},
             "image_sha256": image["sha256"] if image else None,
             "coverage": {"node_tree": "READ", "image": "READ" if image else "NOT_REQUESTED",
                           "comments": "NOT_READ", "variables": "NOT_READ"}},
            {"provider": "figma", "channel": "figma-rest-api",
             "file_key": file_key, "node_id": node_id},
            blob_hashes=[document_blob["sha256"]] + ([image["sha256"]] if image else []))
        emit({"context_receipt": receipt})

    emit(
        {
            "ok": True,
            "status": "RESOLVED",
            "channel": "figma-rest-api",
            "url": url,
            "file_key": file_key,
            "target_node": node_id,
            "nodes_in_ledger": len(ledger),
            "ledger_head": ledger[: args.max_nodes],
            "artifacts": artifacts,
            "properties_channel": {"available": True, "source": "figma-rest-api",
                                   "token": token_key},
        }
    )
    return 0


def readiness(args: argparse.Namespace) -> int:
    sync_playwright = require_playwright()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            version = browser.version
            browser.close()
    except Exception as exc:  # noqa: BLE001 - нужен typed gap, а не трейс
        fail("NO_BROWSER", f"chromium не запускается: {exc}")
    emit(
        {
            "ok": True,
            "provider": "playwright-chromium",
            "version": version,
            "mode": "headless",
            "cdp_url": args.cdp_url,
            "properties_channel": "PROPERTIES_REQUIRES_LOGIN",
        }
    )
    return 0


def login_command(args: argparse.Namespace) -> int:
    timeout_ms = args.timeout * 1000
    state_path = Path(args.state_path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    sync_playwright = require_playwright()
    with sync_playwright() as playwright:
        browser, _mode, context = open_browser(playwright, None, timeout_ms)
        page = context.new_page()
        try:
            perform_login(context, page, Path(args.env_path), timeout_ms)
            context.storage_state(path=str(state_path))
        finally:
            context.close()
            browser.close()
    emit(
        {
            "ok": True,
            "provider": "figma-session",
            "session_state": str(state_path),
            "session_state_mode": oct(secure_state(state_path)),
        }
    )
    return 0


def filter_comments(items: list[dict[str, Any]], node_id: str | None) -> list[dict[str, Any]]:
    """Комментарии к конкретному узлу: замечания дизайнера по фрейму задачи."""
    if not node_id:
        return items
    return [item for item in items if item.get("node_id") == node_id]


def command_comments(args: argparse.Namespace) -> int:
    url = args.url
    file_key = parse_file_key(url)
    node_id = parse_node_id(url)
    if not file_key:
        fail("BAD_URL", "не удалось извлечь file key из ссылки Figma")
    token_key, token = resolve_token(Path(args.env_path), args.token_key)
    if not token:
        fail("NO_FIGMA_TOKEN", f"в {args.env_path} нет {'/'.join(TOKEN_KEYS)}")

    payload = api_get(f"/files/{file_key}/comments", token, args.timeout)
    items = [
        {
            "id": comment.get("id"),
            "user": (comment.get("user") or {}).get("handle"),
            "created_at": comment.get("created_at"),
            "resolved_at": comment.get("resolved_at"),
            "message": comment.get("message"),
            "node_id": (comment.get("client_meta") or {}).get("node_id"),
        }
        for comment in payload.get("comments") or []
    ]
    for_target = filter_comments(items, node_id)
    result: dict[str, Any] = {
        "ok": True,
        "channel": "figma-rest-api",
        "token": token_key,
        "file_key": file_key,
        "target_node": node_id,
        "comments_total": len(items),
        "comments_for_target": len(for_target),
        "unresolved_total": sum(1 for item in items if not item.get("resolved_at")),
        "target": for_target,
        "comments_head": items[:20],
    }
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["out"] = str(target)
    emit(result)
    return 0


def api_get_soft(path: str, token: str, timeout: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Мягкий GET: ошибка отдельного эндпоинта не прерывает сборку максимума данных."""
    request = urllib.request.Request(
        f"{FIGMA_API}{path}",
        headers={"X-Figma-Token": token, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=build_ssl_context()) as response:
            return json.loads(response.read().decode("utf-8")), None
    except urllib.error.HTTPError as error:
        return None, {
            "typed_gap": API_ERROR_GAPS.get(error.code, "API_ERROR"),
            "status": error.code,
            "path": path,
        }
    except Exception as exc:  # noqa: BLE001 - нужен typed gap
        return None, {"typed_gap": "CONNECTIVITY", "message": type(exc).__name__, "path": path}


def full(args: argparse.Namespace) -> int:
    """Максимум данных файла корпоративным токеном (без OAuth и приложения Figma).

    Собирает: документ целиком, поддерево целевого узла, PNG-рендер, published
    styles, components/component_sets, локальные variables (если доступны),
    карту image-fills и комментарии. Недоступный эндпоинт даёт typed gap, а не
    отменяет остальные артефакты.
    """
    url = args.url
    file_key = parse_file_key(url)
    node_id = parse_node_id(url)
    if not file_key:
        fail("BAD_URL", "не удалось извлечь file key из ссылки Figma")
    token_key, token = resolve_token(Path(args.env_path), args.token_key)
    if not token:
        fail(
            "NO_FIGMA_TOKEN",
            f"в {args.env_path} нет {'/'.join(TOKEN_KEYS)}; token создаётся в настройках Figma и не коммитится",
        )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[str] = []
    typed_gaps: list[dict[str, Any]] = []
    summary: dict[str, Any] = {}
    capture = getattr(args, "context_capture", None)
    captured_artifacts: dict[str, Any] = {}
    image_fills: dict[str, str] = {}
    blob_hashes: list[str] = []
    target_image_sha256 = None

    def store(name: str, payload: Any) -> None:
        target = out_dir / name
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        artifacts.append(str(target))
        if capture and name != "file-images.json":
            from slider_context_blobs import put_blob
            blob = put_blob(capture.client.home, target)
            captured_artifacts[name] = {"sha256": blob["sha256"], "size": blob["size"]}
            blob_hashes.append(blob["sha256"])

    # 1) Документ. depth=0 — весь документ (может быть очень большим), при неудаче
    # понижаем глубину шагами и фиксируем достигнутое значение typed gap-ом.
    if args.depth:
        if capture:
            typed_gaps.append({"typed_gap": "DEPTH_REDUCED", "requested": 0, "achieved": args.depth})
        document, gap = api_get_soft(
            f"/files/{file_key}?depth={max(1, args.depth)}&geometry=paths", token, args.timeout
        )
    else:
        document, gap = api_get_soft(f"/files/{file_key}", token, max(args.timeout, 300))
        if document is None:
            for fallback_depth in (6, 3, 2):
                document, gap = api_get_soft(
                    f"/files/{file_key}?depth={fallback_depth}&geometry=paths", token, args.timeout
                )
                if document is not None:
                    typed_gaps.append(
                        {"typed_gap": "DEPTH_REDUCED", "requested": 0, "achieved": fallback_depth}
                    )
                    summary["document_depth"] = fallback_depth
                    break
    if document is None:
        typed_gaps.append(gap or {"typed_gap": "API_ERROR", "path": f"/files/{file_key}"})
    else:
        store("file-document.json", document)
        summary["document"] = {
            "name": document.get("name"),
            "lastModified": document.get("lastModified"),
            "version": document.get("version"),
            "styles": len(document.get("styles") or {}),
            "components": len(document.get("components") or {}),
            "componentSets": len(document.get("componentSets") or {}),
        }

    # 2) Поддерево целевого узла: ledger + PNG-рендер.
    if node_id:
        nodes_payload, gap = api_get_soft(
            f"/files/{file_key}/nodes?ids={urllib.parse.quote(node_id)}&geometry=paths",
            token,
            args.timeout,
        )
        if gap:
            typed_gaps.append(gap)
        else:
            document_node = ((nodes_payload.get("nodes") or {}).get(node_id) or {}).get("document")
            if document_node:
                ledger = build_ledger(document_node)
                store(f"{args.name}-properties.json", ledger)
                summary["target_node"] = {"id": node_id, "name": document_node.get("name"), "nodes_in_ledger": len(ledger)}
                if args.image:
                    image_payload, image_gap = api_get_soft(
                        f"/images/{file_key}?ids={urllib.parse.quote(node_id)}&format=png&scale={args.scale}",
                        token,
                        args.timeout,
                    )
                    if image_gap:
                        typed_gaps.append(image_gap)
                    else:
                        image_url = (image_payload.get("images") or {}).get(node_id)
                        if image_url:
                            target = out_dir / f"{args.name}-node.png"
                            try:
                                with urllib.request.urlopen(
                                    image_url, timeout=args.timeout, context=build_ssl_context()
                                ) as response:
                                    target.write_bytes(response.read())
                                artifacts.append(str(target))
                                if capture:
                                    from slider_context_blobs import put_blob
                                    target_image_sha256 = put_blob(capture.client.home, target)["sha256"]
                                    blob_hashes.append(target_image_sha256)
                            except OSError:
                                if not capture:
                                    raise
                                typed_gaps.append({"typed_gap": "IMAGE_READ_FAILED", "path": node_id})
                        elif capture:
                            typed_gaps.append({"typed_gap": "IMAGE_MISSING", "path": node_id})
            else:
                typed_gaps.append({"typed_gap": "NODE_NOT_FOUND", "path": node_id})

    # 3) Published styles и libraries.
    for endpoint, artifact in (
        (f"/files/{file_key}/styles", "file-styles.json"),
        (f"/files/{file_key}/components", "file-components.json"),
        (f"/files/{file_key}/component_sets", "file-component-sets.json"),
    ):
        payload, gap = api_get_soft(endpoint, token, args.timeout)
        if gap:
            typed_gaps.append(gap)
            continue
        store(artifact, payload)
        key = artifact.split("-", 1)[1].replace(".json", "")
        summary[key] = len(payload.get("meta", {}).get("styles" if "style" in artifact else "components", []) or []) \
            if isinstance(payload.get("meta"), dict) else len(payload.get("meta") or [])

    # 4) Variables (design tokens): доступны не на всех планах/токах.
    variables, gap = api_get_soft(f"/files/{file_key}/variables/local", token, args.timeout)
    if gap:
        typed_gaps.append({**gap, "reason": "variables требуют Enterprise-план и scope file_variables:read"})
    else:
        store("file-variables.json", variables)
        summary["variables"] = {
            "variableCollections": len((variables.get("meta") or {}).get("variableCollections") or {}),
            "variables": len((variables.get("meta") or {}).get("variables") or {}),
        }

    # 5) Карта image-fills: imageRef → временная ссылка на файл картинки.
    images_map, gap = api_get_soft(f"/files/{file_key}/images", token, args.timeout)
    if gap:
        typed_gaps.append(gap)
    else:
        store("file-images.json", images_map)
        summary["image_fills"] = len((images_map.get("meta") or {}).get("images") or {})
        if capture:
            from slider_context_blobs import put_blob
            for image_ref, image_url in ((images_map.get("meta") or {}).get("images") or {}).items():
                if not image_url:
                    typed_gaps.append({"typed_gap": "IMAGE_MISSING", "path": image_ref})
                    continue
                # Транспортная ссылка не входит в БД: сохраняются байты и хеш.
                target = out_dir / (hashlib.sha256(image_ref.encode()).hexdigest() + ".image")
                try:
                    with urllib.request.urlopen(image_url, timeout=args.timeout,
                                                context=build_ssl_context()) as response:
                        target.write_bytes(response.read())
                    digest = put_blob(capture.client.home, target)["sha256"]
                except OSError:
                    typed_gaps.append({"typed_gap": "IMAGE_READ_FAILED", "path": image_ref})
                    continue
                image_fills[image_ref] = digest
                blob_hashes.append(digest)

    # 6) Комментарии файла.
    comments, gap = api_get_soft(f"/files/{file_key}/comments", token, args.timeout)
    if gap:
        typed_gaps.append(gap)
    else:
        store("file-comments.json", comments)
        summary["comments"] = len(comments.get("comments") or [])

    if capture:
        content = {"file_key": file_key, "target_node": node_id, "version": summary.get("version"),
                   "target_image_sha256": target_image_sha256,
                   "artifacts": captured_artifacts, "image_fills": image_fills,
                   "typed_gaps": typed_gaps}
        provenance = {"provider": "figma", "channel": "figma-rest-api", "file_key": file_key,
                      "source_id": capture.source_id, "attempt_id": capture.attempt_id}
        if typed_gaps:
            observation = capture.write("append", {
                "item_id": "source-observation:" + capture.attempt_id,
                "content": content, "provenance": provenance, "scopes": capture.scopes,
                "blob_hashes": sorted(set(blob_hashes))})
            receipt = capture.failed("FIGMA_PARTIAL_CONTEXT")
            emit({"context_receipt": receipt, "partial_observation": observation})
        else:
            emit({"context_receipt": capture.success(content, provenance,
                                                      sorted(set(blob_hashes)))})
    emit(
        {
            "ok": True,
            "status": "RESOLVED" if artifacts else "INCOMPLETE",
            "channel": "figma-rest-api",
            "url": url,
            "file_key": file_key,
            "target_node": node_id,
            "token_key": token_key,
            "artifacts": artifacts,
            "summary": summary,
            "typed_gaps": typed_gaps,
        }
    )
    return 2 if capture and typed_gaps else 0


def main(argv: list[str] | None = None) -> int:
    # Windows-консоль по умолчанию cp1251: JSON и сообщения должны идти в UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Чтение публичной Figma через Playwright.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ready = subparsers.add_parser("readiness", help="проверить браузерный канал")
    ready.add_argument("--cdp-url")
    ready.set_defaults(handler=readiness)

    comments = subparsers.add_parser("comments", help="комментарии файла и узла через Figma REST")
    comments.add_argument("url")
    comments.add_argument("--env-path", default=".env")
    comments.add_argument("--out")
    comments.add_argument("--timeout", type=int, default=60)
    comments.add_argument("--token-key")
    comments.set_defaults(handler=command_comments)

    props = subparsers.add_parser("properties", help="свойства узла и рендер через Figma REST")
    props.add_argument("url")
    props.add_argument("--env-path", default=".env")
    props.add_argument("--out-dir", default=".reports/figma")
    props.add_argument("--name", default="frame")
    props.add_argument("--image", action="store_true", help="скачать PNG узла")
    props.add_argument("--scale", type=float, default=2)
    props.add_argument("--max-nodes", type=int, default=40)
    props.add_argument("--timeout", type=int, default=60)
    props.add_argument("--token-key")
    props.add_argument("--context-home", type=Path)
    props.add_argument("--scope", action="append", default=[])
    props.add_argument("--session-id")
    props.set_defaults(handler=properties)

    full_cmd = subparsers.add_parser(
        "full",
        help="максимум данных файла через Figma REST корпоративным токеном (без OAuth)",
    )
    full_cmd.add_argument("url")
    full_cmd.add_argument("--env-path", default=".env")
    full_cmd.add_argument("--out-dir", default=".reports/figma/full")
    full_cmd.add_argument("--name", default="frame")
    full_cmd.add_argument("--image", action="store_true", help="скачать PNG целевого узла")
    full_cmd.add_argument("--scale", type=float, default=2)
    full_cmd.add_argument("--depth", type=int, default=0, help="глубина документа (0 — вся глубина, по умолчанию)")
    full_cmd.add_argument("--timeout", type=int, default=120)
    full_cmd.add_argument("--token-key")
    full_cmd.add_argument("--context-home", type=Path)
    full_cmd.add_argument("--scope", action="append", default=[])
    full_cmd.add_argument("--session-id")
    full_cmd.set_defaults(handler=full)

    read = subparsers.add_parser("read", help="скриншот фрейма и дерево слоёв")
    read.add_argument("url")
    read.add_argument("--out-dir", default=".reports/figma")
    read.add_argument("--name", default="frame")
    read.add_argument("--cdp-url")
    read.add_argument("--state-path", default=DEFAULT_STATE)
    read.add_argument("--env-path", default=".env")
    read.add_argument("--attempts", type=int, default=5)
    read.add_argument("--anonymous", action="store_true", help="не выполнять вход")
    read.add_argument("--dev-mode", action="store_true", help="снять сырой срез панели свойств")
    read.add_argument("--timeout", type=int, default=120)
    read.add_argument("--max-layers", type=int, default=200)
    read.set_defaults(handler=read_figma)

    login = subparsers.add_parser("login", help="выполнить вход и сохранить сессию")
    login.add_argument("--state-path", default=DEFAULT_STATE)
    login.add_argument("--env-path", default=".env")
    login.add_argument("--timeout", type=int, default=60)
    login.set_defaults(handler=login_command)

    args = parser.parse_args(argv)
    if args.command in {"properties", "full"} and any((args.context_home, args.scope, args.session_id)):
        if not all((args.context_home, args.scope, args.session_id)):
            parser.error("Для захвата нужны --context-home, --scope и --session-id")
        file_key, node_id = parse_file_key(args.url), parse_node_id(args.url)
        if not file_key or (args.command == "properties" and not node_id):
            parser.error("Для захвата properties нужна ссылка на конкретный узел Figma")
        from slider_context_capture import SourceCapture
        args.context_capture = SourceCapture(args.context_home,
            f"figma:{file_key}:{node_id if args.command == 'properties' else 'file'}", args.scope, args.session_id)
    try:
        return args.handler(args)
    except SystemExit as error:
        if error.code and getattr(args, "context_capture", None):
            args.context_capture.failed("FIGMA_READ_FAILED")
        raise


if __name__ == "__main__":
    raise SystemExit(main())
