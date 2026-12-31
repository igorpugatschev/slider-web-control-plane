#!/usr/bin/env python3
"""Scan a frontend URL for JS console errors and failed network requests."""

import sys
import json
from playwright.sync_api import sync_playwright

NOISE_PATTERNS = (
    "Failed to load resource",
    "favicon",
    "metrika", "yandex_metrika",
    "google-analytics", "gtag",
    "vk.com/rtrg",
    "ERR_BLOCKED_BY_CLIENT",
)


def filter_critical(errors: list[str]) -> list[str]:
    return [e for e in errors if not any(p in e for p in NOISE_PATTERNS)]


def scan_url(url: str, click_pages: int = 3) -> dict:
    errors_found: list[dict] = []
    pages_checked = []
    network_failures: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        page.on("console", lambda msg: (
            errors_found.append({
                'type': msg.type,
                'text': msg.text,
                'location': msg.location,
            }) if msg.type in ('error', 'warning') else None
        ))
        page.on("response", lambda r: (
            network_failures.append(f"{r.status} {r.url}") if r.status >= 400 else None
        ))

        page.goto(url, wait_until="networkidle")
        pages_checked.append(url)

        links = page.query_selector_all("a[href^='/']")
        for i, link in enumerate(links[:click_pages]):
            try:
                href = link.get_attribute("href")
                if href and href not in ('#', '', '/') and not href.startswith('http'):
                    page.goto(href, wait_until="networkidle")
                    pages_checked.append(href)
            except Exception:
                pass

        browser.close()

    critical = filter_critical([e['text'] for e in errors_found if e['type'] == 'error'])
    return {
        'url': url,
        'pages_checked': pages_checked,
        'errors_total': len(errors_found),
        'critical_errors': critical,
        'network_failures': network_failures[:20],
        'has_critical': len(critical) > 0,
    }


if __name__ == '__main__':
    if '--url' not in sys.argv:
        print(
            "Usage: /Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python "
            "scan_console_errors.py --url <URL>"
        )
        sys.exit(1)
    url = sys.argv[sys.argv.index('--url') + 1]
    result = scan_url(url)
    print(json.dumps(result, indent=2, ensure_ascii=False))
