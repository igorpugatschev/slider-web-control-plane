#!/usr/bin/env python3
"""Сохранить подготовленный результат этапа и проверенные автором evidence-файлы."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

from slider_context_blobs import put_blob
from slider_context_client import Client
from slider_context_qa import validate_output_payload
from slider_context_runtime import default_home
from slider_context_store import encode


def output_item_id(run_id, operation_id):
    return "qa-output:" + hashlib.sha256(encode([run_id, operation_id]).encode()).hexdigest()


def capture_output(home, run_id, obligation, operation_id, session_id, payload, artifacts, evidence_root):
    if not all(isinstance(value, str) and value.strip() for value in (run_id, obligation, operation_id, session_id)):
        raise ValueError("Нужны run_id, obligation, operation_id и session_id")
    validate_output_payload(payload)
    if "artifacts" in payload or not isinstance(artifacts, list) or len(artifacts) > 100:
        raise ValueError("Файлы передаются отдельным списком artifacts")
    if len(encode([payload, artifacts]).encode()) > 850_000:
        raise ValueError("QA_OUTPUT_TOO_LARGE")
    files = []
    for entry in artifacts:
        if (not isinstance(entry, dict) or set(entry) != {"path", "kind", "sanitization"}
                or entry["sanitization"] != "DECLARED"
                or not isinstance(entry["kind"], str) or not entry["kind"].strip()
                or not isinstance(entry["path"], str)):
            raise ValueError("Нужны path, kind и sanitization: DECLARED")
        relative = PurePosixPath(entry["path"])
        if (not relative.parts or relative.is_absolute() or ".." in relative.parts
                or any(part.startswith(".env") or "\\" in part or ":" in part
                       or part.lower().endswith((".key", ".pem")) for part in relative.parts)):
            raise ValueError("Недопустимый путь evidence")
        root = Path(evidence_root).resolve()
        path = (root / entry["path"]).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("Evidence должен находиться внутри указанного корня")
        files.append((path, entry["kind"]))
    # Сначала проверяем все пути; бинарные файлы не публикуются при ошибке входа.
    pinned = [dict(sha256=put_blob(Path(home), path)["sha256"], kind=kind,
                   sanitization="DECLARED") for path, kind in files]
    content = dict(payload, artifacts=pinned)
    item_id = output_item_id(run_id, operation_id)
    request = {"action": "record_qa_output", "session_id": session_id, "operation_id": operation_id,
               "args": {"run_id": run_id, "obligation": obligation, "item_id": item_id,
                        "payload": content, "blob_hashes": sorted({entry["sha256"] for entry in pinned})}}
    if len(encode(request).encode()) > 900_000:
        raise ValueError("QA_OUTPUT_TOO_LARGE")
    return Client(home).send(request)["result"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--obligation", required=True)
    parser.add_argument("--operation-id", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--evidence-root", type=Path, required=True)
    args = parser.parse_args()
    import sys
    try:
        document = json.load(sys.stdin)
        if not isinstance(document, dict) or set(document) != {"payload", "artifacts"}:
            raise ValueError("Нужен объект payload и список artifacts")
        receipt = capture_output(args.home, args.run_id, args.obligation, args.operation_id,
                                 args.session_id, document["payload"], document["artifacts"], args.evidence_root)
    except (OSError, ValueError, TypeError) as error:
        print(encode({"status": "OUTPUT_CAPTURE_FAILED", "error_type": type(error).__name__}))
        return 2
    print(encode({"context_receipt": receipt}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
