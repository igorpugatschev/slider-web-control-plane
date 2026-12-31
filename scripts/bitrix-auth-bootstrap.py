#!/usr/bin/env python3
"""Создать локальную read-only Playwright-сессию Bitrix24."""

from __future__ import annotations

import argparse
from pathlib import Path

from bitrix_readonly_intake import (
    DEFAULT_STATE_PATH,
    BitrixIntakeError,
    bootstrap_storage_state,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-url", required=True)
    parser.add_argument("--env-path", type=Path, default=Path(".env"))
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument(
        "--manual",
        action="store_true",
        help="ожидать ручной вход и сохранить сессию только после возврата на карточку",
    )
    args = parser.parse_args()
    try:
        path = bootstrap_storage_state(
            task_url=args.task_url,
            env_path=args.env_path,
            state_path=args.state_path,
            headless=False if args.manual else not args.headed,
            manual=args.manual,
        )
    except BitrixIntakeError as error:
        print(str(error))
        return 2
    print(f"BITRIX AUTH READY: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
