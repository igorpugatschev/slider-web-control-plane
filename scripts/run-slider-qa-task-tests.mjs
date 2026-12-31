#!/usr/bin/env node
// Запускает task-specific pytest только после проверки владения QA-контуром.
import { existsSync, readFileSync, realpathSync, statSync } from "node:fs";
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash, randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { checkEvidence, taskRuntimeEnvironment } from "./lib/qa-task-evidence.mjs";
import { controlMainRoot, resolveVenvPython, samePath, VENV_PYTHON_CANDIDATES } from "./lib/qa-task-paths.mjs";

const controlRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
// Локи и sibling-репозитории control-plane разрешаются от основного checkout
// клона: из linked worktree git-common-dir указывает на него.
const mainRoot = controlMainRoot(controlRoot);

function fail(reason) {
  throw new Error(`QA PREFLIGHT BLOCKED: ${reason}`);
}

function git(cwd, ...args) {
  const result = spawnSync("git", ["-C", cwd, ...args], { encoding: "utf8" });
  if (result.status !== 0) fail(`git ${args.join(" ")}: ${result.stderr.trim()}`);
  return result.stdout.trim();
}

function canonical(path) {
  if (!existsSync(path)) fail(`путь не существует: ${path}`);
  return realpathSync(path);
}

// Спавним неразрешённый путь: realpath venv-питона указывает на базовый
// интерпретатор, и запуск через него отключает site-packages venv.
function venvPython(worktree) {
  const python = resolveVenvPython(worktree);
  if (!python) fail(`в task-worktree нет venv-интерпретатора (${VENV_PYTHON_CANDIDATES.join(" | ")})`);
  return python;
}

function pytestSelection(command) {
  const optionsWithValues = new Set(["--ignore", "--ignore-glob", "--deselect", "-k", "-m", "-c", "-o",
    "--override-ini", "--rootdir", "--confcutdir", "--basetemp", "--junitxml", "--junit-xml"]);
  const selected = [];
  let positional = false;
  let collectOnly = false;
  for (let index = 3; index < command.length; index += 1) {
    const argument = command[index];
    if (!positional && argument === "--") { positional = true; continue; }
    if (!positional && ["--collect-only", "--co"].includes(argument)) { collectOnly = true; continue; }
    if (!positional && optionsWithValues.has(argument)) { index += 1; continue; }
    if (positional || !argument.startsWith("-")) selected.push(argument.split("::", 1)[0]);
  }
  return { selected, collectOnly };
}

function browserPlanTargetPaths(planPath) {
  let plan;
  try {
    plan = JSON.parse(readFileSync(planPath, "utf8"));
  } catch (error) {
    fail(`browser-plan не читается как JSON: ${error.message}`);
  }
  if (!plan || !Array.isArray(plan.nodes) || plan.nodes.length === 0) {
    fail("browser-plan должен содержать непустой массив nodes");
  }
  return [...new Set(plan.nodes.map((node) => {
    if (typeof node !== "string") fail("browser-plan nodes должны быть строками");
    const delimiter = node.indexOf("::");
    const path = delimiter < 0 ? "" : node.slice(0, delimiter);
    const test = delimiter < 0 ? "" : node.slice(delimiter + 2);
    const segments = path.split("/");
    if (!path.startsWith("tests/ui/") || !path.endsWith(".py") || path.includes("\\") ||
        segments.some((segment) => ["", ".", ".."].includes(segment)) || !test) {
      fail(`browser-plan содержит недопустимый pytest node: ${node}`);
    }
    return path;
  }))];
}

function sha256(path) {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

function inside(root, path) {
  const value = relative(root, path);
  return value === "" || (!value.startsWith(`..${sep}`) && value !== ".." && !isAbsolute(value));
}

function optionValues(command) {
  const result = new Map();
  for (let index = 3; index < command.length; index += 1) {
    const argument = command[index];
    if (argument === "--") break;
    if (!argument.startsWith("--")) continue;
    const separator = argument.indexOf("=");
    const key = separator < 0 ? argument : argument.slice(0, separator);
    const value = separator < 0 ? command[index + 1] : argument.slice(separator + 1);
    if (result.has(key)) result.set(key, null);
    else result.set(key, value);
    if (separator < 0) index += 1;
  }
  return result;
}

function probePreflight(command, worktree, taskId) {
  const errors = [];
  const values = optionValues(command);
  const required = ["--probe-file", "--package-file", "--envelope-file", "--envelope-sha256",
    "--framework-base-sha", "--run-identity", "--task-owner-dir", "--receipt-file"];
  for (const key of required) {
    if (!values.get(key)) errors.push({ check: "probe", reason: "PROBE_ARGUMENT_REQUIRED", argument: key });
  }
  if (errors.length) return errors;
  let owner;
  try {
    owner = canonical(resolve(values.get("--task-owner-dir")));
  } catch {
    return [{ check: "probe", reason: "PROBE_OWNER_INVALID" }];
  }
  if (basename(owner) !== taskId) errors.push({ check: "probe", reason: "PROBE_OWNER_TASK_MISMATCH" });
  const paths = {};
  for (const [name, key] of [["probe", "--probe-file"], ["package", "--package-file"], ["envelope", "--envelope-file"]]) {
    try {
      const path = canonical(resolve(values.get(key)));
      if (!inside(owner, path) || !statSync(path).isFile()) throw new Error();
      paths[name] = path;
    } catch {
      errors.push({ check: "probe", reason: "PROBE_OWNED_FILE_INVALID", argument: key });
    }
  }
  const unresolvedReceipt = resolve(values.get("--receipt-file"));
  let receipt = unresolvedReceipt;
  try {
    receipt = join(realpathSync(dirname(unresolvedReceipt)), basename(unresolvedReceipt));
  } catch {
    errors.push({ check: "probe", reason: "PROBE_RECEIPT_PATH_INVALID" });
  }
  if (!inside(owner, receipt) || existsSync(receipt)) {
    if (!errors.some((entry) => entry.reason === "PROBE_RECEIPT_PATH_INVALID")) {
      errors.push({ check: "probe", reason: "PROBE_RECEIPT_PATH_INVALID" });
    }
  }
  if (Object.keys(paths).length !== 3) return errors;
  let envelope;
  try {
    envelope = JSON.parse(readFileSync(paths.envelope, "utf8"));
  } catch {
    return [...errors, { check: "probe", reason: "PROBE_ENVELOPE_INVALID" }];
  }
  const probeHash = sha256(paths.probe);
  const packageHash = sha256(paths.package);
  const expectedNodePrefix = `tests/ui/.runtime-probes/test_probe_${probeHash.slice(0, 16)}.py::`;
  const head = git(worktree, "rev-parse", "HEAD");
  const exact = [
    [sha256(paths.envelope), values.get("--envelope-sha256"), "PROBE_ENVELOPE_HASH_MISMATCH"],
    [head, values.get("--framework-base-sha"), "PROBE_FRAMEWORK_SHA_MISMATCH"],
    [envelope.framework_base_sha, head, "PROBE_FRAMEWORK_SHA_MISMATCH"],
    [envelope.run_identity, values.get("--run-identity"), "PROBE_RUN_IDENTITY_MISMATCH"],
    [envelope.task_id, taskId, "PROBE_TASK_ID_MISMATCH"],
    [envelope.probe_sha256, probeHash, "PROBE_SOURCE_HASH_MISMATCH"],
    [envelope.package_sha256, packageHash, "PROBE_PACKAGE_HASH_MISMATCH"],
  ];
  for (const [actual, expected, reason] of exact) {
    if (actual !== expected && !errors.some((entry) => entry.reason === reason)) {
      errors.push({ check: "probe", reason });
    }
  }
  const nodes = envelope.node_ids;
  if (!Array.isArray(nodes) || !nodes.length || new Set(nodes).size !== nodes.length ||
      nodes.some((node) => typeof node !== "string" || !node.startsWith(expectedNodePrefix))) {
    errors.push({ check: "probe", reason: "PROBE_NODE_IDENTITY_MISMATCH" });
  }
  const forwarded = command.slice(command.indexOf("--") + 1);
  const browserIndex = forwarded.findIndex((value) => value === "--browser" || value.startsWith("--browser="));
  const browser = browserIndex < 0 ? null : forwarded[browserIndex].includes("=")
    ? forwarded[browserIndex].split("=", 2)[1] : forwarded[browserIndex + 1];
  if (browser && Array.isArray(nodes) && nodes.some((node) => !node.includes(`[${browser}`))) {
    errors.push({ check: "probe", reason: "PROBE_BROWSER_NODE_MISMATCH" });
  }
  if (envelope.reviewed_execution_intent !== "CONTROLLER_REVIEWED_ONE_ATTEMPT" ||
      envelope.product_pass_implied !== false) {
    errors.push({ check: "probe", reason: "PROBE_REVIEW_CONTRACT_MISMATCH" });
  }
  return errors;
}

function parseBlocked(result, check, fallback) {
  if (!result.error && result.status === 0) return [];
  const text = (result.stderr ?? "").trim();
  try {
    const payload = JSON.parse(text);
    return [{
      check,
      reason: payload.reason ?? fallback,
      next_action: payload.next_action,
      ...(payload.violations ? { violations: payload.violations } : {}),
      ...(payload.bindings ? { bindings: payload.bindings } : {}),
    }];
  } catch {
    return [{ check, reason: fallback }];
  }
}

function ensureTelemetryPhase(args, evidence, env) {
  const session = env.OPENCODE_SESSION_ID;
  const phase = evidence.mode ?? "testing";
  const runId = env.SLIDER_TELEMETRY_RUN_ID || evidence.context?.run_id;
  if (!session) {
    process.stderr.write(`${JSON.stringify({
      status: "OBSERVABILITY_GAP",
      reason: "OPENCODE_SESSION_ID_MISSING",
      task_id: args.taskId,
      phase,
    })}\n`);
    return;
  }
  const command = [
    join(controlRoot, "scripts/agent-telemetry-bind.mjs"),
    "--session", session,
    "--task", args.taskId,
    "--phase", phase,
    "--qa-run-id", runId,
    "--enter-phase", "--from-launcher", "--evidence-ref", resolve(args.evidence),
  ];
  const result = spawnSync(process.execPath, command, { cwd: controlRoot, encoding: "utf8", env });
  if (result.status !== 0) {
    // CLI пишет санитизированный JSON; системные предупреждения Node могут идти рядом.
    const bindingReason = result.stderr?.match(/^\{"status":"FAILED","reason":"([A-Z_]{1,64})"\}$/m)?.[1];
    process.stderr.write(`${JSON.stringify({
      status: "OBSERVABILITY_GAP",
      reason: "TELEMETRY_BIND_FAILED",
      binding_reason: bindingReason ?? "BINDING_UNAVAILABLE",
      task_id: args.taskId,
      phase,
      action: "enter",
    })}\n`);
  }
}

function executeWithContext(args, worktree, evidence, command, env, mode, dryRun = false, explicitTargetPaths = []) {
  const python = venvPython(controlRoot);
  const errors = [];
  const selection = mode === "pytest" ? pytestSelection(command) : { selected: [], collectOnly: false };
  if (!selection.collectOnly && ["matrix", "pytest"].includes(mode)) {
    env.SLIDER_UI_SLOTS = JSON.stringify(evidence.accounts?.parallel_slots ?? []);
    env.SLIDER_UI_SERIAL_REASON = String(evidence.accounts?.serial_reason ?? "").trim();
  }
  const { selected } = selection;
  const targetPaths = [...new Set([
    ...(mode === "pytest" ? selected.filter((argument) => argument.endsWith(".py") && !argument.startsWith("-")) : []),
    ...explicitTargetPaths,
    ...(evidence.helper_contracts?.target_paths ?? []),
  ])];
  if (mode === "pytest" || mode === "matrix") {
    const provenance = spawnSync(python.path, [join(controlRoot, "scripts/qa_fixture_provenance_preflight.py")], {
      cwd: worktree,
      encoding: "utf8",
      env,
      input: JSON.stringify({ worktree, target_paths: targetPaths }),
    });
    errors.push(...parseBlocked(provenance, "fixture-provenance", "FIXTURE_PROVENANCE_PREFLIGHT_FAILED"));
  }
  if (selection.collectOnly) {
    process.stdout.write("HELPER PREFLIGHT NOT_RUN_COLLECT_ONLY\n");
  } else {
    const unsupportedScope = mode === "pytest" && selected.some((argument) => !argument.startsWith("-") &&
      existsSync(resolve(worktree, argument)) && statSync(resolve(worktree, argument)).isDirectory());
    if (unsupportedScope) {
      errors.push({ check: "helpers", reason: "HELPER_SCOPE_UNSUPPORTED" });
    }
    if (!unsupportedScope) {
      const helper = spawnSync(python.path, [join(controlRoot, "scripts/qa_helper_preflight.py")], {
        cwd: worktree, encoding: "utf8", env,
        input: JSON.stringify({ worktree, python: venvPython(worktree).path, evidence,
          target_paths: targetPaths,
          output: join(worktree, ".reports", "helper-contracts", randomUUID()) }),
      });
      errors.push(...parseBlocked(helper, "helpers", "HELPER_PREFLIGHT_FAILED"));
    }
  }
  const candidate = { source_sha: evidence.deployment.source_sha };
  const runtime = evidence.deployment.runtime_identity;
  if (runtime?.frontend) candidate.frontend_sha = runtime.frontend;
  if (runtime?.backend) candidate.backend_sha = runtime.backend;
  const contextRequest = { context: evidence.context, task: args.taskId, phase: evidence.mode ?? "testing" };
  const context = spawnSync(python.path, [join(controlRoot, "scripts/slider_context_test_run.py")], {
    cwd: worktree, encoding: "utf8", env, input: JSON.stringify({ ...contextRequest, preflight_only: true }),
  });
  errors.push(...parseBlocked(context, "context", "CONTEXT_PREFLIGHT_FAILED"));
  if (mode === "probe") errors.push(...probePreflight(command, worktree, args.taskId));
  if (errors.length) {
    process.stderr.write(`${JSON.stringify({ status: "QA_PREFLIGHT_BLOCKED", errors })}\n`);
    process.exitCode = 2;
    return;
  }
  if (dryRun) {
    process.stdout.write(`${JSON.stringify({
      status: "QA_FULL_PREFLIGHT_PASS",
      task_id: args.taskId,
      mode,
      selection: targetPaths,
    })}\n`);
    return;
  }
  // Controller завершает фазу после вердикта, а не после отдельного pytest.
  ensureTelemetryPhase(args, evidence, env);
  const result = spawnSync(python.path, [join(controlRoot, "scripts/slider_context_test_run.py")], {
    cwd: worktree, stdio: ["pipe", "inherit", "inherit"], env,
    input: JSON.stringify({ ...contextRequest, worktree, command, mode,
      candidate, phase: evidence.mode ?? "testing", environment: evidence.deployment.mode,
      tests_sha: git(worktree, "rev-parse", "HEAD") }),
  });
  if (result.error) fail(`context runner не запущен: ${result.error.message}`);
  process.exitCode = result.status ?? 1;
}

function parseArgs(argv) {
  const separator = argv.indexOf("--");
  const options = separator < 0 ? argv : argv.slice(0, separator);
  const command = separator < 0 ? [] : argv.slice(separator + 1);
  const values = {};
  let dryRun = false;
  for (let i = 0; i < options.length;) {
    if (options[i] === "--dry-run") {
      if (dryRun) fail("повторный аргумент --dry-run");
      dryRun = true;
      i += 1;
      continue;
    }
    if (!["--task", "--owner", "--worktree", "--evidence", "--browser-plan"].includes(options[i]) || !options[i + 1]) {
      fail("использование: node scripts/run-slider-qa-task-tests.mjs --task ID --owner codex|opencode --worktree PATH --evidence JSON [--browser-plan JSON | -- .venv/bin/python|.venv/Scripts/python.exe -m pytest|scripts.runtime_probe_runner ...]");
    }
    if (values[options[i]]) fail(`повторный аргумент ${options[i]}`);
    values[options[i]] = options[i + 1];
    i += 2;
  }
  if (!/^\d+$/.test(values["--task"] ?? "")) fail("нужен цифровой task ID");
  if (!["codex", "opencode"].includes(values["--owner"])) fail("owner должен быть codex или opencode");
  if (!values["--worktree"] || !values["--evidence"]) fail("нужны --worktree и --evidence");
  return { taskId: values["--task"], owner: values["--owner"], worktree: values["--worktree"], evidence: values["--evidence"], browserPlan: values["--browser-plan"], dryRun, command };
}

function checkDeliveredMain(repo, taskBranch, evidence) {
  const { deployment: d, delivered_main_sha: sha } = evidence;
  if (d?.component !== "editor" || d.source_ref !== "stage" || d.target !== "olddev" ||
      d.status !== "success" || !["editor-build", "stage-auto-deploy"].includes(d.mode) ||
      !d.evidence_ref || !d.source_sha || d.source_sha !== d.deployed_sha) {
    fail("для main нужен подтверждённый деплой stage на olddev");
  }
  if (sha !== git(repo, "rev-parse", "HEAD") || git(repo, "status", "--porcelain", "--untracked-files=normal")) {
    fail("для main нужен чистый checkout на delivered_main_sha");
  }
  const refs = ["refs/heads/main", `refs/heads/${taskBranch}`];
  const remote = git(repo, "ls-remote", "--heads", "origin", ...refs).split("\n");
  if (!refs.every((ref) => remote.includes(`${sha}\t${ref}`))) {
    fail("для main требуется совпадение HEAD с опубликованными main и веткой задачи");
  }
}

function checkWorktree(taskId, requestedPath, evidencePath) {
  const pathHint = process.env.SLIDER_AUTOTESTS_ROOT || process.env.SLIDER_AUTOTESTS_CANONICAL_PATH || resolve(mainRoot, "../slider-autotests");
  const resolver = spawnSync("bash", [join(controlRoot, "scripts/resolve-slider-autotests-path.sh"), "--canonical", pathHint], { encoding: "utf8" });
  if (resolver.status !== 0) fail(resolver.error?.message || resolver.stderr.trim());
  const repo = canonical(resolver.stdout.trim());
  const worktree = canonical(requestedPath);
  if (!samePath(git(worktree, "rev-parse", "--show-toplevel"), worktree)) fail("путь не является корнем worktree");
  const taskBranch = `codex/qa-${taskId}`;
  const branch = git(worktree, "branch", "--show-current");
  if (branch === "main" && samePath(repo, worktree)) {
    const evidence = JSON.parse(readFileSync(evidencePath, "utf8"));
    if (!evidence.delivered_main_sha) fail(`ожидается ветка ${taskBranch}`);
    checkDeliveredMain(repo, taskBranch, evidence);
  } else if (branch !== taskBranch) fail(`ожидается ветка ${taskBranch}`);
  const registered = git(repo, "worktree", "list", "--porcelain").split("\n\n").some((entry) => {
    const lines = entry.split("\n").map((line) => line.trim());
    return lines.some((line) => line.startsWith("worktree ") && samePath(line.slice("worktree ".length), worktree)) &&
      lines.includes(`branch refs/heads/${branch}`);
  });
  if (!registered) fail("worktree не зарегистрирован за task-веткой в slider-autotests");
  return worktree;
}

// checkEvidence перенесён в scripts/lib/qa-task-evidence.mjs: разделение
// context_gate_v1 (свежесть Graphify) и deployment (source/deployed SHA
// продукта), branch_source как типизированный fallback для веток вне индекса.

function main() {
  const args = parseArgs(process.argv.slice(2));
  const worktree = checkWorktree(args.taskId, args.worktree, args.evidence);
  checkEvidence(args.taskId, args.evidence);
  // PEP 540: на Windows без UTF-8-режима Python читает исходники и YAML в
  // локали cp1251 и падает на не-ASCII содержимом при сборе тестов.
  const withUtf8 = (env) => ({ ...env, PYTHONUTF8: env.PYTHONUTF8 ?? "1" });
  const browserPlan = args.browserPlan;
  if (browserPlan) {
    if (args.command.length) fail("browser-plan нельзя совмещать с произвольной командой");
    const planPath = canonical(resolve(browserPlan));
    const targetPaths = browserPlanTargetPaths(planPath);
    const evidence = JSON.parse(readFileSync(args.evidence, "utf8"));
    const env = withUtf8(taskRuntimeEnvironment(evidence));
    if (!["docker-sandbox", "native-local"].includes(evidence.deployment?.mode)) {
      env.BASE_URL = "https://staging.example.internal";
      env.UI_BASE_URL = "https://staging.example.internal";
    }
    env.SLIDER_MATRIX_APPROVED = "1";
    env.SLIDER_MATRIX_TASK = args.taskId;
    env.SLIDER_MATRIX_WRITER = spawnSync("git", ["-C", controlRoot, "config", "--get", "slider.writerId"],
      { encoding: "utf8" }).stdout.trim() || args.owner;
    env.SLIDER_MATRIX_EVIDENCE_SHA256 = createHash("sha256").update(readFileSync(args.evidence)).digest("hex");
    const python = venvPython(worktree);
    executeWithContext(args, worktree, evidence,
      [python.path, "-m", "scripts.run_browser_matrix", "--plan", planPath], env, "matrix", args.dryRun, targetPaths);
    return;
  }
  if (!args.command.length) {
    if (args.dryRun) fail("--dry-run требует реальную pytest/probe selection или --browser-plan");
    process.stdout.write(`QA PREFLIGHT PASS: task=${args.taskId} worktree=${worktree}\n`);
    return;
  }
  const python = venvPython(worktree);
  const module = args.command[2];
  if (!samePath(canonical(resolve(worktree, args.command[0])), canonical(python.path)) ||
      args.command[1] !== "-m" || !["pytest", "scripts.runtime_probe_runner"].includes(module)) {
    fail(`запускать можно только ${python.relative} -m pytest или scripts.runtime_probe_runner из task-worktree`);
  }
  const evidence = JSON.parse(readFileSync(args.evidence, "utf8"));
  executeWithContext(args, worktree, evidence, [python.path, ...args.command.slice(1)],
    withUtf8(taskRuntimeEnvironment(evidence)), module === "pytest" ? "pytest" : "probe", args.dryRun);
}

try {
  main();
} catch (error) {
  process.stderr.write(`${error.message}\n`);
  process.exitCode = 1;
}
