#!/usr/bin/env node
// Evidence ledger QA-задачи: append-only JSONL с seq/basis.
// Контракт записи: configs/schemas/qa-evidence-ledger.schema.json.
// Один писатель на ledger: параллельный append не координируется.

import fs from "node:fs";
import {pathToFileURL} from "node:url";

const KINDS = new Set(["runtime", "test", "source", "manual", "waiver"]);
const STATUSES = new Set(["PASS", "FAIL", "BLOCKED", "WAIVED"]);
const BASIS_PATTERN = /^[a-f0-9]{64}$/;
const ISO_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{3})?Z$/;

const nonEmpty = value => typeof value === "string" && value.trim().length > 0;

function validateWaiver(waiver, path, errors) {
  if (waiver === null || waiver === undefined) return;
  if (typeof waiver !== "object" || Array.isArray(waiver)) {
    errors.push(`${path}.waiver: объект или null`);
    return;
  }
  for (const key of ["owner", "reason", "trigger"]) {
    if (!nonEmpty(waiver[key])) errors.push(`${path}.waiver.${key}: непустая строка обязательна`);
  }
}

export function validateRecord(record, previous = null) {
  const errors = [];
  if (!record || typeof record !== "object" || Array.isArray(record)) return ["запись: ожидается объект"];

  if (record.schema_version !== 1) errors.push("schema_version: ожидается 1");
  if (!Number.isInteger(record.seq) || record.seq < 1) errors.push("seq: целое >= 1");
  if (typeof record.ts !== "string" || !ISO_PATTERN.test(record.ts) || Number.isNaN(Date.parse(record.ts))) {
    errors.push("ts: ожидается ISO-8601 UTC");
  }
  if (!nonEmpty(record.task_id)) errors.push("task_id: непустая строка обязательна");
  if (typeof record.basis_id !== "string" || !BASIS_PATTERN.test(record.basis_id)) {
    errors.push("basis_id: ожидается 64 hex-символа основания");
  }
  if (!nonEmpty(record.requirement_id)) errors.push("requirement_id: непустая строка обязательна");
  if (record.expectation_id !== undefined && record.expectation_id !== null && !nonEmpty(record.expectation_id)) {
    errors.push("expectation_id: строка или null");
  }
  if (!KINDS.has(record.kind)) errors.push("kind: runtime|test|source|manual|waiver");
  if (!STATUSES.has(record.status)) errors.push("status: PASS|FAIL|BLOCKED|WAIVED");
  if (!nonEmpty(record.summary)) errors.push("summary: непустая строка обязательна");
  if (!nonEmpty(record.author)) errors.push("author: непустая строка обязательна");
  if (record.artifact_ref !== undefined && record.artifact_ref !== null && !nonEmpty(record.artifact_ref)) {
    errors.push("artifact_ref: строка или null");
  }
  validateWaiver(record.waiver, "запись", errors);

  if (record.status === "PASS" && !nonEmpty(record.artifact_ref)) {
    errors.push("status PASS требует artifact_ref");
  }
  if (record.status === "WAIVED") {
    if (record.kind !== "waiver") errors.push("status WAIVED требует kind waiver");
    if (!record.waiver || typeof record.waiver !== "object") errors.push("status WAIVED требует waiver");
  }
  if (record.kind === "waiver" && record.status !== "WAIVED") {
    errors.push("kind waiver требует status WAIVED");
  }

  if (previous) {
    if (record.seq !== previous.seq + 1) {
      errors.push(`seq: ожидается ${previous.seq + 1} после ${previous.seq}, получено ${record.seq}`);
    }
    if (Date.parse(record.ts) < Date.parse(previous.ts)) {
      errors.push(`ts: время убывает относительно seq ${previous.seq}`);
    }
  }
  return errors;
}

export function parseLedger(text) {
  const records = [];
  const lines = text.split(/\r?\n/);
  lines.forEach((line, index) => {
    if (!line.trim()) return;
    try {
      records.push(JSON.parse(line));
    } catch {
      throw new Error(`строка ${index + 1}: не JSON`);
    }
  });
  return records;
}

export function verifyLedger(records, {basis = null, expectations = null} = {}) {
  const errors = [];
  records.forEach((record, index) => {
    const structural = validateRecord(record, index === 0 ? null : records[index - 1]);
    if (index === 0 && record.seq !== 1) structural.push(`seq: журнал должен начинаться с 1, получено ${record.seq}`);
    errors.push(...structural.map(error => `seq ${record.seq}: ${error}`));
  });
  if (basis && !BASIS_PATTERN.test(basis)) errors.push("basis: ожидается 64 hex-символа");
  if (expectations) errors.push(...expectationClosure(records, expectations, basis));
  return errors;
}

// Expectation закрыт, только если последняя запись нужного kind на текущем
// basis имеет PASS, содержит обязательные поля и число PASS >= min_records.
export function expectationClosure(records, expectations, basis = null) {
  const problems = [];
  basis ??= expectations.basis_id;
  if (!expectations.task_id || !BASIS_PATTERN.test(basis) || basis !== expectations.basis_id
      || !expectations.expectations?.length) return ["Нужны task_id, текущий basis и непустые expectations"];
  for (const expectation of expectations.expectations ?? []) {
    const matching = records.filter(record =>
      record.basis_id === basis && record.task_id === expectations.task_id
      && record.expectation_id === expectation.id && record.requirement_id === expectation.requirement_id);
    if (expectation.status === "waived") {
      if (!matching.some(record => record.kind === "waiver" && record.status === "WAIVED")) {
        problems.push(`${expectation.id}: waiver не записан в ledger`);
      }
      continue;
    }
    const relevant = matching.filter(record => record.kind === expectation.evidence.kind);
    const latest = relevant.at(-1);
    if (!latest) {
      problems.push(`${expectation.id}: нет записи kind=${expectation.evidence.kind}`);
      continue;
    }
    if (latest.status !== "PASS") {
      problems.push(`${expectation.id}: последняя запись ${latest.status} (seq ${latest.seq})`);
      continue;
    }
    for (const field of expectation.evidence.required_fields) {
      if (!latest[field]) problems.push(`${expectation.id}: в последней записи нет ${field}`);
    }
    const passed = relevant.filter(record => record.status === "PASS").length;
    if (passed < expectation.evidence.min_records) {
      problems.push(`${expectation.id}: PASS ${passed} < min_records ${expectation.evidence.min_records}`);
    }
  }
  return problems;
}

export function latestRecords(records, requirement = null) {
  const latest = new Map();
  for (const record of records) {
    if (requirement && record.requirement_id !== requirement) continue;
    latest.set(record.expectation_id ?? record.requirement_id, record);
  }
  return [...latest.values()];
}

function readRecords(file) {
  if (!fs.existsSync(file)) return [];
  return parseLedger(fs.readFileSync(file, "utf8"));
}

export function appendRecord(file, record) {
  const records = readRecords(file);
  const errors = verifyLedger(records);
  if (errors.length) throw new Error(`существующий ledger невалиден: ${errors[0]}`);
  if (record.seq !== undefined || record.ts !== undefined) {
    throw new Error("запись не должна содержать seq/ts: их назначает ledger");
  }
  const previous = records.at(-1) ?? null;
  const ts = new Date().toISOString();
  const candidate = {...record, seq: previous ? previous.seq + 1 : 1, ts};
  const recordErrors = validateRecord(candidate, previous);
  if (recordErrors.length) throw new Error(recordErrors.join("; "));
  fs.appendFileSync(file, `${JSON.stringify(candidate)}\n`);
  return candidate;
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function option(argv, name) {
  const index = argv.indexOf(name);
  return index === -1 ? null : argv[index + 1] ?? null;
}

function main(argv) {
  const [command, file, extra] = argv;
  if (!command || !["append", "verify", "query", "latest"].includes(command) || !file) {
    console.error("usage: qa-evidence-ledger.mjs append <ledger.jsonl> <record.json> | verify <ledger.jsonl> [--expectations FILE] [--basis HEX] | query <ledger.jsonl> [--requirement ID] [--status STATUS] | latest <ledger.jsonl> [--requirement ID]");
    process.exit(2);
  }
  try {
    if (command === "append") {
      if (!extra) throw new Error("append требует файл записи JSON");
      const record = appendRecord(file, readJson(extra));
      console.log(`QA EVIDENCE LEDGER APPENDED: seq=${record.seq} ${record.requirement_id} ${record.kind} ${record.status}`);
      return;
    }
    const records = readRecords(file);
    if (command === "verify") {
      const expectationsPath = option(argv, "--expectations");
      const errors = verifyLedger(records, {
        basis: option(argv, "--basis"),
        expectations: expectationsPath ? readJson(expectationsPath) : null,
      });
      if (errors.length) {
        console.error(`QA EVIDENCE LEDGER INVALID: ${errors.length} ошибок`);
        for (const error of errors) console.error(`- ${error}`);
        process.exit(1);
      }
      console.log(`QA EVIDENCE LEDGER PASS: records=${records.length}`);
      return;
    }
    if (command === "query") {
      const requirement = option(argv, "--requirement");
      const status = option(argv, "--status");
      for (const record of records) {
        if (requirement && record.requirement_id !== requirement) continue;
        if (status && record.status !== status) continue;
        console.log(JSON.stringify(record));
      }
      return;
    }
    for (const record of latestRecords(records, option(argv, "--requirement"))) {
      console.log(`${record.seq}\t${record.requirement_id}\t${record.expectation_id ?? "-"}\t${record.kind}\t${record.status}\t${record.summary}`);
    }
  } catch (error) {
    console.error(`QA EVIDENCE LEDGER INVALID: ${error.message}`);
    process.exit(1);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2));
}
