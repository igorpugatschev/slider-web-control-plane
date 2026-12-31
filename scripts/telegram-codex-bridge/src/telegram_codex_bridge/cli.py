import argparse
import asyncio
from datetime import UTC, datetime, timedelta
import fcntl
import os
from pathlib import Path

import httpx

from .approvals import ApprovalBroker
from .codex_protocol import CodexAppServer
from .config import BridgeConfig, ConfigError
from .crypto import KeychainKeyProvider, PayloadCipher
from .redaction import Redactor
from .router import SessionRouter
from .service import BridgeService
from .storage import BridgeStorage
from .telegram import TelegramClient, TelegramPoller


ENV_PATH = Path("/Volumes/SliderCS/slider/slider-web-control-plane/.env")
STATE_DIR = Path.home() / "Library/Application Support/TelegramCodexBridge"


def load_env(path: Path = ENV_PATH) -> dict[str, str]:
    values = dict(os.environ)
    if not path.exists():
        return values
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values.setdefault(key.strip(), value.strip().strip("\"'"))
    return values


def validate_config(env: dict[str, str]) -> int:
    try:
        BridgeConfig.from_env(env)
    except ConfigError:
        print("TELEGRAM_BOT_TOKEN=set-or-missing")
        print("TELEGRAM_ALLOWED_USER_ID=set-or-missing")
        return 1
    print("TELEGRAM_BOT_TOKEN=set")
    print("TELEGRAM_ALLOWED_USER_ID=set")
    return 0


async def build_service(env: dict[str, str]) -> BridgeService:
    config = BridgeConfig.from_env(env)
    STATE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    cipher = PayloadCipher(KeychainKeyProvider().get_or_create())
    storage = BridgeStorage(STATE_DIR / "bridge.sqlite3", cipher)
    http = httpx.AsyncClient()
    telegram = TelegramClient(config.bot_token, http=http)
    codex = CodexAppServer(allowed_roots=config.allowed_roots)
    router = SessionRouter(codex, storage, config)
    approvals = ApprovalBroker(
        storage,
        ttl=timedelta(minutes=15),
    )
    redactor = Redactor([config.bot_token])
    service = BridgeService(
        config=config,
        storage=storage,
        telegram=telegram,
        codex=codex,
        router=router,
        approvals=approvals,
        redactor=redactor,
    )
    service.poller = TelegramPoller(
        telegram,
        storage,
        allowed_user_id=config.allowed_user_id,
        allowed_chat_id=config.allowed_chat_id,
        callback_handler=service.handle_callback,
        message_handler=service.handle_message,
    )
    return service


async def run_service(env: dict[str, str]) -> None:
    service = await build_service(env)
    await service.run()


class ServiceLock:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._file = None

    def __enter__(self) -> "ServiceLock":
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._file = self._path.open("w")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._file.close()
            raise RuntimeError("Telegram-Codex bridge is already running") from None
        return self

    def __exit__(self, *_args: object) -> None:
        assert self._file is not None
        self._file.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=("validate-config", "run", "cleanup", "status"),
    )
    args = parser.parse_args(argv)
    env = load_env()
    if args.command == "validate-config":
        return validate_config(env)
    if args.command == "status":
        print("bridge_state=local")
        return 0
    if args.command == "cleanup":
        async def cleanup() -> None:
            service = await build_service(env)
            service.storage.purge_expired(datetime.now(UTC))
        asyncio.run(cleanup())
        return 0
    with ServiceLock(STATE_DIR / "service.lock"):
        asyncio.run(run_service(env))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
