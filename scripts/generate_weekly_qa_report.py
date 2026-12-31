#!/usr/bin/env python3
"""Отчёт по задачам QA на основе MR в stage и QA-артефактов.

Режимы: --week <понедельник> (предыдущая рабочая неделя) либо
--start YYYY-MM-DD --end YYYY-MM-DD (произвольный период, даты включительно).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORTS_ROOT = ROOT / ".reports"
DEFAULT_OUTPUT_DIR = Path("/home/qa/Documents/slider-weekly-reports")
DEFAULT_GITLAB_PROJECT_ID = 33
MSK = ZoneInfo("Europe/Moscow")
TOKEN_NAMES = ("GITLAB_TOKEN", "gitlab_token")


def ca_bundle_path() -> str | None:
    """Возвращает первый доступный CA-bundle: окружение, системный, certifi."""
    for candidate in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/cert.pem"):
        if candidate and os.path.isfile(candidate):
            return candidate
    try:
        import certifi

        return certifi.where()
    except ImportError:
        return None


VERDICTS = (
    "RETURNED_TO_DEVELOPMENT",
    "ON_HOLD",
    "NOT_RUN",
    "BLOCKED",
    "FAIL",
    "PASS",
)
QUEUE_VERDICTS = ("RETURNED_TO_DEVELOPMENT", "ON_HOLD", "NOT_RUN", "FAIL", "BLOCKED")


@dataclass(frozen=True)
class Window:
    monday: date
    work_start: date
    work_end: date
    weekend_start: date
    weekend_end: date
    work_start_dt: datetime
    work_end_exclusive: datetime
    weekend_start_dt: datetime
    weekend_end_exclusive: datetime
    label_text: str | None = None
    include_weekend: bool = True
    tzinfo: Any = MSK

    @property
    def label(self) -> str:
        if self.label_text:
            return self.label_text
        return (
            f"рабочая неделя {self.work_start.isoformat()} — {self.work_end.isoformat()}; "
            f"выходные {self.weekend_start.isoformat()} — {self.weekend_end.isoformat()} "
            "включаются только при подтверждённой testing-активности"
        )


def compute_window(report_monday: date) -> Window:
    """Вернуть окно отчёта: предыдущая Пн–Пт и следующий за ней уик-енд."""
    work_start = report_monday - timedelta(days=7)
    work_end = work_start + timedelta(days=4)
    weekend_start = work_start + timedelta(days=5)
    weekend_end = work_start + timedelta(days=6)
    return Window(
        monday=report_monday,
        work_start=work_start,
        work_end=work_end,
        weekend_start=weekend_start,
        weekend_end=weekend_end,
        work_start_dt=datetime.combine(work_start, time.min, tzinfo=MSK),
        work_end_exclusive=datetime.combine(work_end + timedelta(days=1), time.min, tzinfo=MSK),
        weekend_start_dt=datetime.combine(weekend_start, time.min, tzinfo=MSK),
        weekend_end_exclusive=datetime.combine(weekend_end + timedelta(days=1), time.min, tzinfo=MSK),
    )


def compute_period_window(start: date, end: date) -> Window:
    """Вернуть окно произвольного периода; выходные как отдельная категория не используются."""
    if end < start:
        raise ValueError("end must not be earlier than start")
    after_end = end + timedelta(days=1)
    return Window(
        monday=start,
        work_start=start,
        work_end=end,
        weekend_start=after_end,
        weekend_end=after_end,
        work_start_dt=datetime.combine(start, time.min, tzinfo=MSK),
        work_end_exclusive=datetime.combine(after_end, time.min, tzinfo=MSK),
        weekend_start_dt=datetime.combine(after_end, time.min, tzinfo=MSK),
        weekend_end_exclusive=datetime.combine(after_end, time.min, tzinfo=MSK),
        label_text=f"произвольный период {start.isoformat()} — {end.isoformat()}",
        include_weekend=False,
    )


MEETING_CUTOFF = time(16, 0)


def compute_meeting_window(meeting_date: date, tzinfo: Any | None = None) -> Window:
    """Срез к ежедневному митингу: 16:00 предыдущего дня → 16:00 дня митинга.

    Вторник покрывает период с 16:00 предыдущей пятницы, так как понедельник
    занят общим собранием компании с недельным отчётом. Границы считаются
    по локальному времени ПК.
    """
    if meeting_date.weekday() == 0:
        raise ValueError("meeting report is not defined for Monday; use --week")
    tz = tzinfo or datetime.now().astimezone().tzinfo
    start = meeting_date - timedelta(days=4 if meeting_date.weekday() == 1 else 1)
    start_dt = datetime.combine(start, MEETING_CUTOFF, tzinfo=tz)
    end_dt = datetime.combine(meeting_date, MEETING_CUTOFF, tzinfo=tz)
    return Window(
        monday=meeting_date,
        work_start=start,
        work_end=meeting_date,
        weekend_start=meeting_date,
        weekend_end=meeting_date,
        work_start_dt=start_dt,
        work_end_exclusive=end_dt,
        weekend_start_dt=end_dt,
        weekend_end_exclusive=end_dt,
        label_text=(
            f"срез к митингу 16:00 {start.isoformat()} — {meeting_date.isoformat()} "
            "(локальное время ПК)"
        ),
        include_weekend=False,
        tzinfo=tz,
    )


def load_gitlab_token() -> str:
    """Прочитать токен из окружения или локального vault, не выводя значение."""
    for name in TOKEN_NAMES:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    vault = Path.home() / ".codex" / "local-secrets.env"
    if vault.exists():
        for raw in vault.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() in TOKEN_NAMES:
                value = value.strip().strip("\"'")
                if value:
                    return value
    raise RuntimeError(
        "GITLAB EVIDENCE BLOCKED: не найден GITLAB_TOKEN в окружении или локальном vault "
        "~/.codex/local-secrets.env"
    )


def _parse_merged_at(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MSK)
    return parsed.astimezone(MSK)


def fetch_merged_merge_requests(
    project_id: int,
    window: Window,
    *,
    token: str | None = None,
    opener: Callable[[Request, int], Any] | None = None,
) -> list[dict[str, Any]]:
    """Прочитать MR, обновлённые в окне отчёта. Только read-only GitLab API."""
    secret = token or load_gitlab_token()
    base = f"https://gitlab.example.internal/api/v4/projects/{project_id}/merge_requests"
    params = {
        "state": "merged",
        "target_branch": "stage",
        "updated_after": window.work_start_dt.isoformat(),
        "per_page": 100,
        "order_by": "updated_at",
        "sort": "desc",
    }
    headers = {
        "PRIVATE-TOKEN": secret,
        "Authorization": f"Bearer {secret}",
        "Accept": "application/json",
        "User-Agent": "slider-weekly-qa-report/1.0",
    }

    def default_opener(request: Request, timeout: int) -> Any:
        cafile = ca_bundle_path()
        if cafile:
            return urlopen(
                request, timeout=timeout, context=ssl.create_default_context(cafile=cafile)
            )
        return urlopen(request, timeout=timeout)

    do_open = opener or default_opener
    result: list[dict[str, Any]] = []
    page = 1
    while True:
        query = dict(params, page=page)
        request = Request(f"{base}?{urlencode(query)}", headers=headers, method="GET")
        try:
            response = do_open(request, 30)
            if hasattr(response, "__enter__"):
                with response as opened:
                    payload = json.load(opened)
                    next_page = opened.headers.get("X-Next-Page")
            else:
                payload = response.get("payload", [])
                next_page = response.get("next_page")
        except HTTPError as error:
            if error.code in (401, 403):
                raise RuntimeError(
                    f"GITLAB EVIDENCE BLOCKED: API вернул {error.code}; проверьте доступ токена"
                ) from None
            raise RuntimeError(f"GITLAB EVIDENCE BLOCKED: API вернул {error.code}") from None
        except URLError as error:
            raise RuntimeError(f"GITLAB EVIDENCE BLOCKED: нет связи с GitLab ({error.reason})") from None
        if not isinstance(payload, list):
            raise RuntimeError("GITLAB EVIDENCE BLOCKED: неожиданный формат ответа MR")
        result.extend(payload)
        if not next_page:
            break
        page = int(next_page)
    return result


def task_id_from_branch(branch: Any) -> str | None:
    # Ветки задач могут иметь суффикс (`t_29024_to_stage`) или префикс
    # (`hotfix/t_28564`), поэтому id извлекается по вхождению `t_<цифры>`.
    match = re.search(r"(?:^|[/\-])t_(\d+)(?:[_\-]|$)", str(branch or ""))
    return match.group(1) if match else None


def task_id_from_mr(mr: dict[str, Any]) -> str | None:
    """Достать id задачи из task-ветки либо из ведущего номера в заголовке MR."""
    branch_id = task_id_from_branch(mr.get("source_branch"))
    if branch_id:
        return branch_id
    # Часть принятых задач сливается в stage из общих веток (`prod`), где
    # номер задачи есть только в заголовке MR: `27798 fix: ...`.
    match = re.match(r"^\s*(\d{4,6})(?=\s|[—–:-])", str(mr.get("title", "")))
    return match.group(1) if match else None


def task_id_from_revert(mr: dict[str, Any]) -> str | None:
    text = f"{mr.get('title', '')} {mr.get('source_branch', '')}"
    match = re.search(r"t_(\d+)", text)
    return match.group(1) if match else None


def is_revert(mr: dict[str, Any]) -> bool:
    title = str(mr.get("title", "")).lower()
    branch = str(mr.get("source_branch", ""))
    return title.startswith("revert") or branch.startswith("revert-")


def _mtime(path: Path, tzinfo: Any = MSK) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=tzinfo)
    except OSError:
        return None


def collect_activity(reports_root: Path, window: Window) -> dict[str, dict[str, bool]]:
    """Собрать task_id с QA-активностью в рабочей неделе и в выходные."""
    activity: dict[str, dict[str, bool]] = {}
    if not reports_root.exists():
        return activity

    task_paths: dict[str, list[Path]] = {}
    for task_dir in sorted(reports_root.glob("qa-*")):
        task_id = task_dir.name.removeprefix("qa-")
        if task_id.isdigit():
            task_paths.setdefault(task_id, []).extend(path for path in task_dir.rglob("*") if path.is_file())
    for context_dir in sorted((reports_root / "context").glob("*")):
        if context_dir.name.isdigit():
            task_paths.setdefault(context_dir.name, []).extend(
                path for path in context_dir.rglob("*") if path.is_file()
            )
    for run in sorted((reports_root / "slider-qa-run").glob("*.json")):
        if run.stem.isdigit():
            task_paths.setdefault(run.stem, []).append(run)
    for prep in sorted(reports_root.glob("prep-queue-*/*-prep.md")):
        task_id = prep.name.removesuffix("-prep.md")
        if task_id.isdigit():
            task_paths.setdefault(task_id, []).append(prep)

    for task_id, paths in task_paths.items():
        flags = {"work": False, "weekend": False}
        for path in paths:
            moment = _mtime(path, window.tzinfo)
            if moment is None:
                continue
            if window.work_start_dt <= moment < window.work_end_exclusive:
                flags["work"] = True
            if window.weekend_start_dt <= moment < window.weekend_end_exclusive:
                flags["weekend"] = True
            if flags["work"] and flags["weekend"]:
                break
        if flags["work"] or flags["weekend"]:
            activity[task_id] = flags
    return activity


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _section(text: str, start: str, *ends: str) -> str:
    index = text.find(start)
    if index < 0:
        return ""
    body = text[index + len(start) :]
    cuts = [pos for end in ends if (pos := body.find(end)) >= 0]
    if cuts:
        body = body[: min(cuts)]
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    return "\n".join(lines[:10])


def _short(text: str, limit: int = 420) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _primary_artifact(task_id: str, reports_root: Path) -> Path | None:
    task_dir = reports_root / f"qa-{task_id}"
    candidates = [
        *sorted(task_dir.glob("controller-final-*.md"), reverse=True),
        task_dir / "current-test-matrix.md",
        task_dir / "context-current" / "executor-result.md",
    ]
    candidates.extend(sorted(reports_root.glob(f"prep-queue-*/{task_id}-prep.md"), reverse=True))
    return next((path for path in candidates if path.is_file()), None)


def _verdict_from_artifact(artifact: Path | None) -> str | None:
    text = _read_text(artifact) if artifact else ""
    if not text:
        return None
    pattern = (
        r"(?im)^\s*(?:Задача|Итог(?:\s+testing)?|Вердикт|Результат|Статус)\s*[:\-—]?\s*"
        r"\**(RETURNED_TO_DEVELOPMENT|ON_HOLD|NOT_RUN|BLOCKED|FAIL|PASS)\**\b"
    )
    match = re.search(pattern, text[:6000])
    if match:
        return match.group(1).upper()
    for verdict in VERDICTS:
        if re.search(rf"\b{verdict}\b", text[:2000], re.I):
            return verdict
    return None


def _browser_summary(task_dir: Path) -> str | None:
    path = task_dir / "context-current" / "browser-results.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(rows, list) or not rows:
        return None
    valid = [row for row in rows if isinstance(row, dict)]
    nodes = sorted({str(row.get("nodeid", "")) for row in valid if row.get("nodeid")})
    browsers = sorted({str(row.get("browser", "")) for row in valid if row.get("browser")})
    failed = [
        f"{row.get('browser')}:{row.get('nodeid')}"
        for row in valid
        if row.get("status") not in ("passed", "PASS")
    ]
    base = f"{len(nodes)} узлов × {', '.join(browsers) or 'нет браузеров'}"
    if failed:
        return f"{base}; FAIL: {', '.join(failed[:6])}"
    return f"{base} — все passed"


def _deployment_line(task_dir: Path) -> str | None:
    path = task_dir / "context-current" / "deployment.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    build = data.get("build_id") or data.get("receipt") or "не указан"
    frontend = str(data.get("frontend_sha", ""))[:10] or "не указан"
    backend = str(data.get("backend_sha", ""))[:10] or "не указан"
    duration = data.get("completed_in_seconds") or data.get("duration_seconds")
    parts = [f"сборка `{build}`", f"FE `{frontend}`", f"BE `{backend}`"]
    if duration:
        parts.append(f"{duration} с")
    return ", ".join(parts)


def _evidence_paths(task_dir: Path, root: Path, primary: Path | None = None) -> list[str]:
    names = (
        "context-current/executor-result.md",
        "context-current/browser-results.json",
        "context-current/deployment.json",
        "context-current/handoff.md",
    )
    result = []
    if primary and primary.exists():
        result.append(f"`{primary.relative_to(root).as_posix()}`")
    for name in names:
        path = task_dir / name
        if path.exists() and path != primary:
            result.append(f"`{path.relative_to(root).as_posix()}`")
    return result


def _task_title(task_id: str, reports_root: Path, fallback: str) -> str:
    cards = [
        reports_root / f"qa-{task_id}" / "context-current" / "card-fresh.json",
        reports_root / "context" / task_id / "bitrix.json",
    ]
    cards.extend(sorted((reports_root / "context").glob(f"**/{task_id}.json"), reverse=True))
    for card in cards:
        try:
            data = json.loads(card.read_text(encoding="utf-8"))
            if str(data.get("task_id", task_id)) != task_id:
                continue
            title = str(data.get("title", "")).strip()
            if title:
                return title
        except (OSError, ValueError):
            continue
    return fallback or f"задача {task_id}"


def _task_report(
    task_id: str,
    *,
    reports_root: Path,
    root: Path,
    mr: dict[str, Any] | None = None,
    queue_note: str | None = None,
    weekend_note: bool = False,
    rejected: bool = False,
    prepared: bool = False,
) -> dict[str, str]:
    task_dir = reports_root / f"qa-{task_id}"
    description = str((mr or {}).get("description", ""))
    fallback_title = str((mr or {}).get("title", "")).strip()
    if not is_revert(mr or {}):
        fallback_title = fallback_title.replace(f"t_{task_id}", "").strip(" —-:")
        fallback_title = re.sub(
            rf"^\s*{re.escape(task_id)}(?:\s*[—–:-]\s*|\s+)", "", fallback_title
        )
    title = _task_title(task_id, reports_root, fallback_title)
    primary = _primary_artifact(task_id, reports_root)
    artifact = _read_text(primary) if primary else ""
    verdict = queue_note or _verdict_from_artifact(primary)
    if rejected and verdict in (None, "PASS", "НЕ ОПРЕДЕЛЁН"):
        verdict = "FAIL"
    if prepared:
        verdict = "NOT_RUN"
    if not verdict:
        verdict = "PASS" if mr else "НЕ ОПРЕДЕЛЁН"

    checked = _browser_summary(task_dir)
    if prepared:
        checked = "context-review и подготовка кандидата; deploy/runtime не выполнялись"
    if not checked:
        checked = _short(_section(artifact, "## Вердикт", "## "))
    if not checked:
        checked = _short(_section(artifact, "## Актуальные доказательства", "## "))
    if not checked:
        checked = _short(_section(description, "Как проверено:", "Риск и откат:")) or "нет machine-readable evidence"

    implementation = _short(_section(description, "Что меняется:", "Состав коммитов", "Как проверено:"))
    if not implementation:
        implementation = _short(_section(artifact, "Что реализовано:", "Риск", "Источники"))
    if not implementation:
        implementation = _short(description) or "не заполнено"

    risks = _short(_section(description, "Риск и откат:"))
    if not risks:
        risks = _short(_section(artifact, "Риск", "Источники")) or "не заполнено"

    evidence = _evidence_paths(task_dir, root, primary)
    if mr and mr.get("web_url"):
        evidence.append(str(mr["web_url"]))
    deployment = _deployment_line(task_dir)

    display_verdict = (
        "Возвращена на доработку"
        if "RETURNED_TO_DEVELOPMENT" in verdict or "ON_HOLD" in verdict
        else verdict
    )
    lines = [f"- **Задача:** {task_id} — {title}.", f"- **Вердикт:** {display_verdict}."]
    if weekend_note:
        lines.append("- **Особое условие:** тестирование выполнялось в выходные, задача включена сверх окна Пн–Пт.")
    if deployment:
        lines.append(f"- **Кандидат:** {deployment}.")
    lines.append(f"- **Проверенный функционал:** {_short(checked, 700)}.")
    lines.append(f"- **Что реализовано:** {implementation}.")
    lines.append(f"- **Риск/ограничение:** {risks}.")
    if evidence:
        lines.append(f"- **Evidence:** {', '.join(evidence)}.")
    return {"task_id": task_id, "title": title, "verdict": verdict, "body": "\n".join(lines)}


def _section_block(title: str, reports: Iterable[dict[str, str]], empty: str) -> list[str]:
    rows = list(reports)
    block = [f"## {title}", ""]
    if not rows:
        block += [empty, ""]
        return block
    for report in rows:
        block += [f"### {report['task_id']} — {report['title']}", "", report["body"], ""]
    return block


def render_report(
    window: Window,
    *,
    accepted: list[dict[str, str]],
    rejected: list[dict[str, str]],
    on_hold: list[dict[str, str]],
    prepared: list[dict[str, str]],
    weekend: list[dict[str, str]],
    sources: list[str],
) -> str:
    """Собрать Markdown-отчёт по принятому формату."""
    lines = [
        "# Еженедельный отчёт по задачам Битрикс",
        "",
        f"Окно выборки: **{window.label}**.",
        "",
        "Источник факта принятия: MR проекта `web/front/slider-web-editor` "
        "(GitLab project ID 33) с `target_branch=stage`, `state=merged` и `merged_at` внутри окна. "
        "Все MR в `stage` выполняет пользователь, поэтому `merged` считается признаком принятия.",
        "Служебные MR `Revert`, MR из `stable_stage` и задачи, откатанные после merge, "
        "в принятые не включаются.",
        "",
        f"Всего задач с подтверждённой QA-работой в периоде: "
        f"**{len(accepted) + len(rejected) + len(on_hold) + len(prepared)}** "
        f"(приняты — {len(accepted)}, возвращены на доработку — {len(on_hold)}, "
        f"подготовлены без runtime — {len(prepared)}, "
        f"отменены после merge — {len(rejected)}).",
        "",
        "Статусы: `PASS` — принято и проверено; «Возвращена на доработку» — задача "
        "протестирована, но не принята; `NOT_RUN` — выполнена подготовка, но runtime не запускался.",
        "",
    ]
    lines += _section_block("Принятые задачи — PASS", accepted, "В этом окне принятых задач нет.")
    lines += _section_block("FAIL / отменённые после merge", rejected, "Отменённых задач нет.")
    lines += _section_block("Возвращены на доработку — без MR в stage", on_hold, "Таких задач нет.")
    lines += _section_block(
        "Подготовлены к тестированию — runtime не запускался",
        prepared,
        "Задач, по которым выполнена только подготовка, нет.",
    )
    if window.include_weekend:
        lines += _section_block(
            "Тестировались в выходные",
            weekend,
            "Подтверждённой testing-активности в выходные нет.",
        )
    lines += ["## Источники и оговорки", ""]
    lines += [f"- {source}" for source in sources]
    lines += [
        "- Для задач, у которых нет machine-readable evidence в QA-артефактах, "
        "используется описание MR или фиксируется пробел данных.",
        "- Наличие merge в GitLab не заменяет подтверждение сборки `stage` и stage-regression.",
        "",
    ]
    return "\n".join(lines)


def _queue_rows(queue_path: Path, reports_root: Path, root: Path) -> list[dict[str, str]]:
    if not queue_path.exists():
        return []
    rows = []
    for raw in _read_text(queue_path).splitlines():
        if not raw.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in raw.strip().strip("|").split("|")]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        status = cells[3]
        if not any(token in status for token in QUEUE_VERDICTS):
            continue
        rows.append(
            _task_report(
                cells[0],
                reports_root=reports_root,
                root=root,
                queue_note=status,
                weekend_note=False,
            )
        )
    return rows


def build_report(
    *,
    root: Path,
    reports_root: Path,
    window: Window,
    mrs: list[dict[str, Any]],
    activity: dict[str, dict[str, bool]],
) -> str:
    weekend_tested = {
        task_id for task_id, flags in activity.items() if flags.get("weekend")
    }
    reverted_ids = {
        task_id
        for mr in mrs
        if is_revert(mr) and (task_id := task_id_from_revert(mr))
    }
    usable = [
        mr
        for mr in mrs
        if not is_revert(mr)
        and task_id_from_mr(mr)
        and str(mr.get("target_branch")) == "stage"
        and str(mr.get("state")) == "merged"
    ]
    accepted_mrs: dict[str, dict[str, Any]] = {}
    rejected_mrs: dict[str, dict[str, Any]] = {}
    for mr in usable:
        task_id = task_id_from_mr(mr)
        if not task_id or task_id in reverted_ids:
            continue
        merged_at = _parse_merged_at(mr.get("merged_at"))
        in_work = bool(merged_at and window.work_start_dt <= merged_at < window.work_end_exclusive)
        in_weekend = bool(merged_at and window.weekend_start_dt <= merged_at < window.weekend_end_exclusive)
        if in_work or (in_weekend and task_id in weekend_tested):
            accepted_mrs[task_id] = mr
    for mr in mrs:
        if not is_revert(mr):
            continue
        task_id = task_id_from_revert(mr)
        if task_id and task_id not in accepted_mrs:
            rejected_mrs[task_id] = mr

    accepted = [
        _task_report(
            task_id,
            reports_root=reports_root,
            root=root,
            mr=mr,
            weekend_note=task_id in weekend_tested,
        )
        for task_id, mr in sorted(accepted_mrs.items())
    ]
    rejected = [
        _task_report(task_id, reports_root=reports_root, root=root, mr=mr, rejected=True)
        for task_id, mr in sorted(rejected_mrs.items())
    ]
    on_hold = _queue_rows(reports_root / "context-review-queue.md", reports_root, root)
    covered = {item["task_id"] for item in accepted + rejected + on_hold}
    worked = {
        task_id
        for task_id, flags in activity.items()
        if flags.get("work") and task_id not in covered
    }
    returned_after_testing = [
        _task_report(
            task_id,
            reports_root=reports_root,
            root=root,
            queue_note="RETURNED_TO_DEVELOPMENT / ON_HOLD",
        )
        for task_id in sorted(worked)
        if (reports_root / f"qa-{task_id}").is_dir()
    ]
    tested_ids = {item["task_id"] for item in returned_after_testing}
    on_hold.extend(returned_after_testing)
    prepared = [
        _task_report(task_id, reports_root=reports_root, root=root, prepared=True)
        for task_id in sorted(worked - tested_ids)
    ]
    covered.update(tested_ids)
    covered.update(item["task_id"] for item in prepared)
    weekend = [
        _task_report(task_id, reports_root=reports_root, root=root, weekend_note=True)
        for task_id in sorted(weekend_tested)
        if task_id not in covered
    ]
    sources = [
        "GitLab MCP/REST, проект `web/front/slider-web-editor` (ID 33): "
        "`list_merge_requests` с `state=merged`, `target_branch=stage`, merged_at в окне.",
        "Bitrix REST карточки и QA-артефакты в ignored `.reports/`.",
    ]
    if window.include_weekend:
        sources.append(
            "Testing-активность в выходные определяется по mtime файлов `.reports/qa-<id>/`; "
            "при отсутствии артефактов выходные не включаются."
        )
    return render_report(
        window,
        accepted=accepted,
        rejected=rejected,
        on_hold=on_hold,
        prepared=prepared,
        weekend=weekend,
        sources=sources,
    )


def _load_mr_file(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RuntimeError(f"Не удалось прочитать --mr-file: {path}") from error
    if not isinstance(data, list):
        raise RuntimeError("--mr-file должен содержать JSON-массив MR")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week", help="понедельник отчёта в формате YYYY-MM-DD")
    parser.add_argument("--start", help="начало произвольного периода YYYY-MM-DD (включительно)")
    parser.add_argument("--end", help="конец произвольного периода YYYY-MM-DD (включительно)")
    parser.add_argument(
        "--meeting-date",
        help="дата митинга (вторник–пятница); срез 16:00 предыдущего дня → 16:00 этой даты",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--reports-root", type=Path, default=DEFAULT_REPORTS_ROOT)
    parser.add_argument("--mr-file", type=Path, help="готовый JSON MR для офлайн-проверки")
    parser.add_argument("--gitlab-project-id", type=int, default=DEFAULT_GITLAB_PROJECT_ID)
    parser.add_argument("--dry-run", action="store_true", help="не записывать файл, вывести отчёт")
    args = parser.parse_args(argv)

    modes = sum(
        bool(value) for value in (args.week, args.start or args.end, args.meeting_date)
    )
    if modes > 1:
        parser.error("нельзя совмещать --week, --start/--end и --meeting-date")

    if args.meeting_date:
        try:
            meeting_date = date.fromisoformat(args.meeting_date)
        except ValueError:
            parser.error("--meeting-date должен быть датой YYYY-MM-DD")
        if meeting_date.weekday() == 0:
            parser.error("для понедельника используйте --week: это недельный отчёт")
        window = compute_meeting_window(meeting_date)
        output_stem = f"{meeting_date.isoformat()}-meeting-report.md"
    elif args.start or args.end:
        if not (args.start and args.end):
            parser.error("для произвольного периода нужны оба флага: --start и --end")
        try:
            period_start = date.fromisoformat(args.start)
            period_end = date.fromisoformat(args.end)
        except ValueError:
            parser.error("--start и --end должны быть датами YYYY-MM-DD")
        if period_end < period_start:
            parser.error("--end не может быть раньше --start")
        window = compute_period_window(period_start, period_end)
        output_stem = f"{period_start.isoformat()}_{period_end.isoformat()}-period-report.md"
    else:
        if args.week:
            try:
                report_monday = date.fromisoformat(args.week)
            except ValueError:
                parser.error("--week должен быть датой YYYY-MM-DD")
            if report_monday.weekday() != 0:
                parser.error("--week должен быть понедельником")
        else:
            today = datetime.now(MSK).date()
            report_monday = today - timedelta(days=today.weekday())
        window = compute_window(report_monday)
        output_stem = f"{report_monday.isoformat()}-weekly-report.md"
    reports_root = args.reports_root.resolve()
    try:
        if args.mr_file:
            mrs = _load_mr_file(args.mr_file.resolve())
        else:
            mrs = fetch_merged_merge_requests(args.gitlab_project_id, window)
        report = build_report(
            root=ROOT,
            reports_root=reports_root,
            window=window,
            mrs=mrs,
            activity=collect_activity(reports_root, window),
        )
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2

    output = args.output_dir.resolve() / output_stem
    if args.dry_run:
        print(f"DRY RUN: {output}")
        print(report)
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8")
    print(f"WEEKLY REPORT: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
