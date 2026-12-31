#!/usr/bin/env python3
"""qa-knowledge MCP — тонкий stdio-адаптер над repo-owned CLI.

Сервер не хранит копию знаний и не имеет write-инструментов. Каждый read-only
вызов записывает в телеметрию только идентификаторы, хеши, счётчики и задержку.
Протокол: MCP stdio, newline-delimited JSON-RPC 2.0.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

try:
    import slider_rag
    import slider_rag_explore
    import slider_rag_affected
    from qa_knowledge_query import build_bundle, catalog_tests, freshness, lookup_docs, search_facts
    from retrieval_telemetry import hash_query, record_retrieval, result_count, stable_source
except ModuleNotFoundError as error:  # pragma: no cover - диагностика окружения
    raise SystemExit(f"VENV BLOCKED: {error}") from error

SERVER_NAME = "qa-knowledge"
SERVER_VERSION = "1.0.0"
DEFAULT_PROTOCOL = "2025-06-18"
CHANNEL = "qa-knowledge"

_TOOL_SCHEMA_COMMON = {
    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Не более 20 нормализованных записей."},
    "session_id": {"type": "string", "pattern": "^ses_[A-Za-z0-9]+$",
                   "description": "Сессия для model-facing телеметрии; без неё используется OPENCODE_SESSION_ID."},
}

TOOLS = [
    {
        "name": "knowledge_status",
        "description": "Свежесть и доступность slider-context, slider-qa-docs и slider-autotests без обновления источников.",
        "inputSchema": {"type": "object", "properties": {"session_id": _TOOL_SCHEMA_COMMON["session_id"]}},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "qa_facts_search",
        "description": "Поиск нормализованных фактов slider-context: ID, статус, SHA кандидата, evidence, owner.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "minLength": 2},
            "limit": _TOOL_SCHEMA_COMMON["limit"],
            "session_id": _TOOL_SCHEMA_COMMON["session_id"],
        }, "required": ["query"]},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "qa_docs_lookup",
        "description": "Поиск только по принятой QA-базе slider-qa-docs; возвращает stable ID и путь, не полный текст.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "minLength": 2},
            "limit": _TOOL_SCHEMA_COMMON["limit"],
            "session_id": _TOOL_SCHEMA_COMMON["session_id"],
        }, "required": ["query"]},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "autotests_catalog",
        "description": "Каталог тестов slider-autotests по задаче/домену: test node, файл, SHA, layer без выполнения тестов.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "minLength": 2},
            "limit": _TOOL_SCHEMA_COMMON["limit"],
            "session_id": _TOOL_SCHEMA_COMMON["session_id"],
        }, "required": ["query"]},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "knowledge_bundle",
        "description": "Сборка фактов, принятых docs и тестов по task ID и фазе с общим freshness и typed gaps.",
        "inputSchema": {"type": "object", "properties": {
            "task_id": {"type": "string", "pattern": "^[0-9]{1,12}$"},
            "phase": {"type": "string", "enum": ["context-review", "testing", "stage-regression",
                                                  "analysis", "implementation", "verification"]},
            "limit": _TOOL_SCHEMA_COMMON["limit"],
            "session_id": _TOOL_SCHEMA_COMMON["session_id"],
        }, "required": ["task_id"]},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
]

TOOL_HANDLERS = {
    "rag_search": lambda args: slider_rag.retrieve("search", args),
    "rag_context": lambda args: slider_rag.retrieve("context", args),
    "knowledge_status": lambda args: {"items": [], "gaps": freshness()["gaps"], "freshness": freshness()},
    "qa_facts_search": lambda args: search_facts(args["query"], int(args.get("limit", 20))),
    "qa_docs_lookup": lambda args: lookup_docs(args["query"], int(args.get("limit", 20))),
    "autotests_catalog": lambda args: catalog_tests(args["query"], int(args.get("limit", 20))),
    "knowledge_bundle": lambda args: build_bundle(args["task_id"], args.get("phase"), int(args.get("limit", 20))),
}

for operation in ("search", "context"):
    TOOLS.append({
        "name": f"rag_{operation}",
        "description": "Поиск указателей Slider AI" if operation == "search" else "Контекст с переходами к автотестам без подтверждения прогона",
        "inputSchema": {"type": "object", "properties": {
            **slider_rag.FIELDS, "session_id": _TOOL_SCHEMA_COMMON["session_id"],
        }, "required": ["query"], "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    })


for name, module, handler, required, description in [
    ("rag_explore", slider_rag_explore, slider_rag_explore.explore, ["query"],
     "Символы, вызовы и указатели QA. В пилоте C передайте session_id своей сессии."),
    ("rag_affected", slider_rag_affected, slider_rag_affected.affected, ["base", "head"],
     "Кандидаты регресса по двум SHA редактора. В пилоте C передайте session_id. Обязательные проверки сохраняются."),
]:
    TOOL_HANDLERS[name] = handler
    TOOLS.append(dict(name=name, description=description,
                      inputSchema=dict(type="object", properties={**module.FIELDS,
                                       "session_id": _TOOL_SCHEMA_COMMON["session_id"]},
                                       required=required, additionalProperties=False),
                      annotations=dict(readOnlyHint=True, destructiveHint=False)))


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _source(name: str, arguments: dict[str, Any]) -> str:
    if name in ("rag_explore", "rag_affected"):
        return stable_source(name, _query_hash(name, arguments))
    key = arguments.get("task_id") or arguments.get("query")
    return stable_source(name, key)


def _query_hash(name: str, arguments: dict[str, Any]) -> str:
    return hash_query(name, {key: value for key, value in arguments.items() if key != "session_id"})


def rag_metrics(name, arguments, payload=None):
    if name not in ("rag_search", "rag_context", "rag_explore", "rag_affected"):
        return {}
    metrics = {"operation": name}
    if payload is not None:
        stable = {k: v for k, v in payload.items() if k != "elapsed_ms"}
        if payload.get("versions") or payload.get("freshness"):
            metrics["version"] = hash_query(stable)
        metrics.update(chars=len(slider_rag_explore.encode(payload)), reused=payload.get("reused", 0),
                       gaps=len(payload.get("gaps", [])), scip=int(bool(arguments.get("scip"))))
    return {"rag": metrics}


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if method is None:
        return None
    if method == "initialize":
        params = message.get("params") or {}
        protocol = params.get("protocolVersion") or DEFAULT_PROTOCOL
        return _result(request_id, {
            "protocolVersion": protocol,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            return _result(request_id, {
                "content": [{"type": "text", "text": f"неизвестный инструмент: {name}"}], "isError": True,
            })
        query_hash = _query_hash(name, arguments)
        source = _source(name, arguments)
        started = time.monotonic()
        try:
            payload = handler(arguments)
            record_retrieval(
                channel=CHANNEL, source=source, query_hash=query_hash,
                count=result_count(payload), started=started, session=arguments.get("session_id"),
                **rag_metrics(name, arguments, payload),
            )
            return _result(request_id, {
                "content": [{"type": "text", "text": slider_rag_explore.encode(payload)
                             if name in ("rag_explore", "rag_affected")
                             else json.dumps(payload, ensure_ascii=False, indent=2)}],
                "isError": False,
            })
        except Exception as error:  # noqa: BLE001 - ошибка возвращается клиенту
            record_retrieval(
                channel=CHANNEL, source=source, query_hash=query_hash,
                count=0, started=started, status="error", session=arguments.get("session_id"),
                **rag_metrics(name, arguments),
            )
            return _result(request_id, {
                "content": [{"type": "text", "text": f"tool error: {type(error).__name__}"}], "isError": True,
            })
    if request_id is not None:
        return _error(request_id, -32601, f"method not found: {method}")
    return None


def serve(stdin: Any = sys.stdin, stdout: Any = sys.stdout) -> None:
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            message = json.loads(raw)
        except json.JSONDecodeError as error:
            stdout.write(json.dumps(_error(None, -32700, f"parse error: {error}"), ensure_ascii=False) + "\n")
            stdout.flush()
            continue
        response = handle_message(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def main() -> int:
    serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
