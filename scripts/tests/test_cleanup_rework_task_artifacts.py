"""Контрактные проверки rework-cleanup тяжёлых task-артефактов."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "cleanup-rework-task-artifacts.py"

spec = importlib.util.spec_from_file_location("cleanup_rework_task_artifacts", SCRIPT)
assert spec is not None and spec.loader is not None
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


def _make_reports(tmp_path: Path) -> Path:
    reports = tmp_path / ".reports"
    (reports / "tool-health").mkdir(parents=True)
    return reports


def test_plan_selects_heavy_task_artifact_only(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    heavy = reports / "qa-12345" / "screenshots"
    heavy.mkdir(parents=True)
    (heavy / "shot.png").write_bytes(b"x" * 128)

    plan = cleanup.build_plan(reports, "12345", min_bytes=0)

    assert [item["path"] for item in plan["delete"]] == [".reports/qa-12345"]
    assert plan["total_delete_bytes"] > 0


def test_plan_holds_small_artifact_by_threshold(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    small = reports / "qa-12345"
    small.mkdir()
    (small / "note.txt").write_text("коротко", encoding="utf-8")

    plan = cleanup.build_plan(reports, "12345", min_bytes=1024)

    assert plan["delete"] == []
    assert plan["held_back"][0]["reason"] == "BELOW_SIZE_THRESHOLD"


def test_live_caches_are_never_candidates(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    cache = reports / "graphify" / "workspace" / "12345"
    cache.mkdir(parents=True)
    (cache / "graph.json").write_text("{}", encoding="utf-8")

    plan = cleanup.build_plan(reports, "12345", min_bytes=0)

    assert plan["delete"] == []
    assert plan["held_back"] == []


def test_tracked_reference_holds_candidate(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    target = reports / "qa-12345"
    target.mkdir()
    (target / "artifact.log").write_bytes(b"x" * 128)

    plan = cleanup.build_plan(
        reports,
        "12345",
        min_bytes=0,
        tracked_text="docs/example.md: `.reports/qa-12345/artifact.log`",
    )

    assert plan["delete"] == []
    assert plan["held_back"][0]["reason"] == "TRACKED_REFERENCE"


def test_sensitive_names_hold_candidate(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    target = reports / "qa-12345" / "auth-state.json"
    target.parent.mkdir()
    target.write_text("{}", encoding="utf-8")

    plan = cleanup.build_plan(reports, "12345", min_bytes=0)

    assert plan["delete"] == []
    assert plan["held_back"][0]["reason"] == "SENSITIVE_DATA"


def test_disposable_clone_requires_head_sha(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    clone = reports / "qa-editor" / "12345" / "editor"
    clone.mkdir(parents=True)
    (clone / ".git").mkdir()
    (clone / "payload.bin").write_bytes(b"x" * 128)

    plan = cleanup.build_plan(reports, "12345", min_bytes=0)

    assert plan["delete"] == []
    assert plan["held_back"][0]["reason"] == "DISPOSABLE_CLONE_REQUIRES_HEAD_SHA"


def test_disposable_clone_with_verified_head_is_deleted(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    clone = reports / "qa-editor" / "12345" / "editor"
    clone.mkdir(parents=True)
    (clone / ".git").mkdir()
    (clone / "payload.bin").write_bytes(b"x" * 128)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(clone),
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "user.name=Test",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "fixture",
        ],
        check=True,
    )
    head = subprocess.run(
        ["git", "-C", str(clone), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    plan = cleanup.build_plan(
        reports,
        "12345",
        min_bytes=0,
        include_disposable_clones=True,
        head_sha=head,
    )

    assert plan["delete"][0]["verified_head_sha"] == head


def test_cli_apply_requires_capsule_confirmation(tmp_path: Path) -> None:
    root = tmp_path
    reports = _make_reports(root)
    target = reports / "qa-12345"
    target.mkdir()
    (target / "artifact.bin").write_bytes(b"x" * 128)

    result = cleanup.main(
        [
            "--root",
            str(root),
            "--task-id",
            "12345",
            "--min-bytes",
            "0",
            "--apply",
        ]
    )

    assert result == 3
    assert target.exists()


def test_cli_applies_plan_and_writes_manifest(tmp_path: Path) -> None:
    root = tmp_path
    reports = _make_reports(root)
    target = reports / "qa-12345"
    target.mkdir()
    (target / "artifact.bin").write_bytes(b"x" * 128)

    result = cleanup.main(
        [
            "--root",
            str(root),
            "--task-id",
            "12345",
            "--min-bytes",
            "0",
            "--apply",
            "--capsule-confirmed",
        ]
    )

    assert result == 0
    assert not target.exists()
    manifests = list((reports / "tool-health").glob("rework-cleanup-12345-*.json"))
    assert len(manifests) == 1
    payload = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert payload["mode"] == "applied"
    assert payload["capsule_confirmed"] is True
    assert payload["deleted"] == [".reports/qa-12345"]


def test_cli_plan_does_not_delete(tmp_path: Path) -> None:
    root = tmp_path
    reports = _make_reports(root)
    target = reports / "qa-12345"
    target.mkdir()
    (target / "artifact.bin").write_bytes(b"x" * 128)

    result = cleanup.main(
        ["--root", str(root), "--task-id", "12345", "--min-bytes", "0"]
    )

    assert result == 0
    assert target.exists()
