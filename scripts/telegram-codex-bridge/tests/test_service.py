from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from telegram_codex_bridge.approvals import ApprovalBroker
from telegram_codex_bridge.codex_protocol import AppServerExited, CodexEvent
from telegram_codex_bridge.codex_protocol import ThreadSummary
from telegram_codex_bridge.config import BridgeConfig
from telegram_codex_bridge.crypto import PayloadCipher
from telegram_codex_bridge.redaction import Redactor
from telegram_codex_bridge.router import RouterError
from telegram_codex_bridge.service import BridgeService
from telegram_codex_bridge.storage import BridgeStorage
from telegram_codex_bridge.telegram import TelegramError


ROOTS = (
    Path("/Volumes/SliderCS/slider/slider-web-control-plane"),
    Path("/Volumes/SliderCS/slider/slider-autotests"),
    Path("/Volumes/SliderCS/slider/slider-qa-docs"),
)


class FakeTelegram:
    def __init__(self) -> None:
        self.fail_once = True
        self.sent: list[tuple[str, dict | None]] = []
        self.texts: list[str] = []
        self.callbacks: list[str] = []
        self.closed = False

    async def send_text(
        self,
        chat_id: int,
        text: str,
        delivery_key: str,
        reply_markup: dict | None = None,
    ) -> None:
        if delivery_key.startswith("task-1:final") and self.fail_once:
            self.fail_once = False
            raise TelegramError("sanitized")
        self.sent.append((delivery_key, reply_markup))
        self.texts.append(text)

    async def answer_callback(self, callback_id: str, text: str) -> None:
        self.callbacks.append(callback_id)

    async def close(self) -> None:
        self.closed = True


class FakeCodex:
    def __init__(self) -> None:
        self.responses: list[tuple[str, dict]] = []
        self.restarts = 0
        self.notification_runs = 0

    async def close(self) -> None:
        pass

    async def start(self) -> None:
        self.restarts += 1

    async def initialize(self):
        return None

    async def respond(self, request_id: str, result: dict) -> None:
        self.responses.append((request_id, result))

    async def interrupt_turn(self, thread_id: str, turn_id: str) -> None:
        self.responses.append(
            ("interrupt", {"thread_id": thread_id, "turn_id": turn_id})
        )

    async def notifications(self):
        self.notification_runs += 1
        if False:
            yield None


class FakeRouter:
    def __init__(self, storage: BridgeStorage | None = None) -> None:
        self.storage = storage
        self.mutations: list[str] = []
        self.resumed = 0
        self.submitted: list[str] = []
        self.attached: list[str] = []
        self.restore_error = False

    async def ensure_supervisor(self) -> str:
        self.resumed += 1
        return "supervisor"

    async def submit_approved_mutation(self, text: str, approval) -> str:
        self.mutations.append(text)
        return "turn-1"

    async def active_thread_id(self) -> str:
        if self.storage is not None:
            active = self.storage.get_state("active_thread_id")
            if active:
                return active
        return "supervisor"

    async def submit(self, text: str) -> str:
        self.submitted.append(text)
        return (
            "turn-queued"
            if len(self.submitted) == 1
            else f"turn-queued-{len(self.submitted)}"
        )

    async def restore_state(self) -> None:
        if self.restore_error:
            raise RouterError("raw attached failure")
        self.resumed += 1

    async def list_safe_sessions(self) -> list[ThreadSummary]:
        return [
            ThreadSummary(
                "session-1",
                "message-derived title",
                "idle",
                ROOTS[0],
                None,
            )
        ]

    async def attach(self, session_id: str) -> None:
        self.attached.append(session_id)

    async def detach(self) -> None:
        self.attached.append("detached")


@pytest.fixture
def service(tmp_path: Path) -> BridgeService:
    storage = BridgeStorage(
        tmp_path / "bridge.sqlite3",
        PayloadCipher(b"x" * 32),
    )
    config = BridgeConfig("test-token", 7, 7, ROOTS)
    value = BridgeService(
        config=config,
        storage=storage,
        telegram=FakeTelegram(),
        codex=FakeCodex(),
        router=FakeRouter(storage),
        approvals=ApprovalBroker(storage, ttl=timedelta(minutes=15)),
        redactor=Redactor(["secret-value"]),
    )
    yield value
    storage.close()


@pytest.mark.asyncio
async def test_recovery_resumes_supervisor(service: BridgeService) -> None:
    await service.recover_once()

    assert service.codex.restarts == 1
    assert service.router.resumed == 1


@pytest.mark.asyncio
async def test_attached_restore_failure_keeps_state_and_sends_safe_status(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")
    service.storage.set_state("active_thread_cwd", str(ROOTS[0]))
    service.router.restore_error = True

    await service._restore_router_state()

    assert service.storage.get_state("active_thread_id") == "attached"
    assert service.telegram.texts == [
        "Подключённая сессия недоступна; attachment сохранён."
    ]
    assert "raw attached failure" not in service.telegram.texts[0]


@pytest.mark.asyncio
async def test_final_delivery_retries_without_duplicate(
    service: BridgeService,
) -> None:
    await service.handle_final("task-1", "done")
    await service.retry_deliveries()
    await service.retry_deliveries()

    keys = [key for key, _ in service.telegram.sent]
    assert len(keys) == 1
    assert keys[0].startswith("task-1:final")


@pytest.mark.asyncio
async def test_native_approval_creates_separate_mutating_turn(
    service: BridgeService,
) -> None:
    await service.handle_codex_event(
        CodexEvent(
            request_id="request-1",
            method="item/fileChange/requestApproval",
            params={"turnId": "task-1", "action": "change config.py"},
        )
    )
    _, markup = service.telegram.sent[-1]
    callback = markup["inline_keyboard"][0][0]["callback_data"]

    await service.handle_callback(
        callback_id="callback-1",
        data=callback,
        user_id=7,
        chat_id=7,
    )

    assert service.codex.responses == [
        ("request-1", {"decision": "decline"})
    ]
    assert service.router.mutations == ["change config.py"]


@pytest.mark.asyncio
async def test_queued_task_maps_turn_and_final_delivery(
    service: BridgeService,
) -> None:
    task_id = service.storage.enqueue(chat_id=7, text="queued work")

    assert await service.process_queue_once()
    mapping = service.storage.task_mapping(task_id)
    assert (mapping.thread_id, mapping.turn_id) == (
        "supervisor",
        "turn-queued",
    )

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="turn/completed",
            params={"turnId": "turn-queued", "finalResponse": "done"},
        )
    )

    assert service.storage.task_record(task_id).state.value == "completed"
    assert any(
        key.startswith("thread:supervisor:turn:turn-queued:final")
        for key, _ in service.telegram.sent
    )


@pytest.mark.asyncio
async def test_one_recovery_resumes_state_and_second_death_terminates(
    service: BridgeService,
) -> None:
    with pytest.raises(AppServerExited, match="repeated"):
        await service.monitor_app_server()

    assert service.codex.restarts == 1
    assert service.router.resumed == 1
    assert service.codex.notification_runs == 2


@pytest.mark.asyncio
async def test_question_answer_is_consumed_once_without_new_task(
    service: BridgeService,
) -> None:
    task_id = service.storage.enqueue(chat_id=7, text="queued work")
    await service.process_queue_once()
    await service.handle_codex_event(
        CodexEvent(
            request_id="question-1",
            method="item/tool/requestUserInput",
            params={
                "turnId": "turn-queued",
                "questions": [
                    {
                        "id": "choice",
                        "header": "Режим",
                        "question": "Как продолжить?",
                    }
                ],
            },
        )
    )

    assert await service.handle_message(text="/status", user_id=7, chat_id=7)
    assert not await service.handle_message(text="чужой", user_id=8, chat_id=7)
    assert await service.handle_message(text="локально", user_id=7, chat_id=7)
    assert not await service.handle_message(text="повтор", user_id=7, chat_id=7)
    assert service.codex.responses == [
        (
            "question-1",
            {"answers": {"choice": {"answers": ["локально"]}}},
        )
    ]
    assert service.storage.queue_size() == 1
    assert service.storage.task_record(task_id).state.value == "active"


@pytest.mark.asyncio
async def test_commands_are_consumed_without_becoming_tasks(
    service: BridgeService,
) -> None:
    for command in (
        "/status",
        "/sessions",
        "/attach session-1",
        "/detach",
    ):
        assert await service.handle_message(text=command, user_id=7, chat_id=7)

    assert service.storage.queue_size() == 0
    assert service.router.attached == ["session-1", "detached"]
    assert "message-derived title" not in "\n".join(service.telegram.texts)


@pytest.mark.asyncio
async def test_tool_item_completion_does_not_complete_task(
    service: BridgeService,
) -> None:
    task_id = service.storage.enqueue(chat_id=7, text="queued work")
    await service.process_queue_once()

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "turnId": "turn-queued",
                "item": {"type": "commandExecution", "status": "completed"},
            },
        )
    )

    assert service.storage.task_record(task_id).state.value == "active"


@pytest.mark.asyncio
async def test_next_task_starts_only_after_active_task_is_terminal(
    service: BridgeService,
) -> None:
    first_task = service.storage.enqueue(chat_id=7, text="first")
    second_task = service.storage.enqueue(chat_id=7, text="second")

    assert await service.process_queue_once()
    assert not await service.process_queue_once()
    assert service.router.submitted == ["first"]

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="turn/completed",
            params={"turnId": "turn-queued"},
        )
    )

    assert await service.process_queue_once()
    assert service.router.submitted == ["first", "second"]
    assert service.storage.task_record(first_task).state.value == "completed"
    assert service.storage.task_record(second_task).state.value == "active"


@pytest.mark.asyncio
async def test_poll_loop_survives_transient_telegram_error(
    service: BridgeService,
) -> None:
    class TransientPoller:
        calls = 0

        async def poll_once(self) -> int:
            self.calls += 1
            if self.calls == 1:
                raise TelegramError("sanitized")
            service.stop()
            return 0

    poller = TransientPoller()
    service.poller = poller

    await service._poll_loop()

    assert poller.calls == 2


@pytest.mark.asyncio
async def test_commentary_item_is_not_delivered(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "threadId": "attached",
                "turnId": "ui-turn",
                "item": {
                    "id": "commentary-1",
                    "type": "agentMessage",
                    "phase": "commentary",
                    "text": "intermediate",
                },
            },
        )
    )

    assert service.telegram.texts == []


@pytest.mark.asyncio
async def test_final_answer_item_is_delivered(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "threadId": "attached",
                "turnId": "ui-turn",
                "item": {
                    "id": "final-1",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "final",
                },
            },
        )
    )

    assert service.telegram.texts == ["final"]


@pytest.mark.asyncio
async def test_ui_originated_final_is_delivered_once(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")
    event = CodexEvent(
        request_id=None,
        method="item/completed",
        params={
            "threadId": "attached",
            "turnId": "ui-turn",
            "item": {
                "id": "final-1",
                "type": "agentMessage",
                "phase": "final_answer",
                "text": "from ui",
            },
        },
    )

    await service.handle_codex_event(event)
    await service.handle_codex_event(event)

    assert service.telegram.texts == ["from ui"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "expected"),
    [("NOTIFY", ["NOTIFY"]), ("DONT_NOTIFY", [])],
)
async def test_heartbeat_notification_policy(
    service: BridgeService,
    text: str,
    expected: list[str],
) -> None:
    service.storage.set_state("active_thread_id", "attached")
    event = CodexEvent(
        request_id=None,
        method="item/completed",
        params={
            "threadId": "attached",
            "turnId": "heartbeat-turn",
            "item": {
                "id": "heartbeat-final",
                "type": "agentMessage",
                "phase": "final_answer",
                "text": text,
            },
        },
    )

    await service.handle_codex_event(event)
    await service.handle_codex_event(event)

    assert service.telegram.texts == expected


@pytest.mark.asyncio
async def test_telegram_originated_final_is_not_duplicated(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")
    task_id = service.storage.enqueue(chat_id=7, text="telegram")
    await service.process_queue_once()
    mapping = service.storage.task_mapping(task_id)
    item = {
        "id": "telegram-final",
        "type": "agentMessage",
        "phase": "final_answer",
        "text": "done",
    }

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "threadId": mapping.thread_id,
                "turnId": mapping.turn_id,
                "item": item,
            },
        )
    )
    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="turn/completed",
            params={
                "threadId": mapping.thread_id,
                "turn": {
                    "id": mapping.turn_id,
                    "status": "completed",
                    "items": [item],
                },
            },
        )
    )

    assert service.telegram.texts == ["done"]


@pytest.mark.asyncio
async def test_restart_preserves_attachment_subscription(
    tmp_path: Path,
) -> None:
    database = tmp_path / "bridge.sqlite3"
    first = BridgeStorage(database, PayloadCipher(b"x" * 32))
    first.set_state("active_thread_id", "attached")
    first.set_state("active_thread_cwd", str(ROOTS[0]))
    first.close()
    second = BridgeStorage(database, PayloadCipher(b"x" * 32))
    config = BridgeConfig("test-token", 7, 7, ROOTS)
    service = BridgeService(
        config=config,
        storage=second,
        telegram=FakeTelegram(),
        codex=FakeCodex(),
        router=FakeRouter(second),
        approvals=ApprovalBroker(second, ttl=timedelta(minutes=15)),
        redactor=Redactor([]),
    )

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "threadId": "attached",
                "turnId": "after-restart",
                "item": {
                    "id": "final-1",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "restored",
                },
            },
        )
    )

    assert service.telegram.texts == ["restored"]
    second.close()


@pytest.mark.asyncio
async def test_foreign_thread_event_is_not_delivered(
    service: BridgeService,
) -> None:
    service.storage.set_state("active_thread_id", "attached")

    await service.handle_codex_event(
        CodexEvent(
            request_id=None,
            method="item/completed",
            params={
                "threadId": "foreign",
                "turnId": "foreign-turn",
                "item": {
                    "id": "final-1",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": "foreign",
                },
            },
        )
    )

    assert service.telegram.texts == []
