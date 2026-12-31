#!/usr/bin/env python3
"""Общий loopback-сервис контекста; запуск: --home PATH --port PORT.

Локальный ключ доступа читается клиентами из HOME/access-token. Тело запроса
не выводится в access log. Сервис обслуживает независимые подключения потоками.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import signal
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from slider_context_store import Conflict, ExpiredEvent, Store, encode
from slider_context_runtime import default_home, service_lock


MAX_REQUEST = 1024 * 1024


class CheckpointWorker:
    """PASSIVE не ждёт освобождения readers; FULL commit остаётся в HTTP writer."""

    def __init__(self, store):
        self.store = store
        self.stopped = threading.Event()
        self.state = {"status": "STARTING", "completed_passes": 0}
        self.thread = threading.Thread(target=self.run, name="context-checkpoint", daemon=True)

    def run(self):
        try:
            with closing(self.store.connect()) as db:
                while not self.stopped.is_set():
                    completed = self.state["completed_passes"] + 1
                    try:
                        busy, logged, checkpointed = db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
                        self.state = {"status": "READY" if not busy else "BUSY",
                                      "log_frames": logged, "checkpointed_frames": checkpointed,
                                      "completed_passes": completed}
                    except sqlite3.Error:
                        self.state = {"status": "DEGRADED", "error": "CHECKPOINT_FAILED",
                                      "completed_passes": completed}
                    self.stopped.wait(0.25)
        except sqlite3.Error:
            self.state = {"status": "DEGRADED", "error": "CHECKPOINT_CONNECTION_FAILED",
                          "completed_passes": self.state["completed_passes"]}

    def stop(self):
        self.stopped.set()
        self.thread.join()


class ContextServer(ThreadingHTTPServer):
    # Стандартная очередь из пяти подключений меньше согласованных восьми клиентов.
    request_queue_size = 64

    def __init__(self, *args, store, **kwargs):
        self.slots = threading.BoundedSemaphore(32)
        self.store = store
        self.checkpointer = None
        super().__init__(*args, **kwargs)
        self.checkpointer = CheckpointWorker(store)
        self.checkpointer.thread.start()

    def get_request(self):
        connection, address = super().get_request()
        # Ограничиваем также ожидание заголовков, до вызова do_POST.
        connection.settimeout(10)
        return connection, address

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            body = b'{"error":"SERVER_BUSY","retry":"same operation_id"}'
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                                b"Content-Type: application/json\r\nRetry-After: 1\r\n"
                                b"Connection: close\r\nContent-Length: " + str(len(body)).encode()
                                + b"\r\n\r\n" + body)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def server_close(self):
        try:
            super().server_close()
        finally:
            if self.checkpointer is not None:
                self.checkpointer.stop()
            self.store.close()


def access_token(home):
    path = home / "access-token"
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        token = path.read_text().strip()
        if not token:
            raise ValueError("Пустой ключ доступа")
        return token
    with os.fdopen(fd, "w") as stream:
        token = secrets.token_hex(32)
        stream.write(token)
        stream.flush()
        os.fsync(stream.fileno())
    return token


def make_server(home, port=0):
    store = Store(Path(home), keep_open=True)
    try:
        token = access_token(store.home)
    except Exception:
        store.close()
        raise

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body):
            data = encode(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/v1/context":
                self.reply(404, {"error": "NOT_FOUND"})
                return
            if self.headers.get("Origin") or not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {token}"):
                self.reply(403, {"error": "ACCESS_DENIED"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_REQUEST:
                    self.reply(413, {"error": "INVALID_REQUEST_SIZE"})
                    return
                self.connection.settimeout(10)
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise ValueError("Ожидается JSON object")
                action = payload["action"]
                args = payload.get("args", {})
                if not isinstance(args, dict):
                    raise ValueError("args должен быть объектом")
                readers = {"read": store.read, "read_part": store.read_part, "list_context": store.list_context,
                           "search": store.search, "get_event": store.get_event,
                             "get_stage": store.get_stage, "list_stages": store.list_stages,
                            "get_storage_health": lambda: dict(self.server.checkpointer.state),
                            "pending_events": store.pending_events,
                              "get_source": store.get_source, "get_relations": store.get_relations,
                                "diff_snapshots": store.diff_snapshots,
                                 "plan_scope_collection": store.plan_scope_collection,
                                 "get_delivery_health": lambda: dict(self.server.delivery.state)
                                 if self.server.delivery else {"status": "DISABLED"}}
                if action in readers:
                    result = readers[action](**args)
                    if action in {"read", "read_part", "list_context", "search", "get_relations", "diff_snapshots"}:
                        result["read_receipt"] = store.record_read(action, result, payload.get("session_id"))
                elif action == "acknowledge_events":
                    result = store.acknowledge_events(**args)
                else:
                    result = store.mutate(payload["operation_id"], payload["session_id"], action, args)
                self.reply(200, {"result": result})
            except Conflict as error:
                self.reply(409, {"error": str(error)})
            except ExpiredEvent:
                self.reply(410, {"error": "EVENT_EXPIRED"})
            except KeyError:
                self.reply(404, {"error": "MISSING_FIELD_OR_ITEM"})
            except FileNotFoundError:
                self.reply(400, {"error": "BLOB_MISSING"})
            except (ValueError, TypeError):
                self.reply(400, {"error": "INVALID_REQUEST"})
            except sqlite3.Error:
                self.reply(503, {"error": "STORAGE_UNAVAILABLE", "retry": "Повторите тот же operation_id"})

    try:
        server = ContextServer(("127.0.0.1", port), Handler, store=store)
    except Exception:
        store.close()
        raise
    server.delivery = None
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--telemetry-db", type=Path, help="Существующая БД основной телеметрии")
    parser.add_argument("--telemetry-interval", type=float, default=1, help="Пауза между проходами outbox, секунды")
    args = parser.parse_args()
    if not 0.1 <= args.telemetry_interval <= 60:
        parser.error("--telemetry-interval должен быть от 0.1 до 60 секунд")
    with service_lock(args.home):
        server = make_server(args.home, args.port)
        receipt = encode({"status": "READY", "port": server.server_port, "pid": os.getpid()})
        temporary = args.home / "service.json.pending"
        temporary.write_text(receipt)
        temporary.chmod(0o600)
        temporary.replace(args.home / "service.json")
        if args.telemetry_db is not None:
            from slider_context_telemetry import DeliveryWorker
            server.delivery = DeliveryWorker(args.home, args.telemetry_db, args.telemetry_interval)
            server.delivery.start()
        print(receipt, flush=True)
        stopping = threading.Event()

        def request_shutdown(_signum, _frame):
            if stopping.is_set():
                return
            stopping.set()
            threading.Thread(target=server.shutdown, name="context-shutdown", daemon=True).start()

        previous_handlers = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.signal(signum, request_shutdown)
        try:
            server.serve_forever()
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
            if server.delivery:
                server.delivery.stop()
            server.server_close()
            (args.home / "service.json").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
