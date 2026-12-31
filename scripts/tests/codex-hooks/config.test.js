const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");

const {
  HookConfigError,
  loadHostProfile,
  loadTrackedPolicy,
  mergePolicyWithProfile,
  resolveProfilePath,
} = require("../../codex-hooks/lib/config.js");

const repoRoot = path.resolve(__dirname, "../../..");
const policyPath = path.join(repoRoot, "configs/codex-hooks.slider-diagram.json");
const exampleProfilePath = path.join(
  repoRoot,
  "configs/hosts/slider-diagram.windows.example.json",
);
const credentialHelperPath = path.join(
  repoRoot,
  "scripts/sync-gitlab-credential.ps1",
);

test("tracked policy не содержит физических путей и объявляет четыре зоны", () => {
  const policy = loadTrackedPolicy(policyPath);

  assert.equal(JSON.stringify(policy).includes("C:\\\\"), false);
  assert.deepEqual(Object.keys(policy.zones).sort(), [
    "chartsAutotests",
    "codexCli",
    "sliderChartsCore",
    "sliderChartsMsOffice",
  ]);
});

test("runtime profile отклоняет sentinel, а tracked example допускает явно", () => {
  assert.throws(
    () => loadHostProfile(exampleProfilePath),
    (error) =>
      error instanceof HookConfigError && error.code === "HOST_PROFILE_PLACEHOLDER",
  );

  const profile = loadHostProfile(exampleProfilePath, {
    allowPlaceholders: true,
  });
  assert.equal(profile.version, 1);
});

test("profile merge отклоняет malformed zones", () => {
  const policy = loadTrackedPolicy(policyPath);

  assert.throws(
    () => mergePolicyWithProfile(policy, { version: 1, zones: [] }),
    (error) =>
      error instanceof HookConfigError && error.code === "HOST_PROFILE_MALFORMED",
  );
});

test("profile path по умолчанию находится только в ignored host-local каталоге", () => {
  assert.equal(
    resolveProfilePath("", "C:\\Work\\slider-web-control-plane"),
    path.win32.join(
      "C:\\Work\\slider-web-control-plane",
      ".codex-hook-local",
      "slider-diagram.windows.json",
    ),
  );
});

test("credential helper передаёт secret только через stdin без вывода значения", () => {
  const script = require("node:fs").readFileSync(credentialHelperPath, "utf8");

  assert.doesNotMatch(script, /Write-(?:Host|Output).*\$token/i);
  assert.doesNotMatch(script, /password=.*Write-/i);
  assert.match(script, /credential approve/);
  assert.match(script, /\$credential\s*\|\s*&\s*\$git\.Source/);
  assert.doesNotMatch(script, /Invoke-Expression|ExecutionPolicy|Set-ItemProperty/i);
});
