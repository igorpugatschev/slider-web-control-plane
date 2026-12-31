#!/usr/bin/env python3
"""Запустить, проверить или остановить локальный сервис slider-context."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from slider_context_client import Client
from slider_context_runtime import default_home, service_stale_detail


SERVICE = Path(__file__).with_name("slider_context_service.py")


def emit(payload, *, error=False):
    stream = sys.stderr if error else sys.stdout
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True), file=stream)


def read_receipt(home):
    path = home / "service.json"
    try:
        receipt = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise ValueError("SERVICE_RECEIPT_INVALID") from error
    if (
        not isinstance(receipt, dict)
        or receipt.get("status") != "READY"
        or type(receipt.get("pid")) is not int
        or receipt["pid"] <= 0
        or type(receipt.get("port")) is not int
        or not 1 <= receipt["port"] <= 65535
    ):
        raise ValueError("SERVICE_RECEIPT_INVALID")
    return receipt


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def health(home):
    response = Client(home).send({"action": "get_storage_health", "args": {}})
    result = response.get("result")
    if not isinstance(result, dict):
        raise ValueError("SERVICE_HEALTH_INVALID")
    return result


def healthy_receipt(home):
    receipt = read_receipt(home)
    if receipt is None or not process_exists(receipt["pid"]):
        return None
    return receipt, health(home)


def wait_for_start(home, pid, timeout):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        if not process_exists(pid):
            raise RuntimeError("SERVICE_EXITED_DURING_START")
        try:
            receipt = read_receipt(home)
            if receipt is not None and receipt["pid"] == pid:
                return receipt, health(home)
        except (OSError, ValueError) as error:
            last_error = error
        time.sleep(0.05)
    raise TimeoutError(str(last_error) if last_error else "SERVICE_START_TIMEOUT")


def terminate(pid, timeout):
    if not process_exists(pid):
        return
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not process_exists(pid):
            return
        time.sleep(0.05)
    raise TimeoutError("SERVICE_STOP_TIMEOUT")


def start(home, timeout):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        running = healthy_receipt(home)
    except (OSError, ValueError) as error:
        receipt = read_receipt(home)
        if receipt is not None and process_exists(receipt["pid"]):
            raise RuntimeError("SERVICE_UNHEALTHY") from error
        running = None
    if running:
        receipt, current_health = running
        return {**receipt, "state": "ALREADY_RUNNING", "health": current_health}

    receipt_path = home / "service.json"
    if receipt_path.exists():
        if service_stale_detail(home) is None:
            raise RuntimeError("SERVICE_RECEIPT_UNSAFE_TO_REMOVE")
        receipt_path.unlink()

    log_path = home / "service.log"
    creationflags = 0
    popen_args = {}
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    else:
        popen_args["start_new_session"] = True
    with log_path.open("ab", buffering=0) as log:
        process = subprocess.Popen(
            [sys.executable, str(SERVICE), "--home", str(home)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=creationflags,
            **popen_args,
        )
    try:
        receipt, current_health = wait_for_start(home, process.pid, timeout)
    except Exception:
        try:
            process.terminate()
            process.wait(timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise
    return {**receipt, "state": "STARTED", "health": current_health, "log": str(log_path)}


def status(home):
    receipt = read_receipt(home)
    if receipt is None:
        raise RuntimeError("SERVICE_NOT_RUNNING")
    if not process_exists(receipt["pid"]):
        raise RuntimeError("SERVICE_STALE")
    return {**receipt, "health": health(home)}


def stop(home, timeout):
    receipt = read_receipt(home)
    if receipt is None:
        return {"status": "NOT_RUNNING"}
    if not process_exists(receipt["pid"]):
        (home / "service.json").unlink(missing_ok=True)
        return {"status": "STOPPED", "state": "STALE_RECEIPT_REMOVED", "pid": receipt["pid"]}
    try:
        health(home)
    except (OSError, ValueError) as error:
        raise RuntimeError("SERVICE_UNHEALTHY_REFUSED_TO_STOP") from error
    terminate(receipt["pid"], timeout)
    deadline = time.monotonic() + timeout
    while (home / "service.json").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    if (home / "service.json").exists():
        raise TimeoutError("SERVICE_RECEIPT_CLEANUP_TIMEOUT")
    return {"status": "STOPPED", "pid": receipt["pid"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "status", "stop"))
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    if not 0.1 <= args.timeout <= 60:
        parser.error("--timeout должен быть от 0.1 до 60 секунд")
    try:
        result = {"start": start, "status": lambda home, _timeout: status(home),
                  "stop": stop}[args.action](args.home, args.timeout)
    except Exception as error:
        emit({"status": "ERROR", "reason": str(error) or type(error).__name__}, error=True)
        return 2
    emit(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
