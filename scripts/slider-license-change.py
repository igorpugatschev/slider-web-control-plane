#!/usr/bin/env python3
"""Смена лицензии пользователя на стенде через admin API Slider AI.

Основано на POST /api/v1/admin/activation-account (flask-slider-webeditor).

Источник админ-креденшелов и секретов задаётся через --env-file; по умолчанию
берётся .env текущего репозитория, а для Slider AI QA — .env из slider-autotests:

    ./scripts/slider-license-change.py \
        --env-file "$(./scripts/resolve-slider-autotests-path.sh)/.env" \
        --email free_user@account.ru --type-licensy Business \
        --valid-until 31.12.2027

Значения секретов никогда не печатаются.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

try:
    import certifi
except ImportError:  # pragma: no cover
    certifi = None

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_BASE_URL = "https://staging.example.internal"
ANY_CODE_MODES = {"test", "local", "dev"}


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        values[key] = value.strip().strip('"').strip("'")
    return values


def pick(env: dict[str, str], *names: str) -> str:
    for name in names:
        for candidate in (name, name.lower(), name.upper()):
            value = env.get(candidate)
            if value:
                return value
    return ""


def build_ssl_verify() -> object:
    return certifi.where() if certifi else True


def login(base_url: str, email: str, password: str, verify: object) -> str:
    response = requests.post(
        f"{base_url}/api/v1/auth/login",
        json={"email": email, "password": password},
        timeout=30,
        verify=verify,
    )
    response.raise_for_status()
    payload = response.json()
    token = (payload.get("data") or {}).get("access_token")
    if not token:
        raise SystemExit("LICENSE CHANGE: BLOCKED — нет access_token при логине админа")
    return token


def fetch_hidden_code(base_url: str, token: str, verify: object) -> tuple[str, str]:
    response = requests.get(
        f"{base_url}/api/v1/admin/activation-account",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
        verify=verify,
    )
    if response.status_code != 200:
        raise SystemExit(
            f"LICENSE CHANGE: BLOCKED — GET activation-account HTTP {response.status_code}"
        )
    data = response.json()
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    hidden_code = payload.get("hidden_code") or ""
    config_mode = payload.get("config_mode") or ""
    if not hidden_code:
        raise SystemExit("LICENSE CHANGE: BLOCKED — hidden_code отсутствует в ответе")
    return hidden_code, config_mode


def resolve_admin_code(config_mode: str, provided: str) -> str:
    if provided:
        return provided
    if config_mode not in {"work_app", ""}:
        return "666"
    if config_mode in ANY_CODE_MODES:
        return "666"
    raise SystemExit(
        "LICENSE CHANGE: BLOCKED — config_mode=work_app: нужен --admin-code "
        "из Telegram-алерта"
    )


def activate(
    base_url: str,
    token: str,
    *,
    admin_code: str,
    hidden_code: str,
    email: str,
    valid_until: str,
    type_licensy: str,
    type_user: str,
    verify: object,
) -> tuple[int, dict]:
    body = {
        "admin_code": admin_code,
        "admin_code_hidden": hidden_code,
        "email": email,
        "valid_until": valid_until,
        "type_licensy": type_licensy,
    }
    if type_user:
        body["type_user"] = type_user
    response = requests.post(
        f"{base_url}/api/v1/admin/activation-account",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
        verify=verify,
    )
    try:
        payload = response.json()
    except ValueError:
        payload = {"raw": response.text[:200]}
    return response.status_code, payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Смена лицензии Slider AI (admin API)")
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--base-url", default=os.environ.get("SLIDER_API_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--email", required=True, help="Email целевого пользователя")
    parser.add_argument("--type-licensy", required=True, help="Free/Standart/Pro/Business/Enterprise/Team/...")
    parser.add_argument("--valid-until", required=True, help="Дата окончания, например 31.12.2027")
    parser.add_argument("--type-user", default="")
    parser.add_argument("--admin-code", default="")
    parser.add_argument("--config-only", action="store_true", help="Только показать config_mode/hidden_code")
    args = parser.parse_args(argv)

    if requests is None:
        print("LICENSE CHANGE: BLOCKED — нет пакета requests", file=sys.stderr)
        return 2

    env = dict(os.environ)
    env.update(load_env_file(Path(args.env_file)))
    admin_email = pick(env, "ADMIN_EMAIL")
    admin_password = pick(env, "ADMIN_PASSWORD")
    if not admin_email or not admin_password:
        print("LICENSE CHANGE: BLOCKED — нет ADMIN_EMAIL/ADMIN_PASSWORD", file=sys.stderr)
        return 2

    verify = build_ssl_verify()
    token = login(args.base_url, admin_email, admin_password, verify)
    hidden_code, config_mode = fetch_hidden_code(args.base_url, token, verify)

    if args.config_only:
        print(json.dumps({"config_mode": config_mode, "hidden_code_present": bool(hidden_code)}))
        return 0

    admin_code = resolve_admin_code(config_mode, args.admin_code)
    status, payload = activate(
        args.base_url,
        token,
        admin_code=admin_code,
        hidden_code=hidden_code,
        email=args.email,
        valid_until=args.valid_until,
        type_licensy=args.type_licensy,
        type_user=args.type_user,
        verify=verify,
    )
    ok = status == 200 and not payload.get("error")
    print(json.dumps({"status": status, "ok": ok, "config_mode": config_mode,
                      "message": payload.get("message") or payload.get("error")},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
