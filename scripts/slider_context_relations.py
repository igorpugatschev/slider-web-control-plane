"""Явные связи точных редакций и независимые свидетельства о каждой связи."""

import json

from slider_context_store import Conflict, encode, now


KINDS = {"supersedes", "contradicts", "derived_from", "verifies", "implements", "relates_to"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS context_relations (
    id INTEGER PRIMARY KEY,
    source_revision_id INTEGER NOT NULL REFERENCES revisions(id),
    target_revision_id INTEGER NOT NULL REFERENCES revisions(id),
    kind TEXT NOT NULL,
    UNIQUE(source_revision_id, target_revision_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_context_relations_target ON context_relations(target_revision_id);
CREATE TABLE IF NOT EXISTS relation_observations (
    id INTEGER PRIMARY KEY,
    relation_id INTEGER NOT NULL REFERENCES context_relations(id),
    provenance TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot_relations (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(id),
    observation_id INTEGER NOT NULL REFERENCES relation_observations(id),
    PRIMARY KEY(snapshot_id, observation_id)
);
"""


def link_context(db, source_revision_id, target_revision_id, kind, provenance):
    if (kind not in KINDS or type(source_revision_id) is not int or source_revision_id < 1
            or type(target_revision_id) is not int or target_revision_id < 1
            or source_revision_id == target_revision_id
            or not isinstance(provenance, dict) or not provenance
            or len(encode(provenance).encode()) > 1024):
        raise ValueError("Нужны разные редакции, известный тип и provenance до 1 КиБ")
    for revision in (source_revision_id, target_revision_id):
        if not db.execute("SELECT 1 FROM revisions WHERE id=?", (revision,)).fetchone():
            raise KeyError(revision)
    # Противоречие симметрично; свидетельства о нём сохраняются раздельно.
    if kind == "contradicts" and source_revision_id > target_revision_id:
        source_revision_id, target_revision_id = target_revision_id, source_revision_id
    if kind == "supersedes" and db.execute("""WITH RECURSIVE reached(id) AS (
            VALUES (?) UNION SELECT r.target_revision_id FROM context_relations AS r
            JOIN reached ON reached.id=r.source_revision_id WHERE r.kind='supersedes'
        ) SELECT 1 FROM reached WHERE id=?""", (target_revision_id, source_revision_id)).fetchone():
        raise Conflict("SUPERSEDES_CYCLE")
    db.execute("INSERT OR IGNORE INTO context_relations(source_revision_id, target_revision_id, kind) VALUES (?, ?, ?)",
               (source_revision_id, target_revision_id, kind))
    relation_id = db.execute("SELECT id FROM context_relations WHERE source_revision_id=? AND target_revision_id=? AND kind=?",
                             (source_revision_id, target_revision_id, kind)).fetchone()[0]
    observation = db.execute("INSERT INTO relation_observations(relation_id, provenance, created_at) VALUES (?, ?, ?)",
                             (relation_id, encode(provenance), now())).lastrowid
    db.execute("""UPDATE scopes SET revision=revision+1 WHERE id IN (
        SELECT s.scope_id FROM scope_items AS s JOIN revisions AS r ON r.item_id=s.item_id
        WHERE r.id IN (?, ?))""", (source_revision_id, target_revision_id))
    return {"relation_id": relation_id, "observation_id": observation,
            "source_revision_id": source_revision_id, "target_revision_id": target_revision_id, "kind": kind}


def pin_relations(db, snapshot_id):
    db.execute("""INSERT INTO snapshot_relations
        SELECT DISTINCT ?, o.id FROM relation_observations AS o
        JOIN context_relations AS r ON r.id=o.relation_id
        JOIN snapshot_items AS s ON s.revision_id IN (r.source_revision_id, r.target_revision_id)
        WHERE s.snapshot_id=?""", (snapshot_id, snapshot_id))


def get_relations(db, revision_id=None, snapshot_id=None, after=0, limit=20):
    if ((revision_id is None) == (snapshot_id is None) or type(after) is not int or after < 0
            or type(limit) is not int or not 1 <= limit <= 20):
        raise ValueError("Нужна редакция либо snapshot; limit от 1 до 20, after неотрицательный")
    db.execute("BEGIN")
    if snapshot_id is not None:
        if not isinstance(snapshot_id, str) or not db.execute("SELECT 1 FROM snapshots WHERE id=?", (snapshot_id,)).fetchone():
            raise KeyError(snapshot_id)
        condition = "o.id IN (SELECT observation_id FROM snapshot_relations WHERE snapshot_id=?)"
        parameters = [snapshot_id]
    else:
        if type(revision_id) is not int or not db.execute("SELECT 1 FROM revisions WHERE id=?", (revision_id,)).fetchone():
            raise KeyError(revision_id)
        condition = "(r.source_revision_id=? OR r.target_revision_id=?)"
        parameters = [revision_id, revision_id]
    rows = db.execute("""SELECT o.id AS observation_id, o.provenance, o.created_at, r.id AS relation_id,
        r.kind, r.source_revision_id, r.target_revision_id,
        src.item_id AS source_item_id, src.ordinal AS source_ordinal,
        dst.item_id AS target_item_id, dst.ordinal AS target_ordinal
        FROM relation_observations AS o JOIN context_relations AS r ON r.id=o.relation_id
        JOIN revisions AS src ON src.id=r.source_revision_id JOIN revisions AS dst ON dst.id=r.target_revision_id
        WHERE """ + condition + " AND o.id>? ORDER BY o.id LIMIT ?", parameters + [after, limit + 1]).fetchall()
    items = [dict(row, provenance=json.loads(row["provenance"])) for row in rows[:limit]]
    return {"items": items, "next_after": items[-1]["observation_id"] if len(rows) > limit else None}
