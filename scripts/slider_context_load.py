#!/usr/bin/env python3
"""Изолированная нагрузка общего контекста: prepare, затем run при работающем сервисе."""

import argparse
import hashlib
import json
import math
import multiprocessing
import os
import platform
import sqlite3
import subprocess
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from slider_context_client import Client
from slider_context_store import Store, encode
from slider_context_runtime import service_lock
from slider_context_blobs import put_blob


def prepare(home, count, text_bytes, blob_bytes):
    if home.exists():
        raise ValueError("Нужен новый изолированный каталог нагрузки")
    if count < 1 or text_bytes < count * 128 or blob_bytes < 0:
        raise ValueError("Недостаточный размер корпуса")
    with service_lock(home):
        store = Store(home)
        blobs = []
        remaining = blob_bytes
        temporary = home / "load-blob.pending"
        try:
            while remaining:
                size = min(remaining, 64 * 1024 ** 2)
                with temporary.open("wb") as stream:
                    chunk = (f"fixture-{len(blobs)}:".encode() + b"b" * 1048576)[:1048576]
                    for offset in range(0, size, len(chunk)):
                        stream.write(chunk[:min(len(chunk), size - offset)])
                blobs.append(put_blob(home, temporary))
                remaining -= size
        finally:
            temporary.unlink(missing_ok=True)
        digest = hashlib.sha256()
        for index in range(count):
            # Уникальный текст предотвращает искусственное уменьшение корпуса дедупликацией.
            prefix = f"loadneedle{index:08d} "
            size = text_bytes // count + (index < text_bytes % count)
            text = prefix + "x" * (size - len(prefix))
            digest.update(text.encode())
            store.mutate(f"seed:{index}", "load-seed", "append", {
                "item_id": f"load:{index}", "content": {"text": text},
                "provenance": {"kind": "LOAD_FIXTURE"}, "scopes": ["load:corpus"],
                "blob_hashes": [blob["sha256"] for blob in blobs] if index == 0 else [],
            })
        manifest = {"count": count, "text_bytes": text_bytes,
                    "text_sha256": digest.hexdigest(), "blobs": blobs,
                    "blob_bytes": blob_bytes, "fixture": "slider-context-load-v1"}
        (home / "load-corpus.json").write_text(encode(manifest))
        return manifest


def worker(home, count, seconds, number, run_id):
    client = Client(home)
    durations = {name: [] for name in ("read", "search", "append")}
    errors = []
    acknowledgements = []
    maximum_response = 0
    started = time.monotonic()
    index = 0
    while time.monotonic() - started < seconds:
        action = ("read", "search", "read", "search", "append")[index % 5]
        selected = (index * 97 + number) % count
        if action == "read":
            args = {"item_id": f"load:{selected}"}
        elif action == "search":
            args = {"scope_id": "load:corpus", "query": f"loadneedle{selected:08d}", "limit": 1}
        else:
            prefix = f"{run_id}:{number}:{index}:"
            args = {"item_id": f"load-run:{run_id}:{number}:{index}",
                    "content": {"text": prefix + "y" * (16 * 1024 - len(prefix))},
                    "provenance": {"kind": "LOAD_FIXTURE", "worker": number},
                    "scopes": [f"load-run:{run_id}"]}
        request = {"action": action, "args": args, "session_id": f"load-worker:{number}",
                   "operation_id": f"load:{run_id}:{number}:{index}"}
        before = time.monotonic()
        try:
            response = client.send(request)
            maximum_response = max(maximum_response, len(encode(response).encode()))
            if action == "append":
                acknowledgements.append((request["operation_id"], response["result"]["event_id"]))
            elif action == "read" and response["result"]["item_id"] != args["item_id"]:
                raise ValueError("Неверный элемент в ответе")
            elif action == "search" and not response["result"]["items"]:
                raise ValueError("Не найден известный элемент")
        except Exception as error:
            errors.append({"action": action, "type": type(error).__name__,
                           "http_status": getattr(error, "code", None)})
        durations[action].append((time.monotonic() - before) * 1000)
        index += 1
    return {"durations": durations, "errors": errors, "acks": acknowledgements,
            "max_response_bytes": maximum_response}


def percentile(values, fraction):
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)] if values else None


def run(home, seconds, processes):
    corpus = json.loads((home / "load-corpus.json").read_text())
    run_id = str(uuid.uuid4())
    repository = Path(__file__).resolve().parents[1]
    source_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    source_dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=repository, text=True).strip())
    load_before = os.getloadavg() if hasattr(os, "getloadavg") else None
    started = time.monotonic()
    with ProcessPoolExecutor(processes, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(worker, home, corpus["count"], seconds, number, run_id)
                   for number in range(processes)]
        results = [future.result() for future in futures]
    elapsed = time.monotonic() - started
    samples = {action: [value for result in results for value in result["durations"][action]]
               for action in ("read", "search", "append")}
    lost = 0
    with sqlite3.connect((home / "context.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as db:
        for result in results:
            for operation, event in result["acks"]:
                row = db.execute("SELECT response FROM operations WHERE id = ?", (operation,)).fetchone()
                if not row or json.loads(row[0])["event_id"] != event:
                    lost += 1
    all_samples = [value for values in samples.values() for value in values]
    errors = [error for result in results for error in result["errors"]]
    p95 = {action: percentile(values, .95) for action, values in samples.items()}
    p99 = percentile(all_samples, .99)
    rate = (len(all_samples) - len(errors)) / elapsed
    maximum = max(result["max_response_bytes"] for result in results)
    thresholds = not errors and lost == 0 and maximum <= 65536 and rate >= 20 and p99 is not None and p99 <= 2000
    thresholds = thresholds and all(p95[action] is not None and p95[action] <= bound
                                    for action, bound in {"read": 200, "search": 500, "append": 500}.items())
    return {"status": "THRESHOLDS_MET" if thresholds else "THRESHOLDS_FAILED",
            "acceptance_a4": "NOT_COMPLETE", "run_id": run_id, "corpus": corpus,
            "platform": platform.platform(), "python": platform.python_version(),
            "source_sha": source_sha, "source_dirty": source_dirty, "load_before": load_before,
            "seconds": seconds, "processes": processes, "elapsed_seconds": elapsed,
            "counts": {action: len(values) for action, values in samples.items()},
            "p95_ms": p95, "p99_ms": p99, "successful_ops_per_second": rate,
            "lost_acknowledgements": lost, "errors": errors, "max_response_bytes": maximum}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run"))
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--text-bytes", type=int, default=1024 ** 3)
    parser.add_argument("--blob-bytes", type=int, default=2 * 1024 ** 3)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--processes", type=int, default=8)
    args = parser.parse_args()
    if args.seconds < 1 or not 1 <= args.processes <= 32:
        parser.error("seconds >= 1, processes от 1 до 32")
    result = prepare(args.home, args.count, args.text_bytes, args.blob_bytes) if args.command == "prepare" else run(args.home, args.seconds, args.processes)
    print(encode(result))


if __name__ == "__main__":
    main()
