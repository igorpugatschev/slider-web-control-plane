"""Связь карточки, фактического skill receipt, макета и UI текущего QA-этапа."""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from slider_context_store import Conflict


def _body(db, revision):
    row = db.execute("SELECT c.body FROM revisions r JOIN contents c ON c.hash=r.content_hash WHERE r.id=?",
                     (revision,)).fetchone()
    if row is None:
        raise Conflict("VERDICT_SOURCE_MISSING")
    return json.loads(row[0])


def _pinned_decision(db, run, revision):
    if type(revision) is not int or not db.execute(
            "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
            (run["snapshot_id"], revision)).fetchone():
        raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_NOT_PINNED")
    row = db.execute("SELECT provenance FROM revisions WHERE id=?", (revision,)).fetchone()
    decision = _body(db, revision)
    if json.loads(row[0]).get("channel") != "user-decision" or not isinstance(decision, dict):
        raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
    return decision


def scoped_decision(db, run, revision, kind, **bindings):
    decision = _pinned_decision(db, run, revision)
    if (decision.get("decision") != kind or decision.get("run_id") != run["id"]
            or any(not isinstance(decision.get(k), str) or not decision[k].strip()
                   for k in ("quote", "reason"))
            or any(type(decision.get(k)) is not type(v) or decision.get(k) != v
                   for k, v in bindings.items())):
        raise Conflict("VERDICT_SCOPE_DECISION_INVALID")
    return decision


def _node_exclusion(db, run, revision, review, collected):
    """Позднее решение относится к паре узлов одного файла и только к текущему запуску."""
    decision = _pinned_decision(db, run, revision)
    key, old, target = (decision.get(k) for k in ("file_key", "node_id", "target_node_id"))
    quote = decision.get("quote")
    if (decision.get("decision") != "EXCLUDED" or decision.get("run_id") != run["id"]
            or not isinstance(key, str) or not key or old == target or not isinstance(quote, str)
            or any(not isinstance(node, str) or not re.fullmatch(r"\d+:\d+", node)
                   or not re.search(rf"(?<![\w:]){re.escape(node)}(?![\w:])", quote)
                   for node in (old, target))
            or (key, old) not in collected or (key, target) not in collected
            or (key, target) != (review.get("file_key"), review.get("source_node_id"))):
        raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
    if key not in quote and any(other != key and node in (old, target) for other, node in collected):
        raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
    return key, old


def validate_design_sources(db, run, inventory, reviews):
    """Обнаружение независимо от списка Figma, заявленного сборщиком."""
    entries = inventory["sources"]
    expected = set()
    excluded = set()
    decisions = {}
    for revision in inventory.get("design_scope_decisions", []):
        decision = _pinned_decision(db, run, revision)
        if (decision.get("decision") not in {"EXCLUDED", "RESOLVED"}
                or not isinstance(decision.get("reason"), str) or not decision["reason"].strip()
                or not isinstance(decision.get("url"), str) or decision["url"] in decisions):
            raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
        authority = decision.get("source_revision_id")
        if type(authority) is not int or not db.execute(
                "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
                (run["snapshot_id"], authority)).fetchone():
            raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_NOT_PINNED")
        authority_body = _body(db, authority)
        quote = decision.get("quote")
        if (not isinstance(quote, str) or decision["url"] not in quote
                or decision["reason"] not in quote or quote not in json.dumps(authority_body, ensure_ascii=False)
                or decision["decision"] == "RESOLVED" and (
                    not isinstance(decision.get("resolved_url"), str) or not decision["resolved_url"]
                    or decision["resolved_url"] not in quote)):
            raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
        decisions[decision["url"]] = decision
    for entry in entries:
        if entry.get("kind") != "BITRIX_CARD_AND_CHAT":
            continue
        card = _body(db, entry.get("receipt", {}).get("revision_id"))
        texts = [card.get("description", "")]
        texts.extend(message.get("text", "") for message in card.get("messages", []) if isinstance(message, dict))
        urls = re.findall(r'https?://(?:www\.)?figma\.com/[^\s"\'<>\[\]]+', "\n".join(texts))
        for link in list(card.get("links", [])) + urls:
            url = link.get("url", "") if isinstance(link, dict) else link
            parsed = urlsplit(url)
            parts = parsed.path.strip("/").split("/")
            if parsed.hostname not in {"figma.com", "www.figma.com"}:
                continue
            if parts[0] not in {"design", "file", "make"}:
                continue  # Обычная ссылка Figma не является целью макета.
            decision = decisions.get(url)
            if decision and decision["decision"] == "EXCLUDED":
                excluded.add(url)
                continue
            if decision:
                parsed = urlsplit(decision.get("resolved_url", ""))
                parts = parsed.path.strip("/").split("/")
            node = parse_qs(parsed.query).get("node-id", [None])[0]
            if (parsed.hostname not in {"figma.com", "www.figma.com"}
                    or len(parts) < 2 or parts[0] not in {"design", "file"}
                    or not re.fullmatch(r"[A-Za-z0-9]+", parts[1])
                    or node is not None and not re.fullmatch(r"\d+[:-]\d+", node)):
                raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_REQUIRED")
            expected.add((parts[1], node.replace("-", ":") if node else None))
    collected = {}
    for entry in entries:
        if entry.get("kind") in {"FIGMA_NODE", "FIGMA_FILE"}:
            revision = entry["receipt"]["revision_id"]
            source = _body(db, revision)
            collected[revision] = (source.get("file_key"), source.get("node_id") or source.get("target_node"))
    actual = set(collected.values())
    if any(not any(key == found_key and (node is None or node == found_node)
                   for found_key, found_node in actual) for key, node in expected):
        raise Conflict("VERDICT_FIGMA_SOURCE_NOT_COLLECTED")
    excluded_targets = set()
    for url in excluded:
        parsed = urlsplit(url)
        parts = parsed.path.strip("/").split("/")
        node = parse_qs(parsed.query).get("node-id", [None])[0]
        if len(parts) >= 2:
            excluded_targets.add((parts[1], node.replace("-", ":") if node else None))
    skipped = {rev for rev, target in collected.items()
               if any(key == target[0] and node in (None, target[1]) for key, node in excluded_targets)
               and not any(key == target[0] and node in (None, target[1]) for key, node in expected)}
    retained = set()
    for rev, target in collected.items():
        review = reviews.get(str(rev))
        if isinstance(review, dict) and "target_decision_id" in review:
            decision = scoped_decision(db, run, review["target_decision_id"], "DESIGN_TARGET",
                                       target_revision_id=rev)
            old = decision.get("source_revision_id")
            if (type(old) is not int or old not in collected or collected[old][0] != target[0]
                    or collected[old] == target or "decision_revision_id" in review
                    or target != (review.get("file_key"), review.get("source_node_id"))):
                raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
            retained.add(rev)
            skipped.add(old)
            continue
        if not isinstance(review, dict) or "decision_revision_id" not in review:
            continue
        old = _node_exclusion(db, run, review["decision_revision_id"], review, actual)
        if target != (review.get("file_key"), review.get("source_node_id")):
            raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
        retained.add(rev)
        skipped.update(other for other, pair in collected.items() if pair == old)
    if retained & skipped:
        raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
    return skipped


def validate_runtime_review(db, run, revision, source, payload, review, session_id, require_pinned):
    home = Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    skill = Path(__file__).resolve().parents[1] / ".agents/skills/figma-design-to-code/SKILL.md"
    canonical_hash = hashlib.sha256(skill.read_bytes()).hexdigest()
    issued = db.execute(
        "SELECT response FROM operations WHERE json_extract(response,'$.receipt_kind')='SERVER_SKILL_ISSUED' "
        "AND json_extract(response,'$.session_id')=? AND json_extract(response,'$.skill')='figma-design-to-code' "
        "AND json_extract(response,'$.content_sha256')=?", (session_id, canonical_hash)).fetchone()
    try:
        if issued:
            receipt = json.loads(issued[0])
        else:
            receipt = json.loads((home / "skill-receipts" /
                                 (hashlib.sha256(session_id.encode()).hexdigest() + ".json")).read_text())
        if (receipt["session_id"] != session_id or receipt["skill"] != "figma-design-to-code"
                or receipt["content_sha256"] != hashlib.sha256(skill.read_bytes()).hexdigest()):
            raise ValueError("skill mismatch")
        datetime.fromisoformat(receipt["loaded_at"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Conflict("VERDICT_FIGMA_SKILL_NOT_LOADED") from error
    latest = db.execute("SELECT content_hash FROM revisions WHERE item_id=(SELECT item_id FROM revisions WHERE id=?) "
                        "ORDER BY ordinal DESC LIMIT 1", (revision,)).fetchone()
    pinned = db.execute("SELECT content_hash FROM revisions WHERE id=?", (revision,)).fetchone()
    if latest is None or pinned is None or latest[0] != pinned[0]:
        raise Conflict("VERDICT_FIGMA_SOURCE_STALE")
    version = source.get("version")
    image = source.get("image_sha256") or source.get("target_image_sha256")
    if (not version or not isinstance(review, dict) or review.get("frame_version") != version
            or review.get("file_key") != source.get("file_key")
            or review.get("source_node_id") != (source.get("node_id") or source.get("target_node"))
            or not image or not db.execute(
                "SELECT 1 FROM revision_blobs WHERE revision_id=? AND blob_hash=?", (revision, image)).fetchone()):
        raise Conflict("VERDICT_FIGMA_BASELINE_NOT_BOUND")
    result_id = review.get("result_revision_id")
    if type(result_id) is not int:
        raise Conflict("VERDICT_FIGMA_UI_RESULT_NOT_BOUND")
    row = db.execute("SELECT c.body FROM revisions r JOIN contents c ON c.hash=r.content_hash "
                     "WHERE r.id=? AND json_extract(r.provenance,'$.run_id')=? "
                     "AND json_extract(r.provenance,'$.channel')='qa-output'",
                     (result_id, run["id"])).fetchone()
    if row is None or require_pinned and not db.execute(
            "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
            (run["snapshot_id"], result_id)).fetchone():
        raise Conflict("VERDICT_FIGMA_UI_RESULT_NOT_BOUND")
    result = json.loads(row[0])
    runtime = result.get("payload", {})
    if (result.get("obligation") != "results" or runtime.get("candidate") != payload["candidate"]
            or runtime.get("environment") != payload["environment"]
            or runtime.get("channel") not in {"ui", "e2e", "manual"}
            or runtime.get("status") not in {"PASS", "OBSERVED"}
            or datetime.fromisoformat(runtime["observed_at"]) < datetime.fromisoformat(run["created_at"])):
        raise Conflict("VERDICT_FIGMA_UI_RESULT_NOT_BOUND")
    proofs = {r[0] for r in db.execute("SELECT blob_hash FROM revision_blobs WHERE revision_id=?", (result_id,))}
    evidence = review.get("runtime_evidence_sha256")
    nodes = review.get("nodes")
    if (not isinstance(evidence, str) or not isinstance(nodes, list)
            or any(not isinstance(node, dict) or not isinstance(node.get("properties"), dict)
                   or any(not isinstance(item, dict) for item in node["properties"].values())
                   for node in nodes)):
        raise Conflict("VERDICT_FIGMA_STATE_NOT_BOUND")
    observation = {"file_key": source.get("file_key"), "node_id": review.get("source_node_id"),
                   "version": version, "state": review.get("state"), "zone": review.get("zone"),
                   "evidence_sha256": evidence}
    if review.get("mode") == "text-retest":
        if "decision_revision_id" not in review or not review.get("scope"):
            raise Conflict("VERDICT_FIGMA_SCOPE_DECISION_INVALID")
        observation["characters"] = {
            node["node_id"]: node["properties"].get("characters", {}).get("actual")
            for node in nodes if isinstance(node.get("node_id"), str)}
    if (not isinstance(review.get("state"), str) or not review["state"].strip()
            or not isinstance(review.get("zone"), str) or not review["zone"].strip()
            or observation not in runtime.get("observations", []) or evidence == image
            or evidence not in proofs or evidence not in {a["sha256"] for a in payload.get("artifacts", [])}
             or any(item.get("evidence_sha256") != evidence for node in nodes
                    for item in node.get("properties", {}).values()
                    if item.get("status") in {"MATCH", "WITHIN_TOLERANCE"})):
        raise Conflict("VERDICT_FIGMA_STATE_NOT_BOUND")
