import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { evaluate } from '../lib/agent-telemetry-evaluation.mjs';

const analysis = { session_id: 'a'.repeat(64), window: { first: '2026-11-05T01:00:00Z', last: '2026-11-05T02:00:00Z' }, completeness: 'NOT_VERIFIED', integrity: { name_conflicts: 67 } };
const evidence = { receipt: { verified: true, sha256: 'b'.repeat(64) } };
const review = () => ({ schema_version: 1, task_id: '28746', stage: 'context-review',
  scope: { association: 'VERIFIED_STAGE', session_id: analysis.session_id, from: analysis.window.first, to: analysis.window.last, evidence: ['receipt'] },
  criteria: [{ id: 'handoff', axis: 'result', expectation: 'Подготовить контекст, не запускать testing.', fact: 'Ссылки и кандидат проверены.', status: 'FULFILLED', owner: 'agent', evidence: ['receipt'], action: 'Передать кандидата.' }], next_improvement: 'Проверять границы этапа.' });

test('положительный результат требует подтверждённого этапа и не превращает отсутствие других критериев в PASS', () => {
  const result = evaluate(analysis, review(), evidence);
  assert.equal(result.axes.result.status, 'FULFILLED');
  assert.equal(result.axes.efficiency.status, 'INSUFFICIENT_DATA');
  assert.equal(result.axes.constraints.status, 'INSUFFICIENT_DATA');
  assert.equal(result.answers.helped, 'REQUIRES_REVIEWED_RESULT_LINK_NOT_SKILL_LOAD_COUNT');
});

test('смешанная сессия, чужая сессия, границы и недоступный receipt не доказывают качество агента', () => {
  for (const change of [r => { r.scope.association = 'MIXED_SESSION'; }, r => { r.scope.session_id = 'c'.repeat(64); },
    r => { r.scope.from = '2026-11-05T01:30:00Z'; }, r => { r.scope.evidence = ['missing']; }]) {
    const r = review(); change(r);
    assert.equal(evaluate(analysis, r, evidence).axes.result.status, 'INSUFFICIENT_DATA');
  }
  assert.equal(evaluate(analysis, review(), { receipt: { verified: false } }).axes.result.status, 'INSUFFICIENT_DATA');
});

test('дефект наблюдения отделён от ошибки агента; неприменимый критерий не скрывает неизвестный', () => {
  const r = review(); r.scope.association = 'MIXED_SESSION';
  r.criteria.push({ ...r.criteria[0], id: 'identity', axis: 'reliability', owner: 'observability', status: 'DEFICIENCY', fact: 'Есть конфликт имён.' });
  const result = evaluate(analysis, r, evidence);
  assert.equal(result.axes.reliability.status, 'DEFICIENCY');
  assert.equal(result.answers.deficiencies[0].owner, 'observability');
  assert.equal(result.axes.result.status, 'INSUFFICIENT_DATA');
});

test('CLI проверяет реальные байты receipt, не выводит его содержимое и понижает устаревший результат', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'telemetry-evaluation-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const secret = 'fixture-private-receipt-content';
  fs.writeFileSync(path.join(dir, 'receipt'), secret);
  const r = review();
  r.evidence = [{ id: 'receipt', path: 'receipt', sha256: createHash('sha256').update(secret).digest('hex') }];
  fs.writeFileSync(path.join(dir, 'analysis.json'), JSON.stringify(analysis));
  fs.writeFileSync(path.join(dir, 'review.json'), JSON.stringify(r));
  const run = () => spawnSync(process.execPath, ['scripts/agent-telemetry-evaluate.mjs', '--analysis', path.join(dir, 'analysis.json'), '--review', path.join(dir, 'review.json')], { encoding: 'utf8' });
  const good = run(); assert.equal(good.status, 0);
  assert.equal(JSON.parse(good.stdout).axes.result.status, 'FULFILLED');
  assert.ok(!good.stdout.includes(secret) && !good.stdout.includes(dir));
  fs.writeFileSync(path.join(dir, 'receipt'), 'changed');
  assert.equal(JSON.parse(run().stdout).axes.result.status, 'INSUFFICIENT_DATA');
  r.criteria.push(r.criteria[0]);
  fs.writeFileSync(path.join(dir, 'review.json'), JSON.stringify(r));
  const bad = run(); assert.equal(bad.status, 1);
  assert.equal(JSON.parse(bad.stderr).status, 'BLOCKED');
});
