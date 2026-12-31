#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const ROOT = path.resolve(import.meta.dirname, "..");
const MAP_DIR = path.join(ROOT, "docs", "codemap");
const jsonPath = path.join(MAP_DIR, "codemap.json");
const htmlPath = path.join(MAP_DIR, "codemap.html");
const excluded = [".git", ".venv", ".tmp-xlsx-links", "node_modules", "vendor", "build", "dist", "cache", ".cache", ".reports", "docs/codemap"];
const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
const posix = (value) => value.replaceAll("\\", "/");
const ignored = (file) => excluded.some((entry) => file === entry || file.startsWith(`${entry}/`));
const files = execFileSync("git", ["ls-files", "--cached", "--others", "--exclude-standard", "-z"], { cwd: ROOT })
  .toString("utf8").split("\0").filter(Boolean).map(posix)
  .filter((file) => !ignored(file))
  .filter((file) => {
    const absolute = path.join(ROOT, file);
    return fs.existsSync(absolute) && fs.statSync(absolute).isFile();
  })
  .sort();
const commit = execFileSync("git", ["rev-parse", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();
const dirty = execFileSync("git", ["status", "--porcelain", "--untracked-files=normal"], { cwd: ROOT, encoding: "utf8" }).trim().length > 0;
const generatedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
const map = JSON.parse(fs.readFileSync(jsonPath, "utf8"));

// Удалённые исполнительские маршруты исключаются из всех артефактов карты вместе.
map.nodes = map.nodes.filter(node => node.id !== 'opencode-delegation');
map.edges = map.edges.filter(edge => edge.from !== 'opencode-delegation' && edge.to !== 'opencode-delegation');
map.flows = map.flows.filter(flow => !flow.steps.includes('opencode-delegation'));
const vault = map.nodes.find(node => node.id === 'secrets-vault');
if (vault) {
  vault.entrypoints = ['upsert'];
  vault.evidence = [{path: 'scripts/sync-secrets-to-env.js', symbol: 'function upsert'}];
}
// Журнал terminal/review имеет отдельную исполняемую границу.
map.nodes = map.nodes.filter(node => node.id !== 'execution-ledger');
map.nodes.push({
  id: 'execution-ledger', path: 'scripts/qa-execution-ledger.mjs',
  role: 'Неизменяемые receipts запусков и привязанных поручений OpenCode до ревью Controller',
  entrypoints: ['initRun', 'finishRun', 'reviewRun', 'ledgerStatus', 'executorObservation'],
  tests: ['scripts/tests/test-qa-execution-ledger.mjs'],
  constraints: ['REVIEW_DUE не меняет product verdict и пользовательскую приёмку', 'Session без task anchor не доказывает границу поручения'],
  evidence: [{path: 'scripts/qa-execution-ledger.mjs', symbol: 'export function finishRun'}, {path: 'scripts/qa-execution-ledger.mjs', symbol: 'export function executorObservation'}],
});
map.edges = map.edges.filter(edge => edge.from !== 'execution-ledger' && edge.to !== 'execution-ledger');
map.edges.push({from: 'validation-gates', to: 'execution-ledger', type: 'verified-by', evidence: [{path: 'scripts/check-agent-layer.sh', symbol: 'node --test scripts/tests/test-qa-execution-ledger.mjs'}]});
map.generated_at = generatedAt;
map.generated_from_commit = commit;
const validationGate = map.nodes.find((node) => node.id === "validation-gates");
if (validationGate) {
  validationGate.entrypoints = validationGate.entrypoints.filter(item => item !== 'scripts/check-codex-only-policy.js');
  validationGate.evidence = validationGate.evidence.filter(item => item.symbol !== 'node scripts/check-codex-only-policy.js');
  const guard = 'scripts/check-agent-execution-policy.js';
  if (!validationGate.entrypoints.includes(guard)) {
    validationGate.entrypoints.push(guard);
    validationGate.evidence.push({path: 'scripts/check-agent-layer.sh', symbol: 'node ' + guard});
  }
  const policyTest = 'scripts/tests/test-agent-execution-policy.mjs';
  if (!validationGate.tests.includes(policyTest)) validationGate.tests.push(policyTest);
  const finalizer = "scripts/finalize-control-plane-change.mjs";
  const finalizerTest = "scripts/tests/test-finalize-control-plane-change.mjs";
  if (!validationGate.entrypoints.includes(finalizer)) validationGate.entrypoints.push(finalizer);
  if (!validationGate.tests.includes(finalizerTest)) validationGate.tests.push(finalizerTest);
  if (!validationGate.evidence.some((item) => item.path === finalizer)) {
    validationGate.evidence.push({
      path: finalizer,
      symbol: "function generateAll",
    });
  }
  const gateStatus = "scripts/render-slider-qa-gate-status.mjs";
  const gateStatusTest = "scripts/tests/test-slider-qa-gate-status.mjs";
  if (!validationGate.entrypoints.includes(gateStatus)) validationGate.entrypoints.push(gateStatus);
  if (!validationGate.tests.includes(gateStatusTest)) validationGate.tests.push(gateStatusTest);
}
const promptPolicyTest = "scripts/tests/test-agent-prompt-regression.mjs";
const activeRecordsTest = "scripts/tests/test-slider-qa-active-records.mjs";
const taskStateValidator = map.nodes.find(node => node.id === "task-state-validator");
for (const node of [validationGate, taskStateValidator].filter(Boolean)) {
  if (!node.tests.includes(activeRecordsTest)) node.tests.push(activeRecordsTest);
}
if (taskStateValidator && !taskStateValidator.evidence.some(item => item.symbol === "validateActiveRecords")) {
  taskStateValidator.evidence.push({path: "scripts/validate-slider-qa-task-state.mjs", symbol: "validateActiveRecords"});
}
if (validationGate && fs.existsSync(path.join(ROOT, promptPolicyTest))) {
  if (!validationGate.tests.includes(promptPolicyTest)) validationGate.tests.push(promptPolicyTest);
}
if (!map.scope.includes(".opencode/")) map.scope.push(".opencode/");
map.nodes = map.nodes.filter((node) => node.id !== "opencode-qa-launcher");
map.nodes.push({
  id: "opencode-qa-launcher",
  path: "scripts/launch-opencode-qa-v2.mjs",
  role: "Запускает отдельный API V2 с проектным env и TUI закреплённой сессии",
  entrypoints: ["launchPlan", "prepareSession", "runtimeReady", "main"],
  tests: ["scripts/tests/test-launch-opencode-v2.mjs", "scripts/tests/test_launch_opencode_qa.py"],
  constraints: ["Только loopback", "Не создаёт сессию", "Не отправляет prompt", "Пустой реестр и pending не PASS"],
  evidence: [{ path: "scripts/launch-opencode-qa-v2.mjs", symbol: "launchPlan" }],
});
map.edges = map.edges.filter((edge) => edge.from !== "opencode-qa-launcher" && edge.to !== "opencode-qa-launcher");
map.edges.push({
  from: "governance", to: "opencode-qa-launcher", type: "launches",
  evidence: [{ path: "scripts/launch-opencode-qa.sh", symbol: 'exec node "$ROOT/scripts/launch-opencode-qa-v2.mjs"' }],
});
map.nodes = map.nodes.filter((node) => node.id !== "opencode-source-gate");
map.edges = map.edges.filter((edge) => edge.from !== "opencode-source-gate" && edge.to !== "opencode-source-gate");
map.nodes = map.nodes.filter((node) => node.id !== "opencode-mcp-launcher");
map.nodes.push({
  id: "opencode-mcp-launcher",
  path: "scripts/run-opencode-project-mcp.mjs",
  role: "Разрешает MCP-пути checkout и локального профиля; Windows UNC направляет в WSL",
  entrypoints: ["main", "launchPlan"],
  tests: ["scripts/tests/test-opencode-project-mcp.mjs"],
  constraints: ["Локальный профиль ignored", "Не запускает Windows CMD из UNC"],
  evidence: [{ path: "scripts/run-opencode-project-mcp.mjs", symbol: "launchPlan" }],
});
map.edges = map.edges.filter((edge) => edge.from !== "opencode-mcp-launcher" && edge.to !== "opencode-mcp-launcher");
map.edges.push(
  { from: "governance", to: "opencode-mcp-launcher", type: "configures", evidence: [{ path: "opencode.json", symbol: "mcp.graphify.command" }] },
);
map.flows = map.flows.filter((flow) => flow.id !== "opencode-source-discovery");
map.flows.push({
  id: "opencode-source-discovery",
  name: "OpenCode source discovery",
  trigger: "Прямое чтение исходников или файловый поиск в OpenCode",
  steps: ["governance", "graphify-mcp"],
  outcome: "Единый маршрут graphify-first: проверка свежести, Graphify query, точные исходники и scoped fallback",
});
map.nodes = map.nodes.filter((node) => node.id !== "opencode-figma-context");
map.nodes.push({
  id: "opencode-figma-context",
  path: ".opencode/plugins/figma-context-gate.js",
  role: "Требует официальный Figma design context и screenshot перед записью файлов по макету",
  entrypoints: ["FigmaContextGate", "setup", "chat.message", "tool.execute.before", "tool.execute.after"],
  tests: ["scripts/tests/test-opencode-figma-context-gate.mjs", "scripts/tests/test-opencode-v2-plugins.mjs"],
  constraints: [
    "Gate активируется по actionable Figma URL",
    "figma-design-to-code загружается до get_design_context",
    "Truncated output не создаёт receipt",
    "Write-to-canvas не разрешается автоматически",
  ],
  evidence: [
    { path: ".opencode/plugins/figma-context-gate.js", symbol: "export const FigmaContextGate" },
    { path: ".agents/skills/figma-design-to-code/SKILL.md", symbol: "# Figma design context для QA" },
    { path: "opencode.json", symbol: "mcp.slider-context" },
  ],
});
map.edges = map.edges.filter((edge) => edge.from !== "opencode-figma-context" && edge.to !== "opencode-figma-context");
map.edges.push(
  { from: "governance", to: "opencode-figma-context", type: "governs", evidence: [{ path: "AGENTS.md", symbol: "figma-design-to-code" }] },
  { from: "skill-router", to: "opencode-figma-context", type: "selects", evidence: [{ path: "configs/codex-skill-router.directions.json", symbol: "figma-design-context" }] },
);
map.flows = map.flows.filter((flow) => flow.id !== "opencode-figma-design-context");
map.flows.push({
  id: "opencode-figma-design-context",
  name: "OpenCode Figma design context",
  trigger: "Actionable Figma design URL в prompt или task context",
  steps: ["governance", "skill-router", "opencode-figma-context", "agent-layer"],
  outcome: "Запись файлов разрешена после skill receipt и полного design context со screenshot",
});
if (!map.scope.includes("qa-agent-methodology/")) map.scope.push("qa-agent-methodology/");
map.nodes = map.nodes.filter((node) => node.id !== "qa-methodology");
map.nodes.push({
  id: "qa-methodology",
  path: "qa-agent-methodology",
  role: "Переносимая QA-методология, автономный skill bundle и локальный полнотекстовый literature corpus",
  entrypoints: ["qa-agent-methodology/skills/qa-test-design/SKILL.md", "qa-agent-methodology/scripts/install.mjs:target", "scripts/build-qa-literature-corpus.py:build"],
  tests: ["qa-agent-methodology/scripts/validate.mjs", "qa-agent-methodology/scripts/test-retrieval.mjs", "qa-agent-methodology/scripts/test-install.mjs", "scripts/tests/test_build_qa_literature_corpus.py"],
  constraints: ["Project-neutral knowledge", "LF-normalized portable files", "Atomic personal skill install", "Commercial fulltext remains local and git-ignored"],
  evidence: [
    { path: "qa-agent-methodology/skills/qa-test-design/SKILL.md", symbol: "## Обязательный порядок" },
    { path: "qa-agent-methodology/scripts/install.mjs", symbol: "const target" },
    { path: "scripts/build-qa-literature-corpus.py", symbol: "def build" },
  ],
});
map.edges = map.edges.filter((edge) => edge.from !== "qa-methodology" && edge.to !== "qa-methodology");
map.edges.push(
  { from: "governance", to: "qa-methodology", type: "reads", evidence: [{ path: "AGENTS.md", symbol: "## Маршрутизация проектов QA" }] },
  { from: "qa-methodology", to: "skill-router", type: "writes", evidence: [{ path: "qa-agent-methodology/scripts/install.mjs", symbol: "const target" }] },
);
map.flows = map.flows.filter((flow) => flow.id !== "qa-methodology-installation");
map.flows.push({
  id: "qa-methodology-installation",
  name: "Установка QA-методологии",
  trigger: "Проектирование или ревью тестов",
  steps: ["governance", "qa-methodology", "skill-router"],
  outcome: "Доступен автономный qa-test-design с проверенной базой знаний",
});

map.nodes = map.nodes.filter(node => node.id !== "graphify-mcp");
map.nodes.push({
  id: "graphify-mcp",
  path: "scripts/run-graphify-mcp.mjs",
  role: "Проектное подключение штатного локального Graphify MCP на qa-pc",
  entrypoints: ["main", "launchPlan", "configureText", "scripts/graphify-workspace.mjs"],
  tests: ["scripts/tests/test-graphify-mcp.mjs", "scripts/tests/test-graphify-workspace.mjs", "scripts/tests/test-graphify-locks.mjs", "scripts/tests/smoke-graphify-workspace-mcp.mjs"],
  constraints: ["stdio без фоновой пересборки", "Центральные графы в ignored .reports без записи в product checkout", "Единый launcher Codex и OpenCode без изменения глобальных конфигураций"],
  evidence: [{ path: "scripts/run-graphify-mcp.mjs", symbol: "export function launchPlan" }, { path: "scripts/graphify-workspace.mjs", symbol: "export function repositoryPaths" }],
});
map.edges = map.edges.filter(edge => edge.from !== "graphify-mcp" && edge.to !== "graphify-mcp");
map.edges.push({
  from: "governance", to: "graphify-mcp", type: "configures",
  evidence: [{ path: "configs/mcp/graphify.json", symbol: "launcher" }, { path: "opencode.json", symbol: "mcp.graphify.command" }],
});

if (!map.scope.includes('tools/agent-telemetry-dashboard/')) map.scope.push('tools/agent-telemetry-dashboard/');
map.nodes = map.nodes.filter(node => node.id !== 'telemetry-dashboard');
map.nodes.push({
  id: 'telemetry-dashboard',
  path: 'scripts/agent-telemetry-dashboard.mjs',
  role: 'Локальная read-only панель истории, здоровья сбора и структурных трейсов агентов',
  entrypoints: ['createDashboardServer', 'history', 'trace', 'tools/agent-telemetry-dashboard/index.html'],
  tests: ['scripts/tests/test-agent-telemetry-dashboard.mjs'],
  constraints: ['Только loopback GET', 'SQLite readOnly + query_only', 'Без контента промптов и ответов', 'Полнота и завершение не предполагаются'],
  evidence: [
    { path: 'scripts/agent-telemetry-dashboard.mjs', symbol: 'export function createDashboardServer' },
    { path: 'scripts/lib/agent-telemetry-dashboard.cjs', symbol: 'function withDatabase' },
    { path: 'tools/agent-telemetry-dashboard/dashboard.js', symbol: 'async function openSession' },
  ],
});

const harness = map.nodes.find(node => node.id === "qa-harness");
if (harness) harness.evidence = [{path: "scripts/qa_harness/risk_map.py", symbol: "def build_risk_map"}];
map.nodes = map.nodes.filter(node => node.id !== "qa-runtime-launcher");
map.nodes.push({
  id: "qa-runtime-launcher",
  path: "scripts/run-slider-qa-task-tests.mjs",
  role: "Проверяет локальные контракты изменённых helpers и передаёт разрешённый runtime в контекстный runner",
  entrypoints: ["scripts/run-slider-qa-task-tests.mjs", "scripts/qa_helper_preflight.py", "scripts/slider_context_test_run.py"],
  tests: ["scripts/tests/test_qa_helper_preflight.py", "scripts/tests/test-run-slider-qa-task-tests.mjs"],
  constraints: [
    "Контракты исполняются через venv до pytest, probe или matrix",
    "Область — файлы волны и статические локальные зависимости; динамические связи требуют явного review",
    "Локальный контракт не является продуктовым verdict",
  ],
  evidence: [
    {path: "scripts/run-slider-qa-task-tests.mjs", symbol: "function executeWithContext"},
    {path: "scripts/qa_helper_preflight.py", symbol: "def run_preflight"},
    {path: "scripts/slider_context_test_run.py", symbol: "def execute"},
  ],
});
map.edges = map.edges.filter(edge => edge.from !== "qa-runtime-launcher" && edge.to !== "qa-runtime-launcher");
map.edges.push({
  from: "agent-layer", to: "qa-runtime-launcher", type: "launches",
  evidence: [{path: "docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md", symbol: "### Локальный контракт изменённых helpers до runtime"}],
});
map.flows = map.flows.filter(flow => flow.id !== "qa-helper-contract-runtime");
map.flows.push({
  id: "qa-helper-contract-runtime",
  name: "Локальный контракт перед runtime",
  trigger: "Запуск адресной волны pytest, probe или matrix",
  steps: ["agent-layer", "qa-runtime-launcher"],
  outcome: "Проверенные локально helpers допускаются к контекстному runtime; неполный или устаревший контракт блокирует запуск",
});
map.edges.push({from: "agent-layer", to: "graphify-mcp", type: "reads", evidence: [{path: "AGENTS.md", symbol: "graphify-first"}]});
map.edges = map.edges.filter((edge, index, all) => all.findIndex(item => JSON.stringify(item) === JSON.stringify(edge)) === index);

const moduleRules = {
  agent_layer: (file) => file.startsWith("agents/"),
  agent_skills: (file) => file.startsWith(".agents/skills/"),
  configs: (file) => file.startsWith("configs/"),
  docs: (file) => file.startsWith("docs/"),
  hooks: (file) => file.startsWith("scripts/codex-hooks/") || file.startsWith(".codex-hook"),
  operations: (file) => file.startsWith("scripts/") && !file.startsWith("scripts/tests/") && !file.startsWith("scripts/qa_harness/"),
  qa_harness: (file) => file.startsWith("scripts/qa_harness/") || /^scripts\/qa_/.test(file),
  qa_methodology: (file) => file.startsWith("qa-agent-methodology/"),
  root: (file) => !file.includes("/"),
  runtime: (file) => file.startsWith("tools/"),
  tests: (file) => file.startsWith("scripts/tests/"),
};
const fingerprints = {};
for (const [moduleId, matches] of Object.entries(moduleRules)) {
  const selected = files.filter(matches);
  const bytes = selected.map((file) => Buffer.concat([Buffer.from(file), Buffer.from([0]), fs.readFileSync(path.join(ROOT, file)), Buffer.from([0]) ]));
  fingerprints[moduleId] = sha256(Buffer.concat(bytes));
}
const lock = {
  current_commit: commit,
  working_tree_dirty: dirty,
  generated_at: generatedAt,
  scanned_scope: map.scope,
  excluded_directories: excluded,
  fingerprint_algorithm: "sha256(path UTF-8 + NUL + current file bytes + NUL), files sorted lexicographically",
  module_fingerprints: fingerprints,
};
const stable = (value) => JSON.stringify(value, (key, item) => (key === "generated_at" || key === "generated_from_commit" ? undefined : item));
const repositoryFingerprint = sha256(files.map((file) => `${file}\0${sha256(fs.readFileSync(path.join(ROOT, file)))}`).join("\n"));
const statusEntries = execFileSync("git", ["status", "--porcelain=v1", "-z", "--untracked-files=all"], { cwd: ROOT }).toString("utf8").split("\0").filter(Boolean);
const dirtyPaths = [...new Set(statusEntries.map((entry) => entry.slice(3)).filter((relative) => !relative.startsWith("docs/codemap/")))].sort();
const untrackedPaths = execFileSync("git", ["ls-files", "--others", "--exclude-standard", "-z"], { cwd: ROOT }).toString("utf8").split("\0").filter((relative) => relative && files.includes(posix(relative)));
const stagedAdded = execFileSync("git", ["diff", "--cached", "--name-only", "--diff-filter=A", "-z"], { cwd: ROOT }).toString("utf8").split("\0").filter((relative) => relative && files.includes(posix(relative)));
const introducedPaths = [...new Set([...untrackedPaths, ...stagedAdded].map(posix))].sort();
let previous = null;
try {
  previous = {
    map: JSON.parse(fs.readFileSync(jsonPath, "utf8")),
    lock: JSON.parse(fs.readFileSync(path.join(MAP_DIR, "codemap.lock"), "utf8")),
  };
} catch {
  previous = null;
}
const unchanged = Boolean(previous)
  && stable(previous.map) === stable(map)
  && previous.lock.repository_fingerprint === repositoryFingerprint
  && previous.lock.included_path_count === files.length
  && JSON.stringify(previous.lock.dirty_authored_paths || []) === JSON.stringify(dirtyPaths)
  && JSON.stringify(previous.lock.included_untracked_authored_paths || []) === JSON.stringify(introducedPaths);
const nodeIds = new Set(map.nodes.map((node) => node.id));
if (map.edges.some((edge) => !nodeIds.has(edge.from) || !nodeIds.has(edge.to))) throw new Error("Codemap edge ссылается на отсутствующий node");
if (map.flows.some((flow) => flow.steps.some((step) => !nodeIds.has(step)))) throw new Error("Codemap flow ссылается на отсутствующий node");
let html = fs.readFileSync(htmlPath, "utf8");
if (!unchanged) {
  fs.writeFileSync(jsonPath, `${JSON.stringify(map, null, 2)}\n`);
  fs.writeFileSync(path.join(MAP_DIR, "codemap.lock"), `${JSON.stringify(lock, null, 2)}\n`);
  html = html.replace(/<div class="meta">.*?<\/div>/g, `<div class="meta">${generatedAt} · commit ${commit}</div>`);
  html = html.replace(/<script id="codemap-data" type="application\/json">[\s\S]*?<\/script>/g, `<script id="codemap-data" type="application/json">${JSON.stringify(map).replaceAll("<", "\\u003c")}</script>`);
  html = html.replace(/fetch\(DATA_URL\)[\s\S]*?function init\(\)/, "data=JSON.parse(document.getElementById('codemap-data').textContent);init();function init()");
  fs.writeFileSync(htmlPath, html);
}
const embeddedMatch = html.match(/<script id="codemap-data" type="application\/json">([\s\S]*?)<\/script>/);
if (!embeddedMatch || stable(JSON.parse(embeddedMatch[1])) !== stable(map)) throw new Error("HTML и JSON используют разные данные");
execFileSync(process.execPath, [path.join(ROOT, "scripts", "check-codemap.js"), ...(unchanged ? [] : ["--write"])], {
  cwd: ROOT,
  env: { ...process.env, CODEMAP_ROOT: ROOT },
  stdio: "inherit",
});
console.log(unchanged
  ? `CODEMAP UNCHANGED: files=${files.length}, nodes=${map.nodes.length}, edges=${map.edges.length}, flows=${map.flows.length}`
  : `CODEMAP UPDATED: files=${files.length}, nodes=${map.nodes.length}, edges=${map.edges.length}, flows=${map.flows.length}`);
