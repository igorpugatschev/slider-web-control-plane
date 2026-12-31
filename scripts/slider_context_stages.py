"""Атомарные обязательства этапа; завершение не является пользовательской приёмкой."""

import json
import re
import uuid

from slider_context_store import Conflict, encode, now


SCHEMA = """
CREATE TABLE IF NOT EXISTS stage_runs (
    id TEXT PRIMARY KEY, snapshot_id TEXT NOT NULL REFERENCES snapshots(id),
    phase TEXT NOT NULL, obligations TEXT NOT NULL, status TEXT NOT NULL,
    checkpoint TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stage_evidence (
    run_id TEXT NOT NULL REFERENCES stage_runs(id), obligation TEXT NOT NULL,
    revision_id INTEGER NOT NULL REFERENCES revisions(id),
    PRIMARY KEY(run_id, obligation, revision_id)
);
CREATE TABLE IF NOT EXISTS stage_sources (
    run_id TEXT NOT NULL REFERENCES stage_runs(id),
    source_id TEXT NOT NULL REFERENCES sources(id),
    PRIMARY KEY(run_id, source_id)
);
"""


def is_card_scope(scope_id):
    return re.fullmatch(r"task:slider-ai:[0-9]+", scope_id) is not None


def claim_card_stage(db, run_id, scope_id):
    if not is_card_scope(scope_id):
        return
    # Старый ACTIVE без владельца занимает очередь лишь при возобновлении.
    # Выбор владельца и изменение этапа входят в одну транзакцию Store.mutate.
    owner = db.execute("""
        SELECT r.id, r.phase, s.scope_id FROM metadata AS m
        JOIN stage_runs AS r ON r.id=m.value
        JOIN snapshots AS s ON s.id=r.snapshot_id
        WHERE m.key='active_bitrix_stage' AND r.status='ACTIVE'
    """).fetchone()
    if owner:
        if owner["id"] != run_id:
            code = "QA_STAGE_ALREADY_ACTIVE" if owner["scope_id"] == scope_id else "QA_CARD_ALREADY_ACTIVE"
            raise Conflict(f"{code}: {owner['scope_id']} {owner['phase']} {owner['id']}")
        return
    db.execute("INSERT OR REPLACE INTO metadata (key, value) VALUES ('active_bitrix_stage', ?)", (run_id,))


def start_stage(db, snapshot_id, phase, obligations, required_sources=None):
    if not isinstance(phase, str) or not phase.strip():
        raise ValueError("Нужен этап")
    if not isinstance(obligations, list) or not obligations or any(
            not isinstance(value, str) or not value.strip() for value in obligations):
        raise ValueError("Нужны явные обязательства этапа")
    snapshot = db.execute("SELECT scope_id FROM snapshots WHERE id=?", (snapshot_id,)).fetchone()
    if snapshot is None:
        raise KeyError(snapshot_id)
    from slider_context_lifecycle import require_active_scope
    scope_id = snapshot[0]
    require_active_scope(db, scope_id)
    required_sources = [] if required_sources is None else required_sources
    if not isinstance(required_sources, list) or len(required_sources) > 100 or any(
            not isinstance(value, str) or not value.strip() for value in required_sources):
        raise ValueError("Нужен список не более 100 обязательных source_id")
    for source_id in set(required_sources):
        if db.execute("SELECT 1 FROM sources WHERE id=?", (source_id,)).fetchone() is None:
            raise ValueError("Обязательный источник должен иметь зарегистрированную попытку")
        if db.execute("SELECT 1 FROM snapshot_items AS s JOIN revisions AS r ON r.id=s.revision_id "
                      "WHERE s.snapshot_id=? AND r.item_id=?", (snapshot_id, source_id)).fetchone() is None:
            raise Conflict("SOURCE_NOT_PINNED: обязательного источника нет в snapshot")
    run_id = str(uuid.uuid4())
    claim_card_stage(db, run_id, scope_id)
    db.execute("INSERT INTO stage_runs VALUES (?, ?, ?, ?, 'ACTIVE', NULL, ?)",
               (run_id, snapshot_id, phase, encode(sorted(set(obligations))), now()))
    db.executemany("INSERT INTO stage_sources VALUES (?, ?)",
                   [(run_id, value) for value in sorted(set(required_sources))])
    return {"run_id": run_id, "status": "ACTIVE", "snapshot_id": snapshot_id,
            "required_sources": sorted(set(required_sources))}


def active_run(db, run_id):
    row = db.execute("SELECT r.*, s.scope_id FROM stage_runs AS r "
                     "JOIN snapshots AS s ON s.id=r.snapshot_id WHERE r.id=?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    if row["status"] != "ACTIVE":
        raise Conflict("STAGE_CLOSED: этап уже завершён")
    claim_card_stage(db, run_id, row["scope_id"])
    return row


def checkpoint_stage(db, run_id, checkpoint, evidence):
    run = active_run(db, run_id)
    if not isinstance(checkpoint, dict) or not checkpoint.get("next_action"):
        raise ValueError("Checkpoint требует next_action")
    if not isinstance(evidence, dict):
        raise ValueError("evidence должен связывать обязательства с revision_id")
    obligations = json.loads(run["obligations"])
    for obligation, revision_ids in evidence.items():
        if obligation not in obligations or not isinstance(revision_ids, list) or not revision_ids:
            raise ValueError("Неизвестное обязательство или пустое evidence")
        for revision_id in revision_ids:
            if type(revision_id) is not int or db.execute(
                    "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
                    (run["snapshot_id"], revision_id)).fetchone() is None:
                raise ValueError("Evidence требует редакцию из snapshot этапа")
            db.execute("INSERT OR IGNORE INTO stage_evidence VALUES (?, ?, ?)",
                       (run_id, obligation, revision_id))
    db.execute("UPDATE stage_runs SET checkpoint=? WHERE id=?", (encode(checkpoint), run_id))
    return {"run_id": run_id, "status": "ACTIVE"}


def rebase_stage(db, run_id, expected_snapshot_id, snapshot_id, collection_revision_id=None):
    """Явно заменить базу этапа; прежние подтверждения требуют повторного review."""
    run = active_run(db, run_id)
    if run["snapshot_id"] != expected_snapshot_id:
        raise Conflict("STAGE_BASE_CONFLICT: перечитайте этап")
    previous = db.execute("SELECT scope_id FROM snapshots WHERE id=?", (expected_snapshot_id,)).fetchone()
    target = db.execute("""SELECT s.scope_id, s.scope_revision, c.revision FROM snapshots AS s
        JOIN scopes AS c ON c.id=s.scope_id WHERE s.id=?""", (snapshot_id,)).fetchone()
    if target is None or target[0] != previous[0] or target[1] != target[2]:
        raise Conflict("INVALID_STAGE_BASE: нужен актуальный snapshot той же области")
    if collection_revision_id is not None:
        from slider_context_qa import collection_sources
        contract = db.execute("SELECT 1 FROM qa_stage_runs WHERE run_id=?", (run_id,)).fetchone()
        if contract is None:
            raise Conflict("QA_CONTRACT_REQUIRED: у этапа нет QA-инвентаря")
        sources = collection_sources(db, snapshot_id, collection_revision_id, run["phase"])
        required = {row[0] for row in db.execute("SELECT source_id FROM stage_sources WHERE run_id=?", (run_id,))}
        if not required <= set(sources):
            raise Conflict("COLLECTION_SOURCE_REMOVED: обязательные источники должны сохраняться")
        db.execute("UPDATE qa_stage_runs SET collection_revision_id=? WHERE run_id=?", (collection_revision_id, run_id))
        db.executemany("INSERT OR IGNORE INTO stage_sources VALUES (?, ?)", [(run_id, source) for source in sources])
    db.execute("DELETE FROM stage_evidence WHERE run_id=?", (run_id,))
    db.execute("UPDATE stage_runs SET snapshot_id=?, checkpoint=NULL WHERE id=?", (snapshot_id, run_id))
    return {"run_id": run_id, "previous_snapshot_id": expected_snapshot_id,
            "snapshot_id": snapshot_id, "status": "ACTIVE", "review_required": True}


def stop_stage(db, run_id, status, reason, next_action):
    """Сохранить остановку без объявления выполненных обязательств."""
    run = active_run(db, run_id)
    if status not in {"BLOCKED", "INTERRUPTED"} or any(
            not isinstance(value, str) or not value.strip() for value in (reason, next_action)):
        raise ValueError("Остановка требует статус, причину и следующее действие")
    from slider_context_completion_review import validate_stage_completion_review
    validate_stage_completion_review(db, run, stopping=True)
    checkpoint = json.loads(run["checkpoint"]) if run["checkpoint"] else {}
    checkpoint.update({"reason": reason, "next_action": next_action})
    db.execute("UPDATE stage_runs SET status=?, checkpoint=? WHERE id=?",
               (status, encode(checkpoint), run_id))
    return {"run_id": run_id, "status": status, "checkpoint": checkpoint}


def complete_stage(db, run_id, expected_revision):
    run = active_run(db, run_id)
    from slider_context_completion_review import validate_stage_completion_review
    validate_stage_completion_review(db, run)
    state = db.execute("""SELECT s.scope_revision, c.revision FROM snapshots AS s
        JOIN scopes AS c ON c.id=s.scope_id WHERE s.id=?""", (run["snapshot_id"],)).fetchone()
    if type(expected_revision) is not int or state[0] != expected_revision or state[1] != expected_revision:
        raise Conflict("STALE_STAGE: контекст изменился; нужен этап на новом snapshot")
    covered = {row[0] for row in db.execute(
        "SELECT DISTINCT obligation FROM stage_evidence WHERE run_id=?", (run_id,))}
    missing = sorted(set(json.loads(run["obligations"])) - covered)
    if missing or run["checkpoint"] is None:
        raise Conflict("INCOMPLETE_STAGE: не сохранены обязательства или checkpoint")
    from slider_context_qa import validate_qa_completion
    validate_qa_completion(db, run)
    from slider_context_sources import get_source
    for row in db.execute("SELECT source_id FROM stage_sources WHERE run_id=?", (run_id,)).fetchall():
        source = get_source(db, row[0], begin_transaction=False)
        if source["freshness"] != "FRESH":
            raise Conflict("SOURCE_NOT_FRESH: обязательный источник не проверен")
        if run["phase"] in {"testing", "stage-regression"} and source["last_successful_check"] < run["created_at"]:
            raise Conflict("SOURCE_DELTA_REQUIRED: перед вердиктом нужна повторная проверка")
        attempt_revision = source["last_attempt"]["revision_id"]
        if not db.execute("SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
                          (run["snapshot_id"], attempt_revision)).fetchone():
            raise Conflict("SOURCE_NOT_PINNED: проверенная редакция отсутствует в snapshot")
    db.execute("UPDATE stage_runs SET status='COMPLETED' WHERE id=?", (run_id,))
    return {"run_id": run_id, "status": "COMPLETED", "snapshot_id": run["snapshot_id"]}
