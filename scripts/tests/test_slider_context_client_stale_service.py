"""Typed-диагностика устаревшего адреса сервиса и ошибок spool."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from slider_context_client import Client  # noqa: E402
from slider_context_runtime import ServiceStale, service_stale_detail  # noqa: E402


def service_receipt(home, pid):
    (home / "service.json").write_text(json.dumps({"pid": pid, "port": 54321, "status": "READY"}))


def test_stale_receipt_is_detected_without_blocking_reconnect(tmp_path):
    service_receipt(tmp_path, 999_999_999)
    assert "999999999" in service_stale_detail(tmp_path)
    assert issubclass(ServiceStale, OSError)


def test_client_reports_service_stale_without_masking_it(tmp_path):
    service_receipt(tmp_path, 999_999_999)
    (tmp_path / "access-token").write_text("test-token")
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "slider_context_client.py"),
         "--home", str(tmp_path)],
        input=json.dumps({"action": "list_context", "args": {"scope_id": "test"}}),
        text=True, capture_output=True, timeout=15)
    assert result.returncode == 1, result.stdout
    failure = json.loads(result.stderr)
    assert failure["status"] == "DELIVERY_FAILED"
    assert failure["error_type"] == "SERVICE_STALE"
    assert "перезапустите" in failure["detail"]


def test_drain_names_entry_on_broken_pipe(tmp_path, monkeypatch):
    spool = tmp_path / "spool"
    spool.mkdir()
    entry = spool / "a.json"
    entry.write_text(json.dumps({"action": "list_context", "args": {"item_id": "broken-entry"}}))

    def fail(self, payload):
        raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(Client, "send", fail)
    result = Client(tmp_path, port=54321).drain(item_ids=["broken-entry"])
    assert result["delivered"] == 0
    assert result["failed"][0]["entry"] == "a.json"
    assert result["failed"][0]["error_type"] == "BrokenPipeError"


def test_mcp_tool_store_surfaces_service_stale(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "slider_context_mcp_for_stale_test", SCRIPTS / "slider_context_mcp.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    class Completed:
        returncode = 1
        stdout = ""
        stderr = json.dumps({"status": "DELIVERY_FAILED", "error_type": "SERVICE_STALE",
                             "detail": "Сервис slider-context с pid=1 не запущен"})

    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: Completed())
    with pytest.raises(RuntimeError, match="SERVICE_STALE.*pid=1.*spool"):
        module.tool_store("list_context", {"scope_id": "test", "session_id": "test"})
