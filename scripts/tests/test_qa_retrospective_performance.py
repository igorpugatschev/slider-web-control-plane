import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa_retrospective_performance import collect, digest, events, timings, union_ms


def test_receipt_and_model_require_exact_task_and_attempt():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE events(event_type, payload)")
    for kind, task, run in [("model.started", "1", "a"), ("model.finished", "1", "b"),
                            ("qa.receipt", "2", "a"), ("qa.receipt", "1", "b")]:
        payload = dict(client="opencode", event_type=kind, session_id="shared", message_id="same",
                       task_id=task, phase="testing", qa_run_hash=digest(run),
                       binding_source="explicit_controller")
        if kind == "qa.receipt":
            payload.update(qa_run_id=run, qa_status="PASS", qa_coverage={})
        db.execute("INSERT INTO events VALUES (?,?)", (kind, json.dumps(payload)))
    counts, receipts, pairs = events(db, "1", "testing", "a")
    assert counts == {"model.started": 1}
    assert not receipts and not pairs
    assert not events(db, "1", None, None)[2]


def test_model_counts_only_bound_messages_excludes_idle_and_merges_overlap():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE session_v2(id)")
    db.execute("INSERT INTO session_v2 VALUES ('s')")
    db.execute("CREATE TABLE session_message(id,session_id,type,data)")
    for msg, start, stop in [("a", 10, 30), ("b", 20, 40), ("c", 100, 120), ("foreign", 1, 999)]:
        db.execute("INSERT INTO session_message VALUES (?,'s','assistant',?)",
                   (msg, json.dumps({"time": {"created": start, "firstToken": start + 2, "streamed": stop}})))
    result = timings(db, {(digest("opencode:s"), digest(m)) for m in "abc"})
    assert result["samples"] == 3 and result["active_ms"] == 50
    assert result["first_token_median_ms"] == 2
    assert union_ms([(5, 20), (8, 12)]) == 15


def test_unavailable_sources_report_gaps_without_creating_databases(tmp_path):
    result = collect("1", home=tmp_path)
    assert not list(tmp_path.iterdir())
    assert result["model"] is None and "NO_BOUND_EVENTS" in result["gaps"]


def test_stage_and_telemetry_ids_select_same_attempt_without_cross_phase_leaks(tmp_path):
    local = tmp_path / ".local/state"
    for name in ("slider-context", "slider-agent-telemetry"):
        (local / name).mkdir(parents=True)
    with sqlite3.connect(local / "slider-context/context.sqlite3") as db:
        db.executescript("""
            CREATE TABLE snapshots(id, scope_id);
            INSERT INTO snapshots VALUES (1, 'task:slider-ai:7');
            CREATE TABLE stage_runs(id, phase, status, created_at, checkpoint, snapshot_id);
            CREATE TABLE stage_evidence(run_id, revision_id);
        """)
        for key in ("qa_run_id", "telemetry_run"):
            data = {key: "run-" + key, "candidate": {"frontend_sha": "a" * 40}, "verdict": "FAIL"}
            db.execute("INSERT INTO stage_runs VALUES (?, 'testing', 'BLOCKED', 1, ?, 1)",
                       (key, json.dumps(data)))
        db.execute("INSERT INTO stage_runs VALUES ('bad', 'testing', 'BLOCKED', 1, ?, 1)",
                   (json.dumps({"qa_run_id": "one", "telemetry_run": "two"}),))
    with sqlite3.connect(local / "slider-agent-telemetry/events.sqlite3") as db:
        db.execute("CREATE TABLE events(event_type, payload)")
        for run in ("run-qa_run_id", "run-telemetry_run", "one", "orphan"):
            for phase in ("testing", "stage-regression"):
                payload = dict(task_id="7", phase=phase, binding_source="explicit_controller",
                               qa_run_hash=digest(run), event_type="tool.finished")
                db.execute("INSERT INTO events VALUES ('tool.finished', ?)", (json.dumps(payload),))
    for key in ("qa_run_id", "telemetry_run"):
        for attempt in (key, "run-" + key):
            result = collect("7", attempt=attempt, home=tmp_path)
            assert result["bound_events"] == {"tool.finished": 1}
            assert result["stages"][0]["candidate_sha"] == "a" * 40
            assert result["stages"][0]["verdict"] == "FAIL"
            assert "RECEIPT_MISSING" in result["gaps"]
    for attempt in ("bad", "one", "two"):
        conflict = collect("7", attempt=attempt, home=tmp_path)
        assert not conflict["bound_events"] and "RUN_BINDING_CONFLICT" in conflict["gaps"]
    total = collect("7", phase="testing", home=tmp_path)
    orphan = next(r for r in total["telemetry_runs"] if r["qa_run_hash"] == digest("orphan"))
    assert orphan["stage_attempt"] is None
    assert orphan["bound_events"] == {"tool.finished": 1}
    with sqlite3.connect(local / "slider-context/context.sqlite3") as db:
        db.execute("INSERT INTO stage_runs VALUES ('duplicate', 'testing', 'BLOCKED', 1, ?, 1)",
                   (json.dumps({"qa_run_id": "run-qa_run_id"}),))
    duplicate = collect("7", attempt="qa_run_id", home=tmp_path)
    assert not duplicate["bound_events"] and "RUN_BINDING_CONFLICT" in duplicate["gaps"]


def test_hash_only_runs_keep_independent_costs_and_do_not_count_idle_time(tmp_path):
    local = tmp_path / ".local"
    (local / "state/slider-agent-telemetry").mkdir(parents=True)
    (local / "share/opencode").mkdir(parents=True)
    with sqlite3.connect(local / "state/slider-agent-telemetry/events.sqlite3") as db:
        db.execute("CREATE TABLE events(event_type, payload)")
        for msg in ("a", "b"):
            for kind in ("model.started", "model.finished"):
                payload = dict(task_id="7", client="opencode", phase="testing", event_type=kind,
                               binding_source="explicit_controller", qa_run_hash=digest(msg),
                               session_id=digest("opencode:s"), message_id=digest(msg))
                db.execute("INSERT INTO events VALUES (?, ?)", (kind, json.dumps(payload)))
    with sqlite3.connect(local / "share/opencode/opencode.db") as db:
        db.executescript("""
            CREATE TABLE session_v2(id);
            INSERT INTO session_v2 VALUES ('s');
            CREATE TABLE session_message(id, session_id, type, data);
        """)
        for msg, start, cost in (("a", 1, 3), ("b", 100, 8)):
            data = {"time": {"created": start, "streamed": start + 10}, "tokens": {"input": cost}}
            db.execute("INSERT INTO session_message VALUES (?, 's', 'assistant', ?)", (msg, json.dumps(data)))
    result = collect("7", home=tmp_path)
    assert result["model"]["active_ms"] == 20
    by_hash = {r["qa_run_hash"]: r for r in result["telemetry_runs"]}
    assert by_hash[digest("a")]["tokens"]["input"]["total"] == 3
    assert by_hash[digest("b")]["tokens"]["input"]["total"] == 8
    assert by_hash[digest("b")]["tokens"]["output"]["total"] is None
    assert by_hash[digest("b")]["active_ms"] == 10
