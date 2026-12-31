"""Независимая identity проверенной копии: история имеет явное происхождение."""

import json
import sqlite3
import uuid
from contextlib import closing

from slider_context_store import encode, now


def fork_database(database):
    """Меняем проверенную unpack_verified приватную копию до copy_database.

    Вызывающий restore_bundle проверяет входную БД и итоговую публикуемую БД;
    повторные полные integrity_check внутри этой операции не нужны.
    """
    with closing(sqlite3.connect(database)) as db:
        parent = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        identity, created = str(uuid.uuid4()), now()
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("UPDATE metadata SET value=? WHERE key='store_id'", (identity,))
            lineage = {"parent_store_id": parent, "store_id": identity, "created_at": created,
                       "event_mapping": "same_event_id_in_new_store"}
            db.execute("INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
                       ("clone:" + identity, encode(lineage)))
            # Идемпотентный повтор истории не должен выдавать identity оригинала.
            cursor = db.execute("SELECT id, response FROM operations")
            while rows := cursor.fetchmany(1000):
                updates = []
                for operation_id, body in rows:
                    response = json.loads(body)
                    if response.get("store_id") == parent:
                        response["store_id"] = identity
                        updates.append((encode(response), operation_id))
                db.executemany("UPDATE operations SET response=? WHERE id=?", updates)
            for run_id, checkpoint in db.execute(
                    "SELECT id, checkpoint FROM stage_runs WHERE status='ACTIVE'").fetchall():
                state = json.loads(checkpoint) if checkpoint else {}
                state.update(reason="STORE_CLONED_RECHECK_REQUIRED",
                             next_action="Перепроверить источники и явно начать новый этап")
                db.execute("UPDATE stage_runs SET status='INTERRUPTED', checkpoint=? WHERE id=?",
                           (encode(state), run_id))
            if version >= 4:
                db.execute("UPDATE sources SET last_successful_check=NULL, "
                           "gap='STORE_CLONED_RECHECK_REQUIRED'")
                db.execute("UPDATE fetch_attempts SET status='INTERRUPTED', finished_at=?, "
                           "gap='STORE_CLONED_RECHECK_REQUIRED' WHERE status='RUNNING'", (created,))
            event_id = str(uuid.uuid4())
            db.execute("INSERT INTO events(id, kind, session_id, created_at, detail) VALUES "
                       "(?, 'store.cloned', 'clone', ?, ?)", (event_id, created, encode(lineage)))
            db.execute("INSERT INTO outbox(event_id) VALUES (?)", (event_id,))
    return lineage
