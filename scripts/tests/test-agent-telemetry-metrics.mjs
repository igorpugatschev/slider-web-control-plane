import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createHash } from 'node:crypto';
import { buildMetrics } from '../lib/agent-telemetry-metrics.mjs';

const receipt = (task, run, verdict, extra = {}) => ({ event_type: 'qa.receipt', qa_receipt_source: 'explicit_controller',
  task_id: String(task), qa_run_id: run, phase: 'testing', qa_status: verdict, qa_verdict: verdict,
  qa_models: ['model-a'], qa_finding_items: [], observed_at: '2026-12-01T00:00:00.000Z', ...extra });
const outcome = (task, run, kind, target, label, extra = {}) => ({ event_type: 'qa.outcome',
  task_id: String(task), qa_run_id: run, qa_target_kind: kind, qa_target_id: target, qa_label: label,
  qa_oracle_kind: 'stage_regression', qa_target_phase: 'testing', observed_at: '2026-12-01T01:00:00.000Z', ...extra });

test('полнота требует границ, покрытия и подтверждений именно проверенного запуска', () => {
  const phase = { task_id: '5', phase: 'testing', qa_run_hash: createHash('sha256').update('run').digest('hex') };
  const events = [{ ...phase, event_type: 'qa.phase.entered' },
    { ...phase, event_type: 'qa.phase.exited', qa_trajectory: { events: 4, tool_calls: 2 } }];
  const health = () => buildMetrics(events).collection;
  assert.deepEqual(health().issues[0].gaps, ['RECEIPT_MISSING']);
  events.push(receipt(5, 'run', 'FAIL', { qa_finding_items: [{ id: 'bug' }] }),
    outcome(5, 'run', 'verdict', 'run', 'CONFIRMED'), outcome(6, 'run', 'finding', 'bug', 'CONFIRMED'));
  assert.deepEqual(health().issues[0].gaps, ['COVERAGE_MISSING', 'FINDING_UNVERIFIED']);
  events[2].qa_coverage = { planned: 2, executed: 2 };
  events.push(outcome(5, 'run', 'finding', 'bug', 'CONFIRMED'));
  assert.equal(health().status, 'COMPLETE');
  events[0].qa_late_start = true;
  events[2].qa_run_hash = 'foreign';
  assert.deepEqual(health().issues[0].gaps, ['RUN_HASH_MISMATCH', 'LATE_START']);
});

function rows() {
  return [
    receipt(1, 'run-a', 'FAIL', { qa_finding_items: [{ id: 'F-1' }], qa_models: ['model-a'] }),
    receipt(2, 'run-b', 'PASS', { qa_finding_items: [{ id: 'F-2' }], qa_models: ['model-a'] }),
    receipt(3, 'run-c', 'FAIL', { qa_models: ['model-b'] }),
    receipt(4, 'run-d', 'PASS', { qa_models: ['model-b'] }),
    receipt(5, 'run-e', 'PASS', { qa_models: ['model-b'] }),
    outcome(1, 'run-a', 'verdict', 'run-a', 'CONFIRMED'),
    outcome(2, 'run-b', 'verdict', 'run-b', 'CONFIRMED'),
    outcome(3, 'run-c', 'verdict', 'run-c', 'REJECTED'),
    outcome(4, 'run-d', 'verdict', 'run-d', 'REJECTED'),
    outcome(5, 'run-e', 'verdict', 'run-e', 'UNKNOWN'),
    outcome(1, 'run-a', 'finding', 'F-1', 'CONFIRMED'),
    outcome(2, 'run-b', 'finding', 'F-2', 'REJECTED'),
    outcome(2, 'run-b', 'finding', 'F-3', 'CONFIRMED'),
    outcome(2, 'run-b', 'finding', 'F-9', 'CONFIRMED'),
    outcome(2, 'run-b', 'finding', 'F-9', 'REJECTED'),
    { event_type: 'tool.finished', event_id: 'e1', status: 'error', phase: 'testing' },
    { event_type: 'tool.finished', event_id: 'e2', status: 'error', phase: 'testing' },
    { event_type: 'tool.finished', event_id: 'c1', status: 'completed', phase: 'testing' },
    { event_type: 'tool.finished', event_id: 'c2', status: 'completed', phase: 'testing' },
    { event_type: 'tool.finished', event_id: 'u1', status: 'unknown', phase: 'testing' },
    outcome(0, 'run-a', 'tool_error', 'e1', 'CONFIRMED'),
    { event_type: 'qa.phase.exited', task_id: '1', phase: 'testing', qa_run_hash: 'r1', observed_at: '2026-12-01T02:00:00.000Z',
      qa_trajectory: { events: 10, tool_errors: 2, window_ms: 1000, tokens: { input: 100 } } },
    { event_type: 'qa.phase.exited', task_id: '2', phase: 'testing', qa_run_hash: 'r2', observed_at: '2026-12-01T03:00:00.000Z',
      qa_trajectory: { events: 20, tool_errors: 0, window_ms: 3000, tokens: { input: 200 } } },
  ];
}

test('метрики считают матрицу ошибок, coverage и конфликты без единого балла', () => {
  const metrics = buildMetrics(rows());
  assert.equal(metrics.status, 'INSUFFICIENT_DATA');
  const verdict = metrics.classes.verdict;
  assert.deepEqual([verdict.tp, verdict.fp, verdict.tn, verdict.fn], [1, 1, 1, 1]);
  assert.equal(verdict.precision.value, 0.5);
  assert.equal(verdict.recall.value, 0.5);
  assert.equal(verdict.f1, 0.5);
  assert.equal(verdict.accuracy.value, 0.5);
  assert.equal(verdict.balanced_accuracy, 0.5);
  assert.equal(verdict.prevalence, 0.5);
  assert.deepEqual(verdict.coverage, { labeled: 4, candidates: 5 });
  const finding = metrics.classes.finding;
  assert.deepEqual([finding.tp, finding.fp, finding.fn], [1, 1, 1]);
  assert.equal(finding.precision.value, 0.5);
  assert.equal(finding.recall.status, 'INSUFFICIENT_DATA');
  assert.equal(finding.recall.lower_bound, 0.5);
  assert.equal(finding.accuracy, null);
  assert.equal(metrics.classes.tool_error.precision.value, 1);
  assert.deepEqual(metrics.classes.tool_error.coverage, { labeled: 1, errors: 2 });
  assert.equal(metrics.oracle.conflicts.count, 1);
  assert.equal(metrics.oracle.conflicts.items[0].target_id, 'F-9');
  assert.equal(metrics.oracle.unknown, 1);
  assert.deepEqual(metrics.oracle.by_kind, { finding: 3, verdict: 5, tool_error: 1 });
  assert.equal(metrics.by_model.length, 2);
  assert.ok(metrics.limitations.includes('NO_AGGREGATE_SCORE_OR_MODEL_RANKING'));
});

test('порог публикации настраивается, а траектория агрегируется по фазам', () => {
  const metrics = buildMetrics(rows(), { minRuns: 1, minTasks: 1 });
  assert.equal(metrics.classes.verdict.status, 'OK');
  assert.equal(metrics.classes.finding.status, 'OK');
  const testing = metrics.process.by_phase.find(item => item.phase === 'testing');
  assert.equal(testing.runs, 2);
  assert.equal(testing.events.p50, 10);
  assert.equal(testing.events.p95, 20);
  assert.equal(testing.window_ms.p50, 1000);
  assert.equal(testing.tokens_input.p50, 100);
  const rate = metrics.process.tool_error_rate_by_phase.find(item => item.phase === 'testing');
  assert.equal(rate.measured, 4);
  assert.equal(rate.error_rate, 0.5);
  assert.equal(rate.unknown_share, 0.2);
});

test('пустой срез не выдумывает нулевую точность', () => {
  const metrics = buildMetrics([]);
  assert.equal(metrics.classes.verdict.precision.value, null);
  assert.equal(metrics.classes.verdict.recall.value, null);
  assert.equal(metrics.classes.verdict.f1, null);
  assert.equal(metrics.oracle.conflicts.count, 0);
  assert.equal(metrics.process.by_phase.every(item => item.runs === 0), true);
});
