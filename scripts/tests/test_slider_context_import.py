"""Legacy-файлы не получают подтверждённое происхождение без проверки байтов."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "slider_context_import.py"


def test_import_preflight_distinguishes_missing_tampered_and_unproven_files(tmp_path):
    artifact = tmp_path / "source.json"
    artifact.write_text('{"text":"Требование"}', encoding="utf-8")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    manifest = tmp_path / "manifest.json"
    sources = [
        {"id": "verified", "path": "source.json", "sha256": digest},
        {"id": "tampered", "path": "source.json", "sha256": "0" * 64},
        {"id": "unknown", "path": "source.json", "sha256": None},
        {"id": "missing", "path": "missing.json", "sha256": digest},
        {"id": "outside", "path": "../private.json", "sha256": digest},
    ]
    manifest.write_text(json.dumps({"schema_version": 1, "task_id": 123, "sources": sources}))
    original = manifest.read_bytes()
    result = subprocess.run([sys.executable, str(SCRIPT), str(manifest), "--source-root", str(tmp_path)],
                            capture_output=True, text=True)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert [entry["gaps"] for entry in report["sources"]] == [
        [], ["ARTIFACT_HASH_MISMATCH"], ["LEGACY_HASH_UNKNOWN"],
        ["ARTIFACT_MISSING"], ["ARTIFACT_OUTSIDE_SOURCE_ROOT"],
    ]
    assert report["imported"] is False
    assert manifest.read_bytes() == original
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == digest
