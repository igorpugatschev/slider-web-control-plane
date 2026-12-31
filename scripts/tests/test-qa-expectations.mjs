import assert from 'node:assert/strict';
import test from 'node:test';

import {precheckExpectations, validateExpectations} from '../qa-expectations.mjs';

const BASE = 'a'.repeat(64);

function expectation(overrides = {}) {
  return {
    id: 'EXP-REQ-FONT-1',
    requirement_id: 'REQ-FONT-1',
    oracle_decision_id: 'ORC-FONT-1',
    priority: 'P1',
    statement: 'Шрифт сохраняется после перезагрузки презентации',
    scenario_ids: ['SCN-FONT-PERSISTENCE'],
    evidence: {
      kind: 'runtime',
      min_records: 1,
      relation: 'latest_seq',
      required_fields: ['status', 'basis_id', 'artifact_ref'],
    },
    status: 'pending',
    waiver: null,
    ...overrides,
  };
}

function document(overrides = {}) {
  return {
    schema_version: 1,
    task_id: '28394',
    basis_id: BASE,
    expectations: [expectation()],
    ...overrides,
  };
}

function taskState(overrides = {}) {
  return {
    task: {task_id: 28394, basis_id: BASE},
    requirements: [{id: 'REQ-FONT-1'}],
    scenarios: [{id: 'SCN-FONT-PERSISTENCE', requirement_ids: ['REQ-FONT-1']}],
    ...overrides,
  };
}

test('валидный реестр ожиданий проходит проверку', () => {
  assert.deepEqual(validateExpectations(document()), []);
});

test('отклоняет дубликат expectation id', () => {
  const doc = document({expectations: [expectation(), expectation()]});
  assert.match(validateExpectations(doc).join('\n'), /дубликат EXP-REQ-FONT-1/);
});

test('отклоняет basis_id неверного формата', () => {
  const doc = document({basis_id: 'sha256:xyz'});
  assert.match(validateExpectations(doc).join('\n'), /basis_id/);
});

test('P2 без waiver отклоняется пропорциональной гранулярностью', () => {
  const doc = document({expectations: [expectation({priority: 'P2'})]});
  assert.match(validateExpectations(doc).join('\n'), /P2\/P3 требует waiver/);
});

test('manual evidence без waiver отклоняется', () => {
  const doc = document({
    expectations: [expectation({evidence: {...expectation().evidence, kind: 'manual'}})],
  });
  assert.match(validateExpectations(doc).join('\n'), /manual evidence требует waiver/);
});

test('status waived без waiver отклоняется', () => {
  const doc = document({expectations: [expectation({status: 'waived'})]});
  assert.match(validateExpectations(doc).join('\n'), /waived требует waiver/);
});

test('waiver с owner/reason/trigger закрывает manual', () => {
  const doc = document({
    expectations: [
      expectation({
        evidence: {...expectation().evidence, kind: 'manual'},
        status: 'waived',
        waiver: {owner: 'user', reason: 'нет test id', trigger: 'появится test id'},
      }),
    ],
  });
  assert.deepEqual(validateExpectations(doc), []);
});

test('required_fields без basis_id отклоняется', () => {
  const doc = document({
    expectations: [
      expectation({evidence: {...expectation().evidence, required_fields: ['status', 'artifact_ref']}}),
    ],
  });
  assert.match(validateExpectations(doc).join('\n'), /basis_id отсутствует/);
});

test('precheck сверяет scenario_ids, requirement_id и basis с task-state', () => {
  assert.deepEqual(precheckExpectations(document(), taskState()), []);
});

test('precheck ловит сценарий, которого нет в task-state', () => {
  const errors = precheckExpectations(
    document({expectations: [expectation({scenario_ids: ['SCN-MISSING']})]}),
    taskState(),
  );
  assert.match(errors.join('\n'), /SCN-MISSING отсутствует/);
});

test('precheck ловит требование, которого нет в task-state', () => {
  const errors = precheckExpectations(
    document({expectations: [expectation({requirement_id: 'REQ-MISSING'})]}),
    taskState(),
  );
  assert.match(errors.join('\n'), /REQ-MISSING отсутствует/);
});

test('precheck ловит чужой basis', () => {
  const errors = precheckExpectations(document(), taskState({task: {task_id: 28394, basis_id: 'b'.repeat(64)}}));
  assert.match(errors.join('\n'), /не совпадает с основанием/);
});

test('precheck без task-state ограничивается структурой', () => {
  assert.deepEqual(precheckExpectations(document()), []);
});
