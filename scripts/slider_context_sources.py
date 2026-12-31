"""Попытки чтения источников без сетевых операций внутри транзакции."""

import hashlib
import uuid
from datetime import datetime, timezone

from slider_context_store import Conflict, encode, now


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    latest_attempt_id TEXT,
    last_successful_check TEXT,
    content_fetched_at TEXT,
    gap TEXT
);
CREATE TABLE IF NOT EXISTS fetch_attempts (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    based_on_revision INTEGER NOT NULL,
    revision_id INTEGER REFERENCES revisions(id),
    gap TEXT
);
"""


def start_refresh(db, source_id):
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("Нужен канонический source_id")
    from slider_context_lifecycle import require_live_item
    require_live_item(db, source_id)
    db.execute("INSERT OR IGNORE INTO sources(id) VALUES (?)", (source_id,))
    item = db.execute("SELECT current_revision FROM items WHERE id=?", (source_id,)).fetchone()
    revision = item[0] if item else 0
    attempt_id = str(uuid.uuid4())
    db.execute("INSERT INTO fetch_attempts(id, source_id, started_at, status, based_on_revision) "
               "VALUES (?, ?, ?, 'RUNNING', ?)", (attempt_id, source_id, now(), revision))
    db.execute("UPDATE sources SET latest_attempt_id=? WHERE id=?", (attempt_id, source_id))
    return {"attempt_id": attempt_id, "source_id": source_id, "based_on_revision": revision}


def finish_refresh(store, db, attempt_id, status, content=None, provenance=None, scopes=None, gap=None, blob_hashes=None):
    if status not in ("SUCCESS", "NOT_MODIFIED", "FAILED"):
        raise ValueError("Нужен SUCCESS, NOT_MODIFIED или FAILED")
    if blob_hashes is not None and status != "SUCCESS":
        raise ValueError("blob_hashes допустимы только при SUCCESS")
    attempt = db.execute("SELECT * FROM fetch_attempts WHERE id=?", (attempt_id,)).fetchone()
    if not attempt:
        raise KeyError(attempt_id)
    source = db.execute("SELECT * FROM sources WHERE id=?", (attempt["source_id"],)).fetchone()
    if attempt["status"] != "RUNNING" or source["latest_attempt_id"] != attempt_id:
        raise Conflict("STALE_REFRESH")
    current = db.execute("SELECT r.* FROM items AS i JOIN revisions AS r "
                         "ON r.item_id=i.id AND r.ordinal=i.current_revision WHERE i.id=?",
                         (source["id"],)).fetchone()
    if (current["ordinal"] if current else 0) != attempt["based_on_revision"]:
        raise Conflict("SOURCE_REVISION_CONFLICT")
    if status == "FAILED":
        if not isinstance(gap, str) or not gap.strip() or len(gap) > 1000:
            raise ValueError("Для FAILED нужен ограниченный код или описание gap")
    elif gap is not None:
        raise ValueError("Успешная проверка не должна содержать gap")
    revision_id = current["id"] if current else None
    changed = False
    checked_at = now()
    if status == "SUCCESS":
        if not isinstance(provenance, dict) or not provenance or not isinstance(scopes, list) or not scopes:
            raise ValueError("SUCCESS требует provenance и scopes")
        digest = hashlib.sha256(encode(content).encode()).hexdigest()
        changed = not current or current["content_hash"] != digest
        if changed:
            result = store.append(db, source["id"], content, provenance, scopes,
                                  expected_revision=attempt["based_on_revision"])
            revision_id = result["revision_id"]
        else:
            existing_blobs = {row[0] for row in db.execute(
                "SELECT blob_hash FROM revision_blobs WHERE revision_id=?", (revision_id,))}
            if existing_blobs != set(blob_hashes or []):
                raise Conflict("IMMUTABLE_BLOB_REFERENCES")
            store.link(db, source["id"], scopes, current["ordinal"])
        db.execute("UPDATE sources SET content_fetched_at=? WHERE id=?", (checked_at, source["id"]))
    elif status == "NOT_MODIFIED" and not current:
        raise ValueError("NOT_MODIFIED требует ранее сохранённую редакцию")
    db.execute("UPDATE fetch_attempts SET finished_at=?, status=?, revision_id=?, gap=? WHERE id=?",
               (checked_at, status, revision_id, gap, attempt_id))
    db.execute("UPDATE sources SET gap=? WHERE id=?", (gap, source["id"]))
    if status != "FAILED":
        db.execute("UPDATE sources SET last_successful_check=? WHERE id=?", (checked_at, source["id"]))
    return {"attempt_id": attempt_id, "source_id": source["id"], "status": status,
            "revision_id": revision_id, "changed": changed, "gap": gap,
            "provenance": provenance if status == "SUCCESS" else None}


def get_source(db, source_id, *, begin_transaction=True):
    if begin_transaction:
        db.execute("BEGIN")
    source = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not source:
        raise KeyError(source_id)
    result = dict(source)
    attempt = db.execute("SELECT * FROM fetch_attempts WHERE id=?", (source["latest_attempt_id"],)).fetchone()
    result["last_attempt"] = dict(attempt) if attempt else None
    checked = source["last_successful_check"]
    freshness = "UNKNOWN"
    if checked:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(checked)).total_seconds()
        freshness = "FRESH" if 0 <= age <= 900 else "STALE"
    if source["gap"] or (attempt and attempt["status"] == "RUNNING"):
        freshness = "UNKNOWN"
    result["freshness"] = freshness
    result["ttl_seconds"] = 900
    return result
