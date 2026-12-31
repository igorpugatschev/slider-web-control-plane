from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from telegram_codex_bridge.crypto import PayloadCipher
from telegram_codex_bridge.models import TaskState
from telegram_codex_bridge.storage import BridgeStorage


def make_storage(path: Path) -> BridgeStorage:
    return BridgeStorage(path, PayloadCipher(b"x" * 32))


def test_cipher_rejects_wrong_associated_data() -> None:
    cipher = PayloadCipher(b"x" * 32)
    blob = cipher.encrypt(b"message", aad=b"task-1")

    assert cipher.decrypt(blob, aad=b"task-1") == b"message"
    with pytest.raises(InvalidTag):
        cipher.decrypt(blob, aad=b"task-2")


def test_queue_survives_storage_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / "bridge.sqlite3"
    first = make_storage(db_path)
    task_id = first.enqueue(chat_id=7, text="проверить API")
    first.close()

    second = make_storage(db_path)
    queued = second.claim_next()

    assert queued is not None
    assert queued.task_id == task_id
    assert queued.text == "проверить API"
    second.close()


def test_retention_removes_old_payload_but_keeps_delivery_key(
    tmp_path: Path,
) -> None:
    storage = make_storage(tmp_path / "bridge.sqlite3")
    now = datetime(2026, 7, 28, tzinfo=UTC)
    delivery_id = storage.add_delivered_message(
        delivery_key="task-1:final",
        text="старый ответ",
        created_at=now - timedelta(days=31),
    )

    assert storage.purge_expired(now) == 1
    record = storage.delivery_record(delivery_id)
    assert record.encrypted_payload is None
    assert record.delivery_key == "task-1:final"
    storage.close()


def test_retention_removes_only_old_terminal_queue_payload(
    tmp_path: Path,
) -> None:
    storage = make_storage(tmp_path / "bridge.sqlite3")
    now = datetime(2026, 7, 28, tzinfo=UTC)
    completed_id = storage.enqueue(chat_id=7, text="готовая задача")
    queued_id = storage.enqueue(chat_id=7, text="ожидающая задача")
    storage.set_task_state(
        completed_id,
        TaskState.COMPLETED,
        updated_at=now - timedelta(days=31),
    )

    assert storage.purge_expired(now) == 1
    completed = storage.task_record(completed_id)
    queued = storage.task_record(queued_id)
    assert completed.encrypted_payload is None
    assert completed.state is TaskState.COMPLETED
    assert queued.encrypted_payload is not None
    assert queued.state is TaskState.QUEUED
    assert storage.queue_size() == 2
    storage.close()
