"""Постраничное сравнение неизменных снимков без чтения текущего состояния."""

from slider_context_store import Conflict


def diff_snapshots(db, before_snapshot_id, after_snapshot_id, entity="items", after="", limit=20):
    if (entity not in {"items", "relations"} or not isinstance(after, str)
            or type(limit) is not int or not 1 <= limit <= 100
            or not all(isinstance(value, str) and value for value in (before_snapshot_id, after_snapshot_id))):
        raise ValueError("Нужны два snapshot, entity items|relations и limit от 1 до 100")
    if entity == "relations" and after and (len(after) > 19 or not after.isascii()
            or not after.isdecimal() or int(after) > 9223372036854775807):
        raise ValueError("Курсор связей должен быть строкой с неотрицательным числом")
    db.execute("BEGIN")
    states = []
    for snapshot in (before_snapshot_id, after_snapshot_id):
        state = db.execute("SELECT * FROM snapshots WHERE id=?", (snapshot,)).fetchone()
        if state is None:
            raise KeyError(snapshot)
        states.append(dict(state))
    if states[0]["scope_id"] != states[1]["scope_id"]:
        raise Conflict("SNAPSHOT_SCOPE_MISMATCH")
    if entity == "items":
        rows = db.execute("""WITH before_items AS (
                SELECT r.id, r.item_id, r.ordinal, r.content_hash FROM snapshot_items AS s
                JOIN revisions AS r ON r.id=s.revision_id WHERE s.snapshot_id=?
            ), after_items AS (
                SELECT r.id, r.item_id, r.ordinal, r.content_hash FROM snapshot_items AS s
                JOIN revisions AS r ON r.id=s.revision_id WHERE s.snapshot_id=?
            ), keys AS (SELECT item_id FROM before_items UNION SELECT item_id FROM after_items)
            SELECT k.item_id, b.id AS before_id, b.ordinal AS before_ordinal, b.content_hash AS before_hash,
                a.id AS after_id, a.ordinal AS after_ordinal, a.content_hash AS after_hash
            FROM keys AS k LEFT JOIN before_items AS b ON b.item_id=k.item_id
            LEFT JOIN after_items AS a ON a.item_id=k.item_id
            WHERE k.item_id>? AND b.id IS NOT a.id ORDER BY k.item_id LIMIT ?""",
            (before_snapshot_id, after_snapshot_id, after, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            sides = {side: {"revision_id": row[f"{side}_id"], "ordinal": row[f"{side}_ordinal"],
                            "content_hash": row[f"{side}_hash"]} if row[f"{side}_id"] is not None else None
                     for side in ("before", "after")}
            items.append({"item_id": row["item_id"], **sides,
                          "change": "ADDED" if sides["before"] is None else "REMOVED" if sides["after"] is None else "UPDATED",
                          "content_changed": row["before_hash"] != row["after_hash"]})
        cursor = items[-1]["item_id"] if len(rows) > limit else None
    else:
        rows = db.execute("""WITH before_relations AS (
                SELECT observation_id FROM snapshot_relations WHERE snapshot_id=?
            ), after_relations AS (
                SELECT observation_id FROM snapshot_relations WHERE snapshot_id=?
            ), keys AS (SELECT observation_id FROM before_relations UNION SELECT observation_id FROM after_relations)
            SELECT k.observation_id, b.observation_id AS before_id, a.observation_id AS after_id,
                r.id AS relation_id, r.source_revision_id, r.target_revision_id, r.kind
            FROM keys AS k LEFT JOIN before_relations AS b ON b.observation_id=k.observation_id
            LEFT JOIN after_relations AS a ON a.observation_id=k.observation_id
            JOIN relation_observations AS o ON o.id=k.observation_id
            JOIN context_relations AS r ON r.id=o.relation_id
            WHERE k.observation_id>? AND b.observation_id IS NOT a.observation_id
            ORDER BY k.observation_id LIMIT ?""",
            (before_snapshot_id, after_snapshot_id, int(after or "0"), limit + 1)).fetchall()
        items = [{"observation_id": row["observation_id"], "relation_id": row["relation_id"],
                  "source_revision_id": row["source_revision_id"], "target_revision_id": row["target_revision_id"],
                  "kind": row["kind"], "change": "ADDED" if row["before_id"] is None else "REMOVED"}
                 for row in rows[:limit]]
        cursor = str(items[-1]["observation_id"]) if len(rows) > limit else None
    return {"before": states[0], "after": states[1], "entity": entity, "items": items, "next_after": cursor}
