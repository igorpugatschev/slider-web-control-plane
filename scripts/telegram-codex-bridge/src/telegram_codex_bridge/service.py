import asyncio
from datetime import UTC, datetime
import json

from .approvals import (
    ApprovalBroker,
    ApprovalRequest,
    parse_callback_data,
)
from .codex_protocol import CodexAppServer, CodexEvent
from .config import BridgeConfig
from .redaction import Redactor
from .router import RouterError, SessionRouter
from .storage import BridgeStorage
from .telegram import TelegramClient, TelegramError, TelegramPoller, split_message
from .models import TaskState
from .codex_protocol import AppServerExited


APPROVAL_METHODS = {
    "item/commandExecution/requestApproval",
    "item/fileChange/requestApproval",
    "item/permissions/requestApproval",
}


class BridgeService:
    def __init__(
        self,
        *,
        config: BridgeConfig,
        storage: BridgeStorage,
        telegram: TelegramClient,
        codex: CodexAppServer,
        router: SessionRouter,
        approvals: ApprovalBroker,
        redactor: Redactor,
        poller: TelegramPoller | None = None,
    ) -> None:
        self.config = config
        self.storage = storage
        self.telegram = telegram
        self.codex = codex
        self.router = router
        self.approvals = approvals
        self.redactor = redactor
        self.poller = poller
        self._stop = asyncio.Event()

    async def recover_once(self) -> None:
        await self.codex.close()
        await self.codex.start()
        await self.codex.initialize()
        await self._restore_router_state()

    async def handle_codex_event(self, event: CodexEvent) -> None:
        if event.method in APPROVAL_METHODS and event.request_id is not None:
            await self._handle_approval(event)
            return
        turn_id = self._event_turn_id(event.params)
        if turn_id is None:
            return
        mapping = None
        try:
            task_id = self.storage.task_id_for_turn(turn_id)
        except KeyError:
            task_id = None
        else:
            mapping = self.storage.task_mapping(task_id)
        thread_id = self._event_thread_id(event.params)
        if thread_id is None and mapping is not None:
            thread_id = mapping.thread_id
        if mapping is not None and thread_id != mapping.thread_id:
            return
        attached_thread_id = self.storage.get_state("active_thread_id")
        if attached_thread_id:
            if thread_id != attached_thread_id:
                return
        elif task_id is None:
            return

        if event.method in {"turn/started", "turn/status"} and task_id:
            await self._send_event_text(task_id, "Задание выполняется")
            return
        if event.method == "item/tool/requestUserInput":
            if task_id is None:
                return
            question = self._extract_question(event.params)
            question_ids = self._extract_question_ids(event.params)
            if event.request_id is not None and question and question_ids:
                self.storage.store_pending_question(
                    request_id=str(event.request_id),
                    task_id=task_id,
                    turn_id=turn_id,
                    user_id=self.config.allowed_user_id,
                    chat_id=self.config.allowed_chat_id,
                    question_ids=question_ids,
                    created_at=datetime.now(UTC),
                )
                await self._send_event_text(task_id, question)
            return
        if event.method == "item/completed":
            final = self._extract_final(event)
            if final and thread_id:
                await self.handle_thread_final(thread_id, turn_id, final)
            return
        if event.method == "turn/completed":
            status = self._turn_status(event.params)
            if status in {"failed", "interrupted", "cancelled"}:
                label = (
                    "Задание отменено"
                    if status in {"interrupted", "cancelled"}
                    else "Задание завершилось ошибкой"
                )
                if task_id:
                    await self._send_event_text(task_id, label)
                    self.storage.set_task_state(
                        task_id,
                        TaskState.FAILED,
                        updated_at=datetime.now(UTC),
                    )
                return
            final = self._extract_final(event)
            if final and thread_id:
                await self.handle_thread_final(thread_id, turn_id, final)
            if task_id:
                self.storage.set_task_state(
                    task_id,
                    TaskState.COMPLETED,
                    updated_at=datetime.now(UTC),
                )
            return
        if event.method in {"turn/error", "turn/cancelled"}:
            if task_id is None:
                return
            label = (
                "Задание отменено"
                if event.method == "turn/cancelled"
                else "Задание завершилось ошибкой"
            )
            message = event.params.get("message")
            if isinstance(message, str) and message:
                label = f"{label}: {self.redactor.redact(message)}"
            await self._send_event_text(task_id, label)
            self.storage.set_task_state(
                task_id,
                TaskState.FAILED,
                updated_at=datetime.now(UTC),
            )

    async def handle_message(
        self,
        *,
        text: str,
        user_id: int,
        chat_id: int,
    ) -> bool:
        if (
            user_id != self.config.allowed_user_id
            or chat_id != self.config.allowed_chat_id
        ):
            return False
        if text.startswith("/"):
            await self._handle_command(text)
            return True
        pending = self.storage.consume_pending_question(
            user_id=user_id,
            chat_id=chat_id,
            answered_at=datetime.now(UTC),
        )
        if pending is None:
            return False
        result = {
            "answers": {
                question_id: {"answers": [text]}
                for question_id in pending.question_ids
            }
        }
        try:
            await self.codex.respond(pending.request_id, result)
        except Exception:
            self.storage.restore_pending_question(pending.request_id)
            raise
        return True

    async def _handle_command(self, text: str) -> None:
        command, _, argument = text.strip().partition(" ")
        command = command.split("@", 1)[0].lower()
        if command == "/status":
            attached = self.storage.get_state("active_thread_id")
            mode = "attached" if attached else "supervisor"
            await self._send_command_text("status", f"Шлюз работает. Режим: {mode}.")
            return
        if command == "/sessions":
            sessions = await self.router.list_safe_sessions()
            lines = ["Доступные сессии:"]
            lines.extend(
                f"{item.thread_id} | {item.status} | {item.cwd}"
                for item in sessions
            )
            if not sessions:
                lines.append("Нет доступных сессий.")
            await self._send_command_text("sessions", "\n".join(lines))
            return
        if command == "/attach":
            if not argument:
                await self._send_command_text("attach", "Укажите ID сессии.")
                return
            try:
                await self.router.attach(argument.strip())
            except RouterError:
                await self._send_command_text("attach", "Сессия недоступна.")
                return
            await self._send_command_text("attach", "Сессия подключена.")
            return
        if command == "/detach":
            await self.router.detach()
            await self._send_command_text("detach", "Активна supervisor-сессия.")
            return
        if command == "/cancel":
            mapping = self.storage.active_task_mapping()
            if mapping is None:
                await self._send_command_text("cancel", "Нет активного задания.")
                return
            await self.codex.interrupt_turn(mapping.thread_id, mapping.turn_id)
            await self._send_command_text("cancel", "Отмена запрошена.")
            return
        await self._send_command_text("unknown", "Неизвестная команда.")

    async def _send_command_text(self, name: str, text: str) -> None:
        try:
            await self.telegram.send_text(
                self.config.allowed_chat_id,
                text,
                f"command:{name}",
            )
        except TelegramError:
            pass

    async def _handle_approval(self, event: CodexEvent) -> None:
        assert event.request_id is not None
        action = self.redactor.redact(self._describe_action(event.params))
        task_id = str(event.params.get("turnId", "unknown"))
        pending = self.approvals.create(
            ApprovalRequest(
                request_id=str(event.request_id),
                task_id=task_id,
                user_id=self.config.allowed_user_id,
                chat_id=self.config.allowed_chat_id,
                action=action,
            ),
            now=datetime.now(UTC),
        )
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "Разрешить", "callback_data": pending.allow_callback},
                    {"text": "Отклонить", "callback_data": pending.deny_callback},
                ]
            ]
        }
        await self.telegram.send_text(
            self.config.allowed_chat_id,
            f"Требуется подтверждение:\n{action}",
            f"approval:{event.request_id}",
            reply_markup=keyboard,
        )

    async def handle_callback(
        self,
        *,
        callback_id: str,
        data: str,
        user_id: int,
        chat_id: int,
    ) -> None:
        token, decision = parse_callback_data(data)
        result = self.approvals.resolve(
            token,
            user_id=user_id,
            chat_id=chat_id,
            decision=decision,
            now=datetime.now(UTC),
        )
        await self.telegram.answer_callback(callback_id, "Принято")
        await self.codex.respond(result.request_id, {"decision": "decline"})
        if result.allowed:
            await self.router.submit_approved_mutation(result.action, result)

    async def handle_final(self, task_id: str, text: str) -> None:
        await self._queue_final(f"{task_id}:final", text)

    async def handle_thread_final(
        self,
        thread_id: str,
        turn_id: str,
        text: str,
    ) -> None:
        if text.strip() == "DONT_NOTIFY":
            return
        await self._queue_final(
            f"thread:{thread_id}:turn:{turn_id}:final",
            text,
        )

    async def _queue_final(self, delivery_scope: str, text: str) -> None:
        sanitized = self.redactor.redact(text)
        for index, part in enumerate(split_message(sanitized)):
            self.storage.queue_delivery(
                delivery_key=f"{delivery_scope}:{index}",
                text=part,
                created_at=datetime.now(UTC),
            )
        await self.retry_deliveries()

    async def retry_deliveries(self) -> None:
        for delivery in self.storage.pending_deliveries():
            try:
                await self.telegram.send_text(
                    self.config.allowed_chat_id,
                    delivery.text,
                    delivery.delivery_key,
                )
            except TelegramError:
                continue
            self.storage.mark_delivered(
                delivery.delivery_id,
                delivered_at=datetime.now(UTC),
            )

    async def process_queue_once(self) -> bool:
        task = self.storage.claim_next()
        if task is None:
            return False
        try:
            thread_id = await self.router.active_thread_id()
            turn_id = await self.router.submit(task.text)
            self.storage.save_task_mapping(
                task_id=task.task_id,
                thread_id=thread_id,
                turn_id=turn_id,
                created_at=datetime.now(UTC),
            )
        except Exception:
            self.storage.set_task_state(
                task.task_id,
                TaskState.FAILED,
                updated_at=datetime.now(UTC),
            )
            raise
        return True

    async def monitor_app_server(self) -> None:
        recovered = False
        while not self._stop.is_set():
            async for event in self.codex.notifications():
                await self.handle_codex_event(event)
            if self._stop.is_set():
                return
            if recovered:
                raise AppServerExited("repeated app-server death")
            await self.recover_once()
            recovered = True

    async def run(self) -> None:
        try:
            await self.codex.start()
            await self.codex.initialize()
            await self._restore_router_state()
            if self.poller is None:
                raise RuntimeError("Telegram poller is not configured")
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(self._poll_loop()),
                    group.create_task(self.monitor_app_server()),
                    group.create_task(self._queue_loop()),
                    group.create_task(self._delivery_loop()),
                ]
                await self._stop.wait()
                for task in tasks:
                    task.cancel()
        finally:
            await self.close()

    def stop(self) -> None:
        self._stop.set()

    async def _poll_loop(self) -> None:
        assert self.poller is not None
        while not self._stop.is_set():
            try:
                await self.poller.poll_once()
            except TelegramError:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=0.25)
                except TimeoutError:
                    pass

    async def _queue_loop(self) -> None:
        while not self._stop.is_set():
            if not await self.process_queue_once():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=0.2)
                except TimeoutError:
                    pass

    async def _delivery_loop(self) -> None:
        while not self._stop.is_set():
            await self.retry_deliveries()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=5)
            except TimeoutError:
                pass

    @staticmethod
    def _describe_action(params: dict) -> str:
        if isinstance(params.get("action"), str):
            return params["action"]
        safe = {
            key: value
            for key, value in params.items()
            if key in {"command", "cwd", "path", "reason"}
        }
        return json.dumps(safe, ensure_ascii=False, sort_keys=True)

    async def _send_event_text(self, task_id: str, text: str) -> None:
        try:
            await self.telegram.send_text(
                self.config.allowed_chat_id,
                self.redactor.redact(text),
                f"{task_id}:event",
            )
        except TelegramError:
            pass

    @staticmethod
    def _extract_question(params: dict) -> str | None:
        question = params.get("question")
        if isinstance(question, str):
            return question
        questions = params.get("questions")
        if isinstance(questions, list) and questions:
            first = questions[0]
            if isinstance(first, dict):
                prompt = first.get("question") or first.get("prompt")
                return prompt if isinstance(prompt, str) else None
        return None

    @staticmethod
    def _extract_question_ids(params: dict) -> tuple[str, ...]:
        questions = params.get("questions")
        if not isinstance(questions, list):
            return ()
        return tuple(
            question["id"]
            for question in questions
            if isinstance(question, dict) and isinstance(question.get("id"), str)
        )

    @staticmethod
    def _extract_final(event: CodexEvent) -> str | None:
        final = event.params.get("finalResponse")
        if event.method == "turn/completed" and isinstance(final, str):
            return final
        item = event.params.get("item")
        if event.method == "turn/completed":
            turn = event.params.get("turn")
            items = turn.get("items") if isinstance(turn, dict) else None
            if isinstance(items, list):
                for candidate in reversed(items):
                    extracted = BridgeService._final_answer_text(candidate)
                    if extracted:
                        return extracted
            return None
        return BridgeService._final_answer_text(item)

    @staticmethod
    def _final_answer_text(item: object) -> str | None:
        if (
            isinstance(item, dict)
            and item.get("type") == "agentMessage"
            and item.get("phase") == "final_answer"
            and isinstance(item.get("text"), str)
        ):
            return item["text"]
        return None

    @staticmethod
    def _event_thread_id(params: dict) -> str | None:
        thread_id = params.get("threadId")
        return thread_id if isinstance(thread_id, str) else None

    @staticmethod
    def _event_turn_id(params: dict) -> str | None:
        turn_id = params.get("turnId")
        if isinstance(turn_id, str):
            return turn_id
        turn = params.get("turn")
        if isinstance(turn, dict) and isinstance(turn.get("id"), str):
            return turn["id"]
        return None

    @staticmethod
    def _turn_status(params: dict) -> str | None:
        turn = params.get("turn")
        if isinstance(turn, dict) and isinstance(turn.get("status"), str):
            return turn["status"]
        return None

    async def close(self) -> None:
        for close in (
            getattr(self.telegram, "close", None),
            getattr(self.codex, "close", None),
        ):
            if close is None:
                continue
            try:
                await close()
            except Exception:
                pass
        try:
            self.storage.close()
        except Exception:
            pass

    async def _restore_router_state(self) -> None:
        try:
            await self.router.restore_state()
        except RouterError:
            await self._send_command_text(
                "attachment-restore",
                "Подключённая сессия недоступна; attachment сохранён.",
            )
