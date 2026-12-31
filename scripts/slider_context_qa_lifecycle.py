#!/usr/bin/env python3
"""Детерминированно начать или завершить QA-этап slider-context."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sys

from slider_context_completion_review import validate_completion_review
from slider_context_runtime import default_home
from slider_context_stages import is_card_scope
from slider_context_store import Conflict, Store, encode


PHASES = {"context-review", "testing", "stage-regression", "delivery"}


def require_text(value, code):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(code)
    return value


def validate_checkpoint(checkpoint, obligations, evidence):
    if not isinstance(checkpoint, dict):
        raise ValueError("QA_CHECKPOINT_OBJECT_REQUIRED")
    missing = [
        key for key in ("next_action", "candidate", "permissions", "gaps", "completion_review")
        if key not in checkpoint
    ]
    if missing:
        raise ValueError("QA_CHECKPOINT_FIELDS_REQUIRED:" + ",".join(missing))
    require_text(checkpoint["next_action"], "QA_CHECKPOINT_NEXT_ACTION_REQUIRED")
    if not isinstance(checkpoint["candidate"], dict) or not checkpoint["candidate"]:
        raise ValueError("QA_CHECKPOINT_CANDIDATE_REQUIRED")
    if not isinstance(checkpoint["permissions"], dict) or not checkpoint["permissions"]:
        raise ValueError("QA_CHECKPOINT_PERMISSIONS_REQUIRED")
    if not isinstance(checkpoint["gaps"], list):
        raise ValueError("QA_CHECKPOINT_GAPS_REQUIRED")
    validate_completion_review(checkpoint["completion_review"])
    if not isinstance(evidence, dict):
        raise ValueError("QA_EVIDENCE_OBJECT_REQUIRED")
    missing_evidence = sorted(set(obligations) - set(evidence))
    unknown = sorted(set(evidence) - set(obligations))
    if missing_evidence or unknown:
        raise ValueError(encode({
            "code": "QA_EVIDENCE_OBLIGATIONS_MISMATCH",
            "missing": missing_evidence,
            "unknown": unknown,
        }))


def scope_for_snapshot(store, snapshot_id):
    with closing(store.connect()) as db:
        row = db.execute("SELECT scope_id, scope_revision FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
    if row is None:
        raise KeyError(snapshot_id)
    return row["scope_id"], row["scope_revision"]


def mutate(store, operation_id, session_id, action, args):
    return store.mutate(operation_id, session_id, action, args)


def start(store, request):
    expected = {"action", "scope_id", "phase", "collection_revision_id", "operation_id", "session_id"}
    if set(request) != expected:
        raise ValueError("QA_LIFECYCLE_START_FIELDS")
    scope_id = require_text(request["scope_id"], "QA_SCOPE_REQUIRED")
    phase = request["phase"]
    if phase not in PHASES:
        raise ValueError("QA_PHASE_INVALID")
    if type(request["collection_revision_id"]) is not int:
        raise ValueError("QA_COLLECTION_REVISION_REQUIRED")
    if not is_card_scope(scope_id) and any(
            row["status"] == "ACTIVE" for row in store.list_stages(scope_id, limit=100)["items"]):
        raise Conflict("QA_STAGE_ALREADY_ACTIVE")
    revision = store.list_context(scope_id)["state"]["scope_revision"]
    snapshot = mutate(store, request["operation_id"] + ":snapshot", request["session_id"], "snapshot",
                      {"scope_id": scope_id, "expected_revision": revision})
    stage = mutate(store, request["operation_id"] + ":start", request["session_id"], "start_qa_stage", {
        "snapshot_id": snapshot["snapshot_id"],
        "collection_revision_id": request["collection_revision_id"],
        "phase": phase,
    })
    return {**stage, "status": "QA_STAGE_STARTED", "scope_revision": revision}


def complete(store, request):
    expected = {"action", "run_id", "checkpoint", "evidence", "operation_id", "session_id"}
    if not expected <= request.keys() or request.keys() - expected - {"collection_revision_id"}:
        raise ValueError("QA_LIFECYCLE_COMPLETE_FIELDS")
    if "collection_revision_id" in request and (
            type(request["collection_revision_id"]) is not int or request["collection_revision_id"] < 1):
        raise ValueError("QA_COLLECTION_REVISION_REQUIRED")
    run_id = require_text(request["run_id"], "QA_RUN_REQUIRED")
    stage = store.get_stage(run_id)
    if stage["status"] != "ACTIVE" or stage["qa_contract"] is None:
        raise Conflict("QA_STAGE_NOT_ACTIVE")
    validate_checkpoint(request["checkpoint"], stage["obligations"], request["evidence"])
    scope_id, stage_revision = scope_for_snapshot(store, stage["snapshot_id"])
    current_revision = store.list_context(scope_id)["state"]["scope_revision"]
    snapshot_id = stage["snapshot_id"]
    collection = {"collection_revision_id": request["collection_revision_id"]} if "collection_revision_id" in request else {}
    if stage_revision != current_revision:
        snapshot = mutate(store, request["operation_id"] + ":snapshot", request["session_id"], "snapshot",
                           {"scope_id": scope_id, "expected_revision": current_revision})
        snapshot_id = snapshot["snapshot_id"]
    if stage_revision != current_revision or collection:
        mutate(store, request["operation_id"] + ":rebase", request["session_id"], "rebase_stage", {
            "run_id": run_id,
            "expected_snapshot_id": stage["snapshot_id"],
            "snapshot_id": snapshot_id,
            **collection,
        })
    mutate(store, request["operation_id"] + ":checkpoint", request["session_id"], "checkpoint_stage", {
        "run_id": run_id,
        "checkpoint": request["checkpoint"],
        "evidence": request["evidence"],
    })
    result = mutate(store, request["operation_id"] + ":complete", request["session_id"], "complete_stage", {
        "run_id": run_id,
        "expected_revision": current_revision,
    })
    return {**result, "status": "QA_STAGE_COMPLETED", "scope_revision": current_revision,
            "snapshot_id": snapshot_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    args = parser.parse_args()
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("QA_LIFECYCLE_OBJECT_REQUIRED")
        operation = request.get("action")
        if operation == "start":
            result = start(Store(args.home), request)
        elif operation == "complete":
            result = complete(Store(args.home), request)
        else:
            raise ValueError("QA_LIFECYCLE_ACTION_INVALID")
    except Conflict as error:
        reason = str(error).split(":", 1)[0]
        refresh = reason in {"SOURCE_NOT_FRESH", "SOURCE_DELTA_REQUIRED", "SOURCE_NOT_PINNED"}
        print(encode({
            "status": "SOURCE_REFRESH_REQUIRED" if refresh else "QA_LIFECYCLE_BLOCKED",
            "reason": reason,
            "next_action": (
                "Обновите task sources, создайте current snapshot и повторите complete с тем же checkpoint."
                if refresh else f"Завершите или остановите активный этап с checkpoint: {error}"
                if reason in {"QA_CARD_ALREADY_ACTIVE", "QA_STAGE_ALREADY_ACTIVE"}
                else "Исправьте указанный контракт и повторите lifecycle-команду."
            ),
        }), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        candidate = str(error).split(":", 1)[0]
        print(encode({"status": "QA_LIFECYCLE_INVALID", "reason": candidate}), file=sys.stderr)
        return 2
    print(encode(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
