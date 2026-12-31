import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import test from "node:test";
import telemetry from "../lib/agent-telemetry.cjs";
import { controlMainRoot, resolveVenvPython } from "../lib/qa-task-paths.mjs";

const script = resolve("scripts/run-slider-qa-task-tests.mjs");
const task = "28596";
// Фиктивный venv-интерпретатор — POSIX shell script: на Windows его нельзя
// запустить, поэтому исполняющая часть проверяется только на POSIX. Гейты
// владения, путей и evidence проверяются на обеих платформах.
const posixOnly = process.platform === "win32" ? { skip: "фиктивный интерпретатор — POSIX shell script" } : {};

function run(command, args, options = {}) {
  return spawnSync(command, args, { encoding: "utf8", ...options });
}

function preflightReasons(result) {
  const payload = JSON.parse(result.stderr);
  assert.equal(payload.status, "QA_PREFLIGHT_BLOCKED");
  return payload.errors.map((entry) => entry.reason);
}

function matrixPlan(extra = {}) {
  return JSON.stringify({
    nodes: ["tests/ui/test_probe.py::test_safe[chromium]"],
    ...extra,
  });
}

function fixture(t, { legacy = false } = {}) {
  const root = mkdtempSync(join(tmpdir(), "slider-qa-preflight-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const repo = join(root, "slider-autotests");
  const worktrees = join(root, ".worktrees");
  const worktree = legacy ? join(worktrees, `slider-autotests-${task}`) : repo;
  const lockDir = join(root, "lock");
  const evidencePath = join(root, "evidence.json");
  mkdirSync(repo);
  mkdirSync(worktrees);
  for (const args of [
    ["init", "-b", "main"],
    ["config", "user.name", "QA Test"],
    ["config", "user.email", "qa@example.invalid"],
  ]) assert.equal(run("git", args, { cwd: repo }).status, 0);
  writeFileSync(join(repo, "README.md"), "fixture\n");
  mkdirSync(join(repo, "tests/ui"), { recursive: true });
  writeFileSync(join(repo, "tests/ui/test_probe.py"), "def test_safe():\n    assert True\n");
  assert.equal(run("git", ["add", "README.md", "tests/ui/test_probe.py"], { cwd: repo }).status, 0);
  assert.equal(run("git", ["commit", "-m", "fixture"], { cwd: repo }).status, 0);
  const sha = run("git", ["rev-parse", "HEAD"], { cwd: repo }).stdout.trim();
  assert.equal(run("git", ["update-ref", "refs/remotes/origin/main", sha], { cwd: repo }).status, 0);
  const checkout = legacy ? ["worktree", "add", "-b", `codex/qa-${task}`, worktree] : ["switch", "-c", `codex/qa-${task}`];
  assert.equal(run("git", checkout, { cwd: repo }).status, 0);
  mkdirSync(lockDir);
  writeFileSync(join(lockDir, "owner"), "codex");
  writeFileSync(join(lockDir, "meta"), `orchestrator=codex\ntask=${task}\n`);
  const evidence = {
    task_id: task,
    context_gate_v1: {
      target_repository: repo,
      target_sha: sha,
      indexed_sha: sha,
      freshness_evidence: "hash-audit: fixture",
      channel: "native-fallback",
      fallback_reason: "tool-unavailable",
      revision_reads: [`git show ${sha}:README.md`],
    },
    deployment: { component: "dashboard", mode: "stage-auto-deploy", source_sha: sha, deployed_sha: sha },
  };
  const env = {
    ...process.env,
    OPENCODE_SESSION_ID: "",
    QA_ORCHESTRATOR_LOCK_DIR: lockDir,
    SLIDER_AUTOTESTS_ROOT: repo,
    SLIDER_AUTOTESTS_WORKTREES_ROOT: worktrees,
  };
  function invoke(extra = []) {
    writeFileSync(evidencePath, JSON.stringify(evidence));
    return run(process.execPath, [script, "--task", task, "--owner", "codex", "--worktree", worktree,
      "--evidence", evidencePath, ...extra], { env });
  }
  return { root, repo, worktree, lockDir, evidence, evidencePath, env, invoke };
}

async function contextFixture(t, fixture, { stopStage = false } = {}) {
  const python = resolveVenvPython(resolve("."));
  assert.ok(python, "VENV BLOCKED");
  const home = join(fixture.root, "context");
  const seed = run(python.path, ["-c", `
import json, sys, uuid
from slider_context_store import Store
store = Store(sys.argv[1])
scope = 'task:slider-ai:${task}'
def write(action, **args):
    return store.mutate(str(uuid.uuid4()), 'fixture', action, args)
attempt = write('start_refresh', source_id='fixture:requirement')
source = write('finish_refresh', attempt_id=attempt['attempt_id'], status='SUCCESS', content={'text':'Контракт'}, provenance={'provider':'fixture'}, scopes=[scope])
inventory = write('append', item_id='fixture:collection', content={'status':'COLLECTED','sources':[{'receipt':source}],'gaps':[]}, provenance={'channel':'slider-context-collection'}, scopes=[scope])
base = write('snapshot', scope_id=scope, expected_revision=store.list_context(scope)['state']['scope_revision'])
stage = write('start_qa_stage', snapshot_id=base['snapshot_id'], collection_revision_id=inventory['revision_id'], phase='testing')
if ${stopStage ? "True" : "False"}:
    write('checkpoint_stage', run_id=stage['run_id'], evidence={}, checkpoint={
        'next_action':'private-stage-next-action',
        'completion_review':{
            'basis_ref':'fixture:requirement', 'semantic_review_ref':'fixture:review',
            'scope_requirement_ids':['REQ-1'],
            'requirements':[{'id':'REQ-1','scenario_ids':['CASE-1']}],
            'scenarios':[{'id':'CASE-1','status':'NOT_RUN'}],
            'stop_reason':'user_pause', 'user_pause_ref':'fixture:explicit-pause'}})
    write('stop_stage', run_id=stage['run_id'], status='INTERRUPTED',
          reason='private-stage-reason', next_action='private-stage-next-action')
print(json.dumps({'store_id':stage['store_id'], 'run_id':stage['run_id'], 'session_id':'fixture-launcher'}))
`, home], { env: { ...process.env, PYTHONPATH: resolve("scripts") } });
  assert.equal(seed.status, 0, seed.stderr);
  fixture.evidence.context = JSON.parse(seed.stdout);
  fixture.env.SLIDER_CONTEXT_HOME = home;
  const service = spawn(python.path, [resolve("scripts/slider_context_service.py"), "--home", home], { stdio: ["ignore", "pipe", "pipe"] });
  t.after(async () => {
    if (service.exitCode === null) {
      const ended = new Promise(resolve => service.once("exit", resolve));
      service.kill();
      await ended;
    }
  });
  await new Promise((resolve, reject) => {
    service.once("error", reject);
    service.once("exit", code => reject(new Error(`service exited: ${code}`)));
    service.stdout.once("data", data => {
      try { assert.equal(JSON.parse(data).status, "READY"); resolve(); } catch (error) { reject(error); }
    });
  });
  function outputs() {
    const result = run(python.path, ["-c", `
import json, sys
from slider_context_store import Store
s=Store(sys.argv[1]); entries=s.list_context('task:slider-ai:${task}',limit=100)['items']
print(json.dumps([s.read(e['item_id'])['content'] for e in entries if e['item_id'].startswith('qa-output:')]))
`, home], { env: { ...process.env, PYTHONPATH: resolve("scripts") } });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  }
  return { home, python, outputs };
}

test("пропускает основной каталог на ветке задачи без запуска pytest", (t) => {
  const { invoke } = fixture(t);
  assert.match(invoke().stdout, /QA PREFLIGHT PASS/);
});

test("dry-run выполняет полный preflight с реальной pytest selection без STARTED", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "tests"), { recursive: true });
  writeFileSync(join(f.worktree, "tests/test_task.py"), "def test_task():\n    assert True\n");

  const result = f.invoke([
    "--dry-run",
    "--",
    ".venv/bin/python",
    "-m",
    "pytest",
    "tests/test_task.py",
  ]);

  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /QA_FULL_PREFLIGHT_PASS/);
  assert.equal(context.outputs().length, 0);
  assert.doesNotMatch(result.stdout + result.stderr, /TASK_PYTEST_RUN|STARTED/);
});

test("dry-run матрицы передаёт выбранные UI-файлы в preflight без запуска runtime", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "tests/ui"), { recursive: true });
  writeFileSync(join(f.worktree, "tests/ui/test_selection_menu.py"), "def test_selection_menu():\n    assert True\n");
  const plan = join(f.worktree, "matrix.json");
  writeFileSync(plan, JSON.stringify({
    nodes: ["tests/ui/test_selection_menu.py::test_selection_menu[chromium]"],
  }));

  const result = f.invoke(["--dry-run", "--browser-plan", plan]);

  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /QA_FULL_PREFLIGHT_PASS/);
  assert.match(result.stdout, /tests\/ui\/test_selection_menu\.py/);
  assert.equal(context.outputs().length, 0);
  assert.doesNotMatch(result.stdout + result.stderr, /TASK_PYTEST_RUN|MATRIX_STARTED|STARTED/);
});

test("dry-run перечисляет точные отсутствующие helper bindings", posixOnly, (t) => {
  const f = fixture(t);
  const python = resolveVenvPython(resolve("."));
  assert.ok(python, "VENV BLOCKED");
  mkdirSync(join(f.worktree, ".venv/bin"), { recursive: true });
  symlinkSync(python.path, join(f.worktree, ".venv/bin/python"));
  mkdirSync(join(f.worktree, "tests"), { recursive: true });
  writeFileSync(join(f.worktree, "tests/helper.py"), "def prepare_document():\n    return 'ui'\n");
  writeFileSync(
    join(f.worktree, "tests/test_task.py"),
    "from tests.helper import prepare_document\n"
      + "def test_task():\n"
      + "    assert prepare_document() == 'ui'\n",
  );
  f.evidence.helper_contracts = {
    target_paths: ["tests/test_task.py"],
    bindings: [],
  };

  const result = f.invoke([
    "--dry-run",
    "--",
    ".venv/bin/python",
    "-m",
    "pytest",
    "tests/test_task.py",
  ]);

  assert.equal(result.status, 2, result.stderr);
  const payload = JSON.parse(result.stderr);
  const helper = payload.errors.find(entry => entry.check === "helpers");
  assert.equal(helper.reason, "HELPER_BINDINGS_INCOMPLETE");
  assert.deepEqual(helper.bindings.stale, []);
  assert.deepEqual(helper.bindings.missing, [{
    source: "tests/helper.py",
    symbol: "prepare_document",
    sha256: createHash("sha256").update(readFileSync(join(f.worktree, "tests/helper.py"))).digest("hex"),
  }]);
  assert.doesNotMatch(result.stdout + result.stderr, /TASK_PYTEST_RUN|STARTED/);
});

test("блокирует API-подготовку новой Editor UI fixture до браузерного runtime", posixOnly, (t) => {
  const f = fixture(t);
  const python = resolveVenvPython(resolve("."));
  assert.ok(python, "VENV BLOCKED");
  mkdirSync(join(f.worktree, ".venv/bin"), { recursive: true });
  symlinkSync(python.path, join(f.worktree, ".venv/bin/python"));
  mkdirSync(join(f.worktree, "tests/ui"), { recursive: true });
  writeFileSync(
    join(f.worktree, "tests/ui/test_api_setup.py"),
    "from tests.ui.editor_content_helpers import create_disposable_presentation\n"
      + "def test_api_setup(api_client, auth_token):\n"
      + "    create_disposable_presentation(api_client, auth_token)\n",
  );
  const result = f.invoke([
    "--",
    ".venv/bin/python",
    "-m",
    "pytest",
    "--collect-only",
    "tests/ui/test_api_setup.py",
  ]);
  assert.equal(result.status, 2, result.stderr);
  assert.ok(preflightReasons(result).includes("FIXTURE_PROVENANCE_API_SETUP"));
  const payload = JSON.parse(result.stderr);
  assert.deepEqual(payload.errors.find(entry => entry.check === "fixture-provenance").violations, [{
    path: "tests/ui/test_api_setup.py",
    line: 3,
    symbol: "create_disposable_presentation",
    policy: "EDITOR_UI_FIXTURE_MUST_BE_CREATED_THROUGH_UI",
  }]);
  assert.doesNotMatch(result.stdout, /TASK_PYTEST_RUN|context_receipt/);
});

test("отказ закрытого QA-этапа объясняет привязку до запуска матрицы", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f, { stopStage: true });
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "scripts"));
  writeFileSync(join(f.worktree, "scripts/run_browser_matrix.py"), "print('MATRIX_STARTED')\n");
  const plan = join(f.worktree, "plan.json");
  writeFileSync(plan, matrixPlan());
  const result = f.invoke(["--browser-plan", plan]);
  assert.equal(result.status, 2, result.stderr);
  assert.doesNotMatch(result.stdout, /MATRIX_STARTED|context_receipt/);
  assert.doesNotMatch(result.stderr, /private-stage-/);
  assert.deepEqual(preflightReasons(result), ["QA_STAGE_NOT_ACTIVE"]);
  assert.equal(context.outputs().length, 0);
});

test("не превращает exit 0 без журнала тестов в подтверждённое выполнение", posixOnly, async (t) => {
  const f = fixture(t);
  const { worktree, invoke } = f;
  const context = await contextFixture(t, f);
  const python = join(worktree, ".venv/bin/python");
  mkdirSync(join(worktree, ".venv/bin"), { recursive: true });
  writeFileSync(python, "#!/bin/sh\nprintf 'TASK_PYTEST_RUN\\n'\n");
  chmodSync(python, 0o755);
  const result = invoke(["--", ".venv/bin/python", "-m", "pytest", "tests/task_test.py"]);
  assert.equal(result.status, 2, result.stderr);
  assert.match(result.stdout, /TASK_PYTEST_RUN/);
  assert.match(result.stderr, /TEST_LEDGER_INCOMPLETE/);
  assert.equal(context.outputs().length, 2);
  assert.ok(context.outputs().every(output => output.payload.status === "OBSERVED"));
});

test("probe запускается через preflight и сохраняет журнал вложенного pytest", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "scripts"));
  writeFileSync(join(f.worktree, "scripts", "runtime_probe_runner.py"),
    "import subprocess, sys\nsys.exit(subprocess.call([sys.executable, '-m', 'pytest', 'test_probe.py', '-q']))\n");
  writeFileSync(join(f.worktree, "test_probe.py"), "def test_probe(): assert True\n");
  const owner = join(f.root, task);
  mkdirSync(owner);
  const probe = join(owner, "probe.py");
  const packageFile = join(owner, "package.json");
  const envelopeFile = join(owner, "envelope.json");
  const receipt = join(owner, "receipt.json");
  writeFileSync(probe, "def test_case(): pass\n");
  writeFileSync(packageFile, "{}");
  const digest = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
  const probeHash = digest(probe);
  const head = run("git", ["rev-parse", "HEAD"], { cwd: f.worktree }).stdout.trim();
  const envelope = {
    schema_version: 2, deployment_premise: "USER_ATTESTATION",
    reviewed_execution_intent: "CONTROLLER_REVIEWED_ONE_ATTEMPT", product_pass_implied: false,
    task_id: task, run_identity: "fixture-attempt", expires_at: "2099-01-01T00:00:00+00:00",
    framework_base_sha: head, package_sha256: digest(packageFile), probe_sha256: probeHash,
    node_ids: [`tests/ui/.runtime-probes/test_probe_${probeHash.slice(0, 16)}.py::test_case`],
    layer: "stage_delta", pyramid_layer: "ui", primary_component: "editor",
  };
  writeFileSync(envelopeFile, JSON.stringify(envelope));
  const args = ["--", ".venv/bin/python", "-m", "scripts.runtime_probe_runner",
    "--probe-file", probe, "--package-file", packageFile, "--envelope-file", envelopeFile,
    "--envelope-sha256", digest(envelopeFile), "--framework-base-sha", head,
    "--run-identity", "fixture-attempt", "--task-owner-dir", owner, "--receipt-file", receipt];
  const binding = f.evidence.context;
  delete f.evidence.context;
  const missing = f.invoke(args);
  assert.equal(missing.status, 2);
  assert.deepEqual(preflightReasons(missing), ["CONTEXT_BINDING_REQUIRED"]);
  assert.equal(context.outputs().length, 0);
  f.evidence.context = binding;
  const result = f.invoke(args);
  assert.equal(result.status, 0, result.stderr);
  const finished = context.outputs().find(row => row.payload.artifacts.length);
  assert.ok(finished, "вложенный pytest сохранил receipt");
  const blob = finished.payload.artifacts[0].sha256;
  const report = JSON.parse(readFileSync(join(context.home, "blobs", "sha256", blob.slice(0, 2), blob)));
  assert.equal(report.finished, true);
  assert.ok(report.events.some(row => row.when === "call" && row.outcome === "passed"));
  assert.notEqual(f.invoke(["--", ".venv/bin/python", "-m", "arbitrary.module"]).status, 0);
});

test("единый preflight агрегирует probe identity до STARTED и runtime", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "scripts"));
  const marker = join(f.root, "runtime-started");
  writeFileSync(join(f.worktree, "scripts", "runtime_probe_runner.py"),
    `from pathlib import Path\nPath(${JSON.stringify(marker)}).write_text("started")\n`);
  const owner = join(f.root, "wrong-owner");
  mkdirSync(owner);
  const probe = join(owner, "probe.py");
  const packageFile = join(owner, "package.json");
  const envelopeFile = join(owner, "envelope.json");
  writeFileSync(probe, "def test_case(): pass\n");
  writeFileSync(packageFile, "{}");
  const digest = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");
  const probeHash = digest(probe);
  const head = run("git", ["rev-parse", "HEAD"], { cwd: f.worktree }).stdout.trim();
  writeFileSync(envelopeFile, JSON.stringify({
    schema_version: 2, deployment_premise: "USER_ATTESTATION",
    reviewed_execution_intent: "CONTROLLER_REVIEWED_ONE_ATTEMPT", product_pass_implied: false,
    task_id: "wrong-task", run_identity: "wrong-run", expires_at: "2099-01-01T00:00:00+00:00",
    framework_base_sha: head, package_sha256: "0".repeat(64), probe_sha256: probeHash,
    node_ids: [`tests/ui/.runtime-probes/test_probe_${probeHash.slice(0, 16)}.py::test_case`],
    layer: "stage_delta", pyramid_layer: "ui", primary_component: "editor",
  }));
  const result = f.invoke(["--", ".venv/bin/python", "-m", "scripts.runtime_probe_runner",
    "--probe-file", probe, "--package-file", packageFile, "--envelope-file", envelopeFile,
    "--envelope-sha256", digest(envelopeFile), "--framework-base-sha", head,
    "--run-identity", "fixture-attempt", "--task-owner-dir", owner,
    "--receipt-file", join(owner, "receipt.json"), "--", "--browser", "chromium"]);
  assert.equal(result.status, 2, result.stderr);
  const reasons = preflightReasons(result);
  assert.ok(reasons.includes("PROBE_OWNER_TASK_MISMATCH"));
  assert.ok(reasons.includes("PROBE_RUN_IDENTITY_MISMATCH"));
  assert.ok(reasons.includes("PROBE_TASK_ID_MISMATCH"));
  assert.ok(reasons.includes("PROBE_PACKAGE_HASH_MISMATCH"));
  assert.ok(reasons.includes("PROBE_BROWSER_NODE_MISMATCH"));
  assert.equal(context.outputs().length, 0);
  assert.equal(existsSync(marker), false);
});

test("сохраняет реальные фазы pytest, пропуски и ошибки без параметров и stdout", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  writeFileSync(join(f.worktree, "test_probe.py"), `
import pytest
@pytest.mark.parametrize('value', [1], ids=['private-param-value'])
def test_pass(value):
    print('private-stdout-value')
    assert value == 1
def test_fail():
    assert False, 'private-trace-value'
@pytest.mark.skip(reason='private-skip-value')
def test_skip(): pass
@pytest.mark.xfail(reason='private-xfail-value')
def test_xfail(): assert False
@pytest.fixture
def broken(): raise RuntimeError('private-setup-value')
def test_setup(broken): pass
@pytest.fixture
def teardown():
    yield
    raise RuntimeError('private-teardown-value')
def test_teardown(teardown): pass
`);
  // Проверяется журнал существующего runtime, а не авторинг новых fixtures.
  // Коммит в автотестах не меняет SHA кандидата продукта.
  const product = join(f.root, "product");
  assert.equal(run("git", ["clone", "--quiet", f.repo, product]).status, 0);
  f.evidence.context_gate_v1.target_repository = product;
  for (const args of [["add", "test_probe.py"], ["commit", "-m", "baseline runtime fixtures"],
    ["update-ref", "refs/remotes/origin/main", "HEAD"]]) {
    assert.equal(run("git", args, { cwd: f.worktree }).status, 0);
  }
  const args = ["--", ".venv/bin/python", "-m", "pytest", "test_probe.py", "-q", "-s"];
  const binding = f.evidence.context;
  delete f.evidence.context;
  const missingBinding = f.invoke(args);
  assert.equal(missingBinding.status, 2, missingBinding.stderr);
  assert.deepEqual(preflightReasons(missingBinding), ["CONTEXT_BINDING_REQUIRED"]);
  assert.equal(context.outputs().length, 0);
  f.evidence.context = { ...binding, store_id: "wrong-store" };
  const wrongStore = f.invoke(args);
  assert.equal(wrongStore.status, 2);
  assert.deepEqual(preflightReasons(wrongStore), ["STORE_ID_MISMATCH"]);
  assert.equal(context.outputs().length, 0);
  f.evidence.context = binding;
  const result = f.invoke(args);
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /"status":"OBSERVABILITY_GAP"/);
  assert.match(result.stderr, /"reason":"OPENCODE_SESSION_ID_MISSING"/);
  const outputs = context.outputs();
  assert.equal(outputs.length, 2);
  const finished = outputs.find(row => row.payload.artifacts.length);
  assert.equal(finished.payload.status, "OBSERVED");
  const blob = finished.payload.artifacts[0].sha256;
  const reportPath = join(context.home, "blobs", "sha256", blob.slice(0, 2), blob);
  const report = JSON.parse(readFileSync(reportPath, "utf8"));
  assert.equal(report.returncode, 1);
  assert.equal(report.finished, true);
  assert.equal(report.events.filter(row => row.kind === "collected").length, 6);
  for (const [name, when, outcome] of [["test_pass", "call", "passed"], ["test_fail", "call", "failed"],
    ["test_skip", "setup", "skipped"], ["test_xfail", "call", "skipped"],
    ["test_setup", "setup", "failed"], ["test_teardown", "teardown", "failed"]]) {
    assert.ok(report.events.some(row => row.test?.endsWith(`::${name}`) && row.when === when && row.outcome === outcome));
  }
  assert.ok(report.events.some(row => row.expected_failure));
  assert.doesNotMatch(JSON.stringify(report), /private-(param|stdout|trace|skip|xfail|setup|teardown)-value/);
  // Новый успешный прогон не переиспользует предыдущий failed-журнал.
  f.env.HOME = f.root;
  f.env.OPENCODE_SESSION_ID = "ses_fixture";
  const state = join(f.root, ".local/state/slider-agent-telemetry");
  telemetry.setup(state);
  const config = join(state, "config.json");
  writeFileSync(config, JSON.stringify({ ...telemetry.settings(state), enabled: true }));
  const bind = resolve("scripts/agent-telemetry-bind.mjs");
  const old = ["--session", f.env.OPENCODE_SESSION_ID, "--task", "123", "--phase", "testing", "--qa-run-id", "old"];
  assert.equal(run(process.execPath, [bind, ...old, "--enter-phase", "--evidence-ref", "fixture"], { env: f.env }).status, 0);
  const before = readFileSync(config, "utf8");
  const selected = ["--", ".venv/bin/python", "-m", "pytest", "test_probe.py::test_pass", "-q"];
  const conflict = f.invoke(selected);
  assert.equal(conflict.status, 0, conflict.stderr);
  assert.match(conflict.stderr, /"binding_reason":"BINDING_ALREADY_EXISTS"/);
  assert.equal(readFileSync(config, "utf8"), before);
  assert.equal(context.outputs().length, 4);
  assert.equal(run(process.execPath, [bind, ...old, "--exit-phase"], { env: f.env }).status, 0);
  const success = f.invoke(selected);
  assert.equal(success.status, 0, success.stderr);
  assert.doesNotMatch(success.stderr, /OBSERVABILITY_GAP/);
  assert.equal(context.outputs().length, 6);
  const active = JSON.parse(readFileSync(config, "utf8")).sessionBindings;
  assert.equal(Object.values(active)[0].task_id, task);
  const repeat = f.invoke(selected);
  assert.equal(repeat.status, 0, repeat.stderr);
  assert.doesNotMatch(repeat.stderr, /OBSERVABILITY_GAP/);
  assert.deepEqual(JSON.parse(readFileSync(config, "utf8")).sessionBindings, active);
  const finish = run(process.execPath, [bind, "--session", f.env.OPENCODE_SESSION_ID, "--task", task,
    "--phase", "testing", "--qa-run-id", f.evidence.context.run_id, "--exit-phase"], { env: f.env });
  assert.equal(finish.status, 0, finish.stderr);
  assert.deepEqual(JSON.parse(readFileSync(config, "utf8")).sessionBindings, {});
});

test("потеря context ACK после pytest сохраняет terminal result и требует доставить только receipt", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  const servicePath = join(context.home, "service.json");
  const service = readFileSync(servicePath);
  writeFileSync(join(f.worktree, "test_outage.py"), `
import os
from pathlib import Path
def test_outage():
    (Path(os.environ['SLIDER_CONTEXT_HOME']) / 'service.json').unlink()
`);
  const result = f.invoke(["--", ".venv/bin/python", "-m", "pytest", "test_outage.py", "-q"]);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stderr, /CONTEXT_RECEIPT_QUEUED/);
  assert.equal(context.outputs().length, 1);
  const [runDirectory] = readdirSync(join(f.worktree, ".reports/context-runs"));
  const runRoot = join(f.worktree, ".reports/context-runs", runDirectory);
  const terminal = JSON.parse(readFileSync(join(runRoot, "results.json"), "utf8"));
  const delivery = JSON.parse(readFileSync(join(runRoot, "receipt-delivery.json"), "utf8"));
  assert.equal(terminal.returncode, 0);
  assert.equal(terminal.finished, true);
  assert.equal(delivery.status, "QUEUED");
  assert.equal(delivery.product_returncode, 0);
  assert.equal(delivery.product_execution_finished, true);
  writeFileSync(servicePath, service);
  const [pending] = readdirSync(join(context.home, "spool"));
  const queued = JSON.parse(readFileSync(join(context.home, "spool", pending), "utf8"));
  assert.equal(queued.args.item_id, delivery.item_id);
  const drained = run(context.python.path, [resolve("scripts/slider_context_client.py"), "--home", context.home,
    "--drain", "--item-id", queued.args.item_id]);
  assert.equal(drained.status, 0, drained.stderr);
  assert.equal(JSON.parse(drained.stdout).delivered, 1);
  assert.equal(context.outputs().length, 2);
});

test("адаптер матрицы закрепляет оба протокольных журнала и не читает старый итог", posixOnly, async (t) => {
  const f = fixture(t);
  const context = await contextFixture(t, f);
  const bin = join(f.worktree, ".venv/bin");
  mkdirSync(bin, { recursive: true });
  symlinkSync(context.python.path, join(bin, "python"));
  mkdirSync(join(f.worktree, "scripts"));
  // Это producer файлового протокола, не доказательство запуска браузеров.
  writeFileSync(join(f.worktree, "scripts/run_browser_matrix.py"), `
import json, pathlib, sys
root=pathlib.Path(sys.argv[sys.argv.index('--output')+1])/'run-fixture'
root.mkdir(parents=True)
(root/'summary.json').write_text('{}')
partial='partial' in pathlib.Path(sys.argv[sys.argv.index('--plan')+1]).read_text()
for brand in (['chrome'] if partial else ['chrome','yandex']):
    directory=root/brand; directory.mkdir()
    node='tests/ui/test_probe.py::test_safe[private-matrix-param]'
    (directory/'ledger.json').write_text(json.dumps({'finished':True,'exitstatus':0,'collected':[node],
        'reports':[{'nodeid':node,'when':'call','outcome':'passed','private':'private-matrix-report'}]}))
`);
  const plan = join(f.worktree, "plan.json");
  writeFileSync(plan, matrixPlan());
  assert.equal(f.invoke(["--browser-plan", plan]).status, 0);
  const final = context.outputs().find(row => row.payload.artifacts.length);
  const digest = final.payload.artifacts[0].sha256;
  const report = JSON.parse(readFileSync(join(context.home, "blobs/sha256", digest.slice(0, 2), digest), "utf8"));
  assert.equal(report.finished, true);
  assert.deepEqual(report.events.filter(row => row.kind === "collected").map(row => row.browser), ["chrome", "yandex"]);
  assert.doesNotMatch(JSON.stringify(report), /private-matrix/);
  writeFileSync(plan, matrixPlan({ partial: true }));
  const partial = f.invoke(["--browser-plan", plan]);
  assert.equal(partial.status, 2, partial.stderr);
  assert.match(partial.stderr, /TEST_LEDGER_INCOMPLETE/);
  assert.equal(context.outputs().length, 4);
});

test("устаревший глобальный QA-lock и pending другой задачи не блокируют preflight", (t) => {
  const { lockDir, invoke } = fixture(t);
  writeFileSync(join(lockDir, "owner"), "opencode");
  writeFileSync(join(lockDir, "meta"), "orchestrator=opencode\ntask=24284\n");
  mkdirSync(join(lockDir, "build-pending"));
  const result = invoke();
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /QA PREFLIGHT PASS/);
  assert.equal(readFileSync(join(lockDir, "owner"), "utf8"), "opencode");
});

test("Docker receipt запускает pytest на loopback, переопределяя унаследованный olddev URL", posixOnly, async (t) => {
  const f = fixture(t);
  const { worktree, evidence, env, invoke } = f;
  await contextFixture(t, f);
  const sha = evidence.deployment.source_sha;
  evidence.mode = "testing";
  evidence.deployment = {
    component: "editor", mode: "docker-sandbox", status: "success",
    source_sha: sha, deployed_sha: sha, backend_sha: sha, target: "local",
    runtime_identity: { frontend: sha, backend: sha, evidence_ref: "local:runtime" },
    receipt: `docker:sha256:${"a".repeat(64)}`,
    sandbox: { profile: "docker-local", url: "http://127.0.0.1:8080", source_sha: sha,
      image_id: `sha256:${"a".repeat(64)}`, readiness_ref: "local:readiness" },
  };
  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor"] };
  env.BASE_URL = env.UI_BASE_URL = "https://staging.example.internal";
  const python = join(worktree, ".venv/bin/python");
  mkdirSync(join(worktree, ".venv/bin"), { recursive: true });
  writeFileSync(python, '#!/bin/sh\nprintf "%s\\n%s\\n" "$BASE_URL" "$UI_BASE_URL"\n');
  chmodSync(python, 0o755);
  const result = invoke(["--", ".venv/bin/python", "-m", "pytest", "tests/task_test.py"]);
  assert.equal(result.status, 2, result.stderr);
  assert.match(result.stdout, /http:\/\/127.0.0.1:8080\nhttp:\/\/127.0.0.1:8080\n/);
});

test("Docker receipt не допускает stage-regression", (t) => {
  const { evidence, invoke } = fixture(t);
  const sha = evidence.deployment.source_sha;
  evidence.mode = "stage-regression";
  evidence.deployment = {
    component: "editor", mode: "docker-sandbox", status: "success",
    source_sha: sha, deployed_sha: sha,
    runtime_identity: { frontend: sha, evidence_ref: "local:runtime" },
    receipt: `docker:sha256:${"a".repeat(64)}`,
    sandbox: { profile: "docker-local", url: "http://127.0.0.1:8080", source_sha: sha,
      image_id: `sha256:${"a".repeat(64)}`, readiness_ref: "local:readiness" },
  };
  assert.match(invoke().stderr, /только для testing/);
});

test("main допускается только для чистой опубликованной версии задачи и подтверждённого stage на olddev", (t) => {
  const { repo, evidence, invoke } = fixture(t);
  const git = (...args) => assert.equal(run("git", args, { cwd: repo }).status, 0);
  git("switch", "main");
  git("remote", "add", "origin", repo);
  evidence.delivered_main_sha = evidence.deployment.source_sha;
  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor"] };
  Object.assign(evidence.deployment, { component: "editor", mode: "editor-build", target: "olddev",
    backend_sha: "b".repeat(40), runtime_identity: { backend: "b".repeat(40), frontend: evidence.deployment.source_sha, evidence_ref: "fixture" },
    status: "success", source_ref: "stage", receipt: "build:abc-123", evidence_ref: "fixture" });
  const result = invoke();
  assert.equal(result.status, 0, result.stderr);
  evidence.deployment.source_ref = task;
  assert.match(invoke().stderr, /деплой stage/);
  evidence.deployment.source_ref = "stage";
  writeFileSync(join(repo, "extra.py"), "pass\n");
  assert.match(invoke().stderr, /чистый checkout/);
  rmSync(join(repo, "extra.py"));
  git("branch", "-d", `codex/qa-${task}`);
  assert.match(invoke().stderr, /опубликованными/);
});

test("принимает ранее созданное дерево и отклоняет main без доставки, чужую ветку и detached HEAD", (t) => {
  const { repo, worktree, evidencePath, env, invoke } = fixture(t, { legacy: true });
  assert.equal(invoke().status, 0);
  const result = run(process.execPath, [script, "--task", task, "--owner", "codex", "--worktree", repo,
    "--evidence", evidencePath], { env });
  assert.match(result.stderr, /ожидается ветка codex\/qa-28596/);
  assert.equal(run("git", ["-C", worktree, "switch", "-c", "codex/qa-28746"]).status, 0);
  assert.match(invoke().stderr, /ожидается ветка codex\/qa-28596/);
  assert.equal(run("git", ["-C", worktree, "switch", "--detach"]).status, 0);
  assert.match(invoke().stderr, /ожидается ветка codex\/qa-28596/);
});

test("отклоняет невалидный source gate и несовпадающий SHA", (t) => {
  const { evidence, invoke } = fixture(t);
  evidence.context_gate_v1.channel = "legacy-index";
  assert.match(invoke().stderr, /Graphify или типизированный native-fallback/);
  evidence.context_gate_v1.channel = "graphify";
  assert.match(invoke().stderr, /Graphify/);
  evidence.context_gate_v1.indexed_sha = "0".repeat(40);
  assert.match(invoke().stderr, /target\/indexed SHA/);
  evidence.context_gate_v1.indexed_sha = evidence.context_gate_v1.target_sha;
  const originalSha = evidence.context_gate_v1.target_sha;
  evidence.context_gate_v1.target_sha = "0".repeat(40);
  evidence.context_gate_v1.indexed_sha = evidence.context_gate_v1.target_sha;
  assert.match(invoke().stderr, /target repository HEAD/);
  evidence.context_gate_v1.target_sha = originalSha;
  evidence.context_gate_v1.indexed_sha = originalSha;
  evidence.context_gate_v1.channel = "native-fallback";
  evidence.deployment.deployed_sha = "0".repeat(40);
  assert.match(invoke().stderr, /source\/deployed SHA/);
});

test("fallback после неудачного обновления графа требует подтверждённые source reads", (t) => {
  const { evidence, invoke } = fixture(t);
  evidence.context_gate_v1.fallback_reason = "refresh-failed";
  assert.equal(invoke().status, 0);
  evidence.context_gate_v1.revision_reads = [];
  assert.match(invoke().stderr, /revision_reads/);
});

test("для редактора требует успешный build receipt, для дашборда отдельное сообщение не нужно", (t) => {
  const { evidence, invoke } = fixture(t);
  assert.equal(invoke().status, 0);
  evidence.deployment = { ...evidence.deployment, component: "editor", mode: "editor-build" };
  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor"] };
  evidence.deployment.backend_sha = evidence.deployment.deployed_sha;
  evidence.deployment.runtime_identity = {frontend: evidence.deployment.deployed_sha, backend: evidence.deployment.backend_sha, evidence_ref: "runtime:editor"};
  assert.match(invoke().stderr, /успешный build receipt/);
  evidence.deployment.status = "success";
  evidence.deployment.receipt = "build:01a0e721-6161-7e96-915b-32749732bd23";
  assert.equal(invoke().status, 0);
});


test("матрица браузеров сохраняет gate владения, SHA и окружения", posixOnly, async (t) => {
  const f = fixture(t);
  const { worktree, invoke } = f;
  await contextFixture(t, f);
  const python = join(worktree, ".venv/bin/python");
  mkdirSync(join(worktree, ".venv/bin"), { recursive: true });
  writeFileSync(python, '#!/bin/sh\nprintf "%s\\n" "$@" "$SLIDER_MATRIX_APPROVED" "$SLIDER_MATRIX_EVIDENCE_SHA256" "$BASE_URL" "$UI_BASE_URL"\n');
  chmodSync(python, 0o755);
  const plan = join(worktree, "matrix.json");
  writeFileSync(plan, matrixPlan());
  const result = invoke(["--browser-plan", plan]);
  assert.equal(result.status, 2, result.stderr);
  assert.match(result.stdout, /scripts.run_browser_matrix/);
  assert.match(result.stdout, /\n1\n[a-f0-9]{64}\n/);
  assert.match(result.stdout, /https:\/\/staging.example.internal\nhttps:\/\/staging.example.internal/);
});

test("матрица браузеров отклоняет смешанные аргументы и evidence без source gate", (t) => {
  const { worktree, evidence, invoke } = fixture(t);
  const plan = join(worktree, "matrix.json");
  writeFileSync(plan, matrixPlan());
  assert.match(invoke(["--browser-plan", plan, "--", ".venv/bin/python", "-m", "pytest"]).stderr, /нельзя совмещать/);
  evidence.context_gate_v1.revision_reads = [];
  assert.match(invoke(["--browser-plan", plan]).stderr, /hash-bound receipt/);
});

test("локальная матрица браузеров сохраняет loopback вместо olddev", posixOnly, async (t) => {
  const f = fixture(t);
  const { worktree, evidence, invoke } = f;
  await contextFixture(t, f);
  const python = join(worktree, ".venv/bin/python");
  mkdirSync(join(worktree, ".venv/bin"), { recursive: true });
  writeFileSync(python, '#!/bin/sh\nprintf "%s\\n" "$BASE_URL" "$UI_BASE_URL"\n');
  chmodSync(python, 0o755);
  const plan = join(worktree, "matrix.json"); writeFileSync(plan, matrixPlan());
  evidence.mode = "testing";
  evidence.source_model = { repos: ["slider-web-editor", "flask-slider-webeditor"] };
  evidence.deployment = {...evidence.deployment, component: "editor", mode: "native-local",
    status: "success", receipt: "local:test", evidence_ref: "run:local", target: "local", backend_sha: evidence.deployment.source_sha,
    runtime_identity: {frontend: evidence.deployment.source_sha, backend: evidence.deployment.source_sha, base_url: "http://127.0.0.1:3010", evidence_ref: "runtime:local"}};
  const result = invoke(["--browser-plan", plan]);
  assert.equal(result.status, 2, result.stderr);
  assert.match(result.stdout, /http:\/\/127.0.0.1:3010\nhttp:\/\/127.0.0.1:3010/);
  assert.doesNotMatch(result.stdout, /olddev/);
});

test("controlMainRoot разрешает основной checkout из linked worktree", (t) => {
  const root = mkdtempSync(join(tmpdir(), "slider-qa-mainroot-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const repo = join(root, "clone");
  mkdirSync(repo);
  for (const args of [
    ["init", "-b", "main"],
    ["config", "user.name", "QA Test"],
    ["config", "user.email", "qa@example.invalid"],
  ]) assert.equal(run("git", args, { cwd: repo }).status, 0);
  writeFileSync(join(repo, "README.md"), "fixture\n");
  assert.equal(run("git", ["add", "README.md"], { cwd: repo }).status, 0);
  assert.equal(run("git", ["commit", "-m", "fixture"], { cwd: repo }).status, 0);
  const worktree = join(root, "wt");
  assert.equal(run("git", ["worktree", "add", "-b", "writers/test", worktree], { cwd: repo }).status, 0);
  assert.equal(realpathSync(controlMainRoot(worktree)), realpathSync(repo));
  assert.equal(realpathSync(controlMainRoot(repo)), realpathSync(repo));
});
