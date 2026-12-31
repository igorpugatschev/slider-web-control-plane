import asyncio
from pathlib import Path
import sys

import pytest

from telegram_codex_bridge.codex_protocol import (
    AppServerExited,
    CodexAppServer,
    DEFAULT_CODEX_COMMAND,
    PolicyMismatch,
)


FAKE_SERVER = Path(__file__).with_name("fake_app_server.py")
ROOTS = (
    Path("/Volumes/SliderCS/slider/slider-web-control-plane"),
    Path("/Volumes/SliderCS/slider/slider-autotests"),
    Path("/Volumes/SliderCS/slider/slider-qa-docs"),
)


def test_default_command_uses_app_bundled_codex() -> None:
    assert DEFAULT_CODEX_COMMAND == (
        "/Applications/ChatGPT.app/Contents/Resources/codex",
        "app-server",
        "--stdio",
    )


@pytest.fixture
async def client() -> CodexAppServer:
    value = CodexAppServer(
        command=(sys.executable, "-u", str(FAKE_SERVER)),
        allowed_roots=ROOTS,
    )
    await value.start()
    yield value
    await value.close()


@pytest.mark.asyncio
async def test_out_of_order_responses_match_requests(
    client: CodexAppServer,
) -> None:
    listing, reading = await asyncio.gather(
        client.request("thread/list", {}),
        client.request("thread/read", {"threadId": "t1"}),
    )

    assert listing["kind"] == "list"
    assert reading["kind"] == "read"


@pytest.mark.asyncio
async def test_pending_requests_fail_when_server_exits(
    client: CodexAppServer,
) -> None:
    with pytest.raises(AppServerExited):
        await client.request("thread/list", {"exit": True})


@pytest.mark.asyncio
async def test_local_auth_and_enforcement_payloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-inherited")
    client = CodexAppServer(
        command=(sys.executable, "-u", str(FAKE_SERVER)),
        allowed_roots=ROOTS,
    )
    await client.start()
    try:
        capabilities = await client.initialize()
        thread = await client.start_thread(ROOTS[0])
        await client.resume_thread(thread.thread_id, ROOTS[0])
        assert await client.start_turn(thread.thread_id, "read") == "turn-1"
        assert await client.start_turn(
            thread.thread_id,
            "mutate",
            mutating=True,
        ) == "turn-1"

        assert not capabilities.has_openai_key
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_effective_policy_mismatch_blocks_thread() -> None:
    client = CodexAppServer(
        command=(sys.executable, "-u", str(FAKE_SERVER), "--mismatch"),
        allowed_roots=ROOTS,
    )
    await client.start()
    try:
        await client.initialize()
        with pytest.raises(PolicyMismatch, match="cwd"):
            await client.start_thread(ROOTS[0])
    finally:
        await client.close()
