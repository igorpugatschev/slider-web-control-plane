from datetime import datetime, timedelta
from pathlib import Path
import json
import sqlite3
import uuid

from .crypto import PayloadCipher
from .models import (
    DeliveryRecord,
    PendingDelivery,
    PendingQuestion,
    QueuedTask,
    TaskRecord,
    TaskMapping,
    TaskState,
)


class BridgeStorage:
    def __init__(self, path: Path, cipher: PayloadCipher) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._cipher = cipher
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS queue (
                task_id TEXT PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                encrypted_payload BLOB,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS seen_updates (
                update_id INTEGER PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                delivery_id TEXT PRIMARY KEY,
                delivery_key TEXT NOT NULL UNIQUE,
                encrypted_payload BLOB,
                created_at TEXT NOT NULL,
                delivered_at TEXT
            );
            CREATE TABLE IF NOT EXISTS approvals (
                token_hash TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                encrypted_action BLOB NOT NULL,
                expires_at TEXT NOT NULL,
                resolved_at TEXT,
                decision TEXT
            );
            CREATE TABLE IF NOT EXISTS task_runs (
                task_id TEXT PRIMARY KEY REFERENCES queue(task_id),
                thread_id TEXT NOT NULL,
                turn_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pending_questions (
                request_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES queue(task_id),
                turn_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                encrypted_payload BLOB NOT NULL,
                created_at TEXT NOT NULL,
                answered_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_pending_question_per_chat
            ON pending_questions(user_id, chat_id)
            WHERE answered_at IS NULL;
            """
        )
        self._db.commit()

    def enqueue(self, *, chat_id: int, text: str) -> str:
        task_id = str(uuid.uuid4())
        encrypted = self._cipher.encrypt(
            text.encode("utf-8"),
            aad=f"queue:{task_id}".encode(),
        )
        self._db.execute(
            """
            INSERT INTO queue(
                task_id, chat_id, encrypted_payload, state, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                chat_id,
                encrypted,
                TaskState.QUEUED.value,
                (now := datetime.now().astimezone()).isoformat(),
                now.isoformat(),
            ),
        )
        self._db.commit()
        return task_id

    def enqueue_update(self, *, update_id: int, chat_id: int, text: str) -> bool:
        with self._db:
            inserted = self._db.execute(
                "INSERT OR IGNORE INTO seen_updates(update_id) VALUES (?)",
                (update_id,),
            ).rowcount
            if not inserted:
                return False
            self.enqueue(chat_id=chat_id, text=text)
        return True

    def claim_next(self) -> QueuedTask | None:
        self._db.execute("BEGIN IMMEDIATE")
        row = self._db.execute(
            """
            SELECT task_id, chat_id, encrypted_payload
            FROM queue
            WHERE state = ?
              AND NOT EXISTS (
                  SELECT 1
                  FROM queue AS active_queue
                  WHERE active_queue.state = ?
              )
            ORDER BY created_at, task_id
            LIMIT 1
            """,
            (TaskState.QUEUED.value, TaskState.ACTIVE.value),
        ).fetchone()
        if row is None:
            self._db.commit()
            return None
        task_id, chat_id, encrypted = row
        self._db.execute(
            "UPDATE queue SET state = ?, updated_at = ? WHERE task_id = ?",
            (TaskState.ACTIVE.value, datetime.now().astimezone().isoformat(), task_id),
        )
        self._db.commit()
        text = self._cipher.decrypt(
            encrypted,
            aad=f"queue:{task_id}".encode(),
        ).decode("utf-8")
        return QueuedTask(task_id, chat_id, text, TaskState.ACTIVE)

    def close(self) -> None:
        self._db.close()

    def add_delivered_message(
        self,
        *,
        delivery_key: str,
        text: str,
        created_at: datetime,
    ) -> str:
        delivery_id = str(uuid.uuid4())
        encrypted = self._cipher.encrypt(
            text.encode("utf-8"),
            aad=f"deliveries:{delivery_id}".encode(),
        )
        self._db.execute(
            """
            INSERT INTO deliveries(
                delivery_id, delivery_key, encrypted_payload, created_at,
                delivered_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                delivery_id,
                delivery_key,
                encrypted,
                created_at.isoformat(),
                created_at.isoformat(),
            ),
        )
        self._db.commit()
        return delivery_id

    def purge_expired(self, now: datetime) -> int:
        cutoff = (now - timedelta(days=30)).isoformat()
        deliveries = self._db.execute(
            """
            UPDATE deliveries
            SET encrypted_payload = NULL
            WHERE created_at < ? AND encrypted_payload IS NOT NULL
            """,
            (cutoff,),
        )
        tasks = self._db.execute(
            """
            UPDATE queue
            SET encrypted_payload = NULL
            WHERE updated_at < ?
              AND state IN (?, ?)
              AND encrypted_payload IS NOT NULL
            """,
            (
                cutoff,
                TaskState.COMPLETED.value,
                TaskState.FAILED.value,
            ),
        )
        self._db.commit()
        return deliveries.rowcount + tasks.rowcount

    def delivery_record(self, delivery_id: str) -> DeliveryRecord:
        row = self._db.execute(
            """
            SELECT delivery_id, delivery_key, encrypted_payload
            FROM deliveries
            WHERE delivery_id = ?
            """,
            (delivery_id,),
        ).fetchone()
        if row is None:
            raise KeyError(delivery_id)
        return DeliveryRecord(*row)

    def queue_size(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def set_task_state(
        self,
        task_id: str,
        state: TaskState,
        *,
        updated_at: datetime,
    ) -> None:
        cursor = self._db.execute(
            "UPDATE queue SET state = ?, updated_at = ? WHERE task_id = ?",
            (state.value, updated_at.isoformat(), task_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(task_id)
        self._db.commit()

    def task_record(self, task_id: str) -> TaskRecord:
        row = self._db.execute(
            """
            SELECT task_id, state, encrypted_payload
            FROM queue
            WHERE task_id = ?
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            raise KeyError(task_id)
        return TaskRecord(row[0], TaskState(row[1]), row[2])

    def get_state(self, key: str) -> str | None:
        row = self._db.execute(
            "SELECT value FROM state WHERE key = ?",
            (key,),
        ).fetchone()
        return None if row is None else row[0]

    def set_state(self, key: str, value: str) -> None:
        self._db.execute(
            """
            INSERT INTO state(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._db.commit()

    def store_approval(
        self,
        *,
        token_hash: str,
        request_id: str,
        task_id: str,
        user_id: int,
        chat_id: int,
        action: str,
        expires_at: datetime,
    ) -> None:
        encrypted = self._cipher.encrypt(
            action.encode("utf-8"),
            aad=f"approvals:{token_hash}".encode(),
        )
        self._db.execute(
            """
            INSERT INTO approvals(
                token_hash, request_id, task_id, user_id, chat_id,
                encrypted_action, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token_hash,
                request_id,
                task_id,
                user_id,
                chat_id,
                encrypted,
                expires_at.isoformat(),
            ),
        )
        self._db.commit()

    def consume_approval(
        self,
        *,
        token_hash: str,
        user_id: int,
        chat_id: int,
        decision: str,
        now: datetime,
    ) -> tuple[str, str, str]:
        self._db.execute("BEGIN IMMEDIATE")
        row = self._db.execute(
            """
            SELECT request_id, task_id, user_id, chat_id, encrypted_action,
                   expires_at, resolved_at
            FROM approvals
            WHERE token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            self._db.rollback()
            raise ValueError("unknown")
        request_id, task_id, expected_user, expected_chat, encrypted, expires, resolved = row
        if expected_user != user_id or expected_chat != chat_id:
            self._db.rollback()
            raise ValueError("identity")
        if resolved is not None:
            self._db.rollback()
            raise ValueError("resolved")
        if now > datetime.fromisoformat(expires):
            self._db.rollback()
            raise ValueError("expired")
        self._db.execute(
            """
            UPDATE approvals
            SET resolved_at = ?, decision = ?
            WHERE token_hash = ?
            """,
            (now.isoformat(), decision, token_hash),
        )
        self._db.commit()
        action = self._cipher.decrypt(
            encrypted,
            aad=f"approvals:{token_hash}".encode(),
        ).decode("utf-8")
        return request_id, task_id, action

    def queue_delivery(
        self,
        *,
        delivery_key: str,
        text: str,
        created_at: datetime,
    ) -> str:
        existing = self._db.execute(
            "SELECT delivery_id FROM deliveries WHERE delivery_key = ?",
            (delivery_key,),
        ).fetchone()
        if existing is not None:
            return existing[0]
        delivery_id = str(uuid.uuid4())
        encrypted = self._cipher.encrypt(
            text.encode("utf-8"),
            aad=f"deliveries:{delivery_id}".encode(),
        )
        self._db.execute(
            """
            INSERT INTO deliveries(
                delivery_id, delivery_key, encrypted_payload, created_at
            ) VALUES (?, ?, ?, ?)
            """,
            (delivery_id, delivery_key, encrypted, created_at.isoformat()),
        )
        self._db.commit()
        return delivery_id

    def pending_deliveries(self) -> list[PendingDelivery]:
        rows = self._db.execute(
            """
            SELECT delivery_id, delivery_key, encrypted_payload
            FROM deliveries
            WHERE delivered_at IS NULL AND encrypted_payload IS NOT NULL
            ORDER BY created_at, delivery_id
            """
        ).fetchall()
        return [
            PendingDelivery(
                delivery_id=row[0],
                delivery_key=row[1],
                text=self._cipher.decrypt(
                    row[2],
                    aad=f"deliveries:{row[0]}".encode(),
                ).decode("utf-8"),
            )
            for row in rows
        ]

    def mark_delivered(self, delivery_id: str, *, delivered_at: datetime) -> None:
        self._db.execute(
            "UPDATE deliveries SET delivered_at = ? WHERE delivery_id = ?",
            (delivered_at.isoformat(), delivery_id),
        )
        self._db.commit()

    def save_task_mapping(
        self,
        *,
        task_id: str,
        thread_id: str,
        turn_id: str,
        created_at: datetime,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO task_runs(task_id, thread_id, turn_id, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                thread_id = excluded.thread_id,
                turn_id = excluded.turn_id,
                created_at = excluded.created_at
            """,
            (task_id, thread_id, turn_id, created_at.isoformat()),
        )
        self._db.commit()

    def task_mapping(self, task_id: str) -> TaskMapping:
        row = self._db.execute(
            """
            SELECT task_id, thread_id, turn_id
            FROM task_runs
            WHERE task_id = ?
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            raise KeyError(task_id)
        return TaskMapping(*row)

    def task_id_for_turn(self, turn_id: str) -> str:
        row = self._db.execute(
            "SELECT task_id FROM task_runs WHERE turn_id = ?",
            (turn_id,),
        ).fetchone()
        if row is None:
            raise KeyError(turn_id)
        return row[0]

    def active_task_mapping(self) -> TaskMapping | None:
        row = self._db.execute(
            """
            SELECT task_runs.task_id, task_runs.thread_id, task_runs.turn_id
            FROM task_runs
            JOIN queue USING(task_id)
            WHERE queue.state = ?
            ORDER BY queue.updated_at, queue.task_id
            LIMIT 1
            """,
            (TaskState.ACTIVE.value,),
        ).fetchone()
        return None if row is None else TaskMapping(*row)

    def store_pending_question(
        self,
        *,
        request_id: str,
        task_id: str,
        turn_id: str,
        user_id: int,
        chat_id: int,
        question_ids: tuple[str, ...],
        created_at: datetime,
    ) -> None:
        payload = json.dumps(
            {"question_ids": question_ids},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        encrypted = self._cipher.encrypt(
            payload,
            aad=f"questions:{request_id}".encode(),
        )
        self._db.execute(
            """
            INSERT INTO pending_questions(
                request_id, task_id, turn_id, user_id, chat_id,
                encrypted_payload, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                task_id,
                turn_id,
                user_id,
                chat_id,
                encrypted,
                created_at.isoformat(),
            ),
        )
        self._db.commit()

    def consume_pending_question(
        self,
        *,
        user_id: int,
        chat_id: int,
        answered_at: datetime,
    ) -> PendingQuestion | None:
        self._db.execute("BEGIN IMMEDIATE")
        row = self._db.execute(
            """
            SELECT request_id, task_id, turn_id, encrypted_payload
            FROM pending_questions
            WHERE user_id = ? AND chat_id = ? AND answered_at IS NULL
            ORDER BY created_at
            LIMIT 1
            """,
            (user_id, chat_id),
        ).fetchone()
        if row is None:
            self._db.rollback()
            return None
        request_id, task_id, turn_id, encrypted = row
        self._db.execute(
            """
            UPDATE pending_questions
            SET answered_at = ?
            WHERE request_id = ? AND answered_at IS NULL
            """,
            (answered_at.isoformat(), request_id),
        )
        self._db.commit()
        payload = json.loads(
            self._cipher.decrypt(
                encrypted,
                aad=f"questions:{request_id}".encode(),
            ).decode()
        )
        return PendingQuestion(
            request_id=request_id,
            task_id=task_id,
            turn_id=turn_id,
            question_ids=tuple(payload["question_ids"]),
        )

    def restore_pending_question(self, request_id: str) -> None:
        self._db.execute(
            "UPDATE pending_questions SET answered_at = NULL WHERE request_id = ?",
            (request_id,),
        )
        self._db.commit()
