#!/usr/bin/env node

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const MAIN_CODEMAP_PATHS = [
  "docs/codemap/codemap.html",
  "docs/codemap/codemap.json",
  "docs/codemap/codemap.lock",
];
const GENERATED_PREFIXES = ["docs/codemap/", "docs/agent-flow-codemap/"];

export function parseArgs(argv) {
  const allowed = new Set(["--check", "--fast", "--staged"]);
  const unknown = argv.filter((argument) => !allowed.has(argument));
  if (unknown.length > 0) {
    throw new Error(`неизвестные аргументы: ${unknown.join(", ")}`);
  }
  const options = {
    check: argv.includes("--check"),
    fast: argv.includes("--fast"),
    staged: argv.includes("--staged"),
  };
  if (options.staged && !options.check) {
    throw new Error("--staged разрешён только вместе с --check");
  }
  return options;
}

function run(command, args, { cwd = ROOT, capture = false } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    encoding: "utf8",
    shell: false,
    stdio: capture ? "pipe" : "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    const detail = capture ? (result.stderr || result.stdout || "").trim() : "";
    throw new Error(`${command} ${args.join(" ")} завершился с кодом ${result.status}${detail ? `: ${detail}` : ""}`);
  }
  return capture ? result.stdout : "";
}

function gitLines(args, root = ROOT) {
  return run("git", args, { cwd: root, capture: true })
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

export function validateStagedState({ stagedPaths, unstagedPaths }) {
  const relevantUnstaged = unstagedPaths.filter(
    (relative) => !GENERATED_PREFIXES.some((prefix) => relative.startsWith(prefix)),
  );
  if (relevantUnstaged.length > 0) {
    throw new Error(
      `STAGED GATE: есть незастейдженные tracked-изменения: ${relevantUnstaged.join(", ")}. ` +
        `Pathspec-коммит (git commit -- <пути>) несовместим с гейтом: во временном индексе ` +
        `pathspec остальные staged-файлы выглядят незастейдженными. Разбивку на коммиты и ` +
        `изоляцию независимого dirty-state выполняйте через ` +
        `node scripts/deliver-control-plane-change.mjs --paths-file <JSON> --message <commit>. ` +
        `Не убирайте файлы параллельной сессии через stash.`,
    );
  }

  const authoredStaged = stagedPaths.filter(
    (relative) => !GENERATED_PREFIXES.some((prefix) => relative.startsWith(prefix)),
  );
  if (authoredStaged.length === 0) return;

  const missingMainMap = MAIN_CODEMAP_PATHS.filter(
    (relative) => !stagedPaths.includes(relative),
  );
  if (missingMainMap.length > 0) {
    throw new Error(
      `STAGED GATE: вместе с tracked-изменениями должен быть staged полный комплект основной codemap: ${missingMainMap.join(", ")}`,
    );
  }
}
function checkStagedState(root = ROOT) {
  const unstagedPaths = gitLines(["diff", "--name-only"], root);
  const stagedPaths = gitLines(["diff", "--cached", "--name-only"], root);
  validateStagedState({ stagedPaths, unstagedPaths });
}

export function generateAll(runCommand = run) {
  // Сначала Markdown-входы, затем карты, включающие их содержание/fingerprints.
  runCommand(process.execPath, ["scripts/sync-codex-skill-discovery.js", "--write"]);
  runCommand(process.execPath, ["scripts/generate-qa-launch-guide.mjs"]);
  runCommand(process.execPath, ["scripts/generate-agent-flow-codemap.mjs"]);
  runCommand(process.execPath, ["scripts/generate-agent-docgraph.mjs"]);
  runCommand(process.execPath, ["scripts/update-codexcli-codemap.mjs"]);
}

function checkMaps() {
  run(process.execPath, ["scripts/check-agent-flow-codemap.mjs"]);
  run(process.execPath, ["scripts/generate-agent-docgraph.mjs", "--check"]);
  run(process.execPath, ["scripts/generate-qa-launch-guide.mjs", "--check"]);
  run(process.execPath, ["scripts/check-codemap.js"]);
}

function runAgentLayerGate() {
  // На Windows spawnSync не исполняет shebang-скрипты (.sh) — запускаем через bash.
  if (process.platform === "win32") {
    run("bash", ["scripts/check-agent-layer.sh"]);
  } else {
    run("./scripts/check-agent-layer.sh", []);
  }
}

function checkFast() {
  checkMaps();
  run(process.execPath, ["scripts/check-codex-skills.js"]);
  run(process.execPath, ["scripts/check-agent-prompt-regression.js"]);
  run("git", ["diff", "--check"]);
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.staged) checkStagedState();

  if (!options.check) {
    generateAll();
  }

  if (options.fast || options.staged) {
    checkFast();
  } else {
    // Полный gate уже проверяет все четыре карты/guide. Не запускаем их дважды.
    runAgentLayerGate();
  }

  const mode = options.check ? "CHECK" : "WRITE";
  console.log(`CONTROL-PLANE FINALIZATION: PASS mode=${mode}${options.fast ? " fast=true" : ""}${options.staged ? " staged=true" : ""}`);
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invokedDirectly) {
  try {
    main();
  } catch (error) {
    console.error(`CONTROL-PLANE FINALIZATION: FAIL — ${error.message}`);
    console.error("Исправление: node scripts/finalize-control-plane-change.mjs, затем повторите git add и git commit.");
    process.exitCode = 1;
  }
}
