#!/usr/bin/env node

const fs = require("node:fs");
const path = require("node:path");
const {
  HookConfigError,
  loadHostProfile,
  loadTrackedPolicy,
  mergePolicyWithProfile,
  resolveProfilePath,
} = require("./lib/config.js");
const { getGitStatus, getStagedFiles } = require("./lib/git.js");
const { classifyPathAccess } = require("./lib/path-policy.js");
const { createReport, hasFailures, renderReport } = require("./lib/report.js");

const VALID_PHASES = new Set([
  "pre-task",
  "pre-edit",
  "pre-commit",
  "post-task",
]);
const VALID_OPERATIONS = new Set(["read", "write", "update"]);
const VALUE_FLAGS = new Set([
  "--phase",
  "--profile",
  "--zone",
  "--path",
  "--operation",
]);
const repoRoot = path.resolve(__dirname, "../..");
const policyPath = path.join(
  repoRoot,
  "configs/codex-hooks.slider-diagram.json",
);

class CliUsageError extends Error {
  constructor(message) {
    super(message);
    this.name = "CliUsageError";
  }
}

function parseArgs(argv) {
  const args = {};
  for (let index = 0; index < argv.length; index += 1) {
    const flag = argv[index];
    if (!VALUE_FLAGS.has(flag)) {
      throw new CliUsageError(`неизвестный flag: ${flag}`);
    }
    const value = argv[index + 1];
    if (!value || value.startsWith("--")) {
      throw new CliUsageError(`не задано значение ${flag}`);
    }
    args[flag.slice(2)] = value;
    index += 1;
  }

  if (!args.phase || !VALID_PHASES.has(args.phase)) {
    throw new CliUsageError(`неизвестная hook-фаза: ${args.phase || "<empty>"}`);
  }
  if (args.operation && !VALID_OPERATIONS.has(args.operation)) {
    throw new CliUsageError(`неизвестная operation: ${args.operation}`);
  }
  if (
    (args.phase === "pre-edit" || args.phase === "pre-commit") &&
    (!args.zone || !args.path)
  ) {
    throw new CliUsageError(`${args.phase} требует --zone и --path`);
  }
  return { ...args, operation: args.operation || "read" };
}

function checkRequiredContextFiles(policy, report) {
  for (const relativePath of policy.requiredContextFiles) {
    if (fs.existsSync(path.join(repoRoot, relativePath))) {
      report.pass("required-context-exists", `${relativePath} найден`);
    } else {
      report.fail("required-context-exists", `${relativePath} не найден`);
    }
  }
}

function checkPath(args, config, report) {
  const result = classifyPathAccess(
    {
      zoneId: args.zone,
      targetPath: args.path,
      operation: args.operation,
    },
    config,
  );
  const message = `${args.zone}: ${result.reason}`;
  if (result.allowed) {
    report.pass("path-access-policy", message);
  } else {
    report.fail("path-access-policy", message);
  }
}

function secretPaths(paths, zoneId, config) {
  return paths.filter((filePath) => {
    const result = classifyPathAccess(
      { zoneId, targetPath: filePath, operation: "read" },
      config,
    );
    return result.reason === "forbidden secret path";
  });
}

function checkBranch(zoneId, branch, policy, report) {
  if (zoneId === "chartsAutotests") {
    const forbidden =
      policy.canonicalBranches.chartsAutotests.forbiddenPermanentBranches;
    if (forbidden.includes(branch)) {
      report.fail(
        "permanent-branch-contract",
        `${zoneId}: постоянная ветка ${branch} запрещена`,
      );
      return;
    }
    report.pass("permanent-branch-contract", `${zoneId}: task branch ${branch}`);
    return;
  }

  const expected = policy.canonicalBranches[zoneId];
  if (typeof expected === "string" && branch !== expected) {
    report.warn(
      "workspace-branches",
      `${zoneId}: текущая ветка ${branch}, canonical ${expected}`,
    );
  } else {
    report.pass("workspace-branches", `${zoneId}: ветка ${branch}`);
  }
}

function checkWorkspaceGit(args, config, report) {
  const required = new Set(["codexCli"]);
  if (args.phase === "pre-task" && args.zone) {
    required.add(args.zone);
  }

  for (const zoneId of required) {
    if (!config.zones[zoneId]) {
      report.fail("selected-zone", `${zoneId}: mapping отсутствует`);
    }
  }

  for (const [zoneId, zone] of Object.entries(config.zones)) {
    if (!fs.existsSync(zone.root)) {
      const message = `${zoneId}: local root недоступен`;
      if (required.has(zoneId) || zone.requiredAtPreTask) {
        report.fail("workspace-exists", message);
      } else {
        report.warn("workspace-exists", message);
      }
      continue;
    }

    try {
      const status = getGitStatus(zone.root);
      checkBranch(zoneId, status.branch, config.policy, report);
      if (status.changes.length === 0) {
        report.pass("git-status", `${zoneId}: рабочее дерево чистое`);
      } else {
        report.warn(
          "git-status",
          `${zoneId}: изменённых paths ${status.changes.length}`,
        );
      }

      const forbiddenStatus = secretPaths(status.changes, zoneId, config);
      if (forbiddenStatus.length > 0) {
        report.fail(
          "forbidden-secret-files-not-in-status",
          `${zoneId}: запрещённых paths ${forbiddenStatus.length}`,
        );
      } else {
        report.pass(
          "forbidden-secret-files-not-in-status",
          `${zoneId}: запрещённых paths нет`,
        );
      }

      const forbiddenStaged = secretPaths(
        getStagedFiles(zone.root),
        zoneId,
        config,
      );
      if (forbiddenStaged.length > 0) {
        report.fail(
          "forbidden-secret-files-not-staged",
          `${zoneId}: staged запрещённых paths ${forbiddenStaged.length}`,
        );
      } else {
        report.pass(
          "forbidden-secret-files-not-staged",
          `${zoneId}: staged запрещённых paths нет`,
        );
      }
    } catch (error) {
      if (required.has(zoneId) || zone.requiredAtPreTask) {
        report.fail("git-status", `${zoneId}: ${error.message}`);
      } else {
        report.warn("git-status", `${zoneId}: ${error.message}`);
      }
    }
  }
}

function runChecks(args, config, report) {
  if (args.phase === "pre-task") {
    checkRequiredContextFiles(config.policy, report);
    checkWorkspaceGit(args, config, report);
    return;
  }
  if (args.phase === "pre-edit") {
    checkPath(args, config, report);
    return;
  }
  if (args.phase === "pre-commit") {
    checkPath(args, config, report);
    checkWorkspaceGit(args, config, report);
    return;
  }

  checkWorkspaceGit(args, config, report);
  report.pass(
    "artifact-boundary",
    "операционные отчёты ожидаются в .reports/slider-diagram/",
  );
}

function main() {
  let args;
  try {
    args = parseArgs(process.argv.slice(2));
  } catch (error) {
    process.stderr.write(`CLI_USAGE_ERROR: ${error.message}\n`);
    return 2;
  }

  const report = createReport(args.phase);
  try {
    const policy = loadTrackedPolicy(policyPath);
    const profilePath = resolveProfilePath(args.profile, repoRoot);
    const profile = loadHostProfile(profilePath);
    const config = mergePolicyWithProfile(policy, profile);
    report.pass("profile-schema", "host profile валиден");
    runChecks(args, config, report);
  } catch (error) {
    const code =
      error instanceof HookConfigError ? error.code : "HOOK_EXECUTION_FAILED";
    report.fail("profile-schema", `${code}: ${error.message}`);
  }

  process.stdout.write(renderReport(report));
  return hasFailures(report) ? 1 : 0;
}

process.exitCode = main();
