#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REGISTRY_PATH = path.join(ROOT, "configs", "prompt-flow-registry.json");
const REQUIRED_FIELDS = [
  "id", "path", "status", "invocation", "owner_skill", "mode",
  "state_contract", "approval_contract", "preconditions", "outputs",
  "next_prompt", "client_neutral", "flow_id",
];
const CLIENT_LOCK_IN = [/Codex CLI operator/i, /текущий Codex-профиль/i, /только Codex/i];

export function clientLockInMarkers(content) {
  return CLIENT_LOCK_IN.filter((pattern) => pattern.test(content)).map((pattern) => pattern.source);
}

function trackedPrompts() {
  return execFileSync("git", ["ls-files", "agents/slider-ai-qa/prompts/*.md"], {
    cwd: ROOT,
    encoding: "utf8",
  }).trim().split("\n").filter(Boolean).sort();
}

export function validatePromptRegistry(registry = JSON.parse(fs.readFileSync(REGISTRY_PATH, "utf8"))) {
  const errors = [];
  if (registry.schema_version !== 1) errors.push("неподдерживаемая schema_version");
  if (registry.entrypoint !== "QA-LAUNCH.md") errors.push("единственная точка входа должна быть QA-LAUNCH.md");
  const statuses = new Set(registry.statuses || []);
  const entries = registry.prompts || [];
  const ids = new Set();
  const paths = new Set();
  for (const entry of entries) {
    if (entry.entrypoint !== registry.entrypoint || ["explicit", "explicit-maintenance"].includes(entry.invocation)) errors.push(`${entry.id}: обход единственной точки входа`);
    for (const field of REQUIRED_FIELDS) if (!(field in entry)) errors.push(`${entry.id || entry.path}: отсутствует ${field}`);
    if (ids.has(entry.id)) errors.push(`дублирующийся id: ${entry.id}`);
    if (paths.has(entry.path)) errors.push(`дублирующийся path: ${entry.path}`);
    ids.add(entry.id);
    paths.add(entry.path);
    if (!statuses.has(entry.status)) errors.push(`${entry.id}: неизвестный status ${entry.status}`);
    if (!fs.existsSync(path.join(ROOT, entry.path))) errors.push(`${entry.id}: файл не найден ${entry.path}`);
    if (!Array.isArray(entry.preconditions) || !Array.isArray(entry.outputs)) errors.push(`${entry.id}: preconditions/outputs должны быть массивами`);
    if (entry.status === "active" && entry.client_neutral !== true) errors.push(`${entry.id}: active prompt должен быть client-neutral`);
    if (entry.status === "active" && fs.existsSync(path.join(ROOT, entry.path))) {
      const markers = clientLockInMarkers(fs.readFileSync(path.join(ROOT, entry.path), "utf8"));
      if (markers.length) errors.push(`${entry.id}: найден client lock-in marker ${markers.join(", ")}`);
    }
    if (entry.status === "active" && !entry.flow_id) errors.push(`${entry.id}: active prompt не привязан к flow`);
    if (entry.status === "compatibility" && !entry.next_prompt) errors.push(`${entry.id}: compatibility prompt не указывает canonical prompt`);
  }
  for (const entry of entries) {
    if (entry.next_prompt && !ids.has(entry.next_prompt)) errors.push(`${entry.id}: неизвестный next_prompt ${entry.next_prompt}`);
  }
  const tracked = trackedPrompts();
  for (const prompt of tracked) if (!paths.has(prompt)) errors.push(`незарегистрированный prompt: ${prompt}`);
  for (const prompt of paths) if (!tracked.includes(prompt)) errors.push(`registry содержит untracked prompt: ${prompt}`);
  for (const entry of entries.filter((item) => item.status === "auxiliary" && item.invocation === "from-prompt")) {
    if (!entries.some((source) => source.next_prompt === entry.id)) errors.push(`${entry.id}: auxiliary prompt недостижим из registry`);
  }
  return errors;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const errors = validatePromptRegistry();
  if (errors.length) {
    console.error(`PROMPT FLOW REGISTRY BLOCKED:\n- ${errors.join("\n- ")}`);
    process.exit(1);
  }
  console.log("PROMPT FLOW REGISTRY: PASS");
}
