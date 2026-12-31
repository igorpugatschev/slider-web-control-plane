#!/usr/bin/env python3
"""Best-effort запись факта выборки контекста в общую телеметрию.

Хелпер передаёт в CLI только идентификаторы, хеши, счётчики и задержку.
Текст запроса, пути и содержимое записей не попадают в событие.
Ошибки записи не меняют результат самой выборки контекста.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
CLI = SCRIPTS / "agent-telemetry-retrieval.mjs"

_SESSION_RE = re.compile(r"ses_[A-Za-z0-9]+")
_SOURCE_RE = re.compile(r"[a-zA-Z0-9._:-]{1,128}")
_COUNT_KEYS = ("items", "events", "stages", "results", "relations", "entries", "snapshots", "references", "sources")


def stable_session(explicit: Any = None) -> str:
    """Вернуть сессию в формате телеметрии, не принимая произвольный текст."""
    candidate = explicit if isinstance(explicit, str) else os.environ.get("OPENCODE_SESSION_ID", "")
    if isinstance(candidate, str) and _SESSION_RE.fullmatch(candidate):
        return candidate
    return "ses_unknown"


def stable_source(*parts: Any) -> str:
    """Преобразовать идентификатор выборки в безопасный source_id."""
    raw = ":".join(str(part) for part in parts if part not in (None, ""))
    if raw and _SOURCE_RE.fullmatch(raw):
        return raw
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_query(*parts: Any) -> str:
    """Хешировать параметры выборки; исходный текст наружу не отдаётся."""
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def result_count(payload: Any) -> int:
    """Извлечь количество возвращённых записей без чтения их содержимого."""
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        for key in _COUNT_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return len(value)
        for key in ("total", "count"):
            value = payload.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return 1 if payload else 0
    return 1 if payload else 0


def record_retrieval(
    *,
    channel: str,
    source: Any,
    query_hash: str,
    count: int,
    started: float,
    status: str = "completed",
    session: Any = None,
    rag: dict | None = None,
) -> None:
    """Записать факт выборки; при сбое сохранить работу основного канала."""
    if not re.fullmatch(r"[a-f0-9]{64}", query_hash or ""):
        return
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        count = 0
    latency_ms = max(0, round((time.monotonic() - started) * 1000))
    command = [
        "node",
        str(CLI),
        "--session", stable_session(session),
        "--source-id", stable_source(source),
        "--query-hash", query_hash,
        "--result-count", str(count),
        "--latency-ms", str(latency_ms),
        "--status", status,
        "--channel", channel,
    ]
    if channel == "qa-knowledge" and rag and rag.get("operation") in (
            "rag_explore", "rag_affected", "rag_search", "rag_context"):
        command.extend(["--operation", rag["operation"]])
        if re.fullmatch(r"[a-f0-9]{64}", rag.get("version", "")):
            command.extend(["--version", rag["version"]])
        for key in ("chars", "reused", "gaps", "scip"):
            if type(rag.get(key)) is int and rag[key] >= 0:
                command.extend([f"--rag-{key}", str(rag[key])])
    try:
        subprocess.run(
            command,
            cwd=SCRIPTS.parent,
            timeout=3,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return
