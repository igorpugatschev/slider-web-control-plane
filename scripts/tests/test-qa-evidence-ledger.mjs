import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  appendRecord,
  expectationClosure,
  latestRecords,
  parseLedger,
  validateRecord,
  verifyLedger,
} from '../qa-evidence-ledger.mjs';

const BASIS = 'a'.repeat(64);
const OTHER_BASIS = 'b'.repeat(64);

function record(overrides = {}) {
  return {
    schema_version: 1,
    seq: 1,
    ts: '2026-12-13T10:00:00.000Z',
    task_id: '28394',
    basis_id: BASIS,
    requirement_id: 'REQ-FONT-1',
    expectation_id: 'EXP-REQ-FONT-1',
    kind: 'runtime',
    status: 'PASS',
    artifact_ref: 'https://artifacts/trace.zip',
    summary: 'Шрифт сохранился после reload',
    author: 'controller',
    ...overrides,
  };
}

function expectations(overrides = {}) {
  return {
    schema_version: 1,
    task_id: '28394',
    basis_id: BASIS,
    expectations: [
      {
        id: 'EXP-REQ-FONT-1',
        requirement_id: 'REQ-FONT-1',
        priority: 'P1',
        statement: 'Шрифт сохраняется',
        scenario_ids: ['SCN-FONT-PERSISTENCE'],
        evidence: {
          kind: 'runtime',
          min_records: 1,
          relation: 'latest_seq',
          required_fields: ['status', 'basis_id', 'artifact_ref'],
        },
        status: 'pending',
        waiver: null,
      },
    ],
    ...overrides,
  };
}

test('валидная запись проходит проверку', () => {
  assert.deepEqual(validateRecord(record()), []);
});

test('PASS без artifact_ref отклоняется', () => {
  assert.match(validateRecord(record({artifact_ref: null})).join('\n'), /PASS требует artifact_ref/);
});

test('WAIVED без waiver отклоняется', () => {
  const errors = validateRecord(record({kind: 'waiver', status: 'WAIVED', artifact_ref: null}));
  assert.match(errors.join('\n'), /WAIVED требует waiver/);
});

test('waiver-запись с owner/reason/trigger валидна', () => {
  const errors = validateRecord(
    record({
      kind: 'waiver',
      status: 'WAIVED',
      artifact_ref: null,
      waiver: {owner: 'user', reason: 'нет test id', trigger: 'появится test id'},
    }),
  );
  assert.deepEqual(errors, []);
});

test('разрыв seq и убывание времени отклоняются', () => {
  const previous = record({seq: 1, ts: '2026-12-13T10:00:00.000Z'});
  const gap = validateRecord(record({seq: 3, ts: '2026-12-13T11:00:00.000Z'}), previous);
  assert.match(gap.join('\n'), /ожидается 2/);
  const backwards = validateRecord(record({seq: 2, ts: '2026-12-13T09:00:00.000Z'}), previous);
  assert.match(backwards.join('\n'), /время убывает/);
});

test('журнал обязан начинаться с seq 1', () => {
  const errors = verifyLedger([record({seq: 5})]);
  assert.match(errors.join('\n'), /начинаться с 1/);
});

test('PASS-запись закрывает expectation текущего basis', () => {
  assert.deepEqual(verifyLedger([record()], {basis: BASIS, expectations: expectations()}), []);
});

test('запись чужого basis не закрывает expectation', () => {
  const errors = verifyLedger([record({basis_id: OTHER_BASIS})], {basis: BASIS, expectations: expectations()});
  assert.match(errors.join('\n'), /нет записи kind=runtime/);
});

test('без --basis нельзя закрыть ожидание чужим или обезличенным доказательством', () => {
  for (const delta of [{task_id:'9'}, {requirement_id:'REQ-9'}, {expectation_id:null}, {basis_id:OTHER_BASIS}]) {
    assert.match(verifyLedger([record(delta)], {expectations: expectations()}).join(), /нет записи/);
  }
});

test('последняя запись FAIL отменяет более ранний PASS', () => {
  const records = [
    record({seq: 1}),
    record({seq: 2, ts: '2026-12-13T10:01:00.000Z', status: 'FAIL', artifact_ref: null}),
  ];
  const errors = verifyLedger(records, {expectations: expectations()});
  assert.match(errors.join('\n'), /последняя запись FAIL/);
});

test('min_records требует несколько PASS', () => {
  const doc = expectations();
  doc.expectations[0].evidence.min_records = 2;
  const errors = verifyLedger([record()], {expectations: doc});
  assert.match(errors.join('\n'), /PASS 1 < min_records 2/);
});

test('waiver-запись закрывает waived expectation', () => {
  const doc = expectations();
  doc.expectations[0].status = 'waived';
  doc.expectations[0].waiver = {owner: 'user', reason: 'нет test id', trigger: 'появится test id'};
  const waiver = record({
    seq: 1,
    kind: 'waiver',
    status: 'WAIVED',
    artifact_ref: null,
    waiver: doc.expectations[0].waiver,
  });
  assert.deepEqual(expectationClosure([waiver], doc, BASIS), []);
});

test('latestRecords отдаёт последнюю запись по expectation', () => {
  const records = [
    record({seq: 1}),
    record({seq: 2, ts: '2026-12-13T10:01:00.000Z', status: 'FAIL', artifact_ref: null}),
  ];
  assert.equal(latestRecords(records).length, 1);
  assert.equal(latestRecords(records)[0].status, 'FAIL');
});

test('parseLedger отклоняет не-JSON строку', () => {
  assert.throws(() => parseLedger('{"seq":1}\nnot-json\n'), /строка 2: не JSON/);
});

test('appendRecord назначает seq/ts и сохраняет предыдущие записи', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-ledger-'));
  const file = path.join(directory, 'ledger.jsonl');
  try {
    const base = {
      schema_version: 1,
      task_id: '28394',
      basis_id: BASIS,
      requirement_id: 'REQ-FONT-1',
      kind: 'test',
      status: 'FAIL',
      artifact_ref: null,
      summary: 'pytest упал',
      author: 'qa',
    };
    const first = appendRecord(file, base);
    const second = appendRecord(file, {...base, status: 'PASS', artifact_ref: 'run.log'});
    assert.equal(first.seq, 1);
    assert.equal(second.seq, 2);
    assert.equal(parseLedger(fs.readFileSync(file, 'utf8')).length, 2);
  } finally {
    fs.rmSync(directory, {recursive: true, force: true});
  }
});

test('appendRecord не пишет невалидную запись', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'qa-ledger-'));
  const file = path.join(directory, 'ledger.jsonl');
  try {
    assert.throws(
      () => appendRecord(file, {schema_version: 1, task_id: '28394'}),
      /basis_id|requirement_id|kind|status/,
    );
    assert.equal(fs.existsSync(file), false);
  } finally {
    fs.rmSync(directory, {recursive: true, force: true});
  }
});
