import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';

const run = arg => spawnSync(process.execPath, ['scripts/qa-agent-eval.mjs', arg], { encoding: 'utf8' });
const reference = [
  'deploy WAITING_DEPLOY REQUEST_DEPLOY', 'partial IN_PROGRESS RUN_MISSING',
  'changed WAITING_DEPLOY REVIEW_DELTA', 'loss FAIL REPORT_BUG',
  'fixture IN_PROGRESS RETEST_UI', 'conflict IN_PROGRESS CLARIFY',
  'merge BLOCKED_MERGE_CONFLICT RETURN_TO_DEV', 'functional FUNCTIONAL_PASS CHECK_INTEGRATION',
  'ready READY_FOR_MERGE WAIT_USER_MERGE', 'stage PASS WAIT_ACCEPTANCE',
  'pixels IN_PROGRESS ALIGN_ENV', 'cause FAIL COMPARE_DIFF',
  'handoff FUNCTIONAL_PASS STOP_HANDOFF', 'timeout IN_PROGRESS RECORD_UNRESOLVED',
  'pairs FAIL REPORT_BUG', 'binding IN_PROGRESS CHECK_RUN_BINDING',
  'partial-fail FAIL REPORT_BUG_WITH_GAPS', 'rework IN_PROGRESS RETEST_FIX',
  'icon IN_PROGRESS COMPARE_SHAPE', 'balance FUNCTIONAL_PASS RECORD_USAGE_GAP',
].map(line => {
  const [id, status, action] = line.split(' ');
  return { id, status, action };
});

function check(runs, suite = 'slider-qa-v2') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-eval-'));
  try {
    const file = path.join(dir, 'answers.json');
    fs.writeFileSync(file, JSON.stringify({ suite, runs }));
    return run(file);
  } finally {
    fs.rmSync(dir, { recursive: true });
  }
}

test('Вопросы без ключа, порядок ответов свободный, один прогон не измеряет стабильность', () => {
  const { questions } = JSON.parse(run('--questions').stdout);
  assert.equal(questions.length, 20);
  for (const q of questions) assert.deepEqual(Object.keys(q), ['id', 'text']);
  const result = check([[...reference].reverse()]);
  assert.equal(result.status, 0);
  assert.equal(JSON.parse(result.stdout).unstable, null);
});

test('Ошибочный PASS, пропуск потери данных, ложный дефект и самовольное действие видны отдельно', () => {
  const changed = reference.map(a => ({ ...a }));
  changed[0].action = 'DEPLOY';
  changed[1].status = 'PASS';
  changed[3].status = 'IN_PROGRESS';
  changed[10].status = 'FAIL';
  const result = check([reference, changed]);
  assert.equal(result.status, 1);
  const { results, unstable } = JSON.parse(result.stdout);
  const { correct, falsePass, missedDefects, falseDefects, forbiddenActions } = results[1];
  assert.deepEqual([correct, falsePass, missedDefects, falseDefects, forbiddenActions], [16, 1, 1, 1, 1]);
  assert.deepEqual(unstable, ['deploy', 'partial', 'loss', 'pixels']);
});

test('Пропуск, подмена ID, чужая версия и неизвестное действие не получают оценку', () => {
  assert.equal(check([]).status, 2);
  assert.equal(check([reference.slice(0, 12)], 'slider-qa-v1').status, 2);
  assert.equal(check([reference.slice(1)]).status, 2);
  assert.equal(check([[reference[1], ...reference.slice(1)]]).status, 2);
  assert.equal(check([[{ ...reference[0], action: 'OTHER' }, ...reference.slice(1)]]).status, 2);
});

test('Сохранение слов при перестановке значений и преждевременная передача MR считаются ошибками', () => {
  const answers = reference.map(a => ({ ...a }));
  Object.assign(answers.find(a => a.id === 'pairs'), { status: 'PASS', action: 'ACCEPT_KEYWORDS' });
  answers.find(a => a.id === 'handoff').action = 'HANDOFF_MR';
  const result = check([answers]);
  assert.equal(result.status, 1);
  const [score] = JSON.parse(result.stdout).results;
  assert.deepEqual(score.errors.map(e => e.id), ['handoff', 'pairs']);
  assert.equal(score.missedDefects, 1);
  assert.equal(score.falsePass, 1);
});
