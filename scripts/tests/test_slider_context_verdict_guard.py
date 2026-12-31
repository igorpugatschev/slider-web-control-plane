"""Проверка запрета PASS при незакреплённых или неполных источниках."""

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from slider_context_store import Conflict
from slider_context_verdict_guard import VISUAL_FIELDS, _visual_review, validate_pass
from slider_context_blobs import put_blob
from slider_context_pytest import test_reference as _test_reference
from slider_context_verdict_guard import _validate_ui_package, validate_handoff, validate_verdict
from slider_context_figma_guard import validate_design_sources


@pytest.mark.parametrize("workers", [1, 4, 8, 12, 0, -1, True, "1", None])
def test_ui_package_keeps_four_profiles_with_explicit_single_worker(workers):
    package = {
        "workers": workers, "risk_review_ref": "risk", "config_ref": "config", "data_ref": "data",
        "checks": {profile: {
            "scenario_id": "palette", "profile": profile, "nodeid": "tests/ui/test_palette.py::test_palette"
        } for profile in ("chrome", "yandex", "edge", "firefox")}
    }
    if type(workers) is int and workers in (1, 4, 8, 12):
        _validate_ui_package(package, {})
        del package["checks"]["firefox"]
        with pytest.raises(Conflict, match="PACKAGE_PROFILES"):
            _validate_ui_package(package, {})
    else:
        with pytest.raises(Conflict, match="PACKAGE_WORKERS"):
            _validate_ui_package(package, {})


@pytest.fixture
def context_db():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE qa_stage_runs (run_id TEXT, collection_revision_id INTEGER, contract_version INTEGER);
        CREATE TABLE revisions (id INTEGER, item_id TEXT, content_hash TEXT, provenance TEXT);
        CREATE TABLE contents (hash TEXT, body TEXT);
        CREATE TABLE snapshot_items (snapshot_id TEXT, revision_id INTEGER);
        INSERT INTO qa_stage_runs VALUES ('run', 1, 1);
    """)
    yield db
    db.close()


def test_visual_review_can_exclude_unrelated_subtrees_but_not_children_of_selected_scope(tmp_path):
    db = sqlite3.connect(tmp_path / "context.db")
    db.execute("CREATE TABLE revision_blobs (revision_id INTEGER, blob_hash TEXT)")
    target = {"id": "1:2", "children": [{"id": "1:3"}]}
    document = {"id": "1:1", "children": [target, {"id": "2:1"}]}
    path = tmp_path / "document.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    digest = put_blob(tmp_path, path)["sha256"]
    db.execute("INSERT INTO revision_blobs VALUES (1, ?)", (digest,))
    review = {"document_sha256": digest, "frame_version": "v1",
              "scope": {"root_node_ids": ["1:2"], "excluded_reason": "Задача меняет только выбранный блок"},
              "nodes": [{"node_id": node["id"], "properties": {
                  field: {"expected": None, "status": "NOT_APPLICABLE", "reason": "Свойство отсутствует"}
                  for field in VISUAL_FIELDS}} for node in (target, target["children"][0])]}
    _visual_review(db, {}, 1, {"document": {"sha256": digest}}, review, set())
    review["nodes"].pop()
    with pytest.raises(Conflict, match="VERDICT_FIGMA_MATRIX_INCOMPLETE"):
        _visual_review(db, {}, 1, {"document": {"sha256": digest}}, review, set())
    review["scope"]["root_node_ids"] = ["missing"]
    with pytest.raises(Conflict, match="VERDICT_FIGMA_SCOPE_INVALID"):
        _visual_review(db, {}, 1, {"document": {"sha256": digest}}, review, set())
    db.close()


def add_item(db, revision, item_id, body, provenance=None):
    db.execute("INSERT INTO contents VALUES (?, ?)", (str(revision), json.dumps(body)))
    db.execute("INSERT INTO revisions VALUES (?, ?, ?, ?)",
               (revision, item_id, str(revision), json.dumps(provenance or {})))
    db.execute("INSERT INTO snapshot_items VALUES ('snapshot', ?)", (revision,))


def test_instance_selection_and_position_limit_are_bound_to_the_reviewed_frame(acceptance_evidence):
    db, home, run, _, _ = acceptance_evidence
    box = {"x": 100, "y": 200, "width": 379, "height": 269}
    node = {"id": "1:3", "type": "INSTANCE", "absoluteBoundingBox": box}
    path = home / "frame.json"
    path.write_text(json.dumps(node))
    digest = put_blob(home, path)["sha256"]
    db.execute("INSERT INTO revision_blobs VALUES (4, ?)", (digest,))
    source = {"file_key": "file", "node_id": "1:3", "document": {"sha256": digest}}
    add_item(db, 3, "component", {"file_key": "file", "node_id": "1:2"})
    add_item(db, 4, "instance", source)
    inventory = {"sources": [{"kind": "FIGMA_NODE", "receipt": {"revision_id": i}} for i in (3, 4)]}
    decision = dict(run_id="run", quote="Согласовано", reason="Высота определена экраном")
    add_item(db, 5, "scope", dict(decision, decision="DESIGN_TARGET", source_revision_id=3,
                                  target_revision_id=4, instance_id="1:3"), {"channel": "user-decision"})
    add_item(db, 6, "limit", dict(decision, decision="POSITION_TOLERANCE", source_revision_id=4,
                                  node_id="1:3", max_px=4), {"channel": "user-decision"})
    props = {k: {"status": "NOT_APPLICABLE", "reason": "Нет поля", "expected": None} for k in VISUAL_FIELDS}
    pos = props["absoluteBoundingBox"] = dict(status="WITHIN_TOLERANCE", decision_revision_id=6,
        expected=box, actual=dict(box, x=96, y=204), evidence_sha256="image")
    review = dict(file_key="file", source_node_id="1:3", target_decision_id=5, document_sha256=digest,
                  frame_version="v1", nodes=[dict(node_id="1:3", runtime_target="dialog", properties=props)])
    assert validate_design_sources(db, run, inventory, {"4": review}) == {3}
    _visual_review(db, run, 4, source, review, {"image"})
    for change in (dict(x=95.99), dict(y=204.01), dict(height=272), dict(width=378), dict(y=True)):
        pos["actual"] = dict(box, **change)
        with pytest.raises(Conflict, match="POSITION_OUT_OF_SCOPE"):
            _visual_review(db, run, 4, source, review, {"image"})
    pos.update(actual=dict(box, x=98), status="MATCH")
    with pytest.raises(Conflict, match="RUNTIME_NOT_BOUND"):
        _visual_review(db, run, 4, source, review, {"image"})
    with pytest.raises(Conflict, match="SCOPE_DECISION_INVALID"):
        validate_design_sources(db, dict(run, id="other"), inventory, {"4": review})
    db.execute("DELETE FROM snapshot_items WHERE revision_id=5")
    with pytest.raises(Conflict, match="NOT_PINNED"):
        validate_design_sources(db, run, inventory, {"4": review})


def test_unavailable_profile_needs_scoped_decision_and_independent_runtime_proof(acceptance_evidence):
    db, home, run, payload, nodeid = acceptance_evidence
    payload["environment"] = {"deployment_mode": "editor-build"}
    add_test_ledger(db, home, payload["candidate"], nodeid, "results")
    add_item(db, 4, "decision", dict(run_id="run", quote="Согласовано", reason="Нет штатного API",
             decision="PROFILE_APPLICABILITY", source_revision_id=2, criterion="AC1", profile="firefox",
             capability="SpeechRecognition", nodeid=nodeid), {"channel": "user-decision"})
    proof = home / "capability.json"
    proof.write_text('{"SpeechRecognition":false}')
    digest = put_blob(home, proof)["sha256"]
    fact = dict(profile="firefox", capability="SpeechRecognition", available=False, evidence_sha256=digest)
    add_item(db, 5, "qa-output:browser", dict(kind="qa-output", obligation="results",
             payload=dict(candidate=payload["candidate"], environment=payload["environment"],
                          channel="ui", status="OBSERVED", observations=[fact])),
             {"channel": "qa-output", "run_id": "run"})
    checks = payload["acceptance_review"]["criteria"]
    check = checks["AC1"]["checks"][0]
    del check["results"]["firefox"]
    check["not_applicable"] = {"firefox": dict(decision_revision_id=4, result_revision_id=5,
                                               evidence_sha256=digest)}
    with pytest.raises(Conflict, match="PROFILE_EVIDENCE_REQUIRED"):
        validate_pass(db, run, payload)
    db.execute("INSERT INTO revision_blobs VALUES (5, ?)", (digest,))
    validate_pass(db, run, payload, require_pinned_results=True)
    package = dict(workers=4, risk_review_ref="risk", config_ref="config", data_ref="data",
                   checks={p: dict(profile=p, nodeid=nodeid, scenario_id="AC1") for p in check["results"]})
    _validate_ui_package(package, payload["acceptance_review"])
    with pytest.raises(Conflict, match="PACKAGE_PROFILES"):
        _validate_ui_package(package, {})
    db.execute("SAVEPOINT without_ac")
    db.execute("UPDATE qa_stage_runs SET contract_version=4")
    db.execute("UPDATE contents SET body=json_replace(body,'$.description','') WHERE hash='2'")
    with pytest.raises(Conflict, match="ACCEPTANCE_SOURCE_NOT_BOUND"):
        validate_pass(db, run, payload)
    db.execute("ROLLBACK TO without_ac")
    checks["AC2"]["checks"] = [check]
    with pytest.raises(Conflict, match="SCOPE_DECISION_INVALID"):
        validate_pass(db, run, payload)


def test_owner_pass_keeps_gaps_and_cannot_authorize_stage(acceptance_evidence):
    db, _, run, original, _ = acceptance_evidence
    db.execute("UPDATE qa_stage_runs SET contract_version=4")
    candidate = original["candidate"]
    env = {"deployment_mode": "editor-build"}
    review = dict(status="OBSERVED", channel="analysis", candidate=candidate, environment=env)
    add_item(db, 3, "review", dict(kind="qa-output", obligation="results", payload=review),
             {"channel": "qa-output", "run_id": "run"})
    decision = dict(decision="OWNER_PASS", quote="Вердикт задачи — PASS", reason="Рассмотрен отчёт",
                    candidate=candidate, run_id="run", review_revision_id=3)
    add_item(db, 4, "approval", decision, {"channel": "user-decision"})
    payload = dict(status="OWNER_PASS", channel="manual", candidate=candidate,
                   environment=env, owner_decision_id=4)
    checkpoint = dict(owner_decision_id=4, candidate=candidate, gaps=["Нет журнала"])
    validate_verdict(db, run, payload)
    validate_handoff(db, run, checkpoint, [payload], {3: ("results", review)})
    with pytest.raises(Conflict, match="OWNER_HANDOFF"):
        validate_handoff(db, run, checkpoint, [payload], {})
    with pytest.raises(Conflict, match="OWNER_HANDOFF"):
        validate_handoff(db, run, dict(checkpoint, gaps=[]), [payload], {3: ("results", review)})
    with pytest.raises(Conflict, match="WRONG_PHASE"):
        validate_verdict(db, dict(run, phase="stage-regression"), payload)
    with pytest.raises(Conflict, match="SCOPE_DECISION_INVALID"):
        validate_verdict(db, run, dict(payload, candidate={"frontend_sha": "d" * 40}))
    with pytest.raises(Conflict, match="OWNER_REVIEW_INVALID"):
        validate_verdict(db, run, dict(payload, environment={"deployment_mode": "stage"}))
    db.execute("DELETE FROM snapshot_items WHERE revision_id=3")
    with pytest.raises(Conflict, match="OWNER_REVIEW_REQUIRED"):
        validate_verdict(db, run, payload)


def test_pass_requires_related_card_in_same_snapshot(context_db):
    db = context_db
    source_id = "bitrix:tracker.example.internal:task:1"
    add_item(db, 1, "collection", {"status": "COLLECTED", "gaps": [], "sources": [
        {"kind": "BITRIX_CARD_AND_CHAT", "receipt": {"revision_id": 2, "source_id": source_id}}
    ]})
    add_item(db, 2, source_id, {"related_tasks_status": "complete", "related_tasks": [2]})
    run = {"id": "run", "phase": "testing", "snapshot_id": "snapshot"}
    with pytest.raises(Conflict, match="VERDICT_RELATED_TASK_NOT_PINNED"):
        validate_pass(db, run, {"status": "PASS"})
    add_item(db, 3, "bitrix:tracker.example.internal:task:2", {})
    validate_pass(db, run, {"status": "PASS"})


@pytest.mark.parametrize(("phase", "obligation"), [("testing", "results"), ("stage-regression", "smoke")])
@pytest.mark.parametrize(("outcome", "signal"), [
    ("WRONG_RESULT", "action_received"), ("ACTION_UNAVAILABLE", "persistent_obstruction")])
def test_fail_requires_two_observed_user_attempts_on_current_candidate(context_db, phase, obligation, outcome, signal):
    db = context_db
    db.execute("CREATE TABLE revision_blobs (revision_id INTEGER, blob_hash TEXT)")
    run = {"id": "run", "phase": phase, "snapshot_id": "snapshot"}
    candidate = {"frontend_sha": "a" * 40, "backend_sha": "b" * 40}
    verdict = {"status": "FAIL", "candidate": candidate}
    with pytest.raises(Conflict, match="FAILURE_REVISION_REQUIRED"):
        validate_verdict(db, run, verdict)
    verdict["failure_revision_id"] = 5
    digest = "c" * 64
    finding = {"outcome": outcome, "action": "Растянуть блок", "oracle": "Требование к ширине",
               "expected": "Ширина выросла", "actual": "Ширина прежняя", "attempts": [
                   {"id": str(i), "ready_signal": "Панель неподвижна", "evidence_sha256": digest}
                   for i in (1, 2)]}
    result = {"kind": "qa-output", "obligation": obligation, "payload": {
        "status": "OBSERVED", "channel": "manual", "candidate": candidate, "observations": [finding]}}
    add_item(db, 5, "proof", result, {"channel": "qa-output", "run_id": "run"})
    db.execute("INSERT INTO revision_blobs VALUES (5, ?)", (digest,))
    with pytest.raises(Conflict, match="FAILURE_REPRODUCTION_REQUIRED"):
        validate_verdict(db, run, verdict)
    for attempt in finding["attempts"]:
        attempt[signal] = ("Ручка получила pointerdown" if outcome == "WRONG_RESULT"
                           else "Неподвижная панель перекрывает ручку")
    db.execute("UPDATE contents SET body=? WHERE hash='5'", (json.dumps(result),))
    validate_verdict(db, run, verdict, require_pinned_results=True)
    with pytest.raises(Conflict, match="FAILURE_RESULT_NOT_BOUND"):
        validate_verdict(db, {**run, "id": "other-run"}, verdict)
    with pytest.raises(Conflict, match="FAILURE_RESULT_NOT_BOUND"):
        validate_verdict(db, run, {**verdict, "candidate": {"source_sha": "d" * 40}})
    db.execute("DELETE FROM snapshot_items")
    with pytest.raises(Conflict, match="FAILURE_RESULT_NOT_BOUND"):
        validate_verdict(db, run, verdict, require_pinned_results=True)
    db.execute("DELETE FROM revision_blobs")
    with pytest.raises(Conflict, match="FAILURE_REPRODUCTION_REQUIRED"):
        validate_verdict(db, run, verdict)


def test_incomplete_collection_blocks_only_pass(context_db):
    add_item(context_db, 1, "collection", {"status": "INCOMPLETE", "gaps": ["ORACLE_GAP"], "sources": []})
    run = {"id": "run", "phase": "testing", "snapshot_id": "snapshot"}
    with pytest.raises(Conflict, match="VERDICT_COLLECTION_INCOMPLETE"):
        validate_pass(context_db, run, {"status": "PASS"})
    validate_pass(context_db, run, {"status": "FAIL"})
    validate_pass(context_db, run, {"status": "BLOCKED"})


@pytest.fixture
def acceptance_evidence(context_db, tmp_path):
    db = sqlite3.connect(tmp_path / "context.db")
    context_db.backup(db)
    db.execute("CREATE TABLE revision_blobs (revision_id INTEGER, blob_hash TEXT)")
    db.execute("UPDATE qa_stage_runs SET contract_version=2")
    source_id = "bitrix:tracker.example.internal:task:1"
    add_item(db, 1, "collection", {"status": "COLLECTED", "gaps": [], "task_id": "1", "sources": [
        {"kind": "BITRIX_CARD_AND_CHAT", "receipt": {"revision_id": 2, "source_id": source_id}}
    ]})
    add_item(db, 2, source_id, {"task_id": 1, "related_tasks_status": "complete", "related_tasks": [],
                               "description": "[tr][td]AC1\n[/td][td]Текст[/td][/tr]\n| **AC2** | Текст |"})
    candidate = {"frontend_sha": "a" * 40, "backend_sha": "b" * 40}
    nodeid = "tests/ui/test_example.py::test_something[chromium-0]"
    payload = {"status": "PASS", "candidate": candidate, "acceptance_review": {
        "source_revision_id": 2, "criteria": {criterion: {
            "oracle": "После повторного открытия положение сохранено.",
            "checks": [{"nodeid": nodeid, "results": {"chrome": 3, "yandex": 3, "edge": 3, "firefox": 3}}]
        } for criterion in ("AC1", "AC2")}
    }}
    yield db, tmp_path, {"id": "run", "phase": "testing", "snapshot_id": "snapshot"}, payload, nodeid
    db.close()


def add_test_ledger(db, home, candidate, nodeid, obligation, *, finish=True, yandex_outcome="passed",
                    wrong_run=False, unrelated_failure=False, expected_failure=False, interrupted=False):
    events = []
    for browser in ("chrome", "yandex", "edge", "firefox"):
        node = dict(browser=browser, **_test_reference(nodeid))
        events.append(dict(kind="collected", **node))
        events.extend(dict(kind="report", when=when, **node, expected_failure=expected_failure and when == "call",
                           outcome=yandex_outcome if browser == "yandex" and when == "call" else "passed")
                      for when in ("setup", "call", "teardown"))
        if unrelated_failure:
            events.append(dict(kind="report", browser=browser, when="call", outcome="failed",
                               **_test_reference("tests/ui/test_example.py::test_other[chromium]")))
        events.append(dict(kind="finished", browser=browser, exitstatus=2 if interrupted else int(unrelated_failure)))
    report = {"schema_version": 1, "execution_id": "execution", "gap": None, "finished": finish,
              "returncode": int(unrelated_failure), "events": events}
    path = home / "results.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    digest = put_blob(home, path)["sha256"]
    add_item(db, 3, "qa-output:tests", {"kind": "qa-output", "obligation": obligation,
        "payload": {"candidate": candidate,
                    "artifacts": [{"kind": "test-results", "sha256": digest}],
                    "observations": [{"state": "FINISHED", "finished": finish, "execution_id": "execution"}]}},
        {"run_id": "other-run" if wrong_run else "run", "channel": "qa-output"})
    db.execute("INSERT INTO revision_blobs VALUES (3, ?)", (digest,))


def test_final_pass_requires_same_card_handoff_and_all_stage_profiles(acceptance_evidence):
    db, home, run, payload, node = acceptance_evidence
    db.execute("UPDATE qa_stage_runs SET contract_version=4")
    with pytest.raises(Conflict, match="PASS_REQUIRES_STAGE"):
        validate_verdict(db, run, payload)
    run["phase"] = "stage-regression"
    candidate = payload["candidate"]
    add_test_ledger(db, home, candidate, node, "smoke")
    db.executescript("""
        CREATE TABLE stage_runs (id, phase, status, snapshot_id, checkpoint, created_at);
        CREATE TABLE stage_evidence (run_id, obligation, revision_id);
        CREATE TABLE snapshots (id, scope_id);
        INSERT INTO snapshots VALUES ('snapshot', 'task:1'), ('old', 'task:1');
        INSERT INTO stage_evidence VALUES ('before', 'verdict', 4);
    """)
    add_item(db, 4, "qa-output:ready", {"payload": {"status": "READY_FOR_MERGE"}})
    package = {"plan_ref": "plan", "tests_sha": "c" * 40, "workers": 4, "risk_review_ref": "risk",
               "config_ref": "config", "data_ref": "data", "checks": {
        p: {"scenario_id": "angle", "nodeid": node, "profile": p} for p in ("chrome", "yandex", "edge", "firefox")}}
    db.execute("INSERT INTO stage_runs VALUES ('before','testing','COMPLETED','old',?,1)",
               (json.dumps({"regression_package": package}),))
    checkpoint = {"testing_run_id": "before", "candidate": candidate, "regression_package": package,
                  "integration_review_ref": "merge:1", "stage_plan_run_id": "run",
                  "completion_review": {"scenarios": [{"id": "angle", "status": "PASS"}]},
                  "results_by_check": {p: {"revision_id": 3} for p in package["checks"]}}
    payload["environment"] = {"deployment_mode": "stage"}
    outputs = {1: ("merge-build", payload), 2: ("runtime-identity", payload),
               3: ("smoke", {**payload, "channel": "shell", "observations": [
                   {"state": "FINISHED", "returncode": 0, "tests_sha": package["tests_sha"]}]})}
    validate_handoff(db, run, checkpoint, [payload], outputs)
    for key, reason in (("data_ref", "PACKAGE_PREPARATION"), ("workers", "PACKAGE_WORKERS"),
                        ("firefox", "PACKAGE_PROFILES")):
        target = package["checks"] if key == "firefox" else package
        original = target.pop(key)
        db.execute("UPDATE stage_runs SET checkpoint=?", (json.dumps({"regression_package": package}),))
        with pytest.raises(Conflict, match=reason):
            validate_handoff(db, run, checkpoint, [payload], outputs)
        target[key] = original
    db.execute("UPDATE stage_runs SET checkpoint=?", (json.dumps({"regression_package": package}),))
    del checkpoint["results_by_check"]["yandex"]
    with pytest.raises(Conflict, match="RESULT_STALE"):
        validate_handoff(db, run, checkpoint, [payload], outputs)
    del package["checks"]["yandex"]
    with pytest.raises(Conflict, match="PACKAGE_CHANGED"):
        validate_handoff(db, run, checkpoint, [payload], outputs)
    db.execute("UPDATE snapshots SET scope_id='task:2' WHERE id='old'")
    with pytest.raises(Conflict, match="HANDOFF_NOT_READY"):
        validate_handoff(db, run, checkpoint, [payload], outputs)


def test_pass_requires_every_card_criterion_and_exact_passing_node_in_four_browsers(acceptance_evidence):
    db, home, run, payload, nodeid = acceptance_evidence
    add_test_ledger(db, home, payload["candidate"], nodeid, "results")
    validate_pass(db, run, payload, require_pinned_results=True)
    criteria = payload["acceptance_review"]["criteria"]
    ac2 = criteria.pop("AC2")
    with pytest.raises(Conflict, match="VERDICT_ACCEPTANCE_MATRIX_INCOMPLETE"):
        validate_pass(db, run, payload)
    criteria["AC2"] = ac2
    ac2["checks"][0]["nodeid"] = nodeid.replace("chromium-0", "chromium-1")
    with pytest.raises(Conflict, match="VERDICT_ACCEPTANCE_TEST_NOT_PASSED"):
        validate_pass(db, run, payload)
    ac2["checks"][0]["nodeid"] = nodeid
    del ac2["checks"][0]["results"]["yandex"]
    with pytest.raises(Conflict, match="VERDICT_ACCEPTANCE_RESULTS_INCOMPLETE"):
        validate_pass(db, run, payload)


@pytest.mark.parametrize(("problem", "conflict"), [
    ("frontend_sha", "VERDICT_ACCEPTANCE_CANDIDATE_MISMATCH"),
    ("backend_sha", "VERDICT_ACCEPTANCE_CANDIDATE_MISMATCH"),
    ("source", "VERDICT_ACCEPTANCE_SOURCE_NOT_BOUND"),
    ("finish", "VERDICT_ACCEPTANCE_LEDGER_INCOMPLETE"),
    ("interrupted", "VERDICT_ACCEPTANCE_TEST_NOT_PASSED"),
    ("skip", "VERDICT_ACCEPTANCE_TEST_NOT_PASSED"),
    ("unexpected-pass", "VERDICT_ACCEPTANCE_TEST_NOT_PASSED"),
    ("unpinned", "VERDICT_ACCEPTANCE_RESULT_NOT_BOUND"),
    ("other-run", "VERDICT_ACCEPTANCE_RESULT_NOT_BOUND"),
])
def test_pass_rejects_wrong_or_unfinished_evidence(acceptance_evidence, problem, conflict):
    db, home, run, payload, nodeid = acceptance_evidence
    candidate = dict(payload["candidate"])
    if problem in {"frontend_sha", "backend_sha"}:
        candidate[problem] = "c" * 40
    elif problem == "source":
        payload["acceptance_review"]["source_revision_id"] = 1
    add_test_ledger(db, home, candidate, nodeid, "results", finish=problem != "finish", wrong_run=problem == "other-run",
                    yandex_outcome="skipped" if problem == "skip" else "passed",
                    expected_failure=problem == "unexpected-pass", interrupted=problem == "interrupted")
    if problem == "unpinned":
        db.execute("DELETE FROM snapshot_items WHERE revision_id=3")
        validate_pass(db, run, payload)
    with pytest.raises(Conflict, match=conflict):
        validate_pass(db, run, payload, require_pinned_results=True)


def test_unrelated_failure_does_not_hide_verified_acceptance_case(acceptance_evidence):
    db, home, run, payload, nodeid = acceptance_evidence
    add_test_ledger(db, home, payload["candidate"], nodeid, "results", unrelated_failure=True)
    validate_pass(db, run, payload, require_pinned_results=True)


@pytest.mark.parametrize(("phase", "version"), [("testing", 1), ("stage-regression", 1)])
def test_existing_path_does_not_require_full_acceptance_review(acceptance_evidence, phase, version):
    db, _, run, payload, _ = acceptance_evidence
    db.execute("UPDATE qa_stage_runs SET contract_version=?", (version,))
    run["phase"] = phase
    del payload["acceptance_review"]
    validate_pass(db, run, payload, require_pinned_results=True)


def test_visual_review_requires_every_element_and_property(tmp_path):
    db = sqlite3.connect(tmp_path / "context.db")
    db.execute("CREATE TABLE revision_blobs (revision_id INTEGER, blob_hash TEXT)")
    document = {"id": "1:1", "children": [{"id": "1:2", "characters": "Текст"}]}
    path = tmp_path / "document.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    digest = put_blob(tmp_path, path)["sha256"]
    db.execute("INSERT INTO revision_blobs VALUES (1, ?)", (digest,))
    source = {"document": {"sha256": digest}}
    review = {"document_sha256": digest, "frame_version": "v1", "nodes": []}
    with pytest.raises(Conflict, match="VERDICT_FIGMA_MATRIX_INCOMPLETE"):
        _visual_review(db, {}, 1, source, review, set())
    review["nodes"] = [
        {"node_id": node["id"], "properties": {
            field: {"expected": node.get(field), "status": "NOT_APPLICABLE", "reason": "нет в состоянии"}
            for field in VISUAL_FIELDS}}
        for node in (document, document["children"][0])
    ]
    del review["nodes"][1]["properties"]["characters"]
    with pytest.raises(Conflict, match="VERDICT_FIGMA_PROPERTIES_INCOMPLETE"):
        _visual_review(db, {}, 1, source, review, set())
    db.close()
