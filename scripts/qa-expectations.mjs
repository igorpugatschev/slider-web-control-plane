#!/usr/bin/env node
// Реестр ожиданий QA-задачи: структурная проверка и mental-test pre-check.
// Контракт схемы: configs/schemas/qa-expectations.schema.json.
// Внешних зависимостей нет: проверки те же, что в схеме, выполняются вручную.

import fs from "node:fs";
import {pathToFileURL} from "node:url";

const PRIORITIES = new Set(["P0", "P1", "P2", "P3"]);
const EVIDENCE_KINDS = new Set(["runtime", "test", "source", "manual"]);
const REQUIRED_EVIDENCE_FIELDS = new Set(["status", "artifact_ref", "basis_id", "summary", "author"]);
const EXPECTATION_STATUSES = new Set(["pending", "satisfied", "waived"]);
const ID_PATTERN = /^EXP-[A-Z0-9][A-Z0-9-]*$/;
const BASIS_PATTERN = /^[a-f0-9]{64}$/;

const nonEmpty = value => typeof value === "string" && value.trim().length > 0;

function validateWaiver(waiver, path, errors) {
  if (waiver === null || waiver === undefined) return;
  if (typeof waiver !== "object" || Array.isArray(waiver)) {
    errors.push(`${path}: waiver должен быть объектом или null`);
    return;
  }
  for (const key of ["owner", "reason", "trigger"]) {
    if (!nonEmpty(waiver[key])) errors.push(`${path}.waiver.${key}: непустая строка обязательна`);
  }
}

export function validateExpectations(doc) {
  const errors = [];
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) return ["корень: ожидается объект"];

  if (doc.schema_version !== 1) errors.push("schema_version: ожидается 1");
  if (!nonEmpty(doc.task_id)) errors.push("task_id: непустая строка обязательна");
  if (typeof doc.basis_id !== "string" || !BASIS_PATTERN.test(doc.basis_id)) {
    errors.push("basis_id: ожидается 64 hex-символа текущего основания");
  }
  if (!Array.isArray(doc.expectations) || doc.expectations.length === 0) {
    errors.push("expectations: непустой массив обязателен");
    return errors;
  }

  const seen = new Set();
  doc.expectations.forEach((item, index) => {
    const path = `expectations[${index}]`;
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      errors.push(`${path}: ожидается объект`);
      return;
    }
    if (typeof item.id !== "string" || !ID_PATTERN.test(item.id)) {
      errors.push(`${path}.id: ожидается формат EXP-<ID>`);
    } else if (seen.has(item.id)) {
      errors.push(`${path}.id: дубликат ${item.id}`);
    } else {
      seen.add(item.id);
    }
    if (!nonEmpty(item.requirement_id)) errors.push(`${path}.requirement_id: непустая строка обязательна`);
    if (!PRIORITIES.has(item.priority)) errors.push(`${path}.priority: ожидается P0|P1|P2|P3`);
    if (!nonEmpty(item.statement)) errors.push(`${path}.statement: непустая строка обязательна`);

    if (!Array.isArray(item.scenario_ids) || item.scenario_ids.length === 0) {
      errors.push(`${path}.scenario_ids: нужен хотя бы один сценарий для mental-test`);
    } else {
      if (new Set(item.scenario_ids).size !== item.scenario_ids.length) {
        errors.push(`${path}.scenario_ids: дубликаты`);
      }
      item.scenario_ids.forEach((id, scenarioIndex) => {
        if (!nonEmpty(id)) errors.push(`${path}.scenario_ids[${scenarioIndex}]: непустая строка обязательна`);
      });
    }

    const evidence = item.evidence;
    if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) {
      errors.push(`${path}.evidence: объект обязателен`);
    } else {
      if (!EVIDENCE_KINDS.has(evidence.kind)) errors.push(`${path}.evidence.kind: runtime|test|source|manual`);
      if (!Number.isInteger(evidence.min_records) || evidence.min_records < 1) {
        errors.push(`${path}.evidence.min_records: целое >= 1`);
      }
      if (evidence.relation !== "latest_seq") errors.push(`${path}.evidence.relation: поддерживается latest_seq`);
      if (!Array.isArray(evidence.required_fields) || evidence.required_fields.length === 0) {
        errors.push(`${path}.evidence.required_fields: непустой массив обязателен`);
      } else {
        const fields = new Set(evidence.required_fields);
        if (fields.size !== evidence.required_fields.length) errors.push(`${path}.evidence.required_fields: дубликаты`);
        for (const field of evidence.required_fields) {
          if (!REQUIRED_EVIDENCE_FIELDS.has(field)) errors.push(`${path}.evidence.required_fields: неизвестное поле ${field}`);
        }
        for (const required of ["status", "basis_id", "artifact_ref"]) {
          if (!fields.has(required)) errors.push(`${path}.evidence.required_fields: обязательное поле ${required} отсутствует`);
        }
      }
    }

    if (!EXPECTATION_STATUSES.has(item.status)) errors.push(`${path}.status: pending|satisfied|waived`);
    validateWaiver(item.waiver, path, errors);

    const hasWaiver = item.waiver !== null && item.waiver !== undefined;
    if (item.status === "waived" && !hasWaiver) errors.push(`${path}: status waived требует waiver`);
    if (evidence?.kind === "manual" && !hasWaiver) errors.push(`${path}: manual evidence требует waiver`);
    if ((item.priority === "P2" || item.priority === "P3") && !hasWaiver) {
      errors.push(`${path}: P2/P3 требует waiver (пропорциональная гранулярность)`);
    }
  });
  return errors;
}

// Mental test: ожидание достижимо, только если его сценарии и требование
// существуют в task-state текущего basis.
export function precheckExpectations(doc, taskState = null) {
  const errors = validateExpectations(doc);
  if (!taskState) return errors;

  if (doc.task_id !== String(taskState.task?.task_id)) errors.push("task_id: чужая задача");
  if (!taskState.task?.basis_id || doc.basis_id !== taskState.task.basis_id) {
    errors.push("basis_id: реестр ожиданий не совпадает с основанием task-state");
  }
  const requirementIds = new Set((taskState.requirements ?? []).map(item => item.id));
  const scenarios = new Map((taskState.scenarios ?? []).map(item => [item.id, item]));
  for (const item of doc.expectations ?? []) {
    if (!requirementIds.has(item.requirement_id)) {
      errors.push(`${item.id}: requirement_id ${item.requirement_id} отсутствует в task-state`);
    }
    for (const scenarioId of item.scenario_ids ?? []) {
      if (!scenarios.has(scenarioId)) {
        errors.push(`${item.id}: scenario_id ${scenarioId} отсутствует в task-state`);
      } else if (!scenarios.get(scenarioId).requirement_ids?.includes(item.requirement_id)) {
        errors.push(`${item.id}: ${scenarioId} не связан с требованием`);
      }
    }
  }
  return errors;
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function option(argv, name) {
  const index = argv.indexOf(name);
  return index === -1 ? null : argv[index + 1] ?? null;
}

function printList(doc, filters) {
  for (const item of doc.expectations) {
    if (filters.requirement && item.requirement_id !== filters.requirement) continue;
    if (filters.status && item.status !== filters.status) continue;
    console.log(`${item.id}\t${item.requirement_id}\t${item.priority}\t${item.status}\t${item.statement}`);
  }
}

function main(argv) {
  const [command, file] = argv;
  if (!command || !["validate", "precheck", "list"].includes(command) || !file) {
    console.error("usage: qa-expectations.mjs validate|precheck|list <expectations.json> [--task-state state.json] [--requirement ID] [--status STATUS]");
    process.exit(2);
  }
  let doc;
  try {
    doc = readJson(file);
  } catch (error) {
    console.error(`QA EXPECTATIONS INVALID: ${error.message}`);
    process.exit(1);
  }

  if (command === "list") {
    printList(doc, {requirement: option(argv, "--requirement"), status: option(argv, "--status")});
    return;
  }

  let errors;
  if (command === "validate") {
    errors = validateExpectations(doc);
  } else {
    const statePath = option(argv, "--task-state");
    errors = precheckExpectations(doc, statePath ? readJson(statePath) : null);
  }
  if (errors.length) {
    console.error(`QA EXPECTATIONS INVALID: ${errors.length} ошибок`);
    for (const error of errors) console.error(`- ${error}`);
    process.exit(1);
  }
  console.log(`QA EXPECTATIONS PASS: ${doc.expectations.length} expectations, command=${command}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2));
}
