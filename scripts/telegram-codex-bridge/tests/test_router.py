from pathlib import Path

import pytest

from telegram_codex_bridge.approvals import ApprovalResult
from telegram_codex_bridge.codex_protocol import (
    AppServerProtocolError,
    ThreadInfo,
    ThreadSummary,
)
from telegram_codex_bridge.config import BridgeConfig
from telegram_codex_bridge.crypto import PayloadCipher
from telegram_codex_bridge.router import RouterError, SessionRouter
from telegram_codex_bridge.storage import BridgeStorage


ROOTS = (
    Path("/Volumes/SliderCS/slider/slider-web-control-plane"),
    Path("/Volumes/SliderCS/slider/slider-autotests"),
    Path("/Volumes/SliderCS/slider/slider-qa-docs"),
)


class FakeCodex:
    def __init__(self) -> None:
        self.sessions = [
            ThreadSummary("inside", "Работа", "idle", ROOTS[0], None),
            ThreadSummary("outside", "Чужая", "idle", Path("/outside"), None),
        ]
        self.resumed: list[tuple[str, Path]] = []
        self.started_turns: list[tuple[str, str, bool]] = []
        self.stale_threads: set[str] = set()

    async def start_thread(self, cwd: Path) -> ThreadInfo:
        return ThreadInfo("supervisor", cwd)

    async def resume_thread(self, thread_id: str, cwd: Path) -> ThreadInfo:
        if thread_id in self.stale_threads:
            raise AppServerProtocolError(
                "Codex app-server request failed with code -32600"
            )
        self.resumed.append((thread_id, cwd))
        return ThreadInfo(thread_id, cwd)

    async def list_threads(self) -> list[ThreadSummary]:
        return self.sessions

    async def start_turn(
        self,
        thread_id: str,
        text: str,
        *,
        mutating: bool = False,
    ) -> str:
        self.started_turns.append((thread_id, text, mutating))
        return f"turn-{len(self.started_turns)}"


@pytest.fixture
def router(tmp_path: Path) -> SessionRouter:
    storage = BridgeStorage(
        tmp_path / "bridge.sqlite3",
        PayloadCipher(b"x" * 32),
    )
    config = BridgeConfig("test-token", 7, 7, ROOTS)
    value = SessionRouter(FakeCodex(), storage, config)
    yield value
    storage.close()


@pytest.mark.asyncio
async def test_sessions_exclude_outside_workspaces(
    router: SessionRouter,
) -> None:
    sessions = await router.list_safe_sessions()

    assert [item.thread_id for item in sessions] == ["inside"]
    with pytest.raises(RouterError, match="allowed"):
        await router.attach("outside")


@pytest.mark.asyncio
async def test_attach_routes_readonly_and_approved_mutation(
    router: SessionRouter,
) -> None:
    assert await router.ensure_supervisor() == "supervisor"
    assert await router.ensure_supervisor() == "supervisor"
    await router.attach("inside")
    await router.submit("read")
    await router.submit_approved_mutation(
        "change",
        ApprovalResult("request-1", "task-1", "change", True),
    )
    await router.detach()
    await router.submit("back")

    assert router.codex.resumed == [("inside", ROOTS[0])]
    assert router.codex.started_turns == [
        ("inside", "read", False),
        ("inside", "change", True),
        ("supervisor", "back", False),
    ]


@pytest.mark.asyncio
async def test_stale_supervisor_is_replaced_without_crash_loop(
    router: SessionRouter,
) -> None:
    router._storage.set_state("supervisor_thread_id", "stale-supervisor")
    router.codex.stale_threads.add("stale-supervisor")

    await router.restore_state()

    assert await router.active_thread_id() == "supervisor"
    assert router._storage.get_state("supervisor_thread_id") == "supervisor"
