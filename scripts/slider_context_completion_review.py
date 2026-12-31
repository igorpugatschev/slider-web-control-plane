"""Структурный гейт остатка scope; семантическое ревью ТЗ остаётся за Controller."""

import json

from slider_context_store import Conflict


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _index(rows):
    if not isinstance(rows, list) or not rows:
        raise Conflict("COVERAGE_INCOMPLETE: нужен непустой перечень")
    if any(not isinstance(row, dict) or not _text(row.get("id")) for row in rows):
        raise Conflict("COVERAGE_INCOMPLETE: нужен id каждой строки")
    result = {row["id"]: row for row in rows}
    if len(result) != len(rows):
        raise Conflict("COVERAGE_INCOMPLETE: дубли id")
    return result


def _require_external_blocker(row, reason):
    blocker = row.get("blocker")
    if (reason != "external_blocker" or not isinstance(blocker, dict)
            or blocker.get("kind") != "external"
            or any(not _text(blocker.get(key)) for key in ("owner", "trigger", "evidence_ref"))):
        raise Conflict("CONTINUE_INDEPENDENT_WORK: остался доступный или необоснованно не выполненный сценарий")


def validate_completion_review(review):
    if not isinstance(review, dict) or any(not _text(review.get(key)) for key in (
            "basis_ref", "semantic_review_ref")):
        raise Conflict("COVERAGE_INCOMPLETE: нужны basis и ревью полного ТЗ")
    requirements = _index(review.get("requirements"))
    scenarios = _index(review.get("scenarios"))
    scope = review.get("scope_requirement_ids")
    if (not isinstance(scope, list) or any(not _text(value) for value in scope)
            or len(set(scope)) != len(scope) or set(scope) != set(requirements)):
        raise Conflict("COVERAGE_INCOMPLETE: потеряна связь с полным scope")
    linked = set()
    for row in requirements.values():
        ids = row.get("scenario_ids")
        if (not isinstance(ids, list) or any(not _text(value) for value in ids)
                or len(set(ids)) != len(ids) or any(value not in scenarios for value in ids)):
            raise Conflict("COVERAGE_INCOMPLETE: неверные связи сценариев")
        if not ids and not _text(row.get("gap_ref")):
            raise Conflict("COVERAGE_INCOMPLETE: требование без сценария или gap")
        linked.update(ids)
    if linked != set(scenarios):
        raise Conflict("COVERAGE_INCOMPLETE: сценарий вне требований")
    reason = review.get("stop_reason")
    if reason not in {"scope_executed", "external_blocker", "user_pause"}:
        raise Conflict("COVERAGE_INCOMPLETE: нужна причина завершения")
    if reason == "user_pause" and not _text(review.get("user_pause_ref")):
        raise Conflict("COVERAGE_INCOMPLETE: пауза требует команды пользователя")
    for row in scenarios.values():
        status = row.get("status")
        if status not in {"PASS", "FAIL", "EXCLUDED", "BLOCKED", "NOT_RUN"}:
            raise Conflict("COVERAGE_INCOMPLETE: неизвестный статус сценария")
        if status in {"PASS", "FAIL", "EXCLUDED"}:
            if not _text(row.get("evidence_ref")):
                raise Conflict("COVERAGE_INCOMPLETE: статус требует evidence или решения об исключении")
        elif reason != "user_pause":
            _require_external_blocker(row, reason)
    if reason == "scope_executed" and any(not row["scenario_ids"] for row in requirements.values()):
        raise Conflict("COVERAGE_INCOMPLETE: gap не означает исполнение scope")
    if reason == "external_blocker":
        for row in requirements.values():
            if not row["scenario_ids"]:
                _require_external_blocker(row, reason)


def validate_stage_completion_review(db, run, *, stopping=False):
    contract = db.execute("SELECT contract_version FROM qa_stage_runs WHERE run_id=?",
                          (run["id"],)).fetchone()
    if contract is None or contract[0] < 3:
        return  # Исторические этапы сохраняют свой контракт, без миграции задним числом.
    checkpoint = json.loads(run["checkpoint"]) if run["checkpoint"] else {}
    review = checkpoint.get("completion_review")
    validate_completion_review(review)
    if not stopping and review["stop_reason"] != "scope_executed":
        raise Conflict("COVERAGE_INCOMPLETE: пауза или blocker не завершают исполнение")
