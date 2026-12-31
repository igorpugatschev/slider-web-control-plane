#!/usr/bin/env python3
"""Проверка outage/spool и полного backup на изолированном нагрузочном корпусе."""

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

from slider_context_client import Client
from slider_context_store import encode


def start_service(home):
    started = time.monotonic()
    process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("slider_context_service.py")),
                                "--home", str(home)], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    lines = Queue()
    threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
    try:
        receipt = json.loads(lines.get(timeout=10))
        if receipt.get("status") != "READY":
            raise ValueError("SERVICE_NOT_READY")
    except Exception:
        process.kill()
        process.communicate(timeout=10)
        raise
    return process, time.monotonic() - started


def stop_service(process):
    process.kill()
    process.communicate(timeout=10)


def request(run_id, number, prefix="recovery"):
    return {"action": "append", "operation_id": f"{prefix}:{run_id}:{number}",
            "session_id": "recovery-probe", "args": {
                "item_id": f"{prefix}:{run_id}:{number}", "content": {"text": "Проверка восстановления"},
                "provenance": {"kind": "LOAD_FIXTURE"}, "scopes": [f"{prefix}:{run_id}"]}}


def source_state():
    repository = Path(__file__).resolve().parents[1]
    return {"sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip(),
            "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=repository, text=True).strip())}


def transfer(action, home, archive, timeout):
    started = time.monotonic()
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).with_name("slider_context_backup.py")),
            action, str(archive), "--home", str(home)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"status": "TIMEOUT", "seconds": time.monotonic() - started}
    if result.returncode:
        return {"status": "FAILED", "seconds": time.monotonic() - started,
                "exit_code": result.returncode}
    receipt = json.loads(result.stdout)
    if receipt.get("status") != "READY" or not receipt.get("store_id"):
        raise ValueError("TRANSFER_RECEIPT_INVALID")
    return {"status": "READY", "seconds": time.monotonic() - started, "receipt": receipt}


def run(home, count, outage_seconds, transfer_timeout_seconds=300):
    initial_source = source_state()
    corpus = json.loads((home / "load-corpus.json").read_text())
    if corpus.get("fixture") != "slider-context-load-v1":
        raise ValueError("Нужен изолированный нагрузочный корпус")
    if list((home / "spool").glob("*.json")):
        raise ValueError("Перед проверкой очередь должна быть пустой")
    run_id = str(uuid.uuid4())
    client = Client(home)
    process, first_ready = start_service(home)
    try:
        stop_service(process)
        process = None
        outage_started = time.monotonic()
        def offline(number):
            try:
                client.send(request(run_id, number))
            except OSError:
                return
            raise ValueError("Отключённый сервис подтвердил запись")
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(offline, range(count)))
        pending = len(list((home / "spool").glob("*.json")))
        if pending != count:
            raise ValueError("SPOOL_COUNT_MISMATCH")
        threading.Event().wait(max(0, outage_seconds - (time.monotonic() - outage_started)))
        outage_elapsed = time.monotonic() - outage_started
        process, ready_seconds = start_service(home)
        started = time.monotonic()
        recovery_item_ids = [request(run_id, number)["args"]["item_id"] for number in range(count)]
        delivered = client.drain(item_ids=recovery_item_ids)["delivered"]
        drain_seconds = time.monotonic() - started
        with sqlite3.connect((home / "context.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as db:
            lost = 0
            for number in range(count):
                payload = request(run_id, number)
                row = db.execute("SELECT response FROM operations WHERE id=?", (payload["operation_id"],)).fetchone()
                receipt = json.loads(row[0]) if row else None
                committed = receipt and db.execute(
                    "SELECT COUNT(*) FROM events AS e JOIN outbox AS o ON o.event_id=e.id "
                    "JOIN revisions AS r ON r.id=? WHERE e.id=? AND r.item_id=?",
                    (receipt["revision_id"], receipt["event_id"], payload["args"]["item_id"])).fetchone()[0]
                lost += not committed
        spool_remaining = len(list((home / "spool").glob("*.json")))

        # Записи выполняются параллельно online backup, но не во время restore:
        # восстановленная identity не должна расходиться с работающим оригиналом.
        ended, wrote = threading.Event(), threading.Event()
        write_errors, write_count = [], []
        def writer():
            number = 0
            while not ended.is_set():
                try:
                    client.send(request(run_id, number, "backup-write"))
                    write_count.append(number)
                    wrote.set()
                except Exception as error:
                    write_errors.append(type(error).__name__)
                    wrote.set()
                    return
                number += 1
                ended.wait(.05)
        worker = threading.Thread(target=writer)
        worker.start()
        with tempfile.TemporaryDirectory(prefix="recovery-backup-", dir=home.parent) as temporary:
            try:
                if not wrote.wait(10) or write_errors:
                    raise ValueError("BACKUP_WRITER_FAILED")
                archive = Path(temporary) / "context.zip"
                backup_result = transfer("backup-bundle", home, archive, transfer_timeout_seconds)
            finally:
                ended.set()
                worker.join(timeout=15)
            if worker.is_alive():
                raise ValueError("BACKUP_WRITER_STUCK")
            stop_service(process)
            process = None
            destination = Path(temporary) / "restored"
            restore_result = (transfer("restore-bundle", destination, archive, transfer_timeout_seconds)
                              if backup_result["status"] == "READY" else {"status": "NOT_RUN", "seconds": None})
            restored_count = 0
            if restore_result["status"] == "READY":
                with sqlite3.connect(destination / "context.sqlite3") as db:
                    restored_count = sum(db.execute("SELECT COUNT(*) FROM operations WHERE id=?",
                                         (request(run_id, n)["operation_id"],)).fetchone()[0] for n in range(count))
        full_corpus = (corpus["count"] >= 100000 and corpus["text_bytes"] >= 1024 ** 3
                       and corpus["blob_bytes"] >= 2 * 1024 ** 3)
        a5 = (count == 1000 and outage_seconds >= 60 and outage_elapsed >= 60
              and ready_seconds <= 10 and drain_seconds <= 60 and delivered == count
              and not lost and not spool_remaining)
        backup, restored = backup_result.get("receipt", {}), restore_result.get("receipt", {})
        backup_ok = (backup_result["status"] == restore_result["status"] == "READY"
                     and backup_result["seconds"] <= 300 and restore_result["seconds"] <= 300 and not write_errors
                      and len(write_count) >= 2 and backup["store_id"] == restored["store_id"]
                      and restored_count == count)
        final_source = source_state()
        frozen = initial_source == final_source and not initial_source["dirty"]
        return {"source_sha": initial_source["sha"], "source_sha_end": final_source["sha"],
                "source_dirty": initial_source["dirty"] or final_source["dirty"],
                "source_unchanged": initial_source == final_source,
                "run_id": run_id, "full_corpus": full_corpus,
                "a5": "PASS" if frozen and full_corpus and a5 else "NOT_CONFIRMED",
                "a10_backup_restore": "PASS" if frozen and full_corpus and backup_ok else "NOT_CONFIRMED",
                "a10_independent_clone": "NOT_CHECKED", "first_ready_seconds": first_ready,
                "ready_seconds": ready_seconds, "outage_seconds": outage_elapsed,
                "pending_before": pending, "delivered": delivered, "pending_after": spool_remaining,
                "drain_seconds": drain_seconds, "lost_receipts": lost,
                "backup_status": backup_result["status"], "restore_status": restore_result["status"],
                "transfer_timeout_seconds": transfer_timeout_seconds,
                "backup_seconds": backup_result["seconds"], "restore_seconds": restore_result["seconds"],
                "concurrent_writes": len(write_count), "write_errors": write_errors,
                "restored_receipts": restored_count, "blob_count": backup.get("blob_count")}
    finally:
        if process is not None:
            stop_service(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--outage-seconds", type=int, default=60)
    parser.add_argument("--transfer-timeout-seconds", type=float, default=300)
    args = parser.parse_args()
    if not 1 <= args.count <= 1000 or not 0 <= args.outage_seconds <= 600:
        parser.error("count от 1 до 1000, outage-seconds от 0 до 600")
    if not 0 < args.transfer_timeout_seconds <= 300:
        parser.error("transfer-timeout-seconds должен быть больше нуля и не больше 300")
    result = run(args.home, args.count, args.outage_seconds, args.transfer_timeout_seconds)
    print(encode(result))
    return 0 if result["backup_status"] == result["restore_status"] == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
