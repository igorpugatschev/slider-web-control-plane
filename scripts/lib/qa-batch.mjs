// Состав Editor-пакета. Не хранит вердикты и не выполняет Git/deploy.
import { createHash } from "node:crypto";

const SHA = /^[a-f0-9]{40}$/;
const fail = (message) => { throw new Error(`QA BATCH BLOCKED: ${message}`); };
const canonical = value => Array.isArray(value) ? value.map(canonical)
  : value && typeof value === "object"
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;

export function batchBasis(batch) {
  return createHash("sha256").update(JSON.stringify(canonical({
    branch: batch.branch, base: batch.base, candidate: batch.candidate, tasks: batch.tasks,
    ...(batch.route ? { route: batch.route } : {}),
  }))).digest("hex");
}

export function validateBatch(batch) {
  if (!batch || batch.schema_version !== 1) fail("нужна schema_version=1");
  if (!/^codex\/qa-batch-[a-z0-9][a-z0-9-]*$/.test(batch.branch ?? "")) fail("нужна собственная qa-batch ветка");
  for (const field of ["base", "candidate"]) {
    for (const component of ["frontend", "backend"]) {
      if (!SHA.test(batch[field]?.[component] ?? "")) fail(`${field}.${component}: нужен полный SHA`);
    }
  }
  if (batch.route !== undefined && batch.route !== "local-stage") fail("неизвестный route");
  const maximum = batch.route === "local-stage" ? 5 : 3;
  if (!Array.isArray(batch.tasks) || batch.tasks.length < 1 || batch.tasks.length > maximum) fail(`пакет: от одной до ${maximum} задач`);
  const ids = batch.tasks.map(task => String(task.id));
  if (new Set(ids).size !== ids.length || ids.some(id => !/^[1-9][0-9]*$/.test(id))) fail("неверные или повторные ID");
  for (const task of batch.tasks) {
    if (!task.state_path || !task.source_shas || !Object.keys(task.source_shas).length) fail("нужны state_path и source_shas");
    for (const [component, sha] of Object.entries(task.source_shas)) {
      if (!["frontend", "backend"].includes(component) || !SHA.test(sha)) fail("неверный component/SHA задачи");
    }
    if (!Array.isArray(task.depends_on) || task.depends_on.some(id => !ids.includes(String(id)) || String(id) === String(task.id))) fail("неразрешённая зависимость");
  }
  const visiting = new Set(), done = new Set();
  const visit = id => {
    if (visiting.has(id)) fail("циклические зависимости: проверять как связанный scope");
    if (done.has(id)) return;
    visiting.add(id);
    for (const dep of batch.tasks.find(task => String(task.id) === id).depends_on) visit(String(dep));
    visiting.delete(id); done.add(id);
  };
  ids.forEach(visit);
  return batchBasis(batch);
}

export function validateBatchRun(batch, evidence) {
  const basis = validateBatch(batch);
  if (!batch.tasks.some(task => String(task.id) === String(evidence.task_id))) fail("задача отсутствует в составе");
  if (evidence.batch_basis !== basis) fail("состав изменился: повторить проверку basis");
  const deployment = evidence.deployment ?? {};
  if (deployment.source_ref !== batch.branch || deployment.source_sha !== batch.candidate.frontend
      || deployment.deployed_sha !== batch.candidate.frontend
      || deployment.backend_sha !== batch.candidate.backend) fail("deploy не соответствует составу");
  if (deployment.runtime_identity?.frontend !== batch.candidate.frontend
      || deployment.runtime_identity?.backend !== batch.candidate.backend
      || !deployment.runtime_identity?.evidence_ref) fail("нет runtime identity обоих компонентов");
  return basis;
}

// states — уже проверенные validateTaskState состояния; accepted IDs задаются явно.
export function validatePromotion(batch, states, acceptedIds, currentStage, checkedComposition) {
  if (batch.route === "local-stage") fail("локальный маршрут: используйте отдельный --local gate; стендовая приёмка отдельно");
  const basis = validateBatch(batch);
  const accepted = new Set(acceptedIds.map(String));
  if (!accepted.size || accepted.size !== acceptedIds.length) fail("нужен непустой уникальный принятый состав");
  if (JSON.stringify(canonical(currentStage)) !== JSON.stringify(canonical(batch.base))) fail("stage изменился: нужен новый basis");
  for (const id of accepted) {
    const task = batch.tasks.find(item => String(item.id) === id);
    const state = states.find(item => String(item.task?.task_id) === id);
    const required = state?.qa_contract_version === 4 ? "READY_FOR_MERGE" : "PASS";
    if (!task || !state || state.verdict?.status !== required || state.batch_basis !== basis) fail(`нет ${required} текущего basis для принятой задачи`);
    if (state.deploy_source !== "branch" || state.branch !== batch.branch
        || state.branch_commit !== batch.candidate.frontend
        || state.deployed_commit !== batch.candidate.frontend) fail("PASS относится к другой deployed-ветке");
    if (task.depends_on.some(dep => !accepted.has(String(dep)))) fail("принятая задача зависит от исключённой");
  }
  if (accepted.size !== batch.tasks.length) fail("состав сокращён: собрать и проверить новый пакет без отклонённых задач");
  if (checkedComposition?.basis !== basis || checkedComposition.status !== "PASS"
      || !checkedComposition.evidence_ref) fail("нет проверки интеграции принятого состава");
  return basis;
}

// Структурная готовность к review. Не проверяет истинность receipts/ancestry
// и не предоставляет полномочий на Git-запись или deploy.
export function validateLocalPromotion(batch, request) {
  const basis = validateBatch(batch);
  if (batch.route !== "local-stage") fail("нужен route local-stage");
  if (JSON.stringify(canonical(request.current_stage)) !== JSON.stringify(canonical(batch.base))) fail("stage изменился: нужен новый basis");
  const expected = batch.tasks.map(task => String(task.id)).sort();
  const accepted = request.accepted_ids?.map(String).sort();
  if (JSON.stringify(accepted) !== JSON.stringify(expected)) fail("состав сокращён или изменён: проверить новый пакет");
  const results = request.local_results;
  if (!Array.isArray(results) || results.length !== expected.length ||
      JSON.stringify(results.map(item => String(item.task_id)).sort()) !== JSON.stringify(expected)) fail("нужны отдельные локальные результаты всех задач");
  for (const result of results) {
    if (result.status !== "PASS" || !result.evidence_ref) fail("нет локального PASS с evidence каждой задачи");
    if (String(result.run_evidence?.task_id) !== String(result.task_id)) fail("локальный результат относится к другой задаче");
    if (!["native-local", "docker-sandbox"].includes(result.run_evidence?.deployment?.mode)) fail("нужен локальный runtime receipt");
    const deployment = result.run_evidence.deployment;
    if (result.run_evidence.mode !== "testing" || deployment.status !== "success" ||
        !deployment.evidence_ref || !deployment.receipt) fail("нет успешного локального receipt; выполнить runner evidence gate");
    validateBatchRun(batch, result.run_evidence);
  }
  const checked = request.checked_composition;
  if (checked?.basis !== basis || checked.status !== "PASS" || !checked.evidence_ref) fail("нет проверки интеграции текущего состава");
  return basis;
}
