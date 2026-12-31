"""Дефект, локальный blocker и промежуточный отчёт не закрывают независимый scope."""

import copy
import json
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from slider_context_completion_review import validate_completion_review
from slider_context_stages import stop_stage, complete_stage
from slider_context_store import Conflict, Store


def review():
    return {
        "basis_ref": "source:full-spec", "semantic_review_ref": "review:full-spec",
        "scope_requirement_ids": ["AC1", "AC9"],
        "requirements": [{"id": "AC1", "scenario_ids": ["color"]},
                         {"id": "AC9", "scenario_ids": ["other-actions"]}],
        "scenarios": [{"id": "color", "status": "FAIL", "evidence_ref": "run:color"},
                      {"id": "other-actions", "status": "NOT_RUN"}],
        "stop_reason": "external_blocker",
    }


def test_early_failure_does_not_close_independent_unexecuted_check():
    with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
        validate_completion_review(review())


def test_local_blocker_does_not_close_another_available_check():
    value = review()
    value["scenarios"][0] = {"id": "color", "status": "BLOCKED", "blocker": {
        "kind": "external", "owner": "developer", "trigger": "new candidate", "evidence_ref": "gap:1"}}
    with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
        validate_completion_review(value)
    value["scenarios"][1].update(status="PASS", evidence_ref="run:other")
    validate_completion_review(value)
    value["scenarios"][0]["blocker"]["kind"] = "harness"
    with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
        validate_completion_review(value)


def test_quote_of_one_part_cannot_silently_remove_other_requirement():
    value = review()
    value["requirements"].pop()
    value["scenarios"].pop()
    with pytest.raises(Conflict, match="полным scope"):
        validate_completion_review(value)


@pytest.mark.parametrize("field", ["status", "evidence_ref"])
def test_terminal_check_requires_status_and_evidence(field):
    value = review()
    value["stop_reason"] = "scope_executed"
    value["scenarios"][1].update(status="PASS", evidence_ref="run:other")
    del value["scenarios"][0][field]
    with pytest.raises(Conflict, match="COVERAGE_INCOMPLETE"):
        validate_completion_review(value)


def test_explicit_pause_preserves_unexecuted_checks_without_faking_coverage():
    value = review()
    value.update(stop_reason="user_pause", user_pause_ref="user:pause")
    validate_completion_review(value)
    del value["user_pause_ref"]
    with pytest.raises(Conflict, match="команды пользователя"):
        validate_completion_review(value)


def test_requirement_needs_scenario_or_explicit_gap():
    value = review()
    value["requirements"][1]["scenario_ids"] = []
    with pytest.raises(Conflict, match="без сценария"):
        validate_completion_review(value)


def test_gap_without_scenario_still_requires_external_owner_and_trigger():
    value = review()
    value["requirements"][1].update(scenario_ids=[], gap_ref="gap:missing-seam")
    value["scenarios"].pop()
    with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
        validate_completion_review(value)
    value["requirements"][1]["blocker"] = {
        "kind": "external", "owner": "developer", "trigger": "public seam", "evidence_ref": "gap:missing-seam"}
    validate_completion_review(value)


@pytest.mark.parametrize("mutate", [
    lambda value: value["scenarios"].append(dict(value["scenarios"][0])),
    lambda value: value["requirements"][0].update(scenario_ids=["missing"]),
    lambda value: value["scenarios"].append({"id": "orphan", "status": "PASS", "evidence_ref": "run:1"}),
    lambda value: value.pop("semantic_review_ref"),
])
def test_incomplete_links_or_unreviewed_scope_cannot_be_called_complete(mutate):
    value = review()
    mutate(value)
    with pytest.raises(Conflict, match="COVERAGE_INCOMPLETE"):
        validate_completion_review(value)


@pytest.mark.parametrize("missing", ["kind", "owner", "trigger", "evidence_ref"])
def test_unexecuted_check_requires_exact_external_dependency(missing):
    value = review()
    blocker = {"kind": "external", "owner": "developer", "trigger": "new SHA", "evidence_ref": "gap:1"}
    blocker.pop(missing)
    value["scenarios"][1]["blocker"] = blocker
    with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
        validate_completion_review(value)


@pytest.mark.parametrize("action", ["stop", "complete"])
def test_live_stage_boundary_rejects_premature_closure_and_keeps_stage_active(action, tmp_path):
    store = Store(tmp_path)
    scope = "task:slider-ai:11"
    basis = store.mutate("basis", "fixture", "append", {"item_id": "basis", "scopes": [scope],
                                                        "content": {}, "provenance": {"provider": "fixture"}})
    snapshot = store.mutate("snapshot", "fixture", "snapshot", {"scope_id": scope, "expected_revision": 1})
    run = store.mutate("run", "fixture", "start_stage", {"snapshot_id": snapshot["snapshot_id"],
                                                         "phase": "testing", "obligations": ["results"]})
    run_id = run["run_id"]
    with closing(store.connect()) as db, db:
        db.execute("INSERT INTO qa_stage_runs VALUES (?, ?, 3)", (run_id, basis["revision_id"]))
        db.execute("UPDATE stage_runs SET checkpoint=? WHERE id=?", (json.dumps({"completion_review": review()}), run_id))
        with pytest.raises(Conflict, match="CONTINUE_INDEPENDENT_WORK"):
            if action == "stop":
                stop_stage(db, run_id, "BLOCKED", "first failure", "continue")
            else:
                complete_stage(db, run_id, 1)
        assert db.execute("SELECT status FROM stage_runs WHERE id=?", (run_id,)).fetchone()[0] == "ACTIVE"
        # Старый этап не меняет контракт после обновления сервиса.
        db.execute("UPDATE qa_stage_runs SET contract_version=2 WHERE run_id=?", (run_id,))
        assert stop_stage(db, run_id, "BLOCKED", "legacy", "continue")["status"] == "BLOCKED"


def test_finished_scope_with_failure_can_stop_without_claiming_pass():
    value = copy.deepcopy(review())
    value["stop_reason"] = "scope_executed"
    value["scenarios"][1].update(status="PASS", evidence_ref="run:other")
    validate_completion_review(value)
