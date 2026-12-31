import assert from "node:assert/strict";
import {renderGateStatus, resumeSummary} from "../render-slider-qa-gate-status.mjs";
import test from "node:test";

import {validateTaskState, contextBasisId, validateRegularTaskEvidence, validateScenarioCoverage, validateTaskRegression} from "../validate-slider-qa-task-state.mjs";

function regularEvidence(client = "codex") {
  return {
    workflow_profile: "regular-task-v1", mode: "testing", phase: "VERDICT_READY",
    task: {basis_id: "basis-1"}, verdict: {status: "PASS"},
    sources: [{id: "SRC-1"}], requirements: [{id: "REQ-1", source_id: "SRC-1"}],
    regular_task_v1: {client,
      regression: {basis_id: "basis-1", docs_sha: "d".repeat(40), docs_receipt_ref: "docs:read",
        impact_ref: "graph:impact", change_ids: ["SCN-1"], adjacent_ids: [],
        no_adjacent: {reason: "Зависимые критические пути не выявлены", evidence_ref: "impact:1"}},
      coverage: {basis_id: "basis-1", scenario_ids: ["SCN-1"],
        sources: ["slider-web-editor", "flask-slider-webeditor"].map(repository => ({repository, sha: "a".repeat(40), evidence_ref: "source:1"})),
        branches: [{id: "B-1", source_ref: "source:1", symbol: "save", scenario_ids: ["SCN-1"]}]},
      channels: [{id: "ui", status: "AVAILABLE", adapter: "playwright", receipt_ref: "probe:1", required_for: ["SCN-1"]}],
      source_review: [{source_id: "SRC-1", disposition: "APPLIED", requirement_ids: ["REQ-1"], evidence_ref: "media:review-1"}],
      timing: {active_seconds: 60, deploy_wait_seconds: 0, first_runtime_seconds: 20}},
    scenarios: [{id: "SCN-1", purpose: "change",
      reuse_review: {decision: "reuse", reason: "Контракт не изменён", inventory_ref: "inventory:1", candidate_nodeids: ["tests/test_save.py::test_save"]},
      oracle_review: {baseline_sha256: "e".repeat(64), current_sha256: "e".repeat(64), baseline_ref: "docs:oracle", current_ref: "test:assertions"},
      execution: {basis_id: "basis-1", started_at: "2026-11-19T00:00:00Z", finished_at: "2026-11-19T00:01:00Z", evidence_ref: "run:1"},
      requirement_ids: ["REQ-1"], automation: {nodeid: "tests/test_save.py::test_save", basis_id: "basis-1", status: "PASS", evidence_ref: "pytest:1"}, required: true, status: "PASS", expected_result: "Сохранённое значение восстановлено",
      oracle_source_ref: "bitrix:comment-1", required_channels: ["ui"],
      observations: [{channel_id: "ui", basis_id: "basis-1", evidence_ref: "reload:1"}]}],
  };
}

for (const client of ["codex", "opencode"]) {
  test(`regular evidence переносим в ${client}`, () => {
    assert.doesNotThrow(() => validateRegularTaskEvidence(regularEvidence(client)));
  });
}

test("приёмочный план требует ручной маршрут или явное решение по объёму", () => {
  const state = regularEvidence();
  state.regular_task_v1.scenario_review_version = 1;
  const [scenario] = state.scenarios;
  assert.throws(() => validateRegularTaskEvidence(state), /manual_check/);
  scenario.check_role = "acceptance";
  scenario.manual_check = {mode: "controlled", steps_ref: "steps:500"};
  assert.throws(() => validateRegularTaskEvidence(state), /решение по объёму/);
  scenario.manual_check = {mode: "ui", steps_ref: "steps:navigation"};
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
});

test("диагностический отказ не меняет PASS и не закрывает обязательный критерий", () => {
  const state = regularEvidence();
  state.regular_task_v1.scenario_review_version = 1;
  Object.assign(state.scenarios[0], {check_role: "acceptance", manual_check: {mode: "ui", steps_ref: "steps:1"}});
  const diagnostic = {...state.scenarios[0], id: "SCN-DIAG", required: false, check_role: "diagnostic",
    manual_check: {mode: "controlled", steps_ref: "steps:500"}, status: "FAIL", automation: null,
    reuse_review: {decision: "new", reason: "Диагностика отказа", inventory_ref: "inventory:1", candidate_nodeids: []}};
  state.scenarios.push(diagnostic);
  state.regular_task_v1.coverage.scenario_ids.push(diagnostic.id);
  state.regular_task_v1.regression.change_ids.push(diagnostic.id);
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
  diagnostic.required = true;
  assert.throws(() => validateRegularTaskEvidence(state), /диагностический scenario/);
  diagnostic.required = false;
  state.regular_task_v1.coverage.branches[0].scenario_ids = [diagnostic.id];
  assert.throws(() => validateScenarioCoverage(state), /white-box branch/);
});

for (const [label, mutate, expected] of [
  ["скачанный screenshot без анализа", s => {s.regular_task_v1.source_review = [];}, /source inventory/],
  ["HTTP 200 вместо UI", s => {s.scenarios[0].observations[0].channel_id = "api";}, /обязательный ui/],
  ["stale run", s => {s.scenarios[0].observations[0].basis_id = "old";}, /обязательный ui/],
  ["чужое требование media", s => {s.requirements[0].source_id = "OTHER";}, /provenance/],
  ["blocked обязательный путь", s => {s.scenarios[0].status = "BLOCKED";}, /непроверенным scenario/],
  ["пропуск как exclusion", s => {s.scenarios[0].status = "EXCLUDED";}, /непроверенным scenario/],
  ["неизвестное время как отрицательное", s => {s.regular_task_v1.timing.active_seconds = -1;}, /timing/],
]) {
  test(`regular gate отклоняет: ${label}`, () => {
    const state = regularEvidence(); mutate(state);
    assert.throws(() => validateRegularTaskEvidence(state), expected);
  });
}

test("optional source отсутствует; UNKNOWN метрика не становится нулём", () => {
  const state = regularEvidence();
  state.regular_task_v1.timing.first_runtime_seconds = null;
  state.regular_task_v1.timing.unknown_reason = "Исторический run без timestamp";
  state.regular_task_v1.channels.push({id: "wiki", status: "NOT_APPLICABLE", required_for: [], reason: "Ссылки нет"});
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
});

test("context-review готовит candidate до deploy и ждёт пользователя", () => {
  const state = regularEvidence();
  state.mode = "context-review";
  state.context_review = {status: "READY_FOR_TESTING_AFTER_DEPLOY"};
  assert.throws(() => validateRegularTaskEvidence(state), /ветку\/SHA candidate/);
  state.deployment_candidate_v1 = {
    repository: "gitlab:editor", branch: "task-1", commit: "a".repeat(40),
    task_source_ref: "bitrix:branch-comment", remote_receipt_ref: "gitlab:head-1",
    verified_at: "2026-10-02T10:00:00Z", status: "WAITING_USER_CONFIRMATION",
  };
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
  state.branch_commit = "b".repeat(40);
  assert.throws(() => validateRegularTaskEvidence(state), /расходится/);
  state.branch_commit = state.deployment_candidate_v1.commit;
  state.deployment_candidate_v1.status = "DEPLOYED";
  assert.throws(() => validateRegularTaskEvidence(state), /ожидание подтверждения/);
});

test("регулярный контракт проверяется внутри полного v5 gate", () => {
  const state = v5State();
  const regular = regularEvidence();
  state.workflow_profile = regular.workflow_profile;
  state.regular_task_v1 = regular.regular_task_v1;
  state.regular_task_v1.channels[0].required_for = [state.scenarios[0].id];
  state.regular_task_v1.coverage.scenario_ids = [state.scenarios[0].id];
  state.regular_task_v1.regression.change_ids = [state.scenarios[0].id];
  for (const field of ["purpose", "reuse_review", "oracle_review", "execution"]) state.scenarios[0][field] = regular.scenarios[0][field];
  state.regular_task_v1.coverage.branches[0].scenario_ids = [state.scenarios[0].id];
  state.scenarios[0].automation = regular.scenarios[0].automation;
  Object.assign(state.scenarios[0], {
    required: true, expected_result: "Шрифт сохранён после reopen", oracle_source_ref: "wiki:revision-1",
    required_channels: ["ui"], observations: regular.scenarios[0].observations,
  });
  assert.doesNotThrow(() => validateTaskState(state));
  state.scenarios[0].observations = [];
  assert.throws(() => validateTaskState(state), /обязательный ui/);
});

function readyState() {
  return {
    schema_version: 2,
    task: {task_id: 24182, product_source_sha: "abc", autotests_sha: "def", basis_id: "basis-1"},
    approvals: {stage_merge_confirmation: "CONFIRMED", automation_approval: "IMPLEMENT",
      delivery_approval: "NONE", acceptance_approval: "NONE", runtime_workers: 1},
    execution: {status: "ANALYZING"},
    acceptance: {status: "PENDING"},
    delivery: {status: "AWAITING_DELIVERY_APPROVAL"},
    phase: "VERDICT_READY",
    sources: [{id: "SRC-1", type: "BITRIX_COMMENT", status: "RESOLVED", sha256: "1"}],
    requirements: [{
      id: "REQ-1",
      source_id: "SRC-1",
      kind: "BEHAVIOR",
      actionable: true,
      oracle_id: "ORC-1",
      status: "PASS",
    }],
    oracle_decisions: [{
      id: "ORC-1",
      requirement_id: "REQ-1",
      status: "CONFIRMED",
      expected_result: "Формат применяется к выделенному тексту",
    }],
    waves: [{id: "WAVE-1"}],
    runtime_evidence: [{id: "RUN-EV-1"}],
    findings: [],
    runs: {
      targeted: [{id: "TARGET-1", status: "PASS"}],
      concurrency_smoke: {id: "SMOKE-1", status: "PASS", workers: 1},
      aggregate: [{id: "AGG-1", status: "PASS", valid: true, current: true, workers: 1, basis_id: "basis-1"}],
    },
    verdict: {status: "PASS"},
  };
}

function reviewedState(mode = "context-review") {
  const state = readyState();
  state.schema_version = 3;
  state.mode = mode;
  state.oracle_decisions[0].evidence_ref = "wiki:revision-1";
  state.context_review = {status: "READY_FOR_TESTING_AFTER_DEPLOY", inventory_complete: true,
    evidence_ref: "review:1", reviewed_basis_id: contextBasisId(state)};
  if (mode === "context-review") {
    state.phase = "ORACLE_READY";
    state.approvals.stage_merge_confirmation = "UNCONFIRMED";
    state.task.product_source_sha = null;
    state.task.autotests_sha = null;
    state.waves = [];
    state.runtime_evidence = [];
    state.runs = {targeted: [], aggregate: []};
    state.verdict = null;
  } else {
    state.preparation = {status: "CURRENT", evidence_ref: "preparation:1"};
    state.runtime_entry = {context_basis_id: state.context_review.reviewed_basis_id, evidence_ref: "runtime-entry:1"};
  }
  return state;
}

function v4State() {
  const state = reviewedState("testing");
  state.schema_version = 4;
  state.scenarios = [{
    id: "SCN-FONT-PERSISTENCE",
    requirement_ids: ["REQ-1"],
    priority: "P1",
    status: "PASS",
    test_data: {
      class: "disposable_copy",
      fixture_id: "presentation-fonts-base",
      owner: "qa_account",
      mutation_policy: "copy_before_change",
      cleanup: {mode: "delete_copy"},
      parallel_safety: {isolated: true, namespace: "run-id"},
    },
    test_design_basis: {
      methodology_refs: [{id: "K-OKKEN-FIXTURE-LIFECYCLE", applied_to: "fixture lifecycle"}],
      practice_refs: [],
      selection_reason: "Дорогая исходная презентация сохраняется, изменяется только копия",
    },
  }];
  state.skill_effects = [];
  state.knowledge_review = {status: "NO_REUSABLE_LESSON", observations: []};
  state.process_effectiveness = {
    user_interventions_required: {count: 0, reasons: []},
    autonomous_scenarios: {completed: 1, total: 1},
    false_positive_failures: {count: 0, causes: []},
    recovery: {attempts: 0, successful: 0, repeated_causes: []},
  };
  return state;
}

function branchState() {
  const state = reviewedState("testing");
  state.deploy_source = "branch";
  state.branch = "codex/qa-batch-example";
  state.branch_commit = "a".repeat(40);
  state.deployed_commit = state.branch_commit;
  state.task.product_source_sha = state.branch_commit;
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  state.deploy_receipt = {confirmed: true, reference: "runtime:checked", at: "2026-09-29T00:00:00Z"};
  state.context_review.reviewed_basis_id = contextBasisId(state);
  state.runtime_entry.context_basis_id = state.context_review.reviewed_basis_id;
  return state;
}

test("возобновление сохраняет доказанный сценарий только на той же основе и в той же среде", () => {
  const previous = branchState();
  previous.scenarios = regularEvidence().scenarios;
  const current = structuredClone(previous);
  assert.deepEqual(resumeSummary(previous, current).completed, [{id: "SCN-1", evidence_ref: "run:1"}]);
  current.preparation.evidence_ref = "preparation:other-environment";
  const view = resumeSummary(previous, current);
  assert.equal(view.status, "DELTA_REVIEW_REQUIRED");
  assert.deepEqual(view.completed, []);
  assert.equal(view.pending[0].id, "SCN-1");
  current.branch_commit = current.deployed_commit = current.task.product_source_sha = "b".repeat(40);
  assert.equal(resumeSummary(previous, current).status, "DELTA_REVIEW_REQUIRED");
  current.task.task_id = 29284;
  current.context_review.reviewed_basis_id = contextBasisId(current);
  current.runtime_entry.context_basis_id = current.context_review.reviewed_basis_id;
  assert.throws(() => resumeSummary(previous, current), /разным задачам/);
});

test("branch runtime проходит до stage merge при доказанном deploy", () => {
  assert.doesNotThrow(() => validateTaskState(branchState()));
});

for (const [label, mutate] of [
  ["ack без завершения", s => {s.deploy_receipt.confirmed = false;}],
  ["другая сборка", s => {s.deployed_commit = "b".repeat(40);} ],
  ["короткий SHA", s => {s.branch_commit = "aaaa";}],
  ["нет source binding", s => {s.task.product_source_sha = "b".repeat(40);} ],
]) {
  test(`branch runtime блокирован: ${label}`, () => {
    const state = branchState(); mutate(state);
    assert.throws(() => validateTaskState(state), /DEPLOY_BLOCKED/);
  });
}

function v5State() {
  const state = v4State();
  state.schema_version = 5;
  state.knowledge_retrieval_v1 = {
    status: "MATCHED", docs_sha: "d".repeat(40),
    artifact_queries: [{artifact: "slider-qa-requirements", query: "Принятое требование к сохранению шрифта", receipt_ref: "qa-docs:context-search-1"}],
    selected_ids: ["REQ-EDITOR-FONT-PERSISTENCE-001"], rejected_ids: [],
  };
  state.context_review.reviewed_basis_id = contextBasisId(state);
  state.runtime_entry.context_basis_id = state.context_review.reviewed_basis_id;
  state.coordination_plan = {
    backend: "native-subagents",
    assignments: [
      {id: "A-CONTEXT", role: "context-collector", participant_id: "context-1", client: "codex", scope: "Context delta-review", write_mode: "READ_ONLY"},
      {id: "A-CONTROLLER", role: "controller", participant_id: "controller", scope: "QA cycle", write_mode: "SINGLE_WRITER"},
      {id: "A-REVIEWER", role: "independent-reviewer", participant_id: "reviewer-1", scope: "Independent verdict review", write_mode: "READ_ONLY"},
    ],
    receipts: [
      {assignment_id: "A-CONTEXT", status: "COMPLETE", evidence_ref: "context:handoff"},
      {assignment_id: "A-CONTROLLER", status: "COMPLETE", evidence_ref: "state:controller"},
      {assignment_id: "A-REVIEWER", status: "COMPLETE", evidence_ref: "review:independent"},
    ],
  };
  state.knowledge_handoff = {status: "RECORDED", ledger_fingerprint: "sha256:ledger"};
  return state;
}

test("контракт 4 принимает адресные результаты без aggregate, но не устаревший SHA и не ранний PASS", () => {
  const state = v5State();
  state.qa_contract_version = 4;
  state.regression_package = {plan_ref: "plan:1", checks: {font: {scenario_id: state.scenarios[0].id}}};
  state.runs.aggregate = [];
  state.verdict.status = "FUNCTIONAL_PASS";
  state.scenarios[0].run_id = "TARGET-1";
  state.deployed_commit = state.task.product_source_sha = "b".repeat(40);
  Object.assign(state.runs.targeted[0], {valid: true, current: true, basis_id: state.task.basis_id,
    product_source_sha: state.deployed_commit, evidence_ref: "results:1"});
  assert.doesNotThrow(() => validateTaskState(state));
  state.verdict.status = "PASS";
  assert.throws(() => validateTaskState(state), /verdict/);
  state.verdict.status = "READY_FOR_MERGE";
  assert.throws(() => validateTaskState(state), /интеграция/);
  state.runs.targeted[0].product_source_sha = "c".repeat(40);
  assert.throws(() => validateTaskState(state), /результата сценария/);
});

test("v5 требует retrieval принятой QA-базы до ORACLE_READY", () => {
  const state = v5State();
  delete state.knowledge_retrieval_v1;
  assert.throws(() => validateTaskState(state), /knowledge_retrieval_v1/);
  state.knowledge_retrieval_v1 = {status: "NO_MATCH", docs_sha: "d".repeat(40), artifact_queries: [], selected_ids: [], rejected_ids: [], reason: "нет записи"};
  assert.throws(() => validateTaskState(state), /завершённый knowledge_retrieval_v1/);
});

test("v5 связывает context basis с docs SHA и выбранными IDs", () => {
  const state = v5State();
  const original = contextBasisId(state);
  state.knowledge_retrieval_v1.docs_sha = "e".repeat(40);
  assert.notEqual(contextBasisId(state), original);
  assert.throws(() => validateTaskState(state), /delta-review/);
});

test("v5 отклоняет retrieval без receipt и противоречивый выбор", () => {
  const state = v5State();
  state.knowledge_retrieval_v1.artifact_queries[0].receipt_ref = "";
  assert.throws(() => validateTaskState(state), /receipt/);
  state.knowledge_retrieval_v1.artifact_queries[0].receipt_ref = "qa-docs:context-search-1";
  state.knowledge_retrieval_v1.rejected_ids = [{id: state.knowledge_retrieval_v1.selected_ids[0], reason: "неактуально"}];
  assert.throws(() => validateTaskState(state), /противоречивые IDs/);
});

test("v5 проверяет раздельных участников и receipts назначенных помощников", () => {
  const state = v5State();
  assert.doesNotThrow(() => validateTaskState(state));
  state.coordination_plan.assignments[2].participant_id = "controller";
  assert.throws(() => validateTaskState(state), /отдельных участников/);
  state.coordination_plan.assignments[2].participant_id = "reviewer-1";
  state.coordination_plan.receipts[2].status = "PENDING";
  assert.throws(() => validateTaskState(state), /evidence всех назначенных ролей/);
});

test("v5 разрешает сбор контекста read-only агенту codex|opencode", () => {
  const state = v5State();
  state.coordination_plan.assignments[0].client = "opencode";
  assert.doesNotThrow(() => validateTaskState(state));
  state.coordination_plan.assignments[0].client = "gemini";
  assert.throws(() => validateTaskState(state), /read-only агентами/);
  state.coordination_plan.assignments[0].client = "opencode";
  state.coordination_plan.assignments[0].write_mode = "SINGLE_WRITER";
  assert.throws(() => validateTaskState(state), /read-only агентами/);
});

test("v5 несимметричный reviewer может ухудшить, но не улучшить вердикт", () => {
  const state = v5State();
  state.coordination_plan.reviewer_decision = {
    author_verdict: "PASS", reviewer_verdict: "FAIL", direction: "worse", reason: "oracle не подтверждён",
  };
  assert.doesNotThrow(() => validateTaskState(state));
  state.coordination_plan.reviewer_decision = {
    author_verdict: "FAIL", reviewer_verdict: "PASS", direction: "worse", reason: "x",
  };
  assert.throws(() => validateTaskState(state), /улучшить/);
  state.coordination_plan.reviewer_decision = {
    author_verdict: "PASS", reviewer_verdict: "PASS", direction: "worse", reason: "x",
  };
  assert.throws(() => validateTaskState(state), /direction/);
  state.coordination_plan.reviewer_decision = {
    author_verdict: "PASS", reviewer_verdict: "FAIL", direction: "worse", reason: "",
  };
  assert.throws(() => validateTaskState(state), /reason/);
});

test("v5 допускает только штатных субагентов", () => {
  const state = v5State();
  for (const backend of ["unsupported", "", null]) {
    state.coordination_plan.backend = backend;
    assert.throws(() => validateTaskState(state), /native-subagents/);
  }
});

test("v5 разрешает verdict без процессного knowledge handoff", () => {
  const state = v5State();
  delete state.knowledge_handoff;
  assert.doesNotThrow(() => validateTaskState(state));
});

test("context-review допускает ветку до merge и уже смерженную задачу без product SHA", () => {
  for (const merge of ["UNCONFIRMED", "CONFIRMED"]) {
    const state = reviewedState();
    state.approvals.stage_merge_confirmation = merge;
    assert.doesNotThrow(() => validateTaskState(state));
  }
});

test("context-review запрещает runtime, preparation и delivery даже с ON_PASS", () => {
  for (const mutate of [
    s => { s.phase = "FIRST_RUNTIME_EVIDENCE"; },
    s => { s.runtime_evidence.push({id: "runtime"}); },
    s => { s.runs.targeted.push({id: "test"}); },
    s => { s.preparation = {status: "CURRENT"}; },
    s => { s.delivery.status = "COMPLETE"; },
    s => { s.verdict = {status: "PASS"}; },
  ]) {
    const state = reviewedState();
    state.approvals.delivery_approval = "ON_PASS";
    mutate(state);
    assert.throws(() => validateTaskState(state), /context-review не разрешает/);
  }
});

test("полный inventory не означает согласованность: вопросы и недоступные источники", () => {
  for (const status of ["NEEDS_CLARIFICATION", "CONTEXT_BLOCKED"]) {
    const state = reviewedState();
    state.phase = "INTAKE_READY";
    state.context_review = {status, reason: "Нужен ответ аналитика"};
    state.oracle_decisions[0].status = "AMBIGUOUS";
    assert.doesNotThrow(() => validateTaskState(state));
    state.phase = "ORACLE_READY";
    assert.throws(() => validateTaskState(state), /ORACLE_READY/);
  }
});

test("готовность отклоняет ambiguity, BLOCKED source и неподтверждённое исключение", () => {
  for (const mutate of [
    s => { s.oracle_decisions[0].status = "AMBIGUOUS"; },
    s => { s.sources[0].status = "BLOCKED"; },
    s => { s.oracle_decisions[0].status = "EXCLUDED"; },
    s => { s.context_review.inventory_complete = false; },
  ]) {
    const state = reviewedState();
    mutate(state);
    state.context_review.reviewed_basis_id = contextBasisId(state);
    assert.throws(() => validateTaskState(state));
  }
});

test("изменение требований снимает готовность, merge и результаты тестов её не меняют", () => {
  const state = reviewedState();
  const basis = contextBasisId(state);
  state.task.product_source_sha = "new-stage";
  state.requirements[0].status = "PLANNED";
  assert.equal(contextBasisId(state), basis);
  state.sources[0].sha256 = "updated-wiki";
  assert.throws(() => validateTaskState(state), /delta-review/);
});

test("testing продолжает тот же контекст, но требует merge и preparation перед runtime", () => {
  const state = reviewedState("testing");
  assert.doesNotThrow(() => validateTaskState(state));
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  assert.throws(() => validateTaskState(state), /WAITING_STAGE_MERGE/);
  state.approvals.stage_merge_confirmation = "CONFIRMED";
  delete state.preparation;
  assert.throws(() => validateTaskState(state), /QA_RUN_PREPARATION/);
});

test("вопрос из runtime сохраняет независимые проверки, но блокирует PASS", () => {
  const state = reviewedState("testing");
  state.context_review.status = "NEEDS_CLARIFICATION";
  state.context_review.reason = "Обнаружено новое противоречие";
  state.phase = "WAVE_COMPLETE";
  state.verdict = null;
  assert.doesNotThrow(() => validateTaskState(state));
  state.phase = "FIRST_RUNTIME_EVIDENCE";
  assert.doesNotThrow(() => validateTaskState(state));
  state.phase = "VERDICT_READY";
  state.verdict = {status: "PASS"};
  assert.throws(() => validateTaskState(state), /согласованный контекст/);
});

test("ранняя phase не скрывает runtime payload или verdict без merge", () => {
  const state = reviewedState("testing");
  state.phase = "INTAKE_READY";
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  delete state.preparation;
  assert.throws(() => validateTaskState(state), /runtime payload/);
  state.runtime_evidence = [];
  state.waves = [];
  state.runs = {targeted: [], aggregate: []};
  assert.throws(() => validateTaskState(state), /VERDICT_READY/);
});

test("runtime требует entry receipt, инфраструктурный BLOCKED до runtime его не требует", () => {
  const state = reviewedState("testing");
  delete state.runtime_entry;
  assert.throws(() => validateTaskState(state), /entry receipt/);
  state.phase = "PREPARING";
  state.runtime_evidence = [];
  state.waves = [];
  state.runs = {targeted: [], aggregate: []};
  state.verdict = null;
  state.execution = {
    status: "BLOCKED",
    reason: "Сборка кандидата завершилась ошибкой",
    technical_blocker: "BLOCKED_DEPLOY",
  };
  delete state.preparation;
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  assert.doesNotThrow(() => validateTaskState(state));
});

test("принимает согласованное terminal состояние", () => {
  assert.equal(validateTaskState(readyState()).current_aggregate, "AGG-1");
});

test("не считает заголовок функциональным требованием", () => {
  const state = readyState();
  state.requirements.push({
    id: "REQ-HEADER",
    source_id: "SRC-1",
    kind: "HEADER",
    actionable: true,
    status: "EXCLUDED",
  });
  assert.throws(() => validateTaskState(state), /не должен входить в denominator/);
});

test("не разрешает finding без подтверждённого oracle", () => {
  const state = readyState();
  state.oracle_decisions[0].status = "AMBIGUOUS";
  state.findings.push({
    id: "BUG-1",
    classification: "PRODUCT_BUG",
    oracle_id: "ORC-1",
    runtime_evidence_id: "RUN-EV-1",
  });
  assert.throws(() => validateTaskState(state), /без confirmed oracle/);
});

test("не разрешает aggregate без concurrency smoke", () => {
  const state = readyState();
  state.runs.concurrency_smoke.status = "FAIL";
  assert.throws(() => validateTaskState(state), /требует PASS concurrency smoke/);
});

test("не разрешает два current aggregate", () => {
  const state = readyState();
  state.runs.aggregate.push({id: "AGG-2", status: "PASS", current: true});
  assert.throws(() => validateTaskState(state), /ровно один current aggregate/);
});

test("разрешает доказанный FAIL по валидному aggregate", () => {
  const state = readyState();
  state.runs.aggregate[0].status = "FAIL";
  state.verdict.status = "FAIL";
  assert.equal(validateTaskState(state).current_aggregate, "AGG-1");
});

test("не разрешает BLOCKED как product verdict", () => {
  const state = readyState();
  state.runs.aggregate = [];
  state.verdict = {status: "BLOCKED", blocker_id: "BLOCK-1"};
  assert.throws(() => validateTaskState(state), /verdict отсутствует или некорректен/);
});

test("task-level BLOCKED разрешает только deploy error или merge conflict", () => {
  const state = reviewedState("testing");
  state.phase = "PREPARING";
  state.verdict = null;
  state.runtime_evidence = [];
  state.waves = [];
  state.runs = {targeted: [], aggregate: []};
  delete state.runtime_entry;
  delete state.preparation;
  state.execution = {status: "BLOCKED", reason: "Нет oracle", technical_blocker: "ORACLE_GAP"};
  assert.throws(() => validateTaskState(state), /только для deploy error или stage merge conflict/);
});

test("merge gate останавливает до intake, подготовка допускает незавершённый state", () => {
  const state = readyState();
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  assert.throws(() => validateTaskState(state), /WAITING_STAGE_MERGE/);
  state.phase = "PREPARING";
  state.verdict = null;
  state.sources[0].status = "PENDING";
  assert.doesNotThrow(() => validateTaskState(state));
});

test("owned dirty diff не мешает QA, NONE и конфликт блокируют delivery", () => {
  const state = readyState();
  state.delivery.clean = false;
  assert.doesNotThrow(() => validateTaskState(state));
  state.phase = "DELIVERY_READY";
  state.delivery.preflight_passed = true;
  assert.throws(() => validateTaskState(state), /delivery запрещён/);
  state.approvals.delivery_approval = "COMMIT_MERGE_PUSH";
  state.approvals.conflict = true;
  assert.throws(() => validateTaskState(state), /delivery запрещён/);
  state.approvals.conflict = false;
  assert.throws(() => validateTaskState(state), /Доставка в main требует приёмки/);
  state.approvals.acceptance_approval = "ACCEPTED";
  state.acceptance = {status: "ACCEPTED", evidence: "user:accepted"};
  assert.doesNotThrow(() => validateTaskState(state));
});

test("ON_PASS требует отдельной acceptance и закрытых gates", () => {
  const state = readyState();
  state.phase = "DELIVERY_READY";
  state.approvals.delivery_approval = "ON_PASS";
  state.delivery.preflight_passed = true;
  assert.throws(() => validateTaskState(state), /ON_PASS delivery/);
  state.approvals.acceptance_approval = "ON_PASS";
  state.acceptance = {status: "ACCEPTED", gates_passed: true};
  assert.doesNotThrow(() => validateTaskState(state));
  state.verdict.status = "FAIL";
  assert.throws(() => validateTaskState(state), /условная acceptance/);
});

test("известный неизменившийся дефект не отменяет PASS, новый или незакрытый scope отменяет", () => {
  const state = readyState();
  state.findings.push({id: "KNOWN-1", classification: "KNOWN_XFAIL", oracle_id: "ORC-1",
    runtime_evidence_id: "RUN-EV-1", known_issue_ref: "issue/1", same_symptom: true,
    in_fix_scope: false, worsened: false, blocking: false});
  state.requirements[0].status = "KNOWN_XFAIL";
  state.requirements[0].finding_id = "KNOWN-1";
  assert.doesNotThrow(() => validateTaskState(state));
  state.findings[0].in_fix_scope = true;
  assert.throws(() => validateTaskState(state), /non-blocking/);
  state.findings[0].classification = "PRODUCT_BUG";
  state.requirements[0].status = "NEW_DEFECT";
  assert.throws(() => validateTaskState(state), /PASS несовместим/);
  state.findings = [];
  state.requirements[0].status = "ORACLE_BLOCKED";
  assert.throws(() => validateTaskState(state), /PASS несовместим/);
});

test("readiness smoke не разрешает workers сверх approval", () => {
  const state = readyState();
  state.runs.concurrency_smoke.workers = 4;
  state.runs.aggregate[0].workers = 4;
  assert.throws(() => validateTaskState(state), /workers превышает/);
  state.approvals.runtime_workers = 4;
  assert.doesNotThrow(() => validateTaskState(state));
  state.runs.aggregate[0].workers = 3;
  assert.throws(() => validateTaskState(state), /не совпадает/);
});

test("agent review не заменяет human approval Figma baseline", () => {
  const state = readyState();
  state.sources[0].type = "FIGMA_DESIGN";
  state.approvals.acceptance_approval = "ON_PASS";
  state.acceptance = {status: "ACCEPTED", gates_passed: true,
    figma_review: {status: "PASS", baseline_approval: "AGENT", receipt: "review.json"}};
  assert.throws(() => validateTaskState(state), /human baseline/);
  state.acceptance.figma_review.baseline_approval = "HUMAN";
  assert.doesNotThrow(() => validateTaskState(state));
});

test("изменение basis инвалидирует aggregate, история v1 не разрешает delivery", () => {
  const state = readyState();
  state.task.basis_id = "basis-2";
  assert.throws(() => validateTaskState(state), /устаревший basis_id/);
  state.schema_version = 1;
  assert.doesNotThrow(() => validateTaskState(state));
  state.phase = "DELIVERY_READY";
  assert.throws(() => validateTaskState(state), /schema_version=2/);
});

test("COMMIT_ONLY не расширяет delivery, COMPLETE требует clean и evidence", () => {
  const state = readyState();
  state.phase = "DELIVERY_READY";
  state.approvals.delivery_approval = "COMMIT_ONLY";
  state.delivery.preflight_passed = true;
  assert.throws(() => validateTaskState(state), /COMMIT_ONLY/);
  state.delivery.action = "COMMIT_ONLY";
  assert.doesNotThrow(() => validateTaskState(state));
  state.delivery.docs_mode = "current";
  assert.throws(() => validateTaskState(state), /COMMIT_ONLY/);
  state.delivery.docs_mode = "none";
  state.delivery.status = "COMPLETE";
  assert.throws(() => validateTaskState(state), /clean и evidence/);
  state.delivery.clean = true;
  state.delivery.evidence = "commit-receipt.json";
  assert.doesNotThrow(() => validateTaskState(state));
});

test("v4 принимает изолированную disposable fixture и provenance P1", () => {
  const state = v4State();
  assert.equal(validateTaskState(state).scenarios, 1);
});

test("v4 запрещает изменять persistent fixture без copy policy", () => {
  const state = v4State();
  state.scenarios[0].test_data.class = "persistent_fixture";
  state.scenarios[0].test_data.mutation_policy = "mutable";
  state.scenarios[0].test_data.cleanup.mode = "preserve";
  assert.throws(() => validateTaskState(state), /persistent_fixture/);
});

test("v4 требует cleanup disposable copy и основание P0/P1", () => {
  const state = v4State();
  state.scenarios[0].test_data.cleanup.mode = "preserve";
  assert.throws(() => validateTaskState(state), /disposable_copy/);
  state.scenarios[0].test_data.cleanup.mode = "delete_copy";
  state.scenarios[0].test_design_basis.methodology_refs = [];
  assert.throws(() => validateTaskState(state), /test_design_basis/);
});

test("v4 отклоняет неизвестную methodology card", () => {
  const state = v4State();
  state.scenarios[0].test_design_basis.methodology_refs[0].id = "K-NOT-EXISTS";
  assert.throws(() => validateTaskState(state), /неизвестная methodology_ref/);
});

test("v4 требует isolation или явный collision risk для parallel run", () => {
  const state = v4State();
  state.approvals.runtime_workers = 2;
  state.runs.concurrency_smoke.workers = 2;
  state.runs.aggregate[0].workers = 2;
  state.scenarios[0].test_data.parallel_safety = {isolated: false};
  assert.throws(() => validateTaskState(state), /parallel run/);
  state.scenarios[0].test_data.parallel_safety.collision_risk = "Общий внешний объект, runtime выполняется serial";
  assert.doesNotThrow(() => validateTaskState(state));
});

test("v4 допускает verdict без process metrics", () => {
  const state = v4State();
  delete state.process_effectiveness;
  assert.doesNotThrow(() => validateTaskState(state));
});

test("v4 выносит reusable knowledge за пределы verdict", () => {
  const state = v4State();
  state.knowledge_review = {status: "NOT_REVIEWED", observations: []};
  assert.doesNotThrow(() => validateTaskState(state));
  delete state.knowledge_review;
  assert.doesNotThrow(() => validateTaskState(state));
});

test("v4 не продвигает product truth и локальное окружение в общие skills", () => {
  for (const classification of ["product_specific", "environment_local"]) {
    const state = v4State();
    state.knowledge_review = {status: "CANDIDATE", observations: [{
      id: `OBS-${classification}`,
      classification,
      source_refs: ["skill-effect:1"],
      recurrence_key: classification,
      occurrence_count: 1,
      disposition: "PROPOSE_SKILL",
      human_review: "PENDING",
    }]};
    assert.throws(() => validateTaskState(state), /принадлежит/);
  }
});

test("v4 promotion требует повторяемость, human review и regression evidence", () => {
  const state = v4State();
  const observation = {
    id: "OBS-TOOL-DISCOVERY",
    classification: "process_rule",
    source_refs: ["skill-effect:SE-1", "process-metric:recovery"],
    recurrence_key: "hidden-tool-discovery",
    occurrence_count: 1,
    disposition: "PROPOSE_SKILL",
    human_review: "PENDING",
  };
  state.knowledge_review = {status: "PROMOTED", observations: [observation]};
  assert.throws(() => validateTaskState(state), /promotion требует/);
  observation.human_review = "APPROVED";
  observation.target_path = "agents/slider-ai-qa/skills/graphify-first/SKILL.md";
  observation.regression_evidence = "scripts/check-agent-prompt-regression.js";
  assert.throws(() => validateTaskState(state), /единичный урок/);
  observation.occurrence_count = 2;
  assert.doesNotThrow(() => validateTaskState(state));
});

test("v4 не разрешает aggregate с незавершённым сценарием", () => {
  const state = v4State();
  state.scenarios[0].status = "IN_PROGRESS";
  assert.throws(() => validateTaskState(state), /не завершены scenarios/);
});

test("итоговый PASS требует успешного сценария переданного пакета на stage", () => {
  const state = stageRegressionState();
  Object.assign(state, {qa_contract_version: 4, testing_run_id: "testing:1", integration_review_ref: "merge:1",
    regression_package: {plan_ref: "plan:1", checks: {font: {scenario_id: state.scenarios[0].id}}},
    verdict: {status: "PASS"}});
  assert.throws(() => validateTaskState(state), /передачу/);
  state.scenarios[0].status = "PASS";
  assert.doesNotThrow(() => validateTaskState(state));
});

function stageRegressionState() {
  const state = v5State();
  state.mode = "stage-regression";
  state.deploy_source = "stage";
  state.task.product_source_sha = "a".repeat(40);
  state.deployed_commit = state.task.product_source_sha;
  state.deploy_receipt = {confirmed: true, reference: "user:stage-deployed", at: "2026-10-08T00:00:00Z"};
  state.verdict = null;
  state.runs.aggregate = [];
  state.runs.concurrency_smoke = null;
  state.runs.targeted = [{id: "STAGE-RUN", status: "PASS", current: true, valid: true,
    basis_id: state.task.basis_id, product_source_sha: state.task.product_source_sha, workers: 1}];
  state.stage_regression = {status: "PASS", basis_id: state.task.basis_id, evidence_ref: "stage:report",
    scope: [{requirement_id: "REQ-1", status: "PASS", evidence_ref: "stage:readback", run_id: "STAGE-RUN"}]};
  // Stage-regression проверяет правки задачи и затронутые критические пути,
  // но не выдаёт результат непроверенного полного scope.
  state.requirements[0].status = "PLANNED";
  state.scenarios[0].status = "PLANNED";
  state.coordination_plan.assignments = state.coordination_plan.assignments.filter(x => x.role === "controller");
  state.coordination_plan.receipts = state.coordination_plan.receipts.filter(x => x.assignment_id === "A-CONTROLLER");
  delete state.knowledge_review;
  delete state.skill_effects;
  delete state.process_effectiveness;
  delete state.knowledge_handoff;
  return state;
}

function deliveredStageRegressionState() {
  const state = stageRegressionState();
  state.phase = "DELIVERY_READY";
  state.approvals.delivery_approval = "COMMIT_MERGE_PUSH";
  state.approvals.acceptance_approval = "ACCEPTED";
  state.acceptance = {status: "ACCEPTED", evidence: "user:accepted-stage-regression", gates_passed: true};
  state.delivery = {status: "COMPLETE_REGRESSION", clean: true, preflight_passed: true,
    evidence_ref: "git:delivery-receipt", branch: "main", head_sha: "b".repeat(40), remote_sha: "b".repeat(40)};
  return state;
}

test("один Controller завершает QA без помощников и процессных метрик", () => {
  const state = v5State();
  state.coordination_plan.assignments = state.coordination_plan.assignments.filter(x => x.role === "controller");
  state.coordination_plan.receipts = state.coordination_plan.receipts.filter(x => x.assignment_id === "A-CONTROLLER");
  for (const field of ["skill_effects", "knowledge_review", "knowledge_handoff", "process_effectiveness"]) delete state[field];
  assert.doesNotThrow(() => validateTaskState(state));
  state.coordination_plan.receipts = [];
  assert.throws(() => validateTaskState(state), /evidence всех назначенных/);
});

test("regular verdict не требует сбора timing", () => {
  const state = regularEvidence("codex");
  delete state.regular_task_v1.timing;
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
});

test("stage-regression не требует aggregate и не меняет product verdict", () => {
  const state = stageRegressionState();
  const before = structuredClone(state);
  assert.equal(validateTaskState(state).stage_regression, "PASS");
  assert.deepEqual(state, before);
  assert.equal(validateTaskState(deliveredStageRegressionState()).current_aggregate, null);
});

for (const [label, mutate, pattern] of [
  ["неподтверждённый merge", s => {s.approvals.stage_merge_confirmation = "UNCONFIRMED";}, /CONFIRMED/],
  ["другая сборка", s => {s.deployed_commit = "c".repeat(40);}, /source\/deployed SHA/],
  ["ack вместо deploy", s => {s.deploy_receipt.confirmed = false;}, /stage merge\/deploy/],
  ["устаревший run", s => {s.runs.targeted[0].basis_id = "old";}, /targeted run/],
  ["чужой run SHA", s => {s.runs.targeted[0].product_source_sha = "c".repeat(40);}, /targeted run/],
  ["нет run", s => {s.stage_regression.scope[0].run_id = "missing";}, /targeted run/],
  ["нет evidence", s => {s.stage_regression.scope[0].evidence_ref = "";}, /targeted run/],
  ["пустой scope", s => {s.stage_regression.scope = [];}, /непустой/],
  ["лишние workers", s => {s.runs.targeted[0].workers = 2;}, /workers/],
  ["чужое требование", s => {s.stage_regression.scope[0].requirement_id = "UNKNOWN";}, /oracle/],
  ["ложный PASS", s => {s.stage_regression.status = "FAIL";}, /расходится/],
  ["общий product PASS", s => {s.verdict = {status: "PASS"};}, /не формирует product verdict/],
  ["regression под видом testing", s => {s.mode = "testing";}, /только в stage-regression/],
  ["старый schema", s => {s.schema_version = 4;}, /schema_version=5/],
  ["runtime в ранней phase", s => {s.phase = "INTAKE_READY";}, /runtime phase/],
  ["нет preparation", s => {s.preparation = null;}, /QA_RUN_PREPARATION/],
]) {
  test(`stage-regression отклоняет: ${label}`, () => {
    const state = stageRegressionState(); mutate(state);
    assert.throws(() => validateTaskState(state), pattern);
  });
}

for (const [label, mutate] of [
  ["нет delivery approval", s => {s.approvals.delivery_approval = "NONE";}],
  ["условный approval", s => {s.approvals.delivery_approval = "ON_PASS";}],
  ["нет acceptance", s => {s.acceptance.status = "PENDING";}],
  ["нет пользовательского receipt", s => {s.acceptance.evidence = "";}],
  ["нет gates", s => {s.acceptance.gates_passed = false;}],
  ["conflict", s => {s.approvals.conflict = true;}],
  ["нет cleanup", s => {s.delivery.clean = false;}],
  ["нет preflight", s => {s.delivery.preflight_passed = false;}],
  ["нет delivery receipt", s => {s.delivery.evidence_ref = "";}],
  ["нет push", s => {s.delivery.remote_sha = "c".repeat(40);}],
  ["другая ветка", s => {s.delivery.branch = "codex/task";}],
  ["обычный COMPLETE", s => {s.delivery.status = "COMPLETE";}],
  ["FAIL", s => {s.stage_regression.status = s.stage_regression.scope[0].status = s.runs.targeted[0].status = "FAIL";}],
  ["BLOCKED", s => {s.stage_regression.status = s.stage_regression.scope[0].status = s.runs.targeted[0].status = "BLOCKED";}],
]) {
  test(`COMPLETE_REGRESSION отклоняет: ${label}`, () => {
    const state = deliveredStageRegressionState(); mutate(state);
    assert.throws(() => validateTaskState(state));
  });
}

test("FAIL stage-regression сохраняется без delivery", () => {
  const state = stageRegressionState();
  state.stage_regression.status = state.stage_regression.scope[0].status = state.runs.targeted[0].status = "FAIL";
  assert.equal(validateTaskState(state).stage_regression, "FAIL");
});

test("BLOCKED не является итогом stage-regression", () => {
  const state = stageRegressionState();
  state.stage_regression.status = state.stage_regression.scope[0].status = state.runs.targeted[0].status = "BLOCKED";
  assert.throws(() => validateTaskState(state), /stage_regression требует status/);
});

test("ранняя phase не обходит receipts при stage-regression delivery", () => {
  const state = deliveredStageRegressionState();
  state.phase = "FIRST_RUNTIME_EVIDENCE";
  state.coordination_plan.receipts = [];
  assert.throws(() => validateTaskState(state), /stage-regression delivery/);
});

test("подтверждённый текущий дефект запрещает PASS stage-regression и delivery", () => {
  const state = deliveredStageRegressionState();
  state.findings.push({id: "BUG-current", classification: "PRODUCT_BUG", oracle_id: "ORC-1",
    runtime_evidence_id: "RUN-EV-1", basis_id: state.task.basis_id});
  assert.throws(() => validateTaskState(state), /PRODUCT_BUG/);
});

test("компактный отчёт отделяет stage-regression, непроверенный scope и delivery", () => {
  const output = renderGateStatus(deliveredStageRegressionState());
  assert.match(output, /Verdict\s+NOT REASSESSED/);
  assert.match(output, /Stage regression\s+PASS/);
  assert.match(output, /Product scenarios\s+0\/1/);
  assert.match(output, /Delivery\s+COMPLETE_REGRESSION/);
});

test("stage-regression представляет ожидание deploy без фиктивного runtime", () => {
  const state = stageRegressionState();
  state.phase = "PREPARING";
  state.approvals.stage_merge_confirmation = "UNCONFIRMED";
  state.task.product_source_sha = null;
  delete state.deployed_commit;
  delete state.deploy_receipt;
  delete state.stage_regression;
  delete state.preparation;
  state.runtime_evidence = [];
  state.waves = [];
  state.runs.targeted = [];
  assert.equal(validateTaskState(state).stage_regression, "PENDING");
  state.delivery.status = "COMPLETE_REGRESSION";
  assert.throws(() => validateTaskState(state), /runtime phase/);
});

for (const [label, mutate, expected] of [
  ["удалённый сценарий", s => {s.scenarios = [];}, /inventory/],
  ["непокрытое требование", s => {s.requirements.push({id: "REQ-2"});}, /requirement/],
  ["ветвь без сценария", s => {s.regular_task_v1.coverage.branches[0].scenario_ids = [];}, /branch/],
  ["только frontend", s => {s.regular_task_v1.coverage.sources.pop();}, /монолита/],
  ["ручное исполнение вместо автотеста", s => {delete s.scenarios[0].automation;}, /автотест/],
  ["устаревший запуск", s => {s.scenarios[0].automation.basis_id = "old";}, /автотест/],
  ["падение автотеста при PASS", s => {s.scenarios[0].automation.status = "FAIL";}, /непрошедшим/],
]) {
  test(`полнота покрытия отклоняет: ${label}`, () => {
    const state = regularEvidence(); mutate(state);
    assert.throws(() => validateScenarioCoverage(state), expected);
  });
}
test("исключение автоматизации требует решения пользователя с trigger", () => {
  const state = regularEvidence(); delete state.scenarios[0].automation;
  state.scenarios[0].automation_decision = {status: "user", owner: "владелец", source: "решение", trigger: "новый seam"};
  assert.doesNotThrow(() => validateScenarioCoverage(state));
  delete state.scenarios[0].automation_decision.trigger;
  assert.throws(() => validateScenarioCoverage(state), /автотест/);
});

function regressionEvidence() {
  const state = regularEvidence();
  state.sources[0].status = "RESOLVED";
  const adjacent = structuredClone(state.scenarios[0]);
  adjacent.id = "SCN-2";
  adjacent.purpose = "adjacent";
  adjacent.dependency_ref = "graph:save-hydration";
  adjacent.qa_baseline = {repository: "slider-qa-docs", docs_sha: "d".repeat(40), status: "accepted",
    document_path: "docs/test-basis/persistence.md", receipt_ref: "docs:accepted-read", requirement_id: "REQ-1"};
  adjacent.execution.started_at = "2026-11-19T00:02:00Z";
  adjacent.execution.finished_at = "2026-11-19T00:03:00Z";
  state.scenarios.push(adjacent);
  state.regular_task_v1.regression.adjacent_ids = [adjacent.id];
  delete state.regular_task_v1.regression.no_adjacent;
  state.regular_task_v1.coverage.scenario_ids.push(adjacent.id);
  return state;
}

function earlyRequirementPassEvidence() {
  const state = regularEvidence();
  state.phase = "FIRST_RUNTIME_EVIDENCE";
  state.verdict = null;
  state.requirements[0].status = "PASS";
  const second = structuredClone(state.scenarios[0]);
  second.id = "SCN-2";
  state.scenarios.push(second);
  state.regular_task_v1.regression.change_ids.push(second.id);
  state.regular_task_v1.coverage.scenario_ids.push(second.id);
  state.regular_task_v1.coverage.branches[0].scenario_ids.push(second.id);
  return state;
}

for (const [label, mutate] of [
  ["непроверенный обязательный сценарий", s => {s.scenarios[1].status = "PLANNED"; delete s.scenarios[1].execution;}],
  ["падение обязательного сценария", s => {s.scenarios[1].status = "FAIL";}],
  ["заблокированный обязательный сценарий", s => {s.scenarios[1].status = "BLOCKED";}],
  ["отсутствует execution receipt", s => {delete s.scenarios[1].execution;}],
  ["устаревшее исполнение", s => {s.scenarios[1].execution.basis_id = "old";}],
  ["пустое evidence исполнения", s => {s.scenarios[1].execution.evidence_ref = "";}],
  ["пробелы вместо evidence исполнения", s => {s.scenarios[1].execution.evidence_ref = "   ";}],
  ["нет постоянного автотеста", s => {delete s.scenarios[1].automation; s.scenarios[1].reuse_review.decision = "extend";}],
  ["нет evidence автотеста", s => {delete s.scenarios[1].automation.evidence_ref;}],
  ["пустое evidence автотеста", s => {s.scenarios[1].automation.evidence_ref = "";}],
  ["пробелы вместо evidence автотеста", s => {s.scenarios[1].automation.evidence_ref = "   ";}],
  ["пустой node автотеста", s => {s.scenarios[1].automation.nodeid = "";}],
  ["node не является pytest-тестом", s => {s.scenarios[1].automation.nodeid = "report:PASS";}],
  ["упавший автотест", s => {s.scenarios[1].automation.status = "FAIL";}],
  ["автотест не запущен", s => {s.scenarios[1].automation.status = "NOT_RUN";}],
  ["устаревший автотест", s => {s.scenarios[1].automation.basis_id = "old";}],
  ["нет обязательных сценариев", s => {s.scenarios.forEach(item => {item.required = false;});}],
]) {
  test(`ранний requirement PASS отклоняет: ${label}`, () => {
    const state = earlyRequirementPassEvidence(); mutate(state);
    assert.throws(() => validateRegularTaskEvidence(state), /requirement REQ-1/);
  });
}

test("ранний requirement PASS требует все обязательные сценарии текущего basis", () => {
  assert.doesNotThrow(() => validateRegularTaskEvidence(earlyRequirementPassEvidence()));
});

test("исключение автоматизации при requirement PASS требует полного решения пользователя", () => {
  const state = earlyRequirementPassEvidence();
  delete state.scenarios[1].automation;
  state.scenarios[1].reuse_review.decision = "extend";
  state.scenarios[1].automation_decision = {status: "user", owner: "QA", source: "user:decision", trigger: "testability seam"};
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
  delete state.scenarios[1].automation_decision.trigger;
  assert.throws(() => validateRegularTaskEvidence(state), /requirement REQ-1/);
});

for (const field of ["owner", "source", "trigger"]) {
  test(`исключение автоматизации отклоняет пробелы вместо ${field}`, () => {
    const state = earlyRequirementPassEvidence();
    delete state.scenarios[1].automation;
    state.scenarios[1].reuse_review.decision = "extend";
    state.scenarios[1].automation_decision = {status: "user", owner: "QA", source: "user:decision", trigger: "testability seam"};
    state.scenarios[1].automation_decision[field] = "   ";
    assert.throws(() => validateRegularTaskEvidence(state), /requirement REQ-1/);
  });
}

test("подтверждённый product FAIL не запрещает выполненную автоматизацию", () => {
  const state = earlyRequirementPassEvidence();
  state.phase = "VERDICT_READY";
  state.verdict = {status: "FAIL"};
  state.requirements[0].status = "NEW_DEFECT";
  state.scenarios[1].status = "FAIL";
  state.scenarios[1].automation.status = "FAIL";
  assert.doesNotThrow(() => validateRegularTaskEvidence(state));
});

test("правка предшествует смежному регрессу по принятой QA-базе", () => {
  assert.doesNotThrow(() => validateRegularTaskEvidence(regressionEvidence()));
});

for (const [label, mutate, expected] of [
  ["нет плана", s => {delete s.regular_task_v1.regression;}, /regression требует/],
  ["исчез смежный сценарий", s => {s.regular_task_v1.regression.adjacent_ids = [];}, /scope/],
  ["один сценарий в двух наборах", s => {s.regular_task_v1.regression.change_ids.push("SCN-2");}, /scope/],
  ["нет причины зависимости", s => {delete s.scenarios[1].dependency_ref;}, /смежный scenario/],
  ["непринятая QA-база", s => {s.scenarios[1].qa_baseline.status = "candidate";}, /смежный scenario/],
  ["старая версия QA-базы", s => {s.scenarios[1].qa_baseline.docs_sha = "a".repeat(40);}, /смежный scenario/],
  ["чужое требование", s => {s.scenarios[1].qa_baseline.requirement_id = "OTHER";}, /смежный scenario/],
  ["нет reuse решения", s => {delete s.scenarios[1].reuse_review;}, /reuse\/extend\/new/],
  ["новый тест без анализа inventory", s => {s.scenarios[1].reuse_review.decision = "new"; delete s.scenarios[1].reuse_review.inventory_ref;}, /inventory/],
  ["reuse другого узла", s => {s.scenarios[1].reuse_review.candidate_nodeids = ["tests/test_other.py::test_other"];}, /candidate/],
  ["extend без кандидата", s => {s.scenarios[1].reuse_review.decision = "extend"; s.scenarios[1].reuse_review.candidate_nodeids = [];}, /candidate/],
  ["ожидание изменено молча", s => {s.scenarios[1].oracle_review.current_sha256 = "f".repeat(64);}, /REQUIREMENT_CHANGE/],
  ["старое evidence запуска", s => {s.scenarios[1].execution.basis_id = "old";}, /execution/],
  ["регресс начался раньше завершения правки", s => {s.scenarios[1].execution.started_at = "2026-11-19T00:00:30Z";}, /сначала завершить/],
  ["правка ещё не выполнена", s => {delete s.scenarios[0].execution; s.scenarios[0].status = "PLANNED"; s.phase = "FIRST_RUNTIME_EVIDENCE";}, /сначала завершить/],
  ["до verdict нет результата смежного", s => {delete s.scenarios[1].execution;}, /execution receipt/],
]) {
  test(`порядок и контракт отклоняют: ${label}`, () => {
    const state = regressionEvidence(); mutate(state);
    assert.throws(() => validateTaskRegression(state), expected);
  });
}

test("пустой смежный набор допустим только с доказанным impact review", () => {
  const state = regularEvidence();
  assert.doesNotThrow(() => validateTaskRegression(state));
  delete state.regular_task_v1.regression.no_adjacent;
  assert.throws(() => validateTaskRegression(state), /пустой смежный/);
});

test("изменение требования связано с прочитанным источником, а не с падением теста", () => {
  const state = regressionEvidence();
  const oracle = state.scenarios[1].oracle_review;
  oracle.current_sha256 = "f".repeat(64);
  oracle.change = {kind: "REQUIREMENT_CHANGE", source_id: "SRC-1", requirement_id: "REQ-1",
    source_ref: "bitrix:explicit-product-decision", owner: "Владелец продукта", reason: "Новая принятая версия требования"};
  assert.doesNotThrow(() => validateTaskRegression(state));
  oracle.change.source_id = "unread";
  assert.throws(() => validateTaskRegression(state), /REQUIREMENT_CHANGE/);
  oracle.change.source_id = "SRC-1"; oracle.change.kind = "ENVIRONMENT";
  assert.throws(() => validateTaskRegression(state), /REQUIREMENT_CHANGE/);
});

test("new и extend допустимы с причиной; FAIL правки не скрывает независимый регресс", () => {
  const state = regressionEvidence();
  state.scenarios[0].reuse_review.decision = "new";
  state.scenarios[0].reuse_review.candidate_nodeids = [];
  state.scenarios[1].reuse_review.decision = "extend";
  state.scenarios[0].status = "FAIL";
  state.verdict.status = "FAIL";
  assert.doesNotThrow(() => validateTaskRegression(state));
});

test("план использует ту же версию QA-базы, что и retrieval", () => {
  const state = regressionEvidence();
  state.knowledge_retrieval_v1 = {docs_sha: "a".repeat(40)};
  assert.throws(() => validateTaskRegression(state), /knowledge_retrieval/);
});

test("смежный набор ждёт последнюю проверку правки; внутри набора разрешена параллельность", () => {
  const state = regressionEvidence();
  const second = structuredClone(state.scenarios[0]); second.id = "SCN-3";
  state.scenarios.push(second); state.regular_task_v1.regression.change_ids.push(second.id);
  second.execution.finished_at = "2026-11-19T00:01:30Z";
  assert.doesNotThrow(() => validateTaskRegression(state));
  second.execution.finished_at = "2026-11-19T00:02:30Z";
  assert.throws(() => validateTaskRegression(state), /сначала завершить/);
});
