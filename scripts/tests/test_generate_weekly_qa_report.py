"""Контрактные проверки генератора еженедельного QA-отчёта."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "generate_weekly_qa_report", ROOT / "scripts" / "generate_weekly_qa_report.py"
)
assert SPEC and SPEC.loader
WEEKLY = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = WEEKLY
SPEC.loader.exec_module(WEEKLY)
MSK = WEEKLY.MSK


def _write_task(
    root: Path,
    task_id: str,
    *,
    verdict: str = "PASS",
    mtime: datetime | None = None,
) -> Path:
    current = root / f"qa-{task_id}" / "context-current"
    current.mkdir(parents=True, exist_ok=True)
    result = current / "executor-result.md"
    result.write_text(f"Итог: {verdict}\n\nПроверено в задаче {task_id}.\n", encoding="utf-8")
    (current / "browser-results.json").write_text(
        json.dumps(
            [
                {
                    "browser": "chrome",
                    "nodeid": f"tests/ui/test_case_{task_id}.py::test_case[chromium]",
                    "status": "passed",
                },
                {
                    "browser": "yandex",
                    "nodeid": f"tests/ui/test_case_{task_id}.py::test_case[chromium]",
                    "status": "passed",
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (current / "deployment.json").write_text(
        json.dumps(
            {
                "build_id": "01a20770-d068-739e-b44f-fd4954602692",
                "frontend_sha": "6b673532db0c34c42d09082dade21834c72df493",
                "backend_sha": "01974fa8863475fdada9650ae0f49a2e94d83e50",
                "completed_in_seconds": 580,
            }
        ),
        encoding="utf-8",
    )
    if mtime:
        stamp = mtime.timestamp()
        for path in current.iterdir():
            os.utime(path, (stamp, stamp))
    return result


def _mr(iid: int, task_id: str, merged_at: str, title: str = "") -> dict[str, object]:
    return {
        "iid": iid,
        "title": title or f"{task_id} — тестовая задача",
        "source_branch": f"t_{task_id}",
        "target_branch": "stage",
        "state": "merged",
        "merged_at": merged_at,
        "web_url": f"https://gitlab.example.internal/web/front/slider-web-editor/-/merge_requests/{iid}",
        "description": (
            "Что меняется:\nРеализован тестовый функционал.\n\n"
            "Состав коммитов:\n- abc123 — тест\n\n"
            "Как проверено:\nДва браузера.\n\n"
            "Риск и откат:\nЛокально, откат коммита.\n"
        ),
    }


def test_compute_window_is_previous_work_week_plus_weekend():
    window = WEEKLY.compute_window(date(2026, 11, 23))
    assert window.work_start == date(2026, 11, 16)
    assert window.work_end == date(2026, 11, 20)
    assert window.weekend_start == date(2026, 11, 21)
    assert window.weekend_end == date(2026, 11, 22)
    assert window.work_start_dt == datetime(2026, 11, 16, 0, 0, tzinfo=MSK)
    assert window.work_end_exclusive == datetime(2026, 11, 21, 0, 0, tzinfo=MSK)
    assert "выходные 2026-11-21 — 2026-11-22" in window.label


def test_task_id_from_branch_accepts_suffixed_and_prefixed_task_branches():
    assert WEEKLY.task_id_from_branch("t_29024_to_stage") == "29024"
    assert WEEKLY.task_id_from_branch("hotfix/t_28564") == "28564"
    assert WEEKLY.task_id_from_branch("t_28976") == "28976"
    assert WEEKLY.task_id_from_branch("stable_stage") is None
    assert WEEKLY.task_id_from_branch("prod") is None


def test_task_id_from_mr_uses_title_when_branch_is_shared():
    mr = {
        "title": "27798 fix: stabilize slide generation and smart repeat layout",
        "source_branch": "prod",
    }
    assert WEEKLY.task_id_from_mr(mr) == "27798"
    assert WEEKLY.task_id_from_mr({"title": "stable", "source_branch": "stable_stage"}) is None


def test_report_includes_task_from_shared_prod_branch(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_window(date(2026, 11, 23))
    mrs = [
        {
            "iid": 784,
            "title": "27798 fix: stabilize slide generation and smart repeat layout",
            "description": (
                "[~] Preserve authored Smart Repeat sizing and source field ownership\n\n"
                "[~] Improve template selection, media allocation, and table/chart filling\n\n"
                "[+] Add regression coverage for generation, cloning, and layout transfer"
            ),
            "source_branch": "prod",
            "target_branch": "stage",
            "state": "merged",
            "merged_at": "2026-11-18T04:17:15.985Z",
            "web_url": "https://gitlab.example.internal/web/front/slider-web-editor/-/merge_requests/784",
        }
    ]
    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=mrs,
        activity=WEEKLY.collect_activity(reports_root, window),
    )
    accepted = report.split("## FAIL / отменённые после merge")[0]
    assert "### 27798 — fix: stabilize slide generation and smart repeat layout" in accepted
    assert "27798 — 27798" not in accepted
    assert "Smart Repeat" in accepted
    assert "- **Вердикт:** PASS." in accepted


def test_report_includes_weekend_tested_task_and_excludes_reverted_and_stable(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_window(date(2026, 11, 23))
    weekend_moment = datetime(2026, 11, 22, 12, 0, tzinfo=MSK)
    work_moment = datetime(2026, 11, 19, 12, 0, tzinfo=MSK)
    _write_task(reports_root, "28976", mtime=weekend_moment)
    _write_task(reports_root, "28984", verdict="FAIL", mtime=work_moment)
    (reports_root / "context-review-queue.md").write_text(
        "| 29086 | FE | BE | RETURNED_TO_DEVELOPMENT / ON_HOLD | доработка |\n",
        encoding="utf-8",
    )

    suffixed = _mr(
        790,
        "29024",
        "2026-11-18T13:29:39.635Z",
        title="29024 — непрерывная сетка цветов в палитре",
    )
    suffixed["source_branch"] = "t_29024_to_stage"
    mrs = [
        _mr(900, "28976", "2026-11-22T10:00:00+03:00"),
        suffixed,
        _mr(800, "28984", "2026-11-20T06:51:54.897Z"),
        {
            "iid": 803,
            "title": "Revert \"Merge branch 't_28984' into 'stage'\"",
            "source_branch": "revert-800",
            "target_branch": "stage",
            "state": "merged",
            "merged_at": "2026-11-20T08:00:55.590Z",
            "description": "",
        },
        {
            "iid": 1,
            "title": "stable",
            "source_branch": "stable_stage",
            "target_branch": "stage",
            "state": "merged",
            "merged_at": "2026-11-19T10:00:00+03:00",
            "description": "",
        },
    ]

    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=mrs,
        activity=WEEKLY.collect_activity(reports_root, window),
    )
    accepted = report.split("## FAIL / отменённые после merge")[0]
    rejected = report.split("## FAIL / отменённые после merge")[1].split(
        "## Не приняты, на доработке"
    )[0]
    assert "28976" in accepted
    assert "29024" in accepted
    assert "### 29024 — непрерывная сетка цветов в палитре" in accepted
    assert "29024 — 29024" not in accepted
    assert "тестирование выполнялось в выходные" in accepted
    assert "28984" in rejected
    assert "29086" in report
    assert "merge_requests/1" not in report


def test_revert_without_artifact_is_failed_and_keeps_mr_title(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_window(date(2026, 11, 23))
    revert_title = "Revert \"Merge branch 't_28984' into 'stage'\""
    mrs = [
        _mr(800, "28984", "2026-11-20T06:51:54.897Z"),
        {
            "iid": 803,
            "title": revert_title,
            "source_branch": "revert-d5cc2211",
            "target_branch": "stage",
            "state": "merged",
            "merged_at": "2026-11-20T08:00:55.590Z",
            "description": "This reverts merge request !800",
        },
    ]
    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=mrs,
        activity=WEEKLY.collect_activity(reports_root, window),
    )
    rejected = report.split("## FAIL / отменённые после merge")[1].split(
        "## Не приняты, на доработке"
    )[0]
    assert f"### 28984 — {revert_title}" in rejected
    assert "- **Вердикт:** FAIL." in rejected
    assert "- **Вердикт:** PASS." not in rejected


def test_weekend_task_without_mr_is_listed_separately(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_window(date(2026, 11, 23))
    _write_task(
        reports_root,
        "29228",
        mtime=datetime(2026, 11, 21, 18, 0, tzinfo=MSK),
    )
    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=[],
        activity=WEEKLY.collect_activity(reports_root, window),
    )
    weekend = report.split("## Тестировались в выходные")[1]
    assert "29228" in weekend
    assert "сверх окна Пн–Пт" in weekend


def test_missing_gitlab_token_is_blocked(monkeypatch, tmp_path):
    for name in WEEKLY.TOKEN_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    with pytest.raises(RuntimeError, match="GITLAB EVIDENCE BLOCKED"):
        WEEKLY.load_gitlab_token()


def test_default_output_path_is_external():
    assert str(WEEKLY.DEFAULT_OUTPUT_DIR) == "/home/qa/Documents/slider-weekly-reports"


def test_compute_period_window_uses_explicit_dates_and_no_weekend_section():
    window = WEEKLY.compute_period_window(date(2026, 11, 2), date(2026, 11, 22))
    assert window.work_start == date(2026, 11, 2)
    assert window.work_end == date(2026, 11, 22)
    assert window.work_start_dt == datetime(2026, 11, 2, 0, 0, tzinfo=MSK)
    assert window.work_end_exclusive == datetime(2026, 11, 23, 0, 0, tzinfo=MSK)
    assert window.label == "произвольный период 2026-11-02 — 2026-11-22"
    assert window.include_weekend is False


def test_period_window_rejects_reversed_dates():
    with pytest.raises(ValueError, match="end must not be earlier than start"):
        WEEKLY.compute_period_window(date(2026, 11, 22), date(2026, 11, 2))


def test_report_for_period_filters_mr_by_merged_at_and_omits_weekend_section(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_period_window(date(2026, 11, 2), date(2026, 11, 22))
    mrs = [
        _mr(910, "28820", "2026-11-05T10:00:00+03:00"),
        _mr(911, "28821", "2026-11-24T10:00:00+03:00"),
    ]
    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=mrs,
        activity=WEEKLY.collect_activity(reports_root, window),
    )
    assert "произвольный период 2026-11-02 — 2026-11-22" in report
    assert "### 28820" in report
    assert "### 28821" not in report
    assert "Тестировались в выходные" not in report
    assert "merge_requests/911" not in report


def test_period_report_lists_unaccepted_testing_as_returned_to_development(tmp_path):
    reports_root = tmp_path / ".reports"
    window = WEEKLY.compute_period_window(date(2026, 11, 23), date(2026, 11, 27))
    task_dir = reports_root / "qa-29276"
    task_dir.mkdir(parents=True)
    final = task_dir / "controller-final-20261127.md"
    final.write_text(
        "# 29276 — итог Controller\n\n## Вердикт\n\nЗадача: **FAIL**.\n",
        encoding="utf-8",
    )
    stamp = datetime(2026, 11, 27, 14, 45, tzinfo=MSK).timestamp()
    os.utime(final, (stamp, stamp))
    context = reports_root / "context" / "29276"
    context.mkdir(parents=True)
    (context / "bitrix.json").write_text(
        json.dumps({"title": "РЕДАКТОР. Восстановление голосового помощника"}),
        encoding="utf-8",
    )
    prep_context = reports_root / "context" / "28630"
    prep_context.mkdir(parents=True)
    prep_card = prep_context / "bitrix.json"
    prep_card.write_text(
        json.dumps({"title": "РЕДАКТОР. Ошибка выравнивания"}),
        encoding="utf-8",
    )
    prep_dir = reports_root / "prep-queue-20261126"
    prep_dir.mkdir()
    prep = prep_dir / "28630-prep.md"
    prep.write_text(
        "# Подготовка 28630 — следующий кандидат (без runtime)\n\n"
        "- Deploy/runtime не выполнялись.\n",
        encoding="utf-8",
    )
    prep_stamp = datetime(2026, 11, 26, 14, 45, tzinfo=MSK).timestamp()
    os.utime(prep, (prep_stamp, prep_stamp))
    os.utime(prep_card, (prep_stamp, prep_stamp))

    report = WEEKLY.build_report(
        root=reports_root.parent,
        reports_root=reports_root,
        window=window,
        mrs=[],
        activity=WEEKLY.collect_activity(reports_root, window),
    )

    returned = report.split("## Возвращены на доработку — без MR в stage")[1]
    assert "### 29276 — РЕДАКТОР. Восстановление голосового помощника" in returned
    assert "- **Вердикт:** Возвращена на доработку." in returned
    assert "`.reports/qa-29276/controller-final-20261127.md`" in returned
    assert "Тестировались, но не приняты в stage" not in report
    prepared = report.split("## Подготовлены к тестированию — runtime не запускался")[1]
    assert "### 28630 — РЕДАКТОР. Ошибка выравнивания" in prepared
    assert "- **Вердикт:** NOT_RUN." in prepared
    assert "`.reports/prep-queue-20261126/28630-prep.md`" in prepared


def test_main_period_cli_writes_named_report(tmp_path):
    output_dir = tmp_path / "reports"
    mr_file = tmp_path / "mrs.json"
    mr_file.write_text(
        json.dumps([_mr(920, "28830", "2026-11-10T10:00:00+03:00")], ensure_ascii=False),
        encoding="utf-8",
    )
    code = WEEKLY.main(
        [
            "--start",
            "2026-11-02",
            "--end",
            "2026-11-22",
            "--reports-root",
            str(tmp_path / ".reports"),
            "--mr-file",
            str(mr_file),
            "--output-dir",
            str(output_dir),
        ]
    )
    assert code == 0
    output = output_dir / "2026-11-02_2026-11-22-period-report.md"
    assert output.exists()
    text = output.read_text(encoding="utf-8")
    assert "произвольный период 2026-11-02 — 2026-11-22" in text
    assert "### 28830" in text
    assert "Тестировались в выходные" not in text


def test_ca_bundle_prefers_environment(monkeypatch, tmp_path):
    bundle = tmp_path / "corporate-ca.pem"
    bundle.write_text("certificate", encoding="utf-8")
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    assert WEEKLY.ca_bundle_path() == str(bundle)


def test_meeting_window_tuesday_covers_previous_friday():
    window = WEEKLY.compute_meeting_window(date(2026, 11, 24), timezone.utc)
    assert window.work_start == date(2026, 11, 20)
    assert window.work_start_dt == datetime(2026, 11, 20, 16, 0, tzinfo=timezone.utc)
    assert window.work_end_exclusive == datetime(2026, 11, 24, 16, 0, tzinfo=timezone.utc)
    assert "16:00" in window.label


def test_meeting_window_midweek_covers_previous_day():
    window = WEEKLY.compute_meeting_window(date(2026, 11, 25), timezone.utc)
    assert window.work_start == date(2026, 11, 24)
    assert window.work_start_dt.hour == 16


def test_meeting_window_rejects_monday():
    with pytest.raises(ValueError, match="Monday"):
        WEEKLY.compute_meeting_window(date(2026, 11, 23), timezone.utc)


def test_main_meeting_cli_writes_named_report(tmp_path):
    output_dir = tmp_path / "reports"
    mr_file = tmp_path / "mrs.json"
    mr_file.write_text(
        json.dumps([_mr(930, "28830", "2026-11-24T15:30:00+00:00")], ensure_ascii=False),
        encoding="utf-8",
    )
    code = WEEKLY.main(
        [
            "--meeting-date",
            "2026-11-24",
            "--reports-root",
            str(tmp_path / ".reports"),
            "--mr-file",
            str(mr_file),
            "--output-dir",
            str(output_dir),
        ]
    )
    assert code == 0
    output = output_dir / "2026-11-24-meeting-report.md"
    assert output.exists()
    text = output.read_text(encoding="utf-8")
    assert "срез к митингу 16:00 2026-11-20 — 2026-11-24" in text
    assert "Тестировались в выходные" not in text
