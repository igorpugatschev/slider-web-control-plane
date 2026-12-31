import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {spawnSync} from "node:child_process";
import test from "node:test";
import * as validator from "../validate-slider-qa-task-state.mjs";

const script = path.resolve("scripts/validate-slider-qa-task-state.mjs");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "qa-active-records-"));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  const reports = path.join(root, ".reports");
  const bundle = path.join(reports, "active");
  fs.mkdirSync(bundle, {recursive: true});
  const controller = {
    phase: "RESUMED", execution: {status: "ACTIVE"},
    requirement_ids: ["REQ-1", "REQ-2"], completed_requirement_ids: ["REQ-1"],
    current_requirement_counts: {complete: 1, remaining: 1},
    verdict: {status: "UNCHANGED"}, acceptance: {status: "PENDING"},
  };
  const executor = {
    phase: "REVIEW_READY", execution: {status: "ACTIVE"},
    completed_requirement_ids: ["REQ-1"], controller_review_accepted_requirement_ids: ["REQ-1"],
    requirements_table: [
      {requirement_id: "REQ-1", implementation_state: "complete"},
      {requirement_id: "REQ-2", implementation_state: "partial"},
    ],
    blockers: [{kind: "RUNTIME", receipt_ref: "runtime.json"}],
  };
  const health = {status: "PASS", source_sha: "a".repeat(40)};
  const manifest = {controller: "controller.json", executor: "executor.json"};
  const manifestPath = path.join(bundle, "active-records.json");
  function save() {
    for (const [name, data] of Object.entries({"controller.json": controller, "executor.json": executor,
      "tool.json": health, "runtime.json": {result: "SETUP_ERROR", http_status: 502}, "active-records.json": manifest})) {
      fs.writeFileSync(path.join(bundle, name), JSON.stringify(data));
    }
  }
  function validate() {
    save();
    return validator.validateActiveRecords(manifestPath, {reportsRoot: reports});
  }
  save();
  return {root, reports, bundle, controller, executor, health, manifest, manifestPath, save, validate};
}

test("частичная продолжающаяся работа согласована; runtime finding не означает глобальную паузу", t => {
  const f = fixture(t);
  const before = JSON.stringify([f.controller, f.executor]);
  assert.deepEqual(f.validate(), {execution_status: "ACTIVE", requirements: 2, complete: 1, remaining: 1, blockers: 1});
  assert.equal(JSON.stringify([f.controller, f.executor]), before);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(f.bundle, "controller.json"))), f.controller);
});

for (const [label, mutate, expected] of [
  ["старый tool blocker после PASS", f => {f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "tool.json"}];}, /TOOL_HEALTH.*PASS/],
  ["строковый legacy blocker", f => {f.executor.blockers = ["runtime ждёт PASS harness"];}, /blocker.*kind.*receipt_ref/],
  ["чужой accepted ID при том же количестве", f => {f.executor.completed_requirement_ids = ["REQ-2"];}, /completed_requirement_ids.*расходится/],
  ["bounded PASS ошибочно complete", f => {f.executor.requirements_table[1].implementation_state = "complete";}, /implementation_state.*complete/],
  ["старый controller-review список", f => {f.executor.controller_review_accepted_requirement_ids.push("REQ-2");}, /controller_review_accepted/],
  ["дубли canonical inventory", f => {f.controller.requirement_ids.push("REQ-1");}, /requirement_ids.*дубли/],
  ["пустой canonical ID", f => {f.controller.requirement_ids[0] = " ";}, /requirement_ids.*пустой/],
  ["дубли completed IDs", f => {f.executor.completed_requirement_ids.push("REQ-1");}, /completed_requirement_ids.*дубли/],
  ["canonical completed ID вне inventory", f => {f.controller.completed_requirement_ids = ["OTHER"];}, /completed_requirement_ids.*вне inventory/],
  ["подмена inventory при том же количестве", f => {f.executor.requirements_table[1].requirement_id = "REQ-OTHER";}, /requirements_table.*inventory/],
  ["неверный complete count", f => {f.controller.current_requirement_counts.complete = 2;}, /counts/],
  ["неверный remaining count", f => {f.controller.current_requirement_counts.remaining = 0;}, /counts/],
  ["неизвестный execution status", f => {f.executor.execution.status = "WAITING_FOREVER";}, /execution.status/],
  ["устаревшая пауза исполнителя", f => {f.executor.execution = {status: "PAUSED", reason: "старый деплой"};}, /execution.status.*расходится/],
  ["пауза без причины", f => {f.controller.execution.status = f.executor.execution.status = "PAUSED";}, /reason/],
  ["пустой receipt", f => {f.executor.blockers[0].receipt_ref = " ";}, /receipt_ref/],
  ["receipt не существует", f => {f.executor.blockers[0].receipt_ref = "missing.json";}, /receipt/],
  ["абсолютный receipt path", f => {f.executor.blockers[0].receipt_ref = path.join(f.bundle, "tool.json");}, /относительный/],
  ["неизвестный kind", f => {f.executor.blockers[0].kind = "SOMETHING";}, /kind/],
  ["tool receipt без status", f => {delete f.health.status; f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "tool.json"}];}, /tool.*status/],
]) {
  test(`active records отклоняет: ${label}`, t => {
    const f = fixture(t); mutate(f);
    assert.throws(f.validate, expected);
  });
}

test("реальная tool блокировка не запрещает независимую работу", t => {
  const f = fixture(t); f.health.status = "FAIL";
  f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "tool.json"}];
  assert.equal(f.validate().execution_status, "ACTIVE");
});

test("явная согласованная пауза сохраняется даже при tool PASS", t => {
  const f = fixture(t);
  f.controller.execution = f.executor.execution = {status: "PAUSED", reason: "явная команда пользователя"};
  assert.equal(f.validate().execution_status, "PAUSED");
});

test("CLI читает manifest, не меняя verdict и приёмку", t => {
  const f = fixture(t);
  const result = spawnSync(process.execPath, [script, "--active-records", f.manifestPath], {cwd: f.root, encoding: "utf8"});
  assert.equal(result.status, 0, result.stderr);
  assert.equal(JSON.parse(result.stdout).complete, 1);
  assert.equal(JSON.parse(fs.readFileSync(path.join(f.bundle, "controller.json"))).verdict.status, "UNCHANGED");
});

test("невалидный JSON receipt возвращает typed diagnostic", t => {
  const f = fixture(t);
  f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "invalid.json"}]; f.save();
  fs.writeFileSync(path.join(f.bundle, "invalid.json"), "null");
  assert.throws(() => validator.validateActiveRecords(f.manifestPath, {reportsRoot: f.reports}), /JSON object/);
  fs.writeFileSync(path.join(f.bundle, "invalid.json"), "{");
  assert.throws(() => validator.validateActiveRecords(f.manifestPath, {reportsRoot: f.reports}), /корректный JSON/);
});

test("CLI запрещает выход receipt за .reports", t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(f.root, "outside.json"), JSON.stringify({status: "FAIL"}));
  f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "../../outside.json"}]; f.save();
  const result = spawnSync(process.execPath, [script, "--active-records", f.manifestPath], {cwd: f.root, encoding: "utf8"});
  assert.notEqual(result.status, 0); assert.match(result.stderr, /\.reports/);
});

test("CLI запрещает symlink receipt за .reports", {skip: process.platform === "win32" ? "создание symlink требует отдельных прав Windows" : false}, t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(f.root, "outside.json"), JSON.stringify({status: "FAIL"}));
  fs.symlinkSync(path.join(f.root, "outside.json"), path.join(f.bundle, "linked.json"));
  f.executor.blockers = [{kind: "TOOL_HEALTH", receipt_ref: "linked.json"}]; f.save();
  const result = spawnSync(process.execPath, [script, "--active-records", f.manifestPath], {cwd: f.root, encoding: "utf8"});
  assert.notEqual(result.status, 0); assert.match(result.stderr, /\.reports/);
});
