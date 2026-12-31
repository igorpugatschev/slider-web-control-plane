#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import {createHash} from "node:crypto";
import {fileURLToPath} from "node:url";

const repositoryRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const terminalRequirementStatuses = new Set([
  "PASS",
  "KNOWN_XFAIL",
  "NEW_DEFECT",
  "ORACLE_BLOCKED",
  "NOT_AUTOMATABLE",
  "EXCLUDED",
]);
const resolvedSourceStatuses = new Set(["RESOLVED", "BLOCKED"]);
const oracleStatuses = new Set(["CONFIRMED", "AMBIGUOUS", "EXCLUDED"]);
const phases = [
  "PREPARING",
  "INTAKING",
  "INTAKE_READY",
  "ORACLE_READY",
  "FIRST_RUNTIME_EVIDENCE",
  "WAVE_COMPLETE",
  "AGGREGATE_READY",
  "VERDICT_READY",
  "DELIVERY_READY",
];

function fail(message) {
  throw new Error(`SLIDER QA TASK STATE INVALID: ${message}`);
}

function diagnostic(scenario) {
  return scenario.check_role === "diagnostic";
}

function array(value, field) {
  if (!Array.isArray(value)) fail(`${field} должен быть массивом`);
  return value;
}

function uniqueIds(items, field) {
  const ids = items.map((item) => item?.id);
  if (ids.some((id) => typeof id !== "string" || !id.trim())) {
    fail(`${field} содержит пустой id`);
  }
  if (new Set(ids).size !== ids.length) fail(`${field} содержит дубли id`);
  return new Set(ids);
}

// Контекст независим от product SHA, статусов исполнения и порядка JSON-ключей.
export function contextBasisId(state) {
  const sorted = (items) => items.sort((a, b) => a.id.localeCompare(b.id));
  const basis = {
    task_id: state.task.task_id,
    sources: sorted(state.sources.map(({id, type, status, sha256}) => ({id, type, status, sha256}))),
    requirements: sorted(state.requirements.map(({id, source_id, kind, actionable, oracle_id, text}) =>
      ({id, source_id, kind, actionable, oracle_id, text}))),
    oracles: sorted(state.oracle_decisions.map(({id, requirement_id, status, expected_result, reason, evidence_ref}) =>
      ({id, requirement_id, status, expected_result, reason, evidence_ref}))),
  };
  if (state.schema_version >= 5) {
    const retrieval = state.knowledge_retrieval_v1;
    basis.knowledge_retrieval = retrieval ? {
      docs_sha: retrieval.docs_sha,
      status: retrieval.status,
      selected_ids: [...(retrieval.selected_ids ?? [])].sort(),
      rejected_ids: [...(retrieval.rejected_ids ?? [])]
        .map(({id, reason}) => ({id, reason})).sort((a, b) => a.id.localeCompare(b.id)),
    } : null;
  }
  return createHash("sha256").update(JSON.stringify(basis)).digest("hex");
}

function validateContextReview(state) {
  if (!["context-review", "testing", "stage-regression"].includes(state.mode)) fail("неизвестный mode v3");
  if (!["CONFIRMED", "UNCONFIRMED"].includes(state.approvals.stage_merge_confirmation)) fail("неизвестный stage_merge_confirmation");
  const review = state.context_review;
  const statuses = ["PENDING", "READY_FOR_TESTING_AFTER_DEPLOY", "NEEDS_CLARIFICATION", "CONTEXT_BLOCKED"];
  if (!review || !statuses.includes(review.status)) fail("неизвестный context_review.status");
  const ready = review.status === "READY_FOR_TESTING_AFTER_DEPLOY";
  if (ready) {
    if (review.reviewed_basis_id !== contextBasisId(state)) fail("контекст изменился: требуется delta-review");
    if (!review.evidence_ref || review.inventory_complete !== true) fail("готовность требует полный inventory и evidence");
    if (!state.sources.length || state.sources.some((s) => s.status !== "RESOLVED")) fail("контекст содержит недоступные источники");
    const actionable = state.requirements.filter((r) => r.actionable);
    if (!actionable.length) fail("пустой scope не доказывает готовность");
    for (const r of actionable) {
      const oracle = state.oracle_decisions.find((o) => o.id === r.oracle_id);
      if (!oracle || !["CONFIRMED", "EXCLUDED"].includes(oracle.status)) fail("контекст содержит неопределённый oracle");
      if (!oracle.evidence_ref || (oracle.status === "EXCLUDED" && !oracle.reason)) fail("решение oracle требует evidence и причину исключения");
    }
  } else if (review.status !== "PENDING" && !review.reason) fail("неполный контекст требует reason");
  const runtimePhase = phases.indexOf(state.phase) >= phases.indexOf("FIRST_RUNTIME_EVIDENCE");
  const branchDeploy = state.deploy_source === "branch";
  if (state.deploy_source && !["stage", "branch"].includes(state.deploy_source)) fail("неизвестный deploy_source");
  const checkDeployment = () => {
    if (!branchDeploy) {
      if (state.approvals.stage_merge_confirmation !== "CONFIRMED") fail("WAITING_STAGE_MERGE: stage runtime требует CONFIRMED");
      return;
    }
    if (!state.branch || !/^[a-f0-9]{40}$/.test(state.branch_commit ?? "")
        || state.deployed_commit !== state.branch_commit
        || state.task.product_source_sha !== state.branch_commit
        || state.deploy_receipt?.confirmed !== true
        || !state.deploy_receipt.reference || !state.deploy_receipt.at) {
      fail("DEPLOY_BLOCKED: branch требует точный source/deployed SHA и подтверждённый deploy receipt");
    }
  };
  const runtimePayload = state.runtime_evidence.length || state.waves.length
    || state.runs.targeted.length || state.runs.aggregate.length || state.runs.concurrency_smoke;
  if (state.mode === "testing" && runtimePayload && !runtimePhase) fail("runtime payload требует runtime phase");
  if (state.mode === "testing" && state.verdict && phases.indexOf(state.phase) < phases.indexOf("VERDICT_READY")) {
    fail("verdict требует VERDICT_READY");
  }
  if (state.mode === "testing" && state.preparation?.status === "CURRENT") checkDeployment();
  if (state.mode === "context-review") {
    if (runtimePhase || state.runtime_evidence.length || state.waves.length || state.runs.targeted.length
        || state.runs.aggregate.length || state.runs.concurrency_smoke || state.verdict
        || state.acceptance.status !== "PENDING" || state.delivery.status !== "AWAITING_DELIVERY_APPROVAL"
        || state.preparation?.status === "CURRENT") fail("context-review не разрешает runtime, preparation, acceptance или delivery");
  } else if (runtimePhase) {
    checkDeployment();
    if (state.preparation?.status !== "CURRENT" || !state.preparation.evidence_ref
        || !state.task.product_source_sha) fail("runtime требует QA_RUN_PREPARATION evidence и SHA");
    // Новые вопросы runtime не блокируют независимые проверки, но запрещают PASS.
    if (!ready && state.verdict?.status === "PASS") fail("PASS требует согласованный контекст");
    if (!/^[a-f0-9]{64}$/.test(review.reviewed_basis_id ?? "") || !review.evidence_ref
        || review.inventory_complete !== true) fail("runtime требует исходный review контекста");
    if (!state.runtime_entry?.evidence_ref
        || state.runtime_entry.context_basis_id !== review.reviewed_basis_id) {
      fail("runtime требует сохранённый entry receipt согласованного контекста");
    }
  }
  if (state.phase === "ORACLE_READY" && !ready) fail("ORACLE_READY требует согласованный контекст");
}

// Полнота сверяется с закреплённой моделью, а не с числом выполненных тестов.
export function validateScenarioCoverage(state) {
  const model = state.regular_task_v1?.coverage;
  if (!model || model.basis_id !== state.task.basis_id) fail("coverage требует модель текущего basis");
  const branches = array(model.branches, "coverage.branches");
  uniqueIds(branches, "coverage.branches");
  const scenarios = array(state.scenarios, "scenarios");
  const ids = uniqueIds(scenarios, "scenarios");
  const inventory = array(model.scenario_ids, "coverage.scenario_ids");
  if (!inventory.length || new Set(inventory).size !== inventory.length
      || inventory.length !== ids.size || inventory.some(id => !ids.has(id))) {
    fail("coverage scenario inventory неполон");
  }
  const repos = array(model.sources, "coverage.sources");
  for (const name of ["slider-web-editor", "flask-slider-webeditor"]) {
    if (!repos.some(s => s.repository === name && /^[a-f0-9]{40}$/.test(s.sha ?? "") && s.evidence_ref)) {
      fail("coverage требует обе половины монолита с SHA и evidence");
    }
  }
  if (!branches.length) fail("coverage требует white-box branches");
  for (const branch of branches) {
    const covered = array(branch.scenario_ids, "branch.scenario_ids");
    if (!branch.source_ref || !branch.symbol || !covered.length || covered.some(id => !ids.has(id))
        || !scenarios.some(s => covered.includes(s.id) && !diagnostic(s))) {
      fail("white-box branch не покрыта сценарием");
    }
  }
  for (const req of state.requirements.filter(r => r.actionable !== false)) {
    if (!scenarios.some(s => !diagnostic(s) && s.requirement_ids?.includes(req.id))) fail("requirement не покрыт приёмочным сценарием");
  }
  for (const scenario of scenarios) {
    if (diagnostic(scenario)) continue;
    const decision = scenario.automation_decision;
    if (decision?.status === "user" && decision.owner && decision.source && decision.trigger) continue;
    const automation = scenario.automation;
    if (!automation || !/^tests\/.+\.py::(?:Test\w+::)?test_\w+/.test(automation.nodeid ?? "")
        || automation.basis_id !== state.task.basis_id || !automation.evidence_ref
        || !["PASS", "FAIL", "XFAIL"].includes(automation.status)) {
      fail(`scenario ${scenario.id} требует выполненный постоянный автотест текущего basis`);
    }
    if (["FUNCTIONAL_PASS", "READY_FOR_MERGE", "PASS"].includes(state.verdict?.status)
        && (scenario.status !== "PASS" || automation.status !== "PASS")) {
      fail("PASS несовместим с непрошедшим сценарием или автотестом");
    }
  }
}

// Порядок исполнения и сохранность принятого oracle проверяются отдельно от coverage.
export function validateTaskRegression(state) {
  const plan = state.regular_task_v1?.regression;
  const text = value => typeof value === "string" && value.trim().length > 0;
  const sha = value => /^[a-f0-9]{40}$/.test(value ?? "");
  const digest = value => /^[a-f0-9]{64}$/.test(value ?? "");
  if (!plan || plan.basis_id !== state.task.basis_id || !sha(plan.docs_sha)
      || !text(plan.docs_receipt_ref) || !text(plan.impact_ref)) {
    fail("regression требует текущий basis, docs SHA/receipt и impact evidence");
  }
  if (state.knowledge_retrieval_v1 && state.knowledge_retrieval_v1.docs_sha !== plan.docs_sha) {
    fail("regression docs SHA расходится с knowledge_retrieval_v1");
  }
  const scenarios = array(state.scenarios, "scenarios");
  const ids = uniqueIds(scenarios, "scenarios");
  const changes = array(plan.change_ids, "regression.change_ids");
  const adjacent = array(plan.adjacent_ids, "regression.adjacent_ids");
  const selected = [...changes, ...adjacent];
  if (!changes.length || selected.length !== ids.size || new Set(selected).size !== selected.length
      || selected.some(id => !ids.has(id))) fail("regression scope должен разделять все scenarios без пропусков и дублей");
  if (!adjacent.length && (!text(plan.no_adjacent?.reason) || !text(plan.no_adjacent?.evidence_ref))) {
    fail("пустой смежный регресс требует обоснование и impact receipt");
  }
  const terminal = new Set(["PASS", "FAIL", "BLOCKED", "EXCLUDED"]);
  const intervals = new Map();
  for (const scenario of scenarios) {
    const isAdjacent = adjacent.includes(scenario.id);
    if (scenario.purpose !== (isAdjacent ? "adjacent" : "change")) fail("scenario purpose расходится с regression scope");
    const reuse = scenario.reuse_review;
    if (!reuse || !["reuse", "extend", "new"].includes(reuse.decision)
        || !text(reuse.reason) || !text(reuse.inventory_ref)) fail("scenario требует reuse/extend/new с причиной и inventory receipt");
    const candidates = array(reuse.candidate_nodeids, "reuse_review.candidate_nodeids");
    if (candidates.some(id => !/^tests\/.+\.py::(?:Test\w+::)?test_\w+(?:\[[^\n]*\])?$/.test(id)) || new Set(candidates).size !== candidates.length
        || (reuse.decision !== "new" && !candidates.length)
        || (reuse.decision === "reuse" && !candidates.includes(scenario.automation?.nodeid))) {
      fail("reuse/extend требует существующие candidate nodes; reuse должен запускать выбранный node");
    }
    const oracle = scenario.oracle_review;
    if (!oracle || !digest(oracle.baseline_sha256) || !digest(oracle.current_sha256)
        || !text(oracle.baseline_ref) || !text(oracle.current_ref)) fail("scenario требует сравнение baseline/current ожиданий с evidence");
    if (oracle.baseline_sha256 !== oracle.current_sha256) {
      const change = oracle.change;
      if (change?.kind !== "REQUIREMENT_CHANGE" || !text(change.source_ref)
          || !text(change.owner) || !text(change.reason)
          || !state.sources.some(source => source.id === change.source_id && source.status === "RESOLVED")
          || !state.requirements.some(req => req.id === change.requirement_id && req.source_id === change.source_id
            && scenario.requirement_ids?.includes(req.id))) {
        fail("изменение ожиданий требует явного REQUIREMENT_CHANGE с owner/source/reason и связанным требованием");
      }
    }
    if (isAdjacent) {
      const baseline = scenario.qa_baseline;
      if (!text(scenario.dependency_ref) || !baseline || baseline.repository !== "slider-qa-docs"
          || baseline.docs_sha !== plan.docs_sha || baseline.status !== "accepted"
          || !/^docs\/.+\.md$/.test(baseline.document_path ?? "") || !text(baseline.receipt_ref)
          || !scenario.requirement_ids?.includes(baseline.requirement_id)
          || !state.requirements.some(req => req.id === baseline.requirement_id)) {
        fail("смежный scenario требует зависимость и принятое требование qa-docs с SHA/path/receipt");
      }
    }
    const execution = scenario.execution;
    if (execution) {
      const start = Date.parse(execution.started_at ?? ""), end = Date.parse(execution.finished_at ?? "");
      if (execution.basis_id !== plan.basis_id || !text(execution.evidence_ref)
          || !/(Z|[+-]\d{2}:\d{2})$/.test(execution.started_at ?? "")
          || !/(Z|[+-]\d{2}:\d{2})$/.test(execution.finished_at ?? "")
          || !Number.isFinite(start) || !Number.isFinite(end) || end < start
          || !terminal.has(scenario.status)) fail("execution требует terminal status, текущий basis, evidence и корректный интервал");
      intervals.set(scenario.id, {start, end});
    }
    if (phases.indexOf(state.phase) >= phases.indexOf("VERDICT_READY") && !execution && !diagnostic(scenario)) {
      fail("до verdict каждый scenario требует execution receipt, включая FAIL/BLOCKED и обоснованные исключения");
    }
  }
  for (const id of adjacent) {
    const run = intervals.get(id);
    if (!run) continue;
    if (changes.some(changeId => !diagnostic(scenarios.find(s => s.id === changeId))
        && (!intervals.has(changeId) || intervals.get(changeId).end > run.start))) {
      fail("сначала завершить проверку правки, затем запускать смежный регресс");
    }
  }
}

// Локальный PASS требования нельзя выводить из одного успешного сценария волны.
function validateRequirementPassEvidence(state) {
  const text = value => typeof value === "string" && value.trim().length > 0;
  for (const requirement of state.requirements.filter(item => item.actionable !== false && item.status === "PASS")) {
    const required = state.scenarios.filter(item => item.required && item.requirement_ids?.includes(requirement.id));
    if (!required.length) fail(`requirement ${requirement.id}: PASS требует обязательные scenarios`);
    for (const scenario of required) {
      const execution = scenario.execution;
      if (scenario.status !== "PASS" || execution?.basis_id !== state.task.basis_id || !text(execution.evidence_ref)) {
        fail(`requirement ${requirement.id}: PASS требует исполнение всех обязательных scenarios текущего basis`);
      }
      const decision = scenario.automation_decision;
      if (decision?.status === "user" && text(decision.owner) && text(decision.source) && text(decision.trigger)) continue;
      const automation = scenario.automation;
      if (automation?.status !== "PASS" || automation.basis_id !== state.task.basis_id
          || !text(automation.evidence_ref) || !/^tests\/.+\.py::(?:Test\w+::)?test_\w+(?:\[[^\n]*\])?$/.test(automation.nodeid ?? "")) {
        fail(`requirement ${requirement.id}: PASS требует постоянные автотесты всех обязательных scenarios текущего basis`);
      }
    }
  }
}

// Регулярный маршрут усиливает evidence, не мигрируя исторические task states.
export function validateRegularTaskEvidence(state) {
  if (state.workflow_profile !== "regular-task-v1") return;
  const contract = state.regular_task_v1;
  if (!contract || !["codex", "opencode"].includes(contract.client)) {
    fail("regular-task-v1 требует текущий client и evidence contract");
  }
  if (state.mode === "context-review"
      && state.context_review?.status === "READY_FOR_TESTING_AFTER_DEPLOY") {
    const candidate = state.deployment_candidate_v1;
    if (!candidate?.repository || !candidate.branch
        || !/^[a-f0-9]{40}$/.test(candidate.commit ?? "")
        || !candidate.task_source_ref || !candidate.remote_receipt_ref
        || !Number.isFinite(Date.parse(candidate.verified_at ?? ""))
        || candidate.status !== "WAITING_USER_CONFIRMATION") {
      fail("готовность context-review требует проверенную ветку/SHA candidate и ожидание подтверждения пользователя");
    }
    if ((state.branch && state.branch !== candidate.branch)
        || (state.branch_commit && state.branch_commit !== candidate.commit)) {
      fail("ветка/SHA candidate расходится с task checkpoint");
    }
  }
  if (contract.scenario_review_version !== undefined && contract.scenario_review_version !== 1) {
    fail("неизвестная версия классификации сценариев");
  }
  const channels = array(contract.channels, "regular_task_v1.channels");
  uniqueIds(channels, "regular_task_v1.channels");
  for (const channel of channels) {
    if (!["AVAILABLE", "BLOCKED", "NOT_APPLICABLE"].includes(channel.status)
        || !Array.isArray(channel.required_for)) fail("channel требует status и required_for");
    if (channel.status === "AVAILABLE" && (!channel.adapter || !channel.receipt_ref)) {
      fail("AVAILABLE channel требует фактический adapter и receipt");
    }
    if (channel.status !== "AVAILABLE" && !channel.reason) fail("channel gap требует reason");
    if (channel.required_for.some((id) => !(state.scenarios ?? []).some((scenario) => scenario.id === id))) {
      fail("channel required_for ссылается на неизвестный scenario");
    }
  }
  const rows = array(contract.source_review, "regular_task_v1.source_review");
  const sourceIds = new Set((state.sources ?? []).map((source) => source.id));
  const requirementIds = new Set((state.requirements ?? []).map((req) => req.id));
  const reviewed = new Set();
  for (const row of rows) {
    if (!sourceIds.has(row.source_id) || reviewed.has(row.source_id)
        || !["APPLIED", "NO_REQUIREMENT", "BLOCKED"].includes(row.disposition)) {
      fail("source_review требует уникальный существующий source и disposition");
    }
    reviewed.add(row.source_id);
    const ids = array(row.requirement_ids, "source_review.requirement_ids");
    if (ids.some((id) => !requirementIds.has(id))
        || (row.disposition === "APPLIED" && !ids.length)) fail("source_review имеет неверную requirement связь");
    if (ids.some((id) => !(state.requirements ?? []).some((req) =>
      req.id === id && req.source_id === row.source_id))) fail("source_review подменяет provenance требования");
    if (row.disposition !== "APPLIED" && !row.reason) fail("source_review требует reason");
    if (!row.evidence_ref) fail("source_review требует semantic evidence");
  }
  if (phases.indexOf(state.phase) >= phases.indexOf("INTAKE_READY")
      && [...sourceIds].some((id) => !reviewed.has(id))) fail("source_review не охватывает source inventory");

  const scenarios = state.scenarios ?? [];
  for (const scenario of scenarios) {
    if (typeof scenario.required !== "boolean" || !scenario.expected_result
        || !scenario.oracle_source_ref) fail("regular scenario требует required и независимый oracle");
    if (contract.scenario_review_version === 1 || scenario.check_role !== undefined || scenario.manual_check !== undefined) {
      const manual = scenario.manual_check;
      const text = value => typeof value === "string" && value.trim().length > 0;
      if (!["acceptance", "diagnostic"].includes(scenario.check_role)
          || !manual || !["ui", "controlled", "unavailable"].includes(manual.mode)
          || (manual.mode === "unavailable" ? !text(manual.reason) : !text(manual.steps_ref))) {
        fail("scenario требует check_role и manual_check со ссылкой на шаги или причиной недоступности");
      }
      if (diagnostic(scenario) && scenario.required) fail("диагностический scenario не может быть обязательным");
      if (scenario.check_role === "acceptance" && manual.mode !== "ui"
          && !text(manual.scope_decision_ref)) {
        fail("приёмка controlled/unavailable scenario требует ссылку на решение по объёму");
      }
    }
    const needed = array(scenario.required_channels, "scenario.required_channels");
    if (!needed.length || needed.some((id) => !channels.some((channel) => channel.id === id))) {
      fail("scenario ссылается на отсутствующий required channel");
    }
    if (scenario.status === "PASS") {
      const used = array(scenario.observations, "scenario.observations");
      for (const id of needed) {
        const capability = channels.find((channel) => channel.id === id);
        if (capability.status !== "AVAILABLE" || !used.some((item) =>
          item.channel_id === id && item.evidence_ref && item.basis_id === state.task.basis_id)) {
          fail(`PASS scenario ${scenario.id} не выполнил обязательный ${id} oracle`);
        }
      }
    }
  }
  if (state.verdict?.status === "PASS" && scenarios.some((scenario) =>
    scenario.required && scenario.status !== "PASS")) fail("PASS несовместим с обязательным непроверенным scenario");
  if (state.mode !== "context-review" && phases.indexOf(state.phase) >= phases.indexOf("FIRST_RUNTIME_EVIDENCE")) {
    validateRequirementPassEvidence(state);
    validateTaskRegression(state);
  }
  if (state.mode !== "context-review" && phases.indexOf(state.phase) >= phases.indexOf("VERDICT_READY")) {
    if (!scenarios.length) fail("regular verdict требует scenario denominator");
    validateScenarioCoverage(state);
    const timing = contract.timing;
    if (!timing) return;
    for (const field of ["active_seconds", "deploy_wait_seconds", "first_runtime_seconds"]) {
      if (!timing || !(timing[field] === null || (Number.isFinite(timing[field]) && timing[field] >= 0))) {
        fail("timing требует измерение либо null для UNKNOWN");
      }
      if (timing[field] === null && !timing.unknown_reason) fail("UNKNOWN timing требует reason");
    }
  }
}

// Stage-regression проверяет исправления задачи и затронутые критические пути,
// но не выдаёт новый полный product verdict.
function validateStageRegression(state) {
  if (phases.indexOf(state.phase) < phases.indexOf("FIRST_RUNTIME_EVIDENCE")) {
    if (state.stage_regression || state.verdict || state.runtime_evidence.length || state.waves.length
        || state.runs.targeted.length || state.runs.aggregate.length || state.runs.concurrency_smoke
        || state.preparation?.status === "CURRENT" || state.acceptance.status !== "PENDING"
        || state.delivery.status !== "AWAITING_DELIVERY_APPROVAL") {
      fail("stage-regression требует runtime phase; ожидание deploy не разрешает evidence или delivery");
    }
    return;
  }
  if (state.qa_contract_version === 4) {
    if (state.verdict || phases.indexOf(state.phase) >= phases.indexOf("VERDICT_READY")) {
      if (!state.verdict || state.verdict.status !== state.stage_regression?.status
          || (state.verdict.status === "PASS" && (!state.testing_run_id || !state.integration_review_ref
              || !state.regression_package?.plan_ref || !Object.keys(state.regression_package.checks ?? {}).length
              || Object.values(state.regression_package.checks).some(check =>
                !state.scenarios.some(s => s.id === check.scenario_id && s.status === "PASS"))))
          || phases.indexOf(state.phase) < phases.indexOf("VERDICT_READY")) fail("stage требует передачу и итоговый verdict");
    }
  } else if (state.verdict != null || state.runs.aggregate.length) fail("stage-regression не формирует product verdict или aggregate");
  if (state.deploy_source !== "stage" || state.approvals.stage_merge_confirmation !== "CONFIRMED"
      || !/^[a-f0-9]{40}$/.test(state.task.product_source_sha ?? "")
      || state.deployed_commit !== state.task.product_source_sha
      || state.deploy_receipt?.confirmed !== true || !state.deploy_receipt.reference || !state.deploy_receipt.at) {
    fail("stage-regression требует подтверждённый stage merge/deploy и точный source/deployed SHA");
  }
  const regression = state.stage_regression;
  if (!regression || !["PASS", "FAIL"].includes(regression.status)
      || !state.task.basis_id || regression.basis_id !== state.task.basis_id || !regression.evidence_ref) {
    fail("stage_regression требует status, текущий basis_id и evidence_ref");
  }
  const scope = array(regression.scope, "stage_regression.scope");
  if (!scope.length || new Set(scope.map((row) => row.requirement_id)).size !== scope.length) {
    fail("stage_regression требует непустой уникальный scope");
  }
  uniqueIds(state.runs.targeted, "runs.targeted");
  for (const row of scope) {
    const req = state.requirements.find((item) => item.id === row.requirement_id && item.actionable);
    const oracle = state.oracle_decisions.find((item) => item.id === req?.oracle_id);
    const run = state.runs.targeted.find((item) => item.id === row.run_id);
    if (!req || oracle?.status !== "CONFIRMED" || !row.evidence_ref
        || !["PASS", "FAIL"].includes(row.status)
        || !run || run.status !== row.status || run.current !== true || run.valid !== true
        || run.basis_id !== regression.basis_id || run.product_source_sha !== state.task.product_source_sha
        || !Number.isInteger(run.workers) || run.workers < 1 || run.workers > state.approvals.runtime_workers) {
      fail("stage_regression scope требует oracle и текущий targeted run с evidence/SHA/workers");
    }
  }
  const expected = scope.some((row) => row.status === "FAIL") ? "FAIL" : "PASS";
  if (regression.status !== expected) fail("stage_regression status расходится со scope");
  if (regression.status === "PASS" && state.findings.some((item) => item.classification === "PRODUCT_BUG")) {
    fail("PASS stage_regression несовместим с текущим PRODUCT_BUG; исторические findings хранить отдельно");
  }
  if (regression.status === "PASS" && state.context_review.status !== "READY_FOR_TESTING_AFTER_DEPLOY") {
    fail("PASS stage_regression требует согласованный контекст");
  }
  if (state.acceptance.status === "ACCEPTED" && (regression.status !== "PASS"
      || state.approvals.acceptance_approval !== "ACCEPTED" || !state.acceptance.evidence
      || state.acceptance.gates_passed !== true)) fail("stage-regression acceptance требует PASS и отдельную приёмку пользователя");
  if (state.delivery.status === "COMPLETE") fail("stage-regression использует COMPLETE_REGRESSION, не COMPLETE");
  if (state.phase === "DELIVERY_READY" || ["READY", "COMPLETE_REGRESSION"].includes(state.delivery.status)) {
    if (phases.indexOf(state.phase) < phases.indexOf("VERDICT_READY")
        || regression.status !== "PASS" || state.acceptance.status !== "ACCEPTED"
        || state.approvals.delivery_approval !== "COMMIT_MERGE_PUSH" || state.approvals.conflict === true
        || state.delivery.preflight_passed !== true) fail("stage-regression delivery требует PASS, acceptance, approval и preflight");
    if (state.delivery.docs_mode === "non-current" && state.delivery.docs_approval !== true) {
      fail("non-current docs требуют отдельное разрешение");
    }
    if (state.delivery.status === "COMPLETE_REGRESSION" && (state.delivery.clean !== true
        || !state.delivery.evidence_ref || state.delivery.branch !== "main"
        || !/^[a-f0-9]{40}$/.test(state.delivery.head_sha ?? "")
        || state.delivery.head_sha !== state.delivery.remote_sha)) {
      fail("COMPLETE_REGRESSION требует clean, evidence_ref и совпадающие main/remote SHA");
    }
  }
}

export function validateTaskState(state) {
  if (!state || typeof state !== "object" || ![1, 2, 3, 4, 5].includes(state.schema_version)) {
    fail("ожидается schema_version=1, 2, 3, 4 или 5");
  }
  if (!phases.includes(state.phase)) fail(`неизвестная phase=${state.phase}`);
  if (state.workflow_profile && state.workflow_profile !== "regular-task-v1") fail("неизвестный workflow_profile");
  validateRegularTaskEvidence(state);
  if (!Number.isInteger(state.task?.task_id) || state.task.task_id < 1) {
    fail("task.task_id должен быть положительным целым");
  }
  const phaseIndex = phases.indexOf(state.phase);
  const intakeReady = phaseIndex >= phases.indexOf("INTAKE_READY");
  const v2 = state.schema_version >= 2;
  const v3 = state.schema_version >= 3;
  const v4 = state.schema_version >= 4;
  const v5 = state.schema_version >= 5;
  const stageRegression = state.mode === "stage-regression";
  const cumulative = state.mode === "testing" && state.qa_contract_version === 4;
  if (state.qa_contract_version === 4 && !v5) fail("контракт 4 требует v5");
  if (cumulative && (state.acceptance.status === "ACCEPTED" || state.phase === "DELIVERY_READY"
      || ["READY", "COMPLETE"].includes(state.delivery.status))) fail("приёмка только после stage");
  if (stageRegression && !v5) fail("stage-regression требует schema_version=5");
  if (!stageRegression && (state.stage_regression || state.delivery?.status === "COMPLETE_REGRESSION")) {
    fail("stage_regression/COMPLETE_REGRESSION разрешён только в stage-regression");
  }
  if (v2) {
    const approvals = state.approvals;
    if (!approvals || !["NONE", "COMMIT_ONLY", "COMMIT_MERGE_PUSH", "ON_PASS"].includes(approvals.delivery_approval)
        || !["NONE", "ACCEPTED", "ON_PASS"].includes(approvals.acceptance_approval)
        || !["PROPOSE_ONLY", "IMPLEMENT"].includes(approvals.automation_approval)) {
      fail("неизвестные или отсутствующие approvals");
    }
    if (!v3 && state.phase !== "PREPARING" && approvals.stage_merge_confirmation !== "CONFIRMED") {
      fail("WAITING_STAGE_MERGE: до sync/intake требуется CONFIRMED");
    }
    if (!Number.isInteger(approvals.runtime_workers) || approvals.runtime_workers < 1) {
      fail("runtime_workers должен быть положительным целым");
    }
    if (!["ACTIVE", "ANALYZING", "PAUSED", "BLOCKED", "COMPLETE"].includes(state.execution?.status)) {
      fail("неизвестный execution.status");
    }
    if (["PAUSED", "BLOCKED"].includes(state.execution.status) && !state.execution.reason) {
      fail("PAUSED/BLOCKED требует execution.reason");
    }
    if (state.execution.status === "BLOCKED"
        && !["BLOCKED_DEPLOY", "BLOCKED_MERGE_CONFLICT"].includes(state.execution.technical_blocker)) {
      fail("task-level BLOCKED разрешён только для deploy error или stage merge conflict");
    }
    if (!["PENDING", "ACCEPTED"].includes(state.acceptance?.status)
        || !["AWAITING_DELIVERY_APPROVAL", "READY", "COMPLETE", "COMPLETE_REGRESSION"].includes(state.delivery?.status)) {
      fail("неизвестное acceptance/delivery состояние");
    }
  }

  const sources = array(state.sources, "sources");
  const requirements = array(state.requirements, "requirements");
  const oracles = array(state.oracle_decisions, "oracle_decisions");
  const waves = array(state.waves, "waves");
  const evidence = array(state.runtime_evidence, "runtime_evidence");
  const findings = array(state.findings, "findings");
  const targeted = array(state.runs?.targeted, "runs.targeted");
  const aggregates = array(state.runs?.aggregate, "runs.aggregate");
  const scenarios = v4 ? array(state.scenarios, "scenarios") : [];
  const skillEffects = v4 ? array(state.skill_effects ?? [], "skill_effects") : [];

  if (v5) {
    const retrieval = state.knowledge_retrieval_v1;
    const readyForOracle = phaseIndex >= phases.indexOf("ORACLE_READY")
      || state.context_review?.status === "READY_FOR_TESTING_AFTER_DEPLOY";
    if (readyForOracle || retrieval) {
      if (!retrieval || !["MATCHED", "NO_MATCH", "BLOCKED"].includes(retrieval.status)
          || !/^[a-f0-9]{40}$/.test(retrieval.docs_sha ?? "")) {
        fail("knowledge_retrieval_v1 требует статус и полный docs SHA");
      }
      const queries = array(retrieval.artifact_queries, "knowledge_retrieval_v1.artifact_queries");
      const selected = array(retrieval.selected_ids, "knowledge_retrieval_v1.selected_ids");
      const rejected = array(retrieval.rejected_ids, "knowledge_retrieval_v1.rejected_ids");
      const artifacts = new Set(["slider-qa-requirements", "slider-qa-product-decisions", "slider-qa-findings", "slider-qa-coverage"]);
      if (queries.some((item) => !artifacts.has(item?.artifact) || !item.query?.trim() || !item.receipt_ref?.trim())) {
        fail("knowledge_retrieval_v1 требует artifact, запрос и receipt");
      }
      const stableId = /^(?:REQ|DEC|BUG|DRIFT|OBS|GAP|SCN)-[A-Z0-9]+(?:-[A-Z0-9]+)+$/;
      if (selected.some((id) => !stableId.test(id)) || new Set(selected).size !== selected.length
          || rejected.some((item) => !stableId.test(item?.id) || !item.reason?.trim())
          || new Set(rejected.map((item) => item.id)).size !== rejected.length
          || rejected.some((item) => selected.includes(item.id))) {
        fail("knowledge_retrieval_v1 содержит некорректные или противоречивые IDs");
      }
      if (readyForOracle && (retrieval.status === "BLOCKED" || queries.length === 0
          || (retrieval.status === "MATCHED" && selected.length === 0)
          || (retrieval.status === "NO_MATCH" && (selected.length > 0 || !retrieval.reason?.trim())))) {
        fail("ORACLE_READY требует завершённый knowledge_retrieval_v1");
      }
    }
    const plan = state.coordination_plan;
    const assignments = array(plan?.assignments, "coordination_plan.assignments");
    const receipts = array(plan?.receipts, "coordination_plan.receipts");
    if (!plan || plan.backend !== "native-subagents") {
      fail("coordination_plan допускает только native-subagents: вызовы внешних моделей запрещены (решение владельца 2026-10-07)");
    }
    uniqueIds(assignments, "coordination_plan.assignments");
    const controllers = assignments.filter((item) => item?.role === "controller");
    const participants = new Set(assignments.map((item) => item?.participant_id).filter(Boolean));
    if (controllers.length !== 1 || controllers[0].write_mode !== "SINGLE_WRITER"
        || participants.size !== assignments.length) {
      fail("coordination_plan требует одного controller-writer и отдельных участников назначенных ролей");
    }
    for (const item of assignments) {
      if (!item.scope || !["controller", "context-collector", "independent-reviewer"].includes(item.role)
          || (item.client !== undefined && !["codex", "opencode"].includes(item.client))
          || (item.role === "context-collector" && !item.client)
          || (item.role !== "controller" && item.write_mode !== "READ_ONLY")) {
        fail("coordination_plan: назначенные помощники должны быть read-only агентами (codex|opencode) с scope");
      }
    }
    const reviewerDecision = plan.reviewer_decision;
    if (reviewerDecision !== undefined) {
      const {author_verdict: authorVerdict, reviewer_verdict: reviewerVerdict, direction, reason} = reviewerDecision;
      const verdicts = ["PASS", "FAIL", "BLOCKED"];
      if (!verdicts.includes(authorVerdict) || !verdicts.includes(reviewerVerdict)) {
        fail("coordination_plan.reviewer_decision требует вердикты PASS|FAIL|BLOCKED");
      }
      if (authorVerdict !== "PASS" && reviewerVerdict === "PASS") {
        fail("coordination_plan.reviewer_decision: ревьюер не может улучшить вердикт");
      }
      const expectedDirection = authorVerdict === reviewerVerdict ? "same" : "worse";
      if (direction !== expectedDirection) {
        fail(`coordination_plan.reviewer_decision.direction: ожидается ${expectedDirection}`);
      }
      if (direction === "worse" && !reason?.trim()) {
        fail("coordination_plan.reviewer_decision: ухудшение требует reason");
      }
    }
    if (phaseIndex >= phases.indexOf("VERDICT_READY")) {
      const completed = new Set(receipts.filter((item) => item?.status === "COMPLETE" && item.evidence_ref)
        .map((item) => item.assignment_id));
      if (assignments.some((item) => !completed.has(item.id))) {
        fail("VERDICT_READY v5 требует evidence всех назначенных ролей");
      }
    }
    if (state.knowledge_handoff && (!state.knowledge_handoff.ledger_fingerprint
        || !["RECORDED", "REVIEW_DUE", "REVIEWED"].includes(state.knowledge_handoff.status))) {
      fail("knowledge_handoff требует статус и ledger_fingerprint");
    }
  }

  const sourceIds = uniqueIds(sources, "sources");
  const requirementIds = uniqueIds(requirements, "requirements");
  const oracleIds = uniqueIds(oracles, "oracle_decisions");
  uniqueIds(waves, "waves");
  const evidenceIds = uniqueIds(evidence, "runtime_evidence");
  uniqueIds(findings, "findings");
  const scenarioIds = v4 ? uniqueIds(scenarios, "scenarios") : new Set();

  if (v4) {
    const scenarioStatuses = new Set(["PLANNED", "IN_PROGRESS", "PASS", "FAIL", "BLOCKED", "EXCLUDED"]);
    const dataClasses = new Set(["persistent_fixture", "disposable_copy", "generated", "external"]);
    const mutationPolicies = new Set(["read_only", "copy_before_change", "mutable"]);
    const cleanupModes = new Set(["preserve", "delete_copy", "rollback", "not_available"]);
    for (const scenario of scenarios) {
      if (!scenarioStatuses.has(scenario.status)) fail(`scenario ${scenario.id} имеет неизвестный status`);
      if (!["P0", "P1", "P2", "P3"].includes(scenario.priority)) fail(`scenario ${scenario.id} не имеет priority`);
      const covered = array(scenario.requirement_ids, `scenario ${scenario.id}.requirement_ids`);
      if (!covered.length || covered.some((id) => !requirementIds.has(id))) {
        fail(`scenario ${scenario.id} ссылается на неизвестные или пустые requirements`);
      }
      const data = scenario.test_data;
      if (!data || !dataClasses.has(data.class) || typeof data.owner !== "string" || !data.owner
          || !mutationPolicies.has(data.mutation_policy)) {
        fail(`scenario ${scenario.id} не имеет полного test_data contract`);
      }
      if (["persistent_fixture", "disposable_copy"].includes(data.class) && !data.fixture_id) {
        fail(`scenario ${scenario.id}: fixture_id обязателен для ${data.class}`);
      }
      if (data.class === "persistent_fixture" && !["read_only", "copy_before_change"].includes(data.mutation_policy)) {
        fail(`scenario ${scenario.id}: persistent_fixture разрешает только read_only или copy_before_change`);
      }
      if (!data.cleanup || !cleanupModes.has(data.cleanup.mode)) {
        fail(`scenario ${scenario.id} не имеет cleanup mode`);
      }
      if (data.cleanup.mode === "not_available" && !data.cleanup.reason) {
        fail(`scenario ${scenario.id}: cleanup not_available требует reason`);
      }
      if (data.class === "disposable_copy" && !["delete_copy", "rollback"].includes(data.cleanup.mode)) {
        fail(`scenario ${scenario.id}: disposable_copy требует delete_copy или rollback`);
      }
      if (!data.parallel_safety || typeof data.parallel_safety.isolated !== "boolean") {
        fail(`scenario ${scenario.id} не имеет parallel_safety`);
      }
      if (state.approvals.runtime_workers > 1 && data.parallel_safety.isolated !== true
          && !data.parallel_safety.collision_risk) {
        fail(`scenario ${scenario.id}: parallel run требует isolation или collision_risk`);
      }
      if (["P0", "P1"].includes(scenario.priority)) {
        const basis = scenario.test_design_basis;
        const methods = basis?.methodology_refs ?? [];
        const practices = basis?.practice_refs ?? [];
        if ((!methods.length && !practices.length) || !basis?.selection_reason) {
          fail(`scenario ${scenario.id}: P0/P1 требует test_design_basis`);
        }
        for (const ref of methods) {
          if (!ref.id || !ref.applied_to) fail(`scenario ${scenario.id}: неполная methodology_ref`);
          const card = path.join(repositoryRoot, "agents", "slider-ai-qa", "knowledge", "qa-methodology", "cards", `${ref.id}.json`);
          if (!fs.existsSync(card)) fail(`scenario ${scenario.id}: неизвестная methodology_ref ${ref.id}`);
        }
        for (const ref of practices) {
          if (!ref.source || !ref.applied_to) fail(`scenario ${scenario.id}: неполная practice_ref`);
        }
      }
    }
    for (const effect of skillEffects) {
      if (!effect.id || !effect.skill || !effect.trigger
          || !["useful", "neutral", "harmful", "unknown"].includes(effect.result)) {
        fail("skill_effect содержит неполный receipt");
      }
    }

    const review = state.knowledge_review ?? {status: "NOT_REVIEWED", observations: []};
    const reviewStatuses = new Set([
      "NOT_REVIEWED", "NO_REUSABLE_LESSON", "CANDIDATE", "DEFERRED", "PROMOTED", "REJECTED",
    ]);
    if (!review || !reviewStatuses.has(review.status)) {
      fail("v4 требует knowledge_review со статусом");
    }
    const observations = array(review.observations, "knowledge_review.observations");
    uniqueIds(observations, "knowledge_review.observations");
    if (["CANDIDATE", "DEFERRED", "PROMOTED", "REJECTED"].includes(review.status)
        && observations.length === 0) {
      fail(`knowledge_review ${review.status} требует observations`);
    }
    if (review.status === "NO_REUSABLE_LESSON" && observations.length) {
      fail("NO_REUSABLE_LESSON несовместим с observations");
    }
    const classifications = new Set([
      "methodology_gap", "process_rule", "environment_local", "product_specific", "noise",
    ]);
    const dispositions = new Set([
      "OBSERVE", "PROPOSE_METHODOLOGY", "PROPOSE_SKILL", "PROPOSE_POLICY",
      "ENVIRONMENT_ONLY", "PRODUCT_DOCS_ONLY", "REJECT",
    ]);
    const reviews = new Set(["PENDING", "APPROVED", "REJECTED", "NOT_REQUIRED"]);
    for (const observation of observations) {
      if (!classifications.has(observation.classification)
          || !dispositions.has(observation.disposition)
          || !reviews.has(observation.human_review)
          || !observation.recurrence_key
          || !Number.isInteger(observation.occurrence_count)
          || observation.occurrence_count < 1
          || !Array.isArray(observation.source_refs)
          || observation.source_refs.length === 0) {
        fail(`knowledge observation ${observation.id} имеет неполный provenance`);
      }
      if (observation.classification === "environment_local"
          && !["ENVIRONMENT_ONLY", "REJECT"].includes(observation.disposition)) {
        fail(`knowledge observation ${observation.id}: локальный урок принадлежит ENVIRONMENT.md`);
      }
      if (observation.classification === "product_specific"
          && !["PRODUCT_DOCS_ONLY", "REJECT"].includes(observation.disposition)) {
        fail(`knowledge observation ${observation.id}: product truth принадлежит slider-qa-docs`);
      }
      if (observation.classification === "noise" && observation.disposition !== "REJECT") {
        fail(`knowledge observation ${observation.id}: noise разрешает только REJECT`);
      }
      if (review.status === "PROMOTED") {
        if (observation.human_review !== "APPROVED" || !observation.target_path
            || !observation.regression_evidence) {
          fail(`knowledge observation ${observation.id}: promotion требует human approval, target и regression evidence`);
        }
        if (observation.occurrence_count < 2 && !observation.critical_override_reason) {
          fail(`knowledge observation ${observation.id}: единичный урок нельзя продвигать без critical override`);
        }
        if (v5 && (!observation.decision_source || !observation.decision_at
            || observation.decision_by !== "USER" || !observation.approval_ref)) {
          fail(`knowledge observation ${observation.id}: v5 promotion требует структурированный approval provenance`);
        }
      }
    }
  }

  for (const source of sources) {
    if (intakeReady && !resolvedSourceStatuses.has(source.status)) {
      fail(`source ${source.id} не классифицирован`);
    }
    if (!source.sha256 && source.status === "RESOLVED") {
      fail(`source ${source.id} не имеет sha256`);
    }
  }
  for (const requirement of requirements) {
    if (!sourceIds.has(requirement.source_id)) {
      fail(`requirement ${requirement.id} ссылается на неизвестный source`);
    }
    if (requirement.kind === "HEADER" && requirement.actionable !== false) {
      fail(`header ${requirement.id} не должен входить в denominator`);
    }
    if (intakeReady && requirement.actionable && !requirement.oracle_id) {
      fail(`actionable requirement ${requirement.id} не имеет oracle_id`);
    }
    if (requirement.oracle_id && !oracleIds.has(requirement.oracle_id)) {
      fail(`requirement ${requirement.id} ссылается на неизвестный oracle`);
    }
  }
  for (const oracle of oracles) {
    if (!oracleStatuses.has(oracle.status)) {
      fail(`oracle ${oracle.id} имеет неизвестный status`);
    }
    if (!requirementIds.has(oracle.requirement_id)) {
      fail(`oracle ${oracle.id} ссылается на неизвестное requirement`);
    }
    if (oracle.status === "CONFIRMED" && !oracle.expected_result) {
      fail(`confirmed oracle ${oracle.id} не имеет expected_result`);
    }
  }
  if (v3) validateContextReview(state);
  for (const finding of findings) {
    if (["PRODUCT_BUG", "KNOWN_XFAIL"].includes(finding.classification)) {
      const oracle = oracles.find((item) => item.id === finding.oracle_id);
      if (!oracle || oracle.status !== "CONFIRMED") {
        fail(`finding ${finding.id} создан без confirmed oracle`);
      }
      if (!finding.runtime_evidence_id) {
        fail(`finding ${finding.id} создан без runtime evidence`);
      }
      if (!evidenceIds.has(finding.runtime_evidence_id)) {
        fail(`finding ${finding.id} ссылается на неизвестное runtime evidence`);
      }
      if (v2 && finding.classification === "KNOWN_XFAIL"
          && (!finding.known_issue_ref || finding.same_symptom !== true
              || finding.in_fix_scope !== false || finding.worsened !== false
              || finding.blocking !== false)) {
        fail(`finding ${finding.id}: KNOWN_XFAIL требует доказанный non-blocking known issue`);
      }
    }
  }

  if (stageRegression) {
    validateStageRegression(state);
    return {task_id: state.task.task_id, phase: state.phase, sources: sources.length,
      actionable_requirements: requirements.filter((item) => item.actionable).length,
      targeted_runs: targeted.length, current_aggregate: null, scenarios: scenarioIds.size,
      stage_regression: state.stage_regression?.status ?? "PENDING"};
  }

  const currentAggregates = aggregates.filter((run) => run.current === true);
  if (currentAggregates.length > 1) {
    fail("разрешён ровно один current aggregate");
  }
  if (phaseIndex >= phases.indexOf("AGGREGATE_READY")) {
    const actionable = requirements.filter((item) => item.actionable);
    const unfinished = actionable.filter(
      (item) => !terminalRequirementStatuses.has(item.status),
    );
    if (unfinished.length) {
      fail(`до aggregate не завершены requirements: ${unfinished.map((item) => item.id).join(", ")}`);
    }
    const smoke = state.runs.concurrency_smoke;
    if (!smoke || smoke.status !== "PASS") {
      fail("aggregate требует PASS concurrency smoke");
    }
    if (v2 && (!Number.isInteger(smoke.workers) || smoke.workers < 1
        || smoke.workers > state.approvals.runtime_workers)) {
      fail("smoke workers превышает разрешение runtime_workers");
    }
    if (v4) {
      const unfinishedScenarios = scenarios.filter((item) => ["PLANNED", "IN_PROGRESS"].includes(item.status));
      if (unfinishedScenarios.length) fail(`до aggregate не завершены scenarios: ${unfinishedScenarios.map((item) => item.id).join(", ")}`);
      const coveredRequirements = new Set(scenarios.flatMap((item) => item.requirement_ids));
      const uncovered = requirements.filter((item) => item.actionable && !coveredRequirements.has(item.id));
      if (uncovered.length) fail(`до aggregate requirements не покрыты scenarios: ${uncovered.map((item) => item.id).join(", ")}`);
    }
  }
  if (phaseIndex >= phases.indexOf("VERDICT_READY")) {
    const statuses = cumulative ? ["FUNCTIONAL_PASS", "READY_FOR_MERGE", "FAIL"] : ["PASS", "FAIL"];
    if (!state.verdict || !statuses.includes(state.verdict.status)) {
      fail("verdict отсутствует или некорректен");
    }
    if (v4 && state.process_effectiveness) {
      const metrics = state.process_effectiveness;
      if (!metrics || !Number.isInteger(metrics.user_interventions_required?.count)
          || !Array.isArray(metrics.user_interventions_required?.reasons)
          || !Number.isInteger(metrics.false_positive_failures?.count)
          || !Array.isArray(metrics.false_positive_failures?.causes)
          || !Number.isInteger(metrics.autonomous_scenarios?.completed)
          || metrics.autonomous_scenarios.total !== scenarios.length
          || metrics.autonomous_scenarios.completed < 0
          || metrics.autonomous_scenarios.completed > metrics.autonomous_scenarios.total
          || !Number.isInteger(metrics.recovery?.attempts)
          || !Number.isInteger(metrics.recovery?.successful)
          || metrics.recovery.successful > metrics.recovery.attempts) {
        fail("VERDICT_READY v4 требует согласованный process_effectiveness");
      }
    }
    if (cumulative && state.verdict.status !== "FAIL") {
      if (!state.regression_package?.plan_ref || !Object.keys(state.regression_package.checks ?? {}).length
          || !state.task.basis_id || !/^[a-f0-9]{40}$/.test(state.deployed_commit)
          || state.task.product_source_sha !== state.deployed_commit
          || state.context_review.status !== "READY_FOR_TESTING_AFTER_DEPLOY"
          || scenarios.some(s => s.required !== false && !["PASS", "EXCLUDED"].includes(s.status))) {
        fail("функциональное заключение требует актуальное покрытие и план");
      }
      for (const scenario of scenarios.filter(s => s.required !== false && s.status === "PASS")) {
        const result = targeted.find(r => r.id === scenario.run_id);
        if (!Object.values(state.regression_package.checks).some(c => c.scenario_id === scenario.id)
            || result?.current !== true || result.valid !== true || result.status !== "PASS"
            || result.basis_id !== state.task.basis_id || result.product_source_sha !== state.deployed_commit
            || !result.evidence_ref) fail("нет актуального результата сценария");
      }
      if (state.verdict.status === "READY_FOR_MERGE" && (state.integration?.conflicts !== false
          || state.integration.unit !== "PASS" || state.integration.build_or_collect !== "PASS"
          || !state.integration.evidence_ref)) fail("не подтверждена интеграция");
    }
    if (!cumulative && (currentAggregates.length !== 1 || currentAggregates[0].valid !== true)) {
      fail("PASS/FAIL verdict требует один валидный current aggregate");
    }
    if (state.verdict.status === "PASS" && currentAggregates[0].status !== "PASS") {
      fail("PASS verdict требует PASS current aggregate");
    }
    if (v2) {
      const run = currentAggregates[0];
      if (!cumulative && (!state.task.basis_id || run.basis_id !== state.task.basis_id)) {
        fail("current aggregate имеет устаревший basis_id");
      }
      if (!cumulative && run.workers !== state.runs.concurrency_smoke.workers) {
        fail("aggregate workers не совпадает с readiness smoke");
      }
      if (state.verdict.status !== "FAIL") {
        for (const req of requirements.filter((item) => item.actionable)) {
          if (!["PASS", "KNOWN_XFAIL", "EXCLUDED"].includes(req.status)) {
            fail(`PASS несовместим с requirement ${req.id}: ${req.status}`);
          }
          if (req.status === "EXCLUDED" && !req.reason) fail("EXCLUDED требует reason");
          if (req.status === "KNOWN_XFAIL" && !findings.some((f) =>
            f.id === req.finding_id && f.classification === "KNOWN_XFAIL")) {
              fail("KNOWN_XFAIL requirement требует finding_id");
            }
          }
          if (findings.some((f) => f.classification === "PRODUCT_BUG")) {
            fail("PASS несовместим с PRODUCT_BUG");
          }
        }
      }
    }

  if (v2 && state.acceptance.status === "ACCEPTED") {
    const approval = state.approvals.acceptance_approval;
    if (approval === "NONE" || (approval === "ACCEPTED" && !state.acceptance.evidence)) {
      fail("acceptance требует отдельное разрешение/evidence пользователя");
    }
    if (approval === "ON_PASS" && (state.verdict?.status !== "PASS"
        || phaseIndex < phases.indexOf("VERDICT_READY") || state.acceptance.gates_passed !== true)) {
      fail("условная acceptance требует полный PASS и gates_passed");
    }
    if (approval === "ON_PASS" && sources.some((source) => ["FIGMA", "FIGMA_DESIGN"].includes(source.type))) {
      const visual = state.acceptance.figma_review;
      if (visual?.status !== "PASS" || visual.baseline_approval !== "HUMAN" || !visual.receipt) {
        fail("Figma требует human baseline approval и review receipt");
      }
    }
  }
  if (state.phase === "DELIVERY_READY" || (v2 && ["READY", "COMPLETE"].includes(state.delivery.status))) {
    if (!v2) fail("delivery требует schema_version=2 и approvals");
    const approval = state.approvals.delivery_approval;
    if (phaseIndex < phases.indexOf("VERDICT_READY") || state.approvals.conflict === true
        || approval === "NONE" || state.delivery.preflight_passed !== true) {
      fail("delivery запрещён: approval/conflict/preflight/verdict gate");
    }
    if (approval === "ON_PASS" && (state.verdict.status !== "PASS"
        || state.acceptance.status !== "ACCEPTED" || state.acceptance.gates_passed !== true)) {
      fail("ON_PASS delivery требует PASS, acceptance и все gates");
    }
    if (approval === "COMMIT_MERGE_PUSH" && state.acceptance.status !== "ACCEPTED") {
      fail("Доставка в main требует приёмки; до неё сохраняйте ветку задачи в GitLab");
    }
    if (approval === "COMMIT_ONLY" && (state.delivery.action !== "COMMIT_ONLY"
        || (state.delivery.docs_mode && state.delivery.docs_mode !== "none"))) {
      fail("COMMIT_ONLY не разрешает push/merge/docs");
    }
    if (state.delivery.docs_mode === "current" && state.acceptance.status !== "ACCEPTED") {
      fail("current docs требуют acceptance");
    }
    if (state.delivery.docs_mode === "non-current" && state.delivery.docs_approval !== true) {
      fail("non-current docs требуют отдельное разрешение");
    }
    if (state.delivery.status === "COMPLETE" && (state.delivery.clean !== true || !state.delivery.evidence)) {
      fail("COMPLETE delivery требует clean и evidence");
    }
  }

  return {
    task_id: state.task.task_id,
    phase: state.phase,
    sources: sources.length,
    actionable_requirements: requirements.filter((item) => item.actionable).length,
    targeted_runs: targeted.length,
    current_aggregate: currentAggregates[0]?.id ?? null,
    scenarios: scenarioIds.size,
  };
}

// Активные checkpoint/status имеют свой payload, но общий canonical inventory.
// Проверка только читает records и receipts, не меняя verdict или приёмку.
export function validateActiveRecords(manifestPath, {reportsRoot = path.resolve(".reports")} = {}) {
  const text = value => typeof value === "string" && value.trim().length > 0;
  const realReports = fs.realpathSync(reportsRoot);
  function readJson(candidate, label) {
    let resolved;
    try { resolved = fs.realpathSync(candidate); }
    catch { fail(`${label}: receipt/record не существует`); }
    const relative = path.relative(realReports, resolved);
    if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
      fail(`${label}: record/receipt разрешён только внутри .reports/`);
    }
    let record;
    try { record = JSON.parse(fs.readFileSync(resolved, "utf8")); }
    catch { fail(`${label}: требуется корректный JSON record/receipt`); }
    if (!record || typeof record !== "object" || Array.isArray(record)) fail(`${label}: требуется JSON object record/receipt`);
    return record;
  }
  const manifest = readJson(path.resolve(manifestPath), "manifest");
  const directory = path.dirname(path.resolve(manifestPath));
  function readReference(reference, label) {
    if (!text(reference) || path.isAbsolute(reference)) fail(`${label}: требуется относительный receipt_ref/path`);
    return readJson(path.resolve(directory, reference), label);
  }
  const controller = readReference(manifest.controller, "controller");
  const executor = readReference(manifest.executor, "executor");
  function ids(values, label) {
    const items = array(values, label);
    if (items.some(value => !text(value))) fail(`${label} содержит пустой id`);
    if (new Set(items).size !== items.length) fail(`${label} содержит дубли id`);
    return new Set(items);
  }
  function same(actual, expected, label) {
    if (actual.size !== expected.size || [...actual].some(id => !expected.has(id))) fail(`${label} расходится с canonical inventory/completed IDs`);
  }
  const inventory = ids(controller.requirement_ids, "controller.requirement_ids");
  if (!inventory.size) fail("controller.requirement_ids: пустой inventory");
  const completed = ids(controller.completed_requirement_ids, "controller.completed_requirement_ids");
  if ([...completed].some(id => !inventory.has(id))) fail("controller completed_requirement_ids вне inventory");
  same(ids(executor.completed_requirement_ids, "executor.completed_requirement_ids"), completed, "executor.completed_requirement_ids");
  same(ids(executor.controller_review_accepted_requirement_ids, "executor.controller_review_accepted_requirement_ids"), completed, "executor.controller_review_accepted_requirement_ids");
  const rows = array(executor.requirements_table, "executor.requirements_table");
  same(ids(rows.map(item => item?.requirement_id), "executor.requirements_table"), inventory, "executor.requirements_table inventory");
  same(new Set(rows.filter(item => item.implementation_state === "complete").map(item => item.requirement_id)), completed, "requirements_table implementation_state complete");
  const counts = controller.current_requirement_counts;
  if (counts?.complete !== completed.size || counts.remaining !== inventory.size - completed.size) {
    fail("controller current_requirement_counts расходится с inventory/completed IDs");
  }
  for (const [label, record] of [["controller", controller], ["executor", executor]]) {
    if (!["ACTIVE", "PAUSED", "BLOCKED"].includes(record.execution?.status)) fail(`${label}.execution.status неизвестен`);
    if (record.execution.status !== "ACTIVE" && !text(record.execution.reason)) fail(`${label}.execution требует reason`);
  }
  if (controller.execution.status !== executor.execution.status) fail("execution.status controller/executor расходится");
  const blockers = array(executor.blockers, "executor.blockers");
  for (const blocker of blockers) {
    if (!blocker || typeof blocker !== "object" || Array.isArray(blocker)
        || !["TOOL_HEALTH", "RUNTIME", "REVIEW", "DEPLOY", "PRODUCT_FINDING"].includes(blocker.kind)) {
      fail("blocker требует kind и receipt_ref; строковые legacy blockers перенесите в history либо типизированные активные blockers");
    }
    const receipt = readReference(blocker.receipt_ref, `blocker ${blocker.kind} receipt_ref`);
    if (blocker.kind === "TOOL_HEALTH") {
      if (!["PASS", "FAIL", "BLOCKED", "PENDING", "UNKNOWN"].includes(receipt?.status)) fail("tool receipt требует известный status");
      if (receipt.status === "PASS") fail("TOOL_HEALTH blocker устарел: referenced receipt уже PASS");
    }
  }
  return {execution_status: controller.execution.status, requirements: inventory.size,
    complete: completed.size, remaining: inventory.size - completed.size, blockers: blockers.length};
}

function main() {
  if (process.argv[2] === "--active-records") {
    if (process.argv.length !== 4) fail("Использование: --active-records <.reports/.../manifest.json>");
    console.log(JSON.stringify({status: "PASS", ...validateActiveRecords(process.argv[3])}));
    return;
  }
  const input = process.argv[2];
  const profile = process.argv[3];
  if (process.argv.length > 4 || (profile && profile !== "--regular")) fail("неизвестные CLI аргументы");
  if (!input) {
    console.error("Использование: node scripts/validate-slider-qa-task-state.mjs <.reports/...json>");
    process.exit(2);
  }
  const absolute = path.resolve(input);
  const reportsRoot = path.resolve(".reports") + path.sep;
  if (!absolute.startsWith(reportsRoot)) fail("state разрешён только внутри .reports/");
  const state = JSON.parse(fs.readFileSync(absolute, "utf8"));
  if (profile === "--regular" && state.workflow_profile !== "regular-task-v1") {
    fail("--regular требует workflow_profile=regular-task-v1");
  }
  const result = validateTaskState(state);
  console.log(JSON.stringify({status: "PASS", ...result}));
}

if (import.meta.url === `file://${process.argv[1]}`) main();
