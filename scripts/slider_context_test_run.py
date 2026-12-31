#!/usr/bin/env python3
"""Исполнить разрешённый launcher-ом прогон и сохранить его технический результат."""

import json
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from slider_context_client import Client, durable_write
from slider_context_output import capture_output, output_item_id
from slider_context_pytest import test_reference
from slider_context_pilot import notify
from slider_context_runtime import default_home
from slider_context_store import encode


class BindingBlocked(ValueError):
    """Безопасная диагностика: поля задаются launcher-ом, а не входными данными."""

    def __init__(self, reason, next_action):
        super().__init__(reason)
        self.reason = reason
        self.next_action = next_action


LEGACY_MATRIX_BROWSERS = ("chrome", "yandex")
KNOWN_MATRIX_BROWSERS = ("chrome", "yandex", "edge", "firefox")


def matrix_expected(root):
    """Ожидаемые бранды из summary матрицы; legacy-планы остаются двухбрандными."""
    summaries = list(root.glob("run-*/summary.json"))
    if len(summaries) != 1:
        return set(LEGACY_MATRIX_BROWSERS)
    try:
        summary = json.loads(summaries[0].read_text())
    except (OSError, ValueError):
        return set(LEGACY_MATRIX_BROWSERS)
    profiles = summary.get("expected_profiles")
    if (not isinstance(profiles, list) or not profiles
            or any(not isinstance(value, str) or value not in KNOWN_MATRIX_BROWSERS for value in profiles)
            or len(set(profiles)) != len(profiles)
            or set(profiles) not in [set(KNOWN_MATRIX_BROWSERS[:n]) for n in (2, 3, 4)]):
        return set(LEGACY_MATRIX_BROWSERS)
    return set(profiles)


def check_binding(client, binding, task, phase):
    if (not isinstance(binding, dict) or set(binding) != {"store_id", "run_id", "session_id"}
            or any(not isinstance(v, str) or not v.strip() for v in binding.values())):
        raise BindingBlocked("CONTEXT_BINDING_REQUIRED", "Заполните evidence.context: store_id, run_id, session_id.")
    identity = client.send({"action": "list_context", "session_id": binding["session_id"],
                            "args": {"scope_id": f"task:slider-ai:{task}", "limit": 1}})["result"]["read_receipt"]
    if identity["store_id"] != binding["store_id"]:
        raise BindingBlocked("STORE_ID_MISMATCH", "Сверьте store_id в evidence.context с квитанцией текущего контекста.")
    page = client.send({"action": "list_stages", "args": {"scope_id": f"task:slider-ai:{task}", "limit": 100}})["result"]
    while not any(row["id"] == binding["run_id"] for row in page["items"]):
        if not page.get("next_after"):
            raise BindingBlocked("QA_STAGE_NOT_IN_TASK", "Укажите run_id этапа этой задачи в evidence.context.")
        page = client.send({"action": "list_stages", "args": {"scope_id": f"task:slider-ai:{task}",
                            "limit": 100, "after": page["next_after"]}})["result"]
    stage = client.send({"action": "get_stage", "args": {"run_id": binding["run_id"]}})["result"]
    if stage["status"] != "ACTIVE":
        raise BindingBlocked(
            "QA_STAGE_NOT_ACTIVE", "Привяжите evidence.context к новому активному QA-этапу той же задачи и фазы."
        )
    obligation = {"testing": "results", "stage-regression": "smoke"}.get(stage["phase"])
    if stage["phase"] != phase or not stage.get("qa_contract") or obligation not in stage["obligations"]:
        raise BindingBlocked(
            "QA_STAGE_CONTRACT_MISMATCH", "Выберите активный QA-этап testing или stage-regression для текущего запуска."
        )
    return obligation


def matrix_metrics(root):
    """В долговременный контекст попадают только числовые показатели."""
    files = list(root.glob("run-*/summary.json"))
    if len(files) != 1:
        return {}
    data = json.loads(files[0].read_text())
    metrics = {k: data[k] for k in ("planned_workers", "actual_workers", "wall_time_ms",
                                     "setup_errors", "planned", "passed") if type(data.get(k)) is int}
    for phase, name in (("setup", "setup_ms"), ("call", "execution_ms"), ("teardown", "cleanup_ms")):
        value = data.get("phase_ms", {}).get(phase)
        if type(value) is int:
            metrics[name] = value
    metrics["browser_count"] = len(matrix_expected(root))
    metrics["queue_wait_ms"] = sum(b["queue_wait_ms"] for b in data.get("batches", [])
                                   if type(b.get("queue_wait_ms")) is int)
    return metrics


def matrix_events(root, expected=None):
    summaries = list(root.glob("run-*/summary.json"))
    if len(summaries) != 1:
        return []
    events = []
    for brand in sorted(expected if expected is not None else matrix_expected(root)):
        # Пути из отчёта не используются: читаются только файлы внутри своего каталога.
        ledgers = list(summaries[0].parent.glob(f"{brand}/ledger.json"))
        for ledger in ledgers:
            data = json.loads(ledger.read_text())
            for node in data.get("collected", []):
                events.append(dict(kind="collected", browser=brand, **test_reference(node)))
            for report in data.get("reports", []):
                if report.get("when") in {"setup", "call", "teardown"} and report.get("outcome") in {"passed", "failed", "skipped"}:
                    events.append(dict(kind="report", browser=brand, **test_reference(report["nodeid"]),
                                       when=report["when"], outcome=report["outcome"]))
            if data.get("finished"):
                events.append(dict(kind="finished", browser=brand, exitstatus=int(data["exitstatus"])))
    return events


def execution_events(mode, ledger, root):
    """Повреждённый журнал оставляет явный gap, а не теряет итоговое событие."""
    events = []
    try:
        if mode == "matrix":
            matrix_root = root / "matrix"
            expected = matrix_expected(matrix_root)
            return matrix_events(matrix_root, expected), None, expected
        for line in ledger.read_text().splitlines():
            events.append(json.loads(line))
        return events, None, None
    except (OSError, ValueError, KeyError, TypeError):
        return events, "TEST_LEDGER_INVALID", None


def queued_item(home, item):
    for path in (Path(home) / "spool").glob("*.json"):
        try:
            request = json.loads(path.read_text())
        except FileNotFoundError:
            continue
        if request.get("args", {}).get("item_id") == item:
            return path.name
    return None


def execute(request):
    home = default_home()
    client = Client(home)
    binding = request.get("context")
    obligation = check_binding(client, binding, request["task"], request["phase"])
    execution = str(uuid.uuid4())
    root = Path(request["worktree"]) / ".reports" / "context-runs" / execution
    root.mkdir(parents=True, mode=0o700)
    payload = {"channel": "shell", "status": "OBSERVED", "observed_at": datetime.now(timezone.utc).isoformat(),
               "candidate": request["candidate"], "environment": {"deployment_mode": request["environment"]},
               "summary": "Launcher: прогон начат; продуктовый verdict не выставлен",
               "observations": [{"execution_id": execution, "tests_sha": request["tests_sha"], "state": "STARTED"}]}
    def save(suffix, artifacts):
        receipt = capture_output(home, binding["run_id"], obligation, execution + suffix,
                                 binding["session_id"], payload, artifacts, root)
        if receipt["store_id"] != binding["store_id"]:
            raise ValueError("STORE_ID_MISMATCH")
        print(encode({"context_receipt": receipt}), flush=True)
        return receipt
    save(":started", [])
    env = dict(os.environ)
    command = request["command"]
    pilot = dict(task=str(request["task"]), phase=request["phase"], run=binding["run_id"],
                 sha=request["candidate"].get("source_sha"), tests_sha=request["tests_sha"])
    runtime = not any(p in {"--collect-only", "--co"} for p in command)
    if runtime:
        notify(home, "before", selection=command, execution_id=execution, **pilot)
    ledger = root / "pytest.jsonl"
    if request["mode"] in {"pytest", "probe"}:
        durable_write(ledger, "")
        env["SLIDER_CONTEXT_TEST_LEDGER"] = str(ledger)
        env["PYTHONPATH"] = str(Path(__file__).parent) + os.pathsep + env.get("PYTHONPATH", "")
        if request["mode"] == "pytest":
            command = command[:3] + ["-p", "slider_context_pytest"] + command[3:]
        else:
            env["PYTEST_PLUGINS"] = ",".join(filter(None, [env.get("PYTEST_PLUGINS"), "slider_context_pytest"]))
    else:
        command = command + ["--output", str(root / "matrix")]
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=request["worktree"], env=env, stdin=subprocess.DEVNULL)
        code = result.returncode
    except OSError:
        code = 127
    events, gap, expected = execution_events(request["mode"], ledger, root)
    counts = Counter(event["outcome"] for event in events if event.get("kind") == "report" and event.get("when") == "call")
    finished = [event for event in events if event.get("kind") == "finished"]
    complete = not gap and (bool(finished) if request["mode"] in {"pytest", "probe"}
                           else {e.get("browser") for e in finished} == (expected or set(LEGACY_MATRIX_BROWSERS)))
    report = {"schema_version": 1, "execution_id": execution, "returncode": code,
              "finished": complete, "events": events, "gap": gap}
    if request["mode"] == "matrix":
        report["metrics"] = matrix_metrics(root / "matrix")
    durable_write(root / "results.json", encode(report))
    if runtime:
        notify(home, "pytest", **pilot, **report, runtime_ms=round((time.monotonic() - started) * 1000))
    payload.update(observed_at=datetime.now(timezone.utc).isoformat(),
                   summary="Launcher: технический результат сохранён; продуктовый verdict не выставлен",
                   observations=[{"execution_id": execution, "tests_sha": request["tests_sha"],
                                  "returncode": code, "call_outcomes": dict(counts),
                                  "finished": report["finished"], "state": "FINISHED",
                                  **({"metrics": report["metrics"]} if "metrics" in report else {})}])
    operation_id = execution + ":finished"
    item = output_item_id(binding["run_id"], operation_id)
    delivery_path = root / "receipt-delivery.json"
    delivery = {
        "schema_version": 1,
        "status": "PENDING",
        "task_id": request["task"],
        "run_id": binding["run_id"],
        "operation_id": operation_id,
        "item_id": item,
        "product_returncode": code,
        "product_execution_finished": report["finished"],
    }
    try:
        receipt = save(":finished", [{"path": "results.json", "kind": "test-results", "sanitization": "DECLARED"}])
    except OSError as error:
        pending = queued_item(home, item)
        delivery.update(status="QUEUED" if pending else "DELIVERY_FAILED",
                        spool_entry=pending, error_type=type(error).__name__)
        durable_write(delivery_path, encode(delivery))
        print(encode({
            "status": "CONTEXT_RECEIPT_QUEUED" if pending else "CONTEXT_RECEIPT_DELIVERY_FAILED",
            "product_returncode": code,
            "product_execution_finished": report["finished"],
            "item_id": item,
            "next_action": (
                f"Восстановите slider-context и доставьте только receipt: "
                f"slider_context_client.py --drain --item-id {item}"
            ),
        }), file=sys.stderr)
        if not pending:
            return 2
    else:
        delivery.update(status="DELIVERED", receipt=receipt)
        durable_write(delivery_path, encode(delivery))
    if code == 0 and not report["finished"]:
        print("TEST_LEDGER_INCOMPLETE: результат не подтверждён журналом", file=sys.stderr)
        return 2
    return code if code >= 0 else 128 - code


def preflight(request):
    """Проверить привязку этапа без создания execution и qa-output STARTED."""
    client = Client(default_home())
    obligation = check_binding(client, request.get("context"), request["task"], request["phase"])
    return {"status": "PASS", "obligation": obligation}


def main():
    try:
        request = json.load(sys.stdin)
        if request.get("preflight_only") is True:
            print(encode(preflight(request)))
            return 0
        return execute(request)
    except BindingBlocked as error:
        print(encode({"status": "CONTEXT_RUN_BLOCKED", "error_type": "ValueError",
                      "reason": error.reason, "next_action": error.next_action}), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(encode({"status": "CONTEXT_RUN_BLOCKED", "error_type": type(error).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
