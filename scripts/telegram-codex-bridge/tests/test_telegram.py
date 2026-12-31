import asyncio
from pathlib import Path
import ssl

import httpx
import pytest

from telegram_codex_bridge.crypto import PayloadCipher
from telegram_codex_bridge.storage import BridgeStorage
from telegram_codex_bridge.telegram import (
    TelegramClient,
    TelegramError,
    TelegramPoller,
    split_message,
)


def message_update(
    *,
    update_id: int,
    user_id: int,
    chat_id: int = 7,
    text: str = "do work",
) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "from": {"id": user_id},
            "chat": {"id": chat_id, "type": "private"},
            "text": text,
        },
    }


class StubTelegramClient:
    def __init__(self, updates: list[dict]) -> None:
        self.updates = updates

    async def get_updates(self, *, offset: int, timeout: int) -> list[dict]:
        return self.updates


@pytest.fixture
def storage(tmp_path: Path) -> BridgeStorage:
    value = BridgeStorage(
        tmp_path / "bridge.sqlite3",
        PayloadCipher(b"x" * 32),
    )
    yield value
    value.close()


@pytest.mark.asyncio
async def test_client_requests_long_polling_with_offset_and_timeout() -> None:
    seen_request: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_request
        seen_request = request
        return httpx.Response(200, json={"ok": True, "result": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TelegramClient("test-token", http=http)
        assert await client.get_updates(offset=11, timeout=20) == []

    assert seen_request is not None
    assert seen_request.url.params["offset"] == "11"
    assert seen_request.url.params["timeout"] == "20"


@pytest.mark.asyncio
async def test_poller_ignores_unknown_user_and_advances_offset(
    storage: BridgeStorage,
) -> None:
    poller = TelegramPoller(
        StubTelegramClient([message_update(update_id=1, user_id=999)]),
        storage,
        allowed_user_id=7,
        allowed_chat_id=7,
    )

    assert await poller.poll_once() == 0
    assert storage.queue_size() == 0
    assert storage.get_state("telegram_offset") == "2"


@pytest.mark.asyncio
async def test_duplicate_update_is_not_enqueued_twice(
    storage: BridgeStorage,
) -> None:
    update = message_update(update_id=10, user_id=7)
    client = StubTelegramClient([update])
    poller = TelegramPoller(
        client,
        storage,
        allowed_user_id=7,
        allowed_chat_id=7,
    )

    assert await poller.poll_once() == 1
    client.updates = [update]
    assert await poller.poll_once() == 0
    assert storage.queue_size() == 1


@pytest.mark.asyncio
async def test_consumed_question_answer_is_not_enqueued(
    storage: BridgeStorage,
) -> None:
    handled: list[tuple[str, int, int]] = []

    async def consume(*, text: str, user_id: int, chat_id: int) -> bool:
        handled.append((text, user_id, chat_id))
        return True

    poller = TelegramPoller(
        StubTelegramClient(
            [message_update(update_id=11, user_id=7, text="ответ")]
        ),
        storage,
        allowed_user_id=7,
        allowed_chat_id=7,
        message_handler=consume,
    )

    assert await poller.poll_once() == 1
    assert handled == [("ответ", 7, 7)]
    assert storage.queue_size() == 0


def test_split_message_preserves_text_and_limit() -> None:
    text = "Первый\n\nВторой\n" + ("д" * 45)

    parts = split_message(text, limit=20)

    assert "".join(parts) == text
    assert parts[:2] == ["Первый\n\n", "Второй\n"]
    assert all(0 < len(part) <= 20 for part in parts)


@pytest.mark.asyncio
async def test_send_and_callback_retry_only_retryable_statuses() -> None:
    calls: list[tuple[str, dict]] = []
    responses = iter(
        [
            httpx.Response(
                429,
                json={
                    "ok": False,
                    "parameters": {"retry_after": 0},
                },
            ),
            httpx.Response(200, json={"ok": True, "result": {"message_id": 1}}),
            httpx.Response(503, json={"ok": False}),
            httpx.Response(200, json={"ok": True, "result": True}),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, dict(request.url.params)))
        return next(responses)

    async def no_sleep(delay: float) -> None:
        await asyncio.sleep(0)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TelegramClient("test-token", http=http, sleep=no_sleep)
        await client.send_text(7, "готово", "task-1:final")
        await client.answer_callback("callback-1", "принято")

    assert [path.rsplit("/", 1)[-1] for path, _ in calls] == [
        "sendMessage",
        "sendMessage",
        "answerCallbackQuery",
        "answerCallbackQuery",
    ]


@pytest.mark.asyncio
async def test_http_error_does_not_expose_bot_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"ok": False})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TelegramClient("private-test-token", http=http)
        with pytest.raises(TelegramError) as error:
            await client.send_text(7, "готово", "task-1:final")

    assert "private-test-token" not in str(error.value)
    assert "https://" not in str(error.value)


@pytest.mark.asyncio
async def test_tls_error_is_sanitized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise ssl.SSLError("bad record")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TelegramClient("private-test-token", http=http)
        with pytest.raises(TelegramError) as error:
            await client.get_updates(offset=0, timeout=20)

    assert str(error.value) == "Telegram getUpdates transport failed"
