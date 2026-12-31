import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {initRun, finishRun, reviewRun, ledgerStatus, executorObservation, collectExecutorMessages, taskStatus, observedRunStatus} from '../qa-execution-ledger.mjs';

function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-ledger-'));
  t.after(() => fs.rmSync(dir, {recursive: true, force: true}));
  const source = path.join(dir, 'test.txt'); fs.writeFileSync(source, 'исходник');
  const log = path.join(dir, 'log'); fs.writeFileSync(log, 'результат');
  const evidence = path.join(dir, 'review'); fs.writeFileSync(evidence, 'сверены лог и исходник');
  return {dir, log, evidence, manifest: {task_id: 'charts-python', case_id: 'row', deployment_ref: 'UNKNOWN', source_files: [source]}};
}
test('terminal code0 требует review, но не выдаёт product PASS; история сохраняется', t => {
  const f = fixture(t);
  initRun(f.dir, f.manifest, 'one');
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].status, 'RUNNING_OR_INTERRUPTED');
  assert.throws(() => reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence}));
  finishRun(f.dir, 'charts-python', 'one', {exit_code: 0, log_path: f.log});
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].status, 'REVIEW_DUE');
  reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence});
  initRun(f.dir, f.manifest, 'two');
  finishRun(f.dir, 'charts-python', 'two', {exit_code: 1, log_path: f.log});
  assert.deepEqual(ledgerStatus(f.dir, 'charts-python').map(x => x.status), ['ACCEPTED', 'REVIEW_DUE']);
  assert.throws(() => finishRun(f.dir, 'charts-python', 'one', {exit_code: 1, log_path: f.log}), /EEXIST/);
  assert.throws(() => reviewRun(f.dir, 'charts-python', 'one', {decision: 'CHANGES_REQUIRED', evidence_path: f.evidence}), /EEXIST/);
});
for (const target of ['log', 'start', 'terminal', 'review']) test(`изменённое evidence ${target} обнаруживается после review`, t => {
  const f = fixture(t); const run = initRun(f.dir, f.manifest, 'one');
  finishRun(f.dir, 'charts-python', 'one', {exit_code: 0, log_path: f.log});
  reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence});
  const file = target === 'log' ? f.log : target === 'review' ? f.evidence : path.join(run.directory, target + '.json');
  fs.appendFileSync(file, '\n');
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].status, 'EVIDENCE_CHANGED');
});
test('разные задачи и независимые run не смешиваются; чужой task не может завершить run', t => {
  const f = fixture(t); initRun(f.dir, f.manifest, 'one');
  initRun(f.dir, {...f.manifest, task_id: 'other'}, 'one');
  initRun(f.dir, f.manifest, 'two');
  assert.equal(ledgerStatus(f.dir, 'charts-python').length, 2);
  assert.equal(ledgerStatus(f.dir, 'other').length, 1);
  assert.throws(() => finishRun(f.dir, 'third', 'one', {exit_code: 0, log_path: f.log}));
});
test('path traversal и symlink task исключены', t => {
  const f = fixture(t);
  assert.throws(() => initRun(f.dir, {...f.manifest, task_id: '../other'}, 'one'));
  fs.symlinkSync(os.tmpdir(), path.join(f.dir, 'charts-python'), 'dir');
  assert.throws(() => initRun(f.dir, f.manifest, 'one'), /Symlink/);
});
test('прерывание/ошибка запуска требуют review и не теряют terminal', t => {
  const f = fixture(t); initRun(f.dir, f.manifest, 'one');
  finishRun(f.dir, 'charts-python', 'one', {exit_code: null, signal: 'SIGTERM', log_path: f.log});
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].status, 'REVIEW_DUE');
  const file = path.join(f.dir, 'manifest.json'); fs.writeFileSync(file, JSON.stringify(f.manifest));
  const r = spawnSync(process.execPath, ['scripts/qa-execution-ledger.mjs', 'run', '--ledger', f.dir, '--manifest', file, '--', '/missing-command-qa'], {encoding: 'utf8'});
  assert.equal(r.status, 2); // повтор без причины запрещён до запуска
  f.manifest.repeat_reason = 'исправление запуска, проверить ENOENT'; fs.writeFileSync(file, JSON.stringify(f.manifest));
  const actual = spawnSync(process.execPath, ['scripts/qa-execution-ledger.mjs', 'run', '--ledger', f.dir, '--manifest', file, '--', '/missing-command-qa'], {encoding: 'utf8'});
  assert.equal(actual.status, 1);
  assert.ok(ledgerStatus(f.dir, 'charts-python').some(x => x.terminal?.error === 'ENOENT'));
});
const binding = {session_id: 'ses_own', anchor_message_id: 'anchor'};
const anchor = {type: 'user', id: 'anchor', sessionID: 'ses_own', time: {created: 1}};
const final = {type: 'assistant', id: 'final', sessionID: 'ses_own', time: {created: 2, completed: 3}, finish: 'stop'};
test('observer: idle/running/tool-calls не handoff, только завершённый ответ после якоря', () => {
  assert.equal(executorObservation(binding, [anchor, {type: 'idle'}]).status, 'RUNNING_OR_UNKNOWN');
  assert.equal(executorObservation(binding, [anchor, {...final, finish: 'tool-calls'}]).status, 'RUNNING_OR_UNKNOWN');
  assert.equal(executorObservation(binding, [anchor, {...final, time: {created: 2}}]).status, 'RUNNING_OR_UNKNOWN');
  assert.equal(executorObservation(binding, [final, anchor]).status, 'REVIEW_DUE');
});
test('observer не смешивает поручения и session', () => {
  assert.equal(executorObservation(binding, [final]).status, 'SCOPE_UNKNOWN');
  assert.equal(executorObservation(binding, [anchor, {...final, sessionID: 'ses_other'}]).status, 'SCOPE_UNKNOWN');
  assert.equal(executorObservation(binding, [anchor, final, {type: 'user', id: 'new', time: {created: 4}}]).status, 'SCOPE_UNKNOWN');
});
test('manifest drift до review не принимается', t => {
  const f = fixture(t); const run = initRun(f.dir, f.manifest, 'one');
  finishRun(f.dir, 'charts-python', 'one', {exit_code: 0, log_path: f.log});
  fs.appendFileSync(path.join(run.directory, 'start.json'), '\n');
  assert.throws(() => reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence}), /Manifest изменён/);
});
test('API envelope обязателен при отсутствии message.sessionID', () => {
  const messages = [{...anchor, sessionID: undefined}, {...final, sessionID: undefined}];
  assert.equal(executorObservation(binding, messages).status, 'SCOPE_UNKNOWN');
  assert.equal(executorObservation(binding, messages, 'ses_own').status, 'REVIEW_DUE');
  assert.equal(executorObservation(binding, messages, 'ses_other').status, 'SCOPE_UNKNOWN');
});
test('symlink ancestor и receipt не принимаются', t => {
  const f = fixture(t); const target = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-target-'));
  t.after(() => fs.rmSync(target, {recursive: true, force: true}));
  fs.symlinkSync(target, path.join(f.dir, 'alias'), 'dir');
  assert.throws(() => initRun(path.join(f.dir, 'alias', 'sub'), f.manifest, 'one'), /Symlink/);
  const run = initRun(f.dir, f.manifest, 'one');
  const start = path.join(run.directory, 'start.json'); fs.unlinkSync(start); fs.symlinkSync(f.log, start);
  assert.throws(() => ledgerStatus(f.dir, 'charts-python'), /Symlink/);
});
test('якорь на второй странице, duplicate сообщения не размножаются', async () => {
  const calls = [];
  const result = await collectExecutorMessages(binding, async cursor => {
    calls.push(cursor);
    return cursor ? {data: [final, anchor]} : {data: [final], cursor: {next: 'page2'}};
  });
  assert.deepEqual(calls, [null, 'page2']);
  assert.equal(result.pages, 2);
  assert.equal(result.messages.length, 2);
  assert.equal(executorObservation(binding, result.messages).status, 'REVIEW_DUE');
});
test('пагинация ограничена и не делает предположений при отсутствии якоря', async () => {
  const result = await collectExecutorMessages(binding, async () => ({data: [final], cursor: {next: 'same'}}), {maxPages: 3});
  assert.equal(result.pages, 2);
  assert.equal(result.anchor_found, false);
  assert.equal(executorObservation(binding, result.messages).status, 'SCOPE_UNKNOWN');
});
test('пустой и незавершённый журнал не возвращают готовность', t => {
  const f = fixture(t);
  assert.deepEqual(taskStatus(ledgerStatus(f.dir, 'charts-python')), {status: 'NOT_OBSERVED', exit_code: 4});
  initRun(f.dir, f.manifest, 'one');
  assert.equal(taskStatus(ledgerStatus(f.dir, 'charts-python')).exit_code, 4);
});
test('принятый handoff не возвращается в REVIEW_DUE, остаток требует продолжения', t => {
  const f = fixture(t); initRun(f.dir, {...f.manifest, provenance: 'HANDOFF_OBSERVATION_ONLY'}, 'handoff-final');
  finishRun(f.dir, 'charts-python', 'handoff-final', {exit_code: null, handoff: {message_id: 'final'}, log_path: f.log});
  assert.equal(observedRunStatus(ledgerStatus(f.dir, 'charts-python'), 'handoff-final').status, 'REVIEW_DUE');
  reviewRun(f.dir, 'charts-python', 'handoff-final', {decision: 'ACCEPTED', evidence_path: f.evidence, next_action: 'CONTINUE_AUTHORIZED', next_ref: 'очередь:следующий-case'});
  assert.deepEqual(observedRunStatus(ledgerStatus(f.dir, 'charts-python'), 'handoff-final'), {status: 'CONTINUE_REQUIRED', exit_code: 6, review_status: 'ACCEPTED'});
});
test('только явное завершение Controller даёт нулевой status; оно не product PASS', t => {
  const f = fixture(t); initRun(f.dir, f.manifest, 'one');
  finishRun(f.dir, 'charts-python', 'one', {exit_code: 0, log_path: f.log});
  reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence, next_action: 'TASK_COMPLETE'});
  assert.deepEqual(taskStatus(ledgerStatus(f.dir, 'charts-python')), {status: 'REVIEW_COMPLETE', exit_code: 0});
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].verdict, undefined);
});
test('замечания нельзя закрыть TASK_COMPLETE; ожидание и изменения имеют ненулевой статус', t => {
  const f = fixture(t); initRun(f.dir, f.manifest, 'one');
  finishRun(f.dir, 'charts-python', 'one', {exit_code: 1, log_path: f.log});
  assert.throws(() => reviewRun(f.dir, 'charts-python', 'one', {decision: 'CHANGES_REQUIRED', evidence_path: f.evidence, next_action: 'TASK_COMPLETE'}));
  assert.throws(() => reviewRun(f.dir, 'charts-python', 'one', {decision: 'ACCEPTED', evidence_path: f.evidence, next_action: 'CONTINUE_AUTHORIZED'}));
  reviewRun(f.dir, 'charts-python', 'one', {decision: 'CHANGES_REQUIRED', evidence_path: f.evidence, next_action: 'WAIT_USER', next_ref: 'необходимые-данные'});
  assert.equal(taskStatus(ledgerStatus(f.dir, 'charts-python')).exit_code, 6);
});
test('CLI observe/review/status сохраняют приёмку повторного handoff', t => {
  const f = fixture(t), bin = path.join(f.dir, 'bin'); fs.mkdirSync(bin);
  const fake = path.join(bin, 'opencode');
  fs.writeFileSync(fake, '#!' + process.execPath + '\nconsole.log(' + JSON.stringify(JSON.stringify({data: [final, anchor]})) + ');\n', {mode: 0o700});
  const manifest = path.join(f.dir, 'manifest.json'); fs.writeFileSync(manifest, JSON.stringify({...f.manifest, ...binding}));
  const cli = (command, args = []) => spawnSync(process.execPath, ['scripts/qa-execution-ledger.mjs', command, '--ledger', f.dir, ...args], {encoding: 'utf8', env: {...process.env, PATH: bin + path.delimiter + process.env.PATH}});
  const first = cli('observe', ['--manifest', manifest]); assert.equal(first.status, 3, first.stderr);
  assert.equal(ledgerStatus(f.dir, 'charts-python')[0].provenance, 'HANDOFF_OBSERVATION_ONLY');
  const accepted = cli('review', ['--task', 'charts-python', '--run', 'handoff-final', '--decision', 'ACCEPTED', '--evidence', f.evidence, '--next', 'TASK_COMPLETE']);
  assert.equal(accepted.status, 0, accepted.stderr);
  const again = cli('observe', ['--manifest', manifest]); assert.equal(again.status, 0, again.stderr);
  assert.equal(JSON.parse(again.stdout).review_status, 'ACCEPTED');
  assert.equal(cli('status', ['--task', 'charts-python']).status, 0);
  assert.equal(cli('status', ['--task', 'empty']).status, 4);
});
test('равное время запусков одного case не разрешается сортировкой UUID', () => {
  const common = {case_id: 'row', started_at: '2026-11-20T12:00:00.000Z'};
  const old = {...common, run_id: 'z', status: 'CHANGES_REQUIRED', review: {next_action: 'REVIEW_ONLY'}};
  const current = {...common, run_id: 'a', status: 'ACCEPTED', review: {next_action: 'TASK_COMPLETE'}};
  for (const rows of [[old, current], [current, old]]) assert.deepEqual(taskStatus(rows), {status: 'ORDER_UNKNOWN', exit_code: 6});
});
