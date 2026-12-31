"""Транзакционное ядро общего локального контекста Slider AI.

Сеть и чтение внешних источников выполняются вызывающим сервисом вне транзакций.
Полезная нагрузка дедуплицируется; происхождение каждой редакции сохраняется отдельно.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from slider_context_pilot import notify


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat()


class Conflict(ValueError):
    """Ключ операции или ожидаемая редакция конфликтует с сохранённым состоянием."""


class ExpiredEvent(LookupError):
    """Событие удалено по явной политике хранения, его ID остаётся известен."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contents (
    hash TEXT PRIMARY KEY, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, current_revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id),
    ordinal INTEGER NOT NULL, content_hash TEXT NOT NULL REFERENCES contents(hash),
    provenance TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE(item_id, ordinal)
);
CREATE INDEX IF NOT EXISTS revisions_content_hash ON revisions(content_hash);
CREATE TABLE IF NOT EXISTS scopes (
    id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS scope_items (
    scope_id TEXT NOT NULL REFERENCES scopes(id), item_id TEXT NOT NULL REFERENCES items(id),
    PRIMARY KEY(scope_id, item_id)
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, session_id TEXT NOT NULL,
    created_at TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    event_id TEXT PRIMARY KEY REFERENCES events(id), delivered_at TEXT
);
CREATE TABLE IF NOT EXISTS operations (
    id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES scopes(id),
    scope_revision INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot_items (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(id),
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    PRIMARY KEY(snapshot_id, revision_id)
);
CREATE VIRTUAL TABLE IF NOT EXISTS content_search USING fts5(hash UNINDEXED, body);
CREATE TABLE IF NOT EXISTS blobs (
    hash TEXT PRIMARY KEY, size INTEGER NOT NULL, path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revision_blobs (
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    blob_hash TEXT NOT NULL REFERENCES blobs(hash),
    PRIMARY KEY(revision_id, blob_hash)
);
"""


class Store:
    def __init__(self, home: Path, *, keep_open=False):
        from slider_context_stages import SCHEMA as STAGE_SCHEMA
        from slider_context_sources import SCHEMA as SOURCE_SCHEMA
        from slider_context_lifecycle import SCHEMA as LIFECYCLE_SCHEMA
        from slider_context_qa import SCHEMA as QA_SCHEMA
        from slider_context_relations import SCHEMA as RELATION_SCHEMA
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.home / "context.sqlite3"
        self._anchor = None
        self._managed_checkpoint = keep_open
        db = self.connect()
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11):
                raise ValueError("Неподдерживаемая версия схемы хранилища")
            if version < 11:
                db.execute("PRAGMA journal_mode=WAL")
                # DDL и версия меняются атомарно; актуальный startup ничего не пишет.
                db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + STAGE_SCHEMA + SOURCE_SCHEMA + LIFECYCLE_SCHEMA + QA_SCHEMA + RELATION_SCHEMA +
                                 "\nINSERT OR IGNORE INTO metadata VALUES ('store_id', '" + str(uuid.uuid4()) +
                                 "');\nPRAGMA user_version=11;\nCOMMIT;")
            if not db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone():
                raise ValueError("У хранилища отсутствует identity")
            self.path.chmod(0o600)
            # Сервис держит соединение без транзакции: закрытие каждого HTTP read
            # не должно становиться закрытием последнего подключения и checkpoint.
            if keep_open:
                self._anchor = db
        finally:
            if self._anchor is None:
                db.close()

    def close(self):
        if self._anchor is not None:
            self._anchor.close()
            self._anchor = None

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        if self._managed_checkpoint:
            # Только сервис с отдельным checkpoint worker; offline-клиенты
            # сохраняют штатный autocheckpoint SQLite.
            db.execute("PRAGMA wal_autocheckpoint=0")
        return db

    def pending_events(self, limit=100):
        """Ссылки для доставки; содержимое событий остаётся в этом хранилище."""
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("limit должен быть от 1 до 1000")
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            store_id = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
            rows = db.execute(
                "SELECT e.id, e.session_id FROM outbox AS o JOIN events AS e ON e.id=o.event_id "
                "WHERE o.delivered_at IS NULL ORDER BY e.created_at, e.id LIMIT ?", (limit,)
            ).fetchall()
            total = db.execute("SELECT COUNT(*) FROM outbox WHERE delivered_at IS NULL").fetchone()[0]
            return {"references": [{"store_id": store_id, "event_id": row["id"],
                                     "session_id": row["session_id"], "format_version": 1}
                                    for row in rows], "pending_count": total}

    def acknowledge_events(self, store_id, event_ids):
        """Подтверждать только после durable-записи ссылок приёмником."""
        if not isinstance(event_ids, list) or not event_ids or len(event_ids) > 1000:
            raise ValueError("Нужно от 1 до 1000 event_ids")
        if any(not isinstance(value, str) or not value for value in event_ids):
            raise ValueError("event_ids должны быть непустыми строками")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            identity = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
            if store_id != identity:
                raise Conflict("STORE_ID_MISMATCH")
            for event_id in set(event_ids):
                if not (db.execute("SELECT 1 FROM outbox WHERE event_id=?", (event_id,)).fetchone()
                        or db.execute("SELECT 1 FROM event_tombstones WHERE event_id=?", (event_id,)).fetchone()):
                    raise KeyError(event_id)
            for event_id in set(event_ids):
                db.execute("UPDATE outbox SET delivered_at=COALESCE(delivered_at, ?) WHERE event_id=?",
                           (now(), event_id))
        # ACK не создаёт новое outbox-событие: иначе очередь никогда не опустеет.
        return {"store_id": store_id, "acknowledged": sorted(set(event_ids))}

    @staticmethod
    def event(db, kind, session, detail):
        event_id = str(uuid.uuid4())
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                   (event_id, kind, session, now(), encode(detail)))
        db.execute("INSERT INTO outbox(event_id) VALUES (?)", (event_id,))
        return event_id

    def mutate(self, operation_id, session_id, action, args):
        if not isinstance(operation_id, str) or not operation_id.strip():
            raise ValueError("Нужен непустой operation_id")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("Нужен непустой session_id")
        from slider_context_stages import start_stage, checkpoint_stage, complete_stage, rebase_stage, stop_stage
        from slider_context_qa import start_qa_stage, record_qa_output
        from slider_context_sources import start_refresh, finish_refresh
        from slider_context_lifecycle import retire_scope, expire_events, collect_scope
        from slider_context_relations import link_context
        from slider_context_skills import load_skill
        handlers = {"collect_scope": collect_scope, "link_context": link_context, "expire_events": expire_events, "retire_scope": retire_scope,
                    "load_skill": lambda db, **values: load_skill(db, session_id, **values),
                    "record_qa_output": lambda db, **values: record_qa_output(self, db, **values, transport_session_id=session_id),
                    "append": self.append, "snapshot": self.snapshot, "link": self.link,
                    "import_records": self.import_records, "start_refresh": start_refresh,
                    "finish_refresh": lambda db, **values: finish_refresh(self, db, **values),
                    "start_stage": start_stage, "start_qa_stage": start_qa_stage, "checkpoint_stage": checkpoint_stage,
                    "complete_stage": complete_stage, "rebase_stage": rebase_stage, "stop_stage": stop_stage}
        if action not in handlers:
            raise ValueError("Неизвестная операция записи")
        digest = hashlib.sha256(encode([session_id, action, args]).encode()).hexdigest()
        # Повтор возвращает зафиксированную квитанцию, а не повторяет проверку
        # внешних файлов. Под транзакцией ниже проверяем ещё раз для гонки писателей.
        with closing(self.connect()) as existing:
            previous = existing.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
            if previous:
                if previous["request_hash"] != digest:
                    raise Conflict("IDEMPOTENCY_CONFLICT: operation_id уже использован с другими данными")
                return json.loads(previous["response"])
        blob_receipts = []
        if action in {"append", "finish_refresh", "record_qa_output"} and "blob_hashes" in args:
            from slider_context_blobs import verified_blob
            hashes = args["blob_hashes"]
            if not isinstance(hashes, list) or len(hashes) > 100:
                raise ValueError("Нужен список не более 100 blob_hashes")
            # Чтение больших файлов выполняется до короткой SQL-транзакции.
            blob_receipts = [verified_blob(self.home, value) for value in hashes]
        db = self.connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
            if previous:
                if previous["request_hash"] != digest:
                    raise Conflict("IDEMPOTENCY_CONFLICT: operation_id уже использован с другими данными")
                return json.loads(previous["response"])
            result = handlers[action](db, **args)
            for blob in blob_receipts:
                db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?, ?)",
                           (blob["sha256"], blob["size"], blob["path"]))
                db.execute("INSERT OR IGNORE INTO revision_blobs VALUES (?, ?)",
                           (result["revision_id"], blob["sha256"]))
            result["event_id"] = self.event(db, f"context.{action}.committed", session_id, result)
            result["store_id"] = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
            db.execute("INSERT INTO operations VALUES (?, ?, ?)", (operation_id, digest, encode(result)))
            db.commit()
            notify(self.home, action, store=self, args=args, result=result)
            return result
        finally:
            db.close()

    def append(self, db, item_id, content, provenance, scopes, expected_revision=None, blob_hashes=None):
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError("Нужен непустой item_id")
        if not isinstance(provenance, dict) or not provenance:
            raise ValueError("Нужно непустое provenance")
        if not isinstance(scopes, list) or not scopes or any(not isinstance(s, str) or not s.strip() for s in scopes):
            raise ValueError("Нужен непустой список scopes")
        from slider_context_lifecycle import require_active_scope, require_live_item
        require_live_item(db, item_id)
        for scope in set(scopes):
            require_active_scope(db, scope)
        db.execute("INSERT OR IGNORE INTO items(id) VALUES (?)", (item_id,))
        current = db.execute("SELECT current_revision FROM items WHERE id=?", (item_id,)).fetchone()[0]
        if expected_revision is not None and expected_revision != current:
            raise Conflict("REVISION_CONFLICT: перечитайте текущую редакцию элемента")
        body = encode(content)
        digest = hashlib.sha256(body.encode()).hexdigest()
        inserted = db.execute("INSERT OR IGNORE INTO contents VALUES (?, ?)", (digest, body)).rowcount
        if inserted:
            db.execute("INSERT INTO content_search(hash, body) VALUES (?, ?)", (digest, body))
        revision = current + 1
        maximum = db.execute("SELECT COALESCE(MAX(id), 0) FROM revisions").fetchone()[0]
        high_water = db.execute("SELECT value FROM metadata WHERE key='revision_high_water'").fetchone()
        revision_id = max(maximum, int(high_water[0]) if high_water else 0) + 1
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('revision_high_water', ?)", (str(revision_id),))
        db.execute("INSERT INTO revisions(id, item_id, ordinal, content_hash, provenance, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                   (revision_id, item_id, revision, digest, encode(provenance), now()))
        db.execute("UPDATE items SET current_revision=? WHERE id=?", (revision, item_id))
        for scope in set(scopes):
            db.execute("INSERT OR IGNORE INTO scopes(id) VALUES (?)", (scope,))
            db.execute("INSERT OR IGNORE INTO scope_items VALUES (?, ?)", (scope, item_id))
        # Новая редакция влияет также на ранее привязанные задачи и функционал.
        db.execute("UPDATE scopes SET revision=revision+1 WHERE id IN (SELECT scope_id FROM scope_items WHERE item_id=?)", (item_id,))
        return {"item_id": item_id, "revision": revision, "revision_id": revision_id, "content_hash": digest}

    def plan_scope_collection(self, scope_id):
        from slider_context_lifecycle import scope_collection_plan
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            return scope_collection_plan(db, scope_id)[1]

    def import_records(self, db, scope_id, records):
        """Атомарный перенос: существующие редакции не подменяются импортом."""
        if not isinstance(scope_id, str) or not scope_id.strip():
            raise ValueError("Нужен scope_id")
        if not isinstance(records, list) or not records or len(records) > 100:
            raise ValueError("Нужно от 1 до 100 записей")
        imported = []
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("provenance"), dict) or not record["provenance"]:
                raise ValueError("Для каждой записи нужно происхождение")
            item_id = record["item_id"]
            digest = hashlib.sha256(encode(record["content"]).encode()).hexdigest()
            current = db.execute("""SELECT r.* FROM items AS i JOIN revisions AS r
                ON r.item_id=i.id AND r.ordinal=i.current_revision WHERE i.id=?""",
                                 (item_id,)).fetchone()
            if current is not None:
                if current["content_hash"] != digest:
                    raise Conflict("IMPORT_VERSION_CONFLICT: нужна явная сверка редакций источника")
                self.link(db, item_id, [scope_id], current["ordinal"])
                imported.append({"item_id": item_id, "revision_id": current["id"],
                                 "provenance": record["provenance"]})
            else:
                result = self.append(db, item_id, record["content"], record["provenance"], [scope_id], 0)
                imported.append({"item_id": item_id, "revision_id": result["revision_id"],
                                 "provenance": record["provenance"]})
        revision = db.execute("SELECT revision FROM scopes WHERE id=?", (scope_id,)).fetchone()[0]
        result = self.snapshot(db, scope_id, revision)
        result["records"] = imported
        return result

    def link(self, db, item_id, scopes, expected_revision):
        if not isinstance(scopes, list) or not scopes or any(not isinstance(s, str) or not s.strip() for s in scopes):
            raise ValueError("Нужен непустой список scopes")
        from slider_context_lifecycle import require_active_scope
        for scope in set(scopes):
            require_active_scope(db, scope)
        item = db.execute("SELECT current_revision FROM items WHERE id=?", (item_id,)).fetchone()
        if item is None or type(expected_revision) is not int or item[0] != expected_revision:
            raise Conflict("REVISION_CONFLICT: перечитайте привязываемый элемент")
        linked = []
        for scope in sorted(set(scopes)):
            db.execute("INSERT OR IGNORE INTO scopes(id) VALUES (?)", (scope,))
            if db.execute("INSERT OR IGNORE INTO scope_items VALUES (?, ?)", (scope, item_id)).rowcount:
                db.execute("UPDATE scopes SET revision=revision+1 WHERE id=?", (scope,))
                linked.append(scope)
        return {"item_id": item_id, "revision": item[0], "linked_scopes": linked}

    def snapshot(self, db, scope_id, expected_revision):
        from slider_context_lifecycle import require_active_scope
        require_active_scope(db, scope_id)
        scope = db.execute("SELECT revision FROM scopes WHERE id=?", (scope_id,)).fetchone()
        if scope is None or scope[0] != expected_revision:
            raise Conflict("REVISION_CONFLICT: перечитайте контекст области")
        snapshot_id = str(uuid.uuid4())
        db.execute("INSERT INTO snapshots VALUES (?, ?, ?, ?)", (snapshot_id, scope_id, expected_revision, now()))
        db.execute("""INSERT INTO snapshot_items
            SELECT ?, r.id FROM scope_items AS s
            JOIN items AS i ON i.id=s.item_id
            JOIN revisions AS r ON r.item_id=i.id AND r.ordinal=i.current_revision
             WHERE s.scope_id=?""", (snapshot_id, scope_id))
        from slider_context_relations import pin_relations
        pin_relations(db, snapshot_id)
        return {"snapshot_id": snapshot_id, "scope_id": scope_id, "scope_revision": expected_revision}

    def get_relations(self, **args):
        from slider_context_relations import get_relations
        with closing(self.connect()) as db:
            return get_relations(db, **args)

    def read(self, item_id, revision=None):
        db = self.connect()
        try:
            row = db.execute("""SELECT r.*, c.body FROM revisions AS r
                JOIN contents AS c ON c.hash=r.content_hash
                WHERE r.item_id=? AND (? IS NULL OR r.ordinal=?)
                ORDER BY r.ordinal DESC LIMIT 1""", (item_id, revision, revision)).fetchone()
            if row is None:
                raise KeyError("Элемент или редакция не найдены")
            result = dict(row)
            fields = {"content": result.pop("body"), "provenance": result.pop("provenance")}
            result["paged_fields"] = {}
            for field, body in fields.items():
                if len(body.encode("utf-8")) > 16384:
                    result["paged_fields"][field] = {"characters": len(body), "encoding": "json"}
                else:
                    result[field] = json.loads(body)
            result["blobs"] = [dict(blob) for blob in db.execute(
                "SELECT b.* FROM revision_blobs AS r JOIN blobs AS b ON b.hash=r.blob_hash WHERE r.revision_id=? ORDER BY b.hash",
                (row["id"],))]
            return result
        finally:
            db.close()

    def read_part(self, item_id, revision, field="content", offset=0, limit=4096):
        """Часть JSON конкретной редакции; курсор измеряется символами Unicode."""
        if (type(revision) is not int or revision < 1 or field not in {"content", "provenance"}
                or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 4096):
            raise ValueError("Недопустимая редакция или пагинация")
        with closing(self.connect()) as db:
            row = db.execute("""SELECT r.id, r.ordinal, r.provenance, c.body FROM revisions AS r
                JOIN contents AS c ON c.hash=r.content_hash WHERE r.item_id=? AND r.ordinal=?""",
                (item_id, revision)).fetchone()
            if row is None:
                raise KeyError("Элемент или редакция не найдены")
            body = row["body" if field == "content" else "provenance"]
            if offset > len(body):
                raise ValueError("Курсор за пределами поля")
            end = min(offset + limit, len(body))
            return {"id": row["id"], "item_id": item_id, "ordinal": row["ordinal"],
                    "field": field, "encoding": "json", "offset": offset,
                    "text": body[offset:end], "next_offset": end if end < len(body) else None}

    def list_context(self, scope_id=None, snapshot_id=None, after=0, limit=50):
        """Страница ссылок на редакции; snapshot никогда не подменяется текущим состоянием."""
        if (scope_id is None) == (snapshot_id is None):
            raise ValueError("Укажите ровно scope_id или snapshot_id")
        if type(limit) is not int or not 1 <= limit <= 100 or type(after) is not int or after < 0:
            raise ValueError("Недопустимая пагинация")
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            if snapshot_id is not None:
                state = db.execute("SELECT * FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
                if state is None:
                    raise KeyError(snapshot_id)
                rows = db.execute("""SELECT r.id, r.item_id, r.ordinal, r.content_hash
                    FROM snapshot_items AS s JOIN revisions AS r ON r.id=s.revision_id
                    WHERE s.snapshot_id=? AND r.id>? ORDER BY r.id LIMIT ?""",
                    (snapshot_id, after, limit + 1)).fetchall()
            else:
                state = db.execute("SELECT id AS scope_id, revision AS scope_revision FROM scopes WHERE id=?",
                                   (scope_id,)).fetchone()
                if state is None:
                    raise KeyError(scope_id)
                rows = db.execute("""SELECT r.id, r.item_id, r.ordinal, r.content_hash
                    FROM scope_items AS s JOIN items AS i ON i.id=s.item_id
                    JOIN revisions AS r ON r.item_id=i.id AND r.ordinal=i.current_revision
                    WHERE s.scope_id=? AND r.id>? ORDER BY r.id LIMIT ?""",
                    (scope_id, after, limit + 1)).fetchall()
            return {"state": dict(state), "items": [dict(row) for row in rows[:limit]],
                    "next_after": rows[limit - 1]["id"] if len(rows) > limit else None}

    def search(self, query, scope_id, after=0, limit=20):
        """FTS-поиск текущих редакций только в явно указанной области."""
        if not isinstance(query, str) or not query.strip() or len(query) > 1000:
            raise ValueError("Нужен поисковый текст длиной до 1000 символов")
        if type(limit) is not int or not 1 <= limit <= 100 or type(after) is not int or after < 0:
            raise ValueError("Недопустимая пагинация")
        # Пользовательский текст — фраза, а не исполняемое выражение FTS.
        phrase = '"' + query.replace('"', '""') + '"'
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT r.id, r.item_id, r.ordinal, r.content_hash,
                snippet(content_search, 1, '', '', '…', 24) AS snippet
                FROM content_search JOIN revisions AS r ON r.content_hash=content_search.hash
                JOIN items AS i ON i.id=r.item_id AND i.current_revision=r.ordinal
                JOIN scope_items AS s ON s.item_id=i.id
                WHERE content_search MATCH ? AND s.scope_id=? AND r.id>?
                ORDER BY r.id LIMIT ?""", (phrase, scope_id, after, limit + 1)).fetchall()
            return {"items": [dict(row) for row in rows[:limit]],
                    "next_after": rows[limit - 1]["id"] if len(rows) > limit else None}

    def get_event(self, store_id, event_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            identity = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
            if store_id != identity:
                raise KeyError("UNKNOWN_STORE")
            row = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            if row is None:
                if db.execute("SELECT 1 FROM event_tombstones WHERE event_id=?", (event_id,)).fetchone():
                    raise ExpiredEvent(event_id)
                raise KeyError("UNKNOWN_EVENT")
            result = dict(row)
            result["detail"] = json.loads(result["detail"])
            return result

    def record_read(self, action, result, session_id=None):
        """Фиксирует выданные ссылки без копирования текста и поискового запроса."""
        if session_id is not None and (not isinstance(session_id, str) or not session_id.strip()):
            raise ValueError("Недопустимый session_id")
        if action in {"read", "read_part"}:
            revisions = [result["id"]]
        elif action == "diff_snapshots":
            if result["entity"] == "items":
                revisions = sorted({side["revision_id"] for row in result["items"]
                                    for side in (row["before"], row["after"]) if side})
            else:
                revisions = sorted({row[key] for row in result["items"]
                                    for key in ("source_revision_id", "target_revision_id")})
        elif action == "get_relations":
            revisions = sorted({row[key] for row in result["items"]
                                for key in ("source_revision_id", "target_revision_id")})
        else:
            revisions = [item["id"] for item in result.get("items", [])]
        detail = {"action": action, "revision_ids": revisions,
                  "attribution": "DECLARED" if session_id else "UNKNOWN"}
        if action == "get_relations":
            detail["relation_observation_ids"] = [row["observation_id"] for row in result["items"]]
        if action == "diff_snapshots":
            detail["snapshot_ids"] = [result["before"]["id"], result["after"]["id"]]
            if result["entity"] == "relations":
                detail["relation_observation_ids"] = [row["observation_id"] for row in result["items"]]
        with closing(self.connect()) as db, db:
            event_id = self.event(db, "context.read", session_id or "unattributed", detail)
            identity = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
        return {"store_id": identity, "event_id": event_id}

    def diff_snapshots(self, **arguments):
        from slider_context_snapshots import diff_snapshots
        with closing(self.connect()) as db:
            return diff_snapshots(db, **arguments)

    def get_source(self, source_id):
        from slider_context_sources import get_source
        with closing(self.connect()) as db:
            return get_source(db, source_id)

    def list_stages(self, scope_id, after="", limit=20):
        if not isinstance(scope_id, str) or not scope_id or not isinstance(after, str):
            raise ValueError("scope_id и after должны быть строками")
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit должен быть целым числом от 1 до 100")
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            scope = db.execute("SELECT revision FROM scopes WHERE id=?", (scope_id,)).fetchone()
            if scope is None:
                raise KeyError(scope_id)
            rows = db.execute("""SELECT r.id, r.phase, r.status, r.snapshot_id, r.created_at,
                                        s.scope_revision, q.contract_version
                                 FROM stage_runs AS r JOIN snapshots AS s ON s.id=r.snapshot_id
                                 LEFT JOIN qa_stage_runs AS q ON q.run_id=r.id
                                 WHERE s.scope_id=? AND r.id>? ORDER BY r.id LIMIT ?""",
                              (scope_id, after, limit + 1)).fetchall()
            return {"scope_id": scope_id, "scope_revision": scope[0],
                    "items": [dict(row) for row in rows[:limit]],
                    "next_after": rows[limit - 1]["id"] if len(rows) > limit else None}

    def get_stage(self, run_id):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM stage_runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(run_id)
            result = dict(row)
            result["obligations"] = json.loads(result["obligations"])
            result["checkpoint"] = json.loads(result["checkpoint"]) if result["checkpoint"] else None
            contract = db.execute("SELECT collection_revision_id, contract_version FROM qa_stage_runs WHERE run_id=?",
                                  (run_id,)).fetchone()
            result["qa_contract"] = dict(contract) if contract else None
            result["required_sources"] = [value[0] for value in db.execute(
                "SELECT source_id FROM stage_sources WHERE run_id=? ORDER BY source_id", (run_id,))]
            result["evidence"] = [dict(value) for value in db.execute(
                "SELECT obligation, revision_id FROM stage_evidence WHERE run_id=? ORDER BY obligation, revision_id",
                (run_id,))]
            return result
