const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  createReport,
  hasFailures,
  renderReport,
} = require("../../codex-hooks/lib/report.js");

const repoRoot = path.resolve(__dirname, "../../..");
const runnerPath = path.join(repoRoot, "scripts/codex-hooks/run-codex-hook.js");

function run(command, args, options = {}) {
  const result = spawnSync(command, args, {
    encoding: "utf8",
    ...options,
  });
  assert.equal(
    result.error,
    undefined,
    result.error ? result.error.message : "process started",
  );
  return result;
}

function initRepo(repoPath, branch = "feature/x") {
  fs.mkdirSync(repoPath, { recursive: true });
  const result = run("git", ["init", "-q", "-b", branch], { cwd: repoPath });
  assert.equal(result.status, 0, result.stderr);
}

function writeProfile(root, zones) {
  const profilePath = path.join(root, "profile.json");
  fs.writeFileSync(
    profilePath,
    `${JSON.stringify({ version: 1, zones }, null, 2)}\n`,
  );
  return profilePath;
}

function spawnRunner(args) {
  return run(process.execPath, [runnerPath, ...args], { cwd: repoRoot });
}

function fixture(t, { chartsBranch = null, missingCharts = false } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "slider-diagram-hook-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));

  const codexRoot = path.join(root, "codex-cli");
  initRepo(codexRoot);
  const zones = { codexCli: { path: codexRoot } };

  if (chartsBranch || missingCharts) {
    const chartsRoot = path.join(root, "charts-autotests");
    if (!missingCharts) {
      initRepo(chartsRoot, chartsBranch);
    }
    zones.chartsAutotests = { path: chartsRoot };
  }

  return { root, codexRoot, profilePath: writeProfile(root, zones) };
}

test("report различает PASS/WARN/FAIL и редактирует чувствительные значения", () => {
  const report = createReport("pre-task");
  report.pass("context", "найден");
  report.warn("optional-zone", "недоступна");
  assert.equal(hasFailures(report), false);
  report.fail("profile", "password=token-value");
  assert.equal(hasFailures(report), true);
  assert.doesNotMatch(renderReport(report), /password|token-value/i);
});

test("pre-task допускает отсутствующую optional zone с WARN", (t) => {
  const { profilePath } = fixture(t, { missingCharts: true });
  const result = spawnRunner(["--phase", "pre-task", "--profile", profilePath]);

  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.match(result.stdout, /WARN workspace-exists/);
});

test("pre-task блокирует отсутствующую selected zone", (t) => {
  const { profilePath } = fixture(t);
  const result = spawnRunner([
    "--phase",
    "pre-task",
    "--profile",
    profilePath,
    "--zone",
    "chartsAutotests",
  ]);

  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stdout, /FAIL selected-zone/);
});

test("malformed profile завершается policy failure", (t) => {
  const { root } = fixture(t);
  const profilePath = path.join(root, "malformed.json");
  fs.writeFileSync(profilePath, '{"version":1,"zones":[]}');
  const result = spawnRunner(["--phase", "pre-task", "--profile", profilePath]);

  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stdout, /FAIL profile-schema/);
});

test("unknown phase завершается usage error", () => {
  const result = spawnRunner(["--phase", "unknown"]);

  assert.equal(result.status, 2, result.stdout + result.stderr);
  assert.match(result.stderr, /CLI_USAGE_ERROR/);
});

test("pre-edit блокирует unmapped zone", (t) => {
  const { profilePath } = fixture(t);
  const result = spawnRunner([
    "--phase",
    "pre-edit",
    "--profile",
    profilePath,
    "--zone",
    "unknown",
    "--path",
    "x.txt",
    "--operation",
    "write",
  ]);

  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stdout, /FAIL path-access-policy/);
});

test("pre-commit блокирует staged forbidden secret", (t) => {
  const { codexRoot, profilePath } = fixture(t);
  fs.writeFileSync(path.join(codexRoot, ".env"), "DO_NOT_READ=value\n");
  const add = run("git", ["add", "-f", ".env"], { cwd: codexRoot });
  assert.equal(add.status, 0, add.stderr);

  const result = spawnRunner([
    "--phase",
    "pre-commit",
    "--profile",
    profilePath,
    "--zone",
    "codexCli",
    "--path",
    "README.md",
    "--operation",
    "write",
  ]);

  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stdout, /FAIL forbidden-secret-files-not-staged/);
  assert.doesNotMatch(result.stdout, /DO_NOT_READ|value/);
});

test("task branch chartsAutotests не блокируется", (t) => {
  const { profilePath } = fixture(t, { chartsBranch: "feature/x" });
  const result = spawnRunner([
    "--phase",
    "pre-task",
    "--profile",
    profilePath,
    "--zone",
    "chartsAutotests",
  ]);

  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.doesNotMatch(result.stdout, /FAIL permanent-branch-contract/);
});

test("permanent main-charts branch блокируется", (t) => {
  const { profilePath } = fixture(t, { chartsBranch: "main-charts" });
  const result = spawnRunner([
    "--phase",
    "pre-task",
    "--profile",
    profilePath,
    "--zone",
    "chartsAutotests",
  ]);

  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stdout, /FAIL permanent-branch-contract/);
});
