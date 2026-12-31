import json
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slider_context_store import Conflict, Store


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "slider_context_qa_lifecycle.py"


def run_lifecycle(home, payload):
    return subprocess.run(
        [str(ROOT / ".venv/bin/python"), str(SCRIPT), "--home", str(home)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )


def seed(home, gaps=None):
    store = Store(home)
    scope = "task:slider-ai:29062"

    def write(action, **args):
        return store.mutate(str(uuid.uuid4()), "fixture", action, args)

    attempt = write("start_refresh", source_id="fixture:requirement")
    source = write(
        "finish_refresh",
        attempt_id=attempt["attempt_id"],
        status="SUCCESS",
        content={"text": "Контракт"},
        provenance={"provider": "fixture"},
        scopes=[scope],
    )
    collection = write(
        "append",
        item_id="fixture:collection",
        content={"status": "INCOMPLETE" if gaps else "COLLECTED",
                 "sources": [{"kind": "BITRIX_CARD_AND_CHAT", "receipt": source}], "gaps": gaps or []},
        provenance={"channel": "slider-context-collection"},
        scopes=[scope],
    )
    return store, scope, collection["revision_id"]


def test_pilot_tracks_committed_context_and_observer_failure_does_not_rollback(tmp_path, monkeypatch, capsys):
    import shutil
    import slider_context_pilot as pilot
    from slider_context_qa_lifecycle import start

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SLIDER_CONTEXT_HOME", raising=False)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ("grace7-pilot", "qa-evidence-ledger", "qa-expectations"):
        shutil.copy(ROOT / "scripts" / f"{name}.mjs", scripts)
    directory = tmp_path / ".reports/grace7-pilot/repeat"
    directory.mkdir(parents=True)
    monkeypatch.setattr(pilot, "SCRIPT", scripts / "grace7-pilot.mjs")
    monkeypatch.setattr(pilot, "CONFIG", directory / "config.json")
    pilot.CONFIG.write_text('{"enabled":true,"from":"2020-01-01"}')
    store, scope, revision = seed(pilot.default_home())
    stage = start(store, {"action": "start", "scope_id": scope, "phase": "context-review", "collection_revision_id": revision,
                          "operation_id": "pilot-start", "session_id": "fixture"})
    card = json.loads((directory / "29062.json").read_text())
    assert card["eligible"] and card["stages"][0]["run"] == stage["run_id"]
    pilot.SCRIPT.unlink()
    store.mutate("pilot-stop", "fixture", "stop_stage", {"run_id": stage["run_id"], "status": "BLOCKED",
                                                        "reason": "нет данных", "next_action": "собрать"})
    assert store.get_stage(stage["run_id"])["status"] == "BLOCKED"
    assert "GRACE7_OBSERVER_GAP" in capsys.readouterr().err


def test_missing_design_allows_independent_testing_only(tmp_path):
    _, scope, revision = seed(tmp_path, ["FIGMA_NODE_READ_FAILED"])
    request = dict(action="start", scope_id=scope, collection_revision_id=revision, session_id="fixture")
    blocked = run_lifecycle(tmp_path, dict(request, phase="stage-regression", operation_id="stage"))
    assert "COLLECTION_GAPS" in blocked.stderr
    started = run_lifecycle(tmp_path, dict(request, phase="testing", operation_id="testing"))
    assert started.returncode == 0, started.stderr
    assert json.loads(started.stdout)["collection_revision_id"] == revision


def test_wrapper_starts_only_profiled_qa_stage(tmp_path):
    store, scope, collection = seed(tmp_path)
    result = run_lifecycle(tmp_path, {
        "action": "start",
        "scope_id": scope,
        "phase": "testing",
        "collection_revision_id": collection,
        "operation_id": "start-testing",
        "session_id": "fixture",
    })
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    stage = store.get_stage(payload["run_id"])
    assert payload["status"] == "QA_STAGE_STARTED"
    assert stage["qa_contract"]["contract_version"] == 4
    assert set(stage["obligations"]) == {"basis", "readiness", "test-design", "results", "verdict"}

    duplicate = run_lifecycle(tmp_path, {
        "action": "start",
        "scope_id": scope,
        "phase": "testing",
        "collection_revision_id": collection,
        "operation_id": "duplicate",
        "session_id": "fixture",
    })
    assert duplicate.returncode == 2
    assert json.loads(duplicate.stderr)["reason"] == "QA_STAGE_ALREADY_ACTIVE"


def refreshed_qa_inventory(home, source_id="fixture:requirement", gaps=None):
    store, scope, collection = seed(home)

    def write(action, **args):
        return store.mutate(str(uuid.uuid4()), "fixture", action, args)

    base = write("snapshot", scope_id=scope,
                 expected_revision=store.list_context(scope)["state"]["scope_revision"])
    run = write("start_qa_stage", snapshot_id=base["snapshot_id"],
                collection_revision_id=collection, phase="testing")
    write("checkpoint_stage", run_id=run["run_id"],
          checkpoint={"next_action": "Пересмотреть источники"}, evidence={"basis": [collection]})
    attempt = write("start_refresh", source_id=source_id)
    source = write("finish_refresh", attempt_id=attempt["attempt_id"], status="SUCCESS",
                   content={"text": "Актуальный контракт"}, provenance={"provider": "fixture"},
                   scopes=[scope])
    updated = write("append", item_id="fixture:collection", content={
        "status": "INCOMPLETE" if gaps else "COLLECTED", "gaps": gaps or [],
        "sources": [{"kind": "BITRIX_CARD_AND_CHAT", "receipt": source}]},
        provenance={"channel": "slider-context-collection"}, scopes=[scope])
    target = write("snapshot", scope_id=scope,
                   expected_revision=store.list_context(scope)["state"]["scope_revision"])
    return store, run, base, target, updated


def test_qa_rebase_updates_inventory_atomically_and_requires_new_review(tmp_path):
    store, run, base, target, collection = refreshed_qa_inventory(tmp_path)
    args = {"run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
            "snapshot_id": target["snapshot_id"], "collection_revision_id": collection["revision_id"]}
    result = store.mutate("rebase-inventory", "fixture", "rebase_stage", args)
    resumed = store.get_stage(run["run_id"])
    assert result["review_required"] is True
    assert resumed["qa_contract"] == {"collection_revision_id": collection["revision_id"],
                                     "contract_version": run["contract_version"]}
    assert resumed["snapshot_id"] == target["snapshot_id"]
    assert resumed["checkpoint"] is None and resumed["evidence"] == []
    assert store.mutate("rebase-inventory", "fixture", "rebase_stage", args) == result
    try:
        store.mutate("unreviewed-complete", "fixture", "complete_stage", {
            "run_id": run["run_id"], "expected_revision": target["scope_revision"]})
    except Conflict:
        pass
    else:
        raise AssertionError("Обновление инвентаря не должно завершать непроверенный этап")


def test_qa_rebase_rejects_invalid_inventory_without_losing_checkpoint(tmp_path):
    cases = [
        ("unpinned", "fixture:requirement", [], "COLLECTION_NOT_PINNED"),
        ("gap", "fixture:requirement", ["BITRIX_READ_FAILED"], "COLLECTION_GAPS"),
        ("removed", "fixture:other", [], "COLLECTION_SOURCE_REMOVED"),
    ]
    for name, source_id, gaps, expected in cases:
        store, run, base, target, collection = refreshed_qa_inventory(tmp_path / name, source_id, gaps)
        before = store.get_stage(run["run_id"])
        args = {"run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
                "snapshot_id": target["snapshot_id"],
                "collection_revision_id": 999999 if name == "unpinned" else collection["revision_id"]}
        try:
            store.mutate("invalid-rebase", "fixture", "rebase_stage", args)
        except Conflict as error:
            assert str(error).startswith(expected), error
        else:
            raise AssertionError(f"Миграция должна отклонить {name}")
        assert store.get_stage(run["run_id"]) == before


def test_qa_rebase_without_new_inventory_keeps_existing_contract(tmp_path):
    store, run, base, target, _ = refreshed_qa_inventory(tmp_path)
    before = store.get_stage(run["run_id"])
    store.mutate("snapshot-only", "fixture", "rebase_stage", {
        "run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
        "snapshot_id": target["snapshot_id"]})
    after = store.get_stage(run["run_id"])
    assert after["qa_contract"] == before["qa_contract"]
    assert after["checkpoint"] is None and after["evidence"] == []


def test_wrapper_rejects_incomplete_checkpoint_before_mutation(tmp_path):
    store, scope, collection = seed(tmp_path)
    started = json.loads(run_lifecycle(tmp_path, {
        "action": "start",
        "scope_id": scope,
        "phase": "testing",
        "collection_revision_id": collection,
        "operation_id": "start-testing",
        "session_id": "fixture",
    }).stdout)
    before = store.get_stage(started["run_id"])
    result = run_lifecycle(tmp_path, {
        "action": "complete",
        "run_id": started["run_id"],
        "checkpoint": {"next_action": "Завершить"},
        "evidence": {},
        "operation_id": "complete-testing",
        "session_id": "fixture",
    })
    assert result.returncode == 2
    assert json.loads(result.stderr)["reason"].startswith("QA_CHECKPOINT_FIELDS_REQUIRED")
    after = store.get_stage(started["run_id"])
    assert after["snapshot_id"] == before["snapshot_id"]
    assert after["checkpoint"] is None


def test_two_card_starts_are_serial_but_noncard_work_is_independent(tmp_path):
    store = Store(tmp_path)

    def write(action, **args):
        return store.mutate(str(uuid.uuid4()), "fixture", action, args)

    def snapshot(scope):
        write("append", item_id=f"basis:{scope}", content={"scope": scope},
              provenance={"provider": "fixture"}, scopes=[scope])
        return write("snapshot", scope_id=scope, expected_revision=1)["snapshot_id"]

    def start(base):
        return write("start_stage", snapshot_id=base, phase="testing", obligations=["result"])

    bases = [snapshot("task:slider-ai:11"), snapshot("task:slider-ai:22")]
    other = snapshot("task:slider-ai:11-framework")
    barrier = Barrier(2)

    def contender(base):
        barrier.wait()
        try:
            return start(base)
        except Conflict as error:
            assert str(error).startswith("QA_CARD_ALREADY_ACTIVE:")
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(contender, bases))
    assert results.count(None) == 1
    assert start(other)["status"] == "ACTIVE"
    winner = next(result for result in results if result)
    write("stop_stage", run_id=winner["run_id"], status="INTERRUPTED",
          reason="Доработка", next_action="Возобновить после исправления")
    assert start(bases[results.index(None)])["status"] == "ACTIVE"


def test_old_active_cards_compete_for_the_queue_only_when_resumed(tmp_path):
    store, scope, collection = seed(tmp_path)
    other = "task:slider-ai:22"

    def write(action, **args):
        return store.mutate(str(uuid.uuid4()), "fixture", action, args)

    write("append", item_id="fixture:second-card", content={}, provenance={"provider": "fixture"}, scopes=[other])
    # До перехода в одной БД могли оставаться несколько незакрытых этапов.
    legacy = []
    for card in (scope, other):
        revision = store.list_context(card)["state"]["scope_revision"]
        snapshot = write("snapshot", scope_id=card, expected_revision=revision)
        run_id = str(uuid.uuid4())
        with closing(store.connect()) as db, db:
            db.execute("INSERT INTO stage_runs VALUES (?, ?, 'testing', '[\"result\"]', 'ACTIVE', NULL, ?)",
                       (run_id, snapshot["snapshot_id"], "2026-01-01T00:00:00+00:00"))
        legacy.append(run_id)

    def stop(run_id):
        write("stop_stage", run_id=run_id, status="INTERRUPTED", reason="Пауза", next_action="После доработки")

    new = run_lifecycle(tmp_path, {"action": "start", "scope_id": scope, "phase": "context-review",
                                  "collection_revision_id": collection, "session_id": "fixture", "operation_id": "new"})
    assert new.returncode == 0, new.stderr
    assert all(store.get_stage(run_id)["status"] == "ACTIVE" for run_id in legacy)
    stop(json.loads(new.stdout)["run_id"])
    barrier = Barrier(2)

    def resume(run_id):
        barrier.wait()
        try:
            write("checkpoint_stage", run_id=run_id, checkpoint={"next_action": "Проверить"}, evidence={})
        except Conflict as error:
            assert str(error).startswith("QA_CARD_ALREADY_ACTIVE:")
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        resumed = list(pool.map(resume, legacy))
    assert sorted(resumed) == [False, True]
    waiting = legacy[resumed.index(False)]
    assert store.get_stage(waiting)["checkpoint"] is None
    stop(legacy[resumed.index(True)])
    assert write("checkpoint_stage", run_id=waiting, checkpoint={"next_action": "Возврат"}, evidence={})["status"] == "ACTIVE"


@pytest.mark.parametrize("replace_inventory", [False, True])
def test_wrapper_rebases_checkpoints_and_completes_in_order(tmp_path, replace_inventory):
    store, scope, collection = seed(tmp_path)
    started = json.loads(run_lifecycle(tmp_path, {
        "action": "start",
        "scope_id": scope,
        "phase": "context-review",
        "collection_revision_id": collection,
        "operation_id": "start-review",
        "session_id": "fixture",
    }).stdout)
    revisions = {}
    for obligation in store.get_stage(started["run_id"])["obligations"]:
        result = store.mutate(str(uuid.uuid4()), "fixture", "record_qa_output", {
            "run_id": started["run_id"],
            "obligation": obligation,
            "item_id": f"qa-output:{obligation}",
            "payload": {
                "channel": "analysis",
                "status": "OBSERVED",
                "observed_at": "2026-12-01T00:00:00+00:00",
                "candidate": {"source_sha": "a" * 40},
                "environment": {"mode": "review"},
                "summary": obligation,
            },
            "blob_hashes": [],
        })
        revisions[obligation] = [result["revision_id"]]
    checkpoint = {
        "next_action": "Завершить",
        "candidate": {"source_sha": "a" * 40},
        "permissions": {"runtime": False},
        "gaps": [],
        "completion_review": {
            "basis_ref": "fixture:basis",
            "semantic_review_ref": "fixture:review",
            "scope_requirement_ids": ["REQ-1"],
            "requirements": [{"id": "REQ-1", "scenario_ids": ["CASE-1"]}],
            "scenarios": [{"id": "CASE-1", "status": "PASS", "evidence_ref": "fixture:evidence"}],
            "stop_reason": "scope_executed",
        },
    }
    replacement = {}
    if replace_inventory:
        updated = store.mutate("updated-collection", "fixture", "append", {
            "item_id": "fixture:collection",
            "content": store.read("fixture:collection")["content"],
            "provenance": {"channel": "slider-context-collection"},
            "scopes": [scope]})
        replacement["collection_revision_id"] = updated["revision_id"]
    result = run_lifecycle(tmp_path, {
        "action": "complete",
        "run_id": started["run_id"],
        "checkpoint": checkpoint,
        "evidence": revisions,
        "operation_id": "complete-review",
        "session_id": "fixture",
        **replacement,
    })
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    stage = store.get_stage(started["run_id"])
    assert payload["status"] == "QA_STAGE_COMPLETED"
    assert stage["status"] == "COMPLETED"
    assert stage["checkpoint"]["candidate"]["source_sha"] == "a" * 40
    assert stage["qa_contract"]["collection_revision_id"] == replacement.get("collection_revision_id", collection)
