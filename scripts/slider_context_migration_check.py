#!/usr/bin/env python3
"""Проверить повторяемый импорт legacy-пакетов в новое изолированное хранилище."""

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path

from slider_context_import import inspect_bundle, plan_identities, prepare_import
from slider_context_recovery import start_service, stop_service
from slider_context_store import encode


def fingerprints(paths):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def counts(home):
    with sqlite3.connect((home / "context.sqlite3").resolve().as_uri() + "?mode=ro", uri=True) as db:
        return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("contents", "revisions", "snapshots", "events", "operations")}


def run(source_root, bundles_dir, home):
    source_root, bundles_dir, home = (path.resolve() for path in (source_root, bundles_dir, home))
    if home.exists():
        raise ValueError("MIGRATION_CHECK_REQUIRES_NEW_HOME")
    manifests = sorted(bundles_dir.glob("*/manifest.json"))
    if not manifests:
        raise ValueError("LEGACY_BUNDLES_MISSING")
    repository = Path(__file__).resolve().parents[1]
    source_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repository, text=True).strip()
    source_dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=repository, text=True).strip())
    prepared, inspected_files = [], set(manifests)
    for manifest in manifests:
        report = inspect_bundle(manifest, source_root)
        identities = plan_identities(report, source_root)
        request = prepare_import(report, source_root, identities["identities"],
                                 reader_projection=True, retain_unresolved=True)
        inspected_files.update(source_root / entry["relative_path"] for entry in report["sources"]
                               if "relative_path" in entry)
        prepared.append((manifest, report, identities, request))
    before_files = fingerprints(inspected_files)
    process, ready_seconds = start_service(home)
    try:
        evidence = home / "migration-check"
        evidence.mkdir(mode=0o700)
        results = []
        for index, (manifest, report, identities, expected_request) in enumerate(prepared):
            identity_file = evidence / f"{index}-identities.json"
            identity_file.write_text(encode(identities["identities"]), encoding="utf-8")
            identity_file.chmod(0o600)
            command = [sys.executable, str(Path(__file__).with_name("slider_context_import.py")),
                       str(manifest), "--source-root", str(source_root), "--home", str(home),
                       "--identities", str(identity_file), "--reader-projection", "--retain-unresolved", "--apply"]
            receipts, row_counts = [], []
            for _ in range(2):
                imported = subprocess.run(command, capture_output=True, text=True, timeout=30)
                if imported.returncode not in (0, 2):
                    raise ValueError("LEGACY_IMPORT_PROCESS_FAILED")
                output = json.loads(imported.stdout)
                if not output.get("imported"):
                    raise ValueError("LEGACY_IMPORT_NOT_ACKNOWLEDGED")
                receipts.append(output["receipt"])
                row_counts.append(counts(home))
            if receipts[0] != receipts[1] or row_counts[0] != row_counts[1]:
                raise ValueError("LEGACY_REPLAY_CHANGED_STORE")
            result = receipts[0]["result"]
            with sqlite3.connect(home / "context.sqlite3") as db:
                for record in expected_request["args"]["records"]:
                    digest = hashlib.sha256(encode(record["content"]).encode()).hexdigest()
                    actual = db.execute("SELECT r.content_hash FROM revisions AS r JOIN snapshot_items AS s "
                                        "ON s.revision_id=r.id WHERE s.snapshot_id=? AND r.item_id=?",
                                        (result["snapshot_id"], record["item_id"])).fetchone()
                    if not actual or actual[0] != digest:
                        raise ValueError("LEGACY_SNAPSHOT_CONTENT_MISMATCH")
            results.append({"task_id": report["task_id"], "manifest_sha256": report["manifest_sha256"],
                            "source_count": len(report["sources"]), "records": len(expected_request["args"]["records"]),
                            "gap_counts": dict(Counter(gap for entry in report["sources"] for gap in entry["gaps"])),
                            "replay": "UNCHANGED", "snapshot_id": result["snapshot_id"],
                            "event_id": result["event_id"], "store_id": result["store_id"]})
        unchanged = before_files == fingerprints(inspected_files)
        if not unchanged:
            raise ValueError("LEGACY_INPUT_CHANGED")
        with sqlite3.connect(home / "context.sqlite3") as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("MIGRATION_INTEGRITY_FAILED")
            freshness_rows = db.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        return {"status": "VERIFIED_REPLAY", "source_sha": source_sha, "source_dirty": source_dirty,
                "ready_seconds": ready_seconds, "bundles": len(results), "results": results,
                "row_counts": counts(home), "freshness_rows": freshness_rows,
                "input_files_unchanged": unchanged, "production_store_switched": False}
    finally:
        stop_service(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--bundles-dir", type=Path, required=True)
    parser.add_argument("--home", type=Path, required=True)
    args = parser.parse_args()
    print(encode(run(args.source_root, args.bundles_dir, args.home)))


if __name__ == "__main__":
    main()
