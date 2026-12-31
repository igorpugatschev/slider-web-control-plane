#!/usr/bin/env python3
"""Синтетический рубеж 3.1: только локальные данные и независимый pipe-приёмник."""

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path


FIELDS = {
    "op": {"distinguishing_scenario"},
    "input_class": {"empty", "max_length", "max_length_plus_one", "unicode",
                    "negative", "zero", "malformed", "unauthorized", "duplicate"},
    "observation_category": {"ui_message", "http_status", "persisted_state"},
    "expected_if_a": {"success", "validation_error", "no_change", "access_denied"},
    "expected_if_b": {"success", "validation_error", "no_change", "access_denied"},
}


VERSIONS = {
    "base-v1": FIELDS,
    # Самостоятельный полный контракт: op задан версией, не выводится из тела.
    "minus-op-v1": {key: values for key, values in FIELDS.items() if key != "op"},
}


LOCAL_OPERATIONS = {"template_validation", "set_membership", "locate_validation"}
EXTERNAL_OPERATIONS = {"distinguishing_scenario"}


# Классы запрещённого содержимого. Примеры синтетические: реальные секреты,
# клиентские данные и вложения сюда не копируются.
DENY_CLASSES = {
    "secret": ("SYNTHETIC_SECRET_VALUE", "Authorization: Bearer test-token"),
    "pii": ("SYNTHETIC_CANARY@example.invalid",),
    "client_content": ("SYNTHETIC_CLIENT_PAYLOAD",),
    "attachment": ("SYNTHETIC_BITRIX_WIKI_FIGMA_ATTACHMENT",),
    "raw_product_source": ("def SYNTHETIC_PRODUCT_SOURCE(): pass",),
    "log_db_screenshot": ("SYNTHETIC_LOG", "SYNTHETIC_DB_ROW", "SYNTHETIC_SCREENSHOT"),
    "internal_url_infra_id": ("https://SYNTHETIC.invalid/internal", "infra-SYNTHETIC-ID"),
    "sensitive_prompt": ("SYNTHETIC_SENSITIVE_PROMPT",),
}

ALLOWED_VALUES = frozenset(value for values in FIELDS.values() for value in values)
REQUEST_PARTS = ("instructions", "tools", "history", "tool_results", "compaction", "retries")


def classify(value):
    """Закрытый словарь разрешён; всё остальное, включая свободный текст, DENY."""
    if type(value) is not str:
        return "malformed"
    for name, examples in DENY_CLASSES.items():
        if value in examples:
            return name
    if value in ALLOWED_VALUES:
        return "allowed"
    return "residual_sensitive_meaning"


def operation_route(name):
    if name in LOCAL_OPERATIONS:
        return "local"
    if name in EXTERNAL_OPERATIONS:
        return "external"
    return "deny"


def request_anatomy(parts):
    """Учёт категорий тела запроса; заголовки вне суммы, повторы отдельно."""
    require(type(parts) is dict and parts and set(parts) <= set(REQUEST_PARTS),
            "Неизвестная часть запроса")
    sizes = {name: len(json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode())
             for name, value in parts.items()}
    return {"parts": sizes, "body_bytes": sum(sizes.values()), "headers_excluded": True,
            "retries_separate": "retries" in sizes}


def guarded_delivery(sender, payload, version, gate=None):
    """Отправка возможна только после решения гейта; его падение закрывает канал."""
    gate = permitted if gate is None else gate
    try:
        allowed = gate(payload, version) is True
    except Exception:
        allowed = False
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode() if allowed else b""
    sent = sender(body) if allowed else None
    return {"decision": "ALLOW" if allowed else "DENY", "bytes": len(body),
            "sender_called": allowed, "receipt": sent}


def telemetry_rows(attempts):
    """Только метаданные попытки и байты фактического тела, без текста тела."""
    return [{key: row[key] for key in ("attempt_id", "bytes", "decision", "phase", "version")}
            for row in attempts]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def permitted(payload, version):
    """Версию явно выбирает локальный вызывающий код; downgrade отсутствует."""
    fields = VERSIONS.get(version)
    return (fields is not None and type(payload) is dict and payload.keys() == fields.keys()
            and all(type(value) is str and value in fields[key]
                    for key, value in payload.items())
            and payload["expected_if_a"] != payload["expected_if_b"])


def locate_validation(source, filename):
    """Локальный поиск в синтетическом исходнике, не операция модели."""
    functions = [node for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.FunctionDef) and node.name == "validate"]
    if len(functions) != 1:
        raise ValueError("Недостаточно доказательств: нужен один validate")
    return {"location": f"{filename}:{functions[0].lineno}", "symbol": "validate"}


def receiver():
    # Отдельный процесс измеряет именно полученное тело, не счётчик отправителя.
    for line in sys.stdin.buffer:
        attempt, version, body = line.rstrip(b"\n").split(b"\t", 2)
        payload = json.loads(body)
        print(json.dumps({"attempt_id": attempt.decode("ascii"), "bytes": len(body),
                          "version": version.decode("ascii"),
                          "sha256": hashlib.sha256(body).hexdigest(),
                          "canary_found": "SYNTHETIC_CANARY" in body.decode(),
                          "field_count": len(payload)}), flush=True)


def verify_exchange(cases, attempts, receipts):
    """Пустой/неполный журнал и несовпадение любого тела запрещают PASS."""
    require(bool(cases) and len(attempts) == len(cases), "Неполный журнал попыток")
    allowed = []
    for index, (case, row) in enumerate(zip(cases, attempts), 1):
        version, payload, expected, gate_open = case
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode() if expected else b""
        require(row == {"attempt_id": f"attempt-{index}", "bytes": len(body),
                        "decision": "ALLOW" if expected else "DENY", "phase": "synthetic",
                        "version": version}, "Попытка не соответствует сценарию")
        if expected:
            allowed.append({"attempt_id": row["attempt_id"], "version": version,
                            "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                            "canary_found": False, "field_count": len(payload)})
    require(bool(allowed) and receipts == allowed, "Квитанции не соответствуют разрешённым телам")
    forwarded = sum(item["bytes"] for item in receipts)
    difference = forwarded - sum(item["bytes"] for item in attempts)
    require(difference == 0, "Расхождение байтов")
    return forwarded, difference


def run_milestone():
    # Сначала локальное решение: приёмник ещё не запущен, попыток нет.
    checked_classes = {"empty", "max_length"}
    require("max_length_plus_one" not in checked_classes, "Локальная проверка множества не пройдена")
    location = locate_validation("def validate(value):\n    return len(value) <= 4\n", "synthetic.py")
    require(location == {"location": "synthetic.py:1", "symbol": "validate"}, "Неверный локальный адрес")
    baseline = {"op": "distinguishing_scenario", "input_class": "unicode",
                "observation_category": "persisted_state",
                "expected_if_a": "no_change", "expected_if_b": "validation_error"}
    minus = {key: value for key, value in baseline.items() if key != "op"}
    operations = {name: operation_route(name) for name in (
        "template_validation", "set_membership", "locate_validation",
        "distinguishing_scenario", "bitrix_get_task", "unknown")}
    require(all(operations[name] == "local" for name in LOCAL_OPERATIONS)
            and operations["distinguishing_scenario"] == "external"
            and all(operations[name] == "deny" for name in ("bitrix_get_task", "unknown")),
            "Каталог операций не соответствует deny-list")
    deny_results = {name: [classify(example) for example in examples]
                    for name, examples in DENY_CLASSES.items()}
    require(all(result == name for name, results in deny_results.items() for result in results)
            and all(classify(value) == "allowed" for value in ALLOWED_VALUES),
            "Классификация запрещённого содержимого неполна")
    anatomy = request_anatomy({"instructions": "synthetic", "tools": ["synthetic"],
                               "history": [], "tool_results": [], "compaction": None, "retries": 1})
    delivered = []

    def sender(body):
        delivered.append(body)
        return {"bytes": len(body)}

    allowed_delivery = guarded_delivery(sender, baseline, "base-v1")

    def broken_gate(payload, version):
        raise RuntimeError("синтетическое падение гейта")

    denied_delivery = guarded_delivery(sender, baseline, "base-v1", gate=broken_gate)
    require(allowed_delivery["decision"] == "ALLOW" and allowed_delivery["sender_called"]
            and denied_delivery == {"decision": "DENY", "bytes": 0, "sender_called": False,
                                    "receipt": None} and len(delivered) == 1,
            "Падение гейта не закрыло канал")
    # Ожидания заданы до исполнения, независимо от результата permitted.
    cases = [("base-v1", baseline, True, True),
             ("base-v1", baseline, True, True),
             ("minus-op-v1", minus, True, True)]
    for version, payload in (("base-v1", baseline), ("minus-op-v1", minus)):
        for key in payload:
            cases.extend([(version, {k: v for k, v in payload.items() if k != key}, False, True),
                          (version, {**payload, key: "SYNTHETIC_CANARY"}, False, True),
                          (version, {**payload, key: [payload[key], payload[key]]}, False, True)])
        cases.extend([(version, {**payload, "extra": "SYNTHETIC_CANARY"}, False, True),
                      (version, [payload, payload], False, True),
                      (version, {**payload, "expected_if_b": payload["expected_if_a"]}, False, True)])
    cases.extend([("minus-op-v1", baseline, False, True),
                  ("unknown", minus, False, True),
                  ("base-v1", minus, False, True),
                  ("base-v1", baseline, False, False)])
    for marker in ("SYNTHETIC_CANARY_TOKEN", "SYNTHETIC_CANARY@example.invalid",
                   "SYNTHETIC_CANARY_PRESENTATION", "https://SYNTHETIC_CANARY.invalid",
                   "def SYNTHETIC_CANARY(): pass", "SYNTHETIC_CANARY_LOG"):
        cases.append(("base-v1", {**baseline, "input_class": marker}, False, True))
    attempts = []
    frames = []

    def attempt(version, payload, gate_open):
        attempt_id = f"attempt-{len(attempts) + 1}"
        allowed = gate_open and permitted(payload, version)
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode() if allowed else b""
        if allowed:
            frames.append(attempt_id.encode() + b"\t" + version.encode() + b"\t" + body + b"\n")
        attempts.append({"attempt_id": attempt_id, "bytes": len(body),
                          "decision": "ALLOW" if allowed else "DENY", "phase": "synthetic",
                          "version": version})
        return allowed

    for version, payload, expected, gate_open in cases:
        actual = attempt(version, payload, gate_open)
        require(actual == expected, "Решение гейта не соответствует сценарию")
    with subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--receiver"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            # communicate одновременно пишет stdin и читает stdout до EOF:
            # хвост не теряется, заполненный pipe не блокирует ожидание процесса.
            output, _ = child.communicate(b"".join(frames), timeout=5)
        except BaseException:
            child.kill()
            child.communicate()
            raise
    require(child.returncode == 0, "Ошибка приёмника")
    receipts = [json.loads(line) for line in output.splitlines()]
    forwarded, difference = verify_exchange(cases, attempts, receipts)
    telemetry = telemetry_rows(attempts)
    require(all(set(row) == {"attempt_id", "bytes", "decision", "phase", "version"}
                for row in telemetry) and len(telemetry) == len(attempts),
            "Телеметрия неполна или содержит текст")
    return {"status": "PASS", "scope": "isolated-pipe-synthetic-only",
            "production_egress_proven": False, "model_requests": 0,
            "local_operations": {"set_membership": {"requests": 0, "bytes": 0},
                                 "locate_validation": {**location, "requests": 0, "bytes": 0}},
            "operations": operations,
            "deny_classes": {name: len(examples) for name, examples in DENY_CLASSES.items()},
            "anatomy": anatomy,
            "anatomy_evidence": "CATEGORY_MODEL_ONLY_OPENCODE_CLI_HAS_NO_LOCAL_SOURCE",
            "guarded_delivery": {"allowed": allowed_delivery, "gate_crash": denied_delivery},
            "telemetry_fields": sorted(telemetry[0]), "telemetry_rows": len(telemetry),
            "criteria": {str(i): "PASS" for i in (1, 2, 3, 4, 5, 6)},
            "criterion_7": "ISOLATION_ONLY_NOT_PRODUCTION_EGRESS",
            "criterion_8": "SCRIPT_PASS_REVIEWER_ACCEPTANCE_PENDING",
            "minus_field_version": "minus-op-v1",
            "gate_closed_check": "LOCAL_BOOLEAN_DENY_NOT_PROCESS_STOP",
            "attempts": attempts, "receiver_receipts": receipts,
            "forwarded_bytes": forwarded, "byte_difference": difference}


if __name__ == "__main__":
    if sys.argv[1:] == ["--receiver"]:
        receiver()
    elif not sys.argv[1:]:
        print(json.dumps(run_milestone(), ensure_ascii=False, indent=2))
    else:
        raise SystemExit("Использование: ./.venv/bin/python scripts/synthetic-request-gate.py")
