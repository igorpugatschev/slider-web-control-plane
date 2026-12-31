import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import core from '../lib/agent-telemetry.cjs';
import next from '../lib/agent-telemetry-next.cjs';
import dashboard from '../lib/agent-telemetry-dashboard.cjs';
import { analyze } from '../lib/agent-telemetry-analysis.mjs';

const start = Date.now() - 60000;
test('цель stage: граница допустима, незамеренный повтор не равен нулю', () => {
  const timing = { preparation_ms: 120000, selection_ms: 120000, execution_ms: 600000,
    analysis_ms: 120000, report_ms: 60000, retry_ms: 0, wait_user_ms: 0 };
  const row = { event_type: 'qa.receipt', qa_receipt_source: 'explicit_controller', task_id: '42',
    qa_run_id: 'stage', phase: 'stage-regression', qa_status: 'PASS',
    qa_flow: { started_at: start, finished_at: start + 1020000, timing, full_run: true } };
  const target = () => analyze([row]).goals.qa_flow.runs[0].stage_target;
  assert.equal(target().status, 'WITHIN_TARGET');
  delete timing.retry_ms;
  assert.equal(target().status, 'INCOMPLETE');
  timing.execution_ms++;
  timing.analysis_ms--;
  assert.deepEqual(target().exceeded, ['execution_ms']);
});
const flow = { ready_at: start - 10000, started_at: start, finished_at: start + 30000,
  timing: { preparation_ms: 5000, execution_ms: 10000, wait_deploy_ms: 10000 },
  selection: { eligible: 100, selected: 20, executed: 20, mapping_age_ms: 3600000, missed_tests: 1 }, full_run: false };
function fixture(t) {
  const stateDir = fs.mkdtempSync(path.join(os.tmpdir(), 'telemetry-flow-'));
  fs.chmodSync(stateDir, 0o700);
  core.setup(stateDir);
  fs.writeFileSync(path.join(stateDir, 'config.json'), JSON.stringify({ ...core.settings(stateDir), enabled: true }), { mode: 0o600 });
  t.after(() => fs.rmSync(stateDir, { recursive: true, force: true }));
  const filename = path.join(stateDir, 'events.sqlite3');
  return { stateDir, filename };
}
function receipt(flowValue, overrides = {}) {
  return { task_id: '123', qa_run_id: 'flow-1', phase: 'testing', status: 'FAIL', flow: flowValue, ...overrides };
}

test('CLI → БД → анализатор и dashboard сохраняют очередь, причины задержек и misses отбора', t => {
  const f = fixture(t), input = path.join(f.stateDir, 'receipt.json');
  fs.writeFileSync(input, JSON.stringify(receipt({ ...flow, prompt: '<script>canary-secret</script>',
    timing: { ...flow.timing, command: 'canary-secret' }, selection: { ...flow.selection, sql: 'canary-secret' } })));
  execFileSync(process.execPath, ['scripts/agent-telemetry-qa-receipt.mjs', '--state-dir', f.stateDir,
    '--session', 'ses_flow', '--task', '123', '--qa-run-id', 'flow-1', '--phase', 'testing', '--receipt', input]);
  const db = core.database(f.filename, true);
  t.after(() => db.close());
  const stored = db.prepare('SELECT * FROM events').all();
  const rows = stored.map(row => ({ ...JSON.parse(row.payload), observed_at: row.observed_at }));
  const report = analyze(rows).goals.qa_flow;
  assert.equal(report.runs_total, 1);
  assert.deepEqual(report.time_to_verdict, { samples: 1, p50_ms: 40000, p95_ms: 40000 });
  assert.equal(report.queue.p50_ms, 10000);
  assert.equal(report.runs[0].elapsed_ms, 30000);
  assert.equal(report.runs[0].unaccounted_ms, 5000);
  assert.equal(report.runs[0].selection.missed_tests, 1);
  assert.equal(report.timing.wait_deploy_ms.p50_ms, 10000);
  assert.equal(report.timing.wait_user_ms.p50_ms, null);
  const history = dashboard.history(f.stateDir, new URLSearchParams());
  assert.deepEqual(history.qa_flow, report);
  const trace = dashboard.trace(f.stateDir, stored[0].session_id, 'opencode');
  assert.deepEqual(trace.qa_flow, report);
  assert.doesNotMatch(JSON.stringify({ stored, history, trace }), /canary-secret|<script>/);
});

test('старые и незавершённые receipts не создают фиктивный вердикт; дубли не увеличивают выборку', () => {
  const row = { event_type: 'qa.receipt', client: 'opencode', task_id: '123', phase: 'testing',
    qa_run_id: 'one', qa_receipt_source: 'explicit_controller', qa_status: 'PASS', observed_at: '2026-11-17T00:00:00Z' };
  const rows = [row, { ...row, session_id: 'another' },
    { ...row, qa_run_id: 'two', qa_status: 'WAITING', qa_flow: flow },
    { ...row, qa_run_id: 'three', phase: 'context-review', qa_flow: flow }];
  const result = analyze(rows, { truncated: true }).goals.qa_flow;
  assert.equal(result.completeness, 'TRUNCATED');
  assert.equal(result.runs_total, 3);
  assert.equal(result.time_to_verdict.samples, 0);
  assert.equal(result.time_to_verdict.p95_ms, null);
  assert.equal(result.runs[0].queue_ms, null);
  assert.equal(result.runs[0].unaccounted_ms, null);
  assert.equal(analyze([]).goals.qa_flow.completeness, 'NOT_OBSERVED');
  const zero = analyze([{ ...row, qa_flow: { ready_at: start, started_at: start, finished_at: start, timing: { execution_ms: 0 } } }]).goals.qa_flow;
  assert.equal(zero.time_to_verdict.p50_ms, 0);
  assert.equal(zero.timing.execution_ms.samples, 1);
});

test('граница сборщика отклоняет невозможную хронологию и двойной учёт; неверные числа не становятся нулями', t => {
  const f = fixture(t), collector = next.createCollector({ stateDir: f.stateDir, directory: process.cwd() });
  t.after(() => collector.close());
  const config = { skills: [] };
  const event = input => ({ type: 'qa.receipt', sessionID: 'ses_flow', receiptSource: 'explicit_controller', receipt: receipt(input) });
  for (const invalid of [
    { ...flow, ready_at: start + 1 },
    { ...flow, finished_at: start - 1 },
    { ...flow, timing: { execution_ms: 30001 } },
    { timing: { execution_ms: 1 } },
    { ...flow, selection: { eligible: 1, selected: 2 } },
    { ...flow, selection: { selected: 1, executed: 2 } },
  ]) assert.throws(() => next.normalize(event(invalid), config, process.cwd()), /QA_FLOW_/);
  const normalized = next.normalize(event({ timing: { execution_ms: -1, wait_user_ms: Infinity },
    selection: { eligible: Number.MAX_SAFE_INTEGER + 1, selected: '1', missed_tests: -1 }, ready_at: 1e30 }), config, process.cwd());
  assert.deepEqual(normalized.qa_flow.timing, {});
  assert.deepEqual(normalized.qa_flow.selection, {});
  assert.equal(normalized.qa_flow.ready_at, null);
  // Проверка реального хранения при максимально допустимом счётчике.
  assert.equal(collector.record({ ...event({ selection: { eligible: Number.MAX_SAFE_INTEGER } }), sourceID: 'large' }), 'INSERTED');
});
