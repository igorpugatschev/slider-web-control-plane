#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { validateTaskState } from "./validate-slider-qa-task-state.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const terminalRequirements = new Set(["PASS", "KNOWN_XFAIL", "NEW_DEFECT", "ORACLE_BLOCKED", "NOT_AUTOMATABLE", "EXCLUDED"]);
const terminalScenarios = new Set(["PASS", "FAIL", "BLOCKED", "EXCLUDED"]);

export function gateStatus(state) {
  validateTaskState(state);
  const actionable = state.requirements.filter((item) => item.actionable);
  const requirementsDone = actionable.filter((item) => terminalRequirements.has(item.status)).length;
  const scenarios = (state.scenarios ?? []).filter(item => item.check_role !== "diagnostic");
  const diagnostics = (state.scenarios ?? []).filter(item => item.check_role === "diagnostic");
  const scenariosDone = scenarios.filter((item) => terminalScenarios.has(item.status)).length;
  const context = state.context_review?.status === "READY_FOR_TESTING_AFTER_DEPLOY" ? "PASS" : state.context_review?.status ?? "N/A";
  const deployment = state.preparation?.status === "CURRENT" ? "PASS" : state.mode === "context-review" ? "NOT STARTED" : state.preparation?.status ?? "PENDING";
  const automation = state.runs.targeted.length > 0 ? "EXECUTED" : "NOT STARTED";
  const knowledge = state.knowledge_review?.status ?? "N/A";
  const cleanup = state.cleanup?.status ?? (state.delivery?.clean === true ? "CLEAN" : "PENDING");
  return [
    ["Context", context, ""],
    ["Requirements", `${requirementsDone}/${actionable.length}`, requirementsDone === actionable.length ? "" : "denominator не закрыт"],
    ["Deployment", deployment, ""],
    ["Product scenarios", scenarios.length ? `${scenariosDone}/${scenarios.length}` : "N/A", scenarios.length && scenariosDone !== scenarios.length ? "есть незавершённые сценарии" : ""],
    ...(diagnostics.length ? [["Diagnostics", `${diagnostics.filter(item => terminalScenarios.has(item.status)).length}/${diagnostics.length}`, "вне приёмочного результата"]] : []),
    ["Automation", automation, ""],
    ["Knowledge review", knowledge, knowledge === "NOT_REVIEWED" ? "отдельный review; не блокирует verdict" : ""],
    ["Verdict", state.verdict?.status ?? (state.mode === "stage-regression" ? "NOT REASSESSED" : "PENDING"), ""],
    ...(state.stage_regression ? [["Stage regression", state.stage_regression.status, `${state.stage_regression.scope.length} регрессионных проверок`]] : []),
    ["Acceptance", state.acceptance?.status ?? "PENDING", ""],
    ["Delivery", state.delivery?.status ?? "PENDING", ""],
    ["Cleanup", cleanup, ""],
  ];
}

export function renderGateStatus(state) {
  const rows = gateStatus(state);
  const lines = [`QA STATUS — task ${state.task.task_id}`, ""];
  for (const [gate, status, reason] of rows) {
    lines.push(`${gate.padEnd(18)} ${status}${reason ? ` — ${reason}` : ""}`);
  }
  return `${lines.join("\n")}\n`;
}

export function resumeSummary(previous, current) {
  validateTaskState(previous);
  validateTaskState(current);
  if (previous.task.task_id !== current.task.task_id) throw new Error("Состояния относятся к разным задачам");
  const previousSha = previous.task.product_source_sha;
  const currentSha = current.task.product_source_sha;
  const runtimeRef = current.preparation?.evidence_ref;
  const reusable = Boolean(currentSha && runtimeRef && current.task.basis_id
    && previous.mode === current.mode && previousSha === currentSha
    && previous.task.basis_id === current.task.basis_id
    && previous.preparation?.status === "CURRENT" && current.preparation?.status === "CURRENT"
    && previous.preparation.evidence_ref === runtimeRef
    && previous.runtime_entry?.context_basis_id === current.runtime_entry?.context_basis_id
    && previous.deploy_receipt?.reference === current.deploy_receipt?.reference);
  const proven = new Map((previous.scenarios ?? [])
    .filter(s => s.status === "PASS" && s.execution?.basis_id === current.task.basis_id && s.execution.evidence_ref)
    .map(s => [s.id, s]));
  const completed = [], pending = [];
  for (const scenario of current.scenarios ?? []) {
    const old = reusable && proven.get(scenario.id);
    if (old && old.check_role === scenario.check_role
        && old.expected_result === scenario.expected_result && old.oracle_source_ref === scenario.oracle_source_ref
        && old.automation?.nodeid === scenario.automation?.nodeid
        && old.oracle_review?.current_sha256 === scenario.oracle_review?.current_sha256) {
      completed.push({id: scenario.id, evidence_ref: old.execution.evidence_ref});
    } else {
      pending.push({id: scenario.id, required: scenario.required, status: scenario.status});
    }
  }
  const status = reusable ? "RESUME_CURRENT" : "DELTA_REVIEW_REQUIRED";
  const next_action = !reusable ? "Проверить отличия источников, плана и среды; привязать актуальные доказательства"
    : pending.some(s => s.required) ? "Продолжить оставшиеся обязательные сценарии согласно разрешениям"
      : "Проверить сохранённые доказательства и границу текущего этапа";
  return {task_id: current.task.task_id, mode: current.mode, phase: current.phase,
    previous_sha: previousSha ?? null, current_sha: currentSha ?? null, status, completed, pending, next_action};
}

function readState(input) {
  const absolute = path.resolve(input);
  if (!absolute.startsWith(path.join(ROOT, ".reports") + path.sep)) {
    throw new Error("state разрешён только внутри .reports/");
  }
  return JSON.parse(fs.readFileSync(absolute, "utf8"));
}

function main() {
  const [input, flag, previous, extra] = process.argv.slice(2);
  if (!input || extra || (flag && (flag !== "--resume-from" || !previous))) {
    throw new Error("Использование: node scripts/render-slider-qa-gate-status.mjs <.reports/...json> [--resume-from <.reports/...json>]");
  }
  const state = readState(input);
  process.stdout.write(previous ? JSON.stringify(resumeSummary(readState(previous), state), null, 2) + "\n"
    : renderGateStatus(state));
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    main();
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
