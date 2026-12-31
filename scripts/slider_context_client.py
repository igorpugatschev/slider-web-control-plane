#!/usr/bin/env python3
"""Клиент общего сервиса: JSON-запрос из stdin, ответ в stdout.

Неподтверждённые записи остаются в локальном spool до повторной доставки.
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from slider_context_store import Conflict, encode
from slider_context_runtime import (ServiceStale, default_home, discover_port,
                                    maintenance_lock, service_stale_detail)


def http_failure(error):
    code = "HTTP_ERROR"
    try:
        detail = json.loads(error.read(4096))
        candidate = detail.get("error", "").split(":", 1)[0]
        if re.fullmatch(r"[A-Z][A-Z_]{0,79}", candidate):
            code = candidate
    except (ValueError, AttributeError, TypeError):
        pass
    return {"error_type": "HTTPError", "http_status": error.code,
            "error_code": code, "retryable": error.code in {429, 502, 503, 504}}


def durable_write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        while True:
            try:
                os.link(temporary, path)
                break
            except FileExistsError:
                try:
                    existing = path.read_text()
                except FileNotFoundError:
                    # Другой клиент получил ACK и удалил ту же запись.
                    continue
                if existing != body:
                    raise Conflict("SPOOL_CONFLICT: несовпадение содержимого очереди")
                break
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def task_owners(payload):
    values = []
    args = payload.get("args")
    args = args if isinstance(args, dict) else {}
    for candidate in (payload.get("task_id"), args.get("task_id")):
        if isinstance(candidate, (str, int)) and str(candidate).strip():
            values.append(str(candidate).strip())
    for container in (payload, args):
        for key in ("scopes", "required_sources"):
            candidates = container.get(key, [])
            if not isinstance(candidates, list):
                continue
            for candidate in candidates:
                if not isinstance(candidate, str):
                    continue
                match = re.search(r"(?:^|:)task:(?:[^:]+:)*([^:]+)$", candidate)
                if match:
                    values.append(match.group(1))
    return sorted(set(values))


def item_id(payload):
    args = payload.get("args")
    args = args if isinstance(args, dict) else {}
    candidate = args.get("item_id", payload.get("item_id"))
    return candidate if isinstance(candidate, str) else None


class Client:
    def __init__(self, home=None, port=None):
        home = default_home() if home is None else home
        self.home = Path(home)
        self.port = port
        if port is None:
            return
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Недопустимый локальный порт")

    def send(self, payload):
        body = encode(payload)
        pending = None
        if payload.get("action") in {"collect_scope", "link_context", "record_qa_output", "expire_events", "retire_scope", "append", "link", "snapshot", "import_records", "start_stage", "start_qa_stage", "checkpoint_stage", "complete_stage", "rebase_stage", "stop_stage", "start_refresh", "finish_refresh"}:
            operation = payload.get("operation_id")
            if not isinstance(operation, str) or not operation.strip():
                raise ValueError("Для доставки нужен operation_id")
            # Имя включает всё содержимое: ACK никогда не удаляет другую
            # версию запроса с тем же operation_id. Конфликт решает сервер.
            key = hashlib.sha256(body.encode()).hexdigest()
            pending = self.home / "spool" / f"{key}.json"
            with maintenance_lock(self.home):
                durable_write(pending, body)
        token = (self.home / "access-token").read_text().strip()
        port = discover_port(self.home) if self.port is None else self.port
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Недопустимый локальный порт")
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/context", data=body.encode(), headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                result = json.load(response)
        except OSError as error:
            # Обычный отказ соединения остаётся OSError; typed-подсказка только
            # когда опубликованный процесс действительно мёртв.
            detail = service_stale_detail(self.home) if self.port is None else None
            if detail:
                raise ServiceStale(detail) from error
            raise
        if pending is not None:
            pending.unlink(missing_ok=True)
        return result

    def drain(self, task_id=None, item_ids=None):
        item_ids = set(item_ids or [])
        if bool(task_id) == bool(item_ids):
            raise ValueError("SPOOL_SELECTOR_REQUIRED")
        selected = []
        selected_owners = set()
        for path in sorted((self.home / "spool").glob("*.json")):
            try:
                body = path.read_text()
                payload = json.loads(body)
            except FileNotFoundError:
                continue
            owners = task_owners(payload)
            if len(owners) > 1:
                raise ValueError("SPOOL_ENTRY_MULTIPLE_TASK_OWNERS")
            if task_id is not None:
                matches = owners == [task_id]
            else:
                matches = item_id(payload) in item_ids
            if not matches:
                continue
            selected.append((path, payload))
            selected_owners.update(owners)
        if len(selected_owners) > 1:
            raise ValueError("SPOOL_MULTIPLE_TASK_OWNERS")

        preview = {
            "count": len(selected),
            "owners": sorted(selected_owners),
            "entries": [path.name for path, _ in selected],
        }
        delivered = 0
        failed = []
        for path, payload in selected:
            try:
                self.send(payload)
            except ServiceStale:
                raise
            except urllib.error.HTTPError as error:
                failure = http_failure(error)
                if failure["retryable"]:
                    raise
                failed.append({"entry": path.name, **failure})
                continue
            except OSError as error:
                # Broken pipe и нечитаемый адрес не должны скрывать имя записи.
                failed.append({"entry": path.name, "error_type": type(error).__name__,
                               "detail": str(error)})
                continue
            delivered += 1
        result = {"preview": preview, "delivered": delivered}
        if failed:
            result.update({"failed": failed, "pending": len(list((self.home / "spool").glob("*.json")))})
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--port", type=int)
    parser.add_argument("--drain", action="store_true")
    parser.add_argument("--task-id")
    parser.add_argument("--item-id", action="append", default=[])
    args = parser.parse_args()
    import sys
    client = Client(args.home, args.port)
    try:
        result = client.drain(args.task_id, args.item_id) if args.drain else client.send(json.load(sys.stdin))
    except urllib.error.HTTPError as error:
        print(encode({"status": "DELIVERY_FAILED", **http_failure(error)}), file=sys.stderr)
        return 1
    except ServiceStale as error:
        print(encode({"status": "DELIVERY_FAILED", "error_type": "SERVICE_STALE",
                      "detail": str(error)}), file=sys.stderr)
        return 1
    except ValueError as error:
        candidate = str(error).split(":", 1)[0]
        code = candidate if re.fullmatch(r"[A-Z][A-Z_]{0,79}", candidate) else "VALUE_ERROR"
        print(encode({"status": "DELIVERY_FAILED", "error_type": "ValueError",
                      "error_code": code}), file=sys.stderr)
        return 1
    except OSError as error:
        print(encode({"status": "DELIVERY_FAILED", "error_type": type(error).__name__}), file=sys.stderr)
        return 1
    print(encode(result))
    return 1 if result.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
