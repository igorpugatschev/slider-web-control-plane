"""Переносимый пакет SQLite и файлов, достижимых из её согласованного снимка."""

import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from slider_context_backup import copy_database, verify
from slider_context_blobs import digest_file, put_blob, verified_blob
from slider_context_runtime import service_lock


def references(database):
    with closing(sqlite3.connect(database)) as db:
        identity = verify(db, include_blobs=True)
    return identity, blob_references(database)


def blob_references(database):
    with closing(sqlite3.connect(database)) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        rows = [] if version == 2 else db.execute(
            "SELECT DISTINCT b.hash, b.size FROM blobs AS b "
            "JOIN revision_blobs AS r ON r.blob_hash=b.hash ORDER BY b.hash").fetchall()
    return [{"sha256": digest, "size": size} for digest, size in rows]


def backup_bundle(home, destination):
    home, destination = Path(home), Path(destination).resolve()
    if destination.exists():
        raise FileExistsError("DESTINATION_EXISTS")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".context-bundle-", dir=destination.parent) as temporary:
        root = Path(temporary)
        database = root / "context.sqlite3"
        identity = copy_database(home / "context.sqlite3", database, include_blobs=True)["store_id"]
        # Копия приватная и неизменяемая; copy_database уже проверил SQLite и FK.
        blobs = blob_references(database)
        manifest = {"schema_version": 1, "store_id": identity,
                    "database": list(digest_file(database)), "blobs": blobs}
        archive = root / "bundle.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
            output.write(database, "context.sqlite3")
            for blob in blobs:
                receipt = verified_blob(home, blob["sha256"])
                if receipt["size"] != blob["size"]:
                    raise ValueError("BLOB_SIZE_MISMATCH")
                output.write(home / receipt["path"], "blobs/" + blob["sha256"])
            output.writestr("manifest.json", json.dumps(manifest))
        # Проверяем именно записанные байты, а не только исходники перед копированием.
        with tempfile.TemporaryDirectory(dir=root) as checked:
            unpacked = unpack_payload(archive, Path(checked))
            # Совпадение SHA-256 связывает байты архива с проверенной выше БД.
            if unpacked != manifest:
                raise ValueError("BUNDLE_REFERENCES_MISMATCH")
        archive.chmod(0o600)
        with archive.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(archive, destination)
        sync_directory(destination.parent)
    return {"status": "READY", "store_id": identity, "blob_count": len(blobs)}


def sync_directory(path):
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def unpack_payload(archive, root):
    """Извлекаем только вычисленные имена: пути из ZIP никогда не используются."""
    with zipfile.ZipFile(archive) as source:
        with source.open("manifest.json") as stream:
            manifest = json.loads(stream.read(1024 * 1024 + 1))
        if manifest.get("schema_version") != 1:
            raise ValueError("BUNDLE_VERSION_UNSUPPORTED")
        database = root / "context.sqlite3"
        with source.open("context.sqlite3") as stream, database.open("xb") as output:
            shutil.copyfileobj(stream, output, 1024 * 1024)
        if list(digest_file(database)) != manifest["database"]:
            raise ValueError("BUNDLE_DATABASE_MISMATCH")
        blobs = manifest["blobs"]
        expected = {"manifest.json", "context.sqlite3"} | {"blobs/" + b["sha256"] for b in blobs}
        names = source.namelist()
        if len(names) != len(expected) or set(names) != expected:
            raise ValueError("BUNDLE_MEMBERS_MISMATCH")
        for blob in blobs:
            digest = blob["sha256"]
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("BUNDLE_HASH_INVALID")
            target = root / digest
            with source.open("blobs/" + digest) as stream, target.open("xb") as output:
                shutil.copyfileobj(stream, output, 1024 * 1024)
            if digest_file(target) != (digest, blob["size"]):
                raise ValueError("BUNDLE_BLOB_MISMATCH")
    return manifest


def unpack_verified(archive, root):
    manifest = unpack_payload(archive, root)
    identity, blobs = references(root / "context.sqlite3")
    if identity != manifest["store_id"] or blobs != manifest["blobs"]:
        raise ValueError("BUNDLE_REFERENCES_MISMATCH")
    return identity, blobs


def restore_bundle(home, archive, *, independent_clone=False):
    home = Path(home)
    with service_lock(home):
        if (home / "context.sqlite3").exists():
            raise FileExistsError("DESTINATION_EXISTS")
        with tempfile.TemporaryDirectory(prefix=".context-restore-", dir=home) as temporary:
            root = Path(temporary)
            identity, blobs = unpack_verified(archive, root)
            for blob in blobs:
                put_blob(home, root / blob["sha256"])
            lineage = None
            if independent_clone:
                from slider_context_clone import fork_database
                lineage = fork_database(root / "context.sqlite3")
                identity = lineage["store_id"]
            # База становится доступной только после проверки и публикации всех файлов.
            copy_database(root / "context.sqlite3", home / "context.sqlite3", include_blobs=True)
    result = {"status": "READY", "store_id": identity, "blob_count": len(blobs)}
    if lineage:
        result["lineage"] = lineage
    return result
