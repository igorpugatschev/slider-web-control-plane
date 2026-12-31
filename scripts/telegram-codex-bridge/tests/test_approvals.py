from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from telegram_codex_bridge.approvals import (
    ApprovalBroker,
    ApprovalRejected,
    ApprovalRequest,
    parse_callback_data,
)
from telegram_codex_bridge.crypto import PayloadCipher
from telegram_codex_bridge.models import ApprovalDecision
from telegram_codex_bridge.storage import BridgeStorage


def test_approval_is_exact_expiring_and_single_use(tmp_path: Path) -> None:
    now = datetime(2026, 7, 28, tzinfo=UTC)
    storage = BridgeStorage(
        tmp_path / "bridge.sqlite3",
        PayloadCipher(b"x" * 32),
    )
    broker = ApprovalBroker(storage, ttl=timedelta(minutes=15))
    pending = broker.create(
        ApprovalRequest(
            request_id="request-1",
            task_id="task-1",
            user_id=7,
            chat_id=7,
            action="изменить config.py",
        ),
        now=now,
    )

    assert parse_callback_data(pending.allow_callback) == (
        pending.token,
        ApprovalDecision.ALLOW,
    )
    with pytest.raises(ApprovalRejected, match="identity"):
        broker.resolve(
            pending.token,
            user_id=8,
            chat_id=7,
            decision=ApprovalDecision.ALLOW,
            now=now,
        )
    resolved = broker.resolve(
        pending.token,
        user_id=7,
        chat_id=7,
        decision=ApprovalDecision.ALLOW,
        now=now,
    )
    assert resolved.allowed
    assert resolved.request_id == "request-1"
    with pytest.raises(ApprovalRejected, match="resolved"):
        broker.resolve(
            pending.token,
            user_id=7,
            chat_id=7,
            decision=ApprovalDecision.ALLOW,
            now=now,
        )

    expired = broker.create(
        ApprovalRequest("request-2", "task-2", 7, 7, "изменить файл"),
        now=now,
    )
    with pytest.raises(ApprovalRejected, match="expired"):
        broker.resolve(
            expired.token,
            user_id=7,
            chat_id=7,
            decision=ApprovalDecision.ALLOW,
            now=now + timedelta(minutes=16),
        )
    storage.close()


@pytest.mark.parametrize(
    "value",
    [
        "approval:token:approve",
        "approval:token:allow:extra",
        "other:token:allow",
        "approval::allow",
    ],
)
def test_callback_parser_rejects_non_contract_values(value: str) -> None:
    with pytest.raises(ApprovalRejected, match="callback"):
        parse_callback_data(value)
