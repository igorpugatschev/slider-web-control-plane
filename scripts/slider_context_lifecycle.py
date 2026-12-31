"""Закрытие области не удаляет совместно используемый контекст и snapshots."""

import hashlib
from datetime import datetime, timezone

from slider_context_store import Conflict, encode, now


SCHEMA = """
CREATE TABLE IF NOT EXISTS retired_scopes (
    scope_id TEXT PRIMARY KEY REFERENCES scopes(id),
    retired_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event_tombstones (
    event_id TEXT PRIMARY KEY, expired_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_tombstones (
    item_id TEXT PRIMARY KEY, expired_at TEXT NOT NULL, reason TEXT NOT NULL
);
"""


def require_active_scope(db, scope_id):
    if db.execute("SELECT 1 FROM retired_scopes WHERE scope_id=?", (scope_id,)).fetchone():
        raise Conflict("SCOPE_RETIRED: область закрыта, используйте новую явно назначенную область")


def require_live_item(db, item_id):
    if db.execute("SELECT 1 FROM item_tombstones WHERE item_id=?", (item_id,)).fetchone():
        raise Conflict("ITEM_EXPIRED: идентификатор удалённого элемента нельзя использовать повторно")


def scope_collection_plan(db, scope_id):
    if not isinstance(scope_id, str) or not scope_id.strip():
        raise ValueError("Нужен scope_id")
    retired = db.execute("SELECT s.revision FROM retired_scopes AS r JOIN scopes AS s ON s.id=r.scope_id "
                         "WHERE s.id=?", (scope_id,)).fetchone()
    if not retired:
        raise Conflict("SCOPE_NOT_RETIRED")
    snapshots = [r[0] for r in db.execute("SELECT id FROM snapshots WHERE scope_id=? ORDER BY id", (scope_id,))]
    stages = db.execute("SELECT r.id, r.status FROM stage_runs AS r JOIN snapshots AS s ON s.id=r.snapshot_id "
                        "WHERE s.scope_id=? ORDER BY r.id", (scope_id,)).fetchall()
    if any(row["status"] != "COMPLETED" for row in stages):
        raise Conflict("SCOPE_HAS_UNFINISHED_STAGES")
    items = [r[0] for r in db.execute("SELECT DISTINCT r.item_id FROM snapshot_items AS p "
             "JOIN snapshots AS s ON s.id=p.snapshot_id JOIN revisions AS r ON r.id=p.revision_id "
             "WHERE s.scope_id=? ORDER BY r.item_id", (scope_id,))]
    if len(snapshots) > 1000 or len(items) > 1000:
        raise Conflict("GC_SCOPE_TOO_LARGE: требуется отдельный пакетный маршрут")
    collectable, retained, revisions = [], [], []
    for item in items:
        # Любая внешняя связь удерживает все редакции элемента. Собственные
        # завершённые этапы и snapshots снимаются только явным collect_scope.
        protected = db.execute("""SELECT
            EXISTS(SELECT 1 FROM scope_items WHERE item_id=?) OR
            EXISTS(SELECT 1 FROM sources WHERE id=?) OR
            EXISTS(SELECT 1 FROM snapshot_items AS p JOIN snapshots AS s ON s.id=p.snapshot_id
                   JOIN revisions AS r ON r.id=p.revision_id WHERE r.item_id=? AND s.scope_id!=?) OR
            EXISTS(SELECT 1 FROM context_relations AS c JOIN revisions AS r
                   ON r.id=c.source_revision_id OR r.id=c.target_revision_id WHERE r.item_id=?) OR
            EXISTS(SELECT 1 FROM fetch_attempts AS f JOIN revisions AS r ON r.id=f.revision_id WHERE r.item_id=?) OR
            EXISTS(SELECT 1 FROM stage_evidence AS e JOIN stage_runs AS t ON t.id=e.run_id
                   JOIN snapshots AS s ON s.id=t.snapshot_id JOIN revisions AS r ON r.id=e.revision_id
                   WHERE r.item_id=? AND s.scope_id!=?) OR
            EXISTS(SELECT 1 FROM qa_stage_runs AS q JOIN stage_runs AS t ON t.id=q.run_id
                   JOIN snapshots AS s ON s.id=t.snapshot_id JOIN revisions AS r ON r.id=q.collection_revision_id
                   WHERE r.item_id=? AND s.scope_id!=?)""",
            (item, item, item, scope_id, item, item, item, scope_id, item, scope_id)).fetchone()[0]
        if protected:
            retained.append(item)
        else:
            collectable.append(item)
            revisions.extend(r[0] for r in db.execute("SELECT id FROM revisions WHERE item_id=? ORDER BY id", (item,)))
    internal = {"scope_id": scope_id, "scope_revision": retired[0], "snapshots": snapshots,
                "stages": [r["id"] for r in stages], "collectable": collectable,
                "retained": retained, "revisions": revisions}
    plan_hash = hashlib.sha256(encode(internal).encode()).hexdigest()
    return internal, {"scope_id": scope_id, "plan_hash": plan_hash,
                      "snapshots": len(snapshots), "completed_stages": len(stages),
                      "collectable_items": len(collectable), "retained_items": len(retained),
                      "collectable_revisions": len(revisions), "binary_files_removed": 0}


def collect_scope(db, scope_id, expected_plan_hash, reason):
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("Нужна причина очистки до 1000 символов")
    plan, summary = scope_collection_plan(db, scope_id)
    if expected_plan_hash != summary["plan_hash"]:
        raise Conflict("GC_PLAN_CHANGED: перечитайте план очистки")
    # Сохранить high-water mark ДО удаления максимального INTEGER PRIMARY KEY.
    maximum = db.execute("SELECT COALESCE(MAX(id), 0) FROM revisions").fetchone()[0]
    previous = db.execute("SELECT value FROM metadata WHERE key='revision_high_water'").fetchone()
    db.execute("INSERT OR REPLACE INTO metadata VALUES ('revision_high_water', ?)",
               (str(max(maximum, int(previous[0]) if previous else 0)),))
    for stage in plan["stages"]:
        for table in ("qa_stage_runs", "stage_sources", "stage_evidence"):
            db.execute(f"DELETE FROM {table} WHERE run_id=?", (stage,))
        db.execute("DELETE FROM stage_runs WHERE id=?", (stage,))
    for snapshot in plan["snapshots"]:
        db.execute("DELETE FROM snapshot_relations WHERE snapshot_id=?", (snapshot,))
        db.execute("DELETE FROM snapshot_items WHERE snapshot_id=?", (snapshot,))
        db.execute("DELETE FROM snapshots WHERE id=?", (snapshot,))
    expired_at = now()
    for item in plan["collectable"]:
        hashes = [r[0] for r in db.execute("SELECT DISTINCT content_hash FROM revisions WHERE item_id=?", (item,))]
        db.execute("INSERT INTO item_tombstones VALUES (?, ?, ?)", (item, expired_at, reason))
        db.execute("DELETE FROM revision_blobs WHERE revision_id IN (SELECT id FROM revisions WHERE item_id=?)", (item,))
        db.execute("DELETE FROM revisions WHERE item_id=?", (item,))
        db.execute("DELETE FROM items WHERE id=?", (item,))
        for digest in hashes:
            if not db.execute("SELECT 1 FROM revisions WHERE content_hash=? LIMIT 1", (digest,)).fetchone():
                db.execute("DELETE FROM content_search WHERE hash=?", (digest,))
                db.execute("DELETE FROM contents WHERE hash=?", (digest,))
    return {**summary, "collected_items": len(plan["collectable"]), "collected_at": expired_at}


def retire_scope(db, scope_id, expected_revision, reason):
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("Нужна причина закрытия до 1000 символов")
    require_active_scope(db, scope_id)
    scope = db.execute("SELECT revision FROM scopes WHERE id=?", (scope_id,)).fetchone()
    if scope is None or type(expected_revision) is not int or scope[0] != expected_revision:
        raise Conflict("REVISION_CONFLICT")
    if db.execute("SELECT 1 FROM stage_runs AS r JOIN snapshots AS s ON s.id=r.snapshot_id "
                  "WHERE s.scope_id=? AND r.status!='COMPLETED' LIMIT 1", (scope_id,)).fetchone():
        raise Conflict("SCOPE_HAS_UNFINISHED_STAGES")
    detached = db.execute("DELETE FROM scope_items WHERE scope_id=?", (scope_id,)).rowcount
    db.execute("INSERT INTO retired_scopes VALUES (?, ?, ?)", (scope_id, now(), reason))
    db.execute("UPDATE scopes SET revision=revision+1 WHERE id=?", (scope_id,))
    return {"scope_id": scope_id, "status": "RETIRED", "scope_revision": expected_revision + 1,
            "detached_items": detached}


def expire_events(db, event_ids, before, reason):
    if not isinstance(event_ids, list) or not 1 <= len(event_ids) <= 1000:
        raise ValueError("Нужно от 1 до 1000 event_ids")
    if any(not isinstance(value, str) or not value for value in event_ids):
        raise ValueError("Нужны непустые event_ids")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("Нужна причина удаления до 1000 символов")
    cutoff = datetime.fromisoformat(before)
    if cutoff.tzinfo is None or cutoff > datetime.now(timezone.utc):
        raise ValueError("Нужен прошедший cutoff с часовым поясом")
    if db.execute("SELECT 1 FROM stage_runs WHERE status!='COMPLETED' LIMIT 1").fetchone():
        raise Conflict("UNFINISHED_STAGES_RETAIN_EVENTS")
    selected = sorted(set(event_ids))
    for event_id in selected:
        row = db.execute("SELECT e.created_at, o.delivered_at FROM events AS e "
                         "JOIN outbox AS o ON o.event_id=e.id WHERE e.id=?", (event_id,)).fetchone()
        if not row:
            raise KeyError(event_id)
        if row["delivered_at"] is None or datetime.fromisoformat(row["created_at"]) >= cutoff:
            raise Conflict("EVENT_RETENTION_BLOCKED")
    expired_at = now()
    for event_id in selected:
        db.execute("INSERT INTO event_tombstones VALUES (?, ?, ?)", (event_id, expired_at, reason))
        db.execute("DELETE FROM outbox WHERE event_id=?", (event_id,))
        db.execute("DELETE FROM events WHERE id=?", (event_id,))
    return {"expired": selected, "expired_at": expired_at}
