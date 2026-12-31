#!/usr/bin/env python3
"""Lightweight QA memory store for Slider AI QA process.

The store is intentionally simple: JSONL records in
docs/slider-ai/slider-autotests/qa/memory/entries.jsonl plus Markdown files for
human-readable stable memory. It is a
low-resource QA memory layer for rules, scenarios, decisions, known issues, and
reusable QA observations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = Path(__file__).resolve().parent
try:
    from retrieval_telemetry import hash_query, record_retrieval, stable_source
except ModuleNotFoundError:  # загрузка через importlib в тестах
    sys.path.insert(0, str(SCRIPTS))
    from retrieval_telemetry import hash_query, record_retrieval, stable_source

DEFAULT_STORE = ROOT / "docs" / "slider-ai" / "slider-autotests" / "qa" / "memory" / "entries.jsonl"

ALLOWED_TYPES = {"atom", "scenario", "decision", "persona", "known_issue", "workflow"}

SECRET_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.I), "Bearer <redacted>"),
    (re.compile(r"eyJ[A-Za-z0-9._-]+"), "<jwt>"),
    (re.compile(r"([?&](?:token|password|cookie|authorization)=)[^&\s]+", re.I), r"\1<redacted>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
]

# QA memory хранит повторно применимые правила процесса, а не истину о продукте
# или результат конкретного запуска. Метки с двоеточием/равенством отличают
# конкретное значение от допустимого обсуждения самого процесса.
FORBIDDEN_PRODUCT_TRUTH_PATTERNS = [
    re.compile(r"\bproduct[_ -]?oracle\s*[:=]", re.I),
    re.compile(r"\bexpected[_ -]?result\s*[:=]", re.I),
    re.compile(r"\btask[_ -]?test[_ -]?data\s*[:=]", re.I),
    re.compile(r"\bruntime[_ -]?verdict\s*[:=]", re.I),
    re.compile(r"\bproduct[_ -]?verdict\s*[:=]", re.I),
    re.compile(r"\bожидаем(?:ый|ого)\s+результат(?:а)?\s*[:=]", re.I),
    re.compile(r"\bданные\s+задачи\s*[:=]", re.I),
    re.compile(r"\bвердикт\s+(?:рантайма|продукта)\s*[:=]", re.I),
    re.compile(
        r"\b(?:для\s+)?(?:задач[аиу]|task)\s*(?:№|#)?\s*\d+\b"
        r"(?=[\s\S]{0,160}\b(?:долж(?:ен|на|но|ны)\b|"
        r"olddev\s+(?:pass|fail|blocked|approved)\b))",
        re.I,
    ),
]
TASK_REFERENCE_PATTERN = re.compile(
    r"(?:\b(?:задач[аиуеой]|task)\s*(?:№|#|:)?\s*\d{4,}\b|\b\d{5,}\b)",
    re.I,
)
PRODUCT_ORACLE_PATTERN = re.compile(
    r"(?:\b(?:undo|redo|button|title|editor|presentation|api|payload)\b"
    r"[\s\S]{0,120}\b(?:restore(?:s|d)?|return(?:s|ed)?|show(?:s|ed)?|"
    r"hide(?:s|den)?|save(?:s|d)?|load(?:s|ed)?|open(?:s|ed)?|"
    r"close(?:s|d)?|update(?:s|d)?|create(?:s|d)?|delete(?:s|d)?)\b|"
    r"\b(?:кнопк[аиу]|заголовок|редактор|презентаци[яию]|ответ API|payload)\b"
    r"[\s\S]{0,120}\b(?:восстанавливается|возвращается|отображается|скрывается|"
    r"сохраняется|загружается|открывается|закрывается|обновляется|создаётся|"
    r"удаляется)\b)",
    re.I,
)

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-я0-9_/-]{2,}")


@dataclass(frozen=True)
class Entry:
    entry_id: str
    entry_type: str
    title: str
    body: str
    tags: list[str]
    source: str
    created_at: str
    detector: dict | None = None
    coverage: list[dict] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict) -> "Entry":
        return cls(
            entry_id=str(data.get("id", "")),
            entry_type=str(data.get("type", "")),
            title=str(data.get("title", "")),
            body=str(data.get("body", "")),
            tags=[str(tag) for tag in data.get("tags", [])],
            source=str(data.get("source", "")),
            created_at=str(data.get("created_at", "")),
            detector=data.get("detector"),
            coverage=list(data.get("coverage", [])),
        )

    def to_dict(self) -> dict:
        data = {
            "id": self.entry_id,
            "type": self.entry_type,
            "title": self.title,
            "body": self.body,
            "tags": self.tags,
            "source": self.source,
            "created_at": self.created_at,
        }
        if self.detector is not None:
            data["detector"] = self.detector
        if self.coverage:
            data["coverage"] = self.coverage
        return data


def redact(value: str) -> str:
    redacted = value
    for pattern, replacement in SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def validate_reusable_process_knowledge(
    title: str,
    body: str,
    source: str,
    tags: str,
) -> None:
    """Reject concrete product truth that belongs to run evidence or QA docs."""

    combined = "\n".join((title, body, source, tags))
    permanent_content = "\n".join((title, body, source, tags))
    if (
        TASK_REFERENCE_PATTERN.search(permanent_content)
        or PRODUCT_ORACLE_PATTERN.search(permanent_content)
        or any(pattern.search(combined) for pattern in FORBIDDEN_PRODUCT_TRUTH_PATTERNS)
    ):
        raise SystemExit(
            "QA memory принимает только reusable process knowledge; "
            "product oracle, expected result, task test data и runtime verdict "
            "хранятся в run evidence или принятой QA-документации. Task ID и "
            "task provenance в постоянной QA memory запрещены."
        )


def tokenize(value: str) -> set[str]:
    return {token.lower() for token in TOKEN_RE.findall(value)}


def normalize_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    return sorted({tag.strip().lower() for tag in raw.split(",") if tag.strip()})


def read_body(args: argparse.Namespace) -> str:
    if args.body_file:
        return Path(args.body_file).read_text(encoding="utf-8")
    if args.body:
        return args.body
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("Provide --body, --body-file, or stdin.")


DETECTOR_KEYS = {"format", "all", "any", "none"}
PREDICATE_KEYS = {"path", "regex"}
PATH_TOKEN = re.compile(r"\.([A-Za-z_][\w-]*)|\[(\*|\d+)\]")


class DetectorError(ValueError):
    """Нарушение контракта детектора или его покрытия."""


def path_tokens(path: str) -> list[str | int | None]:
    if not path.startswith("$"):
        raise DetectorError("path должен начинаться с $")
    tokens: list[str | int | None] = []
    rest = path[1:]
    while rest:
        match = PATH_TOKEN.match(rest)
        if not match:
            raise DetectorError(f"неподдерживаемый path: {path}")
        tokens.append(match.group(1) if match.group(1) is not None
                      else None if match.group(2) == "*" else int(match.group(2)))
        rest = rest[match.end():]
    return tokens


def walk_path(value, tokens: list[str | int | None]) -> list:
    values = [value]
    for token in tokens:
        found = []
        for item in values:
            if token is None:
                if isinstance(item, list):
                    found.extend(item)
                elif isinstance(item, dict):
                    found.extend(item.values())
            elif isinstance(token, int):
                if isinstance(item, list) and -len(item) <= token < len(item):
                    found.append(item[token])
            elif isinstance(item, dict) and token in item:
                found.append(item[token])
        values = found
    return values


def validate_detector(detector: dict | None, coverage: list[dict], base_dir: Path) -> None:
    """Записи без detector не получают coverage; проверки консервативны."""
    if detector is None:
        if coverage:
            raise DetectorError("coverage без detector")
        return
    if not isinstance(detector, dict) or set(detector) - DETECTOR_KEYS:
        raise DetectorError("detector допускает только format, all, any, none")
    fmt = detector.get("format", "json")
    if fmt not in {"json", "text"}:
        raise DetectorError("format: json или text")
    groups = {key: detector.get(key, []) for key in ("all", "any", "none")}
    if not groups["all"] and not groups["any"]:
        raise DetectorError("нужен хотя бы один предикат all или any")
    for key, predicates in groups.items():
        if not isinstance(predicates, list):
            raise DetectorError(f"{key} должен быть списком")
        for predicate in predicates:
            if not isinstance(predicate, dict) or set(predicate) - PREDICATE_KEYS:
                raise DetectorError("предикат допускает только path и regex")
            if not predicate.get("regex"):
                raise DetectorError("у предиката нет regex")
            try:
                re.compile(predicate["regex"])
            except re.error as error:
                raise DetectorError(f"ошибка regex: {error}") from error
            if fmt == "json":
                path_tokens(predicate.get("path", ""))
            elif "path" in predicate:
                raise DetectorError("text-предикат не использует path")
    if not isinstance(coverage, list) or not coverage:
        raise DetectorError("detector требует coverage")
    expected = set()
    for case in coverage:
        if not isinstance(case, dict) or set(case) != {"case", "input", "expect", "sha256"}:
            raise DetectorError("coverage: case, input, expect, sha256")
        if case["expect"] not in {"match", "no_match"}:
            raise DetectorError("expect: match или no_match")
        expected.add(case["expect"])
        relative = Path(case["input"])
        if relative.is_absolute() or ".." in relative.parts:
            raise DetectorError("input должен быть относительным путём без ..")
        path = base_dir / relative
        if not path.is_file():
            raise DetectorError(f"нет входного файла {relative}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise DetectorError(f"не совпадает sha256 {relative}")
    if expected != {"match", "no_match"}:
        raise DetectorError("coverage требует положительный и отрицательный случаи")


def predicate_evidence(predicate: dict, document, fmt: str) -> list[dict]:
    pattern = re.compile(predicate["regex"])
    if fmt == "text":
        return [dict(line=number, value=line) for number, line in enumerate(document.splitlines(), 1)
                if pattern.search(line)]
    evidence = []
    for value in walk_path(document, path_tokens(predicate["path"])):
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if pattern.search(text):
            evidence.append(dict(path=predicate["path"], value=text[:200]))
    return evidence


def detector_match(detector: dict, document) -> tuple[bool, list[dict]]:
    fmt = detector.get("format", "json")
    groups = {key: detector.get(key, []) for key in ("all", "any", "none")}
    evidence = []
    for predicate in groups["all"]:
        found = predicate_evidence(predicate, document, fmt)
        if not found:
            return False, []
        evidence.extend(found)
    if groups["any"]:
        found = [item for predicate in groups["any"]
                 for item in predicate_evidence(predicate, document, fmt)]
        if not found:
            return False, []
        evidence.extend(found)
    for predicate in groups["none"]:
        if predicate_evidence(predicate, document, fmt):
            return False, []
    return True, evidence[:20]


def read_case(path: Path, fmt: str):
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if fmt == "json" else text


def evaluate_entry(entry: Entry, base_dir: Path) -> dict:
    if not entry.detector:
        raise DetectorError(f"{entry.entry_id}: нет detector")
    counts = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
    cases = []
    for case in entry.coverage:
        path = base_dir / case["input"]
        matched, evidence = detector_match(
            entry.detector, read_case(path, entry.detector.get("format", "json")))
        expected = case["expect"] == "match"
        counts[{(True, True): "tp", (True, False): "fn",
                (False, True): "fp", (False, False): "tn"}[(expected, matched)]] += 1
        cases.append(dict(case=case["case"], input=case["input"], expect=case["expect"],
                          matched=matched, evidence=evidence))
    status = "COVERED" if counts["tp"] and counts["tn"] and not counts["fp"] and not counts["fn"] else "NOT_COVERED"
    return dict(id=entry.entry_id, status=status, counts=counts, cases=cases)


def load_entries(store: Path) -> list[Entry]:
    if not store.exists():
        return []
    entries: list[Entry] = []
    for line in store.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = Entry.from_dict(json.loads(line))
        try:
            validate_reusable_process_knowledge(
                entry.title,
                entry.body,
                entry.source,
                ",".join(entry.tags),
            )
        except SystemExit as error:
            raise SystemExit(
                "Permanent QA memory содержит запрещённые данные в записи "
                f"{entry.entry_id or '<без id>'}. Удалите task/product evidence "
                "из permanent store перед повторным чтением."
            ) from error
        try:
            validate_detector(entry.detector, entry.coverage, store.parent)
        except DetectorError as error:
            raise SystemExit(
                f"Некорректный detector в записи {entry.entry_id or '<без id>'}: {error}"
            ) from error
        entries.append(entry)
    return entries


def write_entries(store: Path, entries: Iterable[Entry]) -> None:
    """Reject programmatic writes to the permanent QA memory store."""

    raise SystemExit(
        "Программная запись в permanent QA memory отключена. "
        "Используйте reviewed Git change после Skill Review."
    )


def next_id(entries: list[Entry], entry_type: str) -> str:
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    prefix = f"{entry_type}-{today}-"
    max_num = 0
    for entry in entries:
        if entry.entry_id.startswith(prefix):
            try:
                max_num = max(max_num, int(entry.entry_id.rsplit("-", 1)[1]))
            except ValueError:
                continue
    return f"{prefix}{max_num + 1:03d}"


def score_entry(entry: Entry, query_tokens: set[str]) -> int:
    haystack = tokenize(" ".join([entry.title, entry.body, " ".join(entry.tags), entry.entry_type]))
    overlap = query_tokens & haystack
    tag_bonus = len(query_tokens & set(entry.tags)) * 3
    title_bonus = len(query_tokens & tokenize(entry.title)) * 2
    return len(overlap) + tag_bonus + title_bonus


def add_entry(args: argparse.Namespace) -> int:
    entry_type = args.type
    if entry_type not in ALLOWED_TYPES:
        raise SystemExit(f"Unsupported type: {entry_type}. Allowed: {', '.join(sorted(ALLOWED_TYPES))}")

    raw_body = read_body(args).strip()
    raw_title = args.title.strip()
    raw_source = (args.source or "").strip()
    validate_reusable_process_knowledge(raw_title, raw_body, raw_source, args.tags or "")
    if not raw_title or not raw_body:
        raise SystemExit("Both --title and body are required.")
    raise SystemExit(
        "Прямая free-form запись в permanent QA memory отключена. "
        "Подготовьте task-neutral process proposal в .reports/skill-review/, "
        "затем перенесите его в memory только как reviewed Git change."
    )


def _record_memory_retrieval(args: argparse.Namespace, started: float, count: int) -> None:
    record_retrieval(
        channel="other",
        source=stable_source("qa-memory", getattr(args, "command", "")),
        query_hash=hash_query(
            "qa-memory", args.query, getattr(args, "limit", None),
            getattr(args, "format", None), getattr(args, "max_chars", None),
        ),
        count=count,
        started=started,
    )


def search_entries(args: argparse.Namespace) -> int:
    started = time.monotonic()
    entries = load_entries(Path(args.store))
    query_tokens = tokenize(args.query)
    if not query_tokens:
        raise SystemExit("Search query is empty.")

    scored = [(score_entry(entry, query_tokens), entry) for entry in entries]
    ranked = [(score, entry) for score, entry in scored if score > 0]
    ranked.sort(key=lambda item: (-item[0], item[1].created_at, item[1].entry_id))

    if args.format == "json":
        payload = [entry.to_dict() | {"score": score} for score, entry in ranked[: args.limit]]
        _record_memory_retrieval(args, started, len(payload))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not ranked:
        _record_memory_retrieval(args, started, 0)
        print("No matching QA memory entries.")
        return 0

    for score, entry in ranked[: args.limit]:
        print(f"## {entry.entry_id} [{entry.entry_type}] score={score}")
        print(f"Title: {entry.title}")
        if entry.tags:
            print(f"Tags: {', '.join(entry.tags)}")
        if entry.source:
            print(f"Source: {entry.source}")
        print(f"Created: {entry.created_at}")
        print(entry.body.strip())
        print()
    _record_memory_retrieval(args, started, len(ranked[: args.limit]))
    return 0


def context_entries(args: argparse.Namespace) -> int:
    started = time.monotonic()
    entries = load_entries(Path(args.store))
    query_tokens = tokenize(args.query)
    ranked = [(score_entry(entry, query_tokens), entry) for entry in entries]
    ranked = [(score, entry) for score, entry in ranked if score > 0]
    ranked.sort(key=lambda item: (-item[0], item[1].created_at, item[1].entry_id))

    print("# QA Memory Context")
    print()
    if not ranked:
        _record_memory_retrieval(args, started, 0)
        print("- No matching entries.")
        return 0

    for score, entry in ranked[: args.limit]:
        body = " ".join(entry.body.split())
        if len(body) > args.max_chars:
            body = body[: args.max_chars - 3].rstrip() + "..."
        tags = f" tags={','.join(entry.tags)}" if entry.tags else ""
        print(f"- `{entry.entry_id}` [{entry.entry_type}] score={score}{tags}: {entry.title} — {body}")
    _record_memory_retrieval(args, started, len(ranked[: args.limit]))
    return 0


def detect_entries(args: argparse.Namespace) -> int:
    store = Path(args.store)
    selected = [entry for entry in load_entries(store)
                if entry.detector and (not args.id or entry.entry_id == args.id)]
    if args.id and not selected:
        raise SystemExit("Запись с detector не найдена")
    results = [evaluate_entry(entry, store.parent) for entry in selected]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(result["status"] == "COVERED" for result in results) else 1


def recheck_entry(args: argparse.Namespace) -> int:
    store = Path(args.store)
    entry = next((item for item in load_entries(store) if item.entry_id == args.id), None)
    if not entry or not entry.detector:
        raise SystemExit("Запись с detector не найдена")
    coverage = evaluate_entry(entry, store.parent)
    input_path = Path(args.input)
    matched, evidence = detector_match(
        entry.detector, read_case(input_path, entry.detector.get("format", "json")))
    if coverage["status"] != "COVERED":
        status = "DETECTOR_DRIFT"
    elif matched:
        status = "STILL_PRESENT"
    else:
        status = "FIXED_CANDIDATE"
    print(json.dumps(dict(id=args.id, status=status, input=str(input_path),
                          evidence=evidence, coverage=coverage["counts"]),
                     ensure_ascii=False, indent=2))
    return 0 if status == "FIXED_CANDIDATE" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Slider AI QA memory helper")
    parser.add_argument("--store", default=str(DEFAULT_STORE), help="Path to JSONL memory store")

    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser(
        "add",
        help="Reject direct permanent writes and explain the reviewed workflow",
    )
    add_parser.add_argument("--type", required=True, choices=sorted(ALLOWED_TYPES))
    add_parser.add_argument("--title", required=True)
    add_parser.add_argument("--tags", default="")
    add_parser.add_argument("--source", default="")
    add_parser.add_argument("--body")
    add_parser.add_argument("--body-file")
    add_parser.set_defaults(func=add_entry)

    search_parser = subparsers.add_parser("search", help="Search memory entries")
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=int, default=5)
    search_parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    search_parser.set_defaults(func=search_entries)

    context_parser = subparsers.add_parser("context", help="Print compact context bullets")
    context_parser.add_argument("query")
    context_parser.add_argument("--limit", type=int, default=5)
    context_parser.add_argument("--max-chars", type=int, default=320)
    context_parser.set_defaults(func=context_entries)

    detect_parser = subparsers.add_parser("detect", help="Evaluate detector coverage and evidence")
    detect_parser.add_argument("--id")
    detect_parser.set_defaults(func=detect_entries)

    recheck_parser = subparsers.add_parser("recheck", help="Re-run a detector on post-fix input")
    recheck_parser.add_argument("--id", required=True)
    recheck_parser.add_argument("--input", required=True)
    recheck_parser.set_defaults(func=recheck_entry)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
