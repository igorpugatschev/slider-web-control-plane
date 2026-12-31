from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import re
import secrets

from .models import ApprovalDecision
from .storage import BridgeStorage


class ApprovalRejected(RuntimeError):
    pass


@dataclass(frozen=True)
class ApprovalRequest:
    request_id: str
    task_id: str
    user_id: int
    chat_id: int
    action: str


@dataclass(frozen=True)
class PendingApproval:
    token: str
    allow_callback: str
    deny_callback: str


@dataclass(frozen=True)
class ApprovalResult:
    request_id: str
    task_id: str
    action: str
    allowed: bool


class ApprovalBroker:
    def __init__(self, storage: BridgeStorage, *, ttl: timedelta) -> None:
        self._storage = storage
        self._ttl = ttl

    def create(
        self,
        request: ApprovalRequest,
        *,
        now: datetime,
    ) -> PendingApproval:
        token = secrets.token_urlsafe(32)
        self._storage.store_approval(
            token_hash=self._hash(token),
            request_id=request.request_id,
            task_id=request.task_id,
            user_id=request.user_id,
            chat_id=request.chat_id,
            action=request.action,
            expires_at=now + self._ttl,
        )
        return PendingApproval(
            token=token,
            allow_callback=f"approval:{token}:allow",
            deny_callback=f"approval:{token}:deny",
        )

    def resolve(
        self,
        token: str,
        *,
        user_id: int,
        chat_id: int,
        decision: ApprovalDecision,
        now: datetime,
    ) -> ApprovalResult:
        try:
            request_id, task_id, action = self._storage.consume_approval(
                token_hash=self._hash(token),
                user_id=user_id,
                chat_id=chat_id,
                decision=decision.value,
                now=now,
            )
        except ValueError as exc:
            raise ApprovalRejected(str(exc)) from None
        return ApprovalResult(
            request_id=request_id,
            task_id=task_id,
            action=action,
            allowed=decision is ApprovalDecision.ALLOW,
        )

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


def parse_callback_data(value: str) -> tuple[str, ApprovalDecision]:
    match = re.fullmatch(
        r"approval:([A-Za-z0-9_-]{32,64}):(allow|deny)",
        value,
    )
    if match is None:
        raise ApprovalRejected("invalid callback")
    return match.group(1), ApprovalDecision(match.group(2))
