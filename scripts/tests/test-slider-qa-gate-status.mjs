import assert from "node:assert/strict";
import test from "node:test";

import { renderGateStatus } from "../render-slider-qa-gate-status.mjs";

function state() {
  return {
    schema_version: 3,
    mode: "context-review",
    task: {task_id: 27854, product_source_sha: null, autotests_sha: null},
    approvals: {stage_merge_confirmation: "UNCONFIRMED", automation_approval: "IMPLEMENT", delivery_approval: "NONE", acceptance_approval: "NONE", runtime_workers: 1},
    execution: {status: "ANALYZING"},
    acceptance: {status: "PENDING"},
    delivery: {status: "AWAITING_DELIVERY_APPROVAL"},
    phase: "INTAKE_READY",
    context_review: {status: "NEEDS_CLARIFICATION", reason: "Требуется уточнение дизайнера"},
    sources: [{id: "SRC-1", type: "FIGMA_DESIGN", status: "RESOLVED", sha256: "1"}],
    requirements: [{id: "REQ-1", source_id: "SRC-1", kind: "BEHAVIOR", actionable: true, oracle_id: "ORC-1", status: "PLANNED"}],
    oracle_decisions: [{id: "ORC-1", requirement_id: "REQ-1", status: "AMBIGUOUS"}],
    waves: [],
    runtime_evidence: [],
    findings: [],
    runs: {targeted: [], concurrency_smoke: null, aggregate: []},
    verdict: null,
  };
}

test("compact status не выдаёт незакрытый denominator за завершённый", () => {
  const rendered = renderGateStatus(state());
  assert.match(rendered, /Requirements\s+0\/1 — denominator не закрыт/);
  assert.match(rendered, /Verdict\s+PENDING/);
  assert.match(rendered, /Knowledge review\s+N\/A/);
  assert.match(rendered, /Acceptance\s+PENDING/);
});
