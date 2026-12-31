"""Журнал pytest без параметров, traceback, stdout и пользовательских данных."""

import hashlib
import json
import os
import re
from pathlib import Path


_path = None


def test_reference(nodeid):
    # Полный ID, включая параметризацию, различим по хешу, но не раскрывает данные.
    base = nodeid.split("[", 1)[0]
    return {"test_id": hashlib.sha256(nodeid.encode()).hexdigest(),
            "test": base if re.fullmatch(r"[A-Za-z0-9_./:\\-]{1,500}", base) else "REDACTED"}


def write_event(event):
    if _path is not None:
        with _path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")


def pytest_configure(config):
    global _path
    value = os.getenv("SLIDER_CONTEXT_TEST_LEDGER")
    _path = Path(value) if value and not hasattr(config, "workerinput") else None


def pytest_collection_finish(session):
    for item in session.items:
        write_event(dict(kind="collected", **test_reference(item.nodeid)))


def pytest_runtest_logreport(report):
    write_event(dict(kind="report", **test_reference(report.nodeid),
                     when=report.when, outcome=report.outcome,
                     expected_failure=bool(getattr(report, "wasxfail", False))))


def pytest_sessionfinish(session, exitstatus):
    write_event({"kind": "finished", "exitstatus": int(exitstatus)})
    if _path is not None:
        with _path.open("rb") as stream:
            os.fsync(stream.fileno())
