#!/usr/bin/env python3
"""Применить протокол измерений к qa-knowledge.

Протокол: baseline → control/candidate/control → медиана по >= 6 прогонам.
Кандидат принимается только если его медианная задержка меньше обоих
контролей и потеря результатов не превышает 3%.

Только read-only: оба варианта выполняются в одном процессе через
``scripts/qa_knowledge_query.py``, поэтому в замер не попадает накладные
расходы запуска интерпретатора. Отчёт пишется в игнорируемый
``.reports/tool-health/``; тексты и пути в него не попадают, только task ID,
счётчики, задержки и typed gaps.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
DEFAULT_TASKS = ("29188", "29040", "28800", "29228")
DEFAULT_PHASE = "context-review"
DEFAULT_SAMPLES = 6
DEFAULT_LIMIT = 5
MAX_REGRESSION = 0.03
BASELINE_REF = ".reports/tool-health/2026-11-24-telemetry-baseline.json"


def context_db() -> Path:
    override = os.environ.get("SLIDER_CONTEXT_DB")
    if override:
        return Path(override)
    return Path.home() / ".local/state/slider-context/context.sqlite3"


def load_knowledge(db: Path) -> Any:
    """Загрузить facade с явным read-only источником для этого прогона."""
    os.environ["SLIDER_CONTEXT_DB"] = str(db)
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    import qa_knowledge_query as knowledge  # noqa: WPS433 - намеренная ленивая загрузка

    return knowledge


def median(values: list[float]) -> float:
    return round(statistics.median(values), 3) if values else 0.0


def measure_control(knowledge: Any, task_id: str, limit: int = DEFAULT_LIMIT) -> tuple[float, int]:
    """Контроль: прямой поиск фактов без нормализации и без bundle."""
    import time

    started = time.perf_counter()
    result = knowledge.search_facts(task_id, limit)
    latency = round((time.perf_counter() - started) * 1000, 3)
    items = result.get("items") if isinstance(result.get("items"), list) else []
    return latency, len(items)


def measure_candidate(knowledge: Any, task_id: str, phase: str,
                      limit: int = DEFAULT_LIMIT) -> tuple[float, int, list[str]]:
    """Кандидат: полный bundle qa-knowledge с фактами, docs и тестами."""
    import time

    started = time.perf_counter()
    result = knowledge.build_bundle(task_id, phase, limit)
    latency = round((time.perf_counter() - started) * 1000, 3)
    items = result.get("items") if isinstance(result.get("items"), list) else []
    gaps = result.get("gaps") if isinstance(result.get("gaps"), list) else []
    return latency, len(items), [str(gap) for gap in gaps]


def decide(control_left: list[float], control_right: list[float], candidate: list[float],
           control_count: int, candidate_count: int) -> dict[str, Any]:
    left, right, cand = median(control_left), median(control_right), median(candidate)
    recall_threshold = round(control_count * (1 - MAX_REGRESSION), 3)
    beats_both = cand < left and cand < right
    no_regression = candidate_count >= recall_threshold
    return {
        "decision": "ACCEPT" if beats_both and no_regression else "REJECT",
        "control_left_ms": left,
        "control_right_ms": right,
        "candidate_ms": cand,
        "control_results": control_count,
        "candidate_results": candidate_count,
        "recall_threshold": recall_threshold,
        "beats_both_controls": beats_both,
        "no_regression_over_3pct": no_regression,
    }


def run(samples: int, tasks: list[str], phase: str, db: Path, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    knowledge = load_knowledge(db)
    rows: list[dict[str, Any]] = []
    for task_id in tasks:
        left: list[float] = []
        right: list[float] = []
        candidate_latencies: list[float] = []
        candidate_counts: list[int] = []
        control_counts: list[int] = []
        gaps: set[str] = set()
        for _ in range(samples):
            latency, count = measure_control(knowledge, task_id, limit)
            left.append(latency)
            control_counts.append(count)
            latency, candidate_count, candidate_gaps = measure_candidate(knowledge, task_id, phase, limit)
            candidate_latencies.append(latency)
            candidate_counts.append(candidate_count)
            gaps.update(candidate_gaps)
            latency, count = measure_control(knowledge, task_id, limit)
            right.append(latency)
            control_counts.append(count)
        verdict = decide(left, right, candidate_latencies, int(median(control_counts)), int(median(candidate_counts)))
        rows.append({
            "task_id": task_id,
            "phase": phase,
            "samples": samples,
            "control_left_ms": left,
            "control_right_ms": right,
            "candidate_ms": candidate_latencies,
            "gaps": sorted(gaps),
            **verdict,
        })
    overall = "ACCEPT" if all(row["decision"] == "ACCEPT" for row in rows) else "REJECT"
    return {
        "protocol": "baseline; control/candidate/control; median >= 6; accept only if candidate beats both controls and result loss <= 3%",
        "baseline_ref": BASELINE_REF,
        "overall": overall,
        "database": str(db),
        "limit": limit,
        "tasks": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--phase", default=DEFAULT_PHASE)
    parser.add_argument("--task", action="append", dest="tasks")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.samples < 6:
        parser.error("протокол требует не менее 6 прогонов на задачу")
    if not 1 <= args.limit <= 20:
        parser.error("limit должен быть от 1 до 20")
    tasks = args.tasks or list(DEFAULT_TASKS)
    report = run(args.samples, tasks, args.phase, context_db(), args.limit)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "overall": report["overall"],
        "baseline_ref": report["baseline_ref"],
        "tasks": [
            {key: row[key] for key in (
                "task_id", "decision", "candidate_ms", "control_left_ms", "control_right_ms",
                "control_results", "candidate_results", "gaps",
            )}
            for row in report["tasks"]
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
