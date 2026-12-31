#!/usr/bin/env python3
"""Изолированный прогон outage/delivery/monitor основной телеметрии."""

import argparse
import sqlite3
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from slider_context_client import Client
from slider_context_recovery import request, start_service, stop_service
from slider_context_store import encode, now
from slider_context_telemetry import deliver, drain, resolve_references


def run(home, count, outage_seconds):
    home = home.resolve()
    if home.exists():
        raise ValueError("Нужен новый изолированный каталог")
    root = Path(__file__).resolve().parents[1]
    source_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    source_dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=root))
    run_id = str(uuid.uuid4())
    process, ready = start_service(home)
    client = Client(home)
    database = home / "receiver" / "events.sqlite3"
    try:
        started = time.monotonic()
        with ThreadPoolExecutor(8) as pool:
            receipts = list(pool.map(lambda number: client.send(request(run_id, number, "telemetry"))["result"],
                                     range(count)))
        try:
            deliver(home, database)
        except sqlite3.OperationalError:
            pass
        else:
            raise ValueError("Отсутствующий приёмник не должен подтверждать доставку")
        pending = client.send({"action": "pending_events", "args": {"limit": 1}})["result"]["pending_count"]
        if pending != count:
            raise ValueError("OUTAGE_QUEUE_MISMATCH")
        threading.Event().wait(max(0, outage_seconds - (time.monotonic() - started)))
        elapsed_outage = time.monotonic() - started
        subprocess.run(["node", "-e", "require('./scripts/lib/agent-telemetry.cjs').setup(process.argv[1])",
                        str(database.parent)], cwd=root, check=True, capture_output=True)
        started = time.monotonic()
        drained = drain(home, database, limit=100, max_pages=100)
        drain_seconds = time.monotonic() - started
        store_id = receipts[0]["store_id"]
        resolved, cursor = {}, 0
        while True:
            page = resolve_references(home, database, 100, cursor, store_id)
            resolved.update({entry["event_id"]: entry["status"] for entry in page["references"]})
            cursor = page["next_after"]
            if cursor is None:
                break
        all_resolved = resolved == {receipt["event_id"]: "RESOLVED" for receipt in receipts}
        # Повтор доставки после утраты ACK не должен дублировать строки приёмника.
        with sqlite3.connect(home / "context.sqlite3") as db:
            db.execute("UPDATE outbox SET delivered_at=NULL")
        replay = drain(home, database, 100, 100)
        with sqlite3.connect(database) as db:
            received = db.execute("SELECT COUNT(*) FROM slider_context_references").fetchone()[0]
            columns = [row[1] for row in db.execute("PRAGMA table_info(slider_context_references)")]
            event_copies = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            db.execute("INSERT INTO slider_context_references VALUES (?, ?, ?, ?, ?)",
                       (store_id, "unknown-probe", "telemetry-probe", 1, now()))
        expired = receipts[0]["event_id"]
        client.send({"action": "expire_events", "operation_id": f"expire:{run_id}",
                     "session_id": "telemetry-probe", "args": {
                         "event_ids": [expired], "before": now(), "reason": "Проверка срока хранения"}})
        statuses = {}
        cursor = 0
        while True:
            page = resolve_references(home, database, 100, cursor, store_id)
            statuses.update({entry["event_id"]: entry["status"] for entry in page["references"]})
            cursor = page["next_after"]
            if cursor is None:
                break
        distinctions = statuses.get(expired) == "EXPIRED" and statuses.get("unknown-probe") == "UNKNOWN"
        stop_service(process)
        process = None
        unavailable = resolve_references(home, database, 1, store_id=store_id)["references"][0]["status"]
        source_unchanged = (source_sha == subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip() and not source_dirty and
            not subprocess.check_output(["git", "status", "--porcelain"], cwd=root))
        expected_columns = ["store_id", "event_id", "session_id", "format_version", "registered_at"]
        passed = (count == 1000 and outage_seconds == 60 and elapsed_outage >= 60 and
                  ready <= 10 and drain_seconds <= 60 and drained["pending_after"] == 0 and
                  replay["pending_after"] == 0 and received == count and columns == expected_columns and
                  event_copies == 0 and all_resolved and distinctions and unavailable == "UNAVAILABLE" and
                  source_unchanged)
        return {"source_sha": source_sha, "source_dirty": source_dirty,
                "source_unchanged": source_unchanged,
                "a6_isolated_receiver": "PASS" if passed else "NOT_CONFIRMED",
                "count": count, "outage_seconds": elapsed_outage, "ready_seconds": ready,
                "drain_seconds": drain_seconds, "drain": drained, "replay": replay,
                "received": received, "event_body_copies": event_copies,
                "all_resolved": all_resolved, "expiry_unknown_distinguished": distinctions,
                "service_unavailable": unavailable, "active_receiver_changed": False}
    finally:
        if process is not None:
            stop_service(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--outage-seconds", type=float, default=60)
    args = parser.parse_args()
    if not 1 <= args.count <= 1000 or not 0 <= args.outage_seconds <= 600:
        parser.error("Недопустимый объём или длительность")
    print(encode(run(args.home, args.count, args.outage_seconds)))


if __name__ == "__main__":
    main()
