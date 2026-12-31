#!/usr/bin/env python3
"""Сохранить текстовый файл точного Git commit через общий сервис контекста."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

from slider_context_capture import SourceCapture
from slider_context_runtime import default_home
from slider_context_store import encode


MAX_FILE_BYTES = 512 * 1024


def read_git_file(repository, sha, path):
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("Нужен полный SHA commit: 40 строчных hex-символов")
    parts = PurePosixPath(path).parts
    if (not parts or path != str(PurePosixPath(path)) or path.startswith("/")
            or any(part in {"..", ".git"} or "\\" in part or ":" in part for part in parts)):
        raise ValueError("Нужен относительный Git path без переходов и служебных каталогов")
    if any(part.startswith(".env") or part.lower().endswith((".pem", ".key")) for part in parts):
        raise ValueError("Файлы секретов не являются допустимым контекстом")
    environment = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    def git(*arguments):
        return subprocess.run(["git", "--no-replace-objects", "-C", str(repository), *arguments],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment, timeout=30).stdout
    if git("cat-file", "-t", sha).strip() != b"commit":
        raise ValueError("SHA должен указывать на commit")
    entry = git("ls-tree", "-z", sha, "--", ":(literal)" + path)
    header, separator, actual_path = entry.partition(b"\t")
    if not separator or actual_path != path.encode() + b"\0":
        raise ValueError("Точный файл отсутствует в commit")
    mode, kind, object_id = header.split()
    if kind != b"blob" or mode not in {b"100644", b"100755"}:
        raise ValueError("Symlink, submodule и дерево не являются текстовым файлом")
    if int(git("cat-file", "-s", object_id.decode()).strip()) > MAX_FILE_BYTES:
        raise ValueError("GIT_FILE_TOO_LARGE: требуется отдельная передача большого файла")
    raw = git("cat-file", "blob", object_id.decode())
    if b"\0" in raw:
        raise ValueError("Бинарный файл требует blob-канала")
    return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()


def capture_git(repository, repository_id, sha, path, role, scopes, session_id, home):
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}", repository_id)
            or any(part in {"", ".", ".."} for part in repository_id.split("/"))):
        raise ValueError("Нужен стабильный repository_id, не URL с учётными данными")
    if role not in {"code", "tests", "qa-docs"}:
        raise ValueError("Неизвестная роль исходника")
    # Невалидный локальный вход не создаёт попытку внешнего чтения.
    text, digest = read_git_file(repository, sha, path)
    content = {"text": text}
    provenance = {"channel": "git-object", "repository_id": repository_id,
                  "sha": sha, "path": path, "sha256": digest, "role": role,
                  "acceptance": "NOT_ASSERTED"}
    if len(encode([content, provenance]).encode()) > 900_000:
        raise ValueError("GIT_PAYLOAD_TOO_LARGE: текст нельзя передать одним запросом")
    capture = SourceCapture(home, f"git:{repository_id}:{path}", scopes, session_id)
    return capture.success(content, provenance)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--repository-id", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--path", required=True)
    parser.add_argument("--role", choices=("code", "tests", "qa-docs"), required=True)
    parser.add_argument("--scope", action="append", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--home", type=Path, default=default_home())
    args = parser.parse_args()
    try:
        receipt = capture_git(args.repository, args.repository_id, args.sha, args.path,
                              args.role, args.scope, args.session_id, args.home)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # stderr Git может содержать локальные пути; содержимое исходника не печатаем.
        print(encode({"status": "GIT_CAPTURE_FAILED", "error_type": type(error).__name__}))
        return 2
    print(json.dumps({"context_receipt": receipt}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
