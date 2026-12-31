"""Компактный срез одной QA-карточки. Источники SQLite открываются только для чтения."""

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def read_source(path, reader, gaps, name, default):
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            return reader(db)
    except sqlite3.Error as exc:
        gaps.append(f"{name}:{exc.sqlite_errorname}")
        return default


def stages(db, task, phase, attempt):
    rows = db.execute("""
        SELECT r.id, r.phase, r.status, r.created_at,
               r.checkpoint
        FROM stage_runs r JOIN snapshots s ON s.id=r.snapshot_id
        WHERE scope_id=? AND (? IS NULL OR phase=?)
        ORDER BY r.created_at
    """, (f"task:slider-ai:{task}", phase, phase))
    result = []
    for run, stage, status, start, raw in rows:
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            data = None
        invalid = not isinstance(data, dict)
        if invalid:
            data = {}
        aliases = [data[k] for k in ("qa_run_id", "telemetry_run", "telemetry_run_id") if data.get(k)]
        requested = not attempt or attempt == run or attempt in aliases
        key = aliases[0] if aliases else run
        if (invalid or not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", key)
                or any(value != key for value in aliases)
                or str(data.get("task_id", task)) != task or data.get("phase", stage) != stage):
            key = None
        candidate = data.get("candidate") or {}
        sha = (candidate.get("commit") or candidate.get("frontend_sha")) if isinstance(candidate, dict) else None
        verdict = data.get("product_verdict") or data.get("verdict")
        evidence = db.execute("SELECT revision_id FROM stage_evidence WHERE run_id=? ORDER BY revision_id", (run,))
        result.append(dict(attempt=run, phase=stage, status=status, created_at=start, requested=requested,
                           candidate_sha=sha if re.fullmatch("[0-9a-f]{40}", str(sha)) else None,
                           qa_run_hash=digest(key) if key else None,
                           verdict=verdict if verdict in ("PASS", "FAIL", "FUNCTIONAL_PASS", "READY_FOR_MERGE", "IN_PROGRESS") else None,
                           revisions=[row[0] for row in evidence]))
    bindings = Counter((r["phase"], r["qa_run_hash"]) for r in result)
    selected = []
    for row in result:
        key = row["qa_run_hash"]
        if not row.pop("requested"):
            continue
        if bindings[row["phase"], key] > 1:
            row["qa_run_hash"] = None
        selected.append(row)
    return selected


def events(db, task, phase, attempt, *, groups=None, run_hash=None):
    rows = db.execute("""
        SELECT payload FROM events WHERE json_extract(payload,'$.task_id')=?
          AND json_extract(payload,'$.binding_source')='explicit_controller'
          AND (? IS NULL OR json_extract(payload,'$.phase')=?)
          AND event_type IN ('model.started','model.finished','model.failed',
                             'tool.finished','qa.receipt','qa.phase.entered','qa.phase.exited')
    """, (task, phase, phase))
    counts = Counter()
    messages = defaultdict(set)
    receipts = []
    for (payload,) in rows:
        event = json.loads(payload)
        run = event.get("qa_run_id")
        key = digest(run) if run else event.get("qa_run_hash")
        if run_hash is not None and key != run_hash:
            continue
        if attempt and key != digest(attempt):
            continue
        kind = event["event_type"]
        if groups is not None:
            group = groups.setdefault((event.get("phase"), key), Counter())
            group[kind] += 1
        counts[kind] += 1
        if kind == "qa.receipt":
            receipts.append(dict(attempt=run, status=event["qa_status"], coverage=event["qa_coverage"]))
        if kind.startswith("model.") and event.get("client") == "opencode" and event.get("message_id"):
            messages[event["session_id"], event["message_id"], event.get("phase"), key].add(kind)
    pairs = defaultdict(set)
    for (session, message, stage, key), kinds in messages.items():
        if key and {"model.started", "model.finished"} <= kinds:
            pairs[session, message].add((stage, key))
    return dict(counts), receipts, pairs


def union_ms(intervals):
    total = end = 0
    for start, stop in sorted(intervals):
        total += max(0, stop - max(start, end))
        end = max(end, stop)
    return total


def timings(db, pairs, per_run=None):
    intervals, first, stream = [], [], []
    tokens = defaultdict(list)
    sessions = {digest("opencode:" + row[0]): row[0] for row in db.execute("SELECT id FROM session_v2")}
    for session in {s for s, _ in pairs}:
        rows = db.execute("""
            SELECT id,json_extract(data,'$.time.created'),json_extract(data,'$.time.firstToken'),
                   json_extract(data,'$.time.streamed'),json_extract(data,'$.tokens.input'),
                   json_extract(data,'$.tokens.output'),json_extract(data,'$.tokens.cache.read')
            FROM session_message WHERE session_id=? AND type='assistant'
        """, (sessions.get(session),))
        for msg, start, token, stop, *usage in rows:
            if (session, digest(msg)) not in pairs or not isinstance(start, int) or not isinstance(stop, int) or stop < start:
                continue
            intervals.append((start, stop))
            if per_run is not None:
                owners = pairs[session, digest(msg)]
                if len(owners) == 1:
                    per_run[next(iter(owners))].append((start, stop, usage))
            if isinstance(token, int) and start <= token <= stop:
                first.append(token - start)
                stream.append(stop - token)
            for name, value in zip(("input", "output", "cache_read"), usage):
                if isinstance(value, int) and value >= 0:
                    tokens[name].append(value)
    return dict(samples=len(intervals), active_ms=union_ms(intervals) if intervals else None,
                first_token_samples=len(first), first_token_median_ms=median(first) if first else None,
                stream_median_ms=median(stream) if stream else None,
                tokens={name: dict(samples=len(values), total=sum(values)) for name, values in tokens.items()})


def collect(task, phase=None, attempt=None, home=None):
    local = (home or Path.home()) / ".local"
    gaps = []
    runs = read_source(local / "state/slider-context/context.sqlite3",
                       lambda db: stages(db, task, phase, attempt), gaps, "context", [])
    groups = {}
    per_run = defaultdict(list)
    if any(not r["qa_run_hash"] for r in runs) or (attempt and len(runs) > 1):
        gaps.append("RUN_BINDING_CONFLICT")
    selected = runs[0] if attempt and len(runs) == 1 else None
    if attempt and "RUN_BINDING_CONFLICT" in gaps:
        counts, receipts, pairs = {}, [], {}
    else:
        counts, receipts, pairs = read_source(
            local / "state/slider-agent-telemetry/events.sqlite3",
            lambda db: events(db, task, selected["phase"] if selected else phase,
                              None if selected else attempt, groups=groups,
                              run_hash=selected["qa_run_hash"] if selected else None),
            gaps, "telemetry", ({}, [], {}))
    model = None
    if pairs:
        model = read_source(local / "share/opencode/opencode.db", lambda db: timings(db, pairs, per_run),
                            gaps, "opencode", None)
    if not runs:
        gaps.append("NO_STAGE_RECORD")
    if not counts:
        gaps.append("NO_BOUND_EVENTS")
    if not model or model["samples"] < counts.get("model.finished", 0):
        gaps.append("MODEL_TIMING_INCOMPLETE")
    telemetry_runs = []
    for (stage, key), counters in groups.items():
        matches = [r["attempt"] for r in runs if key and r["qa_run_hash"] == key and r["phase"] == stage]
        samples = per_run[stage, key]
        run_gaps = []
        if len(matches) != 1:
            run_gaps.append("UNMAPPED_RUN" if not matches else "RUN_BINDING_CONFLICT")
        if stage in ("testing", "stage-regression") and not counters["qa.receipt"]:
            run_gaps.append("RECEIPT_MISSING")
        if len(samples) < max(counters["model.started"], counters["model.finished"]):
            run_gaps.append("MODEL_TIMING_INCOMPLETE")
        for gap in run_gaps:
            if gap not in gaps:
                gaps.append(gap)
        usage = {}
        for index, name in enumerate(("input", "output", "cache_read")):
            values = [row[index] for _, _, row in samples if isinstance(row[index], int) and row[index] >= 0]
            usage[name] = dict(samples=len(values), total=sum(values) if values else None)
        telemetry_runs.append(dict(phase=stage, qa_run_hash=key, bound_events=dict(counters),
                                   stage_attempt=matches[0] if len(matches) == 1 else None,
                                   samples=len(samples), tokens=usage, gaps=run_gaps,
                                   active_ms=union_ms([(a, b) for a, b, _ in samples]) if samples else None))
    return dict(task_id=task, phase=phase, attempt=attempt, stages=runs, receipts=receipts,
                telemetry_runs=telemetry_runs,
                bound_events=counts, model=model, gaps=gaps)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--phase", choices=["context-review", "testing", "stage-regression"])
    parser.add_argument("--attempt", help="ID этапа или связанного запуска телеметрии")
    args = parser.parse_args()
    if not re.fullmatch("[1-9][0-9]{0,11}", args.task):
        parser.error("--task: нужен числовой ID карточки")
    print(json.dumps(collect(args.task, args.phase, args.attempt), ensure_ascii=False, indent=2))
