#!/usr/bin/env python3
"""Доставить одну страницу ссылок в существующую БД основной телеметрии."""

import argparse
import json
import sqlite3
import threading
import urllib.error
from contextlib import closing
from pathlib import Path

from slider_context_client import Client
from slider_context_runtime import default_home
from slider_context_store import encode, now


def deliver(home, database, limit=100):
    client = Client(home)
    page = client.send({"action": "pending_events", "args": {"limit": limit}})["result"]
    references = page["references"]
    # Штатный setup публикует config.json только после закрытия созданной БД.
    # Один user_version=1 появляется раньше и ещё не разрешает стороннюю запись.
    try:
        config = json.loads(database.with_name("config.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise sqlite3.OperationalError("TELEMETRY_INITIALIZING") from None
    if not isinstance(config, dict) or config.get("schema_version") != 1 or not isinstance(config.get("skills"), list):
        raise ValueError("TELEMETRY_CONFIG_UNSUPPORTED")
    # mode=rw не создаёт вместо основной телеметрии незаметную вторую БД.
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=rw", uri=True,
                               timeout=5)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("TELEMETRY_SCHEMA_UNSUPPORTED")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
            raise ValueError("TELEMETRY_EVENTS_MISSING")
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS slider_context_references (
                store_id TEXT NOT NULL, event_id TEXT NOT NULL,
                session_id TEXT NOT NULL, format_version INTEGER NOT NULL,
                registered_at TEXT NOT NULL, PRIMARY KEY (store_id, event_id))""")
            for reference in references:
                values = (reference["store_id"], reference["event_id"],
                          reference["session_id"], reference["format_version"])
                existing = db.execute("""SELECT session_id, format_version
                    FROM slider_context_references WHERE store_id=? AND event_id=?""",
                    values[:2]).fetchone()
                if existing is not None and existing != values[2:]:
                    raise ValueError("TELEMETRY_REFERENCE_CONFLICT")
                db.execute("INSERT OR IGNORE INTO slider_context_references VALUES (?, ?, ?, ?, ?)",
                           (*values, now()))
    # Только после COMMIT приёмника. Потеря этого ACK оставляет безопасный повтор.
    stores = sorted({reference["store_id"] for reference in references})
    for store_id in stores:
        client.send({"action": "acknowledge_events", "args": {
            "store_id": store_id,
            "event_ids": [r["event_id"] for r in references if r["store_id"] == store_id]}})
    return {"delivered": len(references), "pending_before": page["pending_count"]}


def drain(home, database, limit=100, max_pages=100):
    """Ограниченный прогон: новые события не удерживают процесс бесконечно."""
    if type(max_pages) is not int or not 1 <= max_pages <= 10000:
        raise ValueError("INVALID_PAGE_BUDGET")
    delivered = 0
    for page in range(max_pages):
        result = deliver(home, database, limit)
        delivered += result["delivered"]
        remaining = Client(home).send({"action": "pending_events", "args": {"limit": 1}})["result"]["pending_count"]
        if remaining == 0:
            break
    return {"status": "DRAINED" if remaining == 0 else "BACKLOG",
            "delivered": delivered, "pages": page + 1, "pending_after": remaining}


class DeliveryWorker:
    """Один ограниченный потребитель outbox; состояние не содержит payload событий."""

    def __init__(self, home, database, interval=1):
        self.home, self.database, self.interval = home, database, interval
        self.stopped = threading.Event()
        self.state = {"status": "STARTING", "checked_at": None,
                      "delivered_total": 0, "pending_after": None, "error_type": None}
        self.thread = threading.Thread(target=self.run, name="context-telemetry", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.thread.join(timeout=15)

    def run(self):
        total = 0
        while not self.stopped.is_set():
            try:
                result = drain(self.home, self.database, limit=100, max_pages=10)
                total += result["delivered"]
                self.state = {"status": result["status"], "checked_at": now(),
                              "delivered_total": total, "pending_after": result["pending_after"],
                              "error_type": None}
            except (OSError, ValueError, sqlite3.Error) as error:
                self.state = {"status": "DEGRADED", "checked_at": now(),
                              "delivered_total": total, "pending_after": None,
                              "error_type": type(error).__name__}
            self.stopped.wait(self.interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--telemetry-db", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=100)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--resolve", action="store_true", help="Прочитать ссылки и разрешить их через сервис")
    modes.add_argument("--drain", action="store_true", help="Доставить очередь в пределах бюджета страниц")
    parser.add_argument("--max-pages", type=int, default=100, help="Бюджет страниц для --drain")
    parser.add_argument("--after", type=int, default=0, help="Курсор следующей страницы ссылок")
    parser.add_argument("--store-id", help="Фильтр хранилища для --resolve")
    args = parser.parse_args()
    if args.after and not args.resolve:
        parser.error("--after требует --resolve")
    if args.store_id is not None and not args.resolve:
        parser.error("--store-id требует --resolve")
    if args.resolve:
        result = resolve_references(args.home, args.telemetry_db, args.limit, args.after, args.store_id)
    elif args.drain:
        result = drain(args.home, args.telemetry_db, args.limit, args.max_pages)
    else:
        result = deliver(args.home, args.telemetry_db, args.limit)
    print(encode(result))


def resolve_references(home, database, limit=100, after=0, store_id=None):
    """Статус ссылки не подменяет недоступность сервиса успешным чтением."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("INVALID_LIMIT")
    if type(after) is not int or after < 0:
        raise ValueError("INVALID_CURSOR")
    if store_id is not None and (not isinstance(store_id, str) or not store_id.strip()):
        raise ValueError("INVALID_STORE_ID")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""SELECT rowid, store_id, event_id FROM slider_context_references
            WHERE rowid > ? AND (? IS NULL OR store_id = ?) ORDER BY rowid LIMIT ?""",
                          (after, store_id, store_id, limit + 1)).fetchall()
    client = Client(home)
    results = []
    for _, store_id, event_id in rows[:limit]:
        entry = {"store_id": store_id, "event_id": event_id}
        try:
            entry["event"] = client.send({"action": "get_event", "args": {
                "store_id": store_id, "event_id": event_id}})["result"]
            entry["status"] = "RESOLVED"
        except urllib.error.HTTPError as error:
            entry["status"] = {410: "EXPIRED", 404: "UNKNOWN", 403: "AUTH_BLOCKED"}.get(error.code, "UNAVAILABLE")
        except (OSError, ValueError):
            entry["status"] = "UNAVAILABLE"
        results.append(entry)
    return {"references": results,
            "next_after": rows[limit - 1][0] if len(rows) > limit else None}


if __name__ == "__main__":
    main()
