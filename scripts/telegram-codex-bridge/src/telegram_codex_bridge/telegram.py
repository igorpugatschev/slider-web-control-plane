import asyncio
import httpx
import re
from collections.abc import Awaitable, Callable

from .storage import BridgeStorage


class TelegramError(RuntimeError):
    """Sanitized ошибка Telegram transport."""


class TelegramClient:
    def __init__(
        self,
        token: str,
        *,
        http: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._base_url = f"https://api.telegram.org/bot{token}"
        self._http = http
        self._sleep = sleep

    async def get_updates(self, *, offset: int, timeout: int) -> list[dict]:
        payload = await self._request(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": '["message","callback_query"]',
            },
            timeout=httpx.Timeout(timeout + 5.0),
        )
        return payload["result"]

    async def send_text(
        self,
        chat_id: int,
        text: str,
        delivery_key: str,
        reply_markup: dict | None = None,
    ) -> None:
        del delivery_key
        params: dict = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            params["reply_markup"] = reply_markup
        await self._request(
            "sendMessage",
            params,
        )

    async def answer_callback(self, callback_id: str, text: str) -> None:
        await self._request(
            "answerCallbackQuery",
            {"callback_query_id": callback_id, "text": text},
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _request(
        self,
        method: str,
        params: dict,
        *,
        timeout: httpx.Timeout | None = None,
    ) -> dict:
        retryable = {429, 502, 503, 504}
        for attempt in range(3):
            try:
                if method == "getUpdates":
                    response = await self._http.get(
                        f"{self._base_url}/{method}",
                        params=params,
                        timeout=timeout,
                    )
                else:
                    response = await self._http.post(
                        f"{self._base_url}/{method}",
                        data=params,
                        timeout=timeout,
                    )
            except (httpx.HTTPError, OSError) as exc:
                del exc
                raise TelegramError(f"Telegram {method} transport failed") from None

            payload = self._safe_json(response)
            if response.status_code < 400 and payload.get("ok"):
                return payload
            if response.status_code not in retryable or attempt == 2:
                raise TelegramError(
                    f"Telegram {method} failed with HTTP {response.status_code}"
                )
            retry_after = payload.get("parameters", {}).get("retry_after")
            if not isinstance(retry_after, (int, float)):
                retry_after = 0.25 * (2**attempt)
            await self._sleep(min(max(float(retry_after), 0.0), 5.0))
        raise AssertionError("retry loop must return or raise")

    @staticmethod
    def _safe_json(response: httpx.Response) -> dict:
        try:
            payload = response.json()
        except ValueError:
            return {}
        return payload if isinstance(payload, dict) else {}


class TelegramPoller:
    def __init__(
        self,
        client,
        storage: BridgeStorage,
        *,
        allowed_user_id: int,
        allowed_chat_id: int,
        callback_handler: Callable[..., Awaitable[None]] | None = None,
        message_handler: Callable[..., Awaitable[bool]] | None = None,
    ) -> None:
        self._client = client
        self._storage = storage
        self._allowed_user_id = allowed_user_id
        self._allowed_chat_id = allowed_chat_id
        self._callback_handler = callback_handler
        self._message_handler = message_handler

    async def poll_once(self) -> int:
        offset = int(self._storage.get_state("telegram_offset") or "0")
        updates = await self._client.get_updates(offset=offset, timeout=20)
        accepted = 0
        for update in updates:
            update_id = update.get("update_id")
            if not isinstance(update_id, int):
                continue
            next_offset = max(offset, update_id + 1)
            message = update.get("message")
            if self._is_allowed_message(message):
                consumed = False
                if self._message_handler is not None:
                    consumed = await self._message_handler(
                        text=message["text"],
                        user_id=self._allowed_user_id,
                        chat_id=self._allowed_chat_id,
                    )
                if consumed:
                    accepted += 1
                elif self._storage.enqueue_update(
                    update_id=update_id,
                    chat_id=self._allowed_chat_id,
                    text=message["text"],
                ):
                    accepted += 1
            callback = update.get("callback_query")
            if self._is_allowed_callback(callback):
                assert self._callback_handler is not None
                await self._callback_handler(
                    callback_id=callback["id"],
                    data=callback["data"],
                    user_id=self._allowed_user_id,
                    chat_id=self._allowed_chat_id,
                )
                accepted += 1
            self._storage.set_state("telegram_offset", str(next_offset))
            offset = next_offset
        return accepted

    def _is_allowed_message(self, message: object) -> bool:
        if not isinstance(message, dict):
            return False
        sender = message.get("from")
        chat = message.get("chat")
        text = message.get("text")
        return (
            isinstance(sender, dict)
            and sender.get("id") == self._allowed_user_id
            and isinstance(chat, dict)
            and chat.get("id") == self._allowed_chat_id
            and chat.get("type") == "private"
            and isinstance(text, str)
            and bool(text)
        )

    def _is_allowed_callback(self, callback: object) -> bool:
        if self._callback_handler is None or not isinstance(callback, dict):
            return False
        sender = callback.get("from")
        message = callback.get("message")
        chat = message.get("chat") if isinstance(message, dict) else None
        return (
            isinstance(sender, dict)
            and sender.get("id") == self._allowed_user_id
            and isinstance(chat, dict)
            and chat.get("id") == self._allowed_chat_id
            and chat.get("type") == "private"
            and isinstance(callback.get("id"), str)
            and isinstance(callback.get("data"), str)
        )


def split_message(text: str, *, limit: int = 4000) -> list[str]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if len(text) <= limit:
        return [text] if text else []

    parts: list[str] = []
    for paragraph in re.split(r"(?<=\n\n)", text):
        if len(paragraph) <= limit:
            if paragraph:
                parts.append(paragraph)
            continue
        for line in paragraph.splitlines(keepends=True):
            if len(line) <= limit:
                parts.append(line)
                continue
            parts.extend(
                line[index : index + limit]
                for index in range(0, len(line), limit)
            )
    return parts
