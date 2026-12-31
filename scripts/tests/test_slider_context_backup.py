"""Online backup CLI при непрерывных записях через другое SQLite-соединение."""

import json
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]


def test_online_backup_finishes_while_other_connection_keeps_committing(tmp_path):
    home = tmp_path / "store"
    prepared = subprocess.run([sys.executable, str(SCRIPTS / "slider_context_load.py"),
        "prepare", "--home", str(home), "--count", "2", "--text-bytes", "512",
        "--blob-bytes", "0"], capture_output=True, text=True, timeout=30)
    assert prepared.returncode == 0, prepared.stderr
    source = home / "context.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE backup_padding(value BLOB)")
        db.executemany("INSERT INTO backup_padding VALUES (?)", [(b"x" * 1024 * 1024,)] * 96)
        db.execute("CREATE TABLE backup_churn(value INTEGER)")
        db.execute("INSERT INTO backup_churn VALUES (0)")
    ended, started = threading.Event(), threading.Event()
    writes, errors = [], []
    def writer():
        try:
            with sqlite3.connect(source, timeout=5) as db:
                while not ended.is_set():
                    db.execute("UPDATE backup_churn SET value=value+1")
                    db.commit()
                    writes.append(1)
                    started.set()
                    ended.wait(.001)
        except Exception as error:
            errors.append(type(error).__name__)
            started.set()
    worker = threading.Thread(target=writer)
    worker.start()
    destination = tmp_path / "backup.sqlite3"
    try:
        assert started.wait(5) and not errors
        before = len(writes)
        result = subprocess.run([sys.executable, str(SCRIPTS / "slider_context_backup.py"),
            "backup", str(destination), "--home", str(home)],
            capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["status"] == "READY"
        assert len(writes) > before + 1 and not errors
        with sqlite3.connect(destination) as restored:
            assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert restored.execute("SELECT SUM(LENGTH(value)) FROM backup_padding").fetchone()[0] == 96 * 1024 ** 2
            assert restored.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 2
    finally:
        ended.set()
        worker.join(timeout=10)
    assert not worker.is_alive()
