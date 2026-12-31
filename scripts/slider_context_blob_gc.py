#!/usr/bin/env python3
"""План и offline-очистка только зарегистрированных бесхозных бинарных файлов."""

import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from slider_context_blobs import verified_blob
from slider_context_runtime import default_home, maintenance_lock, service_lock
from slider_context_store import Conflict, Store, encode


def queued_hashes(home):
    hashes = set()

    def visit(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "blob_hashes":
                    if not isinstance(child, list) or any(not isinstance(h, str) for h in child):
                        raise ValueError("INVALID_SPOOL_BLOB_REFERENCES")
                    hashes.update(child)
                else:
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    for path in sorted((home / "spool").glob("*.json")):
        try:
            visit(json.loads(path.read_text()))
        except FileNotFoundError:
            # Клиент мог удалить уже подтверждённую запись, но не опубликовать новую.
            continue
    return hashes


def plan(db, home, before):
    cutoff = datetime.fromisoformat(before)
    if cutoff.tzinfo is None or cutoff > datetime.now(timezone.utc) - timedelta(days=1):
        raise ValueError("CUTOFF_REQUIRES_24_HOUR_GRACE")
    pending = queued_hashes(home)
    rows = db.execute("""SELECT hash, size, path FROM blobs
        WHERE NOT EXISTS(SELECT 1 FROM revision_blobs WHERE blob_hash=blobs.hash)
        ORDER BY hash LIMIT 1001""").fetchall()
    if len(rows) > 1000:
        raise ValueError("BLOB_GC_BATCH_TOO_LARGE")
    selected, retained = [], 0
    for digest, size, relative in rows:
        canonical = Path("blobs") / "sha256" / digest[:2] / digest
        if relative != str(canonical):
            raise ValueError("BLOB_PATH_MISMATCH")
        path = home / canonical
        if digest in pending:
            retained += 1
            continue
        if path.is_symlink() or path.parent.is_symlink() or (home / "blobs").is_symlink() or (home / "blobs/sha256").is_symlink():
            raise ValueError("BLOB_SYMLINK_REJECTED")
        try:
            info = path.stat()
        except FileNotFoundError:
            # Прерванная очистка могла убрать только бесхозный файл до COMMIT.
            selected.append({"hash": digest, "size": size, "path": relative, "missing": True})
            continue
        if info.st_mtime >= cutoff.timestamp():
            retained += 1
            continue
        receipt = verified_blob(home, digest)
        if receipt["size"] != size:
            raise ValueError("BLOB_SIZE_MISMATCH")
        selected.append({"hash": digest, "size": size, "path": relative,
                         "mtime_ns": info.st_mtime_ns, "inode": info.st_ino, "missing": False})
    identity = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()[0]
    internal = {"store_id": identity, "before": before, "files": selected}
    summary = {"store_id": identity, "before": before, "collectable_files": len(selected),
               "collectable_bytes": sum(r["size"] for r in selected if not r["missing"]),
               "retained_orphans": retained,
               "plan_hash": hashlib.sha256(encode(internal).encode()).hexdigest()}
    return selected, summary


def run(home, before, *, expected_plan_hash=None, operation_id=None, session_id=None):
    home = home.resolve()
    database = home / "context.sqlite3"
    if not database.is_file():
        raise ValueError("CONTEXT_DATABASE_MISSING")
    with service_lock(home), maintenance_lock(home), closing(sqlite3.connect(
            database.as_uri() + "?mode=rw", uri=True, timeout=5)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE" if expected_plan_hash else "BEGIN")
        request_hash = hashlib.sha256(encode({"action": "collect_blobs", "before": before,
            "expected_plan_hash": expected_plan_hash, "session_id": session_id}).encode()).hexdigest()
        if expected_plan_hash:
            if not all(isinstance(v, str) and v.strip() for v in (operation_id, session_id)):
                raise ValueError("OPERATION_AND_SESSION_REQUIRED")
            previous = db.execute("SELECT request_hash, response FROM operations WHERE id=?", (operation_id,)).fetchone()
            if previous:
                if previous[0] != request_hash:
                    raise Conflict("IDEMPOTENCY_CONFLICT")
                return json.loads(previous[1])
        files, summary = plan(db, home, before)
        if expected_plan_hash is None:
            return {"status": "PLAN", **summary}
        if summary["plan_hash"] != expected_plan_hash:
            raise Conflict("BLOB_GC_PLAN_CHANGED")
        directories = set()
        for entry in files:
            path = home / entry["path"]
            if not entry["missing"]:
                path.unlink()
                directories.add(path.parent)
            db.execute("DELETE FROM blobs WHERE hash=?", (entry["hash"],))
        if os.name != "nt":
            for directory in directories:
                fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        result = {"status": "COLLECTED", **summary}
        result["event_id"] = Store.event(db, "context.collect_blobs.committed", session_id, result)
        db.execute("INSERT INTO operations VALUES (?, ?, ?)", (operation_id, request_hash, encode(result)))
        db.commit()
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--before", required=True, help="ISO timestamp с часовым поясом, не новее 24 часов")
    parser.add_argument("--apply", metavar="PLAN_HASH")
    parser.add_argument("--operation-id")
    parser.add_argument("--session-id")
    args = parser.parse_args()
    try:
        result = run(args.home, args.before, expected_plan_hash=args.apply,
                     operation_id=args.operation_id, session_id=args.session_id)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(encode({"status": "BLOCKED", "error_type": type(error).__name__}))
        return 2
    print(encode(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
