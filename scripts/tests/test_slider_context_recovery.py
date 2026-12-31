"""Реальный recovery CLI: deadline не становится успешным backup receipt."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPTS = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("deadline,backup_status", [(300, "READY"), (0.000001, "TIMEOUT")])
def test_recovery_deadline_reports_failure_and_cleans_its_service(tmp_path, deadline, backup_status):
    home = tmp_path / "corpus"
    prepared = subprocess.run([sys.executable, str(SCRIPTS / "slider_context_load.py"),
        "prepare", "--home", str(home), "--count", "2", "--text-bytes", "512",
        "--blob-bytes", "0"], capture_output=True, text=True, timeout=30)
    assert prepared.returncode == 0, prepared.stderr
    result = subprocess.run([sys.executable, str(SCRIPTS / "slider_context_recovery.py"),
        "--home", str(home), "--count", "2", "--outage-seconds", "0",
        "--transfer-timeout-seconds", str(deadline)], capture_output=True, text=True, timeout=40)
    assert result.returncode == (0 if backup_status == "READY" else 1), result.stderr
    report = json.loads(result.stdout)
    assert report["backup_status"] == backup_status
    assert report["restore_status"] == ("READY" if backup_status == "READY" else "NOT_RUN")
    assert report["a5"] == report["a10_backup_restore"] == "NOT_CONFIRMED"
    assert report["source_sha"] and report["source_sha_end"]
    assert report["delivered"] == 2 and report["lost_receipts"] == 0
    assert not list((home / "spool").glob("*.json"))
    assert not list(tmp_path.glob("recovery-backup-*"))
    pid = json.loads((home / "service.json").read_text())["pid"]
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
