// Контрактные тесты evidence-проверки раннера task-pytest:
// branch-deploy (branch_source вне индекса) и все mismatch-ветки.
// Запуск: node scripts/tests/test_run_slider_qa_task_evidence.mjs
import assert from "node:assert/strict";
import { evaluateEvidence, taskRuntimeEnvironment } from "../lib/qa-task-evidence.mjs";

const STAGE = "9ba19848411a947157ab590e30609bee8f3c06a2";
const BRANCH = "7ae762a8f28a16b5cb144ac32fcadbbdd6ee6627";
const OTHER = "c".repeat(40);
const REPO = "/repo/editor";

const fakeGit = () => STAGE;

{
  const evidence = baseLegacy();
  delete evidence.deployment.backend_sha;
  delete evidence.deployment.runtime_identity.backend;
  assert.ok(run(evidence).some(f => f.includes("backend")), "Editor требует backend SHA и runtime identity");
}

{
  const evidence = baseLegacy();
  evidence.context_gate_v1.channel = "graphify";
  evidence.context_gate_v1.tool_receipts = [{tool: "query_graph", project_path: "/graph/editor", receipt_ref: "graph:1"}];
  const checkGraph = () => true;
  assert.deepEqual(evaluateEvidence(evidence, {git: fakeGit, checkGraph}), [], "Graphify receipt текущего candidate допускает запуск");
  assert.ok(evaluateEvidence(evidence, {git: fakeGit, checkGraph: () => false}).some(f => f.includes("Graphify")), "устаревший или чужой граф блокируется");
  assert.ok(evaluateEvidence(evidence, {git: fakeGit}).some(f => f.includes("Graphify")), "реальная проверка отклоняет вымышленные пути source и графа");
}

function baseLegacy() {
  return {
    context_gate_v1: {
      target_repository: REPO,
      target_sha: STAGE,
      indexed_sha: STAGE,
      channel: "graphify",
      freshness_evidence: "graph:current",
      tool_receipts: [{ tool: "query_graph", project_path: "/graph/editor", receipt_ref: "r1" }],
    },
    deployment: {
      component: "editor",
      mode: "editor-build",
      status: "success",
      source_sha: STAGE,
      deployed_sha: STAGE,
      backend_sha: OTHER,
      runtime_identity: {frontend: STAGE, backend: OTHER, evidence_ref: "runtime:stage"},
      receipt: "build:9ba198484",
    },
    source_model: { repos: ["slider-web-editor", "flask-slider-webeditor"] },
  };
}

function baseBranchDeploy() {
  const evidence = baseLegacy();
  evidence.context_gate_v1.branch_source = {
    ref: "28596-mr1",
    sha: BRANCH,
    channel: "git-revision-reads",
    reason: "branch-revision-outside-index: индекс = stage",
    revision_reads: [`git show ${BRANCH}:src/index.js`, `git diff origin/stage...${BRANCH}`],
  };
  evidence.deployment.source_sha = BRANCH;
  evidence.deployment.deployed_sha = BRANCH;
  evidence.deployment.runtime_identity = {frontend: BRANCH, backend: OTHER, evidence_ref: "runtime:branch"};
  evidence.deployment.source_ref = "28596-mr1";
  evidence.deployment.receipt = "build:7ae762a8f";
  return evidence;
}

function run(evidence, git = fakeGit) {
  return evaluateEvidence(evidence, { git, checkGraph: () => true });
}

// 1. Легаси-путь (stage-deploy) остаётся валидным.
assert.deepEqual(run(baseLegacy()), [], "legacy evidence должен проходить");

// 2. Валидный branch-deploy: gate по stage, deploy по ветке с hash-bound reads.
assert.deepEqual(run(baseBranchDeploy()), [], "branch-deploy evidence должен проходить");

// 3. Mismatch: deployed SHA не равен branch_source.sha.
{
  const evidence = baseBranchDeploy();
  evidence.deployment.deployed_sha = OTHER;
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("branch-deploy: deployed SHA")), JSON.stringify(failures));
}

// 4. Mismatch: source_ref не равен branch_source.ref.
{
  const evidence = baseBranchDeploy();
  evidence.deployment.source_ref = "other-branch";
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("source_ref")), JSON.stringify(failures));
}

// 5. branch_source без hash-bound revision_reads блокирован.
{
  const evidence = baseBranchDeploy();
  evidence.context_gate_v1.branch_source.revision_reads = ["git log -1"];
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("hash-bound receipt")), JSON.stringify(failures));
}

// 6. branch_source с неверным channel блокирован.
{
  const evidence = baseBranchDeploy();
  evidence.context_gate_v1.branch_source.channel = "grep";
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("git-revision-reads")), JSON.stringify(failures));
}

// 7. Легаси: deployed SHA не равен target_sha — отказ.
{
  const evidence = baseLegacy();
  evidence.deployment.deployed_sha = OTHER;
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("не совпадают с context gate")), JSON.stringify(failures));
}

// 8. Editor без успешного build receipt — отказ в обоих режимах.
{
  const evidence = baseBranchDeploy();
  evidence.deployment.receipt = "manual";
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("build receipt")), JSON.stringify(failures));
}

// 9. HEAD target repository не совпадает с gate — отказ.
{
  const failures = run(baseLegacy(), () => OTHER);
  assert.ok(failures.some((f) => f.includes("HEAD не совпадает")), JSON.stringify(failures));
}

// 10. stage-индекс не выдаётся за свежий для branch source: короткий SHA в gate — отказ.
{
  const evidence = baseBranchDeploy();
  evidence.context_gate_v1.target_sha = STAGE.slice(0, 10);
  const failures = run(evidence);
  assert.ok(failures.some((f) => f.includes("target/indexed SHA")), JSON.stringify(failures));
}

{
  const evidence = baseBranchDeploy();
  delete evidence.deployment.runtime_identity;
  assert.ok(run(evidence).some(f => f.includes("runtime identity")));
  evidence.deployment.runtime_identity = {frontend: STAGE, evidence_ref: "runtime:old"};
  assert.ok(run(evidence).some(f => f.includes("runtime identity")));
}
console.log("RUNNER EVIDENCE CONTRACT: PASS (12 cases)");

// 9. Editor на stage-auto-deploy: подтверждённый deploy evidence заменяет build receipt.
{
  const evidence = baseLegacy();
  evidence.deployment.mode = "stage-auto-deploy";
  evidence.deployment.status = "success";
  evidence.deployment.receipt = "stage-auto-deploy:gitlab-pipeline1584-job5423";
  evidence.deployment.evidence_ref = ".reports/<task>/preflight.json";
  assert.ok(run(evidence).some(f => f.includes("build receipt")), "deploy evidence без подтверждения сборки недостаточно");
  evidence.deployment.build_receipt = "build:01a180e6";
  assert.deepEqual(run(evidence), [], "stage требует build receipt и deploy evidence");
  evidence.deployment.evidence_ref = "";
  assert.ok(run(evidence).some(f => f.includes("deploy evidence")), "без deploy evidence stage-деплой отклоняется");
  evidence.deployment.evidence_ref = ".reports/<task>/preflight.json";
  evidence.deployment.status = "failed";
  assert.ok(run(evidence).some(f => f.includes("deploy evidence")), "неуспешный stage-деплой отклоняется");
  evidence.deployment.mode = "editor-build";
  evidence.deployment.status = "success";
  evidence.deployment.receipt = "";
  assert.ok(run(evidence).some(f => f.includes("build receipt")), "editor-build по-прежнему требует build receipt");
}

function baseSandbox() {
  const evidence = baseBranchDeploy();
  evidence.mode = "testing";
  evidence.deployment.mode = "docker-sandbox";
  evidence.deployment.sandbox = {
    profile: "docker-local", url: "http://127.0.0.1:8080",
    image_id: `sha256:${"a".repeat(64)}`, source_sha: BRANCH,
    readiness_ref: "local:sandbox-readiness",
  };
  evidence.deployment.receipt = `docker:${evidence.deployment.sandbox.image_id}`;
  evidence.deployment.target = "local";
  return evidence;
}

assert.deepEqual(run(baseSandbox()), [], "точный Docker candidate проходит без вымышленного olddev build");
for (const url of ["http://localhost:8080", "http://[::1]:8080"]) {
  const evidence = baseSandbox(); evidence.deployment.sandbox.url = url;
  assert.deepEqual(run(evidence), []);
}
for (const mode of ["stage-regression", undefined]) {
  const evidence = baseSandbox(); evidence.mode = mode;
  assert.ok(run(evidence).some(f => f.includes("только для testing")));
}
for (const url of ["https://staging.example.internal", "http://localhost.evil.test", "file:///tmp/editor",
    "http://test-user@localhost:8080", "http://localhost:8080/editor", "http://localhost:8080/?target=stage"]) {
  const evidence = baseSandbox(); evidence.deployment.sandbox.url = url;
  assert.ok(run(evidence).some(f => f.includes("Docker URL")), url);
}
for (const field of ["image_id", "readiness_ref", "source_sha", "profile"]) {
  const evidence = baseSandbox(); delete evidence.deployment.sandbox[field];
  assert.ok(run(evidence).length, field);
}
{
  const evidence = baseSandbox(); evidence.deployment.receipt = "build:fake";
  assert.ok(run(evidence).some(f => f.includes("docker receipt")));
  evidence.deployment.receipt = `docker:${evidence.deployment.sandbox.image_id}`;
  evidence.deployment.runtime_identity.frontend = OTHER;
  assert.ok(run(evidence).some(f => f.includes("runtime identity")));
}
{
  const original = { BASE_URL: "https://staging.example.internal", UI_BASE_URL: "https://staging.example.internal", KEEP: "fixture" };
  const runtime = taskRuntimeEnvironment(baseSandbox(), original);
  assert.deepEqual(runtime, { ...original, BASE_URL: "http://127.0.0.1:8080", UI_BASE_URL: "http://127.0.0.1:8080" });
  assert.equal(original.BASE_URL, "https://staging.example.internal", "исходное окружение не мутируется");
  assert.equal(taskRuntimeEnvironment(baseLegacy(), original), original, "olddev-путь не изменяется");
  const invalid = baseSandbox(); invalid.deployment.sandbox.url = original.BASE_URL;
  assert.throws(() => taskRuntimeEnvironment(invalid, original), /Docker URL/);
}
console.log("DOCKER SANDBOX EVIDENCE CONTRACT: PASS");

function baseNativeLocal() {
  const evidence = baseLegacy();
  evidence.mode = "testing";
  evidence.context_gate_v1 = {
    target_repository: REPO,
    target_sha: STAGE,
    channel: "native-fallback",
    fallback_reason: "tool-unavailable",
    freshness_evidence: "нативный source gate: git archive + точечные чтения",
    revision_reads: [`git show ${STAGE}:src/App.tsx`, `git archive ${STAGE} src | tar -t`],
  };
  evidence.deployment = {
    component: "editor",
    mode: "native-local",
    status: "success",
    source_sha: STAGE,
    deployed_sha: STAGE,
    backend_sha: OTHER,
    runtime_identity: {
      frontend: STAGE,
      backend: OTHER,
      evidence_ref: ".reports/run-evidence/28888-local.json",
      base_url: "http://localhost:3010",
    },
    receipt: "local:stand-3010",
    evidence_ref: ".reports/run-evidence/28888-local.json",
    target: "local",
  };
  return evidence;
}

// native-local + native-fallback: локальный стенд без build стенда проходит,
// но только для testing и только с hash-bound чтениями и локальным origin.
assert.deepEqual(run(baseNativeLocal()), [], "локальный нативный receipt должен проходить");
for (const mode of ["stage-regression", undefined]) {
  const evidence = baseNativeLocal(); evidence.mode = mode;
  assert.ok(run(evidence).some(f => f.includes("только для testing")), String(mode));
}
for (const url of ["https://staging.example.internal", "http://localhost.evil.test", "http://localhost:3010/editor",
    "http://user@localhost:3010"]) {
  const evidence = baseNativeLocal(); evidence.deployment.runtime_identity.base_url = url;
  assert.ok(run(evidence).some(f => f.includes("native-local base_url")), url);
}
{
  const evidence = baseNativeLocal(); evidence.deployment.receipt = "build:local";
  assert.ok(run(evidence).some(f => f.includes("local:<")));
  evidence.deployment.receipt = "local:stand-3010";
  evidence.deployment.evidence_ref = "";
  assert.ok(run(evidence).some(f => f.includes("evidence_ref локального прогона")));
  evidence.deployment.evidence_ref = ".reports/run-evidence/28888-local.json";
  evidence.deployment.status = "failed";
  assert.ok(run(evidence).some(f => f.includes("успешная локальная readiness")));
}
// Fallback без типизированной причины или без hash-bound чтений — отказ.
{
  const evidence = baseNativeLocal(); evidence.context_gate_v1.fallback_reason = "просто так";
  assert.ok(run(evidence).some(f => f.includes("fallback_reason")));
  evidence.context_gate_v1.fallback_reason = "tool-unavailable";
  evidence.context_gate_v1.revision_reads = ["git log -1"];
  assert.ok(run(evidence).some(f => f.includes("hash-bound receipt")));
  evidence.context_gate_v1.revision_reads = [`git show ${OTHER}:src/App.tsx`];
  assert.ok(run(evidence).some(f => f.includes("hash-bound receipt")), "чужой SHA не доказывает чтение target");
  evidence.context_gate_v1.revision_reads = [`git show ${STAGE}:src/App.tsx`];
  evidence.context_gate_v1.freshness_evidence = "";
  assert.ok(run(evidence).some(f => f.includes("подтверждённого чтения source")));
}
// HEAD target repository по-прежнему сверяется.
{
  const failures = run(baseNativeLocal(), () => OTHER);
  assert.ok(failures.some(f => f.includes("HEAD не совпадает")), JSON.stringify(failures));
}
// Локальный receipt переопределяет унаследованный olddev URL.
{
  const original = { BASE_URL: "https://staging.example.internal", UI_BASE_URL: "https://staging.example.internal", KEEP: "fixture" };
  assert.deepEqual(taskRuntimeEnvironment(baseNativeLocal(), original), {
    ...original, BASE_URL: "http://localhost:3010", UI_BASE_URL: "http://localhost:3010",
  });
  const invalid = baseNativeLocal(); invalid.deployment.receipt = "manual";
  assert.throws(() => taskRuntimeEnvironment(invalid, original), /local:</);
}
console.log("NATIVE LOCAL EVIDENCE CONTRACT: PASS");

// Вариант деплоя этапа testing фиксируется явно и сверяется с режимом:
// local — нативный стенд/Docker, olddev — editor-build/stage-auto-deploy.
{
  const evidence = baseNativeLocal(); delete evidence.deployment.target;
  assert.ok(run(evidence).some(f => f.includes("deployment.target=local")), "local без target блокируется");
  evidence.deployment.target = "olddev";
  assert.ok(run(evidence).some(f => f.includes("требует deployment.target=local")));
  evidence.deployment.target = "stage";
  assert.ok(run(evidence).some(f => f.includes("допускает только local или olddev")));
}
{
  const evidence = baseSandbox(); delete evidence.deployment.target;
  assert.ok(run(evidence).some(f => f.includes("deployment.target=local")), "Docker без target блокируется");
}
{
  const evidence = baseBranchDeploy(); evidence.deployment.target = "olddev";
  assert.deepEqual(run(evidence), [], "olddev-сборка проходит с явным target=olddev");
  evidence.deployment.target = "local";
  assert.ok(run(evidence).some(f => f.includes("требует deployment.target=olddev")));
}
console.log("DEPLOY TARGET CONTRACT: PASS");

// Тестовые аккаунты: расширенная матрица допускает до трёх слотов на профиль,
// служебные (QA_CONTENT/ADMIN/EMPTY) — только с явным purpose и не как слот.
{
  const evidence = baseNativeLocal();
  evidence.accounts = {
    parallel_slots: ["VALID", "SECOND"],
    service: [{ prefix: "QA_CONTENT", purpose: "tests/ui/conftest.py content fixture" }],
  };
  assert.deepEqual(run(evidence), [], "три слота и служебный аккаунт с purpose допустимы");

  evidence.accounts = { parallel_slots: ["VALID", "SECOND", "THIRD", "TEST"] };
  assert.deepEqual(run(evidence), [], "все четыре слота допустимы одновременно");
  evidence.accounts.parallel_slots.push("UI5", "UI6", "UI7", "UI8");
  assert.deepEqual(run(evidence), []);
}
for (const [accounts, marker] of [
  [{ parallel_slots: ["VALID", "VALID"] }, "повторяющийся префикс"],
  [{ parallel_slots: ["VALID", "ADMIN"] }, "допускает только VALID, SECOND, THIRD"],
  [{ parallel_slots: ["VALID", "SECOND", "THIRD", "TEST", "UI5"] }, "8 или 12"],
  [{ parallel_slots: ["EMPTY"] }, "допускает только"],
  [{ service: [{ prefix: "ADMIN" }] }, "требует purpose"],
  [{ service: [{ prefix: "BITRIX24", purpose: "intake" }] }, "служебные префиксы"],
  [{ parallel_slots: ["ADMIN"], service: [{ prefix: "ADMIN", purpose: "admin module" }] }, "одновременно слотом и служебным"],
  [[], "объектом"],
]) {
  const evidence = baseNativeLocal();
  evidence.accounts = accounts;
  assert.ok(run(evidence).some((f) => f.includes(marker)), `${JSON.stringify(accounts)} → ${marker}`);
}
console.log("EDITOR ACCOUNT SLOTS CONTRACT: PASS");

// Редактор — монолит: модель источника обязана покрывать обе половины.
{
  const evidence = baseLegacy();
  delete evidence.source_model;
  assert.ok(run(evidence).some((f) => f.includes("обеими половинами монолита")), "без source_model — отказ");

  evidence.source_model = { repos: ["slider-web-editor"] };
  assert.ok(run(evidence).some((f) => f.includes("отсутствует: flask-slider-webeditor")), "одна половина — отказ");

  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor"], incomplete: true };
  assert.ok(run(evidence).some((f) => f.includes("INCOMPLETE_SOURCE_MODEL")), "incomplete — отказ");

  evidence.source_model = { repos: "slider-web-editor" };
  assert.ok(run(evidence).some((f) => f.includes("массивом имён репозиториев")), "не массив — отказ");

  evidence.source_model = ["slider-web-editor", "flask-slider-webeditor"];
  assert.ok(run(evidence).some((f) => f.includes("объектом")), "массив вместо объекта — отказ");

  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor", "pptx-converter-service"] };
  assert.deepEqual(run(evidence), [], "смежный репозиторий дополнительно допустим");

  const other = baseLegacy();
  delete other.source_model;
  other.deployment.component = "converter";
  other.deployment.mode = "stage-auto-deploy";
  delete other.deployment.receipt;
  assert.deepEqual(run(other), [], "для не-Редактора source_model не требуется");
}
console.log("EDITOR SOURCE MODEL CONTRACT: PASS");
