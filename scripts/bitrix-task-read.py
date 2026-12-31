#!/usr/bin/env python3
"""Прочитать карточку Bitrix24 через HTTP API без штатного запуска браузера."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from bitrix_readonly_intake import (
    DEFAULT_STATE_PATH,
    BitrixCanonicalIntakeError,
    BitrixIntakeError,
    read_task_context_with_recovery,
    resolve_task_id,
    write_task_context,
)
from bitrix_rest_read import BitrixRestError, read_rest_context
from slider_context_capture import SourceCapture
from slider_context_projection import bitrix_content
from linked_context import (
    DEFAULT_YANDEX_STATE_PATH,
    resolve_supported_links,
)

DEFAULT_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--task-url")
    group.add_argument("--task-id", type=int)
    parser.add_argument("--env-path", type=Path, default=DEFAULT_ENV_PATH)
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument(
        "--yandex-state-path",
        type=Path,
        default=DEFAULT_YANDEX_STATE_PATH,
    )
    parser.add_argument("--resolve-linked-context", action="store_true")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--context-home", type=Path)
    parser.add_argument("--scope", action="append", default=[])
    parser.add_argument("--session-id")
    args = parser.parse_args()
    capture_requested = args.context_home is not None or bool(args.scope) or args.session_id is not None
    if capture_requested and not (args.context_home is not None and args.scope and args.session_id):
        parser.error("Для записи контекста нужны --context-home, --scope и --session-id")
    capture = None
    try:
        if args.task_id is not None:
            args.task_url = resolve_task_id(args.task_id).canonical_url
        task_id = resolve_task_id(args.task_id).task_id if args.task_id is not None else None
        if task_id is None:
            from bitrix_readonly_intake import parse_task_url
            task_id = parse_task_url(args.task_url).task_id
        if capture_requested:
            host = urlsplit(resolve_task_id(task_id).canonical_url).hostname
            capture = SourceCapture(args.context_home, f"bitrix:{host}:task:{task_id}",
                                    args.scope, args.session_id)
        recovery = "not-needed"
        try:
            context = read_rest_context(task_id, state_path=args.state_path)
        except BitrixRestError as error:
            if "AUTH REFRESH REQUIRED" not in str(error):
                raise
            # Редкий bootstrap нужен только для обновления secure storage state.
            # Чтение карточки после него всё равно повторяется через HTTP API.
            read_task_context_with_recovery(
                task_url=args.task_url,
                env_path=args.env_path,
                state_path=args.state_path,
            )
            recovery = "browser-auth-bootstrap"
            context = read_rest_context(task_id, state_path=args.state_path)
        if args.previous:
            from bitrix_readonly_intake import compare_task_source_manifests
            previous = json.loads(args.previous.read_text(encoding="utf-8"))
            context["source_delta"] = compare_task_source_manifests(
                previous.get("source_manifest") or {}, context["source_manifest"]
            )
        if args.resolve_linked_context:
            context["linked_context"] = resolve_supported_links(
                list(context.get("links") or []),
                env_path=args.env_path,
                yandex_state_path=args.yandex_state_path,
            )
        output = write_task_context(context, args.output)
    except BitrixCanonicalIntakeError as error:
        if capture:
            capture.failed("BITRIX_READ_FAILED")
        print(str(error))
        return 2
    except BitrixIntakeError as error:
        if capture:
            capture.failed("BITRIX_READ_FAILED")
        print(str(error))
        return 2
    if capture:
        if not context.get("authenticated") or context.get("chat_status") != "complete":
            capture.failed("BITRIX_INCOMPLETE_CONTEXT")
            return 2
        # Не переносим transport-поля, signed download URL и параметры сессии.
        # Содержимое пользовательских сообщений сохраняется без усечения.
        content = bitrix_content(context)
        receipt = capture.success(content, {"provider": "bitrix", "channel": context.get("transport"),
            "url": context["url"], "attachments_status": context.get("attachments_status")})
        print(json.dumps({"context_receipt": receipt}, ensure_ascii=False))
    print(
        "BITRIX TASK CONTEXT READY: "
        f"task={context['task_id']} "
        f"transport={context.get('transport')} "
        f"recovery={recovery} "
        f"messages={len(context.get('messages') or [])} "
        f"media={len(context.get('media') or [])} "
        f"links={len(context.get('links') or [])} "
        f"linked={len(context.get('linked_context') or [])} "
        f"output={output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
