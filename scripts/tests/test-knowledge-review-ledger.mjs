import assert from "node:assert/strict";
import test from "node:test";

import {mergeKnowledgeReview} from "../sync-knowledge-review-ledger.mjs";
import {contextBasisId} from "../validate-slider-qa-task-state.mjs";

function terminalState(key = "browser.channel.failure", taskId = 1) {
  return {
    schema_version: 5,
    mode: "testing",
    task: {task_id: taskId, product_source_sha: "sha", autotests_sha: "sha", basis_id: "basis"},
    approvals: {stage_merge_confirmation: "CONFIRMED", automation_approval: "IMPLEMENT", delivery_approval: "NONE", acceptance_approval: "NONE", runtime_workers: 1},
    execution: {status: "COMPLETE"}, acceptance: {status: "PENDING"}, delivery: {status: "AWAITING_DELIVERY_APPROVAL"},
    phase: "VERDICT_READY",
    sources: [{id: "S", type: "BITRIX", status: "RESOLVED", sha256: "1"}],
    requirements: [{id: "R", source_id: "S", kind: "BEHAVIOR", actionable: true, oracle_id: "O", status: "PASS"}],
    oracle_decisions: [{id: "O", requirement_id: "R", status: "CONFIRMED", expected_result: "ok", evidence_ref: "source"}],
    context_review: {status: "READY_FOR_TESTING_AFTER_DEPLOY", inventory_complete: true, evidence_ref: "review", reviewed_basis_id: "TEMP"},
    preparation: {status: "CURRENT", evidence_ref: "prep"}, runtime_entry: {context_basis_id: "TEMP", evidence_ref: "entry"},
    waves: [{id: "W"}], runtime_evidence: [{id: "E"}], findings: [],
    scenarios: [{id: "SC", requirement_ids: ["R"], priority: "P2", status: "PASS", test_data: {class: "generated", owner: "qa", mutation_policy: "mutable", cleanup: {mode: "rollback"}, parallel_safety: {isolated: true}}}],
    skill_effects: [],
    process_effectiveness: {user_interventions_required: {count: 0, reasons: []}, autonomous_scenarios: {completed: 1, total: 1}, false_positive_failures: {count: 0, causes: []}, recovery: {attempts: 0, successful: 0}},
    knowledge_review: {status: "CANDIDATE", observations: [{id: "K", classification: "process_rule", disposition: "PROPOSE_POLICY", human_review: "PENDING", recurrence_key: key, occurrence_count: 1, source_refs: ["run"]}]},
    coordination_plan: {backend: "native-subagents", assignments: [{id: "X", role: "context-collector", participant_id: "x", client: "codex", scope: "context", write_mode: "READ_ONLY"}, {id: "C", role: "controller", participant_id: "c", scope: "all", write_mode: "SINGLE_WRITER"}, {id: "V", role: "independent-reviewer", participant_id: "v", scope: "review", write_mode: "READ_ONLY"}], receipts: [{assignment_id: "X", status: "COMPLETE", evidence_ref: "x"}, {assignment_id: "C", status: "COMPLETE", evidence_ref: "c"}, {assignment_id: "V", status: "COMPLETE", evidence_ref: "v"}]},
    knowledge_handoff: {status: "RECORDED", ledger_fingerprint: "pending"},
    knowledge_retrieval_v1: {status: "MATCHED", docs_sha: "d".repeat(40), artifact_queries: [{artifact: "slider-qa-requirements", query: "Принятое требование", receipt_ref: "qa-docs:fixture"}], selected_ids: ["REQ-EDITOR-FONT-001"], rejected_ids: []},
    runs: {targeted: [{id: "T"}], concurrency_smoke: {id: "SM", status: "PASS", workers: 1}, aggregate: [{id: "A", current: true, valid: true, status: "PASS", workers: 1, basis_id: "basis"}]}, verdict: {status: "PASS"},
  };
}

function validState(key, taskId = 1) {
  const state = terminalState(key, taskId);
  state.context_review.reviewed_basis_id = contextBasisId(state);
  state.runtime_entry.context_basis_id = state.context_review.reviewed_basis_id;
  return state;
}

test("ledger идемпотентен и требует review при повторении", async () => {
  const initial = {schema_version: 1, completed_cycles_since_review: 0, review_due: false, processed_cycle_hashes: [], recurrences: []};
  const firstState = await validState("browser.channel.failure");
  const first = mergeKnowledgeReview(initial, firstState);
  assert.equal(first.review_due, false);
  assert.deepEqual(mergeKnowledgeReview(first, firstState), first);
  const secondState = await validState("browser.channel.failure", 2);
  const second = mergeKnowledgeReview(first, secondState);
  assert.equal(second.review_due, true);
  assert.equal(second.recurrences[0].occurrence_count, 2);
});

test("необязательный review не создаёт фиктивный цикл ledger", () => {
  const initial = {schema_version: 1, completed_cycles_since_review: 0, review_due: false, processed_cycle_hashes: [], recurrences: []};
  const state = validState("optional.review");
  delete state.knowledge_review;
  assert.equal(mergeKnowledgeReview(initial, state), initial);
  state.knowledge_review = {status: "NOT_REVIEWED", observations: []};
  assert.equal(mergeKnowledgeReview(initial, state), initial);
});
