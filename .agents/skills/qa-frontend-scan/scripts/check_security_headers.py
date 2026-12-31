#!/usr/bin/env python3
"""Check HTTP security headers on a URL. Returns graded report A-F."""

import sys
import json
from httpx import Client

REQUIRED_HEADERS = {
    'content-security-policy': {
        'weight': 1,
        'check': lambda v: 'unsafe-inline' not in v or 'nonce-' in v,
    },
    'strict-transport-security': {
        'weight': 1,
        'check': lambda v: 'max-age=' in v and 'includeSubDomains' in v,
    },
    'x-frame-options': {
        'weight': 1,
        'check': lambda v: v.upper() in ('DENY', 'SAMEORIGIN'),
    },
    'x-content-type-options': {
        'weight': 1,
        'check': lambda v: v.lower() == 'nosniff',
    },
    'referrer-policy': {
        'weight': 1,
        'check': lambda v: 'unsafe-url' not in v.lower(),
    },
    'permissions-policy': {
        'weight': 1,
        'check': lambda v: True,
    },
}

GRADES = {6: 'A', 5: 'B', 4: 'C', 3: 'C', 2: 'D', 1: 'D', 0: 'F'}
DEFAULT_URLS = [
    'https://slider-ai.ru',
    'https://staging.example.internal',
    'https://dev.example.internal',
]


def check_url(url: str) -> dict:
    results = {}
    score = 0
    with Client(timeout=10, follow_redirects=True) as client:
        resp = client.get(url)
        for header, spec in REQUIRED_HEADERS.items():
            value = resp.headers.get(header, '')
            present = bool(value)
            valid = spec['check'](value) if present else False
            if present and valid:
                score += spec['weight']
            results[header] = {
                'present': present,
                'value': value[:120] if value else '(missing)',
                'valid': valid,
            }
    return {'url': url, 'score': score, 'grade': GRADES.get(score, 'F'), 'headers': results}


def check_all():
    for url in DEFAULT_URLS:
        result = check_url(url)
        print(f"{result['url']}")
        print(f"  Grade: {result['grade']} ({result['score']}/6)")
        for h, info in result['headers'].items():
            status = '✓' if info['valid'] else '✗'
            print(f"  {status} {h}: {info['value'][:80]}")
        print()


if __name__ == '__main__':
    if '--all' in sys.argv:
        check_all()
    elif '--url' in sys.argv:
        idx = sys.argv.index('--url')
        url = sys.argv[idx + 1]
        result = check_url(url)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            "Usage: /Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python "
            "check_security_headers.py --url <URL>"
        )
        print(
            "       /Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python "
            "check_security_headers.py --all"
        )
        sys.exit(1)
