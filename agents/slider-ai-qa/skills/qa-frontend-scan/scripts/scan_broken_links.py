#!/usr/bin/env python3
"""Scan a frontend URL for broken links — 404s, 5xx, redirect chains."""

import sys
import json
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from httpx import Client, RequestError


def collect_links(url: str) -> list[dict]:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="networkidle")

        links = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a[href]')).map(a => ({
                text: a.textContent.trim().substring(0, 50),
                href: a.href,
                isExternal: a.host !== location.host,
            })).filter(l => l.href && !l.href.startsWith('javascript:') && !l.href.startsWith('mailto:') && !l.href.startsWith('tel:'));
        }""")
        browser.close()
    return links


def scan_links(links: list[dict], max_links: int = 50) -> dict:
    internal = []
    external = []
    for link in links[:max_links]:
        (external if link['isExternal'] else internal).append(link)

    results = []
    with Client(timeout=10, follow_redirects=True) as client:
        for link in internal:
            try:
                r = client.head(link['href'])
                results.append({
                    **link,
                    'status': r.status_code,
                    'ok': r.is_success or r.status_code in (401, 403),
                })
            except RequestError as e:
                results.append({**link, 'status': 'ERROR', 'ok': False, 'error': str(e)})

    broken = [r for r in results if not r['ok']]
    redirects = [r for r in results if r['status'] in (301, 302, 303, 307, 308)]
    passed = [r for r in results if r['ok']]

    parsed = urlparse(links[0]['href']) if links else None
    return {
        'url': parsed.geturl() if parsed else '',
        'total_links': len(links),
        'internal_checked': len(internal),
        'external_skipped': len(external),
        'broken': broken,
        'redirects': redirects,
        'passed_count': len(passed),
        'has_broken': len(broken) > 0,
    }


if __name__ == '__main__':
    max_links = 50
    if '--max-links' in sys.argv:
        idx = sys.argv.index('--max-links')
        max_links = int(sys.argv[idx + 1])
    if '--url' not in sys.argv:
        print(
            "Usage: /Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python "
            "scan_broken_links.py --url <URL> [--max-links 100]"
        )
        sys.exit(1)
    url = sys.argv[sys.argv.index('--url') + 1]
    print(f"Collecting links from {url}...")
    links = collect_links(url)
    print(f"Found {len(links)} links. Scanning...")
    result = scan_links(links, max_links)
    print(json.dumps(result, indent=2, ensure_ascii=False))
