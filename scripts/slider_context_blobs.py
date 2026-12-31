#!/usr/bin/env python3
"""Потоковое хранение бинарных артефактов по SHA-256 без изменения исходника."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from slider_context_runtime import default_home, maintenance_lock


def digest_file(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def verified_blob(home, digest):
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("INVALID_BLOB_HASH")
    path = Path(home) / "blobs" / "sha256" / digest[:2] / digest
    actual, size = digest_file(path)
    if actual != digest:
        raise ValueError("BLOB_HASH_MISMATCH")
    return {"sha256": digest, "size": size, "path": str(path.relative_to(home))}


def put_blob(home, source):
    home = Path(home)
    staging = home / "blobs" / "staging"
    staging.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=staging)
    temporary = Path(name)
    try:
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, "wb") as target, Path(source).open("rb") as origin:
            for block in iter(lambda: origin.read(1024 * 1024), b""):
                target.write(block)
                digest.update(block)
                size += len(block)
            target.flush()
            os.fsync(target.fileno())
        value = digest.hexdigest()
        directory = home / "blobs" / "sha256" / value[:2]
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination = directory / value
        with maintenance_lock(home):
            try:
                os.link(temporary, destination)
            except FileExistsError:
                # Повреждённый существующий файл не перезаписывается молча.
                verified_blob(home, value)
            # Повторный put продлевает grace period ещё не опубликованной ссылки.
            os.utime(destination, None)
            if os.name != "nt":
                directory_fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        return {"sha256": value, "size": size, "path": str(destination.relative_to(home))}
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("put", "verify"))
    parser.add_argument("value", help="Исходный файл для put или SHA-256 для verify")
    parser.add_argument("--home", type=Path, default=default_home())
    args = parser.parse_args()
    operation = put_blob if args.action == "put" else verified_blob
    print(json.dumps(operation(args.home, args.value), ensure_ascii=False))


if __name__ == "__main__":
    main()
