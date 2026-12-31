// Проверка evidence для scripts/run-slider-qa-task-tests.mjs.
// Разделение независимых доказательств (ревью 2026-09-28):
//  - context_gate_v1 — свежесть Graphify для конкретного repository/SHA
//    (target_sha == indexed_sha == git HEAD этого repository);
//  - branch_source — типизированный доказанный fallback для ветки вне индекса:
//    channel=git-revision-reads + hash-bound revision_reads (каждая содержит полный SHA);
//  - deployment — source/deployed SHA целевого продукта + build receipt;
//    при branch-deploy сверяется с branch_source, а не с stage-HEAD.
//  - docker-sandbox / native-local — локальные receipt'ы (без build стенда),
//    допустимы только в testing; проверяются loopback-URL и evidence_ref.
//  - deployment.target — вариант деплоя этапа testing: local (нативный/Docker)
//    или olddev (editor-build/stage-auto-deploy); для локальных режимов обязателен.
//  - native-fallback — типизированный отказ от Graphify-индекса
//    (fallback_reason + hash-bound revision_reads); без него source-gate блокирует.
// SHA автотестового repo не приравнивается к SHA Editor; stage-индекс не
// помечается свежим для branch source.
import { readFileSync, realpathSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { validateBatchRun } from "./qa-batch.mjs";
import { graphifyRepositoryPaths } from "./graphify-paths.mjs";

const FULL_SHA = /^[0-9a-f]{40}$/i;
const CONTROL_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

function checkGraph(gate, receipt) {
  try {
    const declaration = JSON.parse(readFileSync(resolve(CONTROL_ROOT, "configs/mcp/graphify.json"), "utf8"));
    const name = declaration.repositories.find((item) => {
      try {
        const paths = graphifyRepositoryPaths(item, CONTROL_ROOT, declaration);
        return realpathSync(paths.source) === realpathSync(gate.target_repository) &&
          realpathSync(paths.projectPath) === realpathSync(receipt.project_path);
      } catch {
        return false;
      }
    });
    if (!name) return false;
    const result = spawnSync(process.execPath, [resolve(CONTROL_ROOT, "scripts/graphify-workspace.mjs"), "--check", name], { encoding: "utf8" });
    return !result.error && result.status === 0;
  } catch {
    return false;
  }
}
// native-local — локальный нативный стенд (yarn dev + локальный API-прокси).
// Это не deploy: receipt описывает локальный runtime, а не сборку стенда.
const NATIVE_LOCAL_FALLBACK_REASONS = ["tool-unavailable", "index-missing", "index-stale", "transport-closed", "refresh-failed"];

// QA_CONTENT/ADMIN/EMPTY — служебные: только свои модули.
export const PARALLEL_ACCOUNT_PREFIXES = ["VALID", "SECOND", "THIRD", "TEST",
  ...Array.from({ length: 8 }, (_, i) => `UI${i + 5}`)];
export const SERVICE_ACCOUNT_PREFIXES = ["QA_CONTENT", "ADMIN", "EMPTY"];
const ACCOUNT_PREFIX = /^[A-Z][A-Z0-9_]*$/;

// Вариант деплоя этапа testing выбирает пользователь своей командой:
// local — собственный локальный стенд (нативный или Docker), olddev — сборка стенда.
export const DEPLOY_TARGETS = ["local", "olddev"];
// Редактор — монолит из двух половин: модель по одной половине неполна.
export const EDITOR_MONOLITH_REPOS = ["slider-web-editor", "flask-slider-webeditor"];
const LOCAL_DEPLOY_MODES = ["native-local", "docker-sandbox"];
const STAND_DEPLOY_MODES = ["editor-build", "stage-auto-deploy"];

function sourceModelFailures(evidence) {
  const deployment = evidence.deployment ?? {};
  const model = evidence.source_model;
  if (model === undefined) {
    return deployment.component === "editor"
      ? ["для Редактора нужен source_model.repos с обеими половинами монолита: slider-web-editor и flask-slider-webeditor"]
      : [];
  }
  if (typeof model !== "object" || model === null || Array.isArray(model)) {
    return ["source_model должен быть объектом { repos, incomplete? }"];
  }
  if (model.incomplete === true) {
    return ["source_model помечен INCOMPLETE_SOURCE_MODEL: вердикт по монолиту требует анализа обеих половин"];
  }
  const repos = model.repos;
  if (!Array.isArray(repos) || repos.some((repo) => typeof repo !== "string")) {
    return ["source_model.repos должен быть массивом имён репозиториев"];
  }
  if (deployment.component !== "editor") return [];
  const missing = EDITOR_MONOLITH_REPOS.filter((repo) => !repos.includes(repo));
  if (missing.length) {
    return [`для Редактора source_model.repos должен включать обе половины монолита; отсутствует: ${missing.join(", ")}`];
  }
  return [];
}

function deployTargetFailures(evidence) {
  const deployment = evidence.deployment ?? {};
  const { mode, target } = deployment;
  if (target === undefined) {
    // Локальный receipt доказывает локальность, но не выбор варианта пользователем.
    if (LOCAL_DEPLOY_MODES.includes(mode)) {
      return [`для ${mode} нужен deployment.target=local: вариант деплоя этапа testing указывается явно`];
    }
    return [];
  }
  if (!DEPLOY_TARGETS.includes(target)) {
    return [`deployment.target допускает только ${DEPLOY_TARGETS.join(" или ")}`];
  }
  if (LOCAL_DEPLOY_MODES.includes(mode) && target !== "local") {
    return [`deployment.mode=${mode} требует deployment.target=local`];
  }
  if (STAND_DEPLOY_MODES.includes(mode) && target !== "olddev") {
    return [`deployment.mode=${mode} требует deployment.target=olddev`];
  }
  return [];
}

function accountFailures(evidence) {
  const accounts = evidence.accounts;
  if (accounts === undefined) return [];
  if (!accounts || typeof accounts !== "object" || Array.isArray(accounts)) {
    return ["accounts должен быть объектом { parallel_slots, service }"];
  }
  const failures = [];
  const slots = accounts.parallel_slots ?? [];
  if (!Array.isArray(slots)) {
    failures.push("accounts.parallel_slots должен быть массивом префиксов");
  } else {
    if (slots.length > 4 && ![8, 12].includes(slots.length)) {
      failures.push("для расширенной матрицы нужны 8 или 12 слотов");
    }
    if (new Set(slots).size !== slots.length) {
      failures.push("accounts.parallel_slots содержит повторяющийся префикс");
    }
    if (!slots.every((prefix) => ACCOUNT_PREFIX.test(prefix ?? "") && PARALLEL_ACCOUNT_PREFIXES.includes(prefix))) {
      failures.push(`accounts.parallel_slots допускает только ${PARALLEL_ACCOUNT_PREFIXES.join(", ")}`);
    }
  }
  const service = accounts.service ?? [];
  if (!Array.isArray(service)) {
    failures.push("accounts.service должен быть массивом { prefix, purpose }");
    return failures;
  }
  for (const item of service) {
    if (!item || typeof item !== "object" || !SERVICE_ACCOUNT_PREFIXES.includes(item.prefix ?? "")) {
      failures.push(`accounts.service допускает только служебные префиксы ${SERVICE_ACCOUNT_PREFIXES.join(", ")}`);
      break;
    }
    if (typeof item.purpose !== "string" || !item.purpose.trim()) {
      failures.push(`служебный аккаунт ${item.prefix} требует purpose (модуль или сценарий)`);
      break;
    }
    if (Array.isArray(slots) && slots.includes(item.prefix)) {
      failures.push(`аккаунт ${item.prefix} не может быть одновременно слотом и служебным`);
      break;
    }
  }
  return failures;
}

function loopbackFailures(url, label) {
  try {
    const parsed = new URL(url);
    if (!["http:", "https:"].includes(parsed.protocol) ||
        !["localhost", "127.0.0.1", "[::1]"].includes(parsed.hostname) ||
        parsed.username || parsed.password || parsed.pathname !== "/" || parsed.search || parsed.hash) throw new Error();
    return [];
  } catch {
    return [`${label} должен указывать на локальный origin без credentials, пути или параметров`];
  }
}

function nativeLocalFailures(evidence) {
  const deployment = evidence.deployment ?? {};
  const runtime = deployment.runtime_identity ?? {};
  const failures = [];
  if (evidence.mode !== "testing") failures.push("native-local допустим только для testing, не для stage-regression");
  if (!deployment.component || deployment.status !== "success") {
    failures.push("для native-local нужны компонент и успешная локальная readiness");
  }
  failures.push(...loopbackFailures(runtime.base_url, "native-local base_url"));
  if (!/^local:[0-9a-z.-]+$/i.test(deployment.receipt ?? "")) {
    failures.push("для native-local нужен receipt вида local:<идентификатор локального запуска>");
  }
  if (!deployment.evidence_ref) failures.push("для native-local нужен evidence_ref локального прогона");
  return failures;
}

function sandboxFailures(evidence) {
  const deployment = evidence.deployment ?? {};
  const sandbox = deployment.sandbox ?? {};
  const failures = [];
  if (evidence.mode !== "testing") failures.push("Docker-песочница допустима только для testing, не для stage-regression");
  if (sandbox.profile !== "docker-local" || !deployment.component || deployment.status !== "success") {
    failures.push("для Docker нужны профиль docker-local, компонент и успешная readiness");
  }
  if (loopbackFailures(sandbox.url, "Docker URL").length) {
    failures.push("Docker URL должен указывать на локальный origin без credentials, пути или параметров");
  }
  if (!/^sha256:[0-9a-f]{64}$/i.test(sandbox.image_id ?? "") || deployment.receipt !== `docker:${sandbox.image_id}`) {
    failures.push("для Docker нужен image_id sha256 и совпадающий docker receipt");
  }
  if (!FULL_SHA.test(sandbox.source_sha ?? "") || sandbox.source_sha !== deployment.source_sha ||
      sandbox.source_sha !== deployment.deployed_sha || !sandbox.readiness_ref || !deployment.runtime_identity?.evidence_ref) {
    failures.push("Docker source/deployed SHA и runtime/readiness evidence должны быть подтверждены");
  }
  return failures;
}

export function taskRuntimeEnvironment(evidence, inherited = process.env) {
  const mode = evidence.deployment?.mode;
  if (mode === "docker-sandbox") {
    const failures = sandboxFailures(evidence);
    if (failures.length) throw new Error(failures[0]);
    const origin = new URL(evidence.deployment.sandbox.url).origin;
    // Локальный receipt не должен запускать pytest с унаследованным olddev URL.
    return { ...inherited, BASE_URL: origin, UI_BASE_URL: origin };
  }
  if (mode === "native-local") {
    const failures = nativeLocalFailures(evidence);
    if (failures.length) throw new Error(failures[0]);
    const origin = new URL(evidence.deployment.runtime_identity.base_url).origin;
    return { ...inherited, BASE_URL: origin, UI_BASE_URL: origin };
  }
  return inherited;
}

function defaultGit(cwd, ...args) {
  const result = spawnSync("git", ["-C", cwd, ...args], { encoding: "utf8" });
  if (result.status !== 0) throw new Error(`git ${args.join(" ")}: ${result.stderr.trim()}`);
  return result.stdout.trim();
}

export function evaluateEvidence(evidence, { git = defaultGit, checkGraph: verifyGraph = checkGraph } = {}) {
  const failures = [];
  const push = (reason) => failures.push(reason);
  failures.push(...accountFailures(evidence));
  const gate = evidence.context_gate_v1 ?? {};
  const nativeFallback = gate.channel === "native-fallback";

  if (!gate.target_repository || !FULL_SHA.test(gate.target_sha ?? "") ||
      (!nativeFallback && gate.target_sha !== gate.indexed_sha)) {
    push("context_gate_v1 не содержит совпадающие target/indexed SHA");
  } else {
    try {
      if (git(gate.target_repository, "rev-parse", "HEAD") !== gate.target_sha) {
        push("target repository HEAD не совпадает с context_gate_v1 target SHA");
      }
    } catch (error) {
      push(`target repository недоступен: ${error.message}`);
    }
  }
  if (nativeFallback) {
    // Прямое source discovery без индекса допустимо только с типизированной
    // причиной и hash-bound чтениями: иначе свежесть source не доказана.
    const reads = Array.isArray(gate.revision_reads) ? gate.revision_reads : [];
    if (!NATIVE_LOCAL_FALLBACK_REASONS.includes(gate.fallback_reason)) {
      push("context_gate_v1.fallback_reason должен быть типизированной причиной недоступности индекса");
    } else if (!reads.length || !reads.every((item) =>
      typeof item === "string" && item.includes(gate.target_sha ?? "\u0000"))) {
      push("native-fallback: нужен hash-bound receipt — revision_reads с полным SHA; без него source-dependent выводы блокированы");
    } else if (!gate.freshness_evidence) {
      push("native-fallback: нужен evidence_ref подтверждённого чтения source");
    }
  } else if (gate.channel === "graphify") {
    const receipt = Array.isArray(gate.tool_receipts) && gate.tool_receipts.find((item) =>
      item?.tool === "query_graph" && item.project_path && item.receipt_ref);
    if (!gate.freshness_evidence || !receipt || !verifyGraph(gate, receipt)) {
      push("Graphify: нет свежего source-bound графа и query receipt");
    }
  } else {
    push("context gate требует Graphify или типизированный native-fallback");
  }

  const branchSource = gate.branch_source ?? null;
  let branchSourceValid = false;
  if (branchSource) {
    if (!FULL_SHA.test(branchSource.sha ?? "") || !branchSource.ref) {
      push("branch_source: нужны ref и полный SHA ветки");
    } else if (branchSource.channel !== "git-revision-reads") {
      push("branch_source.channel должен быть git-revision-reads");
    } else if (!branchSource.reason) {
      push("branch_source: нужна типизированная причина fallback");
    } else {
      const reads = Array.isArray(branchSource.revision_reads) ? branchSource.revision_reads : [];
      if (!reads.length || !reads.every((item) => typeof item === "string" && item.includes(branchSource.sha))) {
        push("branch_source: нужен hash-bound receipt — revision_reads с полным SHA ветки; без него source-dependent выводы блокированы");
      } else {
        branchSourceValid = true;
      }
    }
  }

  const deployment = evidence.deployment ?? {};
  const isSandbox = deployment.mode === "docker-sandbox";
  const isNativeLocal = deployment.mode === "native-local";
  if (isSandbox) failures.push(...sandboxFailures(evidence));
  if (isNativeLocal) failures.push(...nativeLocalFailures(evidence));
  failures.push(...deployTargetFailures(evidence));
  failures.push(...sourceModelFailures(evidence));
  if (branchSourceValid) {
    if (deployment.source_sha !== branchSource.sha || deployment.deployed_sha !== deployment.source_sha) {
      push("branch-deploy: deployed SHA не совпадает с branch_source");
    }
    if (deployment.source_ref !== branchSource.ref) {
      push("branch-deploy: source_ref не совпадает с branch_source.ref");
    }
  } else if (!branchSource &&
             (deployment.source_sha !== gate.target_sha || deployment.deployed_sha !== deployment.source_sha)) {
    push("source/deployed SHA не совпадают с context gate");
  }

  if (deployment.component === "editor") {
    if (!FULL_SHA.test(deployment.backend_sha ?? "") || deployment.runtime_identity?.backend !== deployment.backend_sha) {
      push("для редактора требуется полный backend SHA и совпадающая backend runtime identity");
    }
    if (deployment.runtime_identity?.frontend !== deployment.deployed_sha ||
        !deployment.runtime_identity?.evidence_ref ||
        (deployment.backend_sha && deployment.runtime_identity?.backend !== deployment.backend_sha)) {
      push("для редактора требуется совпадающая runtime identity");
    }
    if (!isSandbox && isNativeLocal) {
      // Локальный нативный стенд: сборки стенда нет, подтверждение — локальный
      // runtime receipt и evidence_ref прогона (проверены выше).
    } else if (!isSandbox && deployment.mode === "stage-auto-deploy") {
      if (deployment.status !== "success" || !deployment.receipt || !deployment.evidence_ref) {
        push("для редактора требуется подтверждённый stage-auto-deploy с deploy evidence");
      }
      if (!/^build:[0-9a-f-]+$/i.test(deployment.build_receipt ?? "")) {
        push("для редактора требуется успешный build receipt");
      }
    } else if (!isSandbox && (deployment.mode !== "editor-build" || deployment.status !== "success" ||
        !/^build:[0-9a-f-]+$/i.test(deployment.receipt ?? ""))) {
      push("для редактора требуется успешный build receipt");
    }
  } else if (!isSandbox && !isNativeLocal && (deployment.mode !== "stage-auto-deploy" || !deployment.component)) {
    push("для остальных сервисов нужен проверенный stage SHA и stage-auto-deploy");
  }
  return failures;
}

export function checkEvidence(taskId, evidencePath, deps = {}) {
  let evidence;
  try {
    evidence = JSON.parse(readFileSync(evidencePath, "utf8"));
  } catch {
    throw new Error("QA PREFLIGHT BLOCKED: evidence JSON отсутствует или некорректен");
  }
  if (String(evidence.task_id) !== taskId) {
    throw new Error("QA PREFLIGHT BLOCKED: evidence относится к другой задаче");
  }
  if (evidence.batch_file) {
    validateBatchRun(JSON.parse(readFileSync(evidence.batch_file, "utf8")), evidence);
  } else if (evidence.batch_basis) {
    throw new Error("QA PREFLIGHT BLOCKED: batch_basis без batch_file");
  }
  const failures = evaluateEvidence(evidence, deps);
  if (failures.length) {
    throw new Error(`QA PREFLIGHT BLOCKED: ${failures[0]}`);
  }
}
