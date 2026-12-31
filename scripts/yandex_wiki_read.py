#!/usr/bin/env python3
"""Канонический Yandex Wiki readiness/resolve через read-only channel."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from bitrix_readonly_intake import write_task_context
from linked_context import (
    DEFAULT_YANDEX_STATE_PATH,
    LinkedContextError,
    YANDEX_WIKI_HOMEPAGE,
    load_yandex_wiki_api_credentials,
    parse_yandex_wiki_url,
    resolve_yandex_wiki_browser_diagnostic,
    resolve_yandex_wiki_readiness,
    resolve_yandex_wiki_with_recovery,
    yandex_wiki_slug,
)
from slider_context_capture import SourceCapture


DEFAULT_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=("readiness", "resolve", "browser-diagnostic"),
        default="readiness",
    )
    parser.add_argument("--url")
    parser.add_argument("--env-path", type=Path, default=DEFAULT_ENV_PATH)
    parser.add_argument(
        "--state-path",
        type=Path,
        default=DEFAULT_YANDEX_STATE_PATH,
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--context-home", type=Path)
    parser.add_argument("--scope", action="append", default=[])
    parser.add_argument("--session-id")
    args = parser.parse_args()

    if args.context_home is None and (args.scope or args.session_id):
        parser.error("scope и session-id требуют --context-home")
    if args.context_home is not None and (
        args.mode != "resolve" or not args.url or args.output is None
        or not args.scope or not args.session_id
    ):
        parser.error("--context-home требует resolve, url, output, scope и session-id")
    capture = None
    try:
        if args.context_home is not None:
            target = parse_yandex_wiki_url(args.url)
            source_id = f"wiki:{target.host}:{yandex_wiki_slug(args.url)}"
            capture = SourceCapture(args.context_home, source_id, args.scope, args.session_id)
        if args.mode == "browser-diagnostic":
            if not args.url or args.output is None:
                parser.error(
                    "--mode browser-diagnostic требует --url и --output"
                )
            result = resolve_yandex_wiki_browser_diagnostic(
                url=args.url,
                env_path=args.env_path,
                state_path=args.state_path,
            )
            output = write_task_context(
                {
                    "diagnostic_channel": "manual-browser",
                    "linked_context": result.context,
                    "recovery": result.recovery,
                },
                args.output,
            )
            print(
                "YANDEX WIKI MANUAL BROWSER DIAGNOSTIC READY: "
                f"host=wiki.example.internal recovery={result.recovery} "
                f"output={output}"
            )
            return 0
        # Штатные readiness/resolve работают только через REST; browser-diagnostic
        # остаётся отдельной явной командой.
        load_yandex_wiki_api_credentials(args.env_path)
        readiness = resolve_yandex_wiki_readiness(
            env_path=args.env_path,
            state_path=args.state_path,
        )
        if args.mode == "readiness":
            context = readiness.context
            print(
                "YANDEX WIKI READINESS READY: "
                f"host=wiki.example.internal path=/homepage/ "
                f"authenticated={str(context['authenticated']).lower()} "
                f"channel={context['channel']} recovery={readiness.recovery}"
            )
            return 0
        if not args.url or args.output is None:
            parser.error("--mode resolve требует --url и --output")
        result = resolve_yandex_wiki_with_recovery(
            url=args.url,
            env_path=args.env_path,
            state_path=args.state_path,
        )
        output = write_task_context(
            {
                "readiness": {
                    "url": YANDEX_WIKI_HOMEPAGE,
                    "authenticated": readiness.context["authenticated"],
                    "channel": readiness.context["channel"],
                    "recovery": readiness.recovery,
                },
                "linked_context": result.context,
                "recovery": result.recovery,
            },
            args.output,
        )
    except LinkedContextError as error:
        if capture is not None:
            capture.failed(f"WIKI_{error.failure_kind.value}")
        print(str(error))
        return 2

    if capture is not None:
        context = result.context
        if context.get("authenticated") is not True or not str(context.get("body", "")).strip():
            capture.failed("WIKI_INCOMPLETE_CONTEXT")
            return 2
        receipt = capture.success(
            {key: context[key] for key in ("url", "title", "body")},
            {"provider": "yandex-wiki", "channel": context["channel"],
             "url": context["url"], "updated": context.get("updated")},
        )
        print(json.dumps({"context_receipt": receipt}, ensure_ascii=False))
    print(
        "YANDEX WIKI CONTEXT READY: "
        f"host=wiki.example.internal path={result.context['url'].split('wiki.example.internal', 1)[1]} "
        f"authenticated={str(result.context['authenticated']).lower()} "
        f"channel={result.context['channel']} "
        f"recovery={result.recovery} "
        f"title_nonempty={str(bool(str(result.context['title']).strip())).lower()} "
        f"body_nonempty={str(bool(str(result.context['body']).strip())).lower()} "
        f"body_length={len(str(result.context['body']))} output={output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
