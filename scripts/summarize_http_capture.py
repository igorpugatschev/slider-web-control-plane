#!/usr/bin/env python3
"""Строит безопасную структурную сводку пользовательского HTTP-снимка."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SENSITIVE_NAME = re.compile(
    r"(?:authorization|cookie|token|secret|password|api[-_]?key)", re.IGNORECASE
)
URL_PATTERN = re.compile(r"https?://[^\s'\"\\]+")


def _safe_url(raw_url: str) -> str:
    parts = urlsplit(raw_url.rstrip(");,}"))
    host = parts.hostname or ""
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    netloc = f"[REDACTED]@{host}" if parts.username is not None else host
    query = [
        (name, "[REDACTED]" if SENSITIVE_NAME.search(name) else "[PRESENT]")
        for name, _value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, netloc, parts.path, urlencode(query), ""))


def _json_body_keys(text: str) -> set[str]:
    candidates: list[str] = []
    candidates.extend(
        match.group(1)
        for match in re.finditer(r"--data(?:-raw)?\s+'([^']*)'", text, re.DOTALL)
    )
    for match in re.finditer(r'"body"\s*:\s*"((?:\\.|[^"\\])*)"', text, re.DOTALL):
        try:
            candidates.append(json.loads(f'"{match.group(1)}"'))
        except json.JSONDecodeError:
            continue

    keys: set[str] = set()
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(payload, dict):
            keys.update(str(key) for key in payload)
    return keys


def summarize_text(text: str) -> dict[str, object]:
    """Возвращает только метаданные запроса, никогда значения заголовков/тела."""
    methods = {
        method.upper()
        for method in re.findall(
            r'(?:-X\s+|"method"\s*:\s*")([A-Za-z]+)', text, re.IGNORECASE
        )
    }
    curl_headers = re.findall(r"(?:-H|--header)\s+['\"]([^:'\"]+)\s*:", text)
    fetch_headers: list[str] = []
    for block in re.findall(r'"headers"\s*:\s*\{(.*?)\}', text, re.DOTALL):
        fetch_headers.extend(re.findall(r'"([^"\\]+)"\s*:', block))

    urls = sorted({_safe_url(url) for url in URL_PATTERN.findall(text)})
    if not methods and urls:
        methods.add("POST" if re.search(r"--data|\"body\"\s*:", text) else "GET")

    return {
        "classified": bool(urls),
        "methods": sorted(methods),
        "urls": urls,
        "header_names": sorted(set(curl_headers + fetch_headers), key=str.casefold),
        "body_keys": sorted(_json_body_keys(text), key=str.casefold),
        "size_bytes": len(text.encode("utf-8")),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    summary = summarize_text(args.capture.read_text(encoding="utf-8", errors="replace"))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["classified"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
