import json
import os
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONTROL = ROOT / "scripts" / "slider_context_service_control.py"
CLIENT = ROOT / "scripts" / "slider_context_client.py"


def run_control(home, action):
    return subprocess.run(
        [sys.executable, str(CONTROL), action, "--home", str(home), "--timeout", "5"],
        text=True,
        capture_output=True,
        timeout=10,
    )


def run_client(home, payload):
    return subprocess.run(
        [sys.executable, str(CLIENT), "--home", str(home)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=10,
    )


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_controller_keeps_service_alive_after_start_command_exits(tmp_path):
    home = tmp_path / "context"
    started = run_control(home, "start")
    assert started.returncode == 0, started.stderr
    start_receipt = json.loads(started.stdout)
    pid = start_receipt["pid"]

    try:
        assert start_receipt["status"] == "READY"
        assert process_exists(pid)

        written = run_client(
            home,
            {
                "action": "append",
                "operation_id": "controller-lifecycle-write",
                "session_id": "controller-test",
                "args": {
                    "item_id": "controller:test",
                    "content": {"status": "OBSERVED"},
                    "provenance": {"channel": "test"},
                    "scopes": ["task:test:controller"],
                },
            },
        )
        assert written.returncode == 0, written.stderr
        revision_id = json.loads(written.stdout)["result"]["revision_id"]

        read_back = run_client(
            home,
            {"action": "read", "args": {"item_id": "controller:test", "revision": revision_id}},
        )
        assert read_back.returncode == 0, read_back.stderr
        assert json.loads(read_back.stdout)["result"]["item_id"] == "controller:test"

        status = run_control(home, "status")
        assert status.returncode == 0, status.stderr
        assert json.loads(status.stdout)["status"] == "READY"
        assert process_exists(pid)
    finally:
        stopped = run_control(home, "stop")
        assert stopped.returncode == 0, stopped.stderr

    deadline = time.monotonic() + 5
    while process_exists(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not process_exists(pid)
    assert not (home / "service.json").exists()
