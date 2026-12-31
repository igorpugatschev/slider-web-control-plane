"""Проверка реального CLI и независимого хеша сохранённого бинарного файла."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[1] / "slider_context_blobs.py"


def test_parallel_binary_import_deduplicates_and_detects_corruption(tmp_path):
    source = tmp_path / "binary.dat"
    data = bytes(range(256)) * 8193
    source.write_bytes(data)
    home = tmp_path / "store"

    def run(action, value):
        return subprocess.run([sys.executable, str(SCRIPT), action, str(value),
                               "--home", str(home)], capture_output=True, text=True, timeout=15)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: run("put", source), range(16)))
    assert all(result.returncode == 0 for result in results)
    receipts = [json.loads(result.stdout) for result in results]
    expected = hashlib.sha256(data).hexdigest()
    assert all(receipt == receipts[0] for receipt in receipts)
    assert receipts[0]["sha256"] == expected
    stored = home / receipts[0]["path"]
    assert stored.read_bytes() == data
    assert source.read_bytes() == data
    assert len(list((home / "blobs" / "sha256").glob("*/*"))) == 1
    assert not list((home / "blobs" / "staging").iterdir())
    assert run("verify", expected).returncode == 0
    stored.write_bytes(b"damaged")
    assert run("verify", expected).returncode != 0
    assert run("put", source).returncode != 0
    assert stored.read_bytes() == b"damaged"
