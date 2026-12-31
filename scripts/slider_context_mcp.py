#!/usr/bin/env python3
"""Slider Context MCP — тонкая stdio-обёртка над существующими reader'ами.

Единый переносимый tool-plane для любого клиента (Codex, OpenCode, Claude Code).
Сервер не дублирует логику авторизации/pagination: он вызывает канонические
скрипты `context_fetch.py`, `bitrix-task-read.py`, `yandex_wiki_read.py`,
`figma_read.py` и нормализует результат в контракт slider-context-bundle.

Протокол: MCP stdio, newline-delimited JSON-RPC 2.0.
Зависимостей нет: работает на python3.12 из `.venv`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
try:
    from retrieval_telemetry import hash_query, record_retrieval, result_count, stable_source
except ModuleNotFoundError:  # загрузка через importlib в тестах
    sys.path.insert(0, str(SCRIPTS))
    from retrieval_telemetry import hash_query, record_retrieval, result_count, stable_source

DEFAULT_CONTEXT_DIR = ROOT / ".reports" / "context"
SERVER_NAME = "slider-context"
SERVER_VERSION = "1.0.0"
DEFAULT_PROTOCOL = "2025-06-18"

MANDATORY_KINDS = ("BITRIX_CARD",)
CHAT_KINDS = ("BITRIX_CHAT",)
READ_COMPLETE_STATUSES = {"RESOLVED", "MESSAGES_READ", "EVIDENCED_EMPTY", "FILES_READ", "READ_EMPTY"}


def manifest_path(task_id: int) -> Path:
    return DEFAULT_CONTEXT_DIR / str(task_id) / "manifest.json"


def load_manifest(task_id: int) -> dict[str, Any]:
    path = manifest_path(task_id)
    if not path.exists():
        raise FileNotFoundError(f"манифест не найден: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _norm_task_id(value: Any) -> Any:
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return value


def manifest_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    sources = manifest.get("sources") or []
    return {
        "schema_version": manifest.get("schema_version"),
        "task_id": _norm_task_id(manifest.get("task_id")),
        "task_url": manifest.get("task_url"),
        "generated_at": manifest.get("generated_at"),
        "source_count": len(sources),
        "sources": [
            {
                "id": s.get("id"),
                "kind": s.get("kind"),
                "status": s.get("status"),
                "channel": s.get("channel"),
                "sha256": s.get("sha256"),
                "path": s.get("path"),
                "typed_gap": s.get("typed_gap"),
                "retrieved_at": s.get("retrieved_at"),
                "last_successful_check": s.get("last_successful_check"),
            }
            for s in sources
        ],
        "changed_sources": manifest.get("changed_sources") or [],
        "gaps": manifest.get("gaps") or [],
        "coverage": manifest.get("coverage"),
    }


def _artifact_integrity(source: dict[str, Any]) -> tuple[str, str | None]:
    path, expected = source.get("path"), source.get("sha256")
    if not isinstance(path, str) or not path:
        return "UNKNOWN", "ARTIFACT_PATH_UNKNOWN"
    try:
        candidate = Path(path)
        candidate = (candidate if candidate.is_absolute() else ROOT / candidate).resolve()
        if not candidate.is_relative_to((ROOT / ".reports").resolve()):
            return "INVALID", "ARTIFACT_OUTSIDE_REPORTS"
        if not candidate.is_file():
            return "INVALID", "ARTIFACT_MISSING"
        if expected is None:
            return "UNKNOWN", "ARTIFACT_HASH_UNKNOWN"
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            return "INVALID", "ARTIFACT_HASH_INVALID"
        digest = hashlib.sha256()
        with candidate.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            return "INVALID", "ARTIFACT_HASH_MISMATCH"
    except (OSError, ValueError, RuntimeError):
        return "INVALID", "ARTIFACT_UNREADABLE"
    return "VALID", None


def _source_freshness(source: dict[str, Any], checked_at: datetime) -> str:
    if (source.get("typed_gap") or not isinstance(source.get("status"), str)
            or source["status"] not in READ_COMPLETE_STATUSES):
        return "UNKNOWN"
    try:
        timestamp = datetime.fromisoformat(source["last_successful_check"])
        if timestamp.tzinfo is None:
            return "UNKNOWN"
        age = (checked_at - timestamp).total_seconds()
        if age < 0:
            return "UNKNOWN"
        return "FRESH" if age <= 900 else "STALE"
    except (KeyError, TypeError, ValueError, OverflowError):
        return "UNKNOWN"


def validate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    unresolved: list[dict[str, Any]] = []
    present_kinds: set[str] = set()
    chat_read = False

    if manifest.get("schema_version") != 1:
        errors.append("schema_version != 1")
    task_id = manifest.get("task_id")
    if not (type(task_id) is int and task_id > 0 or
            isinstance(task_id, str) and task_id.isdigit() and int(task_id) > 0):
        errors.append("task_id отсутствует или не число")
    if not manifest.get("generated_at"):
        errors.append("generated_at отсутствует")

    sources = manifest.get("sources")
    if not isinstance(sources, list) or any(not isinstance(source, dict) for source in sources):
        errors.append("sources должен быть массивом объектов")
        sources = []
    identifiers = set()
    for source in sources:
        for field in ("id", "kind", "status", "channel"):
            if not isinstance(source.get(field), str) or not source[field]:
                errors.append(f"source: нет строкового поля {field}")
        if "retrieved_at" not in source or (source["retrieved_at"] is not None and not isinstance(source["retrieved_at"], str)):
            errors.append("source: нет корректного поля retrieved_at")
        identifier = source.get("id")
        if isinstance(identifier, str):
            if identifier in identifiers:
                errors.append("source: повторяющийся id")
            identifiers.add(identifier)
        kind = source.get("kind") if isinstance(source.get("kind"), str) else ""
        present_kinds.add(kind)
        if source.get("typed_gap"):
            unresolved.append({"id": source.get("id"), "typed_gap": source.get("typed_gap")})
        elif not isinstance(source.get("status"), str) or source["status"] not in READ_COMPLETE_STATUSES:
            unresolved.append({"id": source.get("id"), "typed_gap": "SOURCE_NOT_READ"})
        if kind in CHAT_KINDS and isinstance(source.get("status"), str) and source["status"] in READ_COMPLETE_STATUSES:
            chat_read = True

    missing_mandatory = [k for k in MANDATORY_KINDS if k not in present_kinds]
    if not chat_read:
        missing_mandatory.append("BITRIX_CHAT")

    if errors:
        verdict = "INVALID"
    elif unresolved or missing_mandatory or manifest.get("gaps"):
        verdict = "INCOMPLETE"
    else:
        verdict = "COMPLETE"

    metadata_verdict = verdict
    checked_at = datetime.now(UTC)
    checks = []
    for source in sources:
        integrity, gap = _artifact_integrity(source)
        checks.append({"id": source.get("id"), "integrity": integrity, "typed_gap": gap,
                       "freshness": _source_freshness(source, checked_at)})
    integrity = ("INVALID" if errors or any(item["integrity"] == "INVALID" for item in checks)
                 else "UNKNOWN" if not checks or any(item["integrity"] == "UNKNOWN" for item in checks)
                 else "VALID")
    coverage = manifest.get("coverage")
    coverage = coverage if isinstance(coverage, dict) else {}
    discovery, attachments = coverage.get("discovery"), coverage.get("attachments")
    partial_design = (any(source.get("kind") == "FIGMA_DESIGN" for source in sources)
                      and coverage.get("designs") != "READ")
    if (metadata_verdict != "COMPLETE" or discovery == "INCOMPLETE"
            or attachments == "NOT_READ" or partial_design):
        completeness = "INCOMPLETE"
    elif discovery == "COMPLETE" and attachments in ("READ", "EVIDENCED_EMPTY"):
        completeness = "COMPLETE"
    else:
        completeness = "UNKNOWN"
    freshness = ("STALE" if any(item["freshness"] == "STALE" for item in checks)
                 else "UNKNOWN" if not checks or any(item["freshness"] == "UNKNOWN" for item in checks)
                 else "FRESH")
    ready = integrity == "VALID" and completeness == "COMPLETE" and freshness == "FRESH"
    return {
        "verdict": "INVALID" if integrity == "INVALID" else "COMPLETE" if ready else "INCOMPLETE",
        "metadata_verdict": metadata_verdict,
        "integrity": integrity,
        "completeness": completeness,
        "freshness": freshness,
        "ready_for_use": ready,
        "checked_at": checked_at.isoformat(),
        "freshness_ttl_seconds": 900,
        "source_checks": checks,
        "errors": errors,
        "unresolved_sources": unresolved,
        "missing_mandatory": missing_mandatory,
        "present_kinds": sorted(present_kinds),
        "gaps": manifest.get("gaps") or [],
        "task_id": _norm_task_id(manifest.get("task_id")),
    }


def _stdout_objects(text: str) -> list[dict[str, Any]]:
    objects = []
    decoder = json.JSONDecoder()
    offset = 0
    while offset < len(text):
        if text[offset] == "{":
            try:
                value, end = decoder.raw_decode(text, offset)
                if isinstance(value, dict):
                    objects.append(value)
                offset = end
                continue
            except json.JSONDecodeError:
                pass
        end = text.find("\n", offset)
        offset = len(text) if end < 0 else end + 1
    return objects


def _extract_json(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        raise ValueError("пустой вывод reader'а")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        objects = _stdout_objects(text)
        if objects:
            return objects[-1]
    raise ValueError(f"не удалось разобрать JSON reader'а: {text[:200]}")


def _capture_options(scope_id, session_id):
    if scope_id is None and session_id is None:
        return {}
    if not all(isinstance(value, str) and value.strip() for value in (scope_id, session_id)):
        raise ValueError("Для сохранения нужны непустые scope_id и session_id вместе")
    return {"capture": (scope_id, session_id)}


def _receipt_fields(payload):
    return {"context_receipt": payload["context_receipt"]} if "context_receipt" in payload else {}


def _run(args: list[str], timeout: int, *, output_path: Path | None = None,
         capture: tuple[str, str] | None = None) -> dict[str, Any]:
    if capture:
        home = os.environ.get("SLIDER_CONTEXT_HOME") or str(Path.home() / ".local/state/slider-context")
        args = [*args, "--context-home", home, "--scope", capture[0], "--session-id", capture[1]]
    if output_path is not None:
        output_path.unlink(missing_ok=True)
    completed = subprocess.run(
        [sys.executable, str(SCRIPTS / args[0]), *args[1:]],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=timeout,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{args[0]} завершился с кодом {completed.returncode}: "
            f"{(completed.stderr or completed.stdout or '').strip()[:400]}"
        )
    payload = (json.loads(output_path.read_text(encoding="utf-8")) if output_path is not None
               else _extract_json(completed.stdout))
    if capture:
        receipts = [value["context_receipt"] for value in _stdout_objects(completed.stdout)
                    if isinstance(value.get("context_receipt"), dict)]
        receipt = receipts[-1] if receipts else {}
        if (not all(isinstance(receipt.get(key), str) and receipt[key] for key in ("store_id", "event_id"))
                or type(receipt.get("revision_id")) is not int or receipt["revision_id"] < 1):
            raise RuntimeError("CONTEXT_RECEIPT_MISSING: reader не подтвердил сохранение")
        payload["context_receipt"] = receipt
    return payload


def tool_context_fetch_task(task_url: str, refresh: bool = False, timeout: int = 300,
                            scope_id=None, session_id=None) -> dict[str, Any]:
    options = _capture_options(scope_id, session_id)
    if options:
        # В режиме БД источники всегда перечитываются; legacy cache не доказывает свежесть.
        result = _run(["slider_context_collect.py", str(task_url)], timeout + 30, **options)
        if not result.get("ok"):
            raise RuntimeError(f"CONTEXT_COLLECTION_INCOMPLETE: {result.get('collection_id')}")
        return result
    args = ["context_fetch.py", "fetch", str(task_url)]
    if refresh:
        args.append("--refresh")
    args += ["--timeout", str(timeout)]
    payload = _run(args, timeout + 30)
    if not payload.get("ok"):
        raise RuntimeError(f"context_fetch не собрал bundle: {payload}")
    manifest_file = Path(payload["manifest"])
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    summary = manifest_summary(manifest)
    summary["out_dir"] = payload.get("out_dir")
    summary["manifest"] = str(manifest_file)
    summary["bitrix"] = payload.get("bitrix")
    return summary


def tool_context_get_manifest(task_id: int) -> dict[str, Any]:
    return manifest_summary(load_manifest(int(task_id)))


def tool_context_validate_completeness(task_id: int) -> dict[str, Any]:
    return validate_manifest(load_manifest(int(task_id)))


def tool_bitrix_get_task(task_ref: str, timeout: int = 120, scope_id=None, session_id=None) -> dict[str, Any]:
    options = _capture_options(scope_id, session_id)
    ref = str(task_ref).strip()
    output = ROOT / ".reports" / "context" / "bitrix-granular" / f"{ref.strip('/').split('/')[-1] or 'task'}.json"
    if options:
        output = output.parent / str(uuid.uuid4()) / output.name
    output.parent.mkdir(parents=True, exist_ok=True)
    flag = "--task-id" if ref.isdigit() else "--task-url"
    payload = _run(
        ["bitrix-task-read.py", flag, ref, "--output", str(output)],
        timeout + 30,
        output_path=output,
        **options,
    )
    context = payload.get("context", payload)
    return {
        "task_id": context.get("task_id"),
        "title": context.get("title"),
        "transport": context.get("transport"),
        "chat_status": context.get("chat_status"),
        "description_chars": len(context.get("description") or ""),
        "messages_total": len(context.get("messages") or []),
        "attachments": [
            {"id": a.get("id"), "name": a.get("name"), "status": a.get("status")}
            for a in (context.get("attachments") or [])
        ],
        "links": [link.get("url") for link in (context.get("links") or []) if link.get("url")],
        "path": str(output),
        **_receipt_fields(payload),
    }


def tool_wiki_read_page(url: str, timeout: int = 60, scope_id=None, session_id=None) -> dict[str, Any]:
    options = _capture_options(scope_id, session_id)
    output = ROOT / ".reports" / "wiki" / "granular" / f"{abs(hash(url))}.json"
    if options:
        output = output.parent / str(uuid.uuid4()) / output.name
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = _run(
        ["yandex_wiki_read.py", "--mode", "resolve", "--url", str(url), "--output", str(output)],
        timeout + 30,
        output_path=output,
        **options,
    )
    context = payload.get("linked_context") or {}
    readiness = payload.get("readiness") or {}
    body = str(context.get("body") or "")
    return {
        "url": url,
        "status": "READY",
        "channel": context.get("channel") or readiness.get("channel"),
        "authenticated": context.get("authenticated", readiness.get("authenticated")),
        "title": context.get("title"),
        "body_length": len(body),
        "typed_gap": payload.get("typed_gap"),
        "recovery": payload.get("recovery") or readiness.get("recovery"),
        "path": str(output),
        **_receipt_fields(payload),
    }


def tool_figma_get_node(url: str, image: bool = False, timeout: int = 300, scope_id=None, session_id=None) -> dict[str, Any]:
    options = _capture_options(scope_id, session_id)
    out_dir = ROOT / ".reports" / "figma" / "granular" / str(uuid.uuid4())
    out_dir.mkdir(parents=True)
    args = [
        "figma_read.py",
        "properties",
        str(url),
        "--out-dir",
        str(out_dir),
        "--env-path",
        str(ROOT / ".env"),
    ]
    if image:
        args.append("--image")
    payload = _run(args, timeout + 30, **options)
    return {
        "url": url,
        "status": payload.get("status"),
        "channel": payload.get("channel"),
        "typed_gap": payload.get("typed_gap"),
        "artifacts": payload.get("artifacts"),
        **_receipt_fields(payload),
    }


def tool_figma_get_file(url: str, image: bool = True, depth: int = 0, timeout: int = 180,
                        scope_id=None, session_id=None) -> dict[str, Any]:
    """Максимум данных макета корпоративным токеном: документ, узлы, styles,
    components, variables, image-fills, комментарии, PNG. Без OAuth/приложения Figma."""
    options = _capture_options(scope_id, session_id)
    out_dir = ROOT / ".reports" / "figma" / "full"
    if options:
        out_dir = out_dir / str(uuid.uuid4())
    out_dir.mkdir(parents=True, exist_ok=True)
    args = [
        "figma_read.py",
        "full",
        str(url),
        "--out-dir",
        str(out_dir),
        "--depth",
        str(depth),
        "--env-path",
        str(ROOT / ".env"),
    ]
    if image:
        args.append("--image")
    payload = _run(args, timeout + 30, **options)
    return {
        "url": url,
        "status": payload.get("status"),
        "channel": payload.get("channel"),
        "typed_gap": None if not payload.get("typed_gaps") else payload["typed_gaps"][0].get("typed_gap"),
        "artifacts": payload.get("artifacts"),
        "summary": payload.get("summary"),
        "typed_gaps": payload.get("typed_gaps"),
        **_receipt_fields(payload),
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "slider_context_fetch_task",
        "description": "Собрать единый context bundle задачи Slider AI (Bitrix карточка+чат+вложения, Wiki, Figma) в ignored .reports/context/<id>/ и вернуть сводку manifest.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_url": {"type": "string", "description": "Канонический URL задачи или числовой ID."},
                "refresh": {"type": "boolean", "description": "Перечитать источники, игнорируя кэш.", "default": False},
                "scope_id": {"type": "string", "description": "Область БД; вместе с session_id включает сбор с квитанциями, без legacy cache."},
                "session_id": {"type": "string", "description": "Идентификатор сессии для сохранения контекста."},
            },
            "required": ["task_url"],
        },
    },
    {
        "name": "slider_context_get_manifest",
        "description": "Вернуть сохранённый manifest bundle задачи по task_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "integer"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "slider_context_validate_completeness",
        "description": "Проверить bundle: целостность файлов/хешей, полноту охвата и свежесть отдельно. COMPLETE только при подтверждении всех трёх; неизвестный охват или время проверки блокируют готовность.",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "integer"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "slider_bitrix_get_task",
        "description": "Прочитать карточку Bitrix24 (REST) и вернуть сводку: title, description, chat, вложения, ссылки.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_ref": {"type": "string", "description": "URL задачи или числовой ID."},
            },
            "required": ["task_ref"],
        },
    },
    {
        "name": "slider_wiki_read_page",
        "description": "Прочитать страницу Yandex Wiki через read-only REST reader; при неполноте вернуть typed_gap.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "slider_figma_get_node",
        "description": "Прочитать свойства узла Figma (REST) и, при запросе, скачать PNG-рендер.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Ссылка на узел Figma с node-id."},
                "image": {"type": "boolean", "default": False},
            },
            "required": ["url"],
        },
    },
    {
        "name": "slider_figma_get_file",
        "description": (
            "Максимум данных макета Figma корпоративным токеном: документ, поддерево узла, "
            "published styles, components, variables (если доступны), карта image-fills, "
            "комментарии и PNG. Отдельный OAuth/приложение Figma не требуется."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Ссылка на файл/узел Figma (с node-id для поддерева)."},
                "image": {"type": "boolean", "default": True, "description": "Скачать PNG целевого узла."},
                "depth": {"type": "integer", "default": 0, "description": "Глубина документа (0 — вся глубина, по умолчанию)."},
            },
            "required": ["url"],
        },
    },
]

for tool in TOOLS:
    if tool["name"] in {"slider_bitrix_get_task", "slider_wiki_read_page", "slider_figma_get_node", "slider_figma_get_file"}:
        tool["inputSchema"]["properties"].update({
            "scope_id": {"type": "string", "minLength": 1,
                         "description": "Область общего контекста; передать вместе с session_id для сохранения в БД."},
            "session_id": {"type": "string", "minLength": 1,
                           "description": "Сессия сохранения; требуется вместе с scope_id."},
        })


def _reader_scope(arguments):
    return {key: arguments.get(key) for key in ("scope_id", "session_id")}


TOOL_HANDLERS = {
    "slider_context_fetch_task": lambda a: tool_context_fetch_task(a["task_url"], a.get("refresh", False), **_reader_scope(a)),
    "slider_context_get_manifest": lambda a: tool_context_get_manifest(a["task_id"]),
    "slider_context_validate_completeness": lambda a: tool_context_validate_completeness(a["task_id"]),
    "slider_bitrix_get_task": lambda a: tool_bitrix_get_task(a["task_ref"], **_reader_scope(a)),
    "slider_wiki_read_page": lambda a: tool_wiki_read_page(a["url"], **_reader_scope(a)),
    "slider_figma_get_node": lambda a: tool_figma_get_node(a["url"], a.get("image", False), **_reader_scope(a)),
    "slider_figma_get_file": lambda a: tool_figma_get_file(
        a["url"], a.get("image", True), int(a.get("depth", 0)), **_reader_scope(a)
    ),
}


STORE_WRITES = {"load_skill", "collect_scope", "link_context", "record_qa_output", "expire_events", "retire_scope", "append", "link", "snapshot", "start_stage", "start_qa_stage", "checkpoint_stage", "complete_stage", "rebase_stage", "stop_stage", "start_refresh", "finish_refresh"}


def tool_store(action, arguments):
    """CLI использует общий адрес сервиса и сохраняет записи до подтверждения."""
    args = dict(arguments)
    request = {"action": action, "args": args}
    if action in STORE_WRITES:
        request["operation_id"] = args.pop("operation_id")
        request["session_id"] = args.pop("session_id")
    elif "session_id" in args:
        request["session_id"] = args.pop("session_id")
    process = subprocess.run([sys.executable, str(SCRIPTS / "slider_context_client.py")],
                             input=json.dumps(request), text=True, capture_output=True, timeout=15)
    if process.returncode:
        try:
            failure = json.loads(process.stderr)
        except ValueError:
            failure = {}
        if isinstance(failure, dict) and failure.get("error_type") == "SERVICE_STALE":
            raise RuntimeError(f"SERVICE_STALE: {failure.get('detail', '')} "
                               "Записи остаются в spool и будут доставлены после перезапуска.")
        if isinstance(failure, dict) and type(failure.get("http_status")) is int:
            code = failure.get("error_code", "HTTP_ERROR")
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z_]{0,79}", code):
                code = "HTTP_ERROR"
            action_hint = ("Повторите тот же operation_id" if failure.get("retryable") is True
                           else "Проверьте запрос и актуальную редакцию; автоматический повтор не устранит отказ")
            raise RuntimeError(f"{code} (HTTP {failure['http_status']}): {action_hint}")
        raise RuntimeError("CONTEXT_DELIVERY_FAILED: проверьте общий сервис и сохранённую очередь")
    return json.loads(process.stdout)["result"]


STORE_TOOLS = [
    ("load_skill", "Выдать полный канонический навык клиенту и сохранить серверную квитанцию выдачи для session_id. Не является подтверждением понимания навыка моделью.",
     {"skill": {"type": "string", "enum": ["figma-design-to-code"]}}, ["skill"]),
    ("diff_snapshots", "Сравнить два неизменных snapshot одной области: редакции элементов либо свидетельства связей. content_changed отличает смену содержимого от новой редакции с тем же содержимым; семантическая оценка не выполняется.",
     {"before_snapshot_id": {"type": "string"}, "after_snapshot_id": {"type": "string"},
      "entity": {"type": "string", "enum": ["items", "relations"]},
      "after": {"type": "string", "description": "next_after предыдущей страницы той же пары и entity; начало — пустая строка."},
      "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
     ["before_snapshot_id", "after_snapshot_id"]),
    ("link_context", "Явно связать две точные редакции без копирования содержания. Отдельная операция сохраняет независимое свидетельство. Цикл supersedes запрещён; contradicts симметрична.",
     {"source_revision_id": {"type": "integer", "minimum": 1}, "target_revision_id": {"type": "integer", "minimum": 1},
      "kind": {"enum": ["supersedes", "contradicts", "derived_from", "verifies", "implements", "relates_to"]},
      "provenance": {"type": "object", "description": "Основание связи, до 1 КиБ JSON UTF-8"}},
     ["source_revision_id", "target_revision_id", "kind", "provenance"]),
    ("get_relations", "Прочитать связи редакции либо замороженные свидетельства snapshot, передав ровно один идентификатор. Историческая связь не меняет содержимое редакций.",
     {"revision_id": {"type": "integer", "minimum": 1}, "snapshot_id": {"type": "string"},
      "after": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 20},
      "session_id": {"type": "string"}}, []),
    ("record_qa_output", "Сохранить заявленный результат ACTIVE-этапа и ссылки evidence атомарно. Не доказывает запуск теста или приёмку. Файлы предварительно передаются blob-каналом.",
     {"run_id": {"type": "string"}, "obligation": {"type": "string"}, "item_id": {"type": "string"},
      "payload": {"type": "object", "required": ["channel", "status", "observed_at", "candidate", "environment", "summary"],
          "properties": {"channel": {"enum": ["api", "ui", "unit", "component", "e2e", "shell", "manual", "analysis"]},
                         "status": {"enum": ["PASS", "FAIL", "BLOCKED", "OBSERVED", "NOT_RUN",
                                             "FUNCTIONAL_PASS", "READY_FOR_MERGE", "IN_PROGRESS", "OWNER_PASS"]},
                          "owner_decision_id": {"type": "integer", "minimum": 1, "description": "Для OWNER_PASS в testing: закреплённое решение владельца по рассмотренному результату. Не разрешает merge."},
                         "observed_at": {"type": "string", "description": "ISO-время наблюдения с часовым поясом"},
                         "candidate": {"type": "object", "description": "Полные source_sha/frontend_sha/backend_sha"},
                         "environment": {"type": "object"}, "summary": {"type": "string", "minLength": 1},
                          "observations": {"type": "array"}, "artifacts": {"type": "array", "maxItems": 100},
                          "failure_revision_id": {"type": "integer", "minimum": 1, "description": "Для FAIL: ревизия results (testing) или smoke (stage-regression) этого этапа и кандидата с двумя воспроизведениями по контракту баг-репорта."},
                          "visual_review": {"type": "object", "description": "Проверка по revision_id Figma: document_sha256, frame_version, scope.root_node_ids/excluded_reason и полная матрица выбранных поддеревьев"},
                          "acceptance_review": {"type": "object", "description": "Для таблицы AC в Bitrix: source_revision_id и criteria по AC. На каждый AC: oracle, checks с точным pytest nodeid и results с revision_id для chrome/yandex/edge/firefox или pytest. Для неприменимых профилей — not_applicable с закреплённым решением и UI-доказательством."}},
          "additionalProperties": False},
      "blob_hashes": {"type": "array", "maxItems": 100, "items": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}},
     ["run_id", "obligation", "item_id", "payload"]),
    ("plan_scope_collection", "Без удаления построить план очистки закрытой области. Общие источники, внешние snapshots и evidence сохраняются; ответ содержит counts и plan_hash.",
     {"scope_id": {"type": "string", "minLength": 1}}, ["scope_id"]),
    ("collect_scope", "Явно применить проверенный plan_hash очистки закрытой области: удалить её завершённые этапы, snapshots и только неиспользуемые частные элементы. Бинарные файлы и журналы сохраняются.",
     {"scope_id": {"type": "string", "minLength": 1},
      "expected_plan_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
      "reason": {"type": "string", "minLength": 1, "maxLength": 1000}},
     ["scope_id", "expected_plan_hash", "reason"]),
    ("expire_events", "Удалить тела явно перечисленных подтверждённых событий до before (ISO с часовым поясом). Неподтверждённая доставка и незавершённые этапы блокируют удаление; ссылки получают EXPIRED.",
     {"event_ids": {"type": "array", "minItems": 1, "maxItems": 1000, "items": {"type": "string", "minLength": 1}},
      "before": {"type": "string"}, "reason": {"type": "string", "minLength": 1, "maxLength": 1000}},
     ["event_ids", "before", "reason"]),
    ("retire_scope", "Закрыть область без удаления общих источников и snapshots; незавершённые этапы блокируют закрытие.",
     {"scope_id": {"type": "string"}, "expected_revision": {"type": "integer", "minimum": 0},
      "reason": {"type": "string", "minLength": 1, "maxLength": 1000}},
     ["scope_id", "expected_revision", "reason"]),
    ("start_refresh", "Зарегистрировать попытку чтения источника до обращения к провайдеру. Сеть выполняется вне транзакции.",
     {"source_id": {"type": "string", "minLength": 1}}, ["source_id"]),
    ("finish_refresh", "Сохранить результат попытки: SUCCESS, NOT_MODIFIED или FAILED. Ошибка сохраняет прежнюю редакцию и gap; устаревшая попытка отклоняется.",
     {"attempt_id": {"type": "string"}, "status": {"enum": ["SUCCESS", "NOT_MODIFIED", "FAILED"]},
      "content": {}, "provenance": {"type": "object"},
      "scopes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
      "blob_hashes": {"type": "array", "maxItems": 100, "items": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
      "gap": {"type": "string", "minLength": 1, "maxLength": 1000}}, ["attempt_id", "status"]),
    ("get_source", "Прочитать последнюю попытку, gap, время успешной проверки и свежесть источника (TTL 15 минут).",
     {"source_id": {"type": "string", "minLength": 1}}, ["source_id"]),
    ("get_delivery_health", "Прочитать состояние фоновой доставки ссылок: DISABLED, STARTING, DRAINED, BACKLOG или DEGRADED. Ошибка доставки не означает потерю context commit.",
     {}, []),
    ("stop_stage", "Зафиксировать блокировку или прерывание этапа с причиной и следующим действием.",
     {"run_id": {"type": "string"}, "status": {"type": "string", "enum": ["BLOCKED", "INTERRUPTED"]},
      "reason": {"type": "string", "minLength": 1}, "next_action": {"type": "string", "minLength": 1}},
     ["run_id", "status", "reason", "next_action"]),
    ("link", "Привязать существующий элемент к областям без копирования содержимого или новой редакции.",
     {"item_id": {"type": "string"}, "scopes": {"type": "array", "minItems": 1, "items": {"type": "string"}},
      "expected_revision": {"type": "integer", "minimum": 1}}, ["item_id", "scopes", "expected_revision"]),
    ("get_stage", "Прочитать этап, checkpoint и сохранённые ссылки evidence для продолжения работы.",
     {"run_id": {"type": "string"}}, ["run_id"]),
    ("list_stages", "Найти этапы области для восстановления сессии. Возвращает метаданные, не checkpoint; затем прочитать выбранный get_stage. Порядок ID не означает порядок времени.",
     {"scope_id": {"type": "string", "minLength": 1}, "after": {"type": "string"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["scope_id"]),
     ("rebase_stage", "Принять актуальный snapshot той же области и явно указанный QA-инвентарь; сбросить checkpoint и evidence для повторной проверки.",
      {"run_id": {"type": "string"}, "expected_snapshot_id": {"type": "string"},
       "snapshot_id": {"type": "string"}, "collection_revision_id": {"type": "integer", "minimum": 1}},
      ["run_id", "expected_snapshot_id", "snapshot_id"]),
    ("start_qa_stage", "Начать QA-этап по закреплённому инвентарю задачи и серверному профилю обязательств. Не запускает следующий этап.",
     {"snapshot_id": {"type": "string"}, "collection_revision_id": {"type": "integer", "minimum": 1},
      "phase": {"type": "string", "enum": ["context-review", "testing", "stage-regression", "delivery"]}},
     ["snapshot_id", "collection_revision_id", "phase"]),
    ("start_stage", "Начать этап на фиксированном snapshot с явными обязательствами.",
     {"snapshot_id": {"type": "string"}, "phase": {"type": "string"},
      "obligations": {"type": "array", "items": {"type": "string"}, "minItems": 1},
      "required_sources": {"type": "array", "maxItems": 100, "items": {"type": "string"}}},
     ["snapshot_id", "phase", "obligations"]),
    ("checkpoint_stage", "Сохранить checkpoint и ссылки на редакции evidence по обязательствам этапа.",
     {"run_id": {"type": "string"}, "checkpoint": {"type": "object", "required": ["next_action"]},
      "evidence": {"type": "object", "additionalProperties": {
          "type": "array", "items": {"type": "integer"}, "minItems": 1}}},
     ["run_id", "checkpoint", "evidence"]),
    ("complete_stage", "Завершить этап после проверки обязательств и неизменности snapshot; это не приёмка пользователя.",
     {"run_id": {"type": "string"}, "expected_revision": {"type": "integer", "minimum": 0}},
     ["run_id", "expected_revision"]),
    ("append", "Добавить неизменяемую редакцию контекста с происхождением и связями. Повторять с тем же operation_id.",
     {"item_id": {"type": "string"}, "content": {}, "provenance": {"type": "object"},
      "scopes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
      "blob_hashes": {"type": "array", "maxItems": 100, "items": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
      "expected_revision": {"type": "integer", "minimum": 0}},
     ["item_id", "content", "provenance", "scopes"]),
    ("snapshot", "Зафиксировать ссылки на редакции области при совпадении ожидаемой версии.",
     {"scope_id": {"type": "string"}, "expected_revision": {"type": "integer", "minimum": 0}},
     ["scope_id", "expected_revision"]),
    ("read_part", "Прочитать часть JSON-поля фиксированной редакции; объедините text всех страниц и разберите JSON.",
     {"item_id": {"type": "string"}, "revision": {"type": "integer", "minimum": 1},
      "field": {"type": "string", "enum": ["content", "provenance"]},
      "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 4096}},
     ["item_id", "revision"]),
    ("read", "Прочитать редакцию; большие поля перечислены в paged_fields и доступны через read_part.",
     {"item_id": {"type": "string"}, "revision": {"type": "integer", "minimum": 1}}, ["item_id"]),
    ("list_context", "Получить страницу ссылок: задайте ровно scope_id или snapshot_id.",
     {"scope_id": {"type": "string"}, "snapshot_id": {"type": "string"},
      "after": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, []),
    ("search", "Найти текущие редакции по текстовой фразе внутри задачи или функции.",
     {"scope_id": {"type": "string"}, "query": {"type": "string", "maxLength": 1000},
      "after": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
     ["scope_id", "query"]),
    ("get_event", "Разрешить ссылку телеметрии через идентификаторы хранилища и события.",
     {"store_id": {"type": "string"}, "event_id": {"type": "string"}}, ["store_id", "event_id"]),
]
for action, description, properties, required in STORE_TOOLS:
    writing = action in STORE_WRITES
    if writing:
        properties.update({"operation_id": {"type": "string", "minLength": 1},
                           "session_id": {"type": "string", "minLength": 1}})
        required = required + ["operation_id", "session_id"]
    elif action in {"read", "read_part", "list_context", "search", "diff_snapshots"}:
        properties["session_id"] = {"type": "string", "minLength": 1,
                                    "description": "Сессия читателя; отсутствие сохраняется как UNKNOWN."}
    name = f"slider_context_{action}"
    TOOLS.append({"name": name, "description": description,
                  "inputSchema": {"type": "object", "properties": properties,
                                  "required": required, "additionalProperties": False},
                  "annotations": {"readOnlyHint": not writing, "destructiveHint": action in {"retire_scope", "expire_events", "collect_scope"},
                                  "idempotentHint": True, "openWorldHint": False}})
    TOOL_HANDLERS[name] = lambda arguments, operation=action: tool_store(operation, arguments)


def _result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


_RETRIEVAL_SOURCE_KEYS = (
    "scope_id", "snapshot_id", "before_snapshot_id", "after_snapshot_id",
    "item_id", "revision_id", "store_id", "event_id", "task_id",
)


def _retrieval_source(name: str, arguments: dict[str, Any]) -> str:
    for key in _RETRIEVAL_SOURCE_KEYS:
        if key in arguments:
            return stable_source(name, key, arguments[key])
    return stable_source(name)


def _retrieval_query_hash(name: str, arguments: dict[str, Any]) -> str:
    return hash_query(name, {key: value for key, value in arguments.items() if key != "session_id"})


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if method is None:
        return None
    if method == "initialize":
        params = message.get("params") or {}
        protocol = params.get("protocolVersion") or DEFAULT_PROTOCOL
        return _result(
            request_id,
            {
                "protocolVersion": protocol,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )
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
            return _result(
                request_id,
                {"content": [{"type": "text", "text": f"неизвестный инструмент: {name}"}], "isError": True},
            )
        tool_meta = next((tool for tool in TOOLS if tool.get("name") == name), None)
        read_only = bool(tool_meta and (tool_meta.get("annotations") or {}).get("readOnlyHint"))
        query_hash = _retrieval_query_hash(name, arguments) if read_only else ""
        source = _retrieval_source(name, arguments) if read_only else ""
        session = arguments.get("session_id")
        started = time.monotonic()
        try:
            payload = handler(arguments)
            if read_only:
                record_retrieval(
                    channel="slider-context", source=source, query_hash=query_hash,
                    count=result_count(payload), started=started, session=session,
                )
            return _result(
                request_id,
                {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}], "isError": False},
            )
        except Exception as error:  # noqa: BLE001 - ошибка должна вернуться клиенту
            if read_only:
                record_retrieval(
                    channel="slider-context", source=source, query_hash=query_hash,
                    count=0, started=started, status="error", session=session,
                )
            return _result(
                request_id,
                {"content": [{"type": "text", "text": f"tool error: {error}"}], "isError": True},
            )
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
            stdout.write(json.dumps(_error(None, -32700, f"parse error: {error}")) + "\n")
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
