#!/usr/bin/env python3
"""Read-only watchdog process-метрик QA-сессии по task ID.

Скрипт не меняет телеметрию, сессии, Bitrix, deploy и ветки. Он читает только
events.sqlite3 и sessionBindings config.json, сравнивает счётчики с порогами
из docs/slider-ai/slider-autotests/qa/qa-testing-throughput-contract.md и
возвращает typed status QA_THROUGHPUT_EXCEEDED при превышении.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_STATE = Path.home() / ".local/state/slider-agent-telemetry"
THRESHOLDS = {
    "tool_calls": 150,
    "context_read": 100,
    "model_runs": 200,
    "router_emitted": 20,
    "compaction": 2,
}
EVENT_TYPES = {
    "tool_calls": "tool.started",
    "context_read": "context.read",
    "model_runs": "model.started",
    "router_emitted": "router.emitted",
    "compaction": "compaction.started",
}


def session_hash(session: str) -> str:
    return hashlib.sha256(f"opencode:{session}".encode("utf-8")).hexdigest()


def _bindings(state_dir: Path) -> dict[str, dict[str, Any]]:
    try:
        config = json.loads((state_dir / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    values = config.get("sessionBindings")
    return values if isinstance(values, dict) else {}


def find_session(task_id: str, state_dir: Path, explicit: str | None = None) -> str | None:
    if explicit:
        return session_hash(explicit)
    for key, value in _bindings(state_dir).items():
        if isinstance(value, dict) and str(value.get("task_id") or "") == task_id:
            return key
    return None


def task_events(db_path: Path, task_id: str, session_id: str | None) -> list[tuple] | None:
    if not db_path.is_file():
        return None
    try:
        connection = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            return connection.execute("""
                SELECT event_type, json_extract(payload, '$.phase'),
                       COALESCE(json_extract(payload, '$.qa_run_hash'), json_extract(payload, '$.qa_run_id')),
                       COUNT(*)
                FROM events
                WHERE (? IS NULL OR session_id = ?)
                  AND json_extract(payload, '$.task_id') = ?
                  AND json_extract(payload, '$.binding_source') = 'explicit_controller'
                GROUP BY 1, 2, 3
                """, (session_id, session_id, task_id)).fetchall()
        finally:
            connection.close()
    except (sqlite3.Error, OSError, ValueError):
        return None


def evaluate(task_id: str, state_dir: Path, explicit: str | None = None,
             phase: str | None = None, run: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "task_id": task_id,
        "status": "OK",
        "counts": None,
        "thresholds": dict(THRESHOLDS),
        "exceeded": [],
    }
    if not task_id.isdigit() or not (1 <= len(task_id) <= 12):
        result["status"] = "INVALID_TASK_ID"
        return result
    session_id = session_hash(explicit) if explicit else None
    result["session_hash"] = session_id
    rows = task_events(state_dir / "events.sqlite3", task_id, session_id)
    run_refs = {run, hashlib.sha256(run.encode("utf-8")).hexdigest()} if run else set()
    scoped = [(event, p, r, count) for event, p, r, count in rows or []
              if (phase is None or p == phase) and (run is None or r in run_refs)]
    if not scoped:
        result["status"] = ("NO_TASK_BINDING" if rows == [] and not explicit
                            and not find_session(task_id, state_dir) else "QA_PER_TASK_METRICS_GAP")
        return result
    counts = {name: sum(count for kind, _, _, count in scoped if kind == event)
              for name, event in EVENT_TYPES.items()}
    result["counts"] = counts
    result["attribution"] = "EXPLICIT_EVENTS_ONLY"
    result["phase_run_gaps"] = sum(count for _, p, r, count in scoped if not p or not r)
    exceeded = sorted(name for name, value in counts.items()
                      if value > THRESHOLDS[name] or (name not in {"router_emitted", "compaction"} and value == THRESHOLDS[name]))
    if exceeded:
        result["status"] = "QA_THROUGHPUT_EXCEEDED"
        result["exceeded"] = exceeded
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--session")
    parser.add_argument("--phase")
    parser.add_argument("--run", help="Хеш QA run либо идентификатор из qa.receipt")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.task_id, args.state_dir, args.session, args.phase, args.run),
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
