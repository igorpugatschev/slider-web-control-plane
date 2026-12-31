"""Согласованный снимок SQLite и восстановление в новое хранилище."""

import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from slider_context_runtime import default_home, service_lock


def verify(db, *, include_blobs=False):
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise ValueError("BACKUP_INVALID: нарушена целостность SQLite")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("BACKUP_INVALID: нарушены внешние ключи")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (2, 3, 4, 5, 6, 7, 8, 9, 10, 11):
        raise ValueError("BACKUP_VERSION_UNSUPPORTED")
    if not include_blobs and version >= 3 and db.execute("SELECT 1 FROM revision_blobs LIMIT 1").fetchone():
        raise ValueError("BLOB_BUNDLE_REQUIRED: SQLite-копии недостаточно для бинарных ссылок")
    identity = db.execute("SELECT value FROM metadata WHERE key='store_id'").fetchone()
    if not identity or not identity[0]:
        raise ValueError("BACKUP_IDENTITY_MISSING")
    return identity[0]


def copy_database(source, destination, *, include_blobs=False):
    """Online backup API учитывает WAL; готовый файл публикуется без перезаписи."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if destination.exists():
        raise FileExistsError("DESTINATION_EXISTS")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".context-backup-", dir=destination.parent)
    os.close(fd)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            # BEGIN сам по себе отложенный: SELECT закрепляет исходный снимок.
            # В WAL внешние writers продолжают работу, не перезапуская каждый
            # следующий backup_step копирования уже прочитанных страниц.
            src.execute("BEGIN")
            src.execute("SELECT COUNT(*) FROM sqlite_schema").fetchone()
            with closing(sqlite3.connect(temporary)) as dst:
                src.backup(dst, pages=256)
                identity = verify(dst, include_blobs=include_blobs)
        with open(temporary, "rb") as stream:
            os.fsync(stream.fileno())
        os.link(temporary, destination)
        if os.name != "nt":
            directory = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return {"status": "READY", "store_id": identity}
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore", "backup-bundle", "restore-bundle", "clone-bundle"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--home", type=Path, default=default_home())
    args = parser.parse_args()
    if args.action.endswith("-bundle"):
        from slider_context_bundle import backup_bundle, restore_bundle
        if args.action == "clone-bundle":
            result = restore_bundle(args.home, args.file, independent_clone=True)
        else:
            operation = backup_bundle if args.action == "backup-bundle" else restore_bundle
            result = operation(args.home, args.file)
    elif args.action == "backup":
        result = copy_database(args.home / "context.sqlite3", args.file)
    else:
        with service_lock(args.home):
            result = copy_database(args.file, args.home / "context.sqlite3")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
