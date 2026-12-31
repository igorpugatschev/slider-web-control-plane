#!/usr/bin/env python3
"""Получить commit marker фактически загруженного Editor из авторизованного браузера."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urljoin
from typing import Any

MARKER_RE = re.compile(r"/\*!\s*Last hash:\s*([0-9a-f]+)\s*\*/", re.IGNORECASE)


def extract_last_hash(document: str) -> str | None:
    match = MARKER_RE.search(document)
    return match.group(1) if match else None


def login_and_get_token(base_url: str, email: str, password: str) -> str:
    payload = json.dumps({"email": email, "password": password}).encode()
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/v1/auth/login", data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        body: Any = json.load(response)
    token = ((body.get("data") or {}).get("access_token")) if isinstance(body, dict) else None
    if not token:
        raise RuntimeError("auth login did not return access_token")
    return str(token)


def fetch_editor_document(base_url: str, presentation_id: str, token: str) -> str:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/dashboard/edit_pres?presentation_id={presentation_id}",
        headers={"Authorization": f"Bearer {token}", "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=30) as response:
        document = response.read().decode("utf-8", errors="replace")
    scripts = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', document, re.IGNORECASE)
    for source in scripts:
        if "editor-static" not in source:
            continue
        asset_request = urllib.request.Request(
            urljoin(base_url.rstrip("/") + "/", source),
            headers={"Authorization": f"Bearer {token}", "Accept": "*/*"})
        with urllib.request.urlopen(asset_request, timeout=30) as asset_response:
            document += "\n" + asset_response.read().decode("utf-8", errors="replace")
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presentation-id", default="1")
    parser.add_argument("--cdp-url", default=os.getenv("BROWSER_CDP_URL", "http://127.0.0.1:9222"))
    parser.add_argument("--api-base-url", default=os.getenv("SLIDER_API_BASE_URL", "https://staging.example.internal"))
    parser.add_argument("--rest", action="store_true", help="получить токен через REST и прочитать Editor без браузера")
    args = parser.parse_args()
    if args.rest:
        try:
            token = os.getenv("SLIDER_ACCESS_TOKEN")
            if not token:
                email, password = os.getenv("SLIDER_EMAIL"), os.getenv("SLIDER_PASSWORD")
                if not email or not password:
                    raise RuntimeError("set SLIDER_ACCESS_TOKEN or SLIDER_EMAIL + SLIDER_PASSWORD")
                token = login_and_get_token(args.api_base_url, email, password)
            document = fetch_editor_document(args.api_base_url, args.presentation_id, token)
        except (OSError, urllib.error.URLError, RuntimeError) as exc:
            print(json.dumps({"status": "BLOCKED", "reason": "rest-request-failed", "detail": str(exc)}))
            return 2
        last_hash = extract_last_hash(document)
        if not last_hash:
            print(json.dumps({"status": "UNCONFIRMED", "reason": "last-hash-marker-not-found"}))
            return 1
        print(json.dumps({"status": "PASS", "editor_last_hash": last_hash, "transport": "rest"}))
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(json.dumps({"status": "BLOCKED", "reason": "playwright-unavailable"}))
        return 2

    url = f"https://staging.example.internal/dashboard/edit_pres?presentation_id={args.presentation_id}"
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(args.cdp_url, timeout=10_000)
            context = browser.contexts[0]
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            document = page.content()
        except Exception as exc:  # noqa: BLE001 - CLI должен вернуть диагностируемый статус
            print(json.dumps({"status": "BLOCKED", "reason": "browser-unavailable", "detail": str(exc)}))
            return 2
        finally:
            if "page" in locals():
                page.close()

    last_hash = extract_last_hash(document)
    if not last_hash:
        print(json.dumps({"status": "UNCONFIRMED", "reason": "last-hash-marker-not-found", "url": url}))
        return 1
    print(json.dumps({"status": "PASS", "url": url, "editor_last_hash": last_hash}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
