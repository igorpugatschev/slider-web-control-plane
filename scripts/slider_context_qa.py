"""Контракты QA-этапов: структура evidence, но не семантическая приёмка."""

import json
import re
from datetime import datetime

from slider_context_store import Conflict


SCHEMA = """
CREATE TABLE IF NOT EXISTS qa_stage_runs (
    run_id TEXT PRIMARY KEY REFERENCES stage_runs(id),
    collection_revision_id INTEGER NOT NULL REFERENCES revisions(id),
    contract_version INTEGER NOT NULL
);
"""

PROFILES = {
    "context-review": ["inventory", "requirements", "gaps", "candidate", "permissions", "handoff"],
    "testing": ["basis", "readiness", "test-design", "results", "verdict"],
    "stage-regression": ["merge-build", "runtime-identity", "smoke", "verdict"],
    "delivery": ["acceptance", "git-delivery", "docs-sync", "cleanup"],
}


def validate_output_payload(payload):
    """Ограниченный формат отчёта; не универсальный сканер секретов."""
    required = {"channel", "status", "observed_at", "candidate", "environment", "summary"}
    if (not isinstance(payload, dict) or not required <= payload.keys()
            or payload.keys() - required - {"observations", "artifacts", "visual_review", "acceptance_review", "failure_revision_id", "owner_decision_id"}):
        raise ValueError("QA_OUTPUT_FIELDS")
    if payload["channel"] not in {"api", "ui", "unit", "component", "e2e", "shell", "manual", "analysis"}:
        raise ValueError("QA_OUTPUT_CHANNEL")
    if payload["status"] not in {"PASS", "FAIL", "BLOCKED", "OBSERVED", "NOT_RUN",
                                 "FUNCTIONAL_PASS", "READY_FOR_MERGE", "IN_PROGRESS", "OWNER_PASS"}:
        raise ValueError("QA_OUTPUT_STATUS")
    if not isinstance(payload["summary"], str) or not payload["summary"].strip():
        raise ValueError("QA_OUTPUT_SUMMARY")
    if not isinstance(payload["observed_at"], str) or datetime.fromisoformat(payload["observed_at"]).tzinfo is None:
        raise ValueError("QA_OUTPUT_TIME")
    candidate = payload["candidate"]
    if (not isinstance(candidate, dict) or not candidate
            or candidate.keys() - {"source_sha", "frontend_sha", "backend_sha"}
            or any(not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha) for sha in candidate.values())):
        raise ValueError("QA_OUTPUT_CANDIDATE")
    if not isinstance(payload["environment"], dict) or not payload["environment"]:
        raise ValueError("QA_OUTPUT_ENVIRONMENT")
    if "observations" in payload and not isinstance(payload["observations"], list):
        raise ValueError("QA_OUTPUT_OBSERVATIONS")
    def inspect(value, depth=0):
        if depth > 30:
            raise ValueError("QA_OUTPUT_DEPTH")
        if isinstance(value, dict):
            for key, child in value.items():
                if re.search(r"authorization|cookie|password|passwd|secret|token|api.?key|private.?key", key, re.I):
                    raise ValueError("QA_OUTPUT_SENSITIVE_FIELD")
                inspect(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                inspect(child, depth + 1)
        elif isinstance(value, str) and re.search(r"\bBearer\s+\S+|https?://[^/\s]+@|[?&](?:token|key|signature|password)=", value, re.I):
            raise ValueError("QA_OUTPUT_SENSITIVE_VALUE")
    inspect(payload)


def validate_output_artifacts(payload, blob_hashes):
    artifacts = payload.get("artifacts", [])
    if (not isinstance(artifacts, list) or len(artifacts) > 100
            or any(not isinstance(entry, dict) or set(entry) != {"sha256", "kind", "sanitization"}
                    or entry["sanitization"] != "DECLARED"
                    or not isinstance(entry["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
                    or not isinstance(entry["kind"], str) or not entry["kind"].strip()
                   for entry in artifacts)
            or {entry["sha256"] for entry in artifacts} != set(blob_hashes or [])):
        raise ValueError("QA_OUTPUT_ARTIFACTS")


def record_qa_output(store, db, run_id, obligation, item_id, payload, blob_hashes=None, *, transport_session_id=None):
    from slider_context_stages import active_run
    validate_output_payload(payload)
    if payload["status"] == "OWNER_PASS" and obligation != "verdict":
        raise Conflict("VERDICT_WRONG_OBLIGATION")
    run = active_run(db, run_id)
    if obligation not in json.loads(run["obligations"]):
        raise ValueError("QA_OUTPUT_OBLIGATION")
    validate_output_artifacts(payload, blob_hashes)
    if obligation == "verdict":
        from slider_context_verdict_guard import validate_verdict
        validate_verdict(db, run, payload, session_id=transport_session_id)
    scope = db.execute("SELECT scope_id FROM snapshots WHERE id=?", (run["snapshot_id"],)).fetchone()[0]
    result = store.append(db, item_id, {"kind": "qa-output", "obligation": obligation, "payload": payload},
                          {"run_id": run_id, "channel": "qa-output", "execution": "REPORTED",
                           "session_id": transport_session_id},
                          [scope], expected_revision=0)
    result.update({"run_id": run_id, "obligation": obligation})
    return result


def collection_sources(db, snapshot_id, collection_revision_id, phase):
    """Проверить инвентарь и все его редакции на выбранной базе этапа."""
    if phase not in PROFILES:
        raise ValueError("Неизвестный QA-этап")
    if type(collection_revision_id) is not int or collection_revision_id < 1:
        raise ValueError("Нужен положительный collection_revision_id")
    row = db.execute("SELECT c.body, r.provenance FROM snapshot_items AS s "
                     "JOIN revisions AS r ON r.id=s.revision_id "
                     "JOIN contents AS c ON c.hash=r.content_hash "
                     "WHERE s.snapshot_id=? AND s.revision_id=?",
                     (snapshot_id, collection_revision_id)).fetchone()
    if row is None:
        raise Conflict("COLLECTION_NOT_PINNED")
    inventory, provenance = json.loads(row[0]), json.loads(row[1])
    if (not isinstance(inventory, dict) or provenance.get("channel") != "slider-context-collection"
            or inventory.get("status") not in {"COLLECTED", "INCOMPLETE"}
            or not isinstance(inventory.get("sources"), list) or not inventory["sources"]
            or not isinstance(inventory.get("gaps"), list)):
        raise ValueError("Нужен сохранённый инвентарь сборщика задачи")
    # Независимые сценарии можно выполнять по карточке; validate_pass
    # по-прежнему проверяет весь закреплённый инвентарь, включая этот пробел.
    partial_design = (phase == "testing" and bool(inventory["gaps"])
                      and set(inventory["gaps"]) <= {"FIGMA_NODE_READ_FAILED", "FIGMA_FILE_READ_FAILED", "FIGMA_TARGET_INVALID"}
                      and any(isinstance(entry, dict) and entry.get("kind") == "BITRIX_CARD_AND_CHAT"
                              for entry in inventory["sources"]))
    if phase != "context-review" and inventory["gaps"] and not partial_design:
        raise Conflict("COLLECTION_GAPS: сначала разрешите пробелы контекста")
    sources = []
    for entry in inventory["sources"]:
        receipt = entry.get("receipt", {}) if isinstance(entry, dict) else {}
        source_id, revision_id = receipt.get("source_id"), receipt.get("revision_id")
        if not isinstance(source_id, str) or type(revision_id) is not int or not db.execute(
                "SELECT 1 FROM snapshot_items AS s JOIN revisions AS r ON r.id=s.revision_id "
                "WHERE s.snapshot_id=? AND r.id=? AND r.item_id=?",
                (snapshot_id, revision_id, source_id)).fetchone():
            raise Conflict("COLLECTION_SOURCE_NOT_PINNED")
        sources.append(source_id)
    return sources


def start_qa_stage(db, snapshot_id, collection_revision_id, phase):
    from slider_context_stages import start_stage
    sources = collection_sources(db, snapshot_id, collection_revision_id, phase)
    result = start_stage(db, snapshot_id, phase, PROFILES[phase], sources)
    version = 4 if phase in {"testing", "stage-regression"} else 1
    if phase == "stage-regression":
        previous = db.execute("""
            SELECT q.contract_version FROM qa_stage_runs q
            JOIN stage_runs r ON r.id=q.run_id JOIN snapshots s ON s.id=r.snapshot_id
            WHERE r.phase='testing' AND s.scope_id=(SELECT scope_id FROM snapshots WHERE id=?)
            ORDER BY r.created_at DESC LIMIT 1
        """, (snapshot_id,)).fetchone()
        if previous and previous[0] < 4:
            version = 3
    db.execute("INSERT INTO qa_stage_runs VALUES (?, ?, ?)",
               (result["run_id"], collection_revision_id, version))
    result.update({"obligations": PROFILES[phase], "contract_version": version,
                   "collection_revision_id": collection_revision_id})
    return result


def validate_qa_completion(db, run):
    contract = db.execute("SELECT * FROM qa_stage_runs WHERE run_id=?", (run["id"],)).fetchone()
    if contract is None:
        return
    if not db.execute("SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
                      (run["snapshot_id"], contract["collection_revision_id"])).fetchone():
        raise Conflict("COLLECTION_NOT_PINNED")
    checkpoint = json.loads(run["checkpoint"])
    if (not isinstance(checkpoint.get("candidate"), dict) or not checkpoint["candidate"]
            or not isinstance(checkpoint.get("permissions"), dict) or not checkpoint["permissions"]
            or not isinstance(checkpoint.get("gaps"), list)):
        raise Conflict("QA_CHECKPOINT_INCOMPLETE")
    rows = db.execute("SELECT e.obligation, c.body, r.provenance, r.id FROM stage_evidence AS e "
                      "JOIN revisions AS r ON r.id=e.revision_id "
                      "JOIN contents AS c ON c.hash=r.content_hash WHERE e.run_id=?", (run["id"],))
    verdicts = []
    outputs = {}
    for row in rows:
        content, provenance = json.loads(row[1]), json.loads(row[2])
        if (not isinstance(content, dict) or content.get("kind") != "qa-output"
                or content.get("obligation") != row[0] or not content.get("payload")
                or provenance.get("run_id") != run["id"]):
            raise Conflict("QA_EVIDENCE_MISMATCH: нужен результат этого этапа и обязательства")
        blob_hashes = [entry[0] for entry in db.execute(
            "SELECT blob_hash FROM revision_blobs WHERE revision_id=?", (row[3],))]
        try:
            validate_output_payload(content["payload"])
            outputs[row[3]] = (row[0], content["payload"])
            validate_output_artifacts(content["payload"], blob_hashes)
            if row[0] == "verdict":
                verdicts.append(content["payload"])
                from slider_context_verdict_guard import validate_verdict
                validate_verdict(db, run, content["payload"], require_pinned_results=True,
                                 session_id=provenance.get("session_id"))
                if content["payload"]["status"] in {"PASS", "FUNCTIONAL_PASS", "READY_FOR_MERGE"} and checkpoint["gaps"]:
                    raise Conflict("VERDICT_CHECKPOINT_GAPS")
        except Conflict:
            raise
        except (ValueError, TypeError, KeyError) as error:
            raise Conflict("QA_OUTPUT_INVALID: исправьте формат результата или связи артефактов") from error
    if contract["contract_version"] >= 4:
        from slider_context_verdict_guard import validate_handoff
        validate_handoff(db, run, checkpoint, verdicts, outputs)
