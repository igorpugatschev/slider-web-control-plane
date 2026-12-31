"""Наблюдение после commit: сбой пилота не меняет результат QA."""
import json
import subprocess
import sys
from pathlib import Path

from slider_context_runtime import default_home, file_lock

SCRIPT = Path(__file__).resolve().with_name("grace7-pilot.mjs")
CONFIG = SCRIPT.parent.parent / ".reports/grace7-pilot/repeat/config.json"


def notify(home, action, *, store=None, args=None, result=None, **event):
    try:
        if home != default_home() or home != Path.home() / ".local/state/slider-context" or not CONFIG.is_file():
            return
        if store is not None:
            if action not in {"start_qa_stage", "record_qa_output", "checkpoint_stage", "complete_stage", "stop_stage"}:
                return
            from slider_context_qa_lifecycle import scope_for_snapshot
            from slider_context_stages import is_card_scope
            stage = store.get_stage(result["run_id"])
            scope, _ = scope_for_snapshot(store, stage["snapshot_id"])
            if not stage["qa_contract"] or not is_card_scope(scope):
                return
            payload = args.get("payload", {})
            observations = payload.get("observations", [])
            if args.get("obligation") in {"results", "smoke"} and not any(
                    isinstance(o, dict) and o.get("kind") in {"runtime", "test", "manual", "source"} for o in observations):
                observations = [*observations, {"kind": "runtime"}]
            if any(isinstance(o, dict) and o.get("execution_id") and o.get("state") in {"STARTED", "FINISHED"}
                   for o in observations):
                return  # launcher передаёт первичные отчёты отдельно
            event = dict(task=scope.split(":")[-1], phase=stage["phase"], run=result["run_id"],
                         obligation=args.get("obligation"), status=payload.get("status"),
                         sha=(payload.get("candidate") or {}).get("source_sha"), observations=observations,
                         ref=f"revision:{result['revision_id']}" if result.get("revision_id") else None)
        with file_lock(home, "grace7.lock", blocking=True):
            proc = subprocess.run(["node", str(SCRIPT), "event"], input=json.dumps(dict(event, action=action)),
                                  text=True, capture_output=True, check=True, timeout=10)
        if action == "before" and proc.stdout.strip():
            snap = json.loads(proc.stdout)
            print(f"GRACE7: ожиданий {snap.get('expectations', 0)}, открыто {snap.get('pending', '?')}, "
                  f"повторов {snap['repeat_candidates']}, gaps {len(snap['gaps'])}", file=sys.stderr)
    except Exception as error:
        print(f"GRACE7_OBSERVER_GAP: {action} {type(error).__name__}", file=sys.stderr)
