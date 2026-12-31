from dataclasses import dataclass
from enum import StrEnum


class TaskState(StrEnum):
    QUEUED = "queued"
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"


class ApprovalDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class CodexEventKind(StrEnum):
    STATUS = "status"
    QUESTION = "question"
    APPROVAL = "approval"
    FINAL = "final"
    ERROR = "error"


@dataclass(frozen=True)
class QueuedTask:
    task_id: str
    chat_id: int
    text: str
    state: TaskState


@dataclass(frozen=True)
class DeliveryRecord:
    delivery_id: str
    delivery_key: str
    encrypted_payload: bytes | None


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    state: TaskState
    encrypted_payload: bytes | None


@dataclass(frozen=True)
class PendingDelivery:
    delivery_id: str
    delivery_key: str
    text: str


@dataclass(frozen=True)
class TaskMapping:
    task_id: str
    thread_id: str
    turn_id: str


@dataclass(frozen=True)
class PendingQuestion:
    request_id: str
    task_id: str
    turn_id: str
    question_ids: tuple[str, ...]
