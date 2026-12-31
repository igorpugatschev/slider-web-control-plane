import assert from "node:assert/strict";
import test from "node:test";
import { batchBasis, validateBatch, validateBatchRun, validatePromotion, validateLocalPromotion } from "../lib/qa-batch.mjs";

const sha = char => char.repeat(40);
const fixture = () => ({schema_version: 1, branch: "codex/qa-batch-pilot",
  base: {frontend: sha("a"), backend: sha("b")},
  candidate: {frontend: sha("c"), backend: sha("b")},
  tasks: [1, 2].map(id => ({id, source_shas: {frontend: sha(String(id))}, depends_on: [], state_path: `.reports/${id}.json`}))});
const evidence = batch => ({task_id: "1", batch_basis: batchBasis(batch), deployment: {
  source_ref: batch.branch, source_sha: batch.candidate.frontend, deployed_sha: batch.candidate.frontend,
  backend_sha: batch.candidate.backend, runtime_identity: {...batch.candidate, evidence_ref: "runtime:both"},
}});
const states = batch => batch.tasks.map(task => ({task: {task_id: task.id}, batch_basis: batchBasis(batch), verdict: {status: "PASS"},
  deploy_source: "branch", branch: batch.branch, branch_commit: batch.candidate.frontend, deployed_commit: batch.candidate.frontend}));
const integration = batch => ({basis: batchBasis(batch), status: "PASS", evidence_ref: "integration:1"});

test("валидный пакет не смешивает runtime и source компоненты", () => {
  const batch = fixture(); assert.equal(validateBatchRun(batch, evidence(batch)), validateBatch(batch));
});
test("изменение task SHA инвалидирует прежнее evidence", () => {
  const batch = fixture(), run = evidence(batch); batch.tasks[1].source_shas.frontend = sha("d");
  assert.throws(() => validateBatchRun(batch, run), /состав изменился/);
});
test("runtime другой backend запрещён", () => {
  const batch = fixture(), run = evidence(batch); run.deployment.runtime_identity.backend = sha("e");
  assert.throws(() => validateBatchRun(batch, run), /runtime identity/);
});
test("чужая ветка не становится временным пакетом", () => {
  const batch = fixture(); batch.branch = "developer/feature"; assert.throws(() => validateBatch(batch), /собственная/);
});
test("цикл зависимостей требует отдельного решения", () => {
  const batch = fixture(); batch.tasks[0].depends_on = [2]; batch.tasks[1].depends_on = [1];
  assert.throws(() => validateBatch(batch), /циклические/);
});
test("PASS всех задач и интеграции допускает проверенный состав", () => {
  const batch = fixture(); assert.equal(validatePromotion(batch, states(batch), [1, 2], batch.base, integration(batch)), batchBasis(batch));
});
test("контракт 4 требует готовности каждой ветки до переноса состава", () => {
  const batch = fixture(), results = states(batch);
  for (const state of results) {
    state.qa_contract_version = 4;
    state.verdict.status = "READY_FOR_MERGE";
  }
  assert.equal(validatePromotion(batch, results, [1, 2], batch.base, integration(batch)), batchBasis(batch));
  results[1].verdict.status = "FUNCTIONAL_PASS";
  assert.throws(() => validatePromotion(batch, results, [1, 2], batch.base, integration(batch)), /READY_FOR_MERGE/);
});
test("PASS одной задачи не разрешает перенос всего пакета", () => {
  const batch = fixture(), results = states(batch); results[1].verdict.status = "FAIL";
  assert.throws(() => validatePromotion(batch, results, [1, 2], batch.base, integration(batch)), /нет PASS/);
  assert.throws(() => validatePromotion(batch, results, [1], batch.base, integration(batch)), /состав сокращён/);
});
test("зависимость от исключённой задачи не принимается", () => {
  const batch = fixture(); batch.tasks[0].depends_on = [2];
  assert.throws(() => validatePromotion(batch, states(batch), [1], batch.base, integration(batch)), /зависит от исключённой/);
});
test("изменение stage инвалидирует готовность интеграции", () => {
  const batch = fixture(); assert.throws(() => validatePromotion(batch, states(batch), [1, 2], {...batch.base, frontend: sha("f")}, integration(batch)), /stage изменился/);
});
test("нет интеграционного результата — нет promotion", () => {
  const batch = fixture(); assert.throws(() => validatePromotion(batch, states(batch), [1, 2], batch.base, {}), /интеграции/);
});
test("скопированный basis не разрешает PASS другой ветки", () => {
  const batch = fixture(), results = states(batch); results[0].deployed_commit = sha("e");
  assert.throws(() => validatePromotion(batch, results, [1, 2], batch.base, integration(batch)), /другой deployed/);
});

const localFixture = () => ({...fixture(), route: "local-stage",
  tasks: [1, 2, 3, 4].map(id => ({id, source_shas: {frontend: sha(String(id))}, depends_on: [], state_path: `.reports/${id}.json`}))});
const localRequest = batch => ({accepted_ids: batch.tasks.map(task => task.id), current_stage: batch.base,
  local_results: batch.tasks.map(task => ({task_id: task.id, status: "PASS", evidence_ref: `run:${task.id}`,
    run_evidence: {...evidence(batch), task_id: task.id, mode: "testing", deployment: {...evidence(batch).deployment,
      mode: "native-local", status: "success", receipt: "local:test", evidence_ref: `run:${task.id}`}}})),
  checked_composition: integration(batch)});

test("четыре локальные задачи допускаются без фиктивных стендовых verdict", () => {
  const batch = localFixture();
  assert.equal(validateLocalPromotion(batch, localRequest(batch)), batchBasis(batch));
  assert.throws(() => validatePromotion(batch, [], [], batch.base, integration(batch)), /отдельный --local/);
  delete batch.route;
  assert.throws(() => validateBatch(batch), /от одной до 3/);
});
test("локальный маршрут ограничен пятью задачами и входит в basis", () => {
  const batch = fixture(), before = batchBasis(batch); batch.route = "local-stage";
  assert.notEqual(batchBasis(batch), before);
  batch.tasks = [1, 2, 3, 4, 5, 6].map(id => ({...batch.tasks[0], id}));
  assert.throws(() => validateBatch(batch), /от одной до 5/);
});
test("локальный PASS не переносится при изменении stage, состава или SHA", () => {
  const batch = localFixture(), request = localRequest(batch);
  assert.throws(() => validateLocalPromotion(batch, {...request, current_stage: {...batch.base, backend: sha("f")}}), /stage изменился/);
  assert.throws(() => validateLocalPromotion(batch, {...request, accepted_ids: [1, 2, 3]}), /состав сокращён/);
  batch.tasks[0].source_shas.frontend = sha("e");
  assert.throws(() => validateLocalPromotion(batch, request), /состав изменился/);
});
test("локальная готовность требует отдельного PASS всех задач и интеграции", () => {
  const batch = localFixture(), request = localRequest(batch);
  request.local_results[1].status = "BLOCKED";
  assert.throws(() => validateLocalPromotion(batch, request), /локального PASS/);
  request.local_results[1].status = "PASS";
  request.local_results[1] = request.local_results[0];
  assert.throws(() => validateLocalPromotion(batch, request), /отдельные локальные результаты/);
  request.local_results = localRequest(batch).local_results;
  request.checked_composition = {};
  assert.throws(() => validateLocalPromotion(batch, request), /интеграции текущего состава/);
});
test("чужой runtime и стендовый receipt не становятся локальным результатом", () => {
  const batch = localFixture(), request = localRequest(batch);
  request.local_results[0].run_evidence.task_id = 2;
  assert.throws(() => validateLocalPromotion(batch, request), /другой задаче/);
  request.local_results[0].run_evidence.task_id = 1;
  request.local_results[0].run_evidence.deployment.mode = "editor-build";
  assert.throws(() => validateLocalPromotion(batch, request), /локальный runtime/);
  request.local_results[0].run_evidence.deployment.mode = "native-local";
  delete request.local_results[0].run_evidence.deployment.receipt;
  assert.throws(() => validateLocalPromotion(batch, request), /успешного локального receipt/);
});
